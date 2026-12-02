"""Starter packs, and the planner that works out what actually needs downloading.

Packs overlap: the same book appears in two packs, an older or bigger edition of a book may
already be installed, and one collection can contain another (all of Wikipedia contains the
"best 50,000"). The planner compares what is wanted with what is installed and what the Kiwix
catalog offers, and gives every book a status, so nothing is downloaded twice.

This module does no I/O, so every rule can be tested directly.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

PACKS_FILE = Path(__file__).parent / "packs.json"
_PACKS_CACHE = "kiwix_packs_json"

# Editions of one series, from least to most complete. A higher edition contains a lower one:
# mini is the start of each article, nopic the full text, maxi the full text with pictures.
FLAVOUR_RANK = {"mini": 1, "nopic": 2, "maxi": 3}
FLAVOUR_LABEL = {"mini": "mini (start of each article, no pictures)", "nopic": "no pictures", "maxi": "with pictures"}

_FILE = re.compile(r"^(?P<series>.+?)(?:_(?P<flavour>mini|nopic|maxi|nodet|novid))?_(?P<date>\d{4}-\d{2}[a-z]?)$")

# Statuses, in the order the panel lists them.
DOWNLOAD, DOWNLOADING, UPGRADE, INSTALLED, COVERED, SUPERSEDED, NOT_FOUND = (
    "download", "downloading", "upgrade", "installed", "covered", "superseded", "not_found",
)


def with_pictures_title(title: str) -> str:
    """A pack's title says "no pictures" or "the start of each article"; with the picture edition it no longer does."""
    title = re.sub(r",? no pictures$", "", title)
    title = re.sub(r"the start of each (medical )?article", lambda m: f"full {m[1] or ''}articles", title)
    return f"{title}, with pictures"


def parse_stem(stem: str) -> tuple[str, str, str]:
    """(series, flavour, date) from a file name without .zim; the whole stem is the series if unparsable."""
    match = _FILE.match(stem)
    if not match:
        return stem, "", ""
    return match["series"], match["flavour"] or "", match["date"]


def satisfies(have: str, want: str) -> bool:
    """True when an installed edition `have` contains what edition `want` provides."""
    have, want = have or "", want or ""
    if not want:
        return True  # the series has no editions, or any will do
    if have in FLAVOUR_RANK and want in FLAVOUR_RANK:
        return FLAVOUR_RANK[have] >= FLAVOUR_RANK[want]
    return have == want


def _month(date: str) -> str:
    return (date or "")[:7]  # "2026-10-10" and "2026-10a" both become "2026-10": updates compare whole months


@dataclass(frozen=True)
class Wanted:
    series: str
    flavour: str
    title: str
    packs: tuple[str, ...]
    covered_by: tuple[str, ...] = ()
    # With pictures requested the edition above was swapped for the picture edition; if the catalog has
    # no such edition, this is the one to use instead (so the book is never silently dropped).
    fallback: str = ""
    plain_title: str = ""  # the title to show if that fallback is used


@dataclass(frozen=True)
class Installed:
    series: str
    flavour: str
    date: str
    title: str
    file: str


@dataclass(frozen=True)
class Offer:
    file: str
    url: str
    size_bytes: int
    date: str


@dataclass
class Row:
    series: str
    flavour: str
    title: str
    packs: tuple[str, ...]
    status: str
    reason: str
    selected: bool = False  # will be downloaded
    offer: Offer | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "series": self.series,
            "flavour": self.flavour,
            "title": self.title,
            "packs": list(self.packs),
            "status": self.status,
            "reason": self.reason,
            "selected": self.selected,
            "file": self.offer.file if self.offer else "",
            "url": self.offer.url if self.offer else "",
            "size_bytes": self.offer.size_bytes if self.offer else 0,
        }


def load_packs() -> dict[str, Any]:
    """Read packs.json. Blocking: from async code use async_load_packs."""
    return json.loads(PACKS_FILE.read_text(encoding="utf-8"))


