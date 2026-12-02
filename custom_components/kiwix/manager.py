"""Operations shared by the actions and the panel's WebSocket API."""

from __future__ import annotations

import logging
import os
import posixpath
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .backend import KiwixBackend
from .catalog import async_catalog_filters, async_search_catalog
from .const import DOMAIN, EVENT_DOWNLOAD_FINISHED, EVENT_DOWNLOAD_PROGRESS, MAX_ALTERNATIVES
from .downloader import DownloadError, async_download, filename_from_url
from .text import clean_query, html_to_text, opening_sentences, speakable, speakable_title

_LOGGER = logging.getLogger(__name__)


@dataclass
class KiwixData:
    backend: KiwixBackend
    sources: list[str]
    downloads: dict[str, dict[str, int]] = field(default_factory=dict)  # file -> {bytes, total}
    updating: dict[str, dict[str, str]] = field(default_factory=dict)  # book id -> {file, from, to} (see updates.py)
    pack: dict[str, Any] | None = None  # the pack download in progress, if any (see pack_manager.py)
    pack_task: Any = None


type KiwixConfigEntry = ConfigEntry[KiwixData]


def get_entry(hass: HomeAssistant) -> KiwixConfigEntry:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError("Kiwix is not set up")
    return entries[0]


async def lookup(hass: HomeAssistant, query: str, book: str | None, sentences: int) -> dict[str, Any]:
    """Search, open the best hit and return its opening sentences. Tier 0: no model."""
    backend = get_entry(hass).runtime_data.backend
    hits = await backend.async_search(clean_query(query), book, limit=1 + MAX_ALTERNATIVES)
    for index, hit in enumerate(hits):
        article = await backend.async_get_article(hit.book, hit.path)
        if article is None:
            continue
        plain = html_to_text(article.html)
        summary = opening_sentences(plain, sentences)
        if not summary:
            continue
        return {
            "found": True,
            "title": article.title,
            "spoken_title": speakable_title(article.title),
            "book": article.book,
            "path": article.path,
            "summary": summary,
            # for a voice: the same opening without brackets, dates and pronunciation guides
            "spoken": opening_sentences(speakable(plain), sentences) or summary,
            "alternatives": [h.title for i, h in enumerate(hits) if i != index],
        }
    return {"found": False, "summary": "", "spoken": "", "alternatives": [h.title for h in hits]}


