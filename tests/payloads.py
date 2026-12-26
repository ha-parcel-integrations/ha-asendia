"""Sample Asendia responses shared by the test modules.

Built from the live shape with every identifier replaced. ``SYNTHETIC_SOURCE``
rows stand in for the delivered, out-for-delivery and pickup wording no real
parcel has shown yet; ``conftest.py`` maps them only inside the tests.
"""

from __future__ import annotations

ACTIVE_CODE = "AS000000001US"
DELIVERED_CODE = "AS000000002US"
SYNTHETIC_SOURCE = "Synthetic Test Source"

A1_IMPORTED = "A1 Imported Data"
A1_PROCESSED = "A1 Processed Data"
A1_SORTED = "A1 Sorted Data"
A1_MANIFESTED = "A1 Manifested Data"
FULLTRACK = "FullTrack API"
USPS = "USPS TrackV2 API"


def event(
    source: str,
    code: str,
    description: str,
    on: str | None,
    *,
    city: str = "Example City",
) -> dict:
    """One row of ``trackingBrandedDetail``."""
    return {
        "eventCode": code,
        "eventDescription": description,
        "eventLocationDetails": {
            "addressLine1": "1 Example Street",
            "city": city,
            "province": "NY",
            "postalCode": "00000",
            "countryIso2": "US",
            "countryName": "United States",
        },
        "eventOn": on,
        "eventSource": source,
    }


def response(code: str, events: list[dict], *, link: str = "") -> dict:
    """A full ``responseStatusCode`` 200 answer; ``events`` newest first."""
    return {
        "trackingBrandedSummary": {
            "destinationCountry": "Canada",
            "destinationCountryIso2": "CA",
            "lastMileMessage": "",
            "finalMileTrackingLink": link,
            "trackingNumberVendor": "VENDOR0000000",
            "trackingNumberCustomer": "CUSTOMER-REF-0",
            "trackingNumberCustomerCarrierOriginal": code,
            "service": "e-PAQ Plus ePacket Canada Customs Prepaid",
            "weight": "1.05 lb",
            "trackingProgress": {"total": 5, "completed": 2},
            "consolidatedPackages": None,
        },
        "trackingBrandedDetail": events,
        "trackingServiceMessage": "",
        "transitTimesMessage": "",
        "footerText": None,
        "responseStatus": {"responseStatusCode": 200, "responseStatusMessage": ""},
    }


def not_found_body() -> dict:
    """The answer for a code the tracker does not know."""
    return {
        "trackingBrandedSummary": None,
        "trackingBrandedDetail": None,
        "trackingServiceMessage": None,
        "transitTimesMessage": None,
        "footerText": None,
        "responseStatus": {
            "responseStatusCode": 204,
            "responseStatusMessage": "There were no package data found.",
        },
    }


def customer_body(status: int = 200) -> dict:
    """The settings check's answer."""
    return {"responseStatus": {"responseStatusCode": status}}


A1_CHAIN = [
    event(
        FULLTRACK, "CHECKIN", "Check-in Asendia facility", "2026-12-23T22:00:00+00:00"
    ),
    event(
        A1_MANIFESTED,
        "2.2",
        "Dispatched by Asendia",
        "2026-12-23T21:10:19.672069+00:00",
    ),
    event(A1_SORTED, "2.1", "Sorted by Asendia", "2026-12-23T13:11:15.092976+00:00"),
    event(
        A1_PROCESSED, "2", "Processed by Asendia", "2026-12-22T02:19:21.512274+00:00"
    ),
    event(
        A1_IMPORTED,
        "1",
        "Shipment Information Received",
        "2026-12-16T03:50:33.332+00:00",
    ),
]


def a1_chain_sample(code: str = ACTIVE_CODE) -> dict:
    """A parcel inside Asendia's own network."""
    return response(code, [dict(row) for row in A1_CHAIN])


def usps_relay_sample(code: str = ACTIVE_CODE) -> dict:
    """A parcel handed to USPS: interleaved sources and mixed clocks, as seen live."""
    return response(
        code,
        [
            event(
                USPS, "BB", "Arrived at USPS Regional Facility", "2026-12-24T01:09:00"
            ),
            event(
                USPS, "10", "Arrived at USPS Regional Facility", "2026-12-24T01:09:00"
            ),
            event(
                A1_MANIFESTED,
                "2.2",
                "Dispatched by Asendia",
                "2026-12-23T21:10:19.672069+00:00",
            ),
            event(USPS, "B1", "Customs Clearance", "2026-12-23T19:49:00"),
            event(
                USPS,
                "TM",
                "Shipment Received, Package Acceptance Pending",
                "2026-12-23T19:40:00",
            ),
            event(
                A1_SORTED,
                "2.1",
                "Sorted by Asendia",
                "2026-12-23T13:11:15.092976+00:00",
            ),
            event(
                USPS, "MA", "Pre-Shipment, USPS Awaiting Item", "2026-12-23T00:00:00"
            ),
            event(
                A1_PROCESSED,
                "2",
                "Processed by Asendia",
                "2026-12-22T02:19:21.512274+00:00",
            ),
            event(
                A1_IMPORTED,
                "1",
                "Shipment Information Received",
                "2026-12-16T03:50:33.332+00:00",
            ),
        ],
        link="https://tracking.example-final-mile.test/?id=VENDOR0000000",
    )


def _synthetic(code: str, top: list[dict]) -> dict:
    return response(code, [*top, *[dict(row) for row in A1_CHAIN]])


def active_sample(code: str = ACTIVE_CODE) -> dict:
    """An out-for-delivery parcel (synthetic final row)."""
    return _synthetic(
        code,
        [
            event(
                SYNTHETIC_SOURCE, "OFD", "Out for delivery", "2026-12-28T08:46:00+00:00"
            )
        ],
    )


def delivered_sample(
    code: str = DELIVERED_CODE, on: str = "2026-12-28T13:12:42+00:00"
) -> dict:
    """A delivered parcel (synthetic final rows)."""
    return _synthetic(
        code,
        [
            event(SYNTHETIC_SOURCE, "DLV", "Delivered", on),
            event(
                SYNTHETIC_SOURCE, "OFD", "Out for delivery", "2026-12-28T08:46:00+00:00"
            ),
        ],
    )


def pickup_sample(code: str = ACTIVE_CODE) -> dict:
    """A parcel waiting at a pickup point (synthetic final row)."""
    return _synthetic(
        code,
        [
            event(
                SYNTHETIC_SOURCE,
                "PUP",
                "Ready for collection",
                "2026-12-28T09:00:00+00:00",
            )
        ],
    )


def collected_sample(code: str = ACTIVE_CODE) -> dict:
    """A pickup parcel that was collected (synthetic final rows)."""
    return _synthetic(
        code,
        [
            event(SYNTHETIC_SOURCE, "DLV", "Delivered", "2026-12-28T16:00:00+00:00"),
            event(
                SYNTHETIC_SOURCE,
                "PUP",
                "Ready for collection",
                "2026-12-28T09:00:00+00:00",
            ),
        ],
    )


def status_sample(synthetic_code: str, code: str = ACTIVE_CODE) -> dict:
    """A parcel whose newest row is one synthetic code."""
    return _synthetic(
        code,
        [
            event(
                SYNTHETIC_SOURCE,
                synthetic_code,
                synthetic_code.title(),
                "2026-12-28T10:00:00+00:00",
            )
        ],
    )
