"""Canonical parcel shape, status mapping and list helpers.

Everything in this module is a **pure function** — no I/O, no Home Assistant
objects beyond the config entry's options. That is deliberate: it keeps the
carrier-specific mapping (which you rewrite per carrier) apart from the
coordinator (which is nearly identical everywhere), and it makes the mapping
trivially unit-testable without spinning up HA.

The carrier-specific parts are :data:`_STATUS_MAP`, the event reading and
:func:`normalize_parcel`; the sort contract, the window helpers and the
delivered filter are suite-wide machinery.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta, tzinfo
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry

from .const import (
    CONF_DELIVERED_FILTER_AMOUNT,
    CONF_DELIVERED_FILTER_TYPE,
    DEFAULT_DELIVERED_FILTER_AMOUNT,
    DEFAULT_DELIVERED_FILTER_TYPE,
    HISTORY_MAX_EVENTS,
    TRACKING_URL,
    ParcelStatus,
)

_LOGGER = logging.getLogger(__name__)

# Where users report a status we do not map yet. Rewritten by the bootstrap
# script; it must point at the carrier's own repo so the log line is
# copy-pasteable straight into a new issue.
#
# The ``?template=`` parameter matters: without it the link opens a blank form,
# and the report comes back missing the version and the log line we need.
NEW_ISSUE_URL = (
    "https://github.com/ha-parcel-integrations/ha-asendia/issues/new"
    "?template=unrecognised_status.yml"
)

# Keyed on (eventSource, eventCode): the same code means different things per
# source. Free-text entries without a code are never mapped.
_STATUS_MAP: dict[tuple[str, str], ParcelStatus] = {
    ("A1 Imported Data", "1"): ParcelStatus.REGISTERED,
    ("A1 Imported Data", "1.1"): ParcelStatus.REGISTERED,
    ("A1 Imported Data", "1.2"): ParcelStatus.REGISTERED,
    ("A1 Processed Data", "2"): ParcelStatus.IN_TRANSIT,
    ("A1 Sorted Data", "2.1"): ParcelStatus.IN_TRANSIT,
    ("A1 Manifested Data", "2.2"): ParcelStatus.IN_TRANSIT,
    ("A1 Manifested Data", "2.3"): ParcelStatus.IN_TRANSIT,
    ("A1 Manual Entry", "ME3"): ParcelStatus.IN_TRANSIT,
    ("A1 Manual Entry", "ME4"): ParcelStatus.IN_TRANSIT,
    ("FullTrack API", "CHECKIN"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "MA"): ParcelStatus.REGISTERED,
    ("USPS TrackV2 API", "TM"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "B1"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "10"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "BB"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "DD"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "EF"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "D0"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "E0"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "F0"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "MF"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "DG"): ParcelStatus.OUT_FOR_DELIVERY,
    ("USPS TrackV2 API", "I0"): ParcelStatus.DELIVERED,
}

# Mapped from the code's place in the sequence, never seen on a real parcel.
_UNCONFIRMED: frozenset[tuple[str, str]] = frozenset(
    {
        ("A1 Imported Data", "1.1"),
        ("A1 Imported Data", "1.2"),
        ("A1 Manifested Data", "2.3"),
        ("A1 Manual Entry", "ME3"),
        ("A1 Manual Entry", "ME4"),
    }
)

# A coded row whose code is new but whose wording is known still maps.
_WORDING_MAP: dict[tuple[str, str], ParcelStatus] = {
    ("A1 Imported Data", "shipment information received"): ParcelStatus.REGISTERED,
    ("A1 Processed Data", "processed by asendia"): ParcelStatus.IN_TRANSIT,
    ("A1 Sorted Data", "sorted by asendia"): ParcelStatus.IN_TRANSIT,
    ("A1 Manifested Data", "dispatched by asendia"): ParcelStatus.IN_TRANSIT,
    ("FullTrack API", "check-in asendia facility"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "pre-shipment, usps awaiting item"): ParcelStatus.REGISTERED,
    ("USPS TrackV2 API", "arrived at usps regional facility"): ParcelStatus.IN_TRANSIT,
    ("USPS TrackV2 API", "out for delivery"): ParcelStatus.OUT_FOR_DELIVERY,
    ("USPS TrackV2 API", "delivered"): ParcelStatus.DELIVERED,
}

_KNOWN_TOP_KEYS = frozenset(
    {
        "trackingBrandedSummary",
        "trackingBrandedDetail",
        "trackingServiceMessage",
        "transitTimesMessage",
        "footerText",
        "responseStatus",
    }
)
_KNOWN_SUMMARY_KEYS = frozenset(
    {
        "destinationCountry",
        "destinationCountryIso2",
        "lastMileMessage",
        "finalMileTrackingLink",
        "trackingNumberVendor",
        "trackingNumberCustomer",
        "trackingNumberCustomerCarrierOriginal",
        "service",
        "weight",
        "trackingProgress",
        "consolidatedPackages",
    }
)
_KNOWN_ROW_KEYS = frozenset(
    {"eventCode", "eventDescription", "eventLocationDetails", "eventOn", "eventSource"}
)

_LB_TO_KG = 0.45359237

# Everything already warned about this session, so each unknown logs once.
_unmapped_statuses_logged: set[str] = set()


def _warn_once(key: str, message: str, *args: object) -> None:
    """Log one WARNING per unknown, with the issue link to report it."""
    if key in _unmapped_statuses_logged:
        return
    _unmapped_statuses_logged.add(key)
    text = message % args
    _LOGGER.warning(
        "%s Help us map it, open an issue and paste this line: %s",
        text,
        NEW_ISSUE_URL,
    )


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def map_event(event: dict) -> ParcelStatus | None:
    """Map one tracking row to a canonical status, or ``None`` when unmapped.

    An unmapped row warns once with its source and code only: the wording of a
    free-text entry can carry anything.
    """
    source = _text(event.get("eventSource"))
    code = _text(event.get("eventCode"))
    if code:
        mapped = _STATUS_MAP.get((source, code))
        if mapped is not None and (source, code) in _UNCONFIRMED:
            _warn_once(
                f"unconfirmed:{source}:{code}",
                "Asendia status (source=%s, code=%s) is read as '%s' without "
                "having been seen on a real parcel; please confirm it.",
                source,
                code,
                mapped,
            )
        if mapped is None:
            mapped = _WORDING_MAP.get(
                (source, _text(event.get("eventDescription")).casefold())
            )
        if mapped is not None:
            return mapped
    _warn_once(
        f"status:{source}:{code}",
        "Unrecognised Asendia status (source=%s, code=%s), reported from the "
        "previous mapped event or as 'unknown'.",
        source or "-",
        code or "-",
    )
    return None


def _warn_new_keys(raw: dict, summary: dict, events: list[dict]) -> None:
    for scope, keys, known in (
        ("response", raw.keys(), _KNOWN_TOP_KEYS),
        ("summary", summary.keys(), _KNOWN_SUMMARY_KEYS),
        ("event", {key for event in events for key in event}, _KNOWN_ROW_KEYS),
    ):
        for key in sorted(set(keys) - known):
            _warn_once(
                f"key:{scope}:{key}",
                "Asendia sent a new %s field (%s).",
                scope,
                key,
            )
    if summary.get("consolidatedPackages") not in (None, [], {}):
        _warn_once(
            "shape:consolidatedPackages",
            "Asendia sent consolidated packages, a shape not seen before.",
        )


def event_time(event: dict) -> datetime | None:
    """Parse a row's ``eventOn``; a time without an offset is read as UTC."""
    value = event.get("eventOn")
    source = _text(event.get("eventSource")) or "-"
    if not isinstance(value, str) or not value:
        _warn_once(
            f"time:missing:{source}",
            "Asendia sent an event without a time (source=%s).",
            source,
        )
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        _warn_once(
            f"time:unreadable:{source}",
            "Asendia sent an event time that cannot be read (source=%s).",
            source,
        )
        return None
    if parsed.tzinfo is None:
        _warn_once(
            f"time:naive:{source}",
            "Asendia sent an event time without a timezone (source=%s); it is "
            "read as UTC, which may be off by some hours.",
            source,
        )
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def ordered_events(raw: dict) -> list[tuple[datetime | None, dict]]:
    """Return ``(time, row)`` pairs oldest first; rows without a time go first."""
    rows = [
        event
        for event in raw.get("trackingBrandedDetail") or []
        if isinstance(event, dict)
    ]
    timed: list[tuple[datetime, dict]] = []
    untimed: list[tuple[datetime | None, dict]] = []
    # The API lists newest first; reversing before a stable sort puts rows
    # with equal times oldest first, so the API's newest stays last.
    for event in reversed(rows):
        moment = event_time(event)
        if moment is None:
            untimed.append((None, event))
        else:
            timed.append((moment, event))
    timed.sort(key=lambda item: item[0])
    return [*untimed, *timed]


