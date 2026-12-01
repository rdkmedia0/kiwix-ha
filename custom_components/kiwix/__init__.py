"""Kiwix offline reference library for Home Assistant."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.typing import ConfigType

from .backend import KiwixBackend, LibzimBackend
from .const import (
    CONF_SOURCES,
    DEFAULT_SENTENCES,
    DOMAIN,
    MAX_ALTERNATIVES,
    SERVICE_LOOKUP,
    SERVICE_RESCAN,
)
from .storage import default_source, ensure_default_source
from .text import html_to_text, opening_sentences

_LOGGER = logging.getLogger(__name__)

type KiwixConfigEntry = ConfigEntry[KiwixBackend]

LOOKUP_SCHEMA = vol.Schema(
    {
        vol.Required("query"): vol.All(str, vol.Length(min=1)),
        vol.Optional("book"): str,
        vol.Optional("sentences", default=DEFAULT_SENTENCES): vol.All(int, vol.Range(min=1, max=10)),
    }
)


def _backend(hass: HomeAssistant) -> KiwixBackend:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError("Kiwix is not set up")
    return entries[0].runtime_data


async def _lookup(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Search, open the best hit and return its opening sentences. Tier 0: no model."""
    backend = _backend(hass)
    hits = await backend.async_search(call.data["query"], call.data.get("book"), limit=1 + MAX_ALTERNATIVES)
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


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register actions once for the domain."""

    async def lookup(call: ServiceCall) -> dict[str, Any]:
        return await _lookup(hass, call)

    async def rescan(call: ServiceCall) -> None:
        await _backend(hass).async_rescan()

    hass.services.async_register(
        DOMAIN, SERVICE_LOOKUP, lookup, schema=LOOKUP_SCHEMA, supports_response=SupportsResponse.ONLY
    )
    hass.services.async_register(DOMAIN, SERVICE_RESCAN, rescan)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: KiwixConfigEntry) -> bool:
    """Open the library sources and keep the backend on the entry."""
    sources = entry.options.get(CONF_SOURCES) or [default_source()]
    if default_source() in sources:
        await hass.async_add_executor_job(ensure_default_source)
    backend = LibzimBackend(hass, sources)
    books = await backend.async_rescan()
    _LOGGER.info("Kiwix loaded with %d book(s)", len(books))
    entry.runtime_data = backend
    entry.async_on_unload(entry.add_update_listener(_reload_on_options))
    return True


async def _reload_on_options(hass: HomeAssistant, entry: KiwixConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: KiwixConfigEntry) -> bool:
    return True
