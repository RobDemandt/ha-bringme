"""The Bringme integration."""

from __future__ import annotations

from typing import TypeAlias

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import BringmeClient
from .const import CONF_COOKIES, CONF_ORGANISATION_ID, DOMAIN
from .coordinator import BringmeCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.IMAGE,
    Platform.SENSOR,
]

BringmeConfigEntry: TypeAlias = ConfigEntry[BringmeCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: BringmeConfigEntry) -> bool:
    """Set up Bringme from a config entry."""
    session = async_create_clientsession(hass)
    client = BringmeClient(
        session=session,
        organisation_id=entry.data[CONF_ORGANISATION_ID],
        cookies=entry.data.get(CONF_COOKIES),
    )

    coordinator = BringmeCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: BringmeConfigEntry) -> None:
    """Reload entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: BringmeConfigEntry) -> bool:
    """Unload a Bringme config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