def parse_weight(value: Any) -> float | None:
    """Return the weight in kilograms from a ``"<n> lb"`` string."""
    if not isinstance(value, str) or not value.strip():
        return None
    parts = value.split()
    if len(parts) == 2:
        try:
            amount = float(parts[0])
        except ValueError:
            amount = None
        unit = parts[1].casefold()
        if amount is not None and amount <= 0:
            return None
        if amount is not None and unit in ("lb", "lbs"):
            return round(amount * _LB_TO_KG, 3)
        if amount is not None and unit == "kg":
            return amount
    _warn_once(
        "shape:weight",
        "Asendia sent a weight in a format not seen before.",
    )
    return None


def parse_iso(value: str | None) -> datetime | None:
    """Parse an ISO 8601 string to an aware datetime, or ``None`` on failure.

    Naive values are treated as UTC so a list always sorts without crashing on
    a mixed set.
    """
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def build_history(
    events: list[tuple[datetime | None, dict, ParcelStatus | None]],
    *,
    max_events: int = HISTORY_MAX_EVENTS,
) -> list[dict]:
    """Build the canonical ``history`` list from rows already ordered oldest first."""
    history: list[dict] = []
    seen: set[tuple[str, ParcelStatus | None, str | None]] = set()
    for moment, event, status in events:
        if moment is None:
            continue
        timestamp = moment.isoformat()
        raw_status = (
            _text(event.get("eventDescription"))
            or _text(event.get("eventCode"))
            or None
        )
        # USPS relays one scan under two codes with the same time and wording.
        key = (timestamp, status, raw_status)
        if key in seen:
            continue
        seen.add(key)
        history.append(
            {"timestamp": timestamp, "status": status, "raw_status": raw_status}
        )
    return history[-max_events:]


