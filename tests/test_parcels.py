"""Tests for the pure parcel-mapping helpers."""

from datetime import UTC, date, datetime, timedelta
import logging
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.asendia.const import (
    CAPABILITIES,
    CONF_DELIVERED_FILTER_AMOUNT,
    CONF_DELIVERED_FILTER_TYPE,
    DOMAIN,
    KNOWN_CAPABILITIES,
    PENDING_CAPABILITIES,
    ParcelStatus,
)
from custom_components.asendia.parcels import (
    _STATUS_MAP,
    apply_delivered_filter,
    build_history,
    event_time,
    is_pickup,
    map_event,
    normalize_parcel,
    ordered_events,
    parse_weight,
    planned_for_status,
    planned_window,
    sort_parcels_by_ts,
)

from .payloads import (
    A1_IMPORTED,
    A1_MANIFESTED,
    A1_PROCESSED,
    A1_SORTED,
    ACTIVE_CODE,
    FULLTRACK,
    SYNTHETIC_SOURCE,
    USPS,
    a1_chain_sample,
    active_sample,
    collected_sample,
    delivered_sample,
    event,
    pickup_sample,
    response,
    usps_relay_sample,
)

WHEN = "2026-12-23T10:00:00+00:00"


# ---------------------------------------------------------------------------
# status map
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "code", "expected"),
    [
        (A1_IMPORTED, "1", ParcelStatus.REGISTERED),
        (A1_IMPORTED, "1.1", ParcelStatus.REGISTERED),
        (A1_IMPORTED, "1.2", ParcelStatus.REGISTERED),
        (A1_PROCESSED, "2", ParcelStatus.IN_TRANSIT),
        (A1_SORTED, "2.1", ParcelStatus.IN_TRANSIT),
        (A1_MANIFESTED, "2.2", ParcelStatus.IN_TRANSIT),
        (A1_MANIFESTED, "2.3", ParcelStatus.IN_TRANSIT),
        ("A1 Manual Entry", "ME3", ParcelStatus.IN_TRANSIT),
        ("A1 Manual Entry", "ME4", ParcelStatus.IN_TRANSIT),
        (FULLTRACK, "CHECKIN", ParcelStatus.IN_TRANSIT),
        (USPS, "MA", ParcelStatus.REGISTERED),
        (USPS, "TM", ParcelStatus.IN_TRANSIT),
        (USPS, "B1", ParcelStatus.IN_TRANSIT),
        (USPS, "10", ParcelStatus.IN_TRANSIT),
        (USPS, "BB", ParcelStatus.IN_TRANSIT),
        (USPS, "DD", ParcelStatus.IN_TRANSIT),
        (USPS, "EF", ParcelStatus.IN_TRANSIT),
        (USPS, "D0", ParcelStatus.IN_TRANSIT),
        (USPS, "E0", ParcelStatus.IN_TRANSIT),
        (USPS, "F0", ParcelStatus.IN_TRANSIT),
        (USPS, "MF", ParcelStatus.IN_TRANSIT),
        (USPS, "DG", ParcelStatus.OUT_FOR_DELIVERY),
        (USPS, "I0", ParcelStatus.DELIVERED),
    ],
)
def test_each_mapped_code(source, code, expected):
    assert map_event(event(source, code, "Any wording", WHEN)) is expected


def test_the_real_map_holds_no_pickup_or_exception_state():
    """Pickup, return and problem are still unseen."""
    real = {status for key, status in _STATUS_MAP.items() if key[0] != SYNTHETIC_SOURCE}
    assert real <= {
        ParcelStatus.REGISTERED,
        ParcelStatus.IN_TRANSIT,
        ParcelStatus.OUT_FOR_DELIVERY,
        ParcelStatus.DELIVERED,
    }


def test_a_code_is_never_mapped_without_its_source():
    """``2`` is Asendia processing under A1, but means nothing under USPS."""
    assert map_event(event(USPS, "2", "Something", WHEN)) is None
    assert map_event(event(A1_PROCESSED, "BB", "Something", WHEN)) is None


