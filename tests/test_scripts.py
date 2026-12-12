"""Script mode: a book's scripts run only in a session made for that book, and walled off."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.kiwix import script_mode

from .test_content_view import _base, book  # noqa: F401 - fixture

ORIGIN = "http://homeassistant.local:8123"


async def _script_base(ws, book_id: str) -> str:
    await ws.send_json_auto_id({"type": "kiwix/reader_session", "book": book_id, "origin": ORIGIN})
    return (await ws.receive_json())["result"]["base"]


async def _book_id(ws) -> str:
    await ws.send_json_auto_id({"type": "kiwix/library"})
    return (await ws.receive_json())["result"]["books"][0]["id"]


async def test_script_pages_are_walled_off(hass_ws_client, hass_client_no_auth, book) -> None:  # noqa: F811
    ws = await hass_ws_client()
    book_id = await _book_id(ws)
    base = await _script_base(ws, book_id)
    client = await hass_client_no_auth()
    resp = await client.get(f"{base}/{book_id}/")
    assert resp.status == 200
    csp = resp.headers["Content-Security-Policy"]
    token = base.rsplit("/", 1)[-1]
    assert "sandbox allow-scripts allow-forms" in csp
    assert "allow-same-origin" not in csp and "allow-popups" not in csp and "'self'" not in csp
    # loading is limited to this token's own address
    assert f"connect-src http://homeassistant.local:8123/api/kiwix/r/{token}/ data: blob:;" in csp
    assert f"frame-ancestors {ORIGIN};" in csp
    assert "kiwix:1" not in await resp.text() and "m.kiwix=1" in await resp.text()


async def test_a_script_session_serves_only_its_book(hass_ws_client, hass_client_no_auth, book) -> None:  # noqa: F811
    ws = await hass_ws_client()
    book_id = await _book_id(ws)
    base = await _script_base(ws, "some_other_book")
    client = await hass_client_no_auth()
    assert (await client.get(f"{base}/{book_id}/")).status == 403


async def test_the_ordinary_reader_still_forbids_scripts(hass_ws_client, hass_client_no_auth, book) -> None:  # noqa: F811
    ws = await hass_ws_client()
    book_id = await _book_id(ws)
    await ws.send_json_auto_id({"type": "kiwix/reader_session"})
    base = (await ws.receive_json())["result"]["base"]
    resp = await (await hass_client_no_auth()).get(f"{base}/{book_id}/")
    assert "script-src" not in resp.headers["Content-Security-Policy"]
    assert "m.kiwix=1" not in await resp.text()


@pytest.mark.parametrize(
    "origin", ["http://ha.local; script-src *", "http://ha.local/path", "file://x", "ha.local", "http://ha.local\n"]
)
async def test_an_odd_origin_cannot_get_into_the_policy(hass_ws_client, book, origin) -> None:  # noqa: F811
    ws = await hass_ws_client()
    await ws.send_json_auto_id({"type": "kiwix/reader_session", "book": "x", "origin": origin})
    assert not (await ws.receive_json())["success"]


def test_the_bridge_goes_first_and_keeps_the_page() -> None:
    page = script_mode.add_bridge(b"<!DOCTYPE html><html><head lang='en'><script src='a.js'></script></head></html>")
    assert page.index(b"m.kiwix=1") < page.index(b"a.js")
    assert b"delete Navigator.prototype.serviceWorker" in page
    assert page.startswith(b"<!DOCTYPE html><html><head lang='en'><script>")
    assert script_mode.add_bridge(b"<p>\xff</p>").endswith(b"<p>\xff</p>")


@pytest.mark.parametrize("origin", ["https://ha.example:8123", "https://ha.example", "http://192.168.1.10:8123"])
def test_the_policy_names_the_panels_own_scheme(origin: str) -> None:
    # An http:// source did not cover https in a real browser: every script and style of the book was blocked.
    csp = script_mode.headers(origin, "tok")["Content-Security-Policy"]
    for directive in ("script-src", "style-src", "img-src", "font-src", "media-src", "connect-src", "worker-src", "frame-src", "form-action"):
        assert f"{directive} {origin}/api/kiwix/r/tok/" in csp


def test_the_map_touches_follow_the_bridge() -> None:
    page = script_mode.add_bridge(b"<head><script src='a.js'></script></head>")
    assert page.index(b"m.kiwix=1") < page.index(b"placeSearchPin") < page.index(b"a.js")
