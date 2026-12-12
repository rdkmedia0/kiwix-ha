"""Updating books: check the catalog, download the newer version, then (and only then) drop the old one."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.kiwix.catalog import CATALOG_URL
from custom_components.kiwix.const import CONF_SOURCES, DOMAIN

from .test_library import MERCURY, _make_zim

PAGES = {"Mercury": MERCURY}
# What the (mocked) catalog offers, by series: the file name stem and its size.
CATALOG = {
    "planets_en_all": ("planets_en_all_2026-10", 50_000_000),
    "fresh_en_all": ("fresh_en_all_2026-10", 10_000_000),
}


def _feed(series: str) -> bytes:
    entries = ""
    if series in CATALOG:
        stem, size = CATALOG[series]
        entries = (
            f'<entry><title>{series}</title><name>{series}</name><updated>2026-10-01T00:00:00Z</updated><summary>s</summary>'
            f'<link rel="http://opds-spec.org/acquisition/open-access" type="application/x-zim" '
            f'href="https://dl.example/zim/{stem}.zim.meta4" length="{size}"/></entry>'
        )
    return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'.encode()


@pytest.fixture
def catalog(aioclient_mock):
    async def serve(method, url, data):
        return AiohttpClientMockResponse("GET", url, response=_feed(url.query.get("name", "")))

    aioclient_mock.get(CATALOG_URL, side_effect=serve)
    return aioclient_mock


@pytest.fixture
async def shelf(hass: HomeAssistant, tmp_path: Path):
    """Three books: one with a newer version, one current, one the catalog has never heard of."""
    folder = tmp_path / "lib"
    folder.mkdir()
    _make_zim(folder, "planets_en_all_2026-09", PAGES, meta={"Name": "planets_en_all", "Date": "2026-09-14"})
    _make_zim(folder, "fresh_en_all_2026-10", PAGES, meta={"Name": "fresh_en_all", "Date": "2026-10-20"})
    _make_zim(folder, "mystery_2026-01", PAGES, meta={"Name": "mystery_en", "Date": "2026-01-02"})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return folder


_ids = iter(range(1, 10_000))


async def ask(ws, **msg):
    await ws.send_json({"id": next(_ids), **msg})
    return await ws.receive_json()


def fake_download(*, ok: bool = True, readable: bool = True, hold: asyncio.Event | None = None):
    """Stands in for the downloader: puts the new file in place (or fails to)."""
    calls: list[str] = []

    async def run(hass, data, url, name, target, quiet=False, keep=True):
        calls.append(name)
        if hold:
            await hold.wait()
        if ok:
            if readable:
                _make_zim(Path(target), name.removesuffix(".zim"), PAGES, meta={"Name": "planets_en_all", "Date": "2026-10-05"})
            else:
                (Path(target) / name).write_bytes(b"not a zim file")
            await data.backend.async_rescan()
        data.downloads.pop(name, None)
        return ok

    run.calls = calls
    return run


async def test_check_says_which_books_have_a_newer_version(hass_ws_client, shelf, catalog) -> None:
    res = (await ask(await hass_ws_client(), type="kiwix/updates"))["result"]["books"]
    by = {r["book"]: r for r in res}
    assert by["planets_en_all_2026-09"]["status"] == "update"
    assert by["planets_en_all_2026-09"]["current"] == "2026-09" and by["planets_en_all_2026-09"]["latest"] == "2026-10"
    assert by["planets_en_all_2026-09"]["size_bytes"] == 50_000_000
    assert by["fresh_en_all_2026-10"]["status"] == "current"  # same month: nothing newer
    assert by["mystery_2026-01"]["status"] == "unknown" and "not in the Kiwix catalog" in by["mystery_2026-01"]["reason"]


async def test_an_unreachable_catalog_only_means_cannot_tell(hass_ws_client, shelf, aioclient_mock) -> None:
    aioclient_mock.get(CATALOG_URL, status=503)
    res = (await ask(await hass_ws_client(), type="kiwix/updates"))["result"]["books"]
    assert {r["status"] for r in res} == {"unknown"} and all("catalog" in r["reason"] for r in res)


async def test_an_update_replaces_the_old_copy_only_after_the_new_one_works(hass, hass_ws_client, shelf, catalog) -> None:
    events = []
    hass.bus.async_listen("kiwix_update_finished", lambda e: events.append(dict(e.data)))
    fake = fake_download()
    with patch("custom_components.kiwix.updates._run_download", fake):
        res = (await ask(await hass_ws_client(), type="kiwix/update_book", book="planets_en_all_2026-09"))["result"]
        assert res["started"] is True and res["from"] == "2026-09" and res["to"] == "2026-10"
        await hass.async_block_till_done(wait_background_tasks=True)
    files = sorted(p.name for p in shelf.glob("*.zim"))
    assert "planets_en_all_2026-10.zim" in files and "planets_en_all_2026-09.zim" not in files
    assert fake.calls == ["planets_en_all_2026-10.zim"]
    assert events == [{"book": "planets_en_all_2026-09", "file": "planets_en_all_2026-10.zim", "ok": True, "error": ""}]
    data = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert data.updating == {} and data.downloads == {}
    again = (await ask(await hass_ws_client(), type="kiwix/updates"))["result"]["books"]
    assert {r["book"]: r["status"] for r in again}["planets_en_all_2026-10"] == "current"


async def test_a_failed_download_leaves_the_old_book_alone(hass, hass_ws_client, shelf, catalog) -> None:
    events = []
    hass.bus.async_listen("kiwix_update_finished", lambda e: events.append(dict(e.data)))
    with patch("custom_components.kiwix.updates._run_download", fake_download(ok=False)):
        await ask(await hass_ws_client(), type="kiwix/update_book", book="planets_en_all_2026-09")
        await hass.async_block_till_done(wait_background_tasks=True)
    assert (shelf / "planets_en_all_2026-09.zim").exists()
    assert events[0]["ok"] is False and "old version was kept" in events[0]["error"]


async def test_a_corrupt_new_file_is_discarded_and_the_old_book_kept(hass, hass_ws_client, shelf, catalog) -> None:
    events = []
    hass.bus.async_listen("kiwix_update_finished", lambda e: events.append(dict(e.data)))
    with patch("custom_components.kiwix.updates._run_download", fake_download(readable=False)):
        await ask(await hass_ws_client(), type="kiwix/update_book", book="planets_en_all_2026-09")
        await hass.async_block_till_done(wait_background_tasks=True)
    assert (shelf / "planets_en_all_2026-09.zim").exists()
    assert not (shelf / "planets_en_all_2026-10.zim").exists(), "the unusable download must not be left behind"
    assert events[0]["ok"] is False and "could not be opened" in events[0]["error"]


async def test_if_the_old_copy_cannot_be_removed_the_update_still_counts(hass, hass_ws_client, shelf, catalog) -> None:
    events = []
    hass.bus.async_listen("kiwix_update_finished", lambda e: events.append(dict(e.data)))
    data = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    with patch("custom_components.kiwix.updates._run_download", fake_download()), patch.object(
        data.backend, "async_delete_book", side_effect=PermissionError("read-only")
    ):
        await ask(await hass_ws_client(), type="kiwix/update_book", book="planets_en_all_2026-09")
        await hass.async_block_till_done(wait_background_tasks=True)
    assert (shelf / "planets_en_all_2026-10.zim").exists()
    assert events[0]["ok"] is True and "could not be removed" in events[0]["error"]


@pytest.mark.parametrize(
    ("book", "message"),
    [
        ("fresh_en_all_2026-10", "already up to date"),
        ("mystery_2026-01", "not in the Kiwix catalog"),
        ("nothing", "No book named"),
    ],
)
async def test_nothing_to_update_is_a_clear_error_and_downloads_nothing(hass_ws_client, shelf, catalog, book, message) -> None:
    fake = fake_download()
    with patch("custom_components.kiwix.updates._run_download", fake):
        msg = await ask(await hass_ws_client(), type="kiwix/update_book", book=book)
    assert msg["success"] is False and message in msg["error"]["message"]
    assert fake.calls == []


async def test_not_enough_space_for_both_copies_refuses_before_downloading(hass_ws_client, shelf, catalog) -> None:
    fake = fake_download()
    with patch("custom_components.kiwix.updates._run_download", fake), patch(
        "custom_components.kiwix.updates._disk_free", return_value=40_000_000
    ):
        msg = await ask(await hass_ws_client(), type="kiwix/update_book", book="planets_en_all_2026-09")
    assert msg["success"] is False and "Not enough free space" in msg["error"]["message"] and fake.calls == []
    assert (shelf / "planets_en_all_2026-09.zim").exists()


async def test_the_same_book_cannot_be_updated_twice_at_once(hass, hass_ws_client, shelf, catalog) -> None:
    hold = asyncio.Event()
    with patch("custom_components.kiwix.updates._run_download", fake_download(hold=hold)):
        ws = await hass_ws_client()
        assert (await ask(ws, type="kiwix/update_book", book="planets_en_all_2026-09"))["success"]
        lib = (await ask(ws, type="kiwix/library"))["result"]
        assert lib["updating"] == {"planets_en_all_2026-09": {"file": "planets_en_all_2026-10.zim", "from": "2026-09", "to": "2026-10"}}
        second = await ask(ws, type="kiwix/update_book", book="planets_en_all_2026-09")
        assert second["success"] is False and "already being updated" in second["error"]["message"]
        hold.set()
        await hass.async_block_till_done(wait_background_tasks=True)


async def test_the_update_action_does_the_same(hass, shelf, catalog) -> None:
    with patch("custom_components.kiwix.updates._run_download", fake_download()):
        res = await hass.services.async_call(DOMAIN, "update_book", {"book": "planets_en_all_2026-09"}, blocking=True, return_response=True)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert res["started"] is True and (shelf / "planets_en_all_2026-10.zim").exists()