def test_a_new_code_with_known_wording_maps_by_wording():
    row = event(A1_IMPORTED, "1.9", "Shipment Information Received", WHEN)
    assert map_event(row) is ParcelStatus.REGISTERED
    row = event(USPS, "Z1", "Out for Delivery", WHEN)
    assert map_event(row) is ParcelStatus.OUT_FOR_DELIVERY
    row = event(USPS, "Z2", "Delivered", WHEN)
    assert map_event(row) is ParcelStatus.DELIVERED


def test_free_text_without_a_code_is_never_mapped(caplog):
    row = event("Custom User Entry", "", "Airline misroute - under investigation", WHEN)
    with caplog.at_level(logging.WARNING):
        assert map_event(row) is None
    assert "source=Custom User Entry, code=-" in caplog.text
    assert "misroute" not in caplog.text


def test_unmapped_row_warns_once_with_source_and_code_only(caplog):
    row = event(USPS, "ZZ", "Left at 1 Private Lane", WHEN)
    with caplog.at_level(logging.WARNING):
        map_event(row)
        map_event(row)
    assert caplog.text.count("Unrecognised Asendia status") == 1
    assert "source=USPS TrackV2 API, code=ZZ" in caplog.text
    assert "Private Lane" not in caplog.text
    assert "issues/new?template=unrecognised_status.yml" in caplog.text


# ---------------------------------------------------------------------------
# clocks and ordering
# ---------------------------------------------------------------------------


def test_explicit_offsets_are_kept():
    moment = event_time(event(A1_IMPORTED, "1", "x", "2026-12-16T03:50:33.332+02:00"))
    assert moment is not None
    assert moment.utcoffset() == timedelta(hours=2)


def test_a_naive_time_is_read_as_utc_and_warns_once(caplog):
    with caplog.at_level(logging.WARNING):
        moment = event_time(event(USPS, "BB", "x", "2026-12-24T01:09:00"))
        event_time(event(USPS, "10", "x", "2026-12-24T02:09:00"))
    assert moment == datetime(2026, 12, 24, 1, 9, tzinfo=UTC)
    assert caplog.text.count("without a timezone") == 1


@pytest.mark.parametrize(
    ("value", "phrase"), [("nonsense", "cannot be read"), (None, "without a time")]
)
def test_an_unusable_time_warns(caplog, value, phrase):
    with caplog.at_level(logging.WARNING):
        assert event_time(event(USPS, "BB", "x", value)) is None
    assert phrase in caplog.text


def test_rows_are_sorted_oldest_first_across_sources():
    rows = ordered_events(usps_relay_sample())
    times = [moment for moment, _ in rows]
    assert times == sorted(times)
    assert rows[0][1]["eventCode"] == "1"


def test_equal_times_keep_the_api_order():
    """The API lists newest first, so the first of two equal rows is the newer."""
    rows = ordered_events(usps_relay_sample())
    assert [row["eventCode"] for _, row in rows[-2:]] == ["10", "BB"]


def test_rows_without_a_time_sort_first():
    raw = response(
        ACTIVE_CODE,
        [
            event(A1_SORTED, "2.1", "Sorted by Asendia", None),
            event(A1_IMPORTED, "1", "Shipment Information Received", WHEN),
        ],
    )
    assert [row["eventCode"] for _, row in ordered_events(raw)] == ["2.1", "1"]


def test_non_dict_rows_are_skipped():
    raw = response(ACTIVE_CODE, ["garbage", event(A1_IMPORTED, "1", "x", WHEN)])
    assert len(ordered_events(raw)) == 1


# ---------------------------------------------------------------------------
# weight
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1.05 lb", 0.476),
        ("2 lbs", 0.907),
        ("1.5 kg", 1.5),
        (None, None),
        ("", None),
        ("0 lb", None),
        ("0 kg", None),
        ("-1 lb", None),
    ],
)
def test_parse_weight(value, expected):
    assert parse_weight(value) == expected


@pytest.mark.parametrize("value", ["12 oz", "heavy", "x lb"])
def test_an_unseen_weight_format_is_none_and_warns(caplog, value):
    with caplog.at_level(logging.WARNING):
        assert parse_weight(value) is None
    assert "weight in a format not seen before" in caplog.text


