"""Tests for setting up hubs and migrating older config entries."""

import logging
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigSubentry,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.berlin_transport.const import (
    CONF_API_ENDPOINT,
    CONF_DEPARTURES_DIRECTION,
    CONF_DEPARTURES_EXCLUDED_LINES,
    CONF_DEPARTURES_EXCLUDED_STOPS,
    CONF_DEPARTURES_NAME,
    CONF_DEPARTURES_STOP_ID,
    CONF_LIST_OPTIONS,
    CONF_STOP_NAMES,
    CONF_UNIQUE_ID,
    CONFIG_ENTRY_VERSION,
    DEFAULT_API_ENDPOINT,
    DOMAIN,
    LEGACY_CACHE_FILE,
    SUBENTRY_TYPE_STOP,
)

from .common import (
    BORNHOLMER_ID,
    HUB_OPTIONS,
    OTHER_ENDPOINT,
    PANKOW_ID,
    PANKOW_NAME,
    STOP_DATA,
    STOP_ID,
    STOP_NAME,
    SUBENTRY_ID,
    hub_entry,
    mock_any_departures,
)

# Stations next to S+U Pankow and S+U Schönhauser Allee, as found by the stop
# searches for them.
GRANITZSTR_ID = "900130500"
BORNHOLMER_STR_ID = "900110007"


def v1_stop(stop_id: str, name: str, **fields: Any) -> dict[str, Any]:
    """A stop as version 1 stored it, in the data of a config entry of its own.

    These are the fields of the form of its stop flow, and the stop. The form
    had the fields of today's, with the same defaults. Only the options that are
    lists now were optional strings then, which were only stored if filled in,
    and `fields` adds them. Version 1 had no options, the API settings now
    shared by the stops of a hub could not be changed.
    """
    form = {
        key: value
        for key, value in STOP_DATA.items()
        if key not in (*CONF_LIST_OPTIONS, CONF_STOP_NAMES)
    }
    return {
        **form,
        **fields,
        CONF_DEPARTURES_STOP_ID: stop_id,
        CONF_DEPARTURES_NAME: name,
    }


V1_STOP = v1_stop(
    STOP_ID,
    STOP_NAME,
    **{
        CONF_DEPARTURES_DIRECTION: f"{BORNHOLMER_ID},{PANKOW_ID}",
        CONF_DEPARTURES_EXCLUDED_LINES: "S41",
    },
)


def v1_entry(hass: HomeAssistant, data: dict[str, Any]) -> MockConfigEntry:
    """A version 1 entry with the sensor of its stop."""
    title = f"{data[CONF_DEPARTURES_NAME]} [{data[CONF_DEPARTURES_STOP_ID]}]"
    entry = MockConfigEntry(domain=DOMAIN, version=1, data=data, title=title)
    entry.add_to_hass(hass)
    # The sensor of a stop was identified by the id of its entry.
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        entry.entry_id,
        config_entry=entry,
        suggested_object_id=title,
    )
    return entry


def stops_of(entry: ConfigEntry) -> dict[str, ConfigSubentry]:
    """The stops of a hub, keyed by the unique id of their sensor."""
    return {
        subentry.data[CONF_UNIQUE_ID]: subentry
        for subentry in entry.subentries.values()
        if subentry.subentry_type == SUBENTRY_TYPE_STOP
    }


