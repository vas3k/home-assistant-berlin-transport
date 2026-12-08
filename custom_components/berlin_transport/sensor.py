"""The Berlin (BVG) and Brandenburg (VBB) transport integration."""

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

import homeassistant.helpers.config_validation as cv
import probatio
from homeassistant.components.sensor import PLATFORM_SCHEMA, SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import (
    AddConfigEntryEntitiesCallback,
    AddEntitiesCallback,
)
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.util import dt as dt_util

from .api import (
    StopNotFoundError,
    TransportApi,
    TransportConfigEntry,
    async_create_api,
)
from .const import (
    CONF_API_MAX_RESULTS,
    CONF_DEPARTURES,
    CONF_DEPARTURES_DIRECTION,
    CONF_DEPARTURES_DURATION,
    CONF_DEPARTURES_EXCLUDED_LINES,
    CONF_DEPARTURES_EXCLUDED_STOPS,
    CONF_DEPARTURES_NAME,
    CONF_DEPARTURES_STOP_ID,
    CONF_DEPARTURES_WALKING_TIME,
    CONF_FALLBACK_TIME,
    CONF_LIST_OPTIONS,
    CONF_SHOW_API_LINE_COLORS,
    CONF_TYPE_BUS,
    CONF_TYPE_EXPRESS,
    CONF_TYPE_FERRY,
    CONF_TYPE_REGIONAL,
    CONF_TYPE_SUBURBAN,
    CONF_TYPE_SUBWAY,
    CONF_TYPE_TRAM,
    CONF_UNIQUE_ID,
    DEFAULT_API_ENDPOINT,
    DEFAULT_API_MAX_RESULTS,
    DEFAULT_FALLBACK_TIME,
    DEFAULT_ICON,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    ISSUE_STOP_NOT_FOUND,
    ISSUE_YAML_CSV_LISTS,
    SUBENTRY_TYPE_STOP,
    YAML_DOCS_URL,
)
from .departure import Departure, DepartureDict
from .helpers import as_string_list, is_legacy_csv

_LOGGER = logging.getLogger(__name__)

# Home Assistant polls every entity on this fixed interval.
SCAN_INTERVAL = timedelta(seconds=DEFAULT_SCAN_INTERVAL)

TRANSPORT_TYPES_SCHEMA = {
    probatio.Optional(CONF_TYPE_SUBURBAN, default=True): cv.boolean,
    probatio.Optional(CONF_TYPE_SUBWAY, default=True): cv.boolean,
    probatio.Optional(CONF_TYPE_TRAM, default=True): cv.boolean,
    probatio.Optional(CONF_TYPE_BUS, default=True): cv.boolean,
    probatio.Optional(CONF_TYPE_FERRY, default=True): cv.boolean,
    probatio.Optional(CONF_TYPE_EXPRESS, default=True): cv.boolean,
    probatio.Optional(CONF_TYPE_REGIONAL, default=True): cv.boolean,
}

# A list of strings, or the legacy comma-separated string it replaced. The
# legacy form is validated but not accepted silently: see
# `async_report_legacy_csv_lists` below.
STRING_LIST_SCHEMA = probatio.Any(cv.string, [cv.string])

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        probatio.Optional(CONF_DEPARTURES): [
            {
                probatio.Required(CONF_DEPARTURES_NAME): cv.string,
                probatio.Required(CONF_DEPARTURES_STOP_ID): cv.positive_int,
                probatio.Optional(CONF_DEPARTURES_DIRECTION): STRING_LIST_SCHEMA,
                probatio.Optional(CONF_DEPARTURES_EXCLUDED_STOPS): STRING_LIST_SCHEMA,
                probatio.Optional(CONF_DEPARTURES_EXCLUDED_LINES): STRING_LIST_SCHEMA,
                probatio.Optional(CONF_DEPARTURES_DURATION): cv.positive_int,
                probatio.Optional(
                    CONF_DEPARTURES_WALKING_TIME, default=1
                ): cv.positive_int,
                probatio.Optional(CONF_SHOW_API_LINE_COLORS, default=False): cv.boolean,
                **TRANSPORT_TYPES_SCHEMA,
            }
        ]
    }
)


