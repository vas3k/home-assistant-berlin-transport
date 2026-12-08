"""Tests for adding and editing hubs and their stops."""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

import pytest
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.berlin_transport.config_flow import (
    CONF_ALLOW_SHARED_ENDPOINT,
    CONF_CHECK_REACHABLE,
    CONF_ENDPOINT_CHECKS,
    CONF_SEARCH,
    CONF_SELECTED_STOPS,
)
from custom_components.berlin_transport.const import (
    CONF_API_ENDPOINT,
    CONF_API_MAX_RESULTS,
    CONF_DEPARTURES_DIRECTION,
    CONF_DEPARTURES_DURATION,
    CONF_DEPARTURES_EXCLUDED_LINES,
    CONF_DEPARTURES_EXCLUDED_STOPS,
    CONF_DEPARTURES_NAME,
    CONF_DEPARTURES_STOP_ID,
    CONF_DEPARTURES_WALKING_TIME,
    CONF_FALLBACK_TIME,
    CONF_SELECTED_STOP,
    CONF_SHOW_API_LINE_COLORS,
    CONF_STOP_NAMES,
    CONF_TYPE_TRAM,
    CONF_UNIQUE_ID,
    DOMAIN,
    SUBENTRY_TYPE_STOP,
)

from .common import (
    ALEXANDERPLATZ_ID,
    ALEXANDERPLATZ_NAME,
    BORNHOLMER_ID,
    BORNHOLMER_NAME,
    ENDPOINT,
    FIXTURES,
    HUB_OPTIONS,
    OTHER_ENDPOINT,
    PANKOW_ID,
    PANKOW_NAME,
    STOP_DATA,
    STOP_ID,
    STOP_NAME,
    SUBENTRY_ID,
    UNKNOWN_STOP_ID,
    hub_entry,
    mock_search,
    mock_stop,
    mock_unknown_stop,
)

STOP_LABEL = f"{STOP_NAME} [{STOP_ID}]"
PANKOW_LABEL = f"{PANKOW_NAME} [{PANKOW_ID}]"
PANKOW_KIRCHE_ID = "900130013"
# A station next to S+U Schönhauser Allee.
BORNHOLMER_STR_ID = "900110007"
BORNHOLMER_STR_NAME = "Schönhauser Allee/Bornholmer Str. (Berlin)"
# The stops among the results of the stop search for "Schönhauser", which also
# finds points of interest. The API returns them all as stations.
SCHOENHAUSER_STOPS = [
    STOP_LABEL,
    f"{BORNHOLMER_STR_NAME} [{BORNHOLMER_STR_ID}]",
    "Schönhauser Str./Kirchstr. (Berlin) [900132523]",
    "Hohenschönhauser Str. (Berlin) [900150011]",
    "S Hohenschönhausen Bhf (Berlin) [900152001]",
    "Alt-Hohenschönhausen (Berlin) [900150020]",
]
# The names of the lines of S+U Schönhauser Allee, in the order of the API,
# which lists some more than once: the variants of some S-Bahn lines, and
# the M1, S41 and S42 again for the buses replacing them.
STOP_LINES = ["S2", "S8", "S41", "S42", "S85", "U2", "M1", "N2"]
# How the API answers a path it does not have, e.g. behind an endpoint
# configured with a wrong path.
NOT_THE_API = {
    "status": HTTPStatus.NOT_FOUND,
    "text": (FIXTURES / "unknown_route.html").read_text(encoding="utf-8"),
    "headers": {"content-type": "text/html; charset=utf-8"},
}


def label_and_value(stop_id: str, name: str) -> dict[str, str]:
    """A stop as a page with a list of stops offers it."""
    return {"value": stop_id, "label": f"{name} [{stop_id}]"}


def select_options(result: Mapping[str, Any], key: str) -> list[Any]:
    """The options of the select field `key` of a form."""
    schema = result["data_schema"]
    assert schema is not None
    field = next(field for field in schema.schema if field == key)
    options: list[Any] = schema.schema[field].config["options"]
    return options


def suggested_value(result: Mapping[str, Any], key: str) -> Any:
    """The value a form suggests for the field `key`."""
    schema = result["data_schema"]
    assert schema is not None
    field = next(field for field in schema.schema if field == key)
    return (field.description or {}).get("suggested_value")


# The hub


