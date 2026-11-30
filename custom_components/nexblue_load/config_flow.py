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

    def __init__(self) -> None:
        """Initialize config flow state."""
        self._pending_data: dict[str, Any] | None = None
        self._status_options: dict[str, str] = {}
        self._pending_title: str = DEFAULT_NAME

    async def _async_create_entry_from_data(
        self,
        title: str,
        data: dict[str, Any],
    ):
        """Create config entry with stable unique ID."""
        unique_id = f"{data[CONF_BASE_URL].rstrip('/')}{data[CONF_STATUS_PATH]}".lower()
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=title, data=data)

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
                    options = await client.async_discover_status_candidates()
                    if len(options) == 1:
                        data[CONF_STATUS_PATH] = next(iter(options))
                    else:
                        self._pending_data = data
                        self._pending_title = user_input.get(CONF_NAME, DEFAULT_NAME)
                        self._status_options = options
                        return self.async_show_form(
                            step_id="select_zen",
                            data_schema=vol.Schema(
                                {
                                    vol.Required(CONF_STATUS_PATH): vol.In(self._status_options)
                                }
                            ),
                        )
                except NexblueLoadInvalidAuthError:
                    errors["base"] = "invalid_auth"
                except NexblueLoadDiscoveryError:
                    errors["base"] = "cannot_discover_zen"
                except NexblueLoadCannotConnectError:
                    errors["base"] = "cannot_connect"
                except Exception:
                    errors["base"] = "unknown"

            if not errors:
                return await self._async_create_entry_from_data(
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

    async def async_step_select_zen(self, user_input: dict[str, Any] | None = None):
        """Handle selection step when multiple ZEN candidates are detected."""
        if self._pending_data is None or not self._status_options:
            return self.async_abort(reason="cannot_discover_zen")

        if user_input is not None:
            selected_path = user_input[CONF_STATUS_PATH]
            data = dict(self._pending_data)
            data[CONF_STATUS_PATH] = selected_path
            title = self._pending_title
            self._pending_data = None
            self._status_options = {}
            self._pending_title = DEFAULT_NAME
            return await self._async_create_entry_from_data(title=title, data=data)

        return self.async_show_form(
            step_id="select_zen",
            data_schema=vol.Schema(
                {vol.Required(CONF_STATUS_PATH): vol.In(self._status_options)}
            ),
        )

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
