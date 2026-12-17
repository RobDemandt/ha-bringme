"""Binary sensor platform for the Bringme integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
)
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
    """Set up Bringme binary sensors."""
    async_add_entities([BringmeParcelWaitingBinarySensor(entry.runtime_data)])


class BringmeParcelWaitingBinarySensor(BringmeEntity, BinarySensorEntity):
    """Binary sensor indicating whether at least one parcel is waiting in the Bringme Box."""

    _attr_translation_key = "parcel_waiting"
    _attr_icon = "mdi:package-variant-closed"

    def __init__(self, coordinator: BringmeCoordinator) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, "parcel_waiting")

    @property
    def is_on(self) -> bool:
        """Return True when one or more parcels are ready for pickup."""
        if not self.coordinator.data:
            return False
        return len(self.coordinator.data.waiting_parcels) > 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose waiting parcel count and box name."""
        if not self.coordinator.data:
            return {}
        waiting = self.coordinator.data.waiting_parcels
        return {
            "count": len(waiting),
            "box_name": self.coordinator.data.box_name,
            "carriers": sorted({d.carrier for d in waiting if d.carrier}),
        }