async def test_create_hub(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_search(aioclient_mock, "Berlin", OTHER_ENDPOINT)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_API_ENDPOINT: f" {OTHER_ENDPOINT}/ ",
            CONF_API_MAX_RESULTS: 10,
            CONF_FALLBACK_TIME: 0,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == OTHER_ENDPOINT
    assert result["data"] == {}
    # The endpoint checks are not stored.
    assert result["options"] == {
        CONF_API_ENDPOINT: OTHER_ENDPOINT,
        CONF_API_MAX_RESULTS: 10,
        CONF_FALLBACK_TIME: 0,
    }
    # The endpoint was checked with a stop search.
    [(_, url, _, _)] = aioclient_mock.mock_calls
    assert url.path == "/locations"
    assert url.query == {"query": "Berlin", "results": "1"}


@pytest.mark.parametrize(
    "existing_options",
    [
        HUB_OPTIONS,
        # Hubs created before the endpoint was stored use the default one.
        {},
    ],
)
async def test_create_hub_for_endpoint_in_use(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    existing_options: dict[str, Any],
) -> None:
    hub_entry(options=existing_options).add_to_hass(hass)
    mock_search(aioclient_mock, "Berlin")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_ENDPOINT: f"{ENDPOINT}/"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_API_ENDPOINT: "endpoint_in_use"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_API_ENDPOINT: ENDPOINT,
            CONF_ENDPOINT_CHECKS: {
                CONF_CHECK_REACHABLE: True,
                CONF_ALLOW_SHARED_ENDPOINT: True,
            },
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(hass.config_entries.async_entries(DOMAIN)) == 2


@pytest.mark.parametrize(
    "response",
    [
        {"status": HTTPStatus.SERVICE_UNAVAILABLE},
        NOT_THE_API,
    ],
    ids=["unavailable", "not_the_api"],
)
async def test_create_hub_for_unreachable_endpoint(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    response: dict[str, Any],
) -> None:
    aioclient_mock.get(f"{OTHER_ENDPOINT}/locations", **response)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_ENDPOINT: OTHER_ENDPOINT}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    aioclient_mock.clear_requests()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_API_ENDPOINT: OTHER_ENDPOINT,
            CONF_ENDPOINT_CHECKS: {
                CONF_CHECK_REACHABLE: False,
                CONF_ALLOW_SHARED_ENDPOINT: False,
            },
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_API_ENDPOINT] == OTHER_ENDPOINT
    assert aioclient_mock.call_count == 0


# The options of a hub


async def test_change_endpoint(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    mock_search(aioclient_mock, "Berlin", OTHER_ENDPOINT)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {**HUB_OPTIONS, CONF_API_ENDPOINT: f"{OTHER_ENDPOINT}/"},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {**HUB_OPTIONS, CONF_API_ENDPOINT: OTHER_ENDPOINT}
    # The hub was titled after its endpoint, so it follows it.
    assert config_entry.title == OTHER_ENDPOINT
    assert aioclient_mock.call_count == 1


async def test_change_endpoint_of_renamed_hub(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    entry = hub_entry(title="VBB")
    entry.add_to_hass(hass)
    mock_search(aioclient_mock, "Berlin", OTHER_ENDPOINT)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**HUB_OPTIONS, CONF_API_ENDPOINT: OTHER_ENDPOINT}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_API_ENDPOINT] == OTHER_ENDPOINT
    assert entry.title == "VBB"


async def test_change_options_while_api_is_down(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    # An unchanged endpoint is not checked.
    aioclient_mock.get(f"{ENDPOINT}/locations", status=HTTPStatus.BAD_GATEWAY)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**HUB_OPTIONS, CONF_FALLBACK_TIME: 30}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_FALLBACK_TIME] == 30
    assert config_entry.title == ENDPOINT
    assert aioclient_mock.call_count == 0


async def test_change_to_endpoint_in_use(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    other_hub = hub_entry(
        options={**HUB_OPTIONS, CONF_API_ENDPOINT: OTHER_ENDPOINT},
        title=OTHER_ENDPOINT,
    )
    other_hub.add_to_hass(hass)
    mock_search(aioclient_mock, "Berlin", OTHER_ENDPOINT)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**HUB_OPTIONS, CONF_API_ENDPOINT: OTHER_ENDPOINT}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_API_ENDPOINT: "endpoint_in_use"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **HUB_OPTIONS,
            CONF_API_ENDPOINT: OTHER_ENDPOINT,
            CONF_ENDPOINT_CHECKS: {
                CONF_CHECK_REACHABLE: True,
                CONF_ALLOW_SHARED_ENDPOINT: True,
            },
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_API_ENDPOINT] == OTHER_ENDPOINT