def tracking_url(tracking_code: str | None) -> str | None:
    """Construct the consumer tracking deep-link for a parcel."""
    if not tracking_code:
        return None
    return TRACKING_URL.format(tracking_code=tracking_code)


def _moment(value: Any, zone: tzinfo) -> tuple[datetime, bool, str] | None:
    """Return ``(aware datetime, date_only, text)`` for a carrier time, or ``None``.

    A naive time or a bare date gets ``zone``; an aware time keeps its offset
    and, when it came in as a string, its own spelling.
    """
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        moment = datetime.combine(value, time.min, tzinfo=zone)
        return moment, True, moment.isoformat()
    elif isinstance(value, str) and value:
        try:
            if len(value) == 10:
                moment = datetime.combine(
                    date.fromisoformat(value), time.min, tzinfo=zone
                )
                return moment, True, moment.isoformat()
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        if parsed.tzinfo:
            return parsed, False, value
    else:
        return None
    moment = parsed if parsed.tzinfo else parsed.replace(tzinfo=zone)
    return moment, False, moment.isoformat()


def _end_of_day(moment: datetime, zone: tzinfo) -> datetime:
    local = moment.astimezone(zone)
    return datetime.combine(local.date(), time(23, 59, 59), tzinfo=zone)


def planned_window(
    start: Any, end: Any, *, zone: tzinfo
) -> tuple[str | None, str | None]:
    """Return ``(planned_from, planned_to)`` in the canonical window shape.

    ``start`` and ``end`` are ISO strings, dates or datetimes, or ``None``; an
    epoch number must be converted first (see ``to_iso_timestamp``). A window
    keeps both ends. One moment with a time ends at ``23:59:59`` the same local
    day; a date covers ``00:00:00`` to ``23:59:59``; two dates run from the
    first day's start to the last day's end. Equal values are one moment,
    reversed values are swapped, and ``planned_to`` is never set without
    ``planned_from``. ``zone`` is the carrier's own zone: it dates naive times
    and bare dates and decides which day a moment ends on, so a ``Z`` moment
    still ends on the carrier's local day. When nothing is left of that day
    after the moment, there is no ``planned_to``.
    """
    first = _moment(start, zone)
    last = _moment(end, zone)
    if first is None:
        first, last = last, None
    if first is None:
        return None, None

    def closing(moment: tuple[datetime, bool, str]) -> datetime:
        return _end_of_day(moment[0], zone) if moment[1] else moment[0]

    if last is not None and closing(last) < first[0]:
        first, last = last, first
    if last is not None and closing(last) == first[0]:
        last = None

    if last is None:
        end_of_day = _end_of_day(first[0], zone)
        return first[2], end_of_day.isoformat() if end_of_day > first[0] else None
    return first[2], closing(last).isoformat() if last[1] else last[2]


_NO_WINDOW_STATUSES = frozenset(
    {ParcelStatus.AT_PICKUP_POINT, ParcelStatus.RETURNING, ParcelStatus.DELIVERED}
)


