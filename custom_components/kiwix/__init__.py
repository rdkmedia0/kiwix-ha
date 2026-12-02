"""Kiwix offline reference library for Home Assistant."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from . import ai, manager, pack_manager, updates, voice
from .backend import LibzimBackend
from .const import (
    CONF_AI_AGENT,
    CONF_AI_TOOLS,
    CONF_SOURCES,
    CONF_VOICE,
    DEFAULT_SENTENCES,
    DOMAIN,
    SERVICE_ASK,
    SERVICE_DELETE,
    SERVICE_DOWNLOAD,
    SERVICE_DOWNLOAD_PACK,
    SERVICE_INSTALL_BLUEPRINTS,
    SERVICE_LOOKUP,
    SERVICE_RESCAN,
    SERVICE_SEARCH_CATALOG,
    SERVICE_UPDATE_BOOK,
)
from .manager import KiwixConfigEntry, KiwixData
from .panel import async_register_panel, async_unregister_panel
from .storage import default_source, ensure_default_source
from .websocket_api import async_register_websocket_api

_LOGGER = logging.getLogger(__name__)

LOOKUP_SCHEMA = vol.Schema(
    {
        vol.Required("query"): vol.All(str, vol.Length(min=1)),
        vol.Optional("book"): str,
        # Coerce: a number box in a blueprint gives 3.0, not 3
        vol.Optional("sentences", default=DEFAULT_SENTENCES): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
    }
)
DOWNLOAD_SCHEMA = vol.Schema({vol.Required("url"): str, vol.Optional("folder"): str})
DELETE_SCHEMA = vol.Schema({vol.Required("book"): str})
BLUEPRINT_SCHEMA = vol.Schema({vol.Required("languages"): vol.All(cv.ensure_list, [str], vol.Length(min=1))})
PACK_SCHEMA = vol.Schema(
    {
        vol.Required("packs"): vol.All(cv.ensure_list, [str], vol.Length(min=1)),
        vol.Optional("region"): str,
        vol.Optional("language"): str,
        vol.Optional("pictures", default=False): cv.boolean,
        vol.Optional("also_english", default=False): cv.boolean,
        vol.Optional("include", default=[]): vol.All(cv.ensure_list, [str]),
    }
)
ASK_SCHEMA = vol.Schema({vol.Required("question"): vol.All(str, vol.Length(min=3)), vol.Optional("use_ai", default=True): cv.boolean})
CATALOG_SCHEMA = vol.Schema(
    {
        vol.Optional("query", default=""): str,
        vol.Optional("language"): str,  # three-letter code such as deu
        vol.Optional("category"): str,  # wikipedia, wikibooks, ifixit...
        vol.Optional("count", default=10): vol.All(int, vol.Range(min=1, max=100)),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register actions and the WebSocket API once for the domain."""

    async def lookup(call: ServiceCall) -> dict[str, Any]:
        return await manager.lookup(hass, call.data["query"], call.data.get("book"), call.data["sentences"])

    async def rescan(call: ServiceCall) -> None:
        await manager.get_entry(hass).runtime_data.backend.async_rescan()

    async def download(call: ServiceCall) -> dict[str, Any]:
        return manager.start_download(hass, call.data["url"], call.data.get("folder"))

    async def delete(call: ServiceCall) -> dict[str, Any]:
        return {"deleted": await manager.delete_book(hass, call.data["book"])}

    async def install_blueprints(call: ServiceCall) -> dict[str, Any]:
        return await voice.async_install(hass, call.data["languages"])

    async def update_book(call: ServiceCall) -> dict[str, Any]:
        return await updates.start_update(hass, call.data["book"])

    async def download_pack(call: ServiceCall) -> dict[str, Any]:
        d = call.data
        return await pack_manager.start_pack(
            hass, d["packs"], d.get("region"), d["include"], d.get("language"), d["pictures"], d["also_english"]
        )

    async def search_catalog(call: ServiceCall) -> dict[str, Any]:
        results, total = await manager.search_catalog(
            hass, call.data["query"], call.data.get("language"), call.data["count"], call.data.get("category")
        )
        return {"results": results, "total": total}

    async def ask(call: ServiceCall) -> dict[str, Any]:
        return await manager.ask(hass, call.data["question"], call.data["use_ai"], hass.config.language, call.context)

    reg = hass.services.async_register
    reg(DOMAIN, SERVICE_ASK, ask, schema=ASK_SCHEMA, supports_response=SupportsResponse.ONLY)
    reg(DOMAIN, SERVICE_LOOKUP, lookup, schema=LOOKUP_SCHEMA, supports_response=SupportsResponse.ONLY)
    reg(DOMAIN, SERVICE_RESCAN, rescan)
    reg(DOMAIN, SERVICE_DOWNLOAD, download, schema=DOWNLOAD_SCHEMA, supports_response=SupportsResponse.OPTIONAL)
    reg(DOMAIN, SERVICE_DELETE, delete, schema=DELETE_SCHEMA, supports_response=SupportsResponse.OPTIONAL)
    reg(DOMAIN, SERVICE_DOWNLOAD_PACK, download_pack, schema=PACK_SCHEMA, supports_response=SupportsResponse.OPTIONAL)
    reg(DOMAIN, SERVICE_UPDATE_BOOK, update_book, schema=DELETE_SCHEMA, supports_response=SupportsResponse.OPTIONAL)
    reg(DOMAIN, SERVICE_INSTALL_BLUEPRINTS, install_blueprints, schema=BLUEPRINT_SCHEMA, supports_response=SupportsResponse.OPTIONAL)
    reg(DOMAIN, SERVICE_SEARCH_CATALOG, search_catalog, schema=CATALOG_SCHEMA, supports_response=SupportsResponse.ONLY)
    async_register_websocket_api(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: KiwixConfigEntry) -> bool:
    """Open the library sources, keep the backend on the entry and add the sidebar panel."""
    sources = entry.options.get(CONF_SOURCES) or [default_source()]
    if default_source() in sources:
        await hass.async_add_executor_job(ensure_default_source)
    backend = LibzimBackend(hass, sources)
    books = await backend.async_rescan()
    _LOGGER.info("Kiwix loaded with %d book(s)", len(books))
    entry.runtime_data = KiwixData(backend, sources)
    voice_on = entry.options.get(CONF_VOICE, True)
    hass.data["kiwix_voice_enabled"] = voice_on
    if voice_on:
        sentences = await hass.async_add_executor_job(voice.load_sentences)
        entry.async_on_unload(voice.async_register_voice(hass, True, sentences, entry.options.get(CONF_AI_AGENT)))
    if entry.options.get(CONF_AI_TOOLS, False):
        entry.async_on_unload(ai.async_register_tools(hass))
    entry.async_on_unload(entry.add_update_listener(_reload_on_options))
    await async_register_panel(hass)
    entry.async_create_background_task(hass, pack_manager.resume_pack(hass, entry), "kiwix pack resume")
    entry.async_create_background_task(hass, voice.async_refresh_installed(hass), "kiwix refresh blueprints")
    return True


async def _reload_on_options(hass: HomeAssistant, entry: KiwixConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: KiwixConfigEntry) -> bool:
    async_unregister_panel(hass)
    return True
