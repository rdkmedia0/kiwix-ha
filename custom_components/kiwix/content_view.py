"""Serve ZIM entries to the panel's reader iframe.

An iframe cannot send Home Assistant's Authorization header, so the reader URL carries a
random, short-lived token in its *path*: /api/kiwix/r/<token>/<book>/<entry path>. Relative
links, stylesheets and images inside a page then resolve under the same token with no
rewriting. Only administrators can mint a token (WebSocket kiwix/reader_session).

ZIM content is untrusted HTML. Every response carries a CSP that forbids scripts and outside
connections, and the panel embeds it in an iframe whose sandbox attribute lacks allow-scripts,
so a hostile ZIM can neither run code nor send anything out.
"""

from __future__ import annotations

import re
import secrets
import time
from html import escape
from urllib.parse import quote

from aiohttp import web
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN, READER_TOKEN_TTL

_TOKENS = f"{DOMAIN}_reader_tokens"
_MAX_TOKENS = 20

# default-src 'none' forbids scripts, plugins, frames and every network connection; only this
# server's own images, styles, fonts and media load. The panel's iframe adds the sandbox
# attribute without allow-scripts, so scripts are blocked twice over.
CSP = (
    "default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; media-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "private, max-age=3600",
}

_ANCHOR = re.compile(r"<a\b[^>]*>", re.IGNORECASE)
_EXTERNAL_HREF = re.compile(r"""\bhref\s*=\s*["']?\s*(?:https?:)?//""", re.IGNORECASE)
_HAS_TARGET = re.compile(r"\btarget\s*=", re.IGNORECASE)
_HAS_REL = re.compile(r"\brel\s*=", re.IGNORECASE)
_LOOKS_LIKE_FILE = re.compile(r"\.[A-Za-z0-9]{2,5}$")


def mint_token(hass: HomeAssistant) -> str:
    tokens: dict[str, float] = hass.data.setdefault(_TOKENS, {})
    now = time.monotonic()
    for token in [t for t, exp in tokens.items() if exp <= now]:
        del tokens[token]
    while len(tokens) >= _MAX_TOKENS:  # drop the oldest
        del tokens[min(tokens, key=tokens.get)]
    token = secrets.token_urlsafe(24)
    tokens[token] = now + READER_TOKEN_TTL
    return token


def _valid(hass: HomeAssistant, token: str) -> bool:
    expires = hass.data.get(_TOKENS, {}).get(token)
    return expires is not None and expires > time.monotonic()


def open_external_links_in_new_tab(html: bytes) -> bytes:
    """Give links that leave the book target=_blank.

    Clicked inside the frame, a link to https://en.wikipedia.org would try to load that site
    into the frame, and sites refuse to be framed, so it would look dead. The iframe sandbox
    allows popups, so a new tab opens instead. Offline that tab simply cannot connect.
    """
    try:
        text = html.decode("utf-8")
    except UnicodeDecodeError:
        return html

    def fix(match: re.Match[str]) -> str:
        tag = match.group(0)
        if not _EXTERNAL_HREF.search(tag) or _HAS_TARGET.search(tag):
            return tag
        extra = ' target="_blank"' + ("" if _HAS_REL.search(tag) else ' rel="noopener noreferrer"')
        return tag[:-1].rstrip("/") + extra + ">"

    return _ANCHOR.sub(fix, text).encode("utf-8")


_NOJS_BODY = re.compile(r"""<body\b[^>]*\bclass\s*=\s*["'][^"']*\bnojs\b""", re.IGNORECASE)
# Some pages (the front page of the Wikipedia "top" books, for one) are laid out by a script and fall back to
# two fixed-height columns with the overflow hidden, so everything past the first few tiles sits out of reach.
# Scripts are blocked here on purpose, so give such pages a plain, scrollable layout instead.
NOJS_LAYOUT_FIX = (
    "<style>body.nojs{display:block!important;height:auto!important}"
    "body.nojs #container{position:static!important;display:block!important;height:auto!important;overflow:visible!important}"
    "body.nojs #content{column-count:auto!important;height:auto!important;overflow:visible!important;display:grid!important;"
    "grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:4px;align-items:start}"
    "body.nojs #content .item{width:auto!important}</style>"
)


def make_script_free_layout_usable(html: bytes) -> bytes:
    """Add a stylesheet to pages that are meant to be arranged by a script, so none of their content is clipped."""
    try:
        text = html.decode("utf-8")
    except UnicodeDecodeError:
        return html
    if not _NOJS_BODY.search(text):
        return html
    head_end = re.search(r"</head\s*>", text, re.IGNORECASE)
    at = head_end.start() if head_end else 0
    return (text[:at] + NOJS_LAYOUT_FIX + text[at:]).encode("utf-8")


