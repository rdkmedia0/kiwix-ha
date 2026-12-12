"""Books picked from the catalog: one download list, saved across restarts."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

from custom_components.kiwix import pack_manager

from .test_pack_flow import Recorder, ask, catalog, shelf  # noqa: F401 - fixtures

QUEUE = "kiwix.pack_queue"


def _book(name: str, size: int = 1000) -> dict:
    return {"url": f"https://download.example.org/zim/{name}.zim", "title": name, "size_bytes": size}


async def test_picked_books_download_one_at_a_time_and_more_can_be_added(hass, hass_ws_client, hass_storage, shelf) -> None:
    rec = Recorder()
    rec.gate = asyncio.Event()
    ws = await hass_ws_client()
    with patch("custom_components.kiwix.pack_manager._run_download", rec):
        first = await ask(ws, type="kiwix/download_many", books=[_book("a_2026-01"), _book("b_2026-01"), _book("a_2026-01")])
        assert first["result"] == {"started": True, "added": 2, "bytes": 2000}
        more = await ask(ws, type="kiwix/download_many", books=[_book("b_2026-01"), _book("c_2026-01")])
        assert more["result"]["added"] == 1
        state = (await ask(ws, type="kiwix/library"))["result"]["pack"]
        assert (state["total"], state["index"], state["waiting"]) == (3, 1, ["b_2026-01.zim", "c_2026-01.zim"])
        assert [b["title"] for b in hass_storage[QUEUE]["data"]["urls"]] == ["a_2026-01", "b_2026-01", "c_2026-01"]
        rec.gate.set()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert rec.names == ["a_2026-01.zim", "b_2026-01.zim", "c_2026-01.zim"] and rec.max_running == 1
    assert QUEUE not in hass_storage


async def test_too_big_or_unsafe_lists_are_refused(hass, hass_ws_client, shelf) -> None:
    ws = await hass_ws_client()
    huge = await ask(ws, type="kiwix/download_many", books=[_book("a_2026-01", 10**18)])
    assert huge["success"] is False and "free space" in huge["error"]["message"]
    bad = await ask(ws, type="kiwix/download_many", books=[{"url": "http://example.org/a.zim"}])
    assert bad["success"] is False and "https" in bad["error"]["message"]


async def test_a_saved_list_carries_on_after_a_restart(hass, hass_storage, shelf) -> None:
    hass_storage[QUEUE] = {"version": 1, "key": QUEUE, "data": {"urls": [_book("a_2026-01")]}}
    rec = Recorder()
    entry = hass.config_entries.async_loaded_entries("kiwix")[0]
    with patch("custom_components.kiwix.pack_manager._run_download", rec), patch.object(pack_manager, "RESUME_DELAY", 0):
        await pack_manager.resume_pack(hass, entry)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert rec.names == ["a_2026-01.zim"]
    assert QUEUE not in hass_storage