async def async_load_packs(hass: HomeAssistant) -> dict[str, Any]:
    """packs.json, read once in a worker thread (Home Assistant forbids file reads in the event loop)."""
    cached = hass.data.get(_PACKS_CACHE)
    if cached is None:
        cached = hass.data[_PACKS_CACHE] = await hass.async_add_executor_job(load_packs)
    return cached


def region_for_country(country: str | None, definitions: dict[str, Any]) -> str:
    """The region id for an ISO country code (Home Assistant's configured country), else 'other'."""
    for region in definitions.get("regions", []):
        if country and country.upper() in region.get("countries", []):
            return region["id"]
    return "other"


def language_ids(definitions: dict[str, Any]) -> list[str]:
    return [lang["id"] for lang in definitions.get("languages", [])]


def language_for(home_language: str | None, definitions: dict[str, Any]) -> str:
    """The pack language for Home Assistant's language ("de", "pt-BR"...), English if there is none."""
    base = (home_language or "en").split("-")[0].lower()
    return base if base in language_ids(definitions) else "en"


def _items_for(pack: dict[str, Any], language: str, region: str, also_english: bool) -> list[dict[str, Any]]:
    """English books carry the region's extras; other languages have their own list of what exists."""
    items: list[dict[str, Any]] = []
    if language == "en" or also_english:
        items += [*pack["items"], *pack.get("regional", {}).get(region, [])]
    if language != "en":
        items += pack.get("localized", {}).get(language, [])
    return items


def expand(
    pack_ids: list[str],
    definitions: dict[str, Any],
    region: str = "other",
    language: str = "en",
    pictures: bool = False,
    also_english: bool = False,
) -> list[Wanted]:
    """The books of the chosen packs, including packs they include, merged by series and edition.

    `language` picks that language's books; `also_english` adds the English ones (the practical
    survival libraries exist only in English), and `region` adds country guides to those.
    `pictures` swaps the mini and no-pictures editions for the picture edition.
    """
    by_id = {p["id"]: p for p in definitions["packs"]}
    merged: dict[tuple[str, str], Wanted] = {}
    seen: set[str] = set()

    def visit(pack_id: str) -> None:
        if pack_id in seen or pack_id not in by_id:
            return
        seen.add(pack_id)
        for included in by_id[pack_id].get("includes", []):
            visit(included)
        for item in _items_for(by_id[pack_id], language, region, also_english):
            flavour, fallback, title, plain = item.get("flavour", ""), "", item["title"], ""
            if pictures and flavour in ("mini", "nopic"):
                flavour, fallback, title, plain = "maxi", flavour, with_pictures_title(title), title
            key = (item["series"], flavour)
            old = merged.get(key)
            if old and old.fallback and FLAVOUR_RANK.get(old.fallback, 0) > FLAVOUR_RANK.get(fallback, 0):
                fallback = old.fallback  # two entries became one: fall back to the bigger of the two
            merged[key] = Wanted(
                series=item["series"],
                flavour=flavour,
                title=title,
                packs=(*(old.packs if old else ()), pack_id),
                covered_by=tuple(item.get("covered_by", ())),
                fallback=fallback,
                plain_title=plain or (old.plain_title if old else ""),
            )

    for pack_id in pack_ids:
        visit(pack_id)
    return list(merged.values())


def offer_for(entries: list[Any], series: str, flavour: str) -> Offer | None:
    """The newest catalog entry for this series and edition. `entries` have .url and .size_bytes."""
    best: Offer | None = None
    for entry in entries:
        stem = entry.url.rsplit("/", 1)[-1].removesuffix(".zim")
        s, f, d = parse_stem(stem)
        if s != series or f != (flavour or ""):
            continue
        if best is None or _month(d) > _month(best.date):
            best = Offer(file=stem + ".zim", url=entry.url, size_bytes=entry.size_bytes, date=d)
    return best


