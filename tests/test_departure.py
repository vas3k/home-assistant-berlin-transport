"""Tests for turning API departures into the sensor's departures."""

from datetime import datetime
from typing import Any

import pytest

from custom_components.berlin_transport.const import DEFAULT_ICON
from custom_components.berlin_transport.departure import Departure

from .common import (
    ALEXANDERPLATZ_ID,
    NOW,
    STOP_ID,
    STOP_NAME,
    at,
    departure,
    fixture,
)

# A station next to S+U Alexanderplatz Bhf, whose departures the API returns
# with those of S+U Alexanderplatz Bhf.
MEMHARDSTR_ID = "900100031"
MEMHARDSTR_NAME = "S+U Alexanderplatz Bhf/Memhardstr. (Berlin)"


def alexanderplatz_departure(station_id: str) -> Any:
    """The first recorded departure of S+U Alexanderplatz Bhf from `station_id`.

    The API returns the departures of a station with those of the stations
    next to it. Each leaves from one of the stops of its station, e.g. a
    platform, which names its station.
    """
    departures = fixture(f"departures_{ALEXANDERPLATZ_ID}")["departures"]
    return next(d for d in departures if d["stop"]["station"]["id"] == station_id)


def test_from_dict() -> None:
    result = Departure.from_dict(departure("U2"))

    assert result == Departure(
        trip_id="1|71910|0|86|6122026",
        line_name="U2",
        line_type="subway",
        timestamp=datetime.fromisoformat("2026-12-06T22:41:00+01:00"),
        icon="mdi:subway",
        direction="Pankow",
        bg_color="#e75313",
        fg_color="#fff",
        fallback_color="#2864A6",
        location=(52.542435, 13.41231),
        cancelled=False,
        delay=240,
        warnings=[{"id": "377804", "summary": "Elevator out of service"}],
        platform="2",
        planned_platform="2",
        stop_id="300166022",
        stop_name=STOP_NAME,
        station_id=STOP_ID,
        planned_when="2026-12-06T22:37:00+01:00",
    )
    assert result.time == "22:41"


def test_from_dict_uses_planned_time_without_realtime() -> None:
    # A cancelled departure, as hafas-client, which the API is built on,
    # documents one: without a realtime time, delay or platform.
    result = Departure.from_dict(
        departure("U2", 5, when=None, delay=None, platform=None, cancelled=True)
    )

    assert result.timestamp == datetime.fromisoformat(at(5))
    assert result.cancelled is True
    assert result.platform is None
    assert result.planned_platform == "2"


def test_from_dict_keeps_only_warnings() -> None:
    # Hints, e.g. that bicycles can be taken along, and the status of the trip,
    # e.g. that it is cancelled in part, are left out.
    remarks = [
        *departure("M1")["remarks"],
        *alexanderplatz_departure("900100026")["remarks"],
    ]
    assert {remark["type"] for remark in remarks} == {"hint", "warning", "status"}

    result = Departure.from_dict(departure("M1", remarks=remarks))

    assert result.warnings == [
        # The recorded M1 departures are buses replacing the tram.
        {"id": "368321", "summary": "Replacement Service"},
        {"id": "377804", "summary": "Elevator out of service"},
    ]


def test_from_dict_keeps_first_warning_per_id() -> None:
    remarks = [
        {"type": "warning", "id": "2", "summary": "Lift unavailable"},
        {"type": "warning", "id": "1", "summary": "Lift unavailable"},
        {"type": "warning", "id": "2", "summary": "Lift closed"},
    ]

    result = Departure.from_dict(departure("M1", remarks=remarks))

    assert result.warnings == [
        {"id": "2", "summary": "Lift unavailable"},
        {"id": "1", "summary": "Lift unavailable"},
    ]


# The API was not seen to send the departures of the following tests, which
# check that the integration copes with them all the same.


@pytest.mark.freeze_time(NOW)
def test_from_dict_tolerates_null_fields() -> None:
    result = Departure.from_dict(
        {
            "tripId": None,
            "stop": None,
            "when": None,
            "plannedWhen": None,
            "delay": None,
            "platform": None,
            "plannedPlatform": None,
            "direction": None,
            "line": None,
            "remarks": None,
            "currentTripPosition": None,
            "cancelled": None,
        }
    )

    assert result.trip_id is None
    assert result.line_name is None
    assert result.icon == DEFAULT_ICON
    assert result.fallback_color is None
    assert result.timestamp == datetime.fromisoformat(NOW)
    assert result.location is None
    assert result.cancelled is False
    assert result.warnings is None
    assert result.stop_id is None


@pytest.mark.freeze_time(NOW)
def test_from_dict_falls_back_to_now_for_invalid_times() -> None:
    result = Departure.from_dict(departure("U2", when="soon"))

    assert result.timestamp == datetime.fromisoformat(NOW)


