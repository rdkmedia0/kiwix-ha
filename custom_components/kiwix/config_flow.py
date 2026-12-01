"""Config and options flow for Kiwix."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import CONF_SOURCES, DOMAIN
from .storage import label, list_mounts

STORAGE_HELP = (
    "No storage found under /media or /share. Add a USB disk or network share in "
    "Settings > System > Storage, then reopen this dialog. You can also continue "
    "without a library and add sources later."
)


async def _sources_schema(hass, current: list[str]) -> tuple[vol.Schema, bool]:
    mounts = await hass.async_add_executor_job(list_mounts)
    options = [SelectOptionDict(value=p, label=label(p, f)) for p, f in mounts]
    known = {o["value"] for o in options}
    # Keep already-chosen sources visible even if currently unmounted.
    options += [SelectOptionDict(value=p, label=f"{p} (not available)") for p in current if p not in known]
    schema = vol.Schema(
        {
            vol.Optional(CONF_SOURCES, default=current): SelectSelector(
                SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST)
            )
        }
    )
    return schema, bool(mounts)


class KiwixConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up Kiwix with zero or more library sources."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return KiwixOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="Kiwix", data={}, options={CONF_SOURCES: user_input.get(CONF_SOURCES, [])})
        schema, has_mounts = await _sources_schema(self.hass, [])
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            description_placeholders={"storage_help": "" if has_mounts else STORAGE_HELP},
        )


class KiwixOptionsFlow(OptionsFlow):
    """Change library sources after setup."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={CONF_SOURCES: user_input.get(CONF_SOURCES, [])})
        schema, has_mounts = await _sources_schema(self.hass, self.config_entry.options.get(CONF_SOURCES, []))
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            description_placeholders={"storage_help": "" if has_mounts else STORAGE_HELP},
        )
