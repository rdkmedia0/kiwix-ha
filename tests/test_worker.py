"""The helper process that keeps libzim's lock out of Home Assistant."""

from __future__ import annotations

import asyncio
import io
import pickle
from pathlib import Path

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kiwix.backend import LibzimBackend, _Reply
from custom_components.kiwix.const import CONF_SOURCES, DOMAIN

from .test_library import MERCURY, _make_zim


async def test_reads_through_the_helper(hass: HomeAssistant, tmp_path: Path) -> None:
    _make_zim(tmp_path, "planets", {"Mercury": MERCURY})
    backend = LibzimBackend(hass, [str(tmp_path)])
    try:
        assert [b.id for b in await backend.async_rescan()] == ["planets"]
        assert (await backend.async_search("Mercury"))[0].title == "Mercury"
        assert "Mercury" in (await backend.async_get_article("planets", "Mercury")).html
        with pytest.raises(KeyError):
            await backend.async_delete_book("nothing")
    finally:
        await backend.async_close()


async def test_a_dead_helper_is_replaced(hass: HomeAssistant, tmp_path: Path) -> None:
    _make_zim(tmp_path, "planets", {"Mercury": MERCURY})
    backend = LibzimBackend(hass, [str(tmp_path)])
    try:
        await backend.async_rescan()
        backend._process.kill()
        await backend._process.wait()
        assert (await backend.async_get_article("planets", "Mercury")).title == "Mercury"
    finally:
        await backend.async_close()


async def test_setup_does_not_wait_for_the_books(hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    release = asyncio.Event()
    real = LibzimBackend._call

    async def slow(self, method, *args):
        if method == "rescan":
            await release.wait()  # a disk that takes its time
        return await real(self, method, *args)

    monkeypatch.setattr(LibzimBackend, "_call", slow)
    _make_zim(tmp_path, "planets", {"Mercury": MERCURY})
    entry = MockConfigEntry(domain=DOMAIN, options={CONF_SOURCES: [str(tmp_path)]})
    entry.add_to_hass(hass)
    assert await asyncio.wait_for(hass.config_entries.async_setup(entry.entry_id), 10)
    assert entry.state is ConfigEntryState.LOADED
    backend = entry.runtime_data.backend
    assert backend.scanning
    asked = hass.async_create_task(backend.async_list_books())
    await asyncio.sleep(0.1)
    assert not asked.done()  # it waits rather than report an empty shelf, which would download books again
    release.set()
    assert [b.id for b in await asked] == ["planets"]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_unchanged_books_are_listed_from_saved_details(hass: HomeAssistant, tmp_path: Path, hass_storage: dict) -> None:
    _make_zim(tmp_path, "planets", {"Mercury": MERCURY})
    first = LibzimBackend(hass, [str(tmp_path)])
    try:
        await first.async_rescan()
    finally:
        await first.async_close()
    hass_storage["kiwix.books"]["data"]["books"][0]["title"] = "From the saved details"
    second = LibzimBackend(hass, [str(tmp_path)])
    try:
        assert [b.title for b in await second.async_rescan()] == ["From the saved details"]
        # not opened by the scan, but opened when asked for
        assert (await second.async_get_article("planets", "Mercury")).title == "Mercury"
        await second.async_warm()
    finally:
        await second.async_close()


async def test_the_first_scan_reports_each_book(hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _make_zim(tmp_path, "planets", {"Mercury": MERCURY})
    _make_zim(tmp_path, "moons", {"Mercury": MERCURY})
    (tmp_path / "broken.zim").write_bytes(b"not a zim")
    backend = LibzimBackend(hass, [str(tmp_path)])
    seen: list[tuple] = []
    real = list.append

    class Watched(list):
        def append(self, book):
            seen.append((backend._done, backend._total, book.id))
            real(self, book)

    backend._loaded = Watched()
    try:
        await backend.async_rescan()
    finally:
        await backend.async_close()
    assert seen == [(2, 3, "moons"), (3, 3, "planets")]  # the unreadable file counts, but is not a book
    assert backend.progress()["books"] == [] and backend.progress(7)["from"] == 0


def test_a_reply_cannot_run_code() -> None:
    hostile = b"cos\nsystem\n(S'echo no'\ntR."
    with pytest.raises(pickle.UnpicklingError):
        _Reply(io.BytesIO(hostile)).load()
