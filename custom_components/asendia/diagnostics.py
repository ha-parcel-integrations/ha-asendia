"""Diagnostics support for the Asendia parcel tracker integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import AsendiaConfigEntry

# Diagnostics are pasted into public issues. Every code that identifies the
# parcel goes, and so do the facility postcodes and street lines and the free-text messages, which
# can name a hand-over code; the event
# wording, sources and codes stay because they are what a report is for.
TO_REDACT = {
    "tracking_code",
    "barcode",
    "sender",
    "receiver",
    "contents",
    "url",
    "trackingNumberVendor",
    "trackingNumberCustomer",
    "trackingNumberCustomerCarrierOriginal",
    "finalMileTrackingLink",
    "postalCode",
    "addressLine1",
    "lastMileMessage",
    "trackingServiceMessage",
    "transitTimesMessage",
    "footerText",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AsendiaConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for the Asendia config entry."""
    coordinator = entry.runtime_data.coordinator

    return {
        "entry_options": async_redact_data(dict(entry.options), TO_REDACT),
        "counts": {
            "incoming_active": len(coordinator.data or []),
            "delivered": len(coordinator.delivered or []),
            "skipped_from_fetch": len(coordinator.delivered_codes),
        },
        "polling": {
            "tier_minutes": coordinator.current_tier_minutes,
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval
                else None
            ),
            "suspended": coordinator.update_interval is None,
        },
        "incoming": async_redact_data(coordinator.data or [], TO_REDACT),
        "delivered": async_redact_data(coordinator.delivered or [], TO_REDACT),
    }