def test_from_dict_needs_both_coordinates_for_location() -> None:
    result = Departure.from_dict(
        departure("U2", currentTripPosition={"type": "location", "latitude": 52.54})
    )

    assert result.location is None


@pytest.mark.parametrize(
    ("product", "icon", "color"),
    [
        ("suburban", "mdi:subway-variant", "#008D4F"),
        ("subway", "mdi:subway", "#2864A6"),
        ("tram", "mdi:tram", "#D82020"),
        ("bus", "mdi:bus", "#A5027D"),
        ("ferry", "mdi:ferry", "#0080BA"),
        ("express", "mdi:train", "#4D4D4D"),
        ("regional", "mdi:train", "#F01414"),
    ],
)
def test_from_dict_visuals_of_product(product: str, icon: str, color: str) -> None:
    # The products the API knows, see the `products` of any stop it returns.
    assert product in departure("U2")["stop"]["products"]
    line = {**departure("U2")["line"], "product": product}

    result = Departure.from_dict(departure("U2", line=line))

    assert result.icon == icon
    assert result.fallback_color == color


def test_to_dict() -> None:
    result = Departure.from_dict(departure("U2"))

    assert result.to_dict(show_api_line_colors=False, walking_time=5) == {
        "line_name": "U2",
        "line_type": "subway",
        "time": "22:41",
        "timestamp": datetime.fromisoformat("2026-12-06T22:41:00+01:00"),
        "direction": "Pankow",
        "color": "#2864A6",
        "text_color": None,
        "cancelled": False,
        "delay": 240,
        "warnings": [{"id": "377804", "summary": "Elevator out of service"}],
        "walking_time": 5,
        "platform": "2",
        "planned_platform": "2",
        "other_stop_name": None,
    }


@pytest.mark.parametrize(
    ("line", "show_api_line_colors", "color", "text_color"),
    [
        ("U2", False, "#2864A6", None),
        ("U2", True, "#e75313", "#fff"),
        # Not every line has an official color, e.g. the buses replacing the
        # M1 tram.
        ("M1", True, "#A5027D", None),
    ],
)
def test_to_dict_colors(
    line: str, show_api_line_colors: bool, color: str, text_color: str | None
) -> None:
    result = Departure.from_dict(departure(line)).to_dict(
        show_api_line_colors, walking_time=1
    )

    assert result["color"] == color
    assert result["text_color"] == text_color


@pytest.mark.parametrize(
    ("station_id", "configured_stop_id", "other_stop_name"),
    [
        # A departure from one of the stops of the configured station.
        (ALEXANDERPLATZ_ID, ALEXANDERPLATZ_ID, None),
        # YAML stores the stop id as a number, the API returns a string.
        (ALEXANDERPLATZ_ID, int(ALEXANDERPLATZ_ID), None),
        (MEMHARDSTR_ID, ALEXANDERPLATZ_ID, MEMHARDSTR_NAME),
        (MEMHARDSTR_ID, None, None),
    ],
)
def test_to_dict_other_stop_name(
    station_id: str,
    configured_stop_id: str | int | None,
    other_stop_name: str | None,
) -> None:
    result = Departure.from_dict(alexanderplatz_departure(station_id)).to_dict(
        show_api_line_colors=False, walking_time=1, stop_id=configured_stop_id
    )

    assert result["other_stop_name"] == other_stop_name


def test_key_stays_while_departure_changes() -> None:
    # With a direction filter, one request is made per direction. A departure
    # can pass both directions, like the S8 to S Blankenburg passes both
    # S Bornholmer Str. and S+U Pankow.
    [bornholmer] = fixture("departures_900110001_direction_900110011")["departures"]
    pankow = fixture("departures_900110001_direction_900130002")["departures"]
    first = Departure.from_dict(bornholmer)
    second = Departure.from_dict(next(d for d in pankow if d["line"]["name"] == "S8"))
    assert first.key == second.key

    # Between the two requests, it can be delayed and move on.
    third = Departure.from_dict(
        {
            **bornholmer,
            "when": at(3),
            "delay": 60,
            "currentTripPosition": {
                "type": "location",
                "latitude": 52.54,
                "longitude": 13.41,
            },
        }
    )
    assert first.key == third.key


@pytest.mark.parametrize(
    "fields",
    [
        {"tripId": departure("S42")["tripId"]},
        {"line": departure("S42")["line"]},
        {"direction": departure("S42")["direction"]},
        {"stop": departure("S42")["stop"]},
        {"plannedWhen": at(10)},
    ],
    ids=["trip", "line", "direction", "stop", "planned_time"],
)
def test_key_tells_departures_apart(fields: dict[str, Any]) -> None:
    # Departures without a trip id are told apart by their other fields.
    without_trip = departure("U2", tripId=None)
    first = Departure.from_dict(without_trip)
    second = Departure.from_dict({**without_trip, **fields})

    assert first.key != second.key
