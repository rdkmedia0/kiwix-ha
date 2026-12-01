"""Kiwix offline reference library for Home Assistant."""

from __future__ import annotations

import logging
import posixpath
from dataclasses import dataclass, field
from typing import Any

import voluptuous as vol
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .backend import KiwixBackend, LibzimBackend
from .catalog import async_search_catalog
from .const import (
    CONF_SOURCES,
    DEFAULT_SENTENCES,
    DOMAIN,
    EVENT_DOWNLOAD_FINISHED,
    EVENT_DOWNLOAD_PROGRESS,
    MAX_ALTERNATIVES,
    SERVICE_DOWNLOAD,
    SERVICE_LOOKUP,
    SERVICE_RESCAN,
    SERVICE_SEARCH_CATALOG,
)
from .downloader import DownloadError, async_download, filename_from_url
from .storage import default_source, ensure_default_source
from .text import clean_query, html_to_text, opening_sentences

_LOGGER = logging.getLogger(__name__)


@dataclass
class KiwixData:
    backend: KiwixBackend
    sources: list[str]
    downloads: dict[str, dict[str, int]] = field(default_factory=dict)  # file -> progress


type KiwixConfigEntry = ConfigEntry[KiwixData]

LOOKUP_SCHEMA = vol.Schema(
    {
        vol.Required("query"): vol.All(str, vol.Length(min=1)),
        vol.Optional("book"): str,
        vol.Optional("sentences", default=DEFAULT_SENTENCES): vol.All(int, vol.Range(min=1, max=10)),
    }
)
DOWNLOAD_SCHEMA = vol.Schema({vol.Required("url"): str, vol.Optional("folder"): str})
CATALOG_SCHEMA = vol.Schema(
    {
        vol.Required("query"): vol.All(str, vol.Length(min=1)),
        vol.Optional("language"): str,
        vol.Optional("count", default=10): vol.All(int, vol.Range(min=1, max=50)),
    }
)


def _entry(hass: HomeAssistant) -> KiwixConfigEntry:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError("Kiwix is not set up")
    return entries[0]


async def _lookup(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Search, open the best hit and return its opening sentences. Tier 0: no model."""
    backend = _entry(hass).runtime_data.backend
    hits = await backend.async_search(clean_query(call.data["query"]), call.data.get("book"), limit=1 + MAX_ALTERNATIVES)
    for index, hit in enumerate(hits):
        article = await backend.async_get_article(hit.book, hit.path)
        if article is None:
            continue
        summary = opening_sentences(html_to_text(article.html), call.data["sentences"])
        if not summary:
            continue
        return {
            "found": True,
            "title": article.title,
            "book": article.book,
            "path": article.path,
            "summary": summary,
            "alternatives": [h.title for i, h in enumerate(hits) if i != index],
        }
    return {"found": False, "summary": "", "alternatives": [h.title for h in hits]}


async def _search_catalog(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    try:
        entries = await async_search_catalog(
            async_get_clientsession(hass), call.data["query"], call.data.get("language"), call.data["count"]
        )
    except Exception as err:  # noqa: BLE001 - network, HTTP and parse errors all mean "catalog unavailable"
        raise HomeAssistantError(f"Could not reach the Kiwix catalog: {err}") from err
    return {
        "results": [
            {
                "name": e.name,
                "title": e.title,
                "summary": e.summary,
                "size_mb": round(e.size_bytes / 1e6),
                "updated": e.updated[:10],
                "url": e.url,
            }
            for e in entries
        ]
    }


async def _download(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    entry = _entry(hass)
    data = entry.runtime_data
    try:
        name = filename_from_url(call.data["url"])
    except DownloadError as err:
        raise ServiceValidationError(str(err)) from err
    folder = posixpath.normpath(call.data["folder"]) if call.data.get("folder") else data.sources[0]
    if folder not in data.sources:
        raise ServiceValidationError(f"{folder} is not one of the library folders: {', '.join(data.sources)}")
    if name in data.downloads:
        raise ServiceValidationError(f"{name} is already downloading")

    data.downloads[name] = {"bytes": 0, "total": 0}
    entry.async_create_background_task(hass, _run_download(hass, data, call.data["url"], name, folder), f"kiwix download {name}")
    return {"started": True, "file": name, "folder": folder}


async def _run_download(hass: HomeAssistant, data: KiwixData, url: str, name: str, folder: str) -> None:
    last_pct = -1

    def progress(done: int, total: int) -> None:
        nonlocal last_pct
        data.downloads[name] = {"bytes": done, "total": total}
        pct = done * 100 // total if total else 0
        if pct // 5 != last_pct // 5:  # event every 5%
            last_pct = pct
            hass.bus.async_fire(EVENT_DOWNLOAD_PROGRESS, {"file": name, "percent": pct, "bytes": done, "total": total})

    try:
        await async_download(hass, async_get_clientsession(hass), url, folder, progress)
        await data.backend.async_rescan()
    except DownloadError as err:
        _LOGGER.warning("Download of %s failed: %s", name, err)
        hass.bus.async_fire(EVENT_DOWNLOAD_FINISHED, {"file": name, "ok": False, "error": str(err)})
        persistent_notification.async_create(hass, f"{name}: {err}", title="Kiwix download failed", notification_id=f"kiwix_{name}")
    except Exception:
        _LOGGER.exception("Unexpected error downloading %s", name)
        hass.bus.async_fire(EVENT_DOWNLOAD_FINISHED, {"file": name, "ok": False, "error": "unexpected error, see log"})
        persistent_notification.async_create(hass, f"{name}: unexpected error, see the log.", title="Kiwix download failed", notification_id=f"kiwix_{name}")
    else:
        hass.bus.async_fire(EVENT_DOWNLOAD_FINISHED, {"file": name, "ok": True, "error": ""})
        persistent_notification.async_create(hass, f"{name} is ready in {folder}.", title="Kiwix download finished", notification_id=f"kiwix_{name}")
    finally:
        data.downloads.pop(name, None)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register actions once for the domain."""

    async def lookup(call: ServiceCall) -> dict[str, Any]:
        return await _lookup(hass, call)

    async def rescan(call: ServiceCall) -> None:
        await _entry(hass).runtime_data.backend.async_rescan()

    async def download(call: ServiceCall) -> dict[str, Any]:
        return await _download(hass, call)

    async def search_catalog(call: ServiceCall) -> dict[str, Any]:
        return await _search_catalog(hass, call)

    hass.services.async_register(DOMAIN, SERVICE_LOOKUP, lookup, schema=LOOKUP_SCHEMA, supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, SERVICE_RESCAN, rescan)
    hass.services.async_register(DOMAIN, SERVICE_DOWNLOAD, download, schema=DOWNLOAD_SCHEMA, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, SERVICE_SEARCH_CATALOG, search_catalog, schema=CATALOG_SCHEMA, supports_response=SupportsResponse.ONLY)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: KiwixConfigEntry) -> bool:
    """Open the library sources and keep the backend on the entry."""
    sources = entry.options.get(CONF_SOURCES) or [default_source()]
    if default_source() in sources:
        await hass.async_add_executor_job(ensure_default_source)
    backend = LibzimBackend(hass, sources)
    books = await backend.async_rescan()
    _LOGGER.info("Kiwix loaded with %d book(s)", len(books))
    entry.runtime_data = KiwixData(backend, sources)
    entry.async_on_unload(entry.add_update_listener(_reload_on_options))
    return True


async def _reload_on_options(hass: HomeAssistant, entry: KiwixConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: KiwixConfigEntry) -> bool:
    return True
