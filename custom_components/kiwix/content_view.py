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

import secrets
import time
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
        if resource is None:
            return web.Response(status=404, text="Not found", headers=SECURITY_HEADERS)
        if resource.redirect_to:
            target = f"/api/kiwix/r/{token}/{quote(book, safe='')}/{quote(resource.redirect_to, safe='/')}"
            return web.Response(status=302, headers={**SECURITY_HEADERS, "Location": target})
        ctype = resource.mimetype
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        return web.Response(body=resource.content, headers={**SECURITY_HEADERS, "Content-Type": ctype})
