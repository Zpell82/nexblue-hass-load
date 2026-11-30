"""Config flow for Nexblue Load integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import callback

from .api import (
    NexblueLoadApiClient,
    NexblueLoadCannotConnectError,
    NexblueLoadDiscoveryError,
    NexblueLoadInvalidAuthError,
)

from .const import (
    CONF_BASE_URL,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_STATUS_PATH,
    CONF_USERNAME,
    DEFAULT_BASE_URL,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STATUS_PATH,
    DOMAIN,
)


class NexblueLoadConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Nexblue Load."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            data = {
                CONF_BASE_URL: user_input[CONF_BASE_URL],
                CONF_USERNAME: user_input.get(CONF_USERNAME) or None,
                CONF_PASSWORD: user_input.get(CONF_PASSWORD) or None,
                CONF_STATUS_PATH: user_input.get(CONF_STATUS_PATH, DEFAULT_STATUS_PATH),
            }

            username = data[CONF_USERNAME]
            password = data[CONF_PASSWORD]
            if (username and not password) or (password and not username):
                errors["base"] = "auth_incomplete"
            else:
                client = NexblueLoadApiClient(
                    hass=self.hass,
                    base_url=data[CONF_BASE_URL],
                    username=data[CONF_USERNAME],
                    password=data[CONF_PASSWORD],
                    status_path=data[CONF_STATUS_PATH],
                )

                try:
                    await client.async_authenticate()
                    resolved_path = await client.async_resolve_status_path()
                    data[CONF_STATUS_PATH] = resolved_path
                except NexblueLoadInvalidAuthError:
                    errors["base"] = "invalid_auth"
                except NexblueLoadDiscoveryError:
                    errors["base"] = "cannot_discover_zen"
                except NexblueLoadCannotConnectError:
                    errors["base"] = "cannot_connect"
                except Exception:
                    errors["base"] = "unknown"

            if not errors:
                unique_id = (
                    f"{data[CONF_BASE_URL].rstrip('/')}{data[CONF_STATUS_PATH]}".lower()
                )
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                return self.async_create_entry(
                    title=user_input.get(CONF_NAME, DEFAULT_NAME),
                    data=data,
                )

        data_schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
                vol.Required(CONF_BASE_URL, default=DEFAULT_BASE_URL): str,
                vol.Optional(CONF_USERNAME, default=""): str,
                vol.Optional(CONF_PASSWORD, default=""): str,
                vol.Required(CONF_STATUS_PATH, default=DEFAULT_STATUS_PATH): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=data_schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        """Get options flow for this handler."""
        return NexblueLoadOptionsFlow(config_entry)


class NexblueLoadOptionsFlow(config_entries.OptionsFlow):
    """Handle options for Nexblue Load."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        """Manage integration options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current_interval = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        data_schema = vol.Schema(
            {
                vol.Required(CONF_SCAN_INTERVAL, default=current_interval): vol.All(
                    vol.Coerce(int), vol.Range(min=5, max=300)
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=data_schema)
