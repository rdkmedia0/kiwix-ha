"""Kiwix offline reference library for Home Assistant."""

from __future__ import annotations

import logging
import time
from typing import Any

import voluptuous as vol
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from . import ai, manager, pack_manager, updates, voice
from .backend import LibzimBackend
from .download_queue import DownloadQueue
from .const import (
    CONF_SOURCES,
    CONF_VOICE,
    DEFAULT_SENTENCES,
    DOMAIN,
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

    reg = hass.services.async_register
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
    queue = DownloadQueue(hass)
    await queue.async_load()
    entry.runtime_data = KiwixData(backend, sources, queue=queue)

    async def close(_event: Event | None = None) -> None:
        await backend.async_close()

    entry.async_on_unload(close)
    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, close))
    # reading a large shelf from a slow disk takes minutes: Home Assistant must not wait for it
    entry.async_create_background_task(hass, _first_scan(backend), "kiwix first scan")

    @callback
    def warm(_hass: HomeAssistant) -> None:
        # only once Home Assistant is up: opening books competes with its own start for the disk
        entry.async_create_background_task(hass, backend.async_warm(), "kiwix open books")

    entry.async_on_unload(async_at_started(hass, warm))
    voice_on = entry.options.get(CONF_VOICE, True)
    hass.data["kiwix_voice_enabled"] = voice_on
    if voice_on:
        sentences = await hass.async_add_executor_job(voice.load_sentences)
        entry.async_on_unload(voice.async_register_voice(hass, True, sentences))
    # The "Kiwix library" tool set is always offered; it does nothing until the person ticks it in an AI assistant's settings.
    entry.async_on_unload(ai.async_register_tools(hass))
    entry.async_on_unload(entry.add_update_listener(_reload_on_options))
    await async_register_panel(hass)
    entry.async_create_background_task(hass, pack_manager.resume_pack(hass, entry), "kiwix pack resume")
    entry.async_create_background_task(hass, voice.async_refresh_installed(hass), "kiwix refresh blueprints")
    return True


async def _first_scan(backend: LibzimBackend) -> None:
    started = time.monotonic()
    books = await backend.async_rescan()
    _LOGGER.info("Kiwix loaded %d book(s) in %.1f s", len(books), time.monotonic() - started)


async def _reload_on_options(hass: HomeAssistant, entry: KiwixConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: KiwixConfigEntry) -> bool:
    async_unregister_panel(hass)
    return True
