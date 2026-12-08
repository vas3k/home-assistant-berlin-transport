"""Tests for the client of the vbb-rest API."""

import logging
from http import HTTPStatus

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.berlin_transport.api import (
    StopNotFoundError,
    TransportApi,
    async_create_api,
)

from .common import (
    ENDPOINT,
    FIXTURES,
    STOP_ID,
    UNKNOWN_STOP_ID,
    fixture,
    mock_search,
    mock_stop,
    mock_unknown_stop,
)

LOGGER = "custom_components.berlin_transport.api"


def api_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """The records logged by the API client."""
    return [record for record in caplog.records if record.name == LOGGER]


def api_levels(caplog: pytest.LogCaptureFixture) -> list[int]:
    """The levels of the records logged by the API client."""
    return [record.levelno for record in api_records(caplog)]


@pytest.fixture(name="api")
async def api_fixture(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,  # pylint: disable=unused-argument
) -> TransportApi:
    """A client for the default endpoint, whose requests `aioclient_mock` answers."""
    return await async_create_api(hass, ENDPOINT)


async def test_locations(
    api: TransportApi, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_search(aioclient_mock, "Schönhauser")

    result = await api.locations("Schönhauser", 15)

    assert result == fixture("locations_schoenhauser")
    [(method, url, _, headers)] = aioclient_mock.mock_calls
    assert method == "GET"
    assert url.path == "/locations"
    assert url.query == {"query": "Schönhauser", "results": "15"}
    # Identify the integration to the operators of the API.
    user_agent = headers["User-Agent"]
    assert "home-assistant-berlin-transport/" in user_agent
    assert "https://github.com/vas3k/home-assistant-berlin-transport" in user_agent


@pytest.mark.parametrize(
    ("params", "name"),
    [
        ({}, f"stop_{STOP_ID}"),
        ({"linesOfStops": "true"}, f"stop_{STOP_ID}_lines"),
    ],
    ids=["name", "lines"],
)
async def test_stop(
    api: TransportApi,
    aioclient_mock: AiohttpClientMocker,
    params: dict[str, str],
    name: str,
) -> None:
    # The stop is looked up for its name, and with its lines for the lines to
    # exclude.
    mock_stop(aioclient_mock, STOP_ID)

    assert await api.stop(STOP_ID, params) == fixture(name)
    assert aioclient_mock.mock_calls[0][1].query == params


async def test_departures(
    api: TransportApi, aioclient_mock: AiohttpClientMocker
) -> None:
    response = fixture(f"departures_{STOP_ID}")
    aioclient_mock.get(f"{ENDPOINT}/stops/{STOP_ID}/departures", json=response)

    assert await api.departures(int(STOP_ID), {"results": 15}) == response


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        ({"status": HTTPStatus.SERVICE_UNAVAILABLE}, "503"),
        ({"exc": aiohttp.ClientConnectionError("Connection refused")}, "refused"),
        ({"exc": TimeoutError()}, "no answer within 30 seconds"),
    ],
    ids=["http_error", "connection_error", "timeout"],
)
async def test_failed_request_returns_none(
    api: TransportApi,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    error: dict[str, object],
    reason: str,
) -> None:
    aioclient_mock.get(f"{ENDPOINT}/locations", **error)

    assert await api.locations("Schönhauser", 15) is None
    [record] = api_records(caplog)
    assert record.levelno == logging.WARNING
    assert reason in record.getMessage()


async def test_invalid_response_returns_none(
    api: TransportApi,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A response cut off in the middle. Unlike aiohttp, Home Assistant's mock of
    # it parses any response as JSON, whatever its content type, so only a body
    # that claims to be JSON fails the same way with both.
    response = (FIXTURES / "locations_schoenhauser.json").read_text(encoding="utf-8")
    aioclient_mock.get(
        f"{ENDPOINT}/locations",
        text=response[: len(response) // 2],
        headers={"content-type": "application/json; charset=utf-8"},
    )

    assert await api.locations("Schönhauser", 15) is None
    assert "Unexpected error for /locations" in caplog.text


async def test_outage_is_logged_once(
    api: TransportApi,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    aioclient_mock.get(f"{ENDPOINT}/locations", status=HTTPStatus.TOO_MANY_REQUESTS)

    for _ in range(3):
        assert await api.locations("Schönhauser", 15) is None

    assert api_levels(caplog) == [logging.WARNING, logging.DEBUG, logging.DEBUG]

    # Once the API works again, that is logged, and the next outage warned of.
    caplog.clear()
    aioclient_mock.clear_requests()
    mock_search(aioclient_mock, "Schönhauser")
    assert await api.locations("Schönhauser", 15) is not None
    assert api_levels(caplog) == [logging.INFO]
    assert "works again" in caplog.text

    caplog.clear()
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{ENDPOINT}/locations", status=HTTPStatus.BAD_GATEWAY)
    assert await api.locations("Schönhauser", 15) is None
    assert api_levels(caplog) == [logging.WARNING]


async def test_unknown_stop(
    api: TransportApi,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    mock_unknown_stop(aioclient_mock, UNKNOWN_STOP_ID)
    response = fixture(f"departures_{STOP_ID}")
    aioclient_mock.get(f"{ENDPOINT}/stops/{STOP_ID}/departures", json=response)

    # The departures of a stop the API does not know cannot be fetched on any
    # later poll either, while the other stops of the hub still work.
    for _ in range(2):
        with pytest.raises(StopNotFoundError):
            await api.departures(int(UNKNOWN_STOP_ID), {})
        assert await api.departures(int(STOP_ID), {}) == response
    # Looking the stop up only finds nothing.
    assert await api.stop(UNKNOWN_STOP_ID, {}) is None
    # The API works, so neither an outage nor a recovery is logged.
    assert api_records(caplog) == []


async def test_other_not_found_is_a_failure(
    api: TransportApi,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # How the API answers a path it does not have, e.g. behind an endpoint
    # configured with a wrong path.
    aioclient_mock.get(
        f"{ENDPOINT}/stops/{STOP_ID}/departures",
        status=HTTPStatus.NOT_FOUND,
        text=(FIXTURES / "unknown_route.html").read_text(encoding="utf-8"),
        headers={"content-type": "text/html; charset=utf-8"},
    )

    assert await api.departures(int(STOP_ID), {}) is None
    assert api_levels(caplog) == [logging.WARNING]
