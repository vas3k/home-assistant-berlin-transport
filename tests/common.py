"""Constants, recorded API responses and helpers shared by the tests."""

import copy
import json
import re
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigSubentryDataWithId
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.berlin_transport.const import (
    CONF_API_ENDPOINT,
    CONF_API_MAX_RESULTS,
    CONF_DEPARTURES_DIRECTION,
    CONF_DEPARTURES_EXCLUDED_LINES,
    CONF_DEPARTURES_EXCLUDED_STOPS,
    CONF_DEPARTURES_NAME,
    CONF_DEPARTURES_STOP_ID,
    CONF_DEPARTURES_WALKING_TIME,
    CONF_FALLBACK_TIME,
    CONF_SHOW_API_LINE_COLORS,
    CONF_STOP_NAMES,
    CONF_TYPE_BUS,
    CONF_TYPE_EXPRESS,
    CONF_TYPE_FERRY,
    CONF_TYPE_REGIONAL,
    CONF_TYPE_SUBURBAN,
    CONF_TYPE_SUBWAY,
    CONF_TYPE_TRAM,
    CONFIG_ENTRY_VERSION,
    DEFAULT_API_ENDPOINT,
    DOMAIN,
    SUBENTRY_TYPE_STOP,
)

ENDPOINT = DEFAULT_API_ENDPOINT
OTHER_ENDPOINT = "http://vbb-rest.local:3000"

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> Any:
    """A response the API gave, recorded in fixtures/, see its README.md.

    Every call returns a new copy, which can be changed freely.
    """
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


# The stops of the tests, named as the API names them.
STOP_ID = "900110001"
STOP_NAME = "S+U Schönhauser Allee (Berlin)"
PANKOW_ID = "900130002"
PANKOW_NAME = "S+U Pankow (Berlin)"
BORNHOLMER_ID = "900110011"
BORNHOLMER_NAME = "S Bornholmer Str. (Berlin)"
ALEXANDERPLATZ_ID = "900100003"
ALEXANDERPLATZ_NAME = "S+U Alexanderplatz Bhf (Berlin)"
# A stop id the API does not know.
UNKNOWN_STOP_ID = "900999999"

SUBENTRY_ID = "stop_schoenhauser_allee"

# The minute the departures in fixtures/ were recorded, which the tests run at.
# Like the API, the tests give times in Berlin, which Home Assistant is set to,
# see `conftest.py`.
NOW = "2026-12-06T22:39:00+01:00"


def at(minutes: int) -> str:
    """The time `minutes` after `NOW`, written as the API writes times."""
    return (datetime.fromisoformat(NOW) + timedelta(minutes=minutes)).isoformat()


# A stop as the subentry flow stores it.
STOP_DATA: dict[str, Any] = {
    CONF_DEPARTURES_NAME: STOP_NAME,
    CONF_DEPARTURES_STOP_ID: STOP_ID,
    CONF_DEPARTURES_DIRECTION: [],
    CONF_DEPARTURES_EXCLUDED_STOPS: [],
    CONF_DEPARTURES_EXCLUDED_LINES: [],
    CONF_STOP_NAMES: {},
    CONF_DEPARTURES_WALKING_TIME: 1,
    CONF_SHOW_API_LINE_COLORS: False,
    CONF_TYPE_SUBURBAN: True,
    CONF_TYPE_SUBWAY: True,
    CONF_TYPE_TRAM: True,
    CONF_TYPE_BUS: True,
    CONF_TYPE_FERRY: True,
    CONF_TYPE_EXPRESS: True,
    CONF_TYPE_REGIONAL: True,
}

HUB_OPTIONS: dict[str, Any] = {
    CONF_API_ENDPOINT: ENDPOINT,
    CONF_API_MAX_RESULTS: 15,
    CONF_FALLBACK_TIME: 15,
}


