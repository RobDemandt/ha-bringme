"""DataUpdateCoordinator for the Bringme integration."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import BringmeAuthError, BringmeClient, BringmeData, BringmeDelivery, BringmeError
from .const import (
    CONF_BOX_NAME,
    CONF_COOKIES,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_PARCEL_DEPOSITED,
    EVENT_PARCEL_PICKED_UP,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)


class BringmeCoordinator(DataUpdateCoordinator[BringmeData]):
    """Coordinator managing polling and event emission for a Bringme Box account."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        client: BringmeClient,
    ) -> None:
        """Initialize the Bringme coordinator."""
        scan_interval = config_entry.options.get(
            CONF_SCAN_INTERVAL,
            DEFAULT_SCAN_INTERVAL,
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{config_entry.entry_id}",
            update_interval=timedelta(seconds=scan_interval),
            config_entry=config_entry,
        )
        self.client = client
        self._known_waiting: dict[str, BringmeDelivery] | None = None

    def persist_cookies(self, box_name: str | None = None) -> None:
        """Persist rotated session cookies and discovered box name back to the config entry."""
        new_cookies = self.client.export_cookies()
        old_cookies = self.config_entry.data.get(CONF_COOKIES) or {}
        new_box_name = box_name or self.config_entry.data.get(CONF_BOX_NAME)
        if new_cookies != old_cookies or new_box_name != self.config_entry.data.get(CONF_BOX_NAME):
            updated_data = {
                **self.config_entry.data,
                CONF_COOKIES: new_cookies,
            }
            if new_box_name:
                updated_data[CONF_BOX_NAME] = new_box_name
            self.hass.config_entries.async_update_entry(self.config_entry, data=updated_data)

    async def _async_update_data(self) -> BringmeData:
        """Fetch latest data from Bringme and emit parcel events."""
        try:
            data = await self.client.async_fetch_data()
        except BringmeAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except BringmeError as err:
            raise UpdateFailed(str(err)) from err

        self.persist_cookies(box_name=data.box_name)

        # Fire events on parcel deposited / picked up (skip initial startup snapshot)
        current_waiting = {d.id: d for d in data.waiting_parcels}
        if self._known_waiting is not None:
            for delivery_id, delivery in current_waiting.items():
                if delivery_id not in self._known_waiting:
                    self.hass.bus.async_fire(
                        EVENT_PARCEL_DEPOSITED,
                        {
                            "entry_id": self.config_entry.entry_id,
                            **delivery.as_dict(),
                        },
                    )
            for delivery_id, delivery in self._known_waiting.items():
                if delivery_id not in current_waiting:
                    self.hass.bus.async_fire(
                        EVENT_PARCEL_PICKED_UP,
                        {
                            "entry_id": self.config_entry.entry_id,
                            **delivery.as_dict(),
                        },
                    )
        self._known_waiting = current_waiting

        return data
