"""Catalogs the person adds: OPDS, the StreetZim list and plain web folders, over http or https."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.kiwix import manager
from custom_components.kiwix.downloader import DownloadError, filename_from_url

from .test_panel_api import lib  # noqa: F401 - fixture

FOLDER = '<html><a href="../">..</a><a href="moons_2026-12.zim">moons</a><a href="notes.txt">n</a><a href="moons_2026-12.zim">again</a></html>'
STREET = {
    "format": "streetzim-library/1",
    "maps": [
        {"title": "Athens", "file": "a.zim", "size": 123, "date": "2026-11-09", "language": "en", "description": "A <b>city</b>",
         "download": "https://proxy.example.org/x/osm-athens-2026-11-09.v1.zim", "fallback": "https://archive.org/download/a/osm-athens-2026-11-09.zim"},
        {"title": "No link"},
    ],
}
LINK = '<link rel="http://opds-spec.org/acquisition/open-access" type="application/x-zim" href="/dl/bees_2026-12.zim" length="500"/>'


def _feed(link: str) -> str:
    return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Bees</title>{link}</entry></feed>'


async def _ask(ws, **msg) -> dict:
    await ws.send_json_auto_id(msg)
    return await ws.receive_json()


async def _add(ws, url: str) -> dict:
    return await _ask(ws, type="kiwix/catalog_add", url=url)


async def _books(ws, added: dict) -> list[dict]:
    return (await _ask(ws, type="kiwix/catalog_books", catalog=added["result"]["catalog"]["id"]))["result"]["books"]


async def test_a_web_folder_over_http(hass, hass_ws_client, hass_storage, lib, aioclient_mock) -> None:  # noqa: F811
    aioclient_mock.get("http://nas.example:8000/zim/", text=FOLDER)
    ws = await hass_ws_client()
    added = await _add(ws, "http://nas.example:8000/zim/")
    assert added["result"]["catalog"]["type"] == "folder" and added["result"]["books"] == 1
    assert [b["url"] for b in await _books(ws, added)] == ["http://nas.example:8000/zim/moons_2026-12.zim"]
    assert (await _add(ws, "http://nas.example:8000/zim/"))["success"] is False  # already there
    assert (await _ask(ws, type="kiwix/catalog_remove", catalog=added["result"]["catalog"]["id"]))["success"]
    assert (await _ask(ws, type="kiwix/catalogs"))["result"] == {"catalogs": []}


async def test_the_streetzim_list_uses_the_plain_copy(hass, hass_ws_client, lib, aioclient_mock) -> None:  # noqa: F811
    aioclient_mock.get("https://maps.example/library/catalog.json", text=json.dumps(STREET))
    ws = await hass_ws_client()
    added = await _add(ws, "https://maps.example/library/catalog.json")
    assert added["result"]["catalog"]["name"] == "StreetZim maps"
    [book] = await _books(ws, added)
    assert book["url"] == "https://archive.org/download/a/osm-athens-2026-11-09.zim"
    assert book["size_bytes"] == 123 and book["summary"] == "A city"


async def test_a_server_front_page_leads_to_its_opds_list(hass, hass_ws_client, lib, aioclient_mock) -> None:  # noqa: F811
    aioclient_mock.get("http://kiwix.example:8080", text="<html>Welcome</html>")
    aioclient_mock.get("http://kiwix.example:8080/catalog/v2/entries?count=-1", text=_feed(LINK))
    ws = await hass_ws_client()
    added = await _add(ws, "http://kiwix.example:8080")
    assert added["result"]["catalog"]["type"] == "opds"
    assert [(b["url"], b["size_bytes"]) for b in await _books(ws, added)] == [("http://kiwix.example:8080/dl/bees_2026-12.zim", 500)]


@pytest.mark.parametrize(
    ("url", "body", "why"),
    [
        ("ftp://x.example/", "", "http://"),
        ("http://user:pw@x.example/", "", "password"),
        ("http://x.example/a.zim", "", "From a link"),
        ("http://x.example/list", _feed(""), "no download links"),
        ("http://x.example/list", '{"format": "other/1", "maps": []}', "understands"),
    ],
)
async def test_what_is_refused(hass, hass_ws_client, lib, aioclient_mock, url, body, why) -> None:  # noqa: F811
    if body:
        aioclient_mock.get(url, text=body)
    res = await _add(await hass_ws_client(), url)
    assert res["success"] is False and why in res["error"]["message"]


def test_links_may_be_http_or_https_only() -> None:
    assert filename_from_url("http://nas.local/zim/a_2026-01.zim") == "a_2026-01.zim"
    for bad in ("ftp://x/a.zim", "file:///share/a.zim", "/share/a.zim"):
        with pytest.raises(DownloadError):
            filename_from_url(bad)