def _wants_a_page(request: web.Request, path: str) -> bool:
    """True for a link the reader followed, false for a missing image or stylesheet."""
    if request.headers.get("Sec-Fetch-Dest") in ("iframe", "document", "frame"):
        return True
    if "text/html" in request.headers.get("Accept", ""):
        return not _LOOKS_LIKE_FILE.search(path.rsplit("/", 1)[-1]) or path.endswith((".html", ".htm"))
    return False


async def _not_in_this_book(hass: HomeAssistant, prefix: str, book: str, path: str) -> web.Response:
    """A readable page for a link to something this book does not contain, with ways onward."""
    backend = hass.config_entries.async_loaded_entries(DOMAIN)[0].runtime_data.backend
    wanted = path.replace("_", " ")  # aiohttp has already percent-decoded the path
    # Search needs every word to match, so "Distal phalanges" finds nothing when the book only
    # has "Phalanges". Fall back to the longest single words.
    words = sorted({w for w in re.findall(r"\w{4,}", wanted)}, key=len, reverse=True)[:2]
    hits = []
    for query in (wanted, *words):
        hits = await backend.async_search(query, None, limit=12)
        if hits:
            break
    titles = {b.id: b.title for b in await backend.async_list_books()}
    here = [h for h in hits if h.book == book][:5]
    elsewhere = [h for h in hits if h.book != book][:5]

    def links(items) -> str:
        return "".join(
            f'<li><a href="{prefix}/{quote(h.book, safe="")}/{quote(h.path, safe="/")}">{escape(h.title)}</a>'
            + (f' <span class="b">{escape(titles.get(h.book, h.book))}</span>' if h.book != book else "")
            + "</li>"
            for h in items
        )

    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Not in this book</title><style>
body{{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:48px auto;padding:0 20px;color:#222;background:#fff}}
h1{{font-size:22px;margin:0 0 8px}} h2{{font-size:15px;margin:28px 0 6px;color:#555}} .b{{color:#777;font-size:13px}}
li{{margin:6px 0}} a{{color:#0b57d0}} p{{color:#444}}
</style></head><body>
<h1>This page isn't in this book</h1>
<p>&ldquo;<b>{escape(wanted)}</b>&rdquo; is linked from the page you were reading, but
{escape(titles.get(book, book))} doesn't include it. Smaller editions such as &ldquo;mini&rdquo; keep only part
of the original, so some links lead nowhere.</p>
{"<h2>Similar pages in this book</h2><ul>" + links(here) + "</ul>" if here else ""}
{"<h2>In your other books</h2><ul>" + links(elsewhere) + "</ul>" if elsewhere else ""}
{"" if here or elsewhere else "<p>No similar pages were found.</p>"}
</body></html>"""
    return web.Response(status=404, body=body.encode("utf-8"), headers={**SECURITY_HEADERS, "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"})


class KiwixContentView(HomeAssistantView):
    """GET /api/kiwix/r/<token>/<book>/<path>."""

    url = "/api/kiwix/r/{token}/{book}/{path:.*}"
    name = "api:kiwix:content"
    requires_auth = False  # the token in the URL is the credential

    async def get(self, request: web.Request, token: str, book: str, path: str) -> web.Response:
        hass = request.app[KEY_HASS]
        if not _valid(hass, token):
            return web.Response(status=403, text="Reader session expired. Reload the Kiwix panel.")
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            return web.Response(status=404, text="Kiwix is not set up")
        resource = await entries[0].runtime_data.backend.async_get_resource(book, path)
        prefix = f"/api/kiwix/r/{token}"
        if resource is None:
            book_ids = {b.id for b in await entries[0].runtime_data.backend.async_list_books()}
            if book in book_ids and path and _wants_a_page(request, path):
                return await _not_in_this_book(hass, prefix, book, path)
            return web.Response(status=404, text="Not found", headers=SECURITY_HEADERS)
        if resource.redirect_to:
            target = f"{prefix}/{quote(book, safe='')}/{quote(resource.redirect_to, safe='/')}"
            return web.Response(status=302, headers={**SECURITY_HEADERS, "Location": target})
        body, ctype = resource.content, resource.mimetype
        if ctype == "application/pdf":
            # A PDF opens in the browser's own viewer in a tab of its own. That viewer runs outside this site's origin, and some
            # browsers show a blank page when the strict page CSP above is sent with a PDF, so it gets the other headers only.
            headers = {k: v for k, v in SECURITY_HEADERS.items() if k != "Content-Security-Policy"}
            return web.Response(body=body, headers={**headers, "Content-Type": ctype, "Content-Disposition": "inline"})
        if ctype.startswith("text/html"):
            body = make_script_free_layout_usable(open_external_links_in_new_tab(body))
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        return web.Response(body=body, headers={**SECURITY_HEADERS, "Content-Type": ctype})