async def test_setup_and_unload(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    mock_any_departures(aioclient_mock)

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.config_entries.async_loaded_entries(DOMAIN) == [config_entry]
    assert len(hass.states.async_entity_ids("sensor")) == 1

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_hub_uses_its_endpoint(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_any_departures(aioclient_mock)
    entry = hub_entry(options={**HUB_OPTIONS, CONF_API_ENDPOINT: OTHER_ENDPOINT})
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    [(_, url, _, _)] = aioclient_mock.mock_calls
    assert str(url).startswith(f"{OTHER_ENDPOINT}/stops/{STOP_ID}/departures")


async def test_hub_reloads_when_changed(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    mock_any_departures(aioclient_mock)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert len(hass.states.async_entity_ids("sensor")) == 1

    # A new stop gets its sensor right away.
    hass.config_entries.async_add_subentry(
        config_entry,
        ConfigSubentry(
            data=MappingProxyType(
                {
                    **STOP_DATA,
                    CONF_DEPARTURES_STOP_ID: PANKOW_ID,
                    CONF_DEPARTURES_NAME: PANKOW_NAME,
                }
            ),
            subentry_type=SUBENTRY_TYPE_STOP,
            title=f"{PANKOW_NAME} [{PANKOW_ID}]",
            unique_id=None,
        ),
    )
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    assert len(hass.states.async_entity_ids("sensor")) == 2


async def test_migrate_v1_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_any_departures(aioclient_mock)
    entry = v1_entry(hass, V1_STOP)
    title = entry.title
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, entry.entry_id)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # The entry became a hub with the default settings, titled by its endpoint.
    assert entry.state is ConfigEntryState.LOADED
    assert entry.version == CONFIG_ENTRY_VERSION
    assert entry.title == DEFAULT_API_ENDPOINT
    assert entry.data == {}
    assert entry.options == {}
    # Its stop is a subentry now, with lists in place of comma-separated strings.
    stop = stops_of(entry)[entry.entry_id]
    assert stop.title == title
    assert stop.data == {
        **V1_STOP,
        CONF_DEPARTURES_DIRECTION: [BORNHOLMER_ID, PANKOW_ID],
        CONF_DEPARTURES_EXCLUDED_LINES: ["S41"],
        CONF_UNIQUE_ID: entry.entry_id,
    }
    # The sensor kept its entity id and moved to the stop.
    entity = er.async_get(hass).async_get(entity_id or "")
    assert entity is not None
    assert entity.config_entry_id == entry.entry_id
    assert entity.config_subentry_id == stop.subentry_id
    assert hass.states.get(entity.entity_id) is not None


async def test_migrate_v1_entries_into_one_hub(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_any_departures(aioclient_mock)
    first = v1_entry(hass, V1_STOP)
    second_stop = v1_stop(
        PANKOW_ID, PANKOW_NAME, **{CONF_DEPARTURES_EXCLUDED_STOPS: GRANITZSTR_ID}
    )
    second = v1_entry(hass, second_stop)
    registry = er.async_get(hass)
    entity_ids = {
        entry.entry_id: registry.async_get_entity_id("sensor", DOMAIN, entry.entry_id)
        for entry in (first, second)
    }

    # As on the start of Home Assistant, which sets up all entries.
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    # The entry that migrated first became the hub of both stops.
    [hub] = hass.config_entries.async_entries(DOMAIN)
    assert hub.entry_id in {first.entry_id, second.entry_id}
    assert hub.state is ConfigEntryState.LOADED
    assert hub.options == {}
    stops = stops_of(hub)
    assert set(stops) == {first.entry_id, second.entry_id}
    assert stops[second.entry_id].data == {
        **second_stop,
        CONF_DEPARTURES_EXCLUDED_STOPS: [GRANITZSTR_ID],
        CONF_UNIQUE_ID: second.entry_id,
    }
    # The sensors of both stops kept their entity ids and belong to the hub.
    for entry_id, entity_id in entity_ids.items():
        entity = registry.async_get(entity_id or "")
        assert entity is not None
        assert entity.config_entry_id == hub.entry_id
        assert entity.config_subentry_id == stops[entry_id].subentry_id
    assert len(hass.states.async_entity_ids("sensor")) == 2


async def test_migrate_v2_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_any_departures(aioclient_mock)
    # A stop as version 2 stored it, before the names of the stops in its lists
    # were stored.
    stop = {
        **STOP_DATA,
        CONF_DEPARTURES_DIRECTION: f"{BORNHOLMER_ID},{PANKOW_ID}",
        CONF_DEPARTURES_EXCLUDED_STOPS: BORNHOLMER_STR_ID,
        CONF_DEPARTURES_EXCLUDED_LINES: "S41",
    }
    del stop[CONF_STOP_NAMES]
    entry = hub_entry({SUBENTRY_ID: stop})
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, version=2)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.version == CONFIG_ENTRY_VERSION
    assert entry.subentries[SUBENTRY_ID].data == {
        **stop,
        CONF_DEPARTURES_DIRECTION: [BORNHOLMER_ID, PANKOW_ID],
        CONF_DEPARTURES_EXCLUDED_STOPS: [BORNHOLMER_STR_ID],
        CONF_DEPARTURES_EXCLUDED_LINES: ["S41"],
    }


async def test_downgrade_is_not_supported(hass: HomeAssistant) -> None:
    entry = hub_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, version=CONFIG_ENTRY_VERSION + 1)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR


@pytest.fixture(name="config_dir")
def config_dir_fixture(hass: HomeAssistant, tmp_path: Path) -> Path:
    """An empty configuration directory of Home Assistant."""
    hass.config.config_dir = str(tmp_path)
    return tmp_path


def integration_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """The records logged by the integration itself."""
    return [r for r in caplog.records if r.name.startswith("custom_components.")]


def create_legacy_cache(config_dir: Path) -> None:
    """Create the 2.5 MB cache of the old requests-cache session, and its siblings."""
    with (config_dir / LEGACY_CACHE_FILE).open("wb") as cache:
        cache.truncate(2_500_000)
    for suffix in ("-wal", "-shm", "-journal"):
        (config_dir / f"{LEGACY_CACHE_FILE}{suffix}").write_bytes(b"cache")


def file_names(directory: Path) -> list[str]:
    """The names of the files in a directory."""
    return sorted(path.name for path in directory.iterdir())


async def test_legacy_cache_is_removed(
    hass: HomeAssistant, config_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="custom_components.berlin_transport")
    create_legacy_cache(config_dir)
    (config_dir / "configuration.yaml").write_text("")

    assert await async_setup_component(hass, DOMAIN, {})

    # The cache of the old requests-cache session goes, nothing else.
    assert file_names(config_dir) == ["configuration.yaml"]
    [record] = integration_records(caplog)
    assert record.levelno == logging.INFO
    assert "(2.5 MB)" in record.getMessage()


async def test_no_legacy_cache(
    hass: HomeAssistant, config_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="custom_components.berlin_transport")

    assert await async_setup_component(hass, DOMAIN, {})

    assert file_names(config_dir) == []
    assert not integration_records(caplog)


async def test_legacy_cache_that_cannot_be_removed(
    hass: HomeAssistant, config_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A directory cannot be removed like a file.
    (config_dir / LEGACY_CACHE_FILE).mkdir()

    # That is only logged, and does not keep the integration from setting up.
    assert await async_setup_component(hass, DOMAIN, {})

    [record] = integration_records(caplog)
    assert record.levelno == logging.WARNING
    assert "Could not remove leftover cache file" in record.getMessage()
