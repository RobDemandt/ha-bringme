"""Diagnostics support for Bringme (redacts all personal & auth data)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import BringmeConfigEntry

TO_REDACT = {
    "cookies",
    "email",
    "organisation_id",
    "pickup_code",
    "manual_pickup_code",
    "short_qr_code",
    "compartment_id",
    "process_id",
    "id",
    "reference",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: BringmeConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics for a Bringme config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry_data": async_redact_data(dict(entry.data), TO_REDACT),
        "entry_options": dict(entry.options),
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "waiting_count": len(data.waiting_parcels) if data else 0,
            "outgoing_count": len(data.outgoing_parcels) if data else 0,
            "inactive_count": len(data.inactive) if data else 0,
            "has_qr_code": bool(data and data.qr_code_png),
            "active_parcels": [
                async_redact_data(d.as_dict(), TO_REDACT)
                for d in (data.active if data else [])
            ],
        },
    }
