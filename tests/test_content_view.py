"""The reader's content view: token auth, headers, redirects, binary files."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
import yarl
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kiwix.const import CONF_SOURCES, DOMAIN

from .test_library import MERCURY, PNG, _make_zim

LINKS = (
    '<html><body><p><a href="Venus">inside</a> <a href="https://en.wikipedia.org/wiki/Mars">outside</a> '
    '<a href="//example.org/x">protocol-relative</a> <a HREF=\'http://example.org/q\' rel="nofollow">has rel</a> '
    '<a href="https://example.org/keep" target="_self">keeps target</a> <a href="#note">anchor</a></p></body></html>'
)
PAGES = {
    "Mercury": MERCURY.replace("</head>", '<link rel="stylesheet" href="./_mw_/style.css"></head>'),
    "Venus": "<p>Venus is the second planet from the Sun.</p>",
    "Links": LINKS,
    "BOx_(drug)": "<p>BOx is a family of compounds with a long and complicated history.</p>",
    "_mw_/style.css": ("text/css", "body { color: #123456 }"),
    "I/venus.png": ("image/png", PNG),
    "files/Guide.pdf": ("application/pdf", b"%PDF-1.4 test"),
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


async def test_main_page_in_a_subfolder_keeps_its_relative_links_working(
    hass: HomeAssistant, hass_ws_client, hass_client_no_auth, tmp_path: Path
) -> None:
    """Regression: WikiMed's main page is Wikipedia:WikiProject_Medicine/..., and links like
    ../Wikipedia%3ABooks/Cancer_care climbed out of the book because the page was served at the
    book's root address instead of its own."""
    folder = tmp_path / "med"
    folder.mkdir()
    _make_zim(
        folder,
        "med",
        {
            "Wikipedia:WikiProject_Medicine/Home": '<html><body><a href="../Wikipedia%3ABooks/Cancer_care">Cancer care</a></body></html>',
            "Wikipedia:Books/Cancer_care": "<p>Cancer care is the treatment of cancer.</p>",
        },
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    root = await client.get(f"{base}/med/", allow_redirects=False)
    assert root.status == 302 and root.headers["Location"] == f"{base}/med/Wikipedia%3AWikiProject_Medicine/Home"
    home = await client.get(f"{base}/med/")  # what the iframe does: follow the redirect
    assert home.status == 200 and home.url.path.endswith("/med/Wikipedia:WikiProject_Medicine/Home")
    link = home.url.join(yarl.URL("../Wikipedia%3ABooks/Cancer_care", encoded=True))  # as a browser resolves it
    assert link.raw_path == f"{base}/med/Wikipedia%3ABooks/Cancer_care"  # still inside the book, not above it
    followed = await client.get(link.raw_path)
    assert followed.status == 200 and "treatment of cancer" in await followed.text()


async def test_redirect_entries_redirect_within_the_token(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    resp = await client.get(f"{base}/planets/Mercury_Planet", allow_redirects=False)
    assert resp.status == 302 and resp.headers["Location"] == f"{base}/planets/Mercury"


async def test_links_that_leave_the_book_open_in_a_new_tab(hass_ws_client, hass_client_no_auth, book) -> None:
    client = await hass_client_no_auth()
    html = await (await client.get(f"{await _base(hass_ws_client)}/planets/Links")).text()
    assert '<a href="Venus">' in html and '<a href="#note">' in html  # in-book links are untouched
    assert '<a href="https://en.wikipedia.org/wiki/Mars" target="_blank" rel="noopener noreferrer">' in html
    assert '<a href="//example.org/x" target="_blank" rel="noopener noreferrer">' in html
    assert 'rel="nofollow" target="_blank">' in html and "noopener" not in html.split("has rel")[0].split("<a HREF")[-1]
    assert '<a href="https://example.org/keep" target="_self">' in html  # an explicit target is respected


async def test_missing_page_gets_a_readable_page_with_suggestions(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    resp = await client.get(f"{base}/planets/Venus_flytrap", headers={"Accept": "text/html"})
    html = await resp.text()
    assert resp.status == 404 and resp.headers["Content-Type"] == "text/html; charset=utf-8"
    assert "isn't in this book" in html and "Venus flytrap" in html
    assert f'href="{base}/planets/Venus"' in html  # a way onward
    assert "default-src 'none'" in resp.headers["Content-Security-Policy"]


async def test_missing_page_title_is_escaped(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    # (a path containing <script> is rejected earlier still, by Home Assistant's own request filter)
    resp = await client.get(f"{base}/planets/%22%3E%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E", headers={"Accept": "text/html"})
    html = await resp.text()
    assert resp.status == 404 and "<img src=x" not in html and "&lt;img src=x" in html and '"><img' not in html


async def test_missing_image_is_a_plain_404(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    for headers in ({}, {"Accept": "image/avif,image/webp,*/*"}, {"Accept": "text/html"}):
        resp = await client.get(f"{base}/planets/I/missing.png", headers=headers)
        assert resp.status == 404 and await resp.text() == "Not found"


async def test_links_that_differ_only_in_case_still_open(hass_ws_client, hass_client_no_auth, book) -> None:
    base = await _base(hass_ws_client)
    client = await hass_client_no_auth()
    for wrong in ("BOX_(drug)", "BOX_%28drug%29", "box_(drug)", "Box_(drug)"):
        resp = await client.get(f"{base}/planets/{wrong}", allow_redirects=False)
        assert resp.status == 302, wrong
        assert resp.headers["Location"] == f"{base}/planets/BOx_%28drug%29", wrong
    assert (await client.get(f"{base}/planets/BOx_%28drug%29")).status == 200  # the exact spelling needs no redirect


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


GALLERY = (
    '<html><head><title>Home</title></head><body class="page-list-home mw-body-content nojs"><div id="container">'
    '<div id="content"><a class="item" href="Venus"><figure><img loading="lazy" src="x.png"></figure></a></div></div></body></html>'
)


def test_a_page_meant_to_be_laid_out_by_a_script_gets_a_layout_that_shows_everything() -> None:
    from custom_components.kiwix.content_view import NOJS_LAYOUT_FIX, make_script_free_layout_usable

    fixed = make_script_free_layout_usable(GALLERY.encode()).decode()
    assert NOJS_LAYOUT_FIX in fixed and fixed.index(NOJS_LAYOUT_FIX) < fixed.index("</head>")
    assert "overflow:visible" in NOJS_LAYOUT_FIX and "column-count:auto" in NOJS_LAYOUT_FIX


@pytest.mark.parametrize("page", ["<html><body><p>plain</p></body></html>", '<html><head></head><body class="nojsx">a</body></html>', "<p>fragment</p>"])
def test_ordinary_pages_are_left_alone(page: str) -> None:
    from custom_components.kiwix.content_view import make_script_free_layout_usable

    assert make_script_free_layout_usable(page.encode()) == page.encode()
    assert make_script_free_layout_usable(b"\xff\xfe binary") == b"\xff\xfe binary"


async def test_pdf_is_served_inline_without_the_page_csp(hass_ws_client, hass_client_no_auth, book) -> None:
    """A PDF opens in the browser's own viewer; a strict page CSP can leave that viewer blank."""
    client = await hass_client_no_auth()
    resp = await client.get(f"{await _base(hass_ws_client)}/planets/files/Guide.pdf")
    assert resp.status == 200 and await resp.read() == b"%PDF-1.4 test"
    assert resp.headers["Content-Type"] == "application/pdf" and resp.headers["Content-Disposition"] == "inline"
    assert "Content-Security-Policy" not in resp.headers and resp.headers["X-Content-Type-Options"] == "nosniff"
