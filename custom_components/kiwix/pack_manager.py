"""Starter packs and picked lists: plan against the library, then download one book at a time.

The queue is saved, so a Home Assistant restart in the middle of a large pack carries on (a
partly downloaded book resumes where it stopped). Because the plan is made again on resume,
anything already installed by then is skipped.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from aiohttp import ClientError, ClientTimeout
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .catalog import async_entries_by_name
from .const import DOMAIN, EVENT_PACK_FINISHED, EVENT_PACK_PROGRESS, USER_AGENT
from .downloader import FREE_SPACE_MARGIN, DownloadError, filename_from_url
from .library import Book
from .manager import KiwixConfigEntry, _disk_free, _run_download, get_entry
from .packs import (
    Installed, Row, Wanted, async_load_packs, expand, language_for, language_ids, offer_for, parse_stem, plan,
    region_for_country, satisfies, summarise,
)

_LOGGER = logging.getLogger(__name__)

_CACHE = f"{DOMAIN}_catalog_cache"
_CACHE_SECONDS = 600
RESUME_DELAY = 20  # seconds after setup, so Home Assistant has finished starting
MAX_PICKED = 1000


@dataclass
class QueueItem:
    file: str
    url: str
    title: str
    size_bytes: int = 0
    picked: bool = False  # chosen by hand in the catalog, not part of a pack


def installed_identities(books: list[Book]) -> list[Installed]:
    """What is on the shelf, identified by the ZIM's own metadata and again by its file name."""
    found: list[Installed] = []
    for book in books:
        file = Path(book.path).name
        ids = []
        if book.name:
            ids.append((book.name, book.flavour, book.date))
        ids.append(parse_stem(Path(book.path).stem))  # also by file name: older or copied files may lack metadata
        seen: set[tuple[str, str]] = set()
        for series, flavour, date in ids:
            if (series, flavour) not in seen:
                seen.add((series, flavour))
                found.append(Installed(series, flavour, date, book.title, file))
    return found


async def _entries(hass: HomeAssistant, series: str) -> list[Any]:
    cache: dict[str, tuple[float, list[Any]]] = hass.data.setdefault(_CACHE, {})
    hit = cache.get(series)
    if hit and time.monotonic() - hit[0] < _CACHE_SECONDS:
        return hit[1]
    entries = await async_entries_by_name(async_get_clientsession(hass), series)
    cache[series] = (time.monotonic(), entries)
    return entries


async def build_plan(
    hass: HomeAssistant,
    pack_ids: list[str],
    region: str | None = None,
    include: list[str] | None = None,
    language: str | None = None,
    pictures: bool = False,
    also_english: bool = False,
) -> tuple[dict[str, Any], list[Row], dict[str, Any]]:
    """The status of every book in the chosen packs, and the totals. Raises if the catalog is unreachable.

    Returns the options as resolved (language and region default from Home Assistant), the rows, the totals.
    """
    definitions = await async_load_packs(hass)
    region = region or region_for_country(hass.config.country, definitions)
    language = language if language in language_ids(definitions) else language_for(hass.config.language, definitions)
    wanted = expand(pack_ids, definitions, region, language, pictures, also_english)
    data = get_entry(hass).runtime_data
    installed = installed_identities(await data.backend.async_list_books())

    semaphore = asyncio.Semaphore(4)  # be gentle with Kiwix's servers

    async def fetch(series: str) -> tuple[str, list[Any]]:
        async with semaphore:
            return series, await _entries(hass, series)

    try:
        fetched = dict(await asyncio.gather(*(fetch(s) for s in sorted({w.series for w in wanted}))))
    except (ClientError, TimeoutError, ValueError) as err:
        raise HomeAssistantError(f"Could not reach the Kiwix catalog: {err}") from err
    # With pictures asked for, a book swapped to its picture edition that the catalog does not have falls back to
    # the edition it started as, rather than disappearing from the plan.
    resolved: dict[tuple[str, str], Wanted] = {}
    offers: dict[tuple[str, str], Any] = {}
    for w in wanted:
        offer = offer_for(fetched[w.series], w.series, w.flavour)
        if offer is None and w.fallback:
            w = replace(w, flavour=w.fallback, fallback="", title=w.plain_title or w.title)
            offer = offer_for(fetched[w.series], w.series, w.flavour)
        key = (w.series, w.flavour)
        if key in resolved:  # two entries ended up as the same book
            w = replace(resolved[key], packs=(*resolved[key].packs, *w.packs))
        resolved[key], offers[key] = w, offer

    rows = plan(list(resolved.values()), installed, offers, set(data.downloads), set(include or []))
    summary = summarise(rows)
    free = await hass.async_add_executor_job(_disk_free, data.sources[0])
    summary["free_bytes"] = free
    summary["fits"] = summary["to_download"] == 0 or free is None or summary["bytes"] + FREE_SPACE_MARGIN <= free
    options = {"region": region, "language": language, "pictures": pictures, "also_english": also_english}
    return options, rows, summary


