"""Search the Kiwix online catalog (OPDS feed)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

from aiohttp import ClientSession, ClientTimeout

from .const import USER_AGENT

CATALOG_URL = "https://opds.library.kiwix.org/catalog/v2/entries"
MAX_FEED_BYTES = 2_000_000
_ATOM = "{http://www.w3.org/2005/Atom}"
_ACQUISITION = "http://opds-spec.org/acquisition/open-access"


@dataclass(frozen=True)
class CatalogEntry:
    name: str  # series name, e.g. wikipedia_en_top (several flavours share it)
    title: str
    summary: str
    updated: str
    size_bytes: int  # approximate; the server's Content-Length is authoritative
    url: str  # direct .zim URL


def parse_feed(xml_text: str) -> list[CatalogEntry]:
    """Parse an OPDS acquisition feed. Entries without a ZIM link are skipped."""
    entries: list[CatalogEntry] = []
    root = ET.fromstring(xml_text)  # noqa: S314 - size-capped feed from the Kiwix catalog
    for entry in root.findall(f"{_ATOM}entry"):
        link = next(
            (
                lk
                for lk in entry.findall(f"{_ATOM}link")
                if lk.get("rel") == _ACQUISITION and lk.get("type") == "application/x-zim"
            ),
            None,
        )
        if link is None or not link.get("href"):
            continue
        href = link.get("href", "")
        entries.append(
            CatalogEntry(
                name=entry.findtext(f"{_ATOM}name", default=""),
                title=entry.findtext(f"{_ATOM}title", default=""),
                summary=entry.findtext(f"{_ATOM}summary", default=""),
                updated=entry.findtext(f"{_ATOM}updated", default=""),
                size_bytes=int(link.get("length") or 0),
                url=href.removesuffix(".meta4"),
            )
        )
    return entries


async def async_entries_by_name(session: ClientSession, name: str) -> list[CatalogEntry]:
    """Every edition of one series (for example wikipedia_en_medicine: mini, nopic and maxi)."""
    params = {"name": name, "count": "50"}
    async with session.get(
        CATALOG_URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=ClientTimeout(total=30)
    ) as resp:
        resp.raise_for_status()
        body = await resp.content.read(MAX_FEED_BYTES + 1)
    if len(body) > MAX_FEED_BYTES:
        raise ValueError("catalog response too large")
    return parse_feed(body.decode("utf-8", "replace"))


async def async_search_catalog(
    session: ClientSession, query: str, lang: str | None = None, count: int = 10
) -> list[CatalogEntry]:
    params = {"q": query, "count": str(count)}
    if lang:
        params["lang"] = lang
    headers = {"User-Agent": USER_AGENT}
    async with session.get(CATALOG_URL, params=params, headers=headers, timeout=ClientTimeout(total=30)) as resp:
        resp.raise_for_status()
        body = await resp.content.read(MAX_FEED_BYTES + 1)
    if len(body) > MAX_FEED_BYTES:
        raise ValueError("catalog response too large")
    return parse_feed(body.decode("utf-8", "replace"))
