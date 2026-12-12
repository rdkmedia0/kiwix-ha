"""Downloads that are not finished, saved so that a failure or a restart does not lose them.

An entry is added when a download starts and removed when the book is in the library. What is left is either
running now, or waiting for the person to press Retry (or Remove, which also deletes the partial file).
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

INTERRUPTED = "Interrupted, for example by a restart"


class DownloadQueue:
    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, dict[str, str]]] = Store(hass, 1, f"{DOMAIN}_downloads")
        self._items: dict[str, dict[str, str]] = {}

    async def async_load(self) -> None:
        self._items = await self._store.async_load() or {}

    def _save(self) -> None:
        self._store.async_delay_save(lambda: self._items, 1)

    def add(self, name: str, url: str, folder: str) -> None:
        self._items[name] = {"url": url, "folder": folder, "error": ""}
        self._save()

    def fail(self, name: str, error: str) -> None:
        if name in self._items:
            self._items[name]["error"] = error
            self._save()

    def remove(self, name: str) -> None:
        if self._items.pop(name, None) is not None:
            self._save()

    def get(self, name: str) -> dict[str, str] | None:
        return self._items.get(name)

    def waiting(self, running: set[str], installed: set[str]) -> dict[str, dict[str, str]]:
        """What can be retried: not running and not already in the library."""
        return {
            name: {"error": item["error"] or INTERRUPTED, "folder": item["folder"]}
            for name, item in self._items.items()
            if name not in running and name not in installed
        }
