"""Operations shared by the actions and the panel's WebSocket API."""

from __future__ import annotations

import asyncio
import logging
import os
import re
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
from .catalog import async_catalog_filters, async_entries_by_name, async_search_catalog
from .download_queue import DownloadQueue
from .const import DOMAIN, EVENT_DOWNLOAD_FINISHED, EVENT_DOWNLOAD_PROGRESS, MAX_ALTERNATIVES
from .downloader import DownloadError, async_download, filename_from_url
from .packs import parse_stem
from .text import clean_query, html_to_text, is_about, opening_sentences, speakable, speakable_title, title_mentions

_LOGGER = logging.getLogger(__name__)

RETRY_DELAYS = (15, 60)  # seconds before each automatic retry of a download that failed for a passing reason


@dataclass
class KiwixData:
    backend: KiwixBackend
    sources: list[str]
    downloads: dict[str, dict[str, Any]] = field(default_factory=dict)  # file -> {bytes, total, retry?, phase?}
    updating: dict[str, dict[str, str]] = field(default_factory=dict)  # book id -> {file, from, to} (see updates.py)
    pack: dict[str, Any] | None = None  # the one-at-a-time download list in progress, if any (see pack_manager.py)
    pack_queue: list[Any] = field(default_factory=list)  # its books, in order
    pack_task: Any = None
    transfers: dict[str, asyncio.Task] = field(default_factory=dict)  # file -> the part of a download that can be stopped
    stopping: set[str] = field(default_factory=set)  # files the person pressed Stop on
    queue: DownloadQueue | None = None  # unfinished downloads, kept across restarts (see download_queue.py)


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
    empty: dict[str, str] | None = None  # the first page that matches the query but has nothing to read out
    for index, hit in enumerate(hits):
        article = await backend.async_get_article(hit.book, hit.path)
        if article is None:
            continue
        plain = html_to_text(article.html)
        if not is_about(query, article.title, plain):
            continue  # a loose full-text match is not an answer
        # shorter paragraphs count as a second try: a stub page may hold only a line or two
        summary = opening_sentences(plain, sentences) or opening_sentences(plain, sentences, min_paragraph_chars=15)
        if not summary:
            if empty is None:
                empty = {"title": article.title, "book": article.book, "path": article.path}
            continue  # keep looking, but remember it: saying "that page is empty" beats saying nothing was found
        return {
            "found": True,
            "title": article.title,
            "spoken_title": speakable_title(article.title),
            "book": article.book,
            "path": article.path,
            "summary": summary,
            # for a voice: the same opening without brackets, dates and pronunciation guides
            "spoken": opening_sentences(speakable(plain), sentences) or opening_sentences(speakable(plain), sentences, min_paragraph_chars=15) or summary,
            "alternatives": [h.title for i, h in enumerate(hits) if i != index and title_mentions(h.title, query)],
        }
    return {
        "found": False,
        "summary": "",
        "spoken": "",
        "empty": empty,
        "alternatives": [h.title for h in hits if title_mentions(h.title, query) and not (empty and h.title == empty["title"])],
    }


_FLAVOUR_END = re.compile(r"_(mini|nopic|maxi|nodet|novid)$")


def file_query(query: str) -> tuple[str, str, str, str] | None:
    """Read a search that is a file name (wikipedia_en_all_maxi_2026-08.zim, a link to it, or the name without
    date or .zim) as (file, series, flavour, date). None when it is ordinary words."""
    text = query.strip().rsplit("/", 1)[-1].lower().removesuffix(".meta4")
    if not text or " " in text or ("_" not in text and not text.endswith(".zim")):
        return None
    stem = text.removesuffix(".zim")
    series, flavour, date = parse_stem(stem)
    if not date and (match := _FLAVOUR_END.search(stem)):
        series, flavour = stem[: match.start()], match[1]
    return f"{stem}.zim", series, flavour, date


def file_note(query: str, files: list[str]) -> str:
    """Why the file someone named is not among the results."""
    wanted = file_query(query)
    if not wanted or not wanted[3] or wanted[0] in files:
        return ""
    if not files:
        return f"{wanted[0]} is not in the catalog."
    return f"{wanted[0]} is not in the catalog, which lists only current versions. These are the closest."


