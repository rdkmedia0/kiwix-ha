"""Catalogs the person adds themselves: other places that publish a list of ZIM files.

Three kinds are understood: an OPDS feed (what Kiwix's own library and kiwix-serve publish), the
StreetZim map list, and a plain web folder listing with links to .zim files. They may be http or
https. Nothing here is vetted: the lists and the books belong to whoever publishes them.
"""

from __future__ import annotations

import json
import re
import uuid
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .catalog import parse_feed
from .const import DOMAIN, USER_AGENT
from .downloader import DownloadError, filename_from_url

MAX_CATALOGS = 20
MAX_BOOKS = 5000
MAX_BYTES = 20_000_000  # the whole Kiwix library's list is a few MB
OPDS_PATH = "catalog/v2/entries?count=-1"
_TAGS = re.compile(r"<[^>]*>")


def _store(hass: HomeAssistant) -> Store[dict[str, list[dict[str, str]]]]:
    return Store(hass, 1, f"{DOMAIN}.catalogs")


async def async_list(hass: HomeAssistant) -> list[dict[str, str]]:
    return (await _store(hass).async_load() or {}).get("catalogs", [])


async def async_add(hass: HomeAssistant, url: str, name: str = "") -> dict[str, Any]:
    """Look at the address, and remember it if it publishes books we can download."""
    saved = await async_list(hass)
    kind, feed_url, books = await _async_read(async_get_clientsession(hass), url.strip())
    if any(c["url"] == feed_url for c in saved):
        raise ServiceValidationError("That catalog is already added")
    if len(saved) >= MAX_CATALOGS:
        raise ServiceValidationError(f"At most {MAX_CATALOGS} catalogs: remove one first")
    item = {"id": uuid.uuid4().hex[:12], "name": name.strip() or _default_name(kind, feed_url), "url": feed_url, "type": kind}
    await _store(hass).async_save({"catalogs": [*saved, item]})
    return {"catalog": item, "books": len(books)}


async def async_remove(hass: HomeAssistant, catalog_id: str) -> None:
    await _store(hass).async_save({"catalogs": [c for c in await async_list(hass) if c["id"] != catalog_id]})


async def async_books(hass: HomeAssistant, catalog_id: str) -> list[dict[str, Any]]:
    """Read one saved catalog afresh."""
    item = next((c for c in await async_list(hass) if c["id"] == catalog_id), None)
    if item is None:
        raise ServiceValidationError("That catalog is no longer saved")
    return (await _async_read(async_get_clientsession(hass), item["url"]))[2]


def _default_name(kind: str, url: str) -> str:
    return "StreetZim maps" if kind == "streetzim" else urlparse(url).netloc


async def _async_get(session: ClientSession, url: str) -> tuple[str, str]:
    """The text at `url` and the address it really came from (after redirects)."""
    try:
        async with session.get(url, headers={"User-Agent": USER_AGENT}, timeout=ClientTimeout(total=60)) as resp:
            if resp.status != 200:
                raise ServiceValidationError(f"{url}: the server answered {resp.status}")
            body = bytearray()
            async for chunk in resp.content.iter_chunked(65536):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise ServiceValidationError("That list is too large")
            return body.decode("utf-8", "replace"), str(resp.url)
    except (ClientError, TimeoutError, ValueError) as err:
        raise ServiceValidationError(f"Could not read {url} ({err or type(err).__name__})") from err


async def _async_read(session: ClientSession, url: str) -> tuple[str, str, list[dict[str, Any]]]:
    """(kind, address, books) for whatever is published at `url`."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ServiceValidationError("Enter an address that starts with http:// or https://")
    if parsed.username or parsed.password:
        raise ServiceValidationError("Addresses with a name or password in them are not supported")
    if parsed.path.lower().endswith(".zim"):
        raise ServiceValidationError("That is a single book: use From a link")
    text, final = await _async_get(session, url)
    head = text.lstrip()[:2000]
    if head.startswith("{"):
        return "streetzim", url, _read_streetzim(text, final)
    if "<feed" in head:
        return "opds", url, _read_opds(text, final)
    books = _read_folder(text, final)
    if books:
        return "folder", url, books
    # perhaps the front page of a Kiwix server: its list lives at a fixed place under it
    feed_url = urljoin(url if url.endswith("/") else url + "/", OPDS_PATH)
    try:
        text, final = await _async_get(session, feed_url)
    except ServiceValidationError:
        text = ""
    if "<feed" in text.lstrip()[:2000]:
        return "opds", feed_url, _read_opds(text, final)
    raise ServiceValidationError(
        "No books found there. Use a Kiwix (OPDS) catalog, the StreetZim map list, or a folder page that links to .zim files."
    )


def _book(url: str, title: str = "", size: int = 0, date: str = "", summary: str = "", language: str = "") -> dict[str, Any] | None:
    """One row, or None when the link is not a .zim file we would accept."""
    try:
        file = filename_from_url(url)
    except DownloadError:
        return None
    return {
        "url": url,
        "file": file,
        "title": (title or file.removesuffix(".zim"))[:300],
        "size_bytes": max(size, 0),
        "date": date[:10],
        "summary": summary[:300],
        "language": language[:20],
    }


def _done(books: list[dict[str, Any] | None]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for book in books:
        if book:
            seen.setdefault(book["file"], book)
    if not seen:
        raise ServiceValidationError("That list offers no .zim downloads")
    return list(seen.values())[:MAX_BOOKS]


def _read_streetzim(text: str, base: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(text)
        known = str(data["format"]).startswith("streetzim-library/")
        maps = data["maps"] if known else None
    except (ValueError, KeyError, TypeError):
        maps = None
    if not isinstance(maps, list):
        raise ServiceValidationError("That is not a catalog this version understands")
    books = []
    for m in maps:
        if not isinstance(m, dict):
            continue
        link = m.get("fallback") or m.get("download")  # the fallback is the plain copy on archive.org
        if isinstance(link, str):
            size = m.get("size")
            books.append(_book(
                urljoin(base, link), str(m.get("title") or ""), size if isinstance(size, int) else 0,
                str(m.get("date") or ""), _TAGS.sub("", str(m.get("description") or "")), str(m.get("language") or ""),
            ))
    return _done(books)


def _read_opds(text: str, base: str) -> list[dict[str, Any]]:
    try:
        entries = parse_feed(text)
    except (ET.ParseError, ValueError) as err:
        raise ServiceValidationError("That catalog could not be read") from err
    if not entries and "<entry" in text:
        raise ServiceValidationError(
            "That server lists books but offers no download links. A kiwix-serve only offers them when its library file has each book's address."
        )
    return _done([
        _book(urljoin(base, e.url), e.title, e.size_bytes, e.updated, e.summary, e.language) for e in entries
    ])


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a" and (href := dict(attrs).get("href")):
            self.hrefs.append(href)


def _read_folder(text: str, base: str) -> list[dict[str, Any]]:
    """The .zim links of a folder page (nginx, Apache, python -m http.server). Sizes are not read."""
    parser = _Links()
    parser.feed(text)
    books = [_book(urljoin(base, h)) for h in parser.hrefs if h.split("?")[0].lower().endswith(".zim")]
    return _done(books) if any(books) else []
