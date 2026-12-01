"""WebSocket commands used by the panel. All of them require an administrator."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from . import manager
from .const import READER_TOKEN_TTL
from .content_view import KiwixContentView, mint_token
from .text import clean_query, html_to_text

MAX_ARTICLE_CHARS = 60_000
_REGISTERED = "kiwix_ws_registered"


@callback
def async_register_websocket_api(hass: HomeAssistant) -> None:
    if hass.data.get(_REGISTERED):
        return
    hass.data[_REGISTERED] = True
    for command in (ws_library, ws_catalog, ws_download, ws_delete, ws_search, ws_article, ws_reader_session):
        websocket_api.async_register_command(hass, command)
    hass.http.register_view(KiwixContentView())


def _run(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any], coro) -> None:
    """Run `coro`, answering with its result or a readable error."""

    async def go() -> None:
        try:
            connection.send_result(msg["id"], await coro)
        except HomeAssistantError as err:  # includes ServiceValidationError
            connection.send_error(msg["id"], "kiwix_error", str(err))

    hass.async_create_task(go())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/library"})
@callback
def ws_library(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Installed books, library folders with free space, and running downloads."""
    _run(hass, connection, msg, manager.snapshot(hass))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "kiwix/catalog",
        vol.Required("query"): vol.All(str, vol.Length(min=1, max=100)),
        vol.Optional("language"): vol.All(str, vol.Length(max=10)),
        vol.Optional("count", default=20): vol.All(int, vol.Range(min=1, max=50)),
    }
)
@callback
def ws_catalog(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Search the online Kiwix catalog."""

    async def run() -> dict[str, Any]:
        results = await manager.search_catalog(hass, msg["query"], msg.get("language") or None, msg["count"])
        installed = {b["file"] for b in (await manager.snapshot(hass))["books"]}
        for item in results:
            item["installed"] = item["file"] in installed
        return {"results": results}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "kiwix/download", vol.Required("url"): str, vol.Optional("folder"): str}
)
@callback
def ws_download(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Start a background download."""

    async def run() -> dict[str, Any]:
        return manager.start_download(hass, msg["url"], msg.get("folder"))

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/delete", vol.Required("book"): str})
@callback
def ws_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Delete one installed book."""

    async def run() -> dict[str, Any]:
        return {"deleted": await manager.delete_book(hass, msg["book"])}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "kiwix/search",
        vol.Required("query"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("book"): str,
        vol.Optional("limit", default=10): vol.All(int, vol.Range(min=1, max=30)),
    }
)
@callback
def ws_search(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Search the installed books; best match first."""

    async def run() -> dict[str, Any]:
        backend = manager.get_entry(hass).runtime_data.backend
        hits = await backend.async_search(clean_query(msg["query"]), msg.get("book"), limit=msg["limit"])
        return {"hits": [{"book": h.book, "path": h.path, "title": h.title} for h in hits]}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/reader_session"})
@callback
def ws_reader_session(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A short-lived token for the reader iframe; see content_view.py."""
    token = mint_token(hass)
    connection.send_result(msg["id"], {"base": f"/api/kiwix/r/{token}", "expires_in": READER_TOKEN_TTL})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "kiwix/article", vol.Required("book"): str, vol.Required("path"): str}
)
@callback
def ws_article(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One article as plain text. HTML is stripped, so nothing from a ZIM runs in the page."""

    async def run() -> dict[str, Any]:
        backend = manager.get_entry(hass).runtime_data.backend
        article = await backend.async_get_article(msg["book"], msg["path"])
        if article is None:
            raise HomeAssistantError("Article not found")
        text = html_to_text(article.html)
        return {
            "title": article.title,
            "book": article.book,
            "path": article.path,
            "text": text[:MAX_ARTICLE_CHARS],
            "truncated": len(text) > MAX_ARTICLE_CHARS,
        }

    _run(hass, connection, msg, run())
