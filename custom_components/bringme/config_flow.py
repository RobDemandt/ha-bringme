"""Config flow for the Bringme integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import BringmeAuthError, BringmeClient, BringmeConnectionError
from .const import (
    CONF_BOX_NAME,
    CONF_CODE,
    CONF_COOKIES,
    CONF_EMAIL,
    CONF_ORGANISATION_ID,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


class BringmeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a 2-step email + 6-digit OTP config flow for Bringme."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._email: str | None = None
        self._client: BringmeClient | None = None

    def _get_client(self) -> BringmeClient:
        """Return or create an isolated BringmeClient for this flow."""
        if self._client is None:
            session = async_create_clientsession(self.hass)
            self._client = BringmeClient(session=session)
        return self._client

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: ask for the user's Bringme account email and send the 6-digit code."""
        errors: dict[str, str] = {}

        if user_input is not None:
            email = user_input[CONF_EMAIL].strip().lower()
            client = self._get_client()
            try:
                await client.async_start_login(email)
            except BringmeAuthError:
                errors["base"] = "invalid_email"
            except BringmeConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error requesting Bringme login code")
                errors["base"] = "unknown"
            else:
                self._email = email
                return await self.async_step_verify()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_EMAIL): str}),
            errors=errors,
        )

    async def async_step_verify(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: verify the 6-digit code sent to the user's email."""
        errors: dict[str, str] = {}

        if user_input is not None:
            code = user_input[CONF_CODE].strip()
            client = self._get_client()
            try:
                org_id, cookies = await client.async_verify_code(code)
            except BringmeAuthError:
                errors["base"] = "invalid_code"
            except BringmeConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error verifying Bringme login code")
                errors["base"] = "unknown"
            else:
                # Best-effort initial fetch to discover the Bringme Box name and
                # ensure any cookies rotated during the fetch are persisted.
                box_name: str | None = None
                try:
                    data = await client.async_fetch_data()
                    box_name = data.box_name
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning(
                        "Bringme login succeeded but initial data fetch failed: %s", err
                    )

                fresh_cookies = client.export_cookies() or cookies
                unique_id = f"{org_id}:{self._email}"
                entry_data: dict[str, Any] = {
                    CONF_EMAIL: self._email,
                    CONF_ORGANISATION_ID: org_id,
                    CONF_COOKIES: fresh_cookies,
                }
                if box_name:
                    entry_data[CONF_BOX_NAME] = box_name

                if self.source == "reauth":
                    reauth_entry = self._get_reauth_entry()
                    return self.async_update_reload_and_abort(
                        reauth_entry,
                        data_updates=entry_data,
                    )

                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                title = f"Bringme ({box_name})" if box_name else f"Bringme ({self._email})"
                return self.async_create_entry(title=title, data=entry_data)

        return self.async_show_form(
            step_id="verify",
            data_schema=vol.Schema({vol.Required(CONF_CODE): str}),
            description_placeholders={"email": self._email or ""},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle re-authentication when the Bringme session expires."""
        self._email = entry_data.get(CONF_EMAIL)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm sending a new 6-digit verification code for re-authentication."""
        errors: dict[str, str] = {}

        if user_input is not None and self._email:
            self._client = None
            client = self._get_client()
            try:
                await client.async_start_login(self._email)
            except BringmeAuthError:
                errors["base"] = "invalid_email"
            except BringmeConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during Bringme reauth")
                errors["base"] = "unknown"
            else:
                return await self.async_step_verify()

        return self.async_show_form(
            step_id="reauth_confirm",
            description_placeholders={"email": self._email or ""},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return BringmeOptionsFlow()


class BringmeOptionsFlow(OptionsFlowWithReload):
    """Options flow for Bringme."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage Bringme options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current_interval = self.config_entry.options.get(
            CONF_SCAN_INTERVAL,
            DEFAULT_SCAN_INTERVAL,
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=current_interval,
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    ),
                }
            ),
        )