def test_an_unconfirmed_code_maps_and_asks_for_confirmation_once(caplog):
    with caplog.at_level(logging.WARNING):
        assert (
            map_event(event(A1_MANIFESTED, "2.3", "x", WHEN)) == ParcelStatus.IN_TRANSIT
        )
        assert (
            map_event(event(A1_MANIFESTED, "2.3", "x", WHEN)) == ParcelStatus.IN_TRANSIT
        )
    assert caplog.text.count("please confirm it") == 1
    assert "code=2.3" in caplog.text


def test_a_confirmed_code_maps_without_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        assert (
            map_event(event(A1_MANIFESTED, "2.2", "x", WHEN)) == ParcelStatus.IN_TRANSIT
        )
    assert caplog.text == ""


# ---------------------------------------------------------------------------
# history
# ---------------------------------------------------------------------------


def test_build_history_orders_oldest_to_newest_and_caps():
    events = [
        (
            datetime(2026, 12, day, tzinfo=UTC),
            event(A1_SORTED, "2.1", f"d{day}", WHEN),
            None,
        )
        for day in range(1, 26)
    ]
    history = build_history(events)
    assert len(history) == 20
    assert history[0]["raw_status"] == "d6"
    assert history[-1]["timestamp"] == "2026-12-25T00:00:00+00:00"


def test_build_history_skips_rows_without_time_and_falls_back_to_the_code():
    events = [
        (None, event(A1_SORTED, "2.1", "Sorted by Asendia", None), None),
        (
            datetime(2026, 12, 1, tzinfo=UTC),
            event(USPS, "BB", "", WHEN),
            ParcelStatus.IN_TRANSIT,
        ),
    ]
    assert build_history(events) == [
        {
            "timestamp": "2026-12-01T00:00:00+00:00",
            "status": ParcelStatus.IN_TRANSIT,
            "raw_status": "BB",
        }
    ]


def test_build_history_merges_one_scan_relayed_under_two_codes():
    moment = datetime(2026, 12, 24, 1, 9, tzinfo=UTC)
    events = [
        (
            moment,
            event(USPS, "10", "Arrived at USPS Regional Facility", WHEN),
            ParcelStatus.IN_TRANSIT,
        ),
        (
            moment,
            event(USPS, "BB", "Arrived at USPS Regional Facility", WHEN),
            ParcelStatus.IN_TRANSIT,
        ),
        (moment, event(USPS, "B1", "Customs Clearance", WHEN), ParcelStatus.IN_TRANSIT),
    ]
    assert [row["raw_status"] for row in build_history(events)] == [
        "Arrived at USPS Regional Facility",
        "Customs Clearance",
    ]


# ---------------------------------------------------------------------------
# normalize_parcel — the canonical contract
# ---------------------------------------------------------------------------

CANONICAL_KEYS = [
    "carrier",
    "barcode",
    "sender",
    "receiver",
    "contents",
    "status",
    "raw_status",
    "delivered",
    "delivered_at",
    "planned_from",
    "planned_to",
    "pickup",
    "pickup_point",
    "url",
    "weight",
    "dimensions",
    "history",
    "raw",
]


def test_normalize_publishes_exactly_the_canonical_keys():
    """The aggregator and cross-carrier dashboards depend on this key set."""
    assert list(normalize_parcel(a1_chain_sample())) == CANONICAL_KEYS


def test_capabilities_are_known_values():
    assert CAPABILITIES <= KNOWN_CAPABILITIES
    assert PENDING_CAPABILITIES <= KNOWN_CAPABILITIES


def test_a_capability_is_never_both_populated_and_pending():
    assert not CAPABILITIES & PENDING_CAPABILITIES


def test_capabilities_match_what_normalize_parcel_actually_returns():
    """Every declared capability comes true on a real-shaped sample."""
    parcel = normalize_parcel(usps_relay_sample(), include_history=True)
    if "weight" in CAPABILITIES:
        assert parcel["weight"] is not None
    if "url" in CAPABILITIES:
        assert parcel["url"] is not None
    if "history" in CAPABILITIES:
        assert parcel["history"]
    for field in (
        "planned_from",
        "planned_to",
        "pickup_point",
        "dimensions",
        "contents",
    ):
        assert parcel[field] is None


