"""WebSocket commands used by the panel. All of them require an administrator."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from . import manager, pack_manager, packs, pins, repos, script_mode, updates, voice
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
    for command in (
        ws_library, ws_catalog, ws_download, ws_delete, ws_search, ws_article, ws_reader_session,
        ws_packs, ws_pack_plan, ws_pack_start, ws_pack_cancel, ws_url_check, ws_updates, ws_update_book,
        ws_voice, ws_voice_install, ws_catalog_filters, ws_documents, ws_retry_download, ws_dismiss_download,
        ws_download_many, ws_stop_download, ws_catalogs, ws_catalog_add, ws_catalog_remove, ws_catalog_books,
        ws_pins, ws_pin_save, ws_pin_delete,
    ):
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
@websocket_api.websocket_command(
    # while the books are first being read: how many of those found so far the panel already has
    {vol.Required("type"): "kiwix/library", vol.Optional("loaded", default=0): vol.All(int, vol.Range(min=0))}
)
@callback
def ws_library(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Installed books, library folders with free space, and running downloads."""
    _run(hass, connection, msg, manager.snapshot(hass, msg["loaded"]))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "kiwix/catalog",
        vol.Optional("query", default=""): vol.All(str, vol.Length(max=100)),
        vol.Optional("language"): vol.All(str, vol.Length(max=10)),  # three-letter code
        vol.Optional("category"): vol.All(str, vol.Length(max=30)),
        vol.Optional("count", default=30): vol.All(int, vol.Range(min=1, max=100)),
        vol.Optional("start", default=0): vol.All(int, vol.Range(min=0, max=100_000)),
    }
)
@callback
def ws_catalog(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Browse or search the online Kiwix catalog. Words, language and category are each optional."""

    async def run() -> dict[str, Any]:
        results, total = await manager.search_catalog(
            hass, msg["query"], msg.get("language") or None, msg["count"], msg.get("category") or None, msg["start"]
        )
        books = (await manager.snapshot(hass))["books"]
        installed = {b["file"] for b in books}
        have = pack_manager.installed_identities(await manager.get_entry(hass).runtime_data.backend.async_list_books())
        for item in results:
            item["installed"] = item["file"] in installed
            series, flavour, _date = packs.parse_stem(item["file"].removesuffix(".zim"))
            # the same book already held under another date, or in a bigger edition: say so instead of offering it blindly
            same = next((i for i in have if i.series == series and packs.satisfies(i.flavour, flavour)), None)
            item["have"] = None if item["installed"] or not same else {"title": same.title, "file": same.file, "edition": same.flavour, "date": same.date[:7]}
        return {
            "results": results, "total": total, "start": msg["start"],
            "by_file": manager.file_query(msg["query"]) is not None,
            "note": manager.file_note(msg["query"], [r["file"].lower() for r in results]),
        }

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/catalog_filters"})
@callback
def ws_catalog_filters(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Every language and category the catalog knows, for the filter menus (cached for an hour)."""

    async def run() -> dict[str, Any]:
        return await manager.catalog_filters(hass)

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


_PICKED = vol.Schema(
    {
        vol.Required("url"): vol.All(str, vol.Length(max=2000)),
        vol.Optional("title"): vol.All(str, vol.Length(max=300)),
        vol.Optional("size_bytes"): vol.All(int, vol.Range(min=0)),
    }
)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "kiwix/download_many",
        vol.Required("books"): vol.All([_PICKED], vol.Length(min=1, max=pack_manager.MAX_PICKED)),
    }
)
@callback
def ws_download_many(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Download several books from the catalog, one at a time."""
    _run(hass, connection, msg, pack_manager.start_many(hass, msg["books"]))


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/pins"})
@callback
def ws_pins(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The places the person has saved."""

    async def run() -> dict[str, Any]:
        return {"pins": await pins.async_list(hass)}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "kiwix/pin_save",
        vol.Required("name"): vol.All(str, vol.Length(max=80)),
        vol.Required("lat"): vol.All(vol.Coerce(float), vol.Range(min=-90, max=90)),
        vol.Required("lon"): vol.All(vol.Coerce(float), vol.Range(min=-180, max=180)),
        vol.Optional("note", default=""): vol.All(str, vol.Length(max=500)),
        vol.Optional("pin"): str,
    }
)
@callback
def ws_pin_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Save a new pin, or change a saved one."""

    async def run() -> dict[str, Any]:
        return {"pin": await pins.async_save(hass, msg["name"], msg["lat"], msg["lon"], msg["note"], msg.get("pin"))}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/pin_delete", vol.Required("pin"): str})
@callback
def ws_pin_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Forget a saved pin."""

    async def run() -> dict[str, Any]:
        await pins.async_delete(hass, msg["pin"])
        return {}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/catalogs"})
