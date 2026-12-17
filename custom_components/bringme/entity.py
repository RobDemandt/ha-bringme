"""Base entity for the Bringme integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_BOX_NAME, CONF_EMAIL, CONF_ORGANISATION_ID, DOMAIN
from .coordinator import BringmeCoordinator


class BringmeEntity(CoordinatorEntity[BringmeCoordinator]):
    """Shared base class for Bringme Box entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: BringmeCoordinator, unique_suffix: str) -> None:
        """Initialize the Bringme entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        org_id = entry.data[CONF_ORGANISATION_ID]
        box_name = (
            (coordinator.data.box_name if coordinator.data else None)
            or entry.data.get(CONF_BOX_NAME)
            or entry.data.get(CONF_EMAIL)
            or "Box"
        )
        self._attr_unique_id = f"{entry.entry_id}_{unique_suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{org_id}_{entry.entry_id}")},
            name=f"Bringme {box_name}",
            manufacturer="Bringme",
            model="Bringme Box",
            configuration_url=f"https://app.bringme.com/{org_id}",
        )