def plan(
    wanted: list[Wanted],
    installed: list[Installed],
    offers: dict[tuple[str, str], Offer | None],
    downloading: set[str] | None = None,
    include: set[str] | None = None,
) -> list[Row]:
    """A status for every wanted book. `include` holds series (or series:edition) forced into the download."""
    downloading = downloading or set()
    include = include or set()
    superseded: dict[tuple[str, str], str] = {}

    # 1. Overlap inside the selection. A bigger edition of the same book replaces a smaller one,
    #    and a collection that contains a book replaces it. Repeat until stable, because a book
    #    that is itself replaced cannot replace anything.
    changed = True
    while changed:
        changed = False
        live = [w for w in wanted if (w.series, w.flavour) not in superseded]
        for w in live:
            key = (w.series, w.flavour)
            for other in live:
                if other is w or (other.series, other.flavour) in superseded:
                    continue
                same_book = other.series == w.series and other.flavour != w.flavour and satisfies(other.flavour, w.flavour)
                contains = other.series in w.covered_by and satisfies(other.flavour, w.flavour)
                if same_book or contains:
                    superseded[key] = other.title
                    changed = True
                    break

    rows: list[Row] = []
    for w in wanted:
        key = (w.series, w.flavour)
        offer = offers.get(key)
        row = Row(w.series, w.flavour, w.title, w.packs, NOT_FOUND, "", offer=offer)
        forced = w.series in include or f"{w.series}:{w.flavour}" in include

        have = [i for i in installed if i.series == w.series]
        exact = next((i for i in have if satisfies(i.flavour, w.flavour)), None)
        lower = next((i for i in have if not satisfies(i.flavour, w.flavour)), None)
        via = next((i for i in installed if i.series in w.covered_by and satisfies(i.flavour, w.flavour)), None)

        # What is already on the shelf comes first: "you have it" is more useful than
        # "another book in this selection replaces it", and it can never be downloaded again.
        if exact:
            row.status = INSTALLED
            row.reason = (
                "Already in your library"
                if exact.flavour == w.flavour or not w.flavour
                else f"You have the {FLAVOUR_LABEL.get(exact.flavour, exact.flavour)} edition, which includes this"
            )
            if offer and _month(offer.date) > _month(exact.date):
                row.reason += f" (a newer version, {_month(offer.date)}, exists)"
        elif via:
            row.status, row.reason = COVERED, f"Already included in “{via.title}”"
        elif key in superseded:
            row.status, row.reason = SUPERSEDED, f"Already part of “{superseded[key]}” in this selection"
        elif offer and offer.file in downloading:
            row.status, row.reason = DOWNLOADING, "Downloading now"
        elif lower:
            row.status = UPGRADE
            row.reason = (
                f"You have the {FLAVOUR_LABEL.get(lower.flavour, lower.flavour)} edition; "
                f"this is the {FLAVOUR_LABEL.get(w.flavour, w.flavour)} edition"
            )
        elif offer is None:
            row.status, row.reason = NOT_FOUND, "Not in the Kiwix catalog right now"
        else:
            row.status, row.reason = DOWNLOAD, ""

        if row.status == DOWNLOAD:
            row.selected = True
        elif row.status in (UPGRADE, COVERED, SUPERSEDED) and forced and offer is not None:
            row.selected = True
        rows.append(row)

    order = {s: i for i, s in enumerate((DOWNLOAD, DOWNLOADING, UPGRADE, NOT_FOUND, COVERED, SUPERSEDED, INSTALLED))}
    rows.sort(key=lambda r: order[r.status])
    return rows


def summarise(rows: list[Row]) -> dict[str, int]:
    todo = [r for r in rows if r.selected and r.offer]
    return {
        "books": len(rows),
        "to_download": len(todo),
        "bytes": sum(r.offer.size_bytes for r in todo if r.offer),
        "already_have": sum(1 for r in rows if r.status in (INSTALLED, COVERED, SUPERSEDED) and not r.selected),
    }