async def _find_by_file(session, query: str) -> list | None:
    """Catalog entries for a file-name search, or None to search by words instead."""
    wanted = file_query(query)
    if not wanted:
        return None
    file, series, flavour, _date = wanted
    entries = await async_entries_by_name(session, series)
    if not entries:
        return None
    exact = [e for e in entries if e.url.rsplit("/", 1)[-1].lower() == file]
    return exact or [e for e in entries if e.flavour == flavour] or entries


async def search_catalog(
    hass: HomeAssistant,
    query: str = "",
    language: str | None = None,
    count: int = 20,
    category: str | None = None,
    start: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """One page of catalog results and how many books match in all."""
    session = async_get_clientsession(hass)
    try:
        entries = await _find_by_file(session, query)
        if entries is not None:  # a file name is exact: language and category filters do not apply
            total = len(entries)
            entries = entries[start : start + count]
        else:
            wanted = file_query(query)
            words = wanted[1].replace("_", " ") if wanted else query
            entries, total = await async_search_catalog(session, words, language, count, category, start)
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


STOPPED = "Stopped by you. Retry carries on from where it was."


def stop_download(hass: HomeAssistant, name: str) -> None:
    """Stop one running download. What has arrived is kept, unless it was an update (the old book stays)."""
    data = get_entry(hass).runtime_data
    transfer = data.transfers.get(name)
    if transfer is None or transfer.done():
        raise ServiceValidationError(f"{name} is not downloading, or has already arrived")
    data.stopping.add(name)
    transfer.cancel()


async def _run_download(
    hass: HomeAssistant, data: KiwixData, url: str, name: str, folder: str, quiet: bool = False, keep: bool = True
) -> bool | None:
    """Download one book. True on success, False on failure (reported, not raised), None when the person stopped it.

    A passing problem (lost connection, server error) is retried after a pause. With `keep`, a download that still
    fails, or is cut off by a restart, stays in the queue so the person can retry it.
    """
    last_bucket = -1

    def progress(done: int, total: int) -> None:
        nonlocal last_bucket
        data.downloads[name] = {"bytes": done, "total": total}
        pct = done * 100 // total if total else 0
        if pct // 2 != last_bucket:  # an event every 2 %
            last_bucket = pct // 2
            hass.bus.async_fire(EVENT_DOWNLOAD_PROGRESS, {"file": name, "percent": pct, "bytes": done, "total": total})

    def phase(step: str) -> None:
        """Say what is happening when no bytes are moving: "part" (reading back) or "adding" (to the library)."""
        data.downloads[name] = {**data.downloads.get(name, {"bytes": 0, "total": 0}), "phase": step}
        hass.bus.async_fire(EVENT_DOWNLOAD_PROGRESS, {"file": name, **data.downloads[name]})

    def finish(ok: bool, error: str = "", stopped: bool = False) -> None:
        hass.bus.async_fire(EVENT_DOWNLOAD_FINISHED, {"file": name, "ok": ok, "error": error, **({"stopped": True} if stopped else {})})
        if quiet or stopped:  # a pack download reports once, at the end
            return
        if ok:
            persistent_notification.async_create(
                hass, f"{name} is ready in {folder}.", title="Kiwix download finished", notification_id=f"kiwix_{name}"
            )
        else:
            persistent_notification.async_create(
                hass, f"{name}: {error}", title="Kiwix download failed", notification_id=f"kiwix_{name}"
            )

    def failed(error: str) -> bool:
        data.downloads.pop(name, None)
        if keep and data.queue:
            data.queue.fail(name, error)
        finish(False, error)
        return False

    if data.queue:
        if keep:
            data.queue.add(name, url, folder)
        else:
            data.queue.remove(name)
    async def transfer() -> None:
        nonlocal last_bucket
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                await async_download(hass, async_get_clientsession(hass), url, folder, progress, lambda: phase("part"))
                break
            except DownloadError as err:
                if not err.retryable or attempt == len(RETRY_DELAYS):
                    raise
                delay = RETRY_DELAYS[attempt]
                _LOGGER.warning("Download of %s failed (%s); retrying in %s s", name, err, delay)
                data.downloads[name] = {**data.downloads.get(name, {"bytes": 0, "total": 0}), "retry": attempt + 1}
                last_bucket = -1  # so the first new progress clears the "trying again" notice at once
                hass.bus.async_fire(EVENT_DOWNLOAD_PROGRESS, {"file": name, **data.downloads[name]})
                await asyncio.sleep(delay)

    data.stopping.discard(name)
    task = data.transfers[name] = asyncio.create_task(transfer(), name=f"kiwix transfer {name}")
    try:
        await task  # cancelling this whole download (shutdown, stopping a list) cancels the transfer too
        data.transfers.pop(name, None)
        phase("adding")
        await data.backend.async_rescan()
    except asyncio.CancelledError:
        data.transfers.pop(name, None)
        if name not in data.stopping:
            raise  # not the Stop button: shutdown, a reload, or the whole list being stopped
        data.stopping.discard(name)
        data.downloads.pop(name, None)
        if keep and data.queue:
            data.queue.fail(name, STOPPED)
        else:  # an update: nothing would ever offer this partial file again
            part = os.path.join(folder, name + ".part")
            await hass.async_add_executor_job(lambda: os.remove(part) if os.path.isfile(part) else None)
        finish(False, STOPPED, stopped=True)
        return None
    except DownloadError as err:
        data.transfers.pop(name, None)
        _LOGGER.warning("Download of %s failed: %s", name, err)
        return failed(str(err))
    except Exception:
        data.transfers.pop(name, None)
        _LOGGER.exception("Unexpected error downloading %s", name)
        return failed("unexpected error, see the Home Assistant log")
    data.downloads.pop(name, None)
    if data.queue:
        data.queue.remove(name)
    finish(True)
    return True


def retry_download(hass: HomeAssistant, name: str) -> dict[str, Any]:
    """Start a queued (failed or interrupted) download again; the partial file is resumed."""
    data = get_entry(hass).runtime_data
    item = data.queue.get(name) if data.queue else None
    if item is None:
        raise ServiceValidationError(f"{name} is not waiting to be retried")
    return start_download(hass, item["url"], item["folder"])


async def dismiss_download(hass: HomeAssistant, name: str) -> None:
    """Forget a queued download and delete what was partly downloaded."""
    data = get_entry(hass).runtime_data
    if name in data.downloads:
        raise ServiceValidationError(f"{name} is downloading now")
    item = data.queue.get(name) if data.queue else None
    if item is None:
        raise ServiceValidationError(f"{name} is not in the queue")
    part = os.path.join(item["folder"], name + ".part")
    await hass.async_add_executor_job(lambda: os.remove(part) if os.path.isfile(part) else None)
    data.queue.remove(name)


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


def _progress(backend: KiwixBackend, loaded_from: int) -> dict[str, Any]:
    """The first scan so far: a count, and enough of each newly found book to show it arriving."""
    step = backend.progress(loaded_from)
    return step | {"books": [{"id": b.id, "title": b.title, "icon": b.icon} for b in step["books"]]}


async def snapshot(hass: HomeAssistant, loaded_from: int = 0) -> dict[str, Any]:
    """Everything the Library tab shows."""
    data = get_entry(hass).runtime_data
    # a small shelf is read in moments; while a large one is still being read, say so instead of waiting
    await data.backend.async_wait_scanned(1)
    scanning = data.backend.scanning
    books = [] if scanning else await data.backend.async_list_books()
    sources = [
        {"path": s, "available": await hass.async_add_executor_job(os.path.isdir, s), "free_bytes": await hass.async_add_executor_job(_disk_free, s)}
        for s in data.sources
    ]
    return {
        "sources": sources,
        "scanning": scanning,
        "progress": _progress(data.backend, loaded_from) if scanning else None,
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
                "category": b.category,
            }
            for b in books
        ],
        "downloads": {name: dict(progress) for name, progress in data.downloads.items()},
        "failed": data.queue.waiting(set(data.downloads), {os.path.basename(b.path) for b in books}) if data.queue else {},
        "pack": dict(data.pack) if data.pack else None,
        "updating": {k: dict(v) for k, v in data.updating.items()},
    }
