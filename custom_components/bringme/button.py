"""Button platform for the Bringme integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import BringmeConfigEntry
from .coordinator import BringmeCoordinator
from .entity import BringmeEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BringmeConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Bringme buttons."""
    async_add_entities([BringmeRefreshButton(entry.runtime_data)])


class BringmeRefreshButton(BringmeEntity, ButtonEntity):
    """Button to trigger an immediate Bringme Box refresh."""

    _attr_translation_key = "refresh"
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator: BringmeCoordinator) -> None:
        """Initialize the refresh button."""
        super().__init__(coordinator, "refresh")

    async def async_press(self) -> None:
        """Trigger an immediate coordinator refresh."""
        await self.coordinator.async_request_refresh()