@callback
def async_report_legacy_csv_lists(
    hass: HomeAssistant, departures: list[Mapping[str, Any]]
) -> None:
    """Raise a repair issue for YAML stops still using comma-separated strings.

    Config entries are migrated in place, but YAML is read back from
    `configuration.yaml` on every start, so it can only be pointed at the stops
    that need editing. The issue is not persistent: it is re-raised on the next
    start iff the old form is still there.
    """
    stops: set[str] = set()
    options: set[str] = set()
    for departure in departures:
        legacy = [key for key in CONF_LIST_OPTIONS if is_legacy_csv(departure.get(key))]
        if legacy:
            stops.add(departure[CONF_DEPARTURES_NAME])
            options.update(legacy)

    if not stops:
        return

    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_YAML_CSV_LISTS,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_YAML_CSV_LISTS,
        translation_placeholders={
            "stops": ", ".join(sorted(stops)),
            "options": ", ".join(sorted(options)),
        },
        learn_more_url=YAML_DOCS_URL,
    )


# Kept here for backwards compatability with yaml users
async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    _: DiscoveryInfoType | None = None,
) -> None:
    """Set up the sensor platform."""
    if CONF_DEPARTURES in config:
        async_report_legacy_csv_lists(hass, config[CONF_DEPARTURES])
        # yaml configuration has no option to set the endpoint,
        # so we use one api client across all of them with the default endpoint.
        api = await async_create_api(hass, DEFAULT_API_ENDPOINT)
        for departure in config[CONF_DEPARTURES]:
            async_add_entities([TransportSensor(departure, api)], True)


