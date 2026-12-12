"""Places the person has saved on a map, kept in Home Assistant so every device sees the same ones.

A map book's scripts never read this list. The panel hands a map only the pins the person asks to see on it, and
saves one only after the person confirms it in the panel.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.storage import Store

from .const import DOMAIN

MAX_PINS = 500
_LOCK = asyncio.Lock()  # two saves at once must not lose one


def _store(hass: HomeAssistant) -> Store[dict[str, list[dict[str, Any]]]]:
    return Store(hass, 1, f"{DOMAIN}.pins")


async def async_list(hass: HomeAssistant) -> list[dict[str, Any]]:
    return (await _store(hass).async_load() or {}).get("pins", [])


async def async_save(
    hass: HomeAssistant, name: str, lat: float, lon: float, note: str = "", pin_id: str | None = None
) -> dict[str, Any]:
    """Add a pin, or change the one with `pin_id`."""
    if not (name := name.strip()):
        raise ServiceValidationError("Give the pin a name")
    async with _LOCK:
        saved = await async_list(hass)
        if pin_id is None:
            if len(saved) >= MAX_PINS:
                raise ServiceValidationError(f"At most {MAX_PINS} pins: delete one first")
        elif not any(p["id"] == pin_id for p in saved):
            raise ServiceValidationError("That pin is no longer saved")
        pin = {"id": pin_id or uuid.uuid4().hex[:12], "name": name, "note": note.strip(), "lat": lat, "lon": lon}
        kept = [pin if p["id"] == pin["id"] else p for p in saved] if pin_id else [*saved, pin]
        await _store(hass).async_save({"pins": kept})
    return pin


async def async_delete(hass: HomeAssistant, pin_id: str) -> None:
    async with _LOCK:
        await _store(hass).async_save({"pins": [p for p in await async_list(hass) if p["id"] != pin_id]})