def test_normalize_a1_chain():
    parcel = normalize_parcel(a1_chain_sample(), tracking_code=ACTIVE_CODE)
    assert parcel["carrier"] == "Asendia"
    assert parcel["barcode"] == ACTIVE_CODE
    assert parcel["status"] is ParcelStatus.IN_TRANSIT
    assert parcel["raw_status"] == "Check-in Asendia facility"
    assert parcel["delivered"] is False
    assert parcel["delivered_at"] is None
    assert parcel["weight"] == 0.476
    assert parcel["url"] == (
        f"https://a1.asendiausa.com/tracking/?trackingnumber={ACTIVE_CODE}"
    )
    assert parcel["sender"] is None
    assert parcel["receiver"] is None
    assert parcel["pickup"] is False


def test_normalize_registered_only():
    raw = response(
        ACTIVE_CODE, [event(A1_IMPORTED, "1", "Shipment Information Received", WHEN)]
    )
    assert normalize_parcel(raw)["status"] is ParcelStatus.REGISTERED


def test_normalize_relayed_parcel_uses_the_final_mile_link():
    parcel = normalize_parcel(usps_relay_sample(), tracking_code=ACTIVE_CODE)
    assert parcel["status"] is ParcelStatus.IN_TRANSIT
    assert parcel["raw_status"] == "Arrived at USPS Regional Facility"
    assert parcel["url"].startswith("https://tracking.example-final-mile.test/")


def test_the_newest_row_wins_after_sorting_not_the_first_api_row():
    """Interleaved sources: the API's first row is not necessarily the newest."""
    raw = response(
        ACTIVE_CODE,
        [
            event(
                A1_IMPORTED,
                "1",
                "Shipment Information Received",
                "2026-12-16T03:00:00+00:00",
            ),
            event(A1_SORTED, "2.1", "Sorted by Asendia", "2026-12-23T13:00:00+00:00"),
        ],
    )
    parcel = normalize_parcel(raw)
    assert parcel["status"] is ParcelStatus.IN_TRANSIT
    assert parcel["raw_status"] == "Sorted by Asendia"


def test_an_unmapped_newest_row_falls_back_to_the_newest_mapped_one(caplog):
    raw = a1_chain_sample()
    raw["trackingBrandedDetail"].insert(
        0, event(USPS, "ZZ", "Something new", "2026-12-24T09:00:00+00:00")
    )
    with caplog.at_level(logging.WARNING):
        parcel = normalize_parcel(raw)
        normalize_parcel(raw)
    assert parcel["status"] is ParcelStatus.IN_TRANSIT
    assert parcel["raw_status"] == "Something new"
    assert caplog.text.count("Unrecognised Asendia status") == 1


def test_nothing_mapped_is_unknown_with_one_warning(caplog):
    raw = response(ACTIVE_CODE, [event("Custom User Entry", "", "Free text", WHEN)])
    with caplog.at_level(logging.WARNING):
        parcel = normalize_parcel(raw)
    assert parcel["status"] is ParcelStatus.UNKNOWN
    assert caplog.text.count("Unrecognised Asendia status") == 1


def test_normalize_pending_placeholder():
    """A code the tracker does not know yet still shows up, silently unknown."""
    parcel = normalize_parcel({}, tracking_code=ACTIVE_CODE)
    assert parcel["barcode"] == ACTIVE_CODE
    assert parcel["status"] is ParcelStatus.UNKNOWN
    assert parcel["raw_status"] is None
    assert parcel["weight"] is None
    assert parcel["url"].endswith(ACTIVE_CODE)


def test_barcode_falls_back_to_the_response_without_an_entered_code():
    assert (
        normalize_parcel(a1_chain_sample("AS000000077US"))["barcode"] == "AS000000077US"
    )


def test_normalize_history_is_opt_in():
    assert normalize_parcel(a1_chain_sample())["history"] is None
    history = normalize_parcel(usps_relay_sample(), include_history=True)["history"]
    assert [entry["raw_status"] for entry in history][:2] == [
        "Shipment Information Received",
        "Processed by Asendia",
    ]
    assert history[-1]["status"] is ParcelStatus.IN_TRANSIT


def test_normalize_keeps_the_full_response_as_raw():
    raw = usps_relay_sample()
    parcel = normalize_parcel(raw)
    assert parcel["raw"] is raw
    assert parcel["raw"]["trackingBrandedSummary"]["trackingNumberCustomer"]


