"""Tests for the departures sensor of a stop."""

from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import (
    ATTR_FRIENDLY_NAME,
    ATTR_ICON,
    MAJOR_VERSION,
    MINOR_VERSION,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.berlin_transport.const import (
    CONF_API_MAX_RESULTS,
    CONF_DEPARTURES_DIRECTION,
    CONF_DEPARTURES_DURATION,
    CONF_DEPARTURES_EXCLUDED_LINES,
    CONF_DEPARTURES_EXCLUDED_STOPS,
    CONF_DEPARTURES_NAME,
    CONF_DEPARTURES_STOP_ID,
    CONF_DEPARTURES_WALKING_TIME,
    CONF_FALLBACK_TIME,
    CONF_SHOW_API_LINE_COLORS,
    CONF_TYPE_BUS,
    DEFAULT_ICON,
    DOMAIN,
    ISSUE_STOP_NOT_FOUND,
    ISSUE_YAML_CSV_LISTS,
)
from custom_components.berlin_transport.sensor import SCAN_INTERVAL

from .common import (
    ALEXANDERPLATZ_ID,
    ALEXANDERPLATZ_NAME,
    BORNHOLMER_ID,
    ENDPOINT,
    HUB_OPTIONS,
    NOW,
    PANKOW_ID,
    STOP_DATA,
    STOP_ID,
    STOP_NAME,
    SUBENTRY_ID,
    at,
    departure,
    fixture,
    hub_entry,
    mock_departures,
    mock_unknown_stop,
)

pytestmark = pytest.mark.freeze_time(NOW)

DEPARTURES_URL = f"{ENDPOINT}/stops/{STOP_ID}/departures"
# The stations at S+U Alexanderplatz Bhf, whose departures the API returns with
# those of S+U Alexanderplatz Bhf.
MEMHARDSTR_ID = "900100031"
MEMHARDSTR_NAME = "S+U Alexanderplatz Bhf/Memhardstr. (Berlin)"
GONTARDSTR_NAME = "S+U Alexanderplatz Bhf/Gontardstr. (Berlin)"
# The two platforms of Gontardstr., one for each direction of its trams.
GONTARDSTR_PLATFORM_ID = "300306026"
GONTARDSTR_OTHER_PLATFORM_ID = "300306027"
# The name of a YAML stop is free-form, this is the one of the README's example.
YAML_NAME = "S+U Schönhauser Allee"
YAML_ENTITY_ID = "sensor.s_u_schonhauser_allee"
STOP_NOT_FOUND_ISSUE = f"{ISSUE_STOP_NOT_FOUND}_{SUBENTRY_ID}"
# Removing the last stop of a loaded hub leaves the polling timer of its sensor
# platform running in Home Assistant 2026.11, fixed in 2026.12. The tests that
# do so only warn about it there. Once requirements-test.txt no longer allows
# 2026.11, this and its two uses can go.
LAST_STOP_REMOVAL_LEAVES_TIMER = (MAJOR_VERSION, MINOR_VERSION) == (2026, 11)


async def setup_hub(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    """Set up a hub and return the entity id of the departures of its stop."""
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, SUBENTRY_ID)
    assert entity_id is not None
    return entity_id


def stop_hub(**stop: Any) -> MockConfigEntry:
    """A hub with a single stop whose settings differ by `stop`."""
    return hub_entry({SUBENTRY_ID: {**STOP_DATA, **stop}})


def alexanderplatz_hub(**stop: Any) -> MockConfigEntry:
    """A hub with S+U Alexanderplatz Bhf as its single stop."""
    return stop_hub(
        **{
            CONF_DEPARTURES_STOP_ID: ALEXANDERPLATZ_ID,
            CONF_DEPARTURES_NAME: ALEXANDERPLATZ_NAME,
            **stop,
        }
    )


def mock_recorded_departures(
    aioclient_mock: AiohttpClientMocker, stop_id: str = STOP_ID
) -> list[Any]:
    """Answer departure requests for `stop_id` as the API did, and return those."""
    response = fixture(f"departures_{stop_id}")
    aioclient_mock.get(f"{ENDPOINT}/stops/{stop_id}/departures", json=response)
    departures: list[Any] = response["departures"]
    return departures


def lines_of(departures: list[Any]) -> list[tuple[str, str]]:
    """The line and time of API departures, as a sensor shows them."""
    return [(d["line"]["name"], d["when"][11:16]) for d in departures]


def shown_lines(hass: HomeAssistant, entity_id: str) -> list[tuple[str, str]]:
    """The line and time of the departures a sensor shows."""
    state = hass.states.get(entity_id)
    assert state is not None
    return [(d["line_name"], d["time"]) for d in state.attributes["departures"]]


async def update(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, delta: timedelta
) -> None:
    """Let `delta` pass, so the sensors poll the API."""
    freezer.tick(delta)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_sensor_of_stop(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    departures = mock_recorded_departures(aioclient_mock)

    entity_id = await setup_hub(hass, config_entry)

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "Next S42 at 22:39"
    assert state.attributes[ATTR_ICON] == "mdi:subway-variant"
    assert state.attributes[ATTR_FRIENDLY_NAME] == f"{STOP_NAME} Departures"
    assert shown_lines(hass, entity_id) == lines_of(departures)
    # One of the buses replacing the M1 tram.
    assert state.attributes["departures"][3] == {
        "line_name": "M1",
        "line_type": "bus",
        "time": "22:41",
        "timestamp": datetime.fromisoformat("2026-12-06T22:41:00+01:00"),
        "direction": "Ersatzverkehr Schönhauser Allee/Bornholmer Str.",
        "color": "#A5027D",
        "text_color": None,
        "cancelled": False,
        "delay": 0,
        "warnings": [
            {"id": "368321", "summary": "Replacement Service"},
            {"id": "377804", "summary": "Elevator out of service"},
        ],
        "walking_time": 1,
        "platform": None,
        "planned_platform": None,
        "other_stop_name": None,
    }


@pytest.mark.parametrize("expected_lingering_timers", [LAST_STOP_REMOVAL_LEAVES_TIMER])
async def test_device_of_stop(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    mock_departures(aioclient_mock, [])

    entity_id = await setup_hub(hass, config_entry)

    entity = er.async_get(hass).async_get(entity_id)
    assert entity is not None
    assert entity.config_subentry_id == SUBENTRY_ID
    assert entity.device_id is not None
    device = dr.async_get(hass).async_get(entity.device_id)
    assert isinstance(device, dr.DeviceEntry)
    assert device.identifiers == {(DOMAIN, SUBENTRY_ID)}
    assert device.name == STOP_NAME
    assert device.entry_type is dr.DeviceEntryType.SERVICE

    # The device belongs to the stop, so it goes when the stop is removed.
    assert hass.config_entries.async_remove_subentry(config_entry, SUBENTRY_ID)
    await hass.async_block_till_done()
    assert dr.async_get(hass).async_get(device.id) is None


async def test_departures_request(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_departures(aioclient_mock, [])
    entry = hub_entry(
        {
            SUBENTRY_ID: {
                **STOP_DATA,
                CONF_DEPARTURES_WALKING_TIME: 5,
                CONF_DEPARTURES_DURATION: 30,
                CONF_TYPE_BUS: False,
            }
        },
        options={**HUB_OPTIONS, CONF_API_MAX_RESULTS: 10},
    )

    await setup_hub(hass, entry)

    [(_, url, _, _)] = aioclient_mock.mock_calls
    assert url.path == f"/stops/{STOP_ID}/departures"
    assert url.query == {
        # Departures that cannot be reached on foot anymore are left out.
        "when": at(5),
        "results": "10",
        "duration": "30",
        "suburban": "true",
        "subway": "true",
        "tram": "true",
        "bus": "false",
        "ferry": "true",
        "express": "true",
        "regional": "true",
    }


async def test_walking_time_of_zero(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_departures(aioclient_mock, [])

    await setup_hub(hass, stop_hub(**{CONF_DEPARTURES_WALKING_TIME: 0}))

    assert aioclient_mock.mock_calls[0][1].query["when"] == NOW


async def test_no_departures(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    mock_departures(aioclient_mock, [])

    entity_id = await setup_hub(hass, config_entry)

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "N/A"
    assert state.attributes[ATTR_ICON] == DEFAULT_ICON
    assert state.attributes["departures"] == []


async def test_response_without_departures(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The API was not seen to answer like this, the sensor copes with it all
    # the same.
    aioclient_mock.get(DEPARTURES_URL, json={})

    entity_id = await setup_hub(hass, config_entry)

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "N/A"
    assert f"No departures found for {STOP_ID}" in caplog.text


async def test_direction_filter(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    for direction in (BORNHOLMER_ID, PANKOW_ID):
        aioclient_mock.get(
            DEPARTURES_URL,
            params={"direction": direction},
            json=fixture(f"departures_{STOP_ID}_direction_{direction}"),
        )
    entry = stop_hub(**{CONF_DEPARTURES_DIRECTION: [BORNHOLMER_ID, PANKOW_ID]})

    entity_id = await setup_hub(hass, entry)

    # One request per direction, merged in order of time and with the S8, which
    # passes both directions, only once.
    assert [call[1].query["direction"] for call in aioclient_mock.mock_calls] == [
        BORNHOLMER_ID,
        PANKOW_ID,
    ]
    assert shown_lines(hass, entity_id) == [
        ("S8", "22:41"),
        ("U2", "22:41"),
        ("U2", "22:47"),
    ]


async def test_direction_filter_fails_with_any_direction(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(
        DEPARTURES_URL,
        params={"direction": BORNHOLMER_ID},
        json=fixture(f"departures_{STOP_ID}_direction_{BORNHOLMER_ID}"),
    )
    aioclient_mock.get(
        DEPARTURES_URL,
        params={"direction": PANKOW_ID},
        status=HTTPStatus.SERVICE_UNAVAILABLE,
    )
    entry = stop_hub(**{CONF_DEPARTURES_DIRECTION: [BORNHOLMER_ID, PANKOW_ID]})

    entity_id = await setup_hub(hass, entry)

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE


async def test_excluded_lines(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    departures = mock_recorded_departures(aioclient_mock)
    entry = stop_hub(**{CONF_DEPARTURES_EXCLUDED_LINES: ["S41", "M1"]})

    entity_id = await setup_hub(hass, entry)

    assert shown_lines(hass, entity_id) == lines_of(
        [d for d in departures if d["line"]["name"] not in ("S41", "M1")]
    )


async def test_excluded_stops(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    departures = mock_recorded_departures(aioclient_mock, ALEXANDERPLATZ_ID)
    # The stop flow offers the stations its stop search finds to be excluded.
    entry = alexanderplatz_hub(**{CONF_DEPARTURES_EXCLUDED_STOPS: [MEMHARDSTR_ID]})

    entity_id = await setup_hub(hass, entry)

    assert shown_lines(hass, entity_id) == lines_of(
        [d for d in departures if d["stop"]["station"]["id"] != MEMHARDSTR_ID]
    )


async def test_excluded_platform(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    departures = mock_recorded_departures(aioclient_mock, ALEXANDERPLATZ_ID)
    # A stop can also be excluded by the id of one of its platforms, which the
    # API gives as the stop of each departure.
    entry = alexanderplatz_hub(
        **{CONF_DEPARTURES_EXCLUDED_STOPS: [GONTARDSTR_PLATFORM_ID]}
    )

    entity_id = await setup_hub(hass, entry)

    assert shown_lines(hass, entity_id) == lines_of(
        [d for d in departures if d["stop"]["id"] != GONTARDSTR_PLATFORM_ID]
    )
    # Only that platform is excluded, not its station: the departures from the
    # other platform of the station are still shown.
    state = hass.states.get(entity_id)
    assert state is not None
    assert [
        (d["line_name"], d["time"])
        for d in state.attributes["departures"]
        if d["other_stop_name"] == GONTARDSTR_NAME
    ] == lines_of(
        [d for d in departures if d["stop"]["id"] == GONTARDSTR_OTHER_PLATFORM_ID]
    )


async def test_departure_from_nearby_stop(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_recorded_departures(aioclient_mock, ALEXANDERPLATZ_ID)

    entity_id = await setup_hub(hass, alexanderplatz_hub())

    # Departures from the stations next to the stop name the station they
    # leave from. The U2 departures are buses replacing it at night, as their
    # warning says, which leave from the bus stops at Memhardstr.
    state = hass.states.get(entity_id)
    assert state is not None
    assert [
        (d["line_name"], d["other_stop_name"])
        for d in state.attributes["departures"][:4]
    ] == [
        ("U2", MEMHARDSTR_NAME),
        ("U2", MEMHARDSTR_NAME),
        ("M4", GONTARDSTR_NAME),
        ("S7", None),
    ]


async def test_official_line_colors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_departures(aioclient_mock, [departure("U2")])

    entity_id = await setup_hub(hass, stop_hub(**{CONF_SHOW_API_LINE_COLORS: True}))

    state = hass.states.get(entity_id)
    assert state is not None
    [shown] = state.attributes["departures"]
    assert (shown["color"], shown["text_color"]) == ("#e75313", "#fff")


async def test_polls_api(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_departures(aioclient_mock, [departure("U2", 5)])
    entity_id = await setup_hub(hass, config_entry)
    assert aioclient_mock.call_count == 1

    aioclient_mock.clear_requests()
    mock_departures(aioclient_mock, [departure("U2", 8)])
    await update(hass, freezer, SCAN_INTERVAL)

    assert aioclient_mock.call_count == 1
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "Next U2 at 22:47"


async def test_fallback_while_api_is_down(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_departures(
        aioclient_mock,
        [departure("U2", 5), departure("U2", 15), departure("U2", 25)],
    )
    entity_id = await setup_hub(hass, config_entry)
    aioclient_mock.clear_requests()
    aioclient_mock.get(DEPARTURES_URL, status=HTTPStatus.SERVICE_UNAVAILABLE)

    # Within the fallback time, the departures that have not left yet stay.
    await update(hass, freezer, timedelta(minutes=10))
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "Next U2 at 22:54"
    assert shown_lines(hass, entity_id) == [("U2", "22:54"), ("U2", "23:04")]

    # After it, the sensor is unavailable.
    await update(hass, freezer, timedelta(minutes=6))
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE

    # Until the API answers again.
    aioclient_mock.clear_requests()
    mock_departures(aioclient_mock, [departure("U2", 25)])
    await update(hass, freezer, SCAN_INTERVAL)
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "Next U2 at 23:04"


async def test_fallback_ends_with_last_departure(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_departures(aioclient_mock, [departure("U2", 1)])
    entity_id = await setup_hub(hass, config_entry)
    aioclient_mock.clear_requests()
    aioclient_mock.get(DEPARTURES_URL, status=HTTPStatus.SERVICE_UNAVAILABLE)

    await update(hass, freezer, SCAN_INTERVAL)

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE


async def test_fallback_turned_off(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_departures(aioclient_mock, [departure("U2", 15)])
    entry = hub_entry(options={**HUB_OPTIONS, CONF_FALLBACK_TIME: 0})
    entity_id = await setup_hub(hass, entry)
    aioclient_mock.clear_requests()
    aioclient_mock.get(DEPARTURES_URL, status=HTTPStatus.SERVICE_UNAVAILABLE)

    await update(hass, freezer, SCAN_INTERVAL)

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE


async def test_unknown_stop(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
) -> None:
    mock_unknown_stop(aioclient_mock)

    entity_id = await setup_hub(hass, config_entry)

    # Retrying does not help, so a repair issue asks to fix the stop.
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE
    issue = issue_registry.async_get_issue(DOMAIN, STOP_NOT_FOUND_ISSUE)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.ERROR
    assert not issue.is_fixable
    assert issue.translation_key == ISSUE_STOP_NOT_FOUND
    assert issue.translation_placeholders == {"name": STOP_NAME, "stop_id": STOP_ID}

    # It goes once the API knows the stop again.
    aioclient_mock.clear_requests()
    mock_departures(aioclient_mock, [departure("U2", 5)])
    await update(hass, freezer, SCAN_INTERVAL)

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "Next U2 at 22:44"
    assert issue_registry.async_get_issue(DOMAIN, STOP_NOT_FOUND_ISSUE) is None


@pytest.mark.parametrize("expected_lingering_timers", [LAST_STOP_REMOVAL_LEAVES_TIMER])
async def test_unknown_stop_removed(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    issue_registry: ir.IssueRegistry,
) -> None:
    mock_unknown_stop(aioclient_mock)
    await setup_hub(hass, config_entry)
    assert issue_registry.async_get_issue(DOMAIN, STOP_NOT_FOUND_ISSUE) is not None

    # Removing the stop, as the issue asks, also removes the issue.
    assert hass.config_entries.async_remove_subentry(config_entry, SUBENTRY_ID)
    await hass.async_block_till_done()

    assert issue_registry.async_get_issue(DOMAIN, STOP_NOT_FOUND_ISSUE) is None


async def test_yaml_stop(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    issue_registry: ir.IssueRegistry,
) -> None:
    departures = mock_recorded_departures(aioclient_mock)
    config = {
        "platform": DOMAIN,
        "departures": [
            {
                "name": YAML_NAME,
                "stop_id": int(STOP_ID),
                "excluded_lines": ["S42"],
            }
        ],
    }

    assert await async_setup_component(hass, "sensor", {"sensor": [config]})
    await hass.async_block_till_done()

    state = hass.states.get(YAML_ENTITY_ID)
    assert state is not None
    assert state.state == "Next S41 at 22:39"
    assert state.attributes[ATTR_FRIENDLY_NAME] == YAML_NAME
    assert shown_lines(hass, YAML_ENTITY_ID) == lines_of(
        [d for d in departures if d["line"]["name"] != "S42"]
    )
    entity = er.async_get(hass).async_get(YAML_ENTITY_ID)
    assert entity is not None
    assert entity.unique_id == f"stop_{STOP_ID}_{YAML_NAME}_departures"
    assert entity.device_id is None
    assert not issue_registry.issues


async def test_yaml_stop_with_trailing_comma(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(
        DEPARTURES_URL,
        params={"direction": BORNHOLMER_ID},
        json=fixture(f"departures_{STOP_ID}_direction_{BORNHOLMER_ID}"),
    )
    # How the API answers an empty direction.
    aioclient_mock.get(
        DEPARTURES_URL,
        params={"direction": ""},
        status=HTTPStatus.INTERNAL_SERVER_ERROR,
        json=fixture("departures_empty_direction"),
    )
    config = {
        "platform": DOMAIN,
        "departures": [
            {
                "name": YAML_NAME,
                "stop_id": int(STOP_ID),
                "direction": f"{BORNHOLMER_ID},",
            }
        ],
    }

    assert await async_setup_component(hass, "sensor", {"sensor": [config]})
    await hass.async_block_till_done()

    # The empty direction after the comma is left out.
    assert [call[1].query["direction"] for call in aioclient_mock.mock_calls] == [
        BORNHOLMER_ID
    ]
    assert shown_lines(hass, YAML_ENTITY_ID) == [("S8", "22:41")]


async def test_yaml_stop_with_comma_separated_lists(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    issue_registry: ir.IssueRegistry,
) -> None:
    aioclient_mock.get(
        DEPARTURES_URL,
        params={"direction": PANKOW_ID},
        json=fixture(f"departures_{STOP_ID}_direction_{PANKOW_ID}"),
    )
    mock_departures(aioclient_mock, [], stop_id=ALEXANDERPLATZ_ID)
    config = {
        "platform": DOMAIN,
        "departures": [
            {
                "name": YAML_NAME,
                "stop_id": int(STOP_ID),
                "excluded_lines": "S8,M1",
                "direction": PANKOW_ID,
            },
            {
                "name": "S+U Alexanderplatz",
                "stop_id": int(ALEXANDERPLATZ_ID),
                "excluded_stops": [MEMHARDSTR_ID, "900100026"],
            },
        ],
    }

    assert await async_setup_component(hass, "sensor", {"sensor": [config]})
    await hass.async_block_till_done()

    # The comma-separated form still works.
    assert shown_lines(hass, YAML_ENTITY_ID) == [("U2", "22:41"), ("U2", "22:47")]
    # But a repair issue names the stops and options to change.
    issue = issue_registry.async_get_issue(DOMAIN, ISSUE_YAML_CSV_LISTS)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.translation_placeholders == {
        "stops": YAML_NAME,
        "options": CONF_DEPARTURES_EXCLUDED_LINES,
    }