def _store(hass: HomeAssistant) -> Store:
    return Store(hass, 1, f"{DOMAIN}.pack_queue")


def _fire(hass: HomeAssistant, data) -> None:
    if data.pack:
        data.pack["waiting"] = [item.file for item in data.pack_queue[data.pack["index"] :]]
        hass.bus.async_fire(EVENT_PACK_PROGRESS, dict(data.pack))


def _start_queue(hass: HomeAssistant, entry: KiwixConfigEntry, pack_ids: list[str], items: list[QueueItem]) -> None:
    data = entry.runtime_data
    data.pack_queue = items
    data.pack = {
        "packs": pack_ids, "total": len(items), "index": 0, "done": 0, "failed": [], "current": "", "title": "",
        "waiting": [item.file for item in items],
    }
    data.pack_task = entry.async_create_background_task(hass, _run_pack(hass, entry), "kiwix download list")


async def start_pack(
    hass: HomeAssistant,
    pack_ids: list[str],
    region: str | None = None,
    include: list[str] | None = None,
    language: str | None = None,
    pictures: bool = False,
    also_english: bool = False,
) -> dict[str, Any]:
    entry = get_entry(hass)
    data = entry.runtime_data
    busy = "A download list is already running. Wait for it or stop it first."
    if data.pack:
        raise ServiceValidationError(busy)
    options, rows, summary = await build_plan(hass, pack_ids, region, include, language, pictures, also_english)
    chosen = [r for r in rows if r.selected and r.offer]
    if not chosen:
        await _store(hass).async_remove()
        return {"started": False, "reason": "Everything in this selection is already in your library."}
    if not summary["fits"]:
        raise ServiceValidationError(
            f"Not enough free space: this needs about {summary['bytes'] / 1e9:.1f} GB plus a safety margin, "
            f"and {(summary['free_bytes'] or 0) / 1e9:.1f} GB is free in {data.sources[0]}."
        )
    await _store(hass).async_save({"packs": pack_ids, "include": list(include or []), **options})
    if data.pack:  # picked books were queued while this was being planned
        raise ServiceValidationError(busy)
    _start_queue(hass, entry, pack_ids, [QueueItem(r.offer.file, r.offer.url, r.title, r.offer.size_bytes) for r in chosen])
    return {"started": True, "books": len(chosen), "bytes": summary["bytes"], **options}


async def start_many(hass: HomeAssistant, books: list[dict[str, Any]]) -> dict[str, Any]:
    """Download books picked from the catalog, one at a time. Adds to the list already running, if there is one."""
    entry = get_entry(hass)
    data = entry.runtime_data
    wanted: list[QueueItem] = []
    for book in books:
        try:
            file = filename_from_url(book["url"])
        except DownloadError as err:
            raise ServiceValidationError(f"{book['url']}: {err}") from err
        wanted.append(QueueItem(file, book["url"], book.get("title") or file, book.get("size_bytes") or 0, picked=True))
    installed = {Path(b.path).name for b in await data.backend.async_list_books()}
    free = await hass.async_add_executor_job(_disk_free, data.sources[0])

    # no await from here until the list is updated, so it cannot finish or change underneath
    running = data.pack is not None
    ahead = data.pack_queue[max(data.pack["index"] - 1, 0) :] if running else []
    skip = installed | set(data.downloads) | {item.file for item in ahead}
    items: list[QueueItem] = []
    for item in wanted:
        if item.file not in skip:
            skip.add(item.file)
            items.append(item)
    if not items:
        return {"started": False, "added": 0, "reason": "Those books are already in your library or on the way."}
    needed = sum(item.size_bytes for item in [*ahead, *items])
    if free is not None and needed + FREE_SPACE_MARGIN > free:
        raise ServiceValidationError(
            f"Not enough free space: this needs about {needed / 1e9:.1f} GB plus a safety margin, "
            f"and {free / 1e9:.1f} GB is free in {data.sources[0]}."
        )
    if running:
        data.pack_queue.extend(items)
        data.pack["total"] += len(items)
        _fire(hass, data)
    else:
        _start_queue(hass, entry, [], items)
    await _save_picked(hass, data)
    return {"started": True, "added": len(items), "bytes": sum(item.size_bytes for item in items)}


async def _save_picked(hass: HomeAssistant, data) -> None:
    """Keep the picked books beside any pack choice, so a restart carries on with them too."""
    saved = await _store(hass).async_load() or {}
    if data.pack is None:  # already finished
        return
    saved["urls"] = [
        {"url": i.url, "title": i.title, "size_bytes": i.size_bytes}
        for i in data.pack_queue[max(data.pack["index"] - 1, 0) :]
        if i.picked
    ]
    await _store(hass).async_save(saved)


