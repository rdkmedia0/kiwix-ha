"""Tests for the blocking ZIM library and text helpers (no Home Assistant needed)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from libzim.writer import Creator, Hint, Item, StringProvider

sys.path.insert(0, str(Path(__file__).parent.parent / "custom_components" / "kiwix"))
from library import ZimLibrary  # noqa: E402
from text import html_to_text, opening_sentences  # noqa: E402


class _Page(Item):
    def __init__(self, path: str, title: str, html: str) -> None:
        super().__init__()
        self._p, self._t, self._h = path, title, html

    def get_path(self) -> str:
        return self._p

    def get_title(self) -> str:
        return self._t

    def get_mimetype(self) -> str:
        return "text/html"

    def get_contentprovider(self) -> StringProvider:
        return StringProvider(self._h)

    def get_hints(self) -> dict:
        return {Hint.FRONT_ARTICLE: True}


MERCURY = (
    "<html><head><style>x{}</style></head><body><h1>Mercury</h1>"
    "<p>Mercury is the smallest planet in the Solar System. It is closest to the Sun. "
    "It orbits every 88 days.<sup>[1]</sup></p><table><tr><td>junk</td></tr></table></body></html>"
)


def _make_zim(folder: Path, name: str, pages: dict[str, str]) -> Path:
    path = folder / f"{name}.zim"
    with Creator(str(path)).config_indexing(True, "eng") as c:
        c.set_mainpath(next(iter(pages)))
        for key, html in pages.items():
            c.add_item(_Page(key, key, html))
        for k, v in (("Title", f"{name} title"), ("Language", "eng"), ("Creator", "t"),
                     ("Publisher", "t"), ("Description", "d"), ("Name", name), ("Date", "2026-12-01")):
            c.add_metadata(k, v)
    return path


@pytest.fixture
def library(tmp_path: Path) -> ZimLibrary:
    _make_zim(tmp_path, "planets", {"Mercury": MERCURY, "Venus": "<p>Venus is the second planet from the Sun.</p>"})
    (tmp_path / "broken.zim").write_bytes(b"not a zim")
    lib = ZimLibrary([str(tmp_path), str(tmp_path / "missing")])
    lib.rescan()
    return lib


def test_rescan_skips_broken_and_missing(library: ZimLibrary) -> None:
    books = library.books()
    assert [b.id for b in books] == ["planets"]
    assert books[0].title == "planets title"
    assert books[0].language == "eng"


def test_search_and_read(library: ZimLibrary) -> None:
    hits = library.search("smallest planet")
    assert hits and hits[0].path == "Mercury" and hits[0].book == "planets"
    article = library.get_article("planets", "Mercury")
    assert article is not None and "smallest planet" in article.html
    assert library.get_article("planets", "Nope") is None
    assert library.get_article("nobook", "Mercury") is None


def test_html_to_text_strips_noise(library: ZimLibrary) -> None:
    article = library.get_article("planets", "Mercury")
    text = html_to_text(article.html)
    assert "junk" not in text and "x{}" not in text and "<" not in text
    assert text.splitlines()[0] == "Mercury"


def test_opening_sentences(library: ZimLibrary) -> None:
    text = html_to_text(library.get_article("planets", "Mercury").html)
    assert opening_sentences(text, 2) == (
        "Mercury is the smallest planet in the Solar System. It is closest to the Sun."
    )