@callback
def ws_catalogs(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The catalogs the person has added."""

    async def run() -> dict[str, Any]:
        return {"catalogs": await repos.async_list(hass)}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "kiwix/catalog_add",
        vol.Required("url"): vol.All(str, vol.Length(max=2000)),
        vol.Optional("name", default=""): vol.All(str, vol.Length(max=80)),
    }
)
@callback
def ws_catalog_add(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Check an address and remember it as a catalog."""
    _run(hass, connection, msg, repos.async_add(hass, msg["url"], msg["name"]))


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/catalog_remove", vol.Required("catalog"): str})
@callback
def ws_catalog_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Forget a catalog. Books already downloaded from it stay."""

    async def run() -> dict[str, Any]:
        await repos.async_remove(hass, msg["catalog"])
        return {}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/catalog_books", vol.Required("catalog"): str})
@callback
def ws_catalog_books(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What one added catalog offers right now."""

    async def run() -> dict[str, Any]:
        return {"books": await repos.async_books(hass, msg["catalog"])}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/download_stop", vol.Required("file"): str})
@callback
def ws_stop_download(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Stop one running download, keeping what has arrived."""

    async def run() -> dict[str, Any]:
        manager.stop_download(hass, msg["file"])
        return {}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/download_retry", vol.Required("file"): str})
@callback
def ws_retry_download(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Try a failed or interrupted download again."""

    async def run() -> dict[str, Any]:
        return manager.retry_download(hass, msg["file"])

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/download_dismiss", vol.Required("file"): str})
@callback
def ws_dismiss_download(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Remove a failed download from the queue, with its partial file."""

    async def run() -> dict[str, Any]:
        await manager.dismiss_download(hass, msg["file"])
        return {}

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
        vol.Optional("quick", default=False): bool,  # page titles only, for results while typing
        vol.Optional("books"): vol.All([str], vol.Length(max=2000)),  # only in these books
    }
)
@callback
def ws_search(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Search the installed books; best match first."""

    async def run() -> dict[str, Any]:
        backend = manager.get_entry(hass).runtime_data.backend
        hits = await backend.async_search(
            clean_query(msg["query"]), msg.get("book"), limit=msg["limit"], quick=msg["quick"], books=msg.get("books")
        )
        return {"hits": [{"book": h.book, "path": h.path, "title": h.title} for h in hits]}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/packs"})
@callback
def ws_packs(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The starter pack definitions, the regions, the disclaimer and the region for this home."""

    async def run() -> dict[str, Any]:
        definitions = await packs.async_load_packs(hass)
        return {
            "disclaimer": definitions["disclaimer"],
            "regions": [{"id": r["id"], "title": r["title"]} for r in definitions["regions"]],
            "default_region": packs.region_for_country(hass.config.country, definitions),
            "languages": [{"id": lang["id"], "title": lang["title"], "code": lang["code"]} for lang in definitions["languages"]],
            "default_language": packs.language_for(hass.config.language, definitions),
            "packs": [
                {"id": p["id"], "title": p["title"], "summary": p["summary"], "includes": p["includes"]}
                for p in definitions["packs"]
            ],
        }

    _run(hass, connection, msg, run())


_PACK_FIELDS = {
    vol.Required("packs"): vol.All([str], vol.Length(min=1, max=10)),
    vol.Optional("region"): vol.All(str, vol.Length(max=20)),
    vol.Optional("language"): vol.All(str, vol.Length(max=10)),
    vol.Optional("pictures", default=False): bool,
    vol.Optional("also_english", default=False): bool,
    vol.Optional("include", default=[]): vol.All([str], vol.Length(max=200)),
}


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/pack_plan", **_PACK_FIELDS})
@callback
def ws_pack_plan(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What would be downloaded for these packs, and which books are already covered."""

    async def run() -> dict[str, Any]:
        options, rows, summary = await pack_manager.build_plan(
            hass, msg["packs"], msg.get("region"), msg["include"], msg.get("language"), msg["pictures"], msg["also_english"]
        )
        return {**options, "rows": [r.as_dict() for r in rows], "summary": summary}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/pack_start", **_PACK_FIELDS})
@callback
def ws_pack_start(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Download the books of these packs that are not already covered, one at a time."""
    _run(
        hass, connection, msg,
        pack_manager.start_pack(
            hass, msg["packs"], msg.get("region"), msg["include"], msg.get("language"), msg["pictures"], msg["also_english"]
        ),
    )


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/voice"})
@callback
def ws_voice(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The voice blueprint languages, which are installed, and the home's own language."""
    _run(hass, connection, msg, voice.async_status(hass))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "kiwix/voice_install", vol.Required("languages"): vol.All([str], vol.Length(min=1, max=20))}
)
@callback
def ws_voice_install(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Copy the chosen blueprints into Home Assistant's blueprint folder."""
    _run(hass, connection, msg, voice.async_install(hass, msg["languages"]))


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/updates"})
@callback
def ws_updates(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """For each installed book: is there a newer version in the Kiwix catalog?"""

    async def run() -> dict[str, Any]:
        return {"books": await updates.check_updates(hass)}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/update_book", vol.Required("book"): str})
@callback
def ws_update_book(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Download the newer version of one book, then remove the old copy."""
    _run(hass, connection, msg, updates.start_update(hass, msg["book"]))


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/pack_cancel"})
@callback
def ws_pack_cancel(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Stop the pack download. Books already downloaded stay; a partly downloaded one can resume later."""

    async def run() -> dict[str, Any]:
        return {"cancelled": await pack_manager.cancel_pack(hass)}

    _run(hass, connection, msg, run())


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "kiwix/url_check", vol.Required("url"): vol.All(str, vol.Length(max=2000)), vol.Optional("folder"): str}
)
@callback
def ws_url_check(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Before downloading from a link: its size, free space, and whether the library already has the book."""
    _run(hass, connection, msg, pack_manager.url_check(hass, msg["url"], msg.get("folder")))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "kiwix/reader_session",
        # both together: a script-mode session for one book (script_mode.py)
        vol.Inclusive("book", "scripts"): str,
        vol.Inclusive("origin", "scripts"): vol.All(str, vol.Match(script_mode.ORIGIN.pattern + r"\Z")),
    }
)
@callback
def ws_reader_session(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A short-lived token for the reader iframe; see content_view.py."""
    token = mint_token(hass, msg.get("book"), msg.get("origin", ""))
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


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "kiwix/documents", vol.Required("book"): str})
@callback
def ws_documents(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The PDF files inside a book, so the reader can offer them when the book's own front page lists none."""

    async def run() -> dict[str, Any]:
        backend = manager.get_entry(hass).runtime_data.backend
        return {"documents": await backend.async_list_documents(msg["book"])}

    _run(hass, connection, msg, run())