async def _run_pack(hass: HomeAssistant, entry: KiwixConfigEntry) -> None:
    data = entry.runtime_data
    folder = data.sources[0]
    ok = 0
    failed: list[str] = []
    finished = False
    index = 0
    try:
        while index < len(data.pack_queue):  # the list can grow while it runs
            item = data.pack_queue[index]
            index += 1
            name = item.file
            data.pack.update(index=index, current=name, title=item.title)
            _fire(hass, data)
            if name in data.downloads:  # something else is already fetching this file
                continue
            data.downloads[name] = {"bytes": 0, "total": 0}
            result = await _run_download(hass, data, item.url, name, folder, quiet=True)
            if result:
                ok += 1
            elif result is False:  # None: the person stopped this one, the list goes on without it
                failed.append(name)
            data.pack.update(done=ok, failed=list(failed))
            _fire(hass, data)
        finished = True
    except asyncio.CancelledError:
        # Cancelled by the user: forget the queue. Cancelled by shutdown or reload: keep it, so it resumes.
        if data.pack and data.pack.get("cancelled"):
            finished = True
            hass.bus.async_fire(EVENT_PACK_FINISHED, {"ok": ok, "failed": failed, "cancelled": True})
        raise
    finally:
        if data.pack and data.pack.get("current"):
            data.downloads.pop(data.pack["current"], None)
            if data.pack.get("cancelled") and data.queue:
                data.queue.remove(data.pack["current"])
        total, picked = len(data.pack_queue), any(i.picked for i in data.pack_queue)
        data.pack = None
        data.pack_task = None
        data.pack_queue = []
        if finished:
            await _store(hass).async_remove()
    hass.bus.async_fire(EVENT_PACK_FINISHED, {"ok": ok, "failed": failed, "cancelled": False})
    message = f"{ok} of {total} books downloaded."
    if failed:
        message += " Not downloaded: " + ", ".join(failed) + ". Retry them in the Kiwix panel; finished books are skipped."
    persistent_notification.async_create(
        hass, message, title="Kiwix downloads finished" if picked else "Kiwix starter pack finished",
        notification_id="kiwix_pack",
    )


async def cancel_pack(hass: HomeAssistant) -> bool:
    data = get_entry(hass).runtime_data
    if not data.pack or not data.pack_task:
        return False
    data.pack["cancelled"] = True
    data.pack_task.cancel()
    return True


async def resume_pack(hass: HomeAssistant, entry: KiwixConfigEntry) -> None:
    """After a restart, carry on with a pack or a picked list that was interrupted."""
    saved = await _store(hass).async_load()
    if not saved:
        return
    await asyncio.sleep(RESUME_DELAY)
    try:
        if saved.get("packs"):
            result = await start_pack(
                hass, saved["packs"], saved.get("region"), saved.get("include"),
                saved.get("language"), saved.get("pictures", False), saved.get("also_english", False),
            )
            _LOGGER.info("Resuming the interrupted pack download: %s", result)
    except (HomeAssistantError, ServiceValidationError) as err:
        _LOGGER.warning("Could not resume the interrupted pack download (%s). Start it again from the panel.", err)
    try:
        if saved.get("urls"):
            _LOGGER.info("Resuming the interrupted download list: %s", await start_many(hass, saved["urls"]))
    except (HomeAssistantError, ServiceValidationError) as err:
        _LOGGER.warning("Could not resume the interrupted download list (%s). Pick the books again.", err)


async def url_check(hass: HomeAssistant, url: str, folder: str | None = None) -> dict[str, Any]:
    """What a link to a ZIM would download, and whether the library already has it."""
    data = get_entry(hass).runtime_data
    try:
        name = filename_from_url(url)
    except DownloadError as err:
        raise ServiceValidationError(str(err)) from err
    target = folder or data.sources[0]
    if target not in data.sources:
        raise ServiceValidationError(f"{target} is not one of the library folders: {', '.join(data.sources)}")

    size: int | None = None
    reachable = False
    try:
        async with async_get_clientsession(hass).get(
            url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}, timeout=ClientTimeout(total=30)
        ) as resp:
            reachable = resp.status in (200, 206)
            span = resp.headers.get("Content-Range", "")
            if "/" in span and span.rsplit("/", 1)[1].isdigit():
                size = int(span.rsplit("/", 1)[1])
            elif resp.status == 200 and resp.headers.get("Content-Length", "").isdigit():
                size = int(resp.headers["Content-Length"])
    except (ClientError, TimeoutError):
        reachable = False

    series, flavour, _date = parse_stem(name.removesuffix(".zim"))
    installed = installed_identities(await data.backend.async_list_books())
    same = next((i for i in installed if i.series == series and satisfies(i.flavour, flavour)), None)
    free = await hass.async_add_executor_job(_disk_free, target)
    file_exists = await hass.async_add_executor_job(os.path.exists, os.path.join(target, name))
    return {
        "file": name,
        "folder": target,
        "reachable": reachable,
        "size_bytes": size,
        "free_bytes": free,
        "fits": size is None or free is None or size + FREE_SPACE_MARGIN <= free,
        "file_exists": file_exists,
        "already_have": {"title": same.title, "file": same.file} if same else None,
    }