async def test_change_to_unreachable_endpoint(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(f"{OTHER_ENDPOINT}/locations", **NOT_THE_API)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**HUB_OPTIONS, CONF_API_ENDPOINT: OTHER_ENDPOINT}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert config_entry.options == HUB_OPTIONS


# Adding a stop


async def start_stop_flow(
    hass: HomeAssistant, entry: MockConfigEntry
) -> SubentryFlowResult:
    """Start adding a stop to `entry`."""
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_STOP), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


async def test_add_stop(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    mock_search(aioclient_mock, "Schönhauser")
    mock_search(aioclient_mock, "Pankow")
    mock_stop(aioclient_mock, BORNHOLMER_ID)
    mock_stop(aioclient_mock, STOP_ID)
    result = await start_stop_flow(hass, config_entry)
    subentries = hass.config_entries.subentries

    # Search the stop and pick it from the stops found.
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SEARCH: "Schönhauser"}
    )
    assert result["step_id"] == "stop"
    assert select_options(result, CONF_SELECTED_STOP) == SCHOENHAUSER_STOPS
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SELECTED_STOP: STOP_LABEL}
    )

    # Search direction stops and add two of them.
    assert result["step_id"] == CONF_DEPARTURES_DIRECTION
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_DIRECTION: [], CONF_SEARCH: "Pankow"}
    )
    assert result["step_id"] == "direction_results"
    # Most stops are stations, but some are stops of their own.
    options = select_options(result, CONF_SELECTED_STOPS)
    assert label_and_value(PANKOW_ID, PANKOW_NAME) in options
    assert label_and_value("900215349", "Groß Pankow, B 189") in options
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SELECTED_STOPS: [PANKOW_ID, PANKOW_KIRCHE_ID]}
    )
    assert result["step_id"] == CONF_DEPARTURES_DIRECTION
    assert select_options(result, CONF_DEPARTURES_DIRECTION) == [
        label_and_value(PANKOW_ID, PANKOW_NAME),
        label_and_value(PANKOW_KIRCHE_ID, "Pankow Kirche (Berlin)"),
    ]

    # Remove one of them again and type in the id of another, which is shown
    # with its name.
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_DIRECTION: [PANKOW_ID, BORNHOLMER_ID]}
    )
    assert result["step_id"] == CONF_DEPARTURES_DIRECTION
    assert select_options(result, CONF_DEPARTURES_DIRECTION) == [
        label_and_value(PANKOW_ID, PANKOW_NAME),
        label_and_value(BORNHOLMER_ID, BORNHOLMER_NAME),
    ]
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_DIRECTION: [PANKOW_ID, BORNHOLMER_ID]}
    )

    # Stops to ignore are searched the same way.
    assert result["step_id"] == CONF_DEPARTURES_EXCLUDED_STOPS
    result = await subentries.async_configure(
        result["flow_id"],
        {CONF_DEPARTURES_EXCLUDED_STOPS: [], CONF_SEARCH: "Schönhauser"},
    )
    assert result["step_id"] == "excluded_stops_results"
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SELECTED_STOPS: [BORNHOLMER_STR_ID]}
    )
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_EXCLUDED_STOPS: [BORNHOLMER_STR_ID]}
    )

    # The lines of the stop are offered to be ignored.
    assert result["step_id"] == "details"
    assert select_options(result, CONF_DEPARTURES_EXCLUDED_LINES) == STOP_LINES
    result = await subentries.async_configure(
        result["flow_id"],
        {CONF_DEPARTURES_EXCLUDED_LINES: ["S41"], CONF_DEPARTURES_WALKING_TIME: 0},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == STOP_LABEL
    expected = {
        **STOP_DATA,
        CONF_DEPARTURES_DIRECTION: [PANKOW_ID, BORNHOLMER_ID],
        CONF_DEPARTURES_EXCLUDED_STOPS: [BORNHOLMER_STR_ID],
        CONF_DEPARTURES_EXCLUDED_LINES: ["S41"],
        CONF_DEPARTURES_WALKING_TIME: 0,
        # Only the names of the stops that were kept are stored.
        CONF_STOP_NAMES: {
            PANKOW_ID: PANKOW_NAME,
            BORNHOLMER_ID: BORNHOLMER_NAME,
            BORNHOLMER_STR_ID: BORNHOLMER_STR_NAME,
        },
    }
    assert result["data"] == expected
    [subentry] = [
        subentry
        for subentry in config_entry.subentries.values()
        if subentry.subentry_id != SUBENTRY_ID
    ]
    assert subentry.subentry_type == SUBENTRY_TYPE_STOP
    assert subentry.title == STOP_LABEL
    assert subentry.data == expected


async def test_add_stop_without_filters(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    mock_search(aioclient_mock, "Schönhauser")
    # The lines are only offered if the API answers.
    aioclient_mock.get(f"{ENDPOINT}/stops/{STOP_ID}", status=HTTPStatus.BAD_GATEWAY)
    result = await start_stop_flow(hass, config_entry)
    subentries = hass.config_entries.subentries

    result = await subentries.async_configure(
        result["flow_id"], {CONF_SEARCH: "Schönhauser"}
    )
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SELECTED_STOP: STOP_LABEL}
    )
    result = await subentries.async_configure(result["flow_id"], {})
    assert result["step_id"] == CONF_DEPARTURES_EXCLUDED_STOPS
    result = await subentries.async_configure(result["flow_id"], {})
    assert result["step_id"] == "details"
    assert select_options(result, CONF_DEPARTURES_EXCLUDED_LINES) == []
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_DURATION: 30}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {**STOP_DATA, CONF_DEPARTURES_DURATION: 30}


