"""Search and browse the Kiwix online catalog (OPDS feed)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

from aiohttp import ClientSession, ClientTimeout

from .const import USER_AGENT

CATALOG_ROOT = "https://opds.library.kiwix.org/catalog/v2"
CATALOG_URL = f"{CATALOG_ROOT}/entries"
MAX_FEED_BYTES = 2_000_000
_ATOM = "{http://www.w3.org/2005/Atom}"
_DC = "{http://purl.org/dc/terms/}"
_ACQUISITION = "http://opds-spec.org/acquisition/open-access"


@dataclass(frozen=True)
class CatalogEntry:
    name: str  # series name, e.g. wikipedia_en_top (several flavours share it)
    title: str
    summary: str
    updated: str
    size_bytes: int  # approximate; the server's Content-Length is authoritative
    url: str  # direct .zim URL
    language: str = ""  # three-letter code, e.g. deu
    flavour: str = ""  # mini, nopic, maxi or ""
    category: str = ""  # wikipedia, wikibooks, ifixit, ...
    tags: str = ""
    articles: int = 0

    @property
    def pictures(self) -> bool | None:
        """True or False from the catalog's _pictures:yes|no tag, None when it says nothing."""
        for tag in self.tags.split(";"):
            if tag.strip() == "_pictures:no":
                return False
            if tag.strip() == "_pictures:yes":
                return True
        return None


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
        count = entry.findtext(f"{_ATOM}articleCount", default="")
        entries.append(
            CatalogEntry(
                name=entry.findtext(f"{_ATOM}name", default=""),
                title=entry.findtext(f"{_ATOM}title", default=""),
                summary=entry.findtext(f"{_ATOM}summary", default=""),
                updated=entry.findtext(f"{_ATOM}updated", default=""),
                size_bytes=int(link.get("length") or 0),
                url=href.removesuffix(".meta4"),
                language=entry.findtext(f"{_ATOM}language", default=""),
                flavour=entry.findtext(f"{_ATOM}flavour", default=""),
                category=entry.findtext(f"{_ATOM}category", default=""),
                tags=entry.findtext(f"{_ATOM}tags", default=""),
                articles=int(count) if count.isdigit() else 0,
            )
        )
    return entries


def parse_total(xml_text: str) -> int:
    """How many books match in all (the feed itself carries one page)."""
    return int(ET.fromstring(xml_text).findtext(f"{_ATOM}totalResults", default="0") or 0)  # noqa: S314


def parse_languages(xml_text: str) -> list[dict[str, str]]:
    """[{"id": "deu", "title": "Deutsch"}, ...] from the catalog's language list."""
    out = []
    for entry in ET.fromstring(xml_text).findall(f"{_ATOM}entry"):  # noqa: S314
        code = entry.findtext(f"{_DC}language", default="")
        title = entry.findtext(f"{_ATOM}title", default="")
        if code and title:
            out.append({"id": code, "title": title})
    return out


def parse_categories(xml_text: str) -> list[str]:
    return [t for e in ET.fromstring(xml_text).findall(f"{_ATOM}entry") if (t := e.findtext(f"{_ATOM}title", default=""))]  # noqa: S314


async def _fetch(session: ClientSession, url: str, params: dict[str, str] | None = None) -> str:
    async with session.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=ClientTimeout(total=30)) as resp:
        resp.raise_for_status()
        # read() returns whatever has arrived, not the whole body, so keep reading until the end
        body = b""
        async for chunk in resp.content.iter_chunked(65536):
            body += chunk
            if len(body) > MAX_FEED_BYTES:
                raise ValueError("catalog response too large")
    return body.decode("utf-8", "replace")


async def async_entries_by_name(session: ClientSession, name: str) -> list[CatalogEntry]:
    """Every edition of one series (for example wikipedia_en_medicine: mini, nopic and maxi)."""
    return parse_feed(await _fetch(session, CATALOG_URL, {"name": name, "count": "50"}))


async def async_search_catalog(
    session: ClientSession,
    query: str = "",
    lang: str | None = None,
    count: int = 10,
    category: str | None = None,
    start: int = 0,
) -> tuple[list[CatalogEntry], int]:
    """One page of matching books and the total that match. Words, language and category are all optional."""
    params = {"count": str(count)}
    for key, value in (("q", query.strip()), ("lang", lang), ("category", category)):
        if value:
            params[key] = value
    if start:
        params["start"] = str(start)
    body = await _fetch(session, CATALOG_URL, params)
    return parse_feed(body), parse_total(body)


async def async_catalog_filters(session: ClientSession) -> dict[str, list]:
    """Every language and category the catalog knows, for the filter menus."""
    return {
        "languages": parse_languages(await _fetch(session, f"{CATALOG_ROOT}/languages")),
        "categories": parse_categories(await _fetch(session, f"{CATALOG_ROOT}/categories")),
    }