async def search_catalog(
    hass: HomeAssistant,
    query: str = "",
    language: str | None = None,
    count: int = 20,
    category: str | None = None,
    start: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """One page of catalog results and how many books match in all."""
    try:
        entries, total = await async_search_catalog(async_get_clientsession(hass), query, language, count, category, start)
    except Exception as err:  # noqa: BLE001 - network, HTTP and parse errors all mean "catalog unavailable"
        raise HomeAssistantError(f"Could not reach the Kiwix catalog: {err}") from err
    return [
        {
            "name": e.name,
            "title": e.title,
            "summary": e.summary,
            "size_mb": round(e.size_bytes / 1e6),
            "updated": e.updated[:10],
            "url": e.url,
            "file": e.url.rsplit("/", 1)[-1],
            "language": e.language,
            "flavour": e.flavour,
            "category": e.category,
            "pictures": e.pictures,
            "articles": e.articles,
        }
        for e in entries
    ], total


_FILTER_CACHE = f"{DOMAIN}_catalog_filters"
_FILTER_SECONDS = 3600


async def catalog_filters(hass: HomeAssistant) -> dict[str, Any]:
    """Languages and categories for the filter menus; the catalog's lists change rarely, so keep them an hour."""
    cached = hass.data.get(_FILTER_CACHE)
    if cached and time.monotonic() - cached[0] < _FILTER_SECONDS:
        return cached[1]
    try:
        filters = await async_catalog_filters(async_get_clientsession(hass))
    except Exception as err:  # noqa: BLE001
        raise HomeAssistantError(f"Could not reach the Kiwix catalog: {err}") from err
    hass.data[_FILTER_CACHE] = (time.monotonic(), filters)
    return filters


def start_download(hass: HomeAssistant, url: str, folder: str | None) -> dict[str, Any]:
    """Validate and start a background download. Returns at once."""
    entry = get_entry(hass)
    data = entry.runtime_data
    try:
        name = filename_from_url(url)
    except DownloadError as err:
        raise ServiceValidationError(str(err)) from err
    target = posixpath.normpath(folder) if folder else data.sources[0]
    if target not in data.sources:
        raise ServiceValidationError(f"{target} is not one of the library folders: {', '.join(data.sources)}")
    if name in data.downloads:
        raise ServiceValidationError(f"{name} is already downloading")
    data.downloads[name] = {"bytes": 0, "total": 0}
    entry.async_create_background_task(hass, _run_download(hass, data, url, name, target), f"kiwix download {name}")
    return {"started": True, "file": name, "folder": target}


async def _run_download(
    hass: HomeAssistant, data: KiwixData, url: str, name: str, folder: str, quiet: bool = False
) -> bool:
    """Download one book. Returns True on success; failures are reported, not raised."""
    last_bucket = -1

    def progress(done: int, total: int) -> None:
        nonlocal last_bucket
        data.downloads[name] = {"bytes": done, "total": total}
        pct = done * 100 // total if total else 0
        if pct // 2 != last_bucket:  # an event every 2 %
            last_bucket = pct // 2
            hass.bus.async_fire(EVENT_DOWNLOAD_PROGRESS, {"file": name, "percent": pct, "bytes": done, "total": total})

    def finish(ok: bool, error: str = "") -> None:
        hass.bus.async_fire(EVENT_DOWNLOAD_FINISHED, {"file": name, "ok": ok, "error": error})
        if quiet:  # a pack download reports once, at the end
            return
        if ok:
            persistent_notification.async_create(
                hass, f"{name} is ready in {folder}.", title="Kiwix download finished", notification_id=f"kiwix_{name}"
            )
        else:
            persistent_notification.async_create(
                hass, f"{name}: {error}", title="Kiwix download failed", notification_id=f"kiwix_{name}"
            )

    try:
        await async_download(hass, async_get_clientsession(hass), url, folder, progress)
        await data.backend.async_rescan()
    except DownloadError as err:
        _LOGGER.warning("Download of %s failed: %s", name, err)
        data.downloads.pop(name, None)
        finish(False, str(err))
        return False
    except Exception:
        _LOGGER.exception("Unexpected error downloading %s", name)
        data.downloads.pop(name, None)
        finish(False, "unexpected error, see the Home Assistant log")
        return False
    data.downloads.pop(name, None)
    finish(True)
    return True


async def delete_book(hass: HomeAssistant, book: str) -> str:
    backend = get_entry(hass).runtime_data.backend
    try:
        return await backend.async_delete_book(book)
    except KeyError as err:
        raise ServiceValidationError(f"No book named {book}") from err
    except (PermissionError, OSError) as err:
        raise HomeAssistantError(f"Could not delete {book}: {err}") from err


def _disk_free(folder: str) -> int | None:
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None


async def snapshot(hass: HomeAssistant) -> dict[str, Any]:
    """Everything the Library tab shows."""
    data = get_entry(hass).runtime_data
    books = await data.backend.async_list_books()
    sources = [
        {"path": s, "available": await hass.async_add_executor_job(os.path.isdir, s), "free_bytes": await hass.async_add_executor_job(_disk_free, s)}
        for s in data.sources
    ]
    return {
        "sources": sources,
        "books": [
            {
                "id": b.id,
                "title": b.title,
                "language": b.language,
                "entries": b.entry_count,
                "articles": b.articles,
                "size_bytes": b.size_bytes,
                "file": Path(b.path).name,
                "folder": b.folder,
                "description": b.description,
                "icon": b.icon,
                "main_path": b.main_path,
                "name": b.name,
                "flavour": b.flavour,
                "date": b.date,
                "pictures": b.pictures,
            }
            for b in books
        ],
        "downloads": {name: dict(progress) for name, progress in data.downloads.items()},
        "pack": dict(data.pack) if data.pack else None,
        "updating": {k: dict(v) for k, v in data.updating.items()},
    }


async def ask(hass: HomeAssistant, question: str, use_ai: bool = True, language: str | None = None, context: Any = None) -> dict[str, Any]:
    """Answer a question from the library with references; written by the chosen AI assistant when there is one."""
    from . import ai, answer  # noqa: PLC0415 - these import this module

    found = await answer.research(hass, question)
    result = {**found, "answer": "", "ai": False, "agent": None, "sources_line": answer.sources_line(found)}
    if not found["found"]:
        return result
    agent = get_entry(hass).options.get("ai_agent") if use_ai else None
    if agent:
        written = await ai.async_written_answer(hass, agent, question, found, language, context)
        if written:
            return {**result, "answer": written, "ai": True, "agent": agent}
    return {**result, "answer": answer.plain_answer(found)}
