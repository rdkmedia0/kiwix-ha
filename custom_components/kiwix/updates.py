"""Updating a book to the version the Kiwix catalog now offers.

An update downloads the newer file first and removes the old copy only after the new one has been
verified and opens. If anything fails, the book you had is left exactly as it was.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .const import EVENT_UPDATE_FINISHED
from .downloader import FREE_SPACE_MARGIN
from .library import Book
from .manager import KiwixConfigEntry, _disk_free, _run_download, get_entry
from .pack_manager import _entries
from .packs import Offer, _month, offer_for, parse_stem

_LOGGER = logging.getLogger(__name__)


def _remove_quietly(path: str) -> None:
    """Delete a file we just downloaded that turned out to be unusable (blocking)."""
    try:
        os.remove(path)
    except OSError:
        pass


def identify(book: Book) -> tuple[str, str, str]:
    """(series, edition, date) of an installed book: the ZIM's metadata first, its file name otherwise."""
    stem_series, stem_flavour, stem_date = parse_stem(Path(book.path).stem)
    if book.name:
        return book.name, book.flavour, book.date or stem_date
    return stem_series, stem_flavour, stem_date


async def _offer(hass: HomeAssistant, series: str, flavour: str) -> Offer | None:
    return offer_for(await _entries(hass, series), series, flavour)


async def check_updates(hass: HomeAssistant) -> list[dict[str, Any]]:
    """For every installed book: is a newer version in the catalog? Books that cannot be checked say why."""
    data = get_entry(hass).runtime_data
    books = await data.backend.async_list_books()
    semaphore = asyncio.Semaphore(4)  # be gentle with Kiwix's servers

    async def check(book: Book) -> dict[str, Any]:
        series, flavour, date = identify(book)
        result: dict[str, Any] = {"book": book.id, "status": "unknown", "current": _month(date), "latest": "", "size_bytes": 0, "file": ""}
        if not series or not date:
            result["reason"] = "This file does not say which book it is."
            return result
        try:
            async with semaphore:
                offer = await _offer(hass, series, flavour)
        except Exception:  # noqa: BLE001 - offline, catalog down: simply cannot tell
            result["reason"] = "Could not reach the Kiwix catalog."
            return result
        if offer is None:
            result["reason"] = "This book is not in the Kiwix catalog."
            return result
        result.update(latest=_month(offer.date), size_bytes=offer.size_bytes, file=offer.file)
        result["status"] = "update" if _month(offer.date) > _month(date) else "current"
        return result

    return list(await asyncio.gather(*(check(b) for b in books)))


async def start_update(hass: HomeAssistant, book_id: str) -> dict[str, Any]:
    entry = get_entry(hass)
    data = entry.runtime_data
    book = next((b for b in await data.backend.async_list_books() if b.id == book_id), None)
    if book is None:
        raise ServiceValidationError(f"No book named {book_id}")
    if book_id in data.updating:
        raise ServiceValidationError(f"{book.title} is already being updated")
    series, flavour, date = identify(book)
    try:
        offer = await _offer(hass, series, flavour) if series and date else None
    except Exception as err:  # noqa: BLE001
        raise HomeAssistantError(f"Could not reach the Kiwix catalog: {err}") from err
    if offer is None:
        raise ServiceValidationError(f"{book.title} cannot be updated: it is not in the Kiwix catalog.")
    if _month(offer.date) <= _month(date):
        raise ServiceValidationError(f"{book.title} is already up to date ({_month(date)}).")
    if offer.file in data.downloads:
        raise ServiceValidationError(f"{offer.file} is already downloading")
    folder = book.folder if book.folder in data.sources else data.sources[0]
    free = await hass.async_add_executor_job(_disk_free, folder)
    # The old copy stays until the new one is in place, so both must fit for a while.
    if free is not None and offer.size_bytes + FREE_SPACE_MARGIN > free:
        raise ServiceValidationError(
            f"Not enough free space to update {book.title}: it needs about {offer.size_bytes / 1e9:.1f} GB "
            f"while the old copy is kept, and {free / 1e9:.1f} GB is free."
        )
    data.updating[book_id] = {"file": offer.file, "from": _month(date), "to": _month(offer.date)}
    data.downloads[offer.file] = {"bytes": 0, "total": 0}
    entry.async_create_background_task(hass, _run_update(hass, entry, book, offer, folder), f"kiwix update {book_id}")
    return {"started": True, "book": book_id, "from": _month(date), "to": _month(offer.date), "size_bytes": offer.size_bytes}


async def _run_update(hass: HomeAssistant, entry: KiwixConfigEntry, book: Book, offer: Offer, folder: str) -> None:
    data = entry.runtime_data
    ok = False
    error = ""
    try:
        result = await _run_download(hass, data, offer.url, offer.file, folder, quiet=True, keep=False)
        if result is None:  # stopped by the person: the old book is untouched and there is nothing to report
            error = "Update stopped. The old version was kept."
        elif result:
            arrived = any(Path(b.path).name == offer.file for b in await data.backend.async_list_books())
            if arrived:
                try:
                    await data.backend.async_delete_book(book.id)  # only now is the old copy removed
                    await data.backend.async_rescan()
                    ok = True
                except (KeyError, PermissionError, OSError) as err:
                    error = f"The new version is installed, but the old copy could not be removed: {err}"
                    ok = True  # the book is updated; a leftover old file is harmless
            else:
                error = "The new file could not be opened. The old version was kept."
                await hass.async_add_executor_job(_remove_quietly, os.path.join(folder, offer.file))
        else:
            error = "The download failed. The old version was kept."
    except asyncio.CancelledError:
        raise  # shutdown or reload: nothing was removed, so nothing is lost
    finally:
        data.updating.pop(book.id, None)
        data.downloads.pop(offer.file, None)
    hass.bus.async_fire(EVENT_UPDATE_FINISHED, {"book": book.id, "file": offer.file, "ok": ok, "error": error})
    if result is None:
        return
    persistent_notification.async_create(
        hass,
        f"{book.title} updated to {_month(offer.date)}." + (f" {error}" if error else "")
        if ok
        else f"{book.title} was not updated. {error}",
        title="Kiwix update finished" if ok else "Kiwix update failed",
        notification_id=f"kiwix_update_{book.id}",
    )