def test_trackingprogress_is_not_a_status_signal():
    raw = a1_chain_sample()
    raw["trackingBrandedSummary"]["trackingProgress"] = {"total": 5, "completed": 5}
    assert normalize_parcel(raw)["delivered"] is False


def test_new_keys_and_shapes_warn_once_by_name(caplog):
    raw = a1_chain_sample()
    raw["newTop"] = "x"
    raw["trackingBrandedSummary"]["newSummary"] = "x"
    raw["trackingBrandedSummary"]["consolidatedPackages"] = [{"a": 1}]
    raw["trackingBrandedDetail"][0]["newRow"] = "secret value"
    with caplog.at_level(logging.WARNING):
        normalize_parcel(raw)
        normalize_parcel(raw)
    assert caplog.text.count("new response field (newTop)") == 1
    assert caplog.text.count("new summary field (newSummary)") == 1
    assert caplog.text.count("new event field (newRow)") == 1
    assert caplog.text.count("consolidated packages") == 1
    assert "secret value" not in caplog.text


def test_a_non_dict_summary_is_ignored():
    raw = a1_chain_sample()
    raw["trackingBrandedSummary"] = None
    parcel = normalize_parcel(raw, tracking_code=ACTIVE_CODE)
    assert parcel["weight"] is None
    assert parcel["barcode"] == ACTIVE_CODE


# Synthetic states: the real map has none of these yet, conftest maps them.


def test_normalize_delivered_parcel():
    parcel = normalize_parcel(delivered_sample())
    assert parcel["status"] is ParcelStatus.DELIVERED
    assert parcel["delivered"] is True
    assert parcel["delivered_at"] == "2026-12-28T13:12:42+00:00"


def test_normalize_pickup_parcel_and_after_collection():
    assert normalize_parcel(pickup_sample())["pickup"] is True
    collected = normalize_parcel(collected_sample())
    assert collected["delivered"] is True
    assert collected["pickup"] is True
    assert collected["pickup_point"] is None


def test_normalize_out_for_delivery():
    assert normalize_parcel(active_sample())["status"] is ParcelStatus.OUT_FOR_DELIVERY


# ---------------------------------------------------------------------------
# sort_parcels_by_ts
# ---------------------------------------------------------------------------


def test_sort_parcels_ascending_puts_unparseable_last():
    parcels = [
        {"barcode": "a", "planned_from": "2026-05-02T10:00:00Z"},
        {"barcode": "b", "planned_from": None},
        {"barcode": "c", "planned_from": "2026-05-01T10:00:00Z"},
    ]
    ordered = [p["barcode"] for p in sort_parcels_by_ts(parcels, "planned_from")]
    assert ordered == ["c", "a", "b"]


def test_sort_parcels_descending_still_puts_unparseable_last():
    parcels = [
        {"barcode": "a", "delivered_at": "2026-05-02T10:00:00Z"},
        {"barcode": "b", "delivered_at": "nonsense"},
        {"barcode": "c", "delivered_at": "2026-05-01T10:00:00Z"},
    ]
    ordered = [
        p["barcode"]
        for p in sort_parcels_by_ts(parcels, "delivered_at", descending=True)
    ]
    assert ordered == ["a", "c", "b"]


# ---------------------------------------------------------------------------
# apply_delivered_filter
# ---------------------------------------------------------------------------


def _entry(filter_type: str, amount: int) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        options={
            CONF_DELIVERED_FILTER_TYPE: filter_type,
            CONF_DELIVERED_FILTER_AMOUNT: amount,
        },
        unique_id=DOMAIN,
    )


def _delivered_pair() -> list[dict]:
    now = datetime.now(UTC)
    return [
        {"barcode": "RECENT", "delivered_at": (now - timedelta(days=1)).isoformat()},
        {"barcode": "OLD", "delivered_at": (now - timedelta(days=30)).isoformat()},
    ]


def test_delivered_filter_by_days():
    kept = apply_delivered_filter(_delivered_pair(), _entry("days", 7))
    assert [p["barcode"] for p in kept] == ["RECENT"]


def test_delivered_filter_by_count():
    parcels = _delivered_pair()
    assert apply_delivered_filter(parcels, _entry("parcels", 1)) == parcels[:1]


def test_delivered_filter_keeps_unparseable_timestamp():
    """Better to show a parcel with a broken date than to silently drop it."""
    parcels = [{"barcode": "WEIRD", "delivered_at": "nonsense"}]
    assert apply_delivered_filter(parcels, _entry("days", 7)) == parcels


