"""Shared helpers for the Berlin (BVG) and Brandenburg (VBB) transport integration."""

from collections.abc import Mapping
from typing import Any

from .const import CONF_LIST_OPTIONS


def as_string_list(value: Any) -> list[str]:
    """Normalize a list option into a list of non-empty strings.

    A plain string is read as the legacy comma-separated form, so YAML configs
    written before the switch to lists keep working. Empty values, e.g. of an
    empty string or after a trailing comma, are left out: the API answers a
    request for departures in an empty direction with an error.
    """
    if value is None:
        return []
    if isinstance(value, str):
        return [part for part in value.split(",") if part]
    if isinstance(value, (list, tuple)):
        return [item for item in value if item]
    return [value]


def is_legacy_csv(value: Any) -> bool:
    """Whether a value still uses the comma-separated string form."""
    return isinstance(value, str) and "," in value


def normalized_list_options(data: Mapping[str, Any]) -> dict[str, list[str]]:
    """The list options of `data`, normalized to lists of strings.

    Only options actually present are returned, so the result can be merged
    into stored data without introducing keys the user never set.
    """
    return {key: as_string_list(data[key]) for key in CONF_LIST_OPTIONS if key in data}
