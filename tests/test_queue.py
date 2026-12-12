"""Retries, the queue of unfinished downloads, and searching by file name."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.kiwix import manager
from custom_components.kiwix.catalog import CATALOG_URL
from custom_components.kiwix.downloader import DownloadError

from .test_panel_api import lib  # noqa: F401 - fixture
from .test_library import _make_zim

URL = "https://dl.example.org/zim/moons_2026-12.zim"


def _fake(failures: list[DownloadError], calls: list[str]):
    """Stands in for the downloader: fails with each of `failures` in turn, then writes a real book."""

    async def download(hass, session, url, folder, progress=None, checking=None):
        calls.append(url)
        if failures:
            Path(folder, "moons_2026-12.zim.part").write_bytes(b"half")
            raise failures.pop(0)
        await hass.async_add_executor_job(_make_zim, Path(folder), "moons_2026-12", {"Moon": "<p>The Moon orbits Earth.</p>"})
        Path(folder, "moons_2026-12.zim.part").unlink(missing_ok=True)

    return download


async def _run(hass: HomeAssistant, ws, failures: list[DownloadError]) -> list[str]:
    calls: list[str] = []
    with patch.object(manager, "async_download", _fake(failures, calls)), patch.object(manager, "RETRY_DELAYS", (0, 0)):
        await ws.send_json_auto_id({"type": "kiwix/download", "url": URL})
        assert (await ws.receive_json())["success"]
        await hass.async_block_till_done(wait_background_tasks=True)
    return calls


async def _library(ws) -> dict:
    await ws.send_json_auto_id({"type": "kiwix/library"})
    return (await ws.receive_json())["result"]


def _lost() -> DownloadError:
    return DownloadError("Connection problem", retryable=True)


async def test_a_passing_failure_is_retried_by_itself(hass, hass_ws_client, lib) -> None:  # noqa: F811
    ws = await hass_ws_client()
    calls = await _run(hass, ws, [_lost(), _lost()])
    assert len(calls) == 3
    res = await _library(ws)
    assert res["failed"] == {} and res["downloads"] == {}
    assert "moons_2026-12.zim" in [b["file"] for b in res["books"]]


async def test_after_two_retries_it_waits_in_the_queue_and_can_be_retried(hass, hass_ws_client, hass_storage, lib) -> None:  # noqa: F811
    ws = await hass_ws_client()
    assert len(await _run(hass, ws, [_lost(), _lost(), _lost()])) == 3
    res = await _library(ws)
    assert res["failed"]["moons_2026-12.zim"]["error"] == "Connection problem"
    calls: list[str] = []
    with patch.object(manager, "async_download", _fake([], calls)):
        await ws.send_json_auto_id({"type": "kiwix/download_retry", "file": "moons_2026-12.zim"})
        assert (await ws.receive_json())["success"]
        await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [URL] and (await _library(ws))["failed"] == {}


async def test_a_lasting_failure_is_not_retried_and_can_be_removed(hass, hass_ws_client, lib) -> None:  # noqa: F811
    ws = await hass_ws_client()
    assert len(await _run(hass, ws, [DownloadError("Server answered 404")])) == 1
    await ws.send_json_auto_id({"type": "kiwix/download_dismiss", "file": "moons_2026-12.zim"})
    assert (await ws.receive_json())["success"]
    assert (await _library(ws))["failed"] == {}
    assert not (lib / "moons_2026-12.zim.part").exists()


async def test_the_queue_survives_a_reload(hass, hass_ws_client, lib) -> None:  # noqa: F811
    ws = await hass_ws_client()
    await _run(hass, ws, [DownloadError("Server answered 404")])
    entry = hass.config_entries.async_entries("kiwix")[0]
    await hass.async_block_till_done()
    queue = entry.runtime_data.queue
    await queue._store.async_save(queue._items)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert "moons_2026-12.zim" in (await _library(ws))["failed"]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("wikipedia_en_all_maxi_2026-08.zim", ("wikipedia_en_all_maxi_2026-08.zim", "wikipedia_en_all", "maxi", "2026-08")),
        ("https://download.kiwix.org/zim/wikipedia/wikipedia_en_all_maxi_2026-08.zim",
         ("wikipedia_en_all_maxi_2026-08.zim", "wikipedia_en_all", "maxi", "2026-08")),
        ("wikipedia_en_all_maxi", ("wikipedia_en_all_maxi.zim", "wikipedia_en_all", "maxi", "")),
        ("water treatment", None),
        ("water", None),
    ],
)
def test_reading_a_file_name(query, expected) -> None:
    assert manager.file_query(query) == expected


def _feed(*flavours: tuple[str, str]) -> str:
    entries = "".join(
        f"""<entry><title>Wikipedia {f}</title><name>wikipedia_en_all</name><flavour>{f}</flavour>
        <link rel="http://opds-spec.org/acquisition/open-access" type="application/x-zim"
        href="https://dl.example/zim/wikipedia_en_all_{f}_{d}.zim.meta4" length="1000000"/></entry>"""
        for f, d in flavours
    )
    return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'


async def test_searching_by_file_name_finds_that_book(hass_ws_client, aioclient_mock, lib) -> None:  # noqa: F811
    aioclient_mock.get(CATALOG_URL, text=_feed(("maxi", "2026-08"), ("nopic", "2026-06")))
    ws = await hass_ws_client()
    await ws.send_json_auto_id({"type": "kiwix/catalog", "query": "wikipedia_en_all_maxi_2026-08.zim", "language": "deu"})
    res = (await ws.receive_json())["result"]
    assert [r["file"] for r in res["results"]] == ["wikipedia_en_all_maxi_2026-08.zim"]
    assert res["by_file"] and res["note"] == ""
    query = aioclient_mock.mock_calls[0][1].query
    assert query["name"] == "wikipedia_en_all" and "lang" not in query


async def test_an_old_file_name_offers_the_current_one_and_says_so(hass_ws_client, aioclient_mock, lib) -> None:  # noqa: F811
    aioclient_mock.get(CATALOG_URL, text=_feed(("maxi", "2026-08"), ("nopic", "2026-06")))
    ws = await hass_ws_client()
    await ws.send_json_auto_id({"type": "kiwix/catalog", "query": "wikipedia_en_all_maxi_2024-01.zim"})
    res = (await ws.receive_json())["result"]
    assert [r["file"] for r in res["results"]] == ["wikipedia_en_all_maxi_2026-08.zim"]
    assert "2024-01.zim is not in the catalog" in res["note"]


def _hanging(started: asyncio.Event, hang: str = "moons"):
    """A download that writes part of the file and then never finishes (for books whose name starts with `hang`)."""

    async def download(hass, session, url, folder, progress=None, checking=None):
        name = url.rsplit("/", 1)[-1]
        if name.startswith(hang):
            Path(folder, name + ".part").write_bytes(b"half")
            started.set()
            await asyncio.Event().wait()
        await hass.async_add_executor_job(_make_zim, Path(folder), name.removesuffix(".zim"), {"Page": "<p>x</p>"})

    return download


async def _stop(ws, file: str = "moons_2026-12.zim") -> dict:
    await ws.send_json_auto_id({"type": "kiwix/download_stop", "file": file})
    return await ws.receive_json()


async def test_a_download_can_be_stopped_and_carried_on_later(hass, hass_ws_client, lib) -> None:  # noqa: F811
    ws = await hass_ws_client()
    started = asyncio.Event()
    with patch.object(manager, "async_download", _hanging(started)):
        await ws.send_json_auto_id({"type": "kiwix/download", "url": URL})
        assert (await ws.receive_json())["success"]
        await started.wait()
        assert (await _stop(ws))["success"]
        await hass.async_block_till_done(wait_background_tasks=True)
    res = await _library(ws)
    assert res["downloads"] == {} and res["failed"]["moons_2026-12.zim"]["error"] == manager.STOPPED
    assert Path(res["failed"]["moons_2026-12.zim"]["folder"], "moons_2026-12.zim.part").exists()  # kept, to resume
    assert (await _stop(ws))["success"] is False  # nothing left to stop
    with patch.object(manager, "async_download", _fake([], [])):
        await ws.send_json_auto_id({"type": "kiwix/download_retry", "file": "moons_2026-12.zim"})
        assert (await ws.receive_json())["success"]
        await hass.async_block_till_done(wait_background_tasks=True)
    assert "moons_2026-12.zim" in [b["file"] for b in (await _library(ws))["books"]]


async def test_stopping_one_book_of_a_list_goes_on_with_the_next(hass, hass_ws_client, lib) -> None:  # noqa: F811
    ws = await hass_ws_client()
    started = asyncio.Event()
    books = [{"url": URL}, {"url": "https://dl.example.org/zim/stars_2026-12.zim"}]
    with patch.object(manager, "async_download", _hanging(started)):
        await ws.send_json_auto_id({"type": "kiwix/download_many", "books": books})
        assert (await ws.receive_json())["success"]
        await started.wait()
        assert (await _stop(ws))["success"]
        await hass.async_block_till_done(wait_background_tasks=True)
    res = await _library(ws)
    assert res["pack"] is None and "stars_2026-12.zim" in [b["file"] for b in res["books"]]
    assert list(res["failed"]) == ["moons_2026-12.zim"]


async def test_a_stopped_update_leaves_no_partial_file(hass, hass_ws_client, lib, tmp_path) -> None:  # noqa: F811
    data = hass.config_entries.async_loaded_entries("kiwix")[0].runtime_data
    started = asyncio.Event()
    with patch.object(manager, "async_download", _hanging(started)):
        run = hass.async_create_task(manager._run_download(hass, data, URL, "moons_2026-12.zim", str(tmp_path), quiet=True, keep=False))
        await started.wait()
        manager.stop_download(hass, "moons_2026-12.zim")
        assert await run is None
    assert not (tmp_path / "moons_2026-12.zim.part").exists() and data.downloads == {}
