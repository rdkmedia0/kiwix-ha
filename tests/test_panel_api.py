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


FILTER_FEED = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom" xmlns:dc="http://purl.org/dc/terms/">
<entry><title>Deutsch</title><dc:language>deu</dc:language></entry><entry><title>français</title><dc:language>fra</dc:language></entry></feed>"""
CATEGORY_FEED = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>wikipedia</title></entry><entry><title>iFixit</title></entry></feed>"""
BROWSE_FEED = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><totalResults>42</totalResults>
<entry><title>WikiMed Medizin</title><language>deu</language><name>wikipedia_de_medicine</name><flavour>nopic</flavour><category>wikipedia</category>
<tags>medical;_pictures:no</tags><articleCount>1234</articleCount><summary>s</summary><updated>2026-10-01T00:00:00Z</updated>
<link rel="http://opds-spec.org/acquisition/open-access" type="application/x-zim" href="https://dl.example/zim/wikipedia_de_medicine_nopic_2026-10.zim.meta4" length="167000000"/></entry>
<entry><title>Chemie</title><language>deu</language><name>wikipedia_de_chemistry</name><flavour>maxi</flavour><category>wikipedia</category>
<tags>_pictures:yes</tags><articleCount>9</articleCount><summary>s</summary><updated>2026-10-01T00:00:00Z</updated>
<link rel="http://opds-spec.org/acquisition/open-access" type="application/x-zim" href="https://dl.example/zim/wikipedia_de_chemistry_maxi_2026-10.zim.meta4" length="139000000"/></entry></feed>"""


async def test_browsing_by_language_and_category_needs_no_search_words(hass_ws_client, aioclient_mock, lib: Path) -> None:
    aioclient_mock.get(CATALOG_URL, text=BROWSE_FEED)
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/catalog", "language": "deu", "category": "wikipedia", "count": 2, "start": 40})
    res = (await ws.receive_json())["result"]
    query = aioclient_mock.mock_calls[0][1].query
    assert query["lang"] == "deu" and query["category"] == "wikipedia" and query["start"] == "40" and "q" not in query
    assert res["total"] == 42 and res["start"] == 40
    med, chem = res["results"]
    assert (med["language"], med["flavour"], med["category"], med["pictures"], med["articles"]) == ("deu", "nopic", "wikipedia", False, 1234)
    assert chem["pictures"] is True and chem["size_mb"] == 139


async def test_a_book_you_already_hold_in_another_date_or_edition_is_flagged(hass_ws_client, aioclient_mock, lib: Path) -> None:
    feed = BROWSE_FEED.replace("wikipedia_de_medicine_nopic_2026-10", "planets_2026-12").replace("wikipedia_de_medicine", "planets")
    aioclient_mock.get(CATALOG_URL, text=feed)
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/catalog", "query": "planets"})
    first, second = (await ws.receive_json())["result"]["results"]
    assert first["installed"] is True and first["have"] is None            # this very file is on the shelf
    assert second["installed"] is False and second["have"] is None          # a different book altogether
    # the same book, a newer date than the one on the shelf: not "installed", but you do have it
    aioclient_mock.clear_requests()
    aioclient_mock.get(CATALOG_URL, text=BROWSE_FEED.replace("wikipedia_de_medicine_nopic_2026-10", "planets_2027-01").replace("wikipedia_de_medicine", "planets"))
    await ws.send_json({"id": 2, "type": "kiwix/catalog", "query": "planets"})
    newer = (await ws.receive_json())["result"]["results"][0]
    assert newer["installed"] is False
    assert newer["have"] == {"title": "planets_2026-12 title", "file": "planets_2026-12.zim", "edition": "", "date": "2026-12"}


async def test_catalog_filter_lists_come_from_the_catalog_and_are_kept_for_an_hour(hass_ws_client, aioclient_mock, lib: Path) -> None:
    aioclient_mock.get("https://opds.library.kiwix.org/catalog/v2/languages", text=FILTER_FEED)
    aioclient_mock.get("https://opds.library.kiwix.org/catalog/v2/categories", text=CATEGORY_FEED)
    ws = await hass_ws_client()
    for n in (1, 2):
        await ws.send_json({"id": n, "type": "kiwix/catalog_filters"})
        res = (await ws.receive_json())["result"]
    assert res == {"languages": [{"id": "deu", "title": "Deutsch"}, {"id": "fra", "title": "français"}], "categories": ["wikipedia", "iFixit"]}
    assert len(aioclient_mock.mock_calls) == 2, "the lists were fetched again instead of being kept"


async def test_a_long_catalog_list_is_read_to_the_end_and_an_enormous_one_is_refused(hass_ws_client, aioclient_mock, lib: Path) -> None:
    langs = "".join(f"<entry><title>Language {i}</title><dc:language>l{i:03}</dc:language></entry>" for i in range(3000))
    big = FILTER_FEED.split("<entry>")[0] + langs + "</feed>"
    assert len(big) > 200_000  # many network chunks, not one
    aioclient_mock.get("https://opds.library.kiwix.org/catalog/v2/languages", text=big)
    aioclient_mock.get("https://opds.library.kiwix.org/catalog/v2/categories", text=CATEGORY_FEED)
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/catalog_filters"})
    assert len((await ws.receive_json())["result"]["languages"]) == 3000
    aioclient_mock.clear_requests()
    aioclient_mock.get(CATALOG_URL, text="<feed>" + "x" * 2_100_000)
    await ws.send_json({"id": 2, "type": "kiwix/catalog", "query": "x"})
    msg = await ws.receive_json()
    assert msg["success"] is False and "too large" in msg["error"]["message"]


async def test_catalog_failure_is_a_readable_error(hass_ws_client, aioclient_mock, lib: Path) -> None:
    aioclient_mock.get(CATALOG_URL, status=503)
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/catalog", "query": "x"})
    msg = await ws.receive_json()
    assert msg["success"] is False and msg["error"]["code"] == "kiwix_error"
    assert "catalog" in msg["error"]["message"]


async def test_download_validation_errors(hass_ws_client, lib: Path) -> None:
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/download", "url": "ftp://insecure.example/a.zim"})
    msg = await ws.receive_json()
    assert msg["success"] is False and "https://" in msg["error"]["message"]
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


async def test_documents_lists_pdfs(hass: HomeAssistant, hass_ws_client, tmp_path: Path) -> None:
    folder = tmp_path / "docs"
    folder.mkdir()
    _make_zim(folder, "guides", {"home": "<p>Front page</p>", "files/Water.pdf": ("application/pdf", b"%PDF-1.4 x")})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/documents", "book": "guides"})
    docs = (await ws.receive_json())["result"]["documents"]
    assert docs == [{"path": "files/Water.pdf", "title": "Water", "size": 10}]
    await ws.send_json({"id": 2, "type": "kiwix/documents", "book": "missing"})
    assert (await ws.receive_json())["result"]["documents"] == []


async def test_quick_search_and_book_limit(hass_ws_client, lib: Path) -> None:
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/search", "query": "Merc", "quick": True, "books": ["planets_2026-12"]})
    assert [h["title"] for h in (await ws.receive_json())["result"]["hits"]] == ["Mercury"]
    await ws.send_json({"id": 2, "type": "kiwix/search", "query": "Merc", "books": []})
    assert (await ws.receive_json())["result"]["hits"] == []
    await ws.send_json({"id": 3, "type": "kiwix/library"})
    assert (await ws.receive_json())["result"]["books"][0]["category"] == ""
