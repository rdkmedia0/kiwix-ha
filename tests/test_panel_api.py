"""WebSocket API, delete and sidebar panel."""

from __future__ import annotations

from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kiwix.catalog import CATALOG_URL
from custom_components.kiwix.const import CONF_SOURCES, DOMAIN

from .test_download import FEED
from .test_library import MERCURY, _make_zim


@pytest.fixture
async def lib(hass: HomeAssistant, tmp_path: Path):
    folder = tmp_path / "lib"
    folder.mkdir()
    _make_zim(folder, "planets_2026-12", {"Mercury": MERCURY, "Venus": "<p>Venus is the second planet from the Sun.</p>"})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return folder


async def test_library_snapshot(hass_ws_client, lib: Path) -> None:
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/library"})
    res = (await ws.receive_json())["result"]
    (book,) = res["books"]
    assert book["id"] == "planets_2026-12" and book["file"] == "planets_2026-12.zim" and book["size_bytes"] > 0
    assert res["sources"][0]["path"] == str(lib) and res["sources"][0]["available"] is True
    assert res["sources"][0]["free_bytes"] > 0
    assert res["downloads"] == {}


async def test_catalog_marks_installed(hass_ws_client, aioclient_mock, lib: Path) -> None:
    feed = FEED.replace("wikipedia_en_top_mini_2026-09", "planets_2026-12")
    aioclient_mock.get(CATALOG_URL, text=feed)
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/catalog", "query": "planets", "language": "eng"})
    (item,) = (await ws.receive_json())["result"]["results"]
    assert item["file"] == "planets_2026-12.zim" and item["installed"] is True
    assert item["size_mb"] == 297 and item["url"].endswith(".zim")
    assert aioclient_mock.mock_calls[0][1].query["lang"] == "eng"
    assert "kiwix-ha" in aioclient_mock.mock_calls[0][3]["User-Agent"]


async def test_catalog_failure_is_a_readable_error(hass_ws_client, aioclient_mock, lib: Path) -> None:
    aioclient_mock.get(CATALOG_URL, status=503)
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/catalog", "query": "x"})
    msg = await ws.receive_json()
    assert msg["success"] is False and msg["error"]["code"] == "kiwix_error"
    assert "catalog" in msg["error"]["message"]


async def test_download_validation_errors(hass_ws_client, lib: Path) -> None:
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/download", "url": "http://insecure.example/a.zim"})
    msg = await ws.receive_json()
    assert msg["success"] is False and "https" in msg["error"]["message"]
    await ws.send_json({"id": 2, "type": "kiwix/download", "url": "https://x.org/a.zim", "folder": "/config"})
    msg = await ws.receive_json()
    assert msg["success"] is False and "library folders" in msg["error"]["message"]


async def test_search_and_article_return_plain_text(hass_ws_client, lib: Path) -> None:
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/search", "query": "who was Mercury"})
    hits = (await ws.receive_json())["result"]["hits"]
    assert hits[0]["title"] == "Mercury"
    await ws.send_json({"id": 2, "type": "kiwix/article", "book": hits[0]["book"], "path": hits[0]["path"]})
    art = (await ws.receive_json())["result"]
    assert art["title"] == "Mercury" and "smallest planet" in art["text"]
    assert "<" not in art["text"] and "junk" not in art["text"] and art["truncated"] is False
    await ws.send_json({"id": 3, "type": "kiwix/article", "book": "planets_2026-12", "path": "Nope"})
    assert (await ws.receive_json())["success"] is False


async def test_delete_book(hass: HomeAssistant, hass_ws_client, lib: Path) -> None:
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/delete", "book": "planets_2026-12"})
    assert (await ws.receive_json())["result"]["deleted"].endswith("planets_2026-12.zim")
    assert list(lib.glob("*.zim")) == []
    await ws.send_json({"id": 2, "type": "kiwix/library"})
    assert (await ws.receive_json())["result"]["books"] == []
    await ws.send_json({"id": 3, "type": "kiwix/delete", "book": "planets_2026-12"})
    assert (await ws.receive_json())["success"] is False
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "delete", {"book": "planets_2026-12"}, blocking=True)


async def test_delete_refuses_files_outside_library(hass: HomeAssistant, lib: Path, tmp_path: Path) -> None:
    """A symlink inside the library that points elsewhere must not let us delete the target."""
    outside = tmp_path / "outside"
    outside.mkdir()
    target = _make_zim(outside, "secret", {"Mercury": MERCURY})
    (lib / "link.zim").symlink_to(target)
    await hass.services.async_call(DOMAIN, "rescan", blocking=True)
    from homeassistant.exceptions import HomeAssistantError

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "delete", {"book": "link"}, blocking=True)
    assert target.exists()


async def test_non_admin_is_rejected(hass: HomeAssistant, hass_ws_client, hass_read_only_access_token, lib: Path) -> None:
    ws = await hass_ws_client(access_token=hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "kiwix/library"})
    msg = await ws.receive_json()
    assert msg["success"] is False and msg["error"]["code"] == "unauthorized"


async def test_panel_registered_served_and_removed(hass: HomeAssistant, hass_client, lib: Path) -> None:
    panel = hass.data["frontend_panels"]["kiwix"]
    assert panel.require_admin is True and panel.sidebar_title == "Kiwix"
    client = await hass_client()
    resp = await client.get("/kiwix_static/kiwix-panel.js")
    assert resp.status == 200
    assert "customElements.define(\"kiwix-panel\"" in await resp.text()
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert "kiwix" not in hass.data["frontend_panels"]
