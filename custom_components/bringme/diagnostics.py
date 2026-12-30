"""Diagnostics support for Bringme (redacts all personal & auth data)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import BringmeConfigEntry

TO_REDACT = {
    "box_name",
    "carrier",
    "compartment_id",
    "cookies",
    "description",
    "email",
    "id",
    "manual_pickup_code",
    "organisation_id",
    "pickup_code",
    "pickup_point",
    "process_id",
    "reference",
    "short_qr_code",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: BringmeConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics for a Bringme config entry."""
    coordinator = getattr(entry, "runtime_data", None)
    data = coordinator.data if coordinator is not None else None
    return {
        "entry_data": async_redact_data(dict(entry.data), TO_REDACT),
        "entry_options": dict(entry.options),
        "coordinator": (
            {
                "last_update_success": coordinator.last_update_success,
                "waiting_count": len(data.waiting_parcels) if data else 0,
                "outgoing_count": len(data.outgoing_parcels) if data else 0,
                "inactive_count": len(data.inactive) if data else 0,
                "has_qr_code": coordinator.client.has_qr_code,
                "active_parcels": [
                    async_redact_data(d.as_dict(), TO_REDACT)
                    for d in (data.active if data else [])
                ],
            }
            if coordinator is not None
            else None
        ),
    }
