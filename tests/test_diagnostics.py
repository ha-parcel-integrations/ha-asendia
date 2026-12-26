"""Tests for Asendia diagnostics."""

from datetime import timedelta
import json
from unittest.mock import MagicMock

from custom_components.asendia.diagnostics import async_get_config_entry_diagnostics
from custom_components.asendia.parcels import normalize_parcel

from .payloads import ACTIVE_CODE, usps_relay_sample


async def test_diagnostics_redacts_and_counts(hass):
    """Diagnostics get pasted into public issues — nothing identifying may survive."""
    entry = MagicMock()
    entry.options = {"parcels": [{"tracking_code": ACTIVE_CODE}]}
    entry.runtime_data.coordinator.current_tier_minutes = 45
    entry.runtime_data.coordinator.update_interval = timedelta(minutes=45)
    raw = usps_relay_sample()
    raw["trackingServiceMessage"] = "Handed over as HANDOVER000"
    raw["trackingBrandedSummary"]["lastMileMessage"] = "Track HANDOVER000"
    entry.runtime_data.coordinator.data = [
        normalize_parcel(raw, tracking_code=ACTIVE_CODE, include_history=True)
    ]
    entry.runtime_data.coordinator.delivered = []
    entry.runtime_data.coordinator.delivered_codes = set()

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["counts"] == {
        "incoming_active": 1,
        "delivered": 0,
        "skipped_from_fetch": 0,
    }
    assert result["polling"] == {
        "tier_minutes": 45,
        "update_interval_seconds": 2700.0,
        "suspended": False,
    }
    assert result["entry_options"]["parcels"][0]["tracking_code"] == "**REDACTED**"
    parcel = result["incoming"][0]
    assert parcel["barcode"] == "**REDACTED**"
    assert parcel["url"] == "**REDACTED**"
    summary = parcel["raw"]["trackingBrandedSummary"]
    for field in (
        "trackingNumberVendor",
        "trackingNumberCustomer",
        "trackingNumberCustomerCarrierOriginal",
        "finalMileTrackingLink",
    ):
        assert summary[field] == "**REDACTED**"
    for row in parcel["raw"]["trackingBrandedDetail"]:
        assert row["eventLocationDetails"]["postalCode"] == "**REDACTED**"
        assert row["eventLocationDetails"]["addressLine1"] == "**REDACTED**"
    text = json.dumps(result, default=str)
    for secret in (
        ACTIVE_CODE,
        "VENDOR0000000",
        "CUSTOMER-REF-0",
        "00000",
        "HANDOVER000",
    ):
        assert secret not in text
    # what a status report needs survives
    assert parcel["status"] == "in_transit"
    assert parcel["raw"]["trackingBrandedDetail"][0]["eventCode"] == "BB"
    assert summary["service"]


async def test_diagnostics_reports_suspended_polling(hass):
    """update_interval None (Section 2.1's full stop) must be visible, not just absent."""
    entry = MagicMock()
    entry.options = {"parcels": []}
    entry.runtime_data.coordinator.current_tier_minutes = None
    entry.runtime_data.coordinator.update_interval = None
    entry.runtime_data.coordinator.data = []
    entry.runtime_data.coordinator.delivered = []

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["polling"] == {
        "tier_minutes": None,
        "update_interval_seconds": None,
        "suspended": True,
    }
