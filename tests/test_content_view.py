"""The reader's content view: token auth, headers, redirects, binary files."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kiwix.const import CONF_SOURCES, DOMAIN

from .test_library import MERCURY, PNG, _make_zim

PAGES = {
    "Mercury": MERCURY.replace("</head>", '<link rel="stylesheet" href="./_mw_/style.css"></head>'),
    "Venus": "<p>Venus is the second planet from the Sun.</p>",
    "_mw_/style.css": ("text/css", "body { color: #123456 }"),
    "I/venus.png": ("image/png", PNG),
}


@pytest.fixture
async def book(hass: HomeAssistant, tmp_path: Path):
    folder = tmp_path / "lib"
    folder.mkdir()
    _make_zim(folder, "planets", PAGES, redirects={"Mercury Planet": "Mercury"})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _base(hass_ws_client) -> str:
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/reader_session"})
    res = (await ws.receive_json())["result"]
    assert res["base"].startswith("/api/kiwix/r/") and res["expires_in"] > 0
    return res["base"]


async def test_page_needs_no_auth_header_but_a_token(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    resp = await client.get(f"{base}/planets/Mercury")
    assert resp.status == 200
    assert resp.headers["Content-Type"] == "text/html; charset=utf-8"
    assert "smallest planet" in await resp.text()
    assert (await client.get("/api/kiwix/r/not-a-token/planets/Mercury")).status == 403


async def test_security_headers_forbid_scripts(hass_ws_client, hass_client_no_auth, book) -> None:
    client = await hass_client_no_auth()
    resp = await client.get(f"{await _base(hass_ws_client)}/planets/Mercury")
    csp = resp.headers["Content-Security-Policy"]
    # default-src 'none' with no script-src means no script can run; no connect-src means nothing leaves
    assert "default-src 'none'" in csp and "script-src" not in csp and "connect-src" not in csp
    assert "img-src 'self' data:" in csp and "frame-ancestors 'self'" in csp and "form-action 'none'" in csp
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["Referrer-Policy"] == "no-referrer"


async def test_stylesheet_and_image_are_served_with_their_types(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    css = await client.get(f"{base}/planets/_mw_/style.css")
    assert css.headers["Content-Type"] == "text/css; charset=utf-8" and "#123456" in await css.text()
    img = await client.get(f"{base}/planets/I/venus.png")
    assert img.headers["Content-Type"] == "image/png" and await img.read() == PNG


async def test_empty_path_opens_main_page(hass_ws_client, hass_client_no_auth, book) -> None:
    client = await hass_client_no_auth()
    resp = await client.get(f"{await _base(hass_ws_client)}/planets/")
    assert resp.status == 200 and "Mercury" in await resp.text()


async def test_redirect_entries_redirect_within_the_token(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    resp = await client.get(f"{base}/planets/Mercury_Planet", allow_redirects=False)
    assert resp.status == 302 and resp.headers["Location"] == f"{base}/planets/Mercury"


async def test_unknown_book_and_path_are_404(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    assert (await client.get(f"{base}/planets/Nope")).status == 404
    assert (await client.get(f"{base}/missing/Mercury")).status == 404


async def test_token_expires(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    assert (await client.get(f"{base}/planets/Venus")).status == 200
    with patch("custom_components.kiwix.content_view.time.monotonic", return_value=10**9):
        assert (await client.get(f"{base}/planets/Venus")).status == 403


async def test_only_admins_can_get_a_token(hass_ws_client, hass_read_only_access_token, book) -> None:
    ws = await hass_ws_client(access_token=hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "kiwix/reader_session"})
    assert (await ws.receive_json())["error"]["code"] == "unauthorized"


async def test_shelf_data_has_description_icon_and_main_page(hass_ws_client, book) -> None:
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/library"})
    (b,) = (await ws.receive_json())["result"]["books"]
    assert b["description"] == "d" and b["main_path"] == "Mercury"
    assert b["icon"].startswith("data:image/png;base64,")