@pytest.mark.parametrize(
    ("query", "errors"),
    [
        # Addresses and points of interest are no stops.
        ("Schönhauser Allee 80", {CONF_SEARCH: "no_stops_found"}),
        ("Pankow", {"base": "cannot_connect"}),
    ],
)
async def test_search_stop_errors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    query: str,
    errors: dict[str, str],
) -> None:
    mock_search(aioclient_mock, "Schönhauser Allee 80")
    aioclient_mock.get(f"{ENDPOINT}/locations", status=HTTPStatus.SERVICE_UNAVAILABLE)
    result = await start_stop_flow(hass, config_entry)

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_SEARCH: query}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == errors


async def test_search_direction_errors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    mock_search(aioclient_mock, "Schönhauser")
    mock_search(aioclient_mock, "Schönhauser Allee 80")
    aioclient_mock.get(f"{ENDPOINT}/locations", status=HTTPStatus.BAD_GATEWAY)
    subentries = hass.config_entries.subentries
    result = await start_stop_flow(hass, config_entry)
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SEARCH: "Schönhauser"}
    )
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SELECTED_STOP: STOP_LABEL}
    )

    result = await subentries.async_configure(
        result["flow_id"],
        {CONF_DEPARTURES_DIRECTION: [], CONF_SEARCH: "Schönhauser Allee 80"},
    )
    assert result["step_id"] == CONF_DEPARTURES_DIRECTION
    assert result["errors"] == {CONF_SEARCH: "no_stops_found"}
    # The search is kept, so it can be corrected.
    assert suggested_value(result, CONF_SEARCH) == "Schönhauser Allee 80"

    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_DIRECTION: [], CONF_SEARCH: "Pankow"}
    )
    assert result["step_id"] == CONF_DEPARTURES_DIRECTION
    assert result["errors"] == {"base": "cannot_connect"}


async def test_typed_stop_the_api_does_not_know(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    unknown = UNKNOWN_STOP_ID
    mock_search(aioclient_mock, "Schönhauser")
    mock_search(aioclient_mock, "Schönhauser Allee 80")
    mock_unknown_stop(aioclient_mock, unknown)
    subentries = hass.config_entries.subentries
    result = await start_stop_flow(hass, config_entry)
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SEARCH: "Schönhauser"}
    )
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SELECTED_STOP: STOP_LABEL}
    )

    # A typed stop id without a name is kept, and shown as the bare id.
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_DIRECTION: [unknown]}
    )
    assert result["step_id"] == CONF_DEPARTURES_DIRECTION
    assert select_options(result, CONF_DEPARTURES_DIRECTION) == [
        {"value": unknown, "label": unknown},
    ]

    # Its name is only looked up once, not again on every page it is shown on.
    result = await subentries.async_configure(
        result["flow_id"],
        {CONF_DEPARTURES_DIRECTION: [unknown], CONF_SEARCH: "Schönhauser Allee 80"},
    )
    assert result["errors"] == {CONF_SEARCH: "no_stops_found"}
    lookups = [
        call
        for call in aioclient_mock.mock_calls
        if call[1].path == f"/stops/{unknown}"
    ]
    assert len(lookups) == 1

    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_DIRECTION: [unknown]}
    )
    assert result["step_id"] == CONF_DEPARTURES_EXCLUDED_STOPS


