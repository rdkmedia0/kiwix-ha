"""Config and options flow for Kiwix."""

from __future__ import annotations

import posixpath
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import CONF_AI_AGENT, CONF_AI_TOOLS, CONF_SOURCES, CONF_VOICE, DOMAIN
from .local_ai import LOCAL_AI_NAMES
from .storage import default_source, ensure_default_source, is_allowed, label, list_mounts

SOURCES_HELP = (
    "ZIM files are read from the folders you choose. The default folder is created for you. "
    "To use a USB disk or network share, add it in "
    "Settings > System > Storage first, then select it here. You can also type a path under "
    "/media or /share."
)


async def _sources_schema(hass: HomeAssistant, current: list[str], settings: dict[str, Any] | None = None) -> vol.Schema:
    settings = settings or {}
    await hass.async_add_executor_job(ensure_default_source)
    mounts = await hass.async_add_executor_job(list_mounts)
    default = default_source()
    options = [SelectOptionDict(value=default, label=f"{default} (default)")]
    known = {default}
    for path, free in mounts:
        if path not in known:
            options.append(SelectOptionDict(value=path, label=label(path, free)))
            known.add(path)
    for path in current:  # keep chosen sources visible even if currently unmounted
        if path not in known:
            options.append(SelectOptionDict(value=path, label=f"{path} (not available)"))
            known.add(path)
    return vol.Schema(
        {
            vol.Required(CONF_SOURCES, default=current or [default]): SelectSelector(
                SelectSelectorConfig(
                    options=options, multiple=True, custom_value=True, mode=SelectSelectorMode.DROPDOWN
                )
            ),
            vol.Required(CONF_VOICE, default=settings.get(CONF_VOICE, True)): bool,
            vol.Required(CONF_AI_TOOLS, default=settings.get(CONF_AI_TOOLS, False)): bool,
            vol.Optional(CONF_AI_AGENT, description={"suggested_value": settings.get(CONF_AI_AGENT)}): EntitySelector(
                EntitySelectorConfig(domain="conversation")
            ),
        }
    )


def _settings(user_input: dict[str, Any]) -> dict[str, Any]:
    """The non-folder choices, in the form stored in the entry's options (an empty agent is simply left out)."""
    out = {CONF_VOICE: user_input.get(CONF_VOICE, True), CONF_AI_TOOLS: user_input.get(CONF_AI_TOOLS, False)}
    if user_input.get(CONF_AI_AGENT):
        out[CONF_AI_AGENT] = user_input[CONF_AI_AGENT]
    return out


def _validate(sources: list[str]) -> tuple[list[str], dict[str, str]]:
    cleaned = [posixpath.normpath(s.strip()) for s in sources if s.strip()]
    if not cleaned:
        return [], {CONF_SOURCES: "no_sources"}
    if not all(is_allowed(s) for s in cleaned):
        return [], {CONF_SOURCES: "invalid_path"}
    return list(dict.fromkeys(cleaned)), {}


class KiwixConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up Kiwix, with a default library folder that can be changed."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return KiwixOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors: dict[str, str] = {}
        if user_input is not None:
            sources, errors = _validate(user_input[CONF_SOURCES])
            if not errors:
                return self.async_create_entry(
                    title="Kiwix", data={}, options={CONF_SOURCES: sources, **_settings(user_input)}
                )
        return self.async_show_form(
            step_id="user",
            data_schema=await _sources_schema(
                self.hass, (user_input or {}).get(CONF_SOURCES, []), user_input or {}
            ),
            errors=errors,
            description_placeholders={"sources_help": SOURCES_HELP, "local_ai": LOCAL_AI_NAMES},
        )


class KiwixOptionsFlow(OptionsFlow):
    """Change library sources after setup."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            sources, errors = _validate(user_input[CONF_SOURCES])
            if not errors:
                return self.async_create_entry(data={CONF_SOURCES: sources, **_settings(user_input)})
        current = (user_input or self.config_entry.options).get(CONF_SOURCES, [])
        return self.async_show_form(
            step_id="init",
            data_schema=await _sources_schema(self.hass, current, user_input or dict(self.config_entry.options)),
            errors=errors,
            description_placeholders={"sources_help": SOURCES_HELP, "local_ai": LOCAL_AI_NAMES},
        )