def planned_for_status(
    status: ParcelStatus, planned_from: str | None, planned_to: str | None
) -> tuple[str | None, str | None]:
    """Empty the delivery window once the parcel is at its destination or done."""
    if status in _NO_WINDOW_STATUSES:
        return None, None
    return planned_from, planned_to


def is_pickup(
    route_flag: bool | None,
    status: ParcelStatus,
    event_statuses: Iterable[ParcelStatus | None] = (),
) -> bool:
    """Whether the delivery route ends at a pickup point.

    The carrier's own route flag wins; otherwise the parcel having reached
    ``AT_PICKUP_POINT`` at any point counts, so the value survives collection.
    """
    if route_flag:
        return True
    return status is ParcelStatus.AT_PICKUP_POINT or any(
        event is ParcelStatus.AT_PICKUP_POINT for event in event_statuses
    )


def normalize_parcel(
    raw: dict, *, tracking_code: str | None = None, include_history: bool = False
) -> dict:
    """Return a carrier-agnostic parcel dict with the full response under ``raw``.

    ``tracking_code`` is the code the user entered; an empty ``raw`` is a code
    the tracker does not know (yet).
    """
    summary = raw.get("trackingBrandedSummary")
    if not isinstance(summary, dict):
        summary = {}
    rows = ordered_events(raw)
    _warn_new_keys(raw, summary, [event for _, event in rows])
    events = [(moment, event, map_event(event)) for moment, event in rows]

    current: tuple[datetime | None, dict, ParcelStatus | None] | None = None
    for item in reversed(events):
        if item[2] is not None:
            current = item
            break
    status = current[2] if current and current[2] else ParcelStatus.UNKNOWN
    newest = events[-1][1] if events else {}
    delivered = status is ParcelStatus.DELIVERED
    delivered_at = (
        current[0].isoformat() if delivered and current and current[0] else None
    )

    pickup = is_pickup(None, status, (item[2] for item in events))
    barcode = (
        tracking_code
        or _text(summary.get("trackingNumberCustomerCarrierOriginal"))
        or None
    )
    link = _text(summary.get("finalMileTrackingLink"))

    return {
        "carrier": "Asendia",
        "barcode": barcode,
        "sender": None,
        "receiver": None,
        "contents": None,
        "status": status,
        "raw_status": _text(newest.get("eventDescription"))
        or _text(newest.get("eventCode"))
        or None,
        "delivered": delivered,
        "delivered_at": delivered_at,
        "planned_from": None,
        "planned_to": None,
        "pickup": pickup,
        "pickup_point": None,
        "url": link or tracking_url(barcode),
        "weight": parse_weight(summary.get("weight")),
        "dimensions": None,
        "history": build_history(events) if include_history else None,
        "raw": raw,
    }


def sort_parcels_by_ts(
    parcels: list[dict], key_field: str, *, descending: bool = False
) -> list[dict]:
    """Return normalised parcels sorted by the ISO timestamp at ``key_field``.

    The suite's sort contract: incoming/outgoing ascending on ``planned_from``,
    delivered descending on ``delivered_at``. Parcels whose value is missing or
    unparseable always sort to the end, regardless of ``descending``.
    """
    with_ts: list[tuple[datetime, dict]] = []
    without_ts: list[dict] = []
    for parcel in parcels:
        parsed = parse_iso(parcel.get(key_field))
        if parsed is None:
            without_ts.append(parcel)
        else:
            with_ts.append((parsed, parcel))
    with_ts.sort(key=lambda item: item[0], reverse=descending)
    return [parcel for _, parcel in with_ts] + without_ts


def apply_delivered_filter(parcels: list[dict], entry: ConfigEntry) -> list[dict]:
    """Trim the delivered list per the entry's retention option.

    ``parcels`` must already be sorted newest-first. ``days`` keeps deliveries
    from the last N days (an unparseable ``delivered_at`` is kept rather than
    silently dropped); the ``parcels`` type keeps the N most recent. Parcels
    stay *tracked* either way — this only controls what the delivered sensor
    shows.
    """
    options = entry.options
    filter_type = options.get(CONF_DELIVERED_FILTER_TYPE, DEFAULT_DELIVERED_FILTER_TYPE)
    amount = int(
        options.get(CONF_DELIVERED_FILTER_AMOUNT, DEFAULT_DELIVERED_FILTER_AMOUNT)
    )
    if filter_type == "days":
        cutoff = datetime.now(UTC) - timedelta(days=amount)
        return [
            parcel
            for parcel in parcels
            if (parsed := parse_iso(parcel.get("delivered_at"))) is None
            or parsed >= cutoff
        ]
    return parcels[:amount]
