"""Sensor platform for the Bringme integration."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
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
    """Set up Bringme sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            BringmeWaitingParcelsSensor(coordinator),
            BringmeLatestParcelSensor(coordinator),
            BringmeOutgoingParcelsSensor(coordinator),
            BringmeShortCodeSensor(coordinator),
            BringmeLastUpdateSensor(coordinator),
        ]
    )


class BringmeWaitingParcelsSensor(BringmeEntity, SensorEntity):
    """Number of parcels currently waiting for pickup in the Bringme Box."""

    _attr_translation_key = "waiting_parcels"
    _attr_icon = "mdi:locker-multiple"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "parcels"

    def __init__(self, coordinator: BringmeCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "waiting_parcels")

    @property
    def native_value(self) -> int:
        """Return count of waiting parcels."""
        if not self.coordinator.data:
            return 0
        return len(self.coordinator.data.waiting_parcels)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return full list of waiting parcels as attributes."""
        if not self.coordinator.data:
            return {"parcels": []}
        return {
            "box_name": self.coordinator.data.box_name,
            "parcels": [d.as_dict() for d in self.coordinator.data.waiting_parcels],
        }


class BringmeLatestParcelSensor(BringmeEntity, SensorEntity):
    """Carrier / summary of the most recently deposited waiting parcel."""

    _attr_translation_key = "latest_parcel"
    _attr_icon = "mdi:package-down"

    def __init__(self, coordinator: BringmeCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "latest_parcel")

    @property
    def native_value(self) -> str | None:
        """Return the carrier/label of the most recent waiting parcel, or None."""
        if not self.coordinator.data:
            return None
        waiting = self.coordinator.data.waiting_parcels
        if not waiting:
            return None
        latest = sorted(
            waiting,
            key=lambda d: d.last_event_time or "",
            reverse=True,
        )[0]
        return latest.carrier or latest.description or latest.status

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return details of the latest waiting parcel."""
        if not self.coordinator.data:
            return {}
        waiting = self.coordinator.data.waiting_parcels
        if not waiting:
            return {}
        latest = sorted(
            waiting,
            key=lambda d: d.last_event_time or "",
            reverse=True,
        )[0]
        return latest.as_dict()


class BringmeOutgoingParcelsSensor(BringmeEntity, SensorEntity):
    """Number of active outgoing parcels placed in the Bringme Box."""

    _attr_translation_key = "outgoing_parcels"
    _attr_icon = "mdi:package-up"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "parcels"

    def __init__(self, coordinator: BringmeCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "outgoing_parcels")

    @property
    def native_value(self) -> int:
        """Return count of outgoing parcels."""
        if not self.coordinator.data:
            return 0
        return len(self.coordinator.data.outgoing_parcels)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return outgoing parcel details."""
        if not self.coordinator.data:
            return {"parcels": []}
        return {
            "parcels": [d.as_dict() for d in self.coordinator.data.outgoing_parcels],
        }


class BringmeShortCodeSensor(BringmeEntity, SensorEntity):
    """Personal short pickup code for the Bringme Box."""

    _attr_translation_key = "pickup_code"
    _attr_icon = "mdi:dialpad"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: BringmeCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "pickup_code")

    @property
    def native_value(self) -> str | None:
        """Return the personal short QR/pickup code."""
        if not self.coordinator.data:
            return None
        return self.coordinator.data.short_qr_code


class BringmeLastUpdateSensor(BringmeEntity, SensorEntity):
    """Diagnostic timestamp of the last successful Bringme poll."""

    _attr_translation_key = "last_update"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: BringmeCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "last_update")

    @property
    def native_value(self) -> datetime | None:
        """Return last successful update datetime."""
        if not self.coordinator.data:
            return None
        return self.coordinator.data.last_updated
