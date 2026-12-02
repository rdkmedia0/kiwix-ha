"""Packs end to end: plan against a mocked catalog, a sequential queue, cancel, resume, link check."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest
import yarl
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.kiwix import pack_manager
from custom_components.kiwix.catalog import CATALOG_URL
from custom_components.kiwix.const import CONF_SOURCES, DOMAIN
from custom_components.kiwix.packs import load_packs

from .test_library import MERCURY, _make_zim

DEFS = load_packs()
FLAVOURS: dict[str, set[str]] = {}
NO_PICTURE_EDITION = {"wikibooks_en_all"}  # the mock catalog has no maxi edition of these, to test the fallback
for _p in DEFS["packs"]:
    for _i in [
        *_p["items"],
        *(i for r in _p.get("regional", {}).values() for i in r),
        *(i for items in _p.get("localized", {}).values() for i in items),
    ]:
        FLAVOURS.setdefault(_i["series"], set()).add(_i.get("flavour", ""))
for _series, _flavours in FLAVOURS.items():
    if _flavours & {"mini", "nopic"} and _series not in NO_PICTURE_EDITION:
        _flavours.add("maxi")  # the catalog offers a picture edition of everything that is not already complete


def _feed(series: str) -> bytes:
    entries = ""
    for flavour in sorted(FLAVOURS.get(series, {""})):
        stem = f"{series}{'_' + flavour if flavour else ''}_2026-10"
        entries += (
            f'<entry><title>{series}</title><name>{series}</name><updated>2026-10-01T00:00:00Z</updated><summary>s</summary>'
            f'<link rel="http://opds-spec.org/acquisition/open-access" type="application/x-zim" '
            f'href="https://dl.example/zim/{stem}.zim.meta4" length="10000000"/></entry>'
        )
    return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'.encode()


@pytest.fixture
def catalog(aioclient_mock):
    async def serve(method, url, data):
        name = url.query.get("name", "")
        return AiohttpClientMockResponse("GET", url, response=_feed(name))

    aioclient_mock.get(CATALOG_URL, side_effect=serve)
    return aioclient_mock


@pytest.fixture
async def shelf(hass: HomeAssistant, tmp_path: Path):
    """A library that already holds zimgit-water (found by its file name) and the WikiMed maxi edition."""
    folder = tmp_path / "lib"
    folder.mkdir()
    _make_zim(folder, "zimgit-water_en_2024-08", {"Home": MERCURY})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)]})
    entry.add_to_hass(hass)
    hass.config.country = "US"
    with patch("custom_components.kiwix.pack_manager.RESUME_DELAY", 0):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return folder


import itertools

_IDS = itertools.count(1)


async def ask(ws, **msg):
    await ws.send_json({"id": next(_IDS), **msg})  # message ids must increase on a connection
    return await ws.receive_json()


async def test_packs_list_with_the_homes_region_and_the_disclaimer(hass_ws_client, shelf) -> None:
    res = (await ask(await hass_ws_client(), type="kiwix/packs"))["result"]
    assert res["default_region"] == "us"
    assert [p["id"] for p in res["packs"]] == ["core", "extended", "comprehensive"]
    assert {r["id"] for r in res["regions"]} == {"us", "uk", "other"}
    assert "not been reviewed or endorsed" in res["disclaimer"]


async def test_packs_file_is_read_in_a_worker_thread_and_only_once(hass_ws_client, hass, shelf, catalog) -> None:
    """Regression: reading packs.json inside the event loop made Home Assistant log a blocking-call
    warning (and ask people to file a bug). Nothing from this integration may block the loop."""
    import threading

    loop_thread = threading.current_thread()
    seen: list[threading.Thread] = []
    real = __import__("custom_components.kiwix.packs", fromlist=["load_packs"]).load_packs

    def spy():
        seen.append(threading.current_thread())
        return real()

    hass.data.pop("kiwix_packs_json", None)
    with patch("custom_components.kiwix.packs.load_packs", spy):
        ws = await hass_ws_client()
        await ask(ws, type="kiwix/packs")
        await ask(ws, type="kiwix/pack_plan", packs=["core"], region="other")
        await ask(ws, type="kiwix/packs")
    assert len(seen) == 1, "packs.json should be read once and cached"
    assert seen[0] is not loop_thread, "packs.json was read on the event loop"


async def test_plan_marks_installed_books_and_asks_for_nothing_twice(hass_ws_client, shelf, catalog) -> None:
    res = (await ask(await hass_ws_client(), type="kiwix/pack_plan", packs=["core"], region="other"))["result"]
    rows = {r["series"]: r for r in res["rows"]}
    assert rows["zimgit-water_en"]["status"] == "installed" and not rows["zimgit-water_en"]["selected"]
    assert rows["zimgit-knots_en"]["status"] == "download" and rows["zimgit-knots_en"]["url"].endswith(".zim")
    assert res["summary"]["to_download"] == 11 and res["summary"]["already_have"] == 1  # core has 12 books
    assert res["summary"]["bytes"] == 11 * 10_000_000 and res["summary"]["fits"] is True
    assert "kiwix-ha" in catalog.mock_calls[0][3]["User-Agent"]


async def test_the_catalog_is_asked_once_per_series_even_across_plans(hass_ws_client, shelf, catalog) -> None:
    ws = await hass_ws_client()
    await ask(ws, type="kiwix/pack_plan", packs=["core"], region="other")
    first = len(catalog.mock_calls)
    await ask(ws, type="kiwix/pack_plan", packs=["core", "extended"], region="other")
    asked = [c[1].query["name"] for c in catalog.mock_calls]
    assert len(asked) == len(set(asked)), "a series was fetched twice"
    assert len(catalog.mock_calls) - first < first  # the second plan reused the first one's lookups


async def test_packs_list_offers_languages_and_defaults_to_the_homes(hass, hass_ws_client, shelf) -> None:
    ws = await hass_ws_client()
    res = (await ask(ws, type="kiwix/packs"))["result"]
    assert res["default_language"] == "en"
    assert [l["id"] for l in res["languages"]][:4] == ["en", "de", "fr", "es"] and {l["code"] for l in res["languages"]} >= {"eng", "deu", "fra"}
    hass.config.language = "de"
    assert (await ask(ws, type="kiwix/packs"))["result"]["default_language"] == "de"
    hass.config.language = "ja"  # no pack language for it: English
    assert (await ask(ws, type="kiwix/packs"))["result"]["default_language"] == "en"


async def test_a_language_plans_that_languages_books_and_says_which_it_chose(hass_ws_client, shelf, catalog) -> None:
    ws = await hass_ws_client()
    res = (await ask(ws, type="kiwix/pack_plan", packs=["core"], language="de", region="uk"))["result"]
    series = {r["series"] for r in res["rows"]}
    assert res["language"] == "de" and series == {"wikipedia_de_medicine", "wikipedia_de_top", "kochwiki.org_de_all"}
    assert not any(s.startswith("zimgit") or s.endswith("_en") for s in series)  # the English books are not mixed in
    both = (await ask(ws, type="kiwix/pack_plan", packs=["core"], language="de", region="uk", also_english=True))["result"]
    both_series = {r["series"] for r in both["rows"]}
    assert series < both_series and {"zimgit-water_en", "nhs.uk_en_medicines"} <= both_series  # English plus the UK guides


async def test_pictures_swaps_in_the_picture_edition_and_falls_back_when_there_is_none(hass_ws_client, shelf, catalog) -> None:
    ws = await hass_ws_client()
    plain = (await ask(ws, type="kiwix/pack_plan", packs=["extended"], region="other"))["result"]
    pics = (await ask(ws, type="kiwix/pack_plan", packs=["extended"], region="other", pictures=True))["result"]
    editions = {r["series"]: r["file"].split("_")[-2] for r in pics["rows"] if r["file"]}
    assert editions["wikipedia_en_medicine"] == "maxi" and editions["wikipedia_en_top"] == "maxi"
    assert editions["wikibooks_en_all"] == "nopic"                       # no picture edition in the catalog: kept as it was
    titles = {r["series"]: r["title"] for r in pics["rows"]}
    assert titles["wikipedia_en_medicine"].endswith("with pictures")
    assert "with pictures" not in titles["wikibooks_en_all"] and titles["wikibooks_en_all"] == [r for r in plain["rows"] if r["series"] == "wikibooks_en_all"][0]["title"]  # fell back: the old title is true again
    water = [r for r in pics["rows"] if r["series"] == "zimgit-water_en"][0]
    assert water["file"] == "zimgit-water_en_2026-10.zim"  # a book with a single edition is untouched
    assert pics["pictures"] is True and plain["pictures"] is False
    names = {r["series"] for r in plain["rows"]}
    assert names == {r["series"] for r in pics["rows"]}, "the pictures option changes editions, never which books"
    med = lambda res: [r for r in res["rows"] if r["series"] == "wikipedia_en_medicine"]
    assert len(med(pics)) == 1, "mini and no-pictures both became the one picture edition"


async def test_the_chosen_language_and_pictures_survive_a_restart(hass, hass_ws_client, hass_storage, shelf, catalog) -> None:
    rec = Recorder()
    rec.gate = asyncio.Event()
    with patch("custom_components.kiwix.pack_manager._run_download", rec):
        await ask(await hass_ws_client(), type="kiwix/pack_start", packs=["core"], language="fr", pictures=True)
        await asyncio.sleep(0.05)
        saved = hass_storage["kiwix.pack_queue"]["data"]
        assert (saved["language"], saved["pictures"], saved["also_english"]) == ("fr", True, False)
        rec.gate.set()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert any("wikipedia_fr_medicine_maxi" in n for n in rec.names)
    assert not any("_en_" in n for n in rec.names)


async def test_region_changes_which_country_books_are_planned(hass_ws_client, shelf, catalog) -> None:
    ws = await hass_ws_client()
    us = {r["series"] for r in (await ask(ws, type="kiwix/pack_plan", packs=["extended"], region="us"))["result"]["rows"]}
    uk = {r["series"] for r in (await ask(ws, type="kiwix/pack_plan", packs=["extended"], region="uk"))["result"]["rows"]}
    assert "ready.gov_en_all" in us and "ready.gov_en_all" not in uk
    assert "beready.campaign.gov.uk_en_all" in uk and "beready.campaign.gov.uk_en_all" not in us


async def test_unreachable_catalog_is_a_readable_error(hass_ws_client, shelf, aioclient_mock) -> None:
    aioclient_mock.get(CATALOG_URL, status=503)
    msg = await ask(await hass_ws_client(), type="kiwix/pack_plan", packs=["core"])
    assert msg["success"] is False and "catalog" in msg["error"]["message"]


class Recorder:
    """Stands in for the real downloader: records the order and checks books never overlap."""

    def __init__(self) -> None:
        self.names: list[str] = []
        self.running = 0
        self.max_running = 0
        self.gate: asyncio.Event | None = None

    async def __call__(self, hass, data, url, name, folder, quiet=False):
        self.names.append(name)
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        if self.gate:
            await self.gate.wait()
        await asyncio.sleep(0)
        self.running -= 1
        data.downloads.pop(name, None)
        return not name.startswith("zimgit-post-disaster")  # one book fails


async def test_a_pack_downloads_one_book_at_a_time_and_reports_once(hass, hass_ws_client, hass_storage, shelf, catalog) -> None:
    rec = Recorder()
    events = []
    hass.bus.async_listen("kiwix_pack_finished", lambda e: events.append(dict(e.data)))
    with patch("custom_components.kiwix.pack_manager._run_download", rec), patch(
        "custom_components.kiwix.pack_manager.persistent_notification.async_create"
    ) as notify:
        res = (await ask(await hass_ws_client(), type="kiwix/pack_start", packs=["core"], region="other"))["result"]
        assert res == {"started": True, "books": 11, "bytes": 110_000_000, "region": "other", "language": "en", "pictures": False, "also_english": False}
        assert "kiwix.pack_queue" in hass_storage  # saved, so a restart can carry on
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(rec.names) == 11 and rec.max_running == 1
    assert not any(n.startswith("zimgit-water_en") for n in rec.names)  # already installed: never requested
    assert events == [{"ok": 10, "failed": ["zimgit-post-disaster_en_2026-10.zim"], "cancelled": False}]
    assert "kiwix.pack_queue" not in hass_storage
    notify.assert_called_once()  # one summary for the whole pack, not one per book
    message = notify.call_args.args[1]
    assert "10 of 11" in message and "zimgit-post-disaster" in message


async def test_a_second_pack_cannot_start_while_one_runs(hass, hass_ws_client, shelf, catalog) -> None:
    rec = Recorder()
    rec.gate = asyncio.Event()
    with patch("custom_components.kiwix.pack_manager._run_download", rec):
        ws = await hass_ws_client()
        assert (await ask(ws, type="kiwix/pack_start", packs=["core"], region="other"))["success"]
        again = await ask(ws, type="kiwix/pack_start", packs=["core"], region="other")
        assert again["success"] is False and "already running" in again["error"]["message"]
        rec.gate.set()
        await hass.async_block_till_done(wait_background_tasks=True)


async def test_not_enough_space_refuses_before_downloading_anything(hass, hass_ws_client, hass_storage, shelf, catalog) -> None:
    rec = Recorder()
    with patch("custom_components.kiwix.pack_manager._run_download", rec), patch(
        "custom_components.kiwix.pack_manager._disk_free", return_value=50_000_000
    ):
        msg = await ask(await hass_ws_client(), type="kiwix/pack_start", packs=["core"], region="other")
    assert msg["success"] is False and "Not enough free space" in msg["error"]["message"]
    assert rec.names == [] and "kiwix.pack_queue" not in hass_storage


async def test_nothing_to_do_when_everything_is_already_covered(hass, hass_ws_client, shelf, catalog) -> None:
    # a pack whose only book is already on the shelf
    only_water = {"disclaimer": "d", "regions": DEFS["regions"], "packs": [
        {"id": "water", "title": "W", "summary": "s", "includes": [], "items": [{"series": "zimgit-water_en", "title": "Water"}]}]}
    with patch("custom_components.kiwix.pack_manager.async_load_packs", return_value=only_water):
        res = (await ask(await hass_ws_client(), type="kiwix/pack_start", packs=["water"], region="other"))["result"]
    assert res["started"] is False and "already in your library" in res["reason"]


async def test_cancel_stops_the_queue_and_forgets_it(hass, hass_ws_client, hass_storage, shelf, catalog) -> None:
    rec = Recorder()
    rec.gate = asyncio.Event()  # never opened: the first book hangs until cancelled
    events = []
    hass.bus.async_listen("kiwix_pack_finished", lambda e: events.append(dict(e.data)))
    with patch("custom_components.kiwix.pack_manager._run_download", rec):
        ws = await hass_ws_client()
        await ask(ws, type="kiwix/pack_start", packs=["core"], region="other")
        await asyncio.sleep(0.05)
        assert (await ask(ws, type="kiwix/pack_cancel"))["result"] == {"cancelled": True}
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(rec.names) == 1  # nothing after the cancel
    assert events and events[0]["cancelled"] is True
    assert "kiwix.pack_queue" not in hass_storage
    assert (await ask(ws, type="kiwix/pack_cancel"))["result"] == {"cancelled": False}


async def test_a_restart_in_the_middle_resumes_the_pack(hass, hass_storage, shelf, catalog) -> None:
    hass_storage["kiwix.pack_queue"] = {"version": 1, "key": "kiwix.pack_queue", "data": {"packs": ["core"], "region": "other", "include": []}}
    rec = Recorder()
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    with patch("custom_components.kiwix.pack_manager._run_download", rec), patch("custom_components.kiwix.pack_manager.RESUME_DELAY", 0):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(rec.names) == 11 and not any(n.startswith("zimgit-water_en") for n in rec.names)  # installed ones skipped on resume
    assert "kiwix.pack_queue" not in hass_storage


async def test_shutting_down_mid_pack_keeps_the_queue(hass, hass_ws_client, hass_storage, shelf, catalog) -> None:
    rec = Recorder()
    rec.gate = asyncio.Event()
    with patch("custom_components.kiwix.pack_manager._run_download", rec):
        await ask(await hass_ws_client(), type="kiwix/pack_start", packs=["core"], region="other")
        await asyncio.sleep(0.05)
        (entry,) = hass.config_entries.async_entries(DOMAIN)
        assert await hass.config_entries.async_unload(entry.entry_id)  # what a reload or shutdown does
        await hass.async_block_till_done()
    assert "kiwix.pack_queue" in hass_storage, "an interrupted pack must resume after a restart"


# ---------- downloading from a link ----------

URL = "https://dl.example/zim/zimgit-water_en_2026-11.zim"


async def test_link_check_reports_size_space_and_that_you_already_have_the_book(hass_ws_client, shelf, aioclient_mock) -> None:
    async def serve(method, url, data):
        return AiohttpClientMockResponse("GET", url, status=206, response=b"x", headers={"Content-Range": "bytes 0-0/21000000"})

    aioclient_mock.get(URL, side_effect=serve)
    res = (await ask(await hass_ws_client(), type="kiwix/url_check", url=URL))["result"]
    assert res["file"] == "zimgit-water_en_2026-11.zim" and res["reachable"] is True
    assert res["size_bytes"] == 21_000_000 and res["fits"] is True and res["file_exists"] is False
    assert res["already_have"]["file"] == "zimgit-water_en_2024-08.zim"  # a different date of the same book
    assert "kiwix-ha" in aioclient_mock.mock_calls[0][3]["User-Agent"]


async def test_link_check_for_a_book_you_do_not_have(hass_ws_client, shelf, aioclient_mock) -> None:
    other = "https://dl.example/zim/zimgit-knots_en_2024-08.zim"
    aioclient_mock.get(other, status=200, headers={"Content-Length": "28000000"})
    res = (await ask(await hass_ws_client(), type="kiwix/url_check", url=other))["result"]
    assert res["already_have"] is None and res["size_bytes"] == 28_000_000


async def test_link_check_rejects_unsafe_links_and_survives_dead_ones(hass_ws_client, shelf, aioclient_mock) -> None:
    ws = await hass_ws_client()
    for bad in ("http://dl.example/a.zim", "https://dl.example/a.exe", "ftp://x/a.zim"):
        msg = await ask(ws, type="kiwix/url_check", url=bad)
        assert msg["success"] is False, bad
    aioclient_mock.get("https://dl.example/zim/gone_en_2026-01.zim", exc=TimeoutError())
    res = (await ask(ws, type="kiwix/url_check", url="https://dl.example/zim/gone_en_2026-01.zim"))["result"]
    assert res["reachable"] is False and res["size_bytes"] is None
    msg = await ask(ws, type="kiwix/url_check", url=URL, folder="/config")
    assert msg["success"] is False and "library folders" in msg["error"]["message"]


async def test_download_pack_action_starts_the_same_queue(hass, shelf, catalog) -> None:
    rec = Recorder()
    with patch("custom_components.kiwix.pack_manager._run_download", rec):
        res = await hass.services.async_call(DOMAIN, "download_pack", {"packs": "core", "region": "uk"}, blocking=True, return_response=True)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert res["started"] is True and res["region"] == "uk" and res["books"] == 13  # 11 left of core, plus the 2 UK books
    assert any(n.startswith("nhs.uk_en_medicines") for n in rec.names)