# Reconfiguring a stop


async def test_reconfigure_stop(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    stored = {
        **STOP_DATA,
        CONF_UNIQUE_ID: "entity_of_old_entry",
        CONF_DEPARTURES_DIRECTION: [PANKOW_ID],
        CONF_STOP_NAMES: {PANKOW_ID: PANKOW_NAME},
        # M10 does not stop here.
        CONF_DEPARTURES_EXCLUDED_LINES: ["S41", "M10"],
        CONF_DEPARTURES_DURATION: 30,
    }
    entry = hub_entry({SUBENTRY_ID: stored})
    entry.add_to_hass(hass)
    mock_search(aioclient_mock, "Alexanderplatz")
    mock_search(aioclient_mock, "Schönhauser")
    mock_stop(aioclient_mock, STOP_ID)
    subentries = hass.config_entries.subentries

    # Reconfiguring starts with the direction filter of the stop.
    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_STOP),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": SUBENTRY_ID},
    )
    assert result["step_id"] == CONF_DEPARTURES_DIRECTION
    assert suggested_value(result, CONF_DEPARTURES_DIRECTION) == [PANKOW_ID]
    assert select_options(result, CONF_DEPARTURES_DIRECTION) == [
        label_and_value(PANKOW_ID, PANKOW_NAME),
    ]

    result = await subentries.async_configure(
        result["flow_id"],
        {CONF_DEPARTURES_DIRECTION: [PANKOW_ID], CONF_SEARCH: "Alexanderplatz"},
    )
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SELECTED_STOPS: [ALEXANDERPLATZ_ID]}
    )
    # Nothing is stored until the flow is done.
    assert entry.subentries[SUBENTRY_ID].data == stored

    result = await subentries.async_configure(
        result["flow_id"],
        {CONF_DEPARTURES_DIRECTION: [PANKOW_ID, ALEXANDERPLATZ_ID]},
    )

    # Ignored stops are searched the same way.
    assert result["step_id"] == CONF_DEPARTURES_EXCLUDED_STOPS
    result = await subentries.async_configure(
        result["flow_id"],
        {CONF_DEPARTURES_EXCLUDED_STOPS: [], CONF_SEARCH: "Schönhauser"},
    )
    assert result["step_id"] == "excluded_stops_results"
    assert [
        option["label"] for option in select_options(result, CONF_SELECTED_STOPS)
    ] == SCHOENHAUSER_STOPS
    result = await subentries.async_configure(
        result["flow_id"], {CONF_SELECTED_STOPS: [BORNHOLMER_STR_ID]}
    )
    assert result["step_id"] == CONF_DEPARTURES_EXCLUDED_STOPS
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_EXCLUDED_STOPS: [BORNHOLMER_STR_ID]}
    )

    # Ignored lines stay on offer, even if the API does not list them.
    assert result["step_id"] == "details"
    assert select_options(result, CONF_DEPARTURES_EXCLUDED_LINES) == [
        *STOP_LINES,
        "M10",
    ]
    assert suggested_value(result, CONF_DEPARTURES_DURATION) == 30

    # Clearing the duration leaves it out of the input.
    result = await subentries.async_configure(
        result["flow_id"],
        {CONF_DEPARTURES_EXCLUDED_LINES: ["S41"], CONF_SHOW_API_LINE_COLORS: True},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    expected = {**stored}
    del expected[CONF_DEPARTURES_DURATION]
    expected.update(
        {
            CONF_DEPARTURES_DIRECTION: [PANKOW_ID, ALEXANDERPLATZ_ID],
            CONF_DEPARTURES_EXCLUDED_STOPS: [BORNHOLMER_STR_ID],
            CONF_STOP_NAMES: {
                PANKOW_ID: PANKOW_NAME,
                ALEXANDERPLATZ_ID: ALEXANDERPLATZ_NAME,
                BORNHOLMER_STR_ID: BORNHOLMER_STR_NAME,
            },
            CONF_DEPARTURES_EXCLUDED_LINES: ["S41"],
            CONF_SHOW_API_LINE_COLORS: True,
        }
    )
    subentry = entry.subentries[SUBENTRY_ID]
    assert subentry.data == expected
    # The stop itself cannot be changed.
    assert subentry.data[CONF_DEPARTURES_STOP_ID] == STOP_ID
    assert subentry.data[CONF_DEPARTURES_NAME] == STOP_NAME
    assert subentry.title == STOP_LABEL


async def test_reconfigure_stop_of_older_version(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # A stop saved before the names of the stops in its lists were stored, as
    # the migration from version 2 leaves it.
    stored = {
        **STOP_DATA,
        CONF_DEPARTURES_DIRECTION: [PANKOW_ID],
        CONF_DEPARTURES_EXCLUDED_STOPS: [BORNHOLMER_STR_ID],
    }
    del stored[CONF_STOP_NAMES]
    entry = hub_entry({SUBENTRY_ID: stored})
    entry.add_to_hass(hass)
    for stop_id in (PANKOW_ID, BORNHOLMER_STR_ID, STOP_ID):
        mock_stop(aioclient_mock, stop_id)
    subentries = hass.config_entries.subentries

    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_STOP),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": SUBENTRY_ID},
    )

    # The names are looked up, and shown on both pages.
    assert result["step_id"] == CONF_DEPARTURES_DIRECTION
    assert select_options(result, CONF_DEPARTURES_DIRECTION) == [
        label_and_value(PANKOW_ID, PANKOW_NAME),
    ]
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_DIRECTION: [PANKOW_ID]}
    )
    assert result["step_id"] == CONF_DEPARTURES_EXCLUDED_STOPS
    assert select_options(result, CONF_DEPARTURES_EXCLUDED_STOPS) == [
        label_and_value(BORNHOLMER_STR_ID, BORNHOLMER_STR_NAME),
    ]
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_EXCLUDED_STOPS: [BORNHOLMER_STR_ID]}
    )
    assert result["step_id"] == "details"
    result = await subentries.async_configure(result["flow_id"], {})

    # And stored with the stop.
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries[SUBENTRY_ID].data == {
        **stored,
        CONF_STOP_NAMES: {
            PANKOW_ID: PANKOW_NAME,
            BORNHOLMER_STR_ID: BORNHOLMER_STR_NAME,
        },
    }
    # Each name was looked up once.
    lookups = [
        call[1].path
        for call in aioclient_mock.mock_calls
        if "linesOfStops" not in call[1].query
    ]
    assert sorted(lookups) == [
        f"/stops/{BORNHOLMER_STR_ID}",
        f"/stops/{PANKOW_ID}",
    ]