def hub_entry(
    stops: dict[str, dict[str, Any]] | None = None,
    options: dict[str, Any] | None = None,
    title: str = ENDPOINT,
) -> MockConfigEntry:
    """A hub entry with a stop subentry per item of `stops`, keyed by its id.

    Without `stops` the hub has the single stop of `STOP_DATA`. The entry gets
    copies of the stops and options, so changing it changes neither them nor
    the entries of other tests.
    """
    if stops is None:
        stops = {SUBENTRY_ID: STOP_DATA}
    subentries = [
        ConfigSubentryDataWithId(
            data=copy.deepcopy(data),
            subentry_id=subentry_id,
            subentry_type=SUBENTRY_TYPE_STOP,
            title=f"{data[CONF_DEPARTURES_NAME]} [{data[CONF_DEPARTURES_STOP_ID]}]",
            unique_id=None,
        )
        for subentry_id, data in stops.items()
    ]
    return MockConfigEntry(
        domain=DOMAIN,
        version=CONFIG_ENTRY_VERSION,
        title=title,
        options=copy.deepcopy(HUB_OPTIONS if options is None else options),
        subentries_data=subentries,
    )


def departure(line_name: str = "U2", minutes: int | None = None, **fields: Any) -> Any:
    """A departure of a line from `STOP_ID`, as `/stops/:id/departures` returns it.

    It is the first departure of the line in the recorded departures of the
    stop. With `minutes` it leaves on time, that many minutes after `NOW`.
    `fields` set or override its fields by their API name, e.g. `delay`.
    """
    recorded = fixture(f"departures_{STOP_ID}")["departures"]
    result = next(d for d in recorded if d["line"]["name"] == line_name)
    if minutes is not None:
        result.update(when=at(minutes), plannedWhen=at(minutes), delay=0)
    result.update(fields)
    return result


def departures_response(departures: list[Any]) -> Any:
    """A response of `/stops/:id/departures` with `departures`."""
    return {**fixture(f"departures_{STOP_ID}"), "departures": departures}


def mock_departures(
    aioclient_mock: AiohttpClientMocker,
    departures: list[Any],
    stop_id: str = STOP_ID,
    endpoint: str = ENDPOINT,
) -> None:
    """Answer departure requests for `stop_id` with `departures`."""
    aioclient_mock.get(
        f"{endpoint}/stops/{stop_id}/departures",
        json=departures_response(departures),
    )


def mock_any_departures(aioclient_mock: AiohttpClientMocker) -> None:
    """Answer departure requests for any stop with no departures."""
    aioclient_mock.get(
        re.compile(r"/stops/\w+/departures"), json=departures_response([])
    )


# The recorded stop searches by their query.
SEARCHES = {
    "Berlin": "locations_berlin",
    "Schönhauser": "locations_schoenhauser",
    "Pankow": "locations_pankow",
    "Alexanderplatz": "locations_alexanderplatz",
    # Finds addresses and points of interest, but no stops.
    "Schönhauser Allee 80": "locations_schoenhauser_allee_80",
}


def mock_search(
    aioclient_mock: AiohttpClientMocker, query: str, endpoint: str = ENDPOINT
) -> None:
    """Answer the stop search for `query` as the API did."""
    aioclient_mock.get(
        f"{endpoint}/locations",
        params={"query": query},
        json=fixture(SEARCHES[query]),
    )


def mock_stop(
    aioclient_mock: AiohttpClientMocker, stop_id: str, endpoint: str = ENDPOINT
) -> None:
    """Answer requests for a single stop as the API did."""
    if (FIXTURES / f"stop_{stop_id}_lines.json").exists():
        aioclient_mock.get(
            f"{endpoint}/stops/{stop_id}",
            params={"linesOfStops": "true"},
            json=fixture(f"stop_{stop_id}_lines"),
        )
    aioclient_mock.get(f"{endpoint}/stops/{stop_id}", json=fixture(f"stop_{stop_id}"))


def mock_unknown_stop(
    aioclient_mock: AiohttpClientMocker,
    stop_id: str = STOP_ID,
    endpoint: str = ENDPOINT,
) -> None:
    """Answer requests for `stop_id` as the API did for a stop it does not know."""
    for path, name in (
        (f"/stops/{stop_id}", "stop_unknown"),
        (f"/stops/{stop_id}/departures", "departures_unknown"),
    ):
        aioclient_mock.get(
            f"{endpoint}{path}",
            status=HTTPStatus.NOT_FOUND,
            json=fixture(name),
            # The API sends `application/json; charset=utf-8`. aiohttp's
            # `content_type` leaves out the charset, Home Assistant's mock of it
            # returns the whole header though, so the charset is left out here.
            headers={"content-type": "application/json"},
        )