async def async_setup_entry(
    hass: HomeAssistant,  # pylint: disable=unused-argument
    config_entry: TransportConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    # The entry is a hub: shared settings live on it, each stop is a subentry.
    # Options (edited via the options flow) override the values stored at setup.
    hub_config = {**config_entry.data, **config_entry.options}
    for subentry_id, subentry in config_entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_TYPE_STOP:
            continue
        config = {**hub_config, **subentry.data}
        unique_id = subentry.data.get(CONF_UNIQUE_ID) or subentry_id
        async_add_entities(
            [TransportSensor(config, config_entry.runtime_data, unique_id)],
            update_before_add=True,
            config_subentry_id=subentry_id,
        )


class TransportSensor(SensorEntity):
    # The departures change on every update and would bloat the recorder
    # database. The state already shows the next departure.
    _unrecorded_attributes = frozenset({"departures"})

    def __init__(
        self,
        config: Mapping[str, Any],
        api: TransportApi,
        unique_id: str | None = None,
    ) -> None:
        """Set up the sensor of a stop.

        `unique_id` is only passed for stops of a hub, which get a device of
        their own. YAML stops have no config entry to attach a device to.
        """
        self.config = config
        self.api_max_results: int = (
            config.get(CONF_API_MAX_RESULTS) or DEFAULT_API_MAX_RESULTS
        )
        # 0 turns the fallback off, so only use the default when it is unset.
        self.fallback_time: timedelta = timedelta(
            minutes=config.get(CONF_FALLBACK_TIME, DEFAULT_FALLBACK_TIME)
        )
        self.stop_id: int = config[CONF_DEPARTURES_STOP_ID]
        # Config entries store these as lists; YAML may still hold the legacy
        # comma-separated string, which `as_string_list` splits for us.
        self.excluded_stops = as_string_list(config.get(CONF_DEPARTURES_EXCLUDED_STOPS))
        self.excluded_lines = as_string_list(config.get(CONF_DEPARTURES_EXCLUDED_LINES))
        self.sensor_name: str | None = config.get(CONF_DEPARTURES_NAME)
        self.directions = as_string_list(config.get(CONF_DEPARTURES_DIRECTION))
        self.duration: int | None = config.get(CONF_DEPARTURES_DURATION)
        # 0 also shows the departures leaving right now.
        self.walking_time: int = config.get(CONF_DEPARTURES_WALKING_TIME, 1)
        # we add +1 minute anyway to delete the "just gone" transport
        self.show_api_line_colors: bool = config.get(CONF_SHOW_API_LINE_COLORS) or False
        self.api = api
        self.departures: list[Departure] = []
        self.last_update_success: datetime | None = None
        self._attr_available: bool = True

        name = self.sensor_name or f"Stop ID: {self.stop_id}"
        if unique_id is None:
            self._attr_unique_id = f"stop_{self.stop_id}_{self.sensor_name}_departures"
            self._attr_name = name
        else:
            self._attr_unique_id = unique_id
            # The device carries the stop name, so other entities of the stop
            # can be added next to the departures later.
            self._attr_has_entity_name = True
            self._attr_name = "Departures"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, unique_id)},
                name=name,
                entry_type=DeviceEntryType.SERVICE,
            )
        self._issue_id = f"{ISSUE_STOP_NOT_FOUND}_{self._attr_unique_id}"

    @property
    def icon(self) -> str:
        next_departure = self.next_departure()
        if next_departure:
            return next_departure.icon
        return DEFAULT_ICON

    @property
    def native_value(self) -> str:
        next_departure = self.next_departure()
        if next_departure:
            return f"Next {next_departure.line_name} at {next_departure.time}"
        return "N/A"

    @property
    def extra_state_attributes(self) -> dict[str, list[DepartureDict]]:
        return {
            "departures": [
                departure.to_dict(
                    self.show_api_line_colors, self.walking_time, self.stop_id
                )
                for departure in self.departures or []
            ]
        }

    async def async_update(self) -> None:
        departures = await self.fetch_departures()
        current_time = dt_util.now()
        if departures is None:
            if (
                self.departures
                and self.last_update_success
                and (current_time - self.last_update_success) <= self.fallback_time
            ):
                self.departures = [
                    d for d in self.departures if d.timestamp >= current_time
                ]
                if not self.departures:
                    self._attr_available = False
            else:
                self._attr_available = False
                self.departures = []
        else:
            self._attr_available = True
            self.departures = departures
            self.last_update_success = current_time

    async def fetch_directional_departure(
        self, direction: str | None
    ) -> list[Departure] | None:
        params: dict[str, Any] = {
            "when": (dt_util.now() + timedelta(minutes=self.walking_time)).isoformat(),
            "results": self.api_max_results,
            "suburban": str(self.config.get(CONF_TYPE_SUBURBAN) or False).lower(),
            "subway": str(self.config.get(CONF_TYPE_SUBWAY) or False).lower(),
            "tram": str(self.config.get(CONF_TYPE_TRAM) or False).lower(),
            "bus": str(self.config.get(CONF_TYPE_BUS) or False).lower(),
            "ferry": str(self.config.get(CONF_TYPE_FERRY) or False).lower(),
            "express": str(self.config.get(CONF_TYPE_EXPRESS) or False).lower(),
            "regional": str(self.config.get(CONF_TYPE_REGIONAL) or False).lower(),
        }
        if self.duration is not None:
            params["duration"] = self.duration
        if direction is not None:
            params["direction"] = direction

        try:
            departures = await self.api.departures(self.stop_id, params)
        except StopNotFoundError:
            # Retrying won't help, the stop id needs fixing.
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=ISSUE_STOP_NOT_FOUND,
                translation_placeholders={
                    "name": self.sensor_name or str(self.stop_id),
                    "stop_id": str(self.stop_id),
                },
            )
            return None
        if departures is None:
            return None
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)

        if "departures" not in departures:
            _LOGGER.warning("No departures found for %s", self.stop_id)
            return []

        found = [Departure.from_dict(d) for d in departures.get("departures") or []]
        # Departures leave from the stops of a station, e.g. its platforms, while
        # the stop search offers the station to exclude. So a departure is also
        # left out if the stop it leaves from belongs to an excluded station.
        return [
            departure
            for departure in found
            if departure.stop_id not in self.excluded_stops
            and departure.station_id not in self.excluded_stops
            and departure.line_name not in self.excluded_lines
        ]

    async def fetch_departures(self) -> list[Departure] | None:
        departures = []

        # If no direction filter is set, set the directions to [None], so
        # we make one request with no direction filter.
        directions: list[str] | list[None] = self.directions or [None]
        for direction in directions:
            res = await self.fetch_directional_departure(direction)
            if res is None:
                return None
            departures += res

        # Get rid of duplicates
        # Duplicates should only exist for the Ringbahn and filtering for both
        # directions. The requests are made one after the other, so the delay
        # or position of a departure can change in between.
        deduplicated_departures = {d.key: d for d in departures}.values()

        return sorted(deduplicated_departures, key=lambda d: d.timestamp)

    async def async_will_remove_from_hass(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)

    def next_departure(self) -> Departure | None:
        if self.departures and isinstance(self.departures, list):
            return self.departures[0]
        return None