async def test_reconfigure_stop_changes_duration(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    stored = {**STOP_DATA, CONF_DEPARTURES_DURATION: 30}
    entry = hub_entry({SUBENTRY_ID: stored})
    entry.add_to_hass(hass)
    mock_stop(aioclient_mock, STOP_ID)
    subentries = hass.config_entries.subentries
    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_STOP),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": SUBENTRY_ID},
    )
    result = await subentries.async_configure(result["flow_id"], {})
    result = await subentries.async_configure(result["flow_id"], {})
    assert result["step_id"] == "details"

    # Unlike a cleared duration, a duration in the input is stored.
    result = await subentries.async_configure(
        result["flow_id"], {CONF_DEPARTURES_DURATION: 45}
    )

    assert result["type"] is FlowResultType.ABORT
    assert entry.subentries[SUBENTRY_ID].data == {
        **stored,
        CONF_DEPARTURES_DURATION: 45,
    }


async def test_reconfigure_stop_suggests_stored_settings(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # Settings that differ from the defaults of the form.
    changed = {
        CONF_DEPARTURES_WALKING_TIME: 5,
        CONF_TYPE_TRAM: False,
        CONF_SHOW_API_LINE_COLORS: True,
    }
    entry = hub_entry({SUBENTRY_ID: {**STOP_DATA, **changed}})
    entry.add_to_hass(hass)
    mock_stop(aioclient_mock, STOP_ID)
    subentries = hass.config_entries.subentries
    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_STOP),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": SUBENTRY_ID},
    )
    result = await subentries.async_configure(result["flow_id"], {})
    result = await subentries.async_configure(result["flow_id"], {})
    assert result["step_id"] == "details"

    # The form suggests the stored settings, so they are kept, not reset.
    assert {key: suggested_value(result, key) for key in changed} == changed
