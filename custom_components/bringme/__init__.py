"""The Bringme integration."""

from __future__ import annotations

import base64
from typing import TypeAlias

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType

from .api import BringmeAuthError, BringmeClient, BringmeError
from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_REFRESH,
    CONF_BOX_NAME,
    CONF_COOKIES,
    CONF_ORGANISATION_ID,
    DOMAIN,
    SERVICE_GET_PICKUP_CODE,
)
from .coordinator import BringmeCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_GET_PICKUP_CODE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
        vol.Optional(ATTR_REFRESH, default=False): bool,
    }
)

BringmeConfigEntry: TypeAlias = ConfigEntry[BringmeCoordinator]

_DEPRECATED_ENTITIES: tuple[tuple[Platform, str], ...] = (
    (Platform.SENSOR, "pickup_code"),
    (Platform.IMAGE, "pickup_qr_code"),
)


def _resolve_config_entry(
    hass: HomeAssistant, config_entry_id: str | None
) -> BringmeConfigEntry:
    """Return the loaded Bringme config entry targeted by a service call."""
    if config_entry_id:
        entry = hass.config_entries.async_get_entry(config_entry_id)
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError(
                f"Bringme config entry '{config_entry_id}' was not found"
            )
        if entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(
                f"Bringme config entry '{config_entry_id}' is not loaded"
            )
        return entry

    loaded_entries: list[BringmeConfigEntry] = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    if not loaded_entries:
        raise ServiceValidationError("No loaded Bringme integration entries found")
    if len(loaded_entries) > 1:
        raise ServiceValidationError(
            "Multiple Bringme accounts are configured; specify config_entry_id"
        )
    return loaded_entries[0]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Bringme domain and register admin-only actions."""

    async def _async_handle_get_pickup_code(call: ServiceCall) -> ServiceResponse:
        """Return personal pickup code, QR code, and waiting parcel pickup codes."""
        entry = _resolve_config_entry(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
        coordinator = entry.runtime_data
        force_refresh: bool = call.data[ATTR_REFRESH]

        try:
            short_code, qr_png = await coordinator.client.async_get_pickup_qr(
                force_refresh=force_refresh
            )
        except BringmeAuthError as err:
            entry.async_start_reauth(hass)
            raise HomeAssistantError(str(err)) from err
        except BringmeError as err:
            raise HomeAssistantError(str(err)) from err

        coordinator.persist_cookies()

        qr_b64 = base64.b64encode(qr_png).decode("ascii") if qr_png else None
        qr_data_uri = f"data:image/png;base64,{qr_b64}" if qr_b64 else None
        data = coordinator.data

        parcels = [
            {
                "id": parcel.id,
                "box_name": parcel.box_name,
                "carrier": parcel.carrier,
                "status": parcel.status,
                "pickup_code": parcel.pickup_code,
                "manual_pickup_code": parcel.manual_pickup_code,
            }
            for parcel in (data.waiting_parcels if data else [])
        ]

        return {
            "config_entry_id": entry.entry_id,
            "box_name": data.box_name if data else entry.data.get(CONF_BOX_NAME),
            "short_code": short_code,
            "qr_code_mime_type": "image/png" if qr_b64 else None,
            "qr_code_base64": qr_b64,
            "qr_code_data_uri": qr_data_uri,
            "parcels": parcels,
        }

    if not hass.services.has_service(DOMAIN, SERVICE_GET_PICKUP_CODE):
        async_register_admin_service(
            hass,
            DOMAIN,
            SERVICE_GET_PICKUP_CODE,
            _async_handle_get_pickup_code,
            schema=SERVICE_GET_PICKUP_CODE_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    return True


def _async_cleanup_deprecated_entities(
    hass: HomeAssistant, entry: BringmeConfigEntry
) -> None:
    """Remove deprecated pickup code sensor and QR image entities from the registry."""
    ent_reg = er.async_get(hass)
    for platform, suffix in _DEPRECATED_ENTITIES:
        if entity_id := ent_reg.async_get_entity_id(
            platform, DOMAIN, f"{entry.entry_id}_{suffix}"
        ):
            ent_reg.async_remove(entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: BringmeConfigEntry) -> bool:
    """Set up Bringme from a config entry."""
    _async_cleanup_deprecated_entities(hass, entry)

    session = async_create_clientsession(hass)
    client = BringmeClient(
        session=session,
        organisation_id=entry.data[CONF_ORGANISATION_ID],
        cookies=entry.data.get(CONF_COOKIES),
    )

    coordinator = BringmeCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BringmeConfigEntry) -> bool:
    """Unload a Bringme config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
