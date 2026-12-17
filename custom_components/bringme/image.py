"""Image platform for the Bringme personal pickup QR code."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.image import ImageEntity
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
    """Set up Bringme image entities."""
    async_add_entities([BringmeQrCodeImage(hass, entry.runtime_data)])


class BringmeQrCodeImage(BringmeEntity, ImageEntity):
    """Image entity exposing the user's personal Bringme Box pickup QR code."""

    _attr_translation_key = "pickup_qr_code"
    _attr_content_type = "image/png"
    _attr_entity_registry_enabled_default = False

    def __init__(self, hass: HomeAssistant, coordinator: BringmeCoordinator) -> None:
        """Initialize the QR code image entity."""
        BringmeEntity.__init__(self, coordinator, "pickup_qr_code")
        ImageEntity.__init__(self, hass)

    @property
    def image_last_updated(self) -> datetime | None:
        """Return timestamp when QR code was last refreshed."""
        if not self.coordinator.data or not self.coordinator.data.qr_code_png:
            return None
        return self.coordinator.data.last_updated

    async def async_image(self) -> bytes | None:
        """Return bytes of the personal Bringme QR code PNG."""
        if not self.coordinator.data:
            return None
        return self.coordinator.data.qr_code_png