_AMS = ZoneInfo("Europe/Amsterdam")


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (
            "2026-04-29T13:00:00+02:00",
            "2026-04-29T15:00:00+02:00",
            ("2026-04-29T13:00:00+02:00", "2026-04-29T15:00:00+02:00"),
        ),
        (
            "2026-04-29T13:00:00+02:00",
            None,
            ("2026-04-29T13:00:00+02:00", "2026-04-29T23:59:59+02:00"),
        ),
        (
            "2026-04-29T13:00:00+02:00",
            "2026-04-29T13:00:00+02:00",
            ("2026-04-29T13:00:00+02:00", "2026-04-29T23:59:59+02:00"),
        ),
        (
            "2026-04-29T13:00:00",
            None,
            ("2026-04-29T13:00:00+02:00", "2026-04-29T23:59:59+02:00"),
        ),
        (
            "2026-04-29",
            None,
            ("2026-04-29T00:00:00+02:00", "2026-04-29T23:59:59+02:00"),
        ),
        (
            date(2026, 4, 29),
            date(2026, 4, 29),
            ("2026-04-29T00:00:00+02:00", "2026-04-29T23:59:59+02:00"),
        ),
        (
            "2026-04-29",
            "2026-05-01",
            ("2026-04-29T00:00:00+02:00", "2026-05-01T23:59:59+02:00"),
        ),
        (
            "2026-04-29T15:00:00+02:00",
            "2026-04-29T13:00:00+02:00",
            ("2026-04-29T13:00:00+02:00", "2026-04-29T15:00:00+02:00"),
        ),
        (
            None,
            "2026-04-29T13:00:00+02:00",
            ("2026-04-29T13:00:00+02:00", "2026-04-29T23:59:59+02:00"),
        ),
        (
            datetime(2026, 4, 29, 13, 0),
            datetime(2026, 4, 29, 15, 0),
            ("2026-04-29T13:00:00+02:00", "2026-04-29T15:00:00+02:00"),
        ),
        (
            "2026-04-29T23:30:00Z",
            None,
            ("2026-04-29T23:30:00Z", "2026-04-30T23:59:59+02:00"),
        ),
        (
            "2026-04-29T13:00:00+02:00",
            "2026-04-29",
            ("2026-04-29T13:00:00+02:00", "2026-04-29T23:59:59+02:00"),
        ),
        (
            "2026-04-29",
            "2026-04-28T10:00:00+02:00",
            ("2026-04-28T10:00:00+02:00", "2026-04-29T23:59:59+02:00"),
        ),
        (
            "2026-04-29T23:59:59+02:00",
            None,
            ("2026-04-29T23:59:59+02:00", None),
        ),
        (None, None, (None, None)),
        ("garbage", None, (None, None)),
        (12, 13, (None, None)),
    ],
)
def test_planned_window_shapes(start, end, expected):
    assert planned_window(start, end, zone=_AMS) == expected


@pytest.mark.parametrize(
    "status",
    [ParcelStatus.AT_PICKUP_POINT, ParcelStatus.RETURNING, ParcelStatus.DELIVERED],
)
def test_planned_for_status_empties_the_window(status):
    assert planned_for_status(status, "a", "b") == (None, None)


def test_planned_for_status_keeps_the_window_otherwise():
    for status in (
        ParcelStatus.REGISTERED,
        ParcelStatus.IN_TRANSIT,
        ParcelStatus.OUT_FOR_DELIVERY,
        ParcelStatus.PROBLEM,
        ParcelStatus.UNKNOWN,
    ):
        assert planned_for_status(status, "a", "b") == ("a", "b")


def test_is_pickup_sources():
    assert is_pickup(True, ParcelStatus.IN_TRANSIT) is True
    assert is_pickup(None, ParcelStatus.AT_PICKUP_POINT) is True
    assert is_pickup(None, ParcelStatus.DELIVERED, [None, ParcelStatus.AT_PICKUP_POINT])
    assert is_pickup(False, ParcelStatus.IN_TRANSIT, [ParcelStatus.IN_TRANSIT]) is False
    assert is_pickup(None, ParcelStatus.DELIVERED) is False
