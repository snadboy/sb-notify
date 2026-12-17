"""One entry (no settings needed to add it); the options hold only the phone.

Everything else (what shows where, which sound, the timings) is on the SB Notify sidebar
page's Settings tab, so the person who gets the notifications can change it in one place.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import CONF_NOTIFY, DEFAULTS, DOMAIN


class SbNotifyConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title="SB Notify", data={}, options=dict(DEFAULTS))

    @staticmethod
    @callback
    def async_get_options_flow(entry: config_entries.ConfigEntry) -> config_entries.OptionsFlow:
        return SbNotifyOptionsFlow()


class SbNotifyOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_NOTIFY, DEFAULTS[CONF_NOTIFY])
        schema = vol.Schema({vol.Required(CONF_NOTIFY, default=current): selector.TextSelector()})
        return self.async_show_form(step_id="init", data_schema=schema)
