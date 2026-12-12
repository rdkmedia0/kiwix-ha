"""Tests for the blocking ZIM library and text helpers (no Home Assistant needed)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from libzim.writer import Creator, Hint, Item, StringProvider

sys.path.insert(0, str(Path(__file__).parent.parent / "custom_components" / "kiwix"))
from library import ZimLibrary  # noqa: E402
from text import clean_query, html_to_text, opening_sentences, speakable, speakable_title  # noqa: E402


class _Page(Item):
    def __init__(self, path: str, title: str, body: str | bytes, mimetype: str = "text/html") -> None:
        super().__init__()
        self._p, self._t, self._b, self._m = path, title, body, mimetype

    def get_path(self) -> str:
        return self._p

    def get_title(self) -> str:
        return self._t

    def get_mimetype(self) -> str:
        return self._m

    def get_contentprovider(self):
        return StringProvider(self._b)  # libzim 4 accepts bytes too

    def get_hints(self) -> dict:
        return {Hint.FRONT_ARTICLE: self._m == "text/html"}


MERCURY = (
    "<html><head><style>x{}</style></head><body><h1>Mercury</h1>"
    "<p>Mercury is the smallest planet in the Solar System. It is closest to the Sun. "
    "It orbits every 88 days.<sup>[1]</sup></p><table><tr><td>junk</td></tr></table></body></html>"
)


PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8ffff3f0005fe02fea7d6aa700000000049454e44ae426082")


def _make_zim(folder: Path, name: str, pages: dict, redirects: dict[str, str] | None = None, meta: dict[str, str] | None = None) -> Path:
    """Build a ZIM. A page value is HTML text or a (mimetype, content) tuple; the first page is the
    main page. `redirects` maps an alternative title to the target page path."""
    path = folder / f"{name}.zim"
    with Creator(str(path)).config_indexing(True, "eng") as c:
        c.set_mainpath(next(iter(pages)))
        c.add_illustration(PNG, 48)  # libzim 4: content first, then size
        for key, value in pages.items():
            mime, body = value if isinstance(value, tuple) else ("text/html", value)
            # as in real ZIMs: the path uses underscores, the title uses spaces
            c.add_item(_Page(key, key.replace("_", " ") if mime == "text/html" else key, body, mime))
        for title, target in (redirects or {}).items():
            c.add_redirection(title.replace(" ", "_"), title, target, {Hint.FRONT_ARTICLE: True})
        fields = {"Title": f"{name} title", "Language": "eng", "Creator": "t", "Publisher": "t",
                  "Description": "d", "Name": name, "Date": "2026-12-01", **(meta or {})}
        for k, v in fields.items():
            if v:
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


@pytest.mark.parametrize(
    ("spoken", "topic"),
    [
        ("who was Napoleon", "Napoleon"),
        ("What is the Moon?", "Moon"),
        ("what's photosynthesis", "photosynthesis"),
        ("tell me about Paris", "Paris"),
        ("look up Mercury", "Mercury"),
        ("Please define entropy.", "entropy"),
        ("Mercury", "Mercury"),
        ("who", "who"),  # nothing left after stripping: keep the original
        ("whatever", "whatever"),  # only whole words are stripped
    ],
)
def test_clean_query(spoken: str, topic: str) -> None:
    assert clean_query(spoken) == topic


def test_title_match_outranks_articles_that_merely_mention_it(tmp_path: Path) -> None:
    """Regression: full text alone put 'Bonapartism' above 'Napoleon' on the real mini ZIM."""
    mentions = "<p>" + "Napoleon Bonaparte influenced this ideology. " * 40 + "</p>"
    _make_zim(
        tmp_path,
        "history",
        {
            "Bonapartism": mentions,
            "Napoleon": "<p>Napoleon Bonaparte was a French emperor.</p>",
            "Napoleon_III": "<p>Napoleon III was his nephew.</p>",
        },
        redirects={"Napoleon Bonaparte": "Napoleon"},  # as in the real Wikipedia ZIMs
    )
    lib = ZimLibrary([str(tmp_path)])
    lib.rescan()
    titles = [h.title for h in lib.search("Napoleon Bonaparte", limit=3)]
    assert titles[0] == "Napoleon"
    assert "Bonapartism" in titles  # still offered as an alternative
    assert len(titles) == len(set(titles))  # no duplicates across title and full-text matches


def test_across_books_an_exact_title_beats_whichever_book_comes_first(tmp_path: Path) -> None:
    """Seen in a real Home Assistant: with a medical book and Wikipedia installed, "look up Napoleon" read
    out "Napoleon hat sign" (a spine X-ray sign), because the medical book's best guess was ranked first."""
    _make_zim(tmp_path, "a_medical", {"Napoleon_hat_sign": "<p>The Napoleon hat sign is a radiologic sign of the spine.</p>"})
    _make_zim(tmp_path, "b_general", {"Napoleon": "<p>Napoleon Bonaparte was a French emperor.</p>"})
    lib = ZimLibrary([str(tmp_path)])
    lib.rescan()
    hits = lib.search("Napoleon", limit=5)
    assert [(h.book, h.title) for h in hits][:2] == [("b_general", "Napoleon"), ("a_medical", "Napoleon hat sign")]


def test_titles_are_ranked_by_how_close_they_are_to_the_request(tmp_path: Path) -> None:
    _make_zim(
        tmp_path,
        "planets",
        {
            "Mercury_Seven": "<p>The Mercury Seven were astronauts.</p>",
            "Amalgam": "<p>An alloy that contains mercury, used for fillings.</p>",
            "Mercury_(planet)": "<p>Mercury is the smallest planet.</p>",
            "Mercury": "<p>Mercury may refer to a planet, an element or a god.</p>",
        },
    )
    lib = ZimLibrary([str(tmp_path)])
    lib.rescan()
    titles = [h.title for h in lib.search("mercury", limit=5)]
    assert titles[0] == "Mercury"                                   # the title itself
    assert titles.index("Mercury (planet)") < titles.index("Mercury Seven")  # "query (qualifier)" before "query ..."
    assert titles.index("Mercury Seven") < titles.index("Amalgam")  # a title that starts with it, before one that does not


@pytest.mark.parametrize(
    ("title", "spoken"),
    [("Mercury (planet)", "Mercury, planet"), ("Amalgam (dentistry)", "Amalgam, dentistry"), ("Napoleon", "Napoleon"), ("(odd)", "(odd)"), ("A (b) (c)", "A (b), c")],
)
def test_titles_are_read_without_brackets(title: str, spoken: str) -> None:
    assert speakable_title(title) == spoken


def test_exact_title_is_case_insensitive_on_first_letter(tmp_path: Path) -> None:
    _make_zim(tmp_path, "b", {"Moon": "<p>The Moon orbits the Earth every 27 days.</p>", "Full_moon": "<p>moon moon moon moon.</p>"})
    lib = ZimLibrary([str(tmp_path)])
    lib.rescan()
    assert lib.search("moon")[0].title == "Moon"


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        (
            "Napoleon Bonaparte (born Napoleone di Buonaparte; 15 August 1769 – 5 May 1821), later known as Napoleon I, was an emperor.",
            "Napoleon Bonaparte, later known as Napoleon I, was an emperor.",
        ),
        ("Aspirin (/ˈæsp(ə)rɪn/) is a drug.[1] It reduces fever.[2][3]", "Aspirin is a drug. It reduces fever."),
        ("Mercury (planet (see also Venus)) is small.", "Mercury is small."),
        ("No brackets here, so nothing changes.", "No brackets here, so nothing changes."),
    ],
)
def test_speakable_drops_brackets_dates_and_footnotes(written: str, spoken: str) -> None:
    assert speakable(written) == spoken


def test_opening_sentences_skip_hatnotes() -> None:
    html = (
        "<div><p>This article is about Earth's natural satellite. For other uses, see Moon (disambiguation).</p></div>"
        "<div><p>Not to be confused with Mon or the Moan of the wind over water.</p></div>"
        "<p>The Moon is Earth's only natural satellite. It orbits at an average distance of 384,400 km.</p>"
    )
    assert opening_sentences(html_to_text(html), 1) == "The Moon is Earth's only natural satellite."


def test_opening_sentences(library: ZimLibrary) -> None:
    text = html_to_text(library.get_article("planets", "Mercury").html)
    assert opening_sentences(text, 2) == (
        "Mercury is the smallest planet in the Solar System. It is closest to the Sun."
    )


def test_documents_lists_pdfs_and_skips_other_files(tmp_path: Path) -> None:
    _make_zim(
        tmp_path,
        "guides",
        {
            "home": "<p>Built by scripts, so no links here.</p>",
            "files/Water_(2).pdf": ("application/pdf", b"%PDF-1.4 two"),
            "files/Water_(1).pdf": ("application/pdf", b"%PDF-1.4 one"),
            "style.css": ("text/css", b"p{}"),
        },
    )
    lib = ZimLibrary([str(tmp_path)])
    lib.rescan()
    docs = lib.documents("guides")
    assert [d["title"] for d in docs] == ["Water_(1)", "Water_(2)"]  # sorted, extension removed
    assert docs[0]["path"] == "files/Water_(1).pdf" and docs[0]["size"] == len(b"%PDF-1.4 one")
    assert lib.documents("nope") == []


def test_documents_skips_huge_books(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import library

    _make_zim(tmp_path, "big", {"home": "<p>x</p>", "a.pdf": ("application/pdf", b"%PDF")})
    lib = ZimLibrary([str(tmp_path)])
    lib.rescan()
    monkeypatch.setattr(library, "MAX_SCAN_ENTRIES", 1)
    assert lib.documents("big") == []


def test_is_about_rejects_a_loose_full_text_match() -> None:
    from text import is_about, query_stems, title_mentions  # noqa: PLC0415

    molluscs = "Mollusca is a phylum of protostomic invertebrate animals, whose members are known as molluscs or mollusks."
    assert query_stems("headaches") == ["heada"] and query_stems("Michael Jackson") == ["micha", "jacks"]
    assert not is_about("headaches", "Mollusca", molluscs)
    assert is_about("headaches", "Headache", "A headache is pain in the head.")  # the title matches though the form differs
    assert is_about("droughts", "Weather", "A drought is a long period without rain.")  # or the opening does
    assert is_about("mercury planet", "Mercury (planet)", "Mercury is the smallest planet.")
    assert not is_about("michael jackson", "Michael Phelps", "Michael Phelps is a swimmer.")  # every word must match
    assert is_about("??", "Anything", "x")  # nothing to check: do not reject
    assert title_mentions("Headache disorders", "headaches") and not title_mentions("Mollusca", "headaches")


async def test_lookup_does_not_read_out_an_unrelated_article(hass, tmp_path) -> None:
    from homeassistant.core import HomeAssistant  # noqa: F401, PLC0415
    from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: PLC0415

    from custom_components.kiwix import manager  # noqa: PLC0415
    from custom_components.kiwix.const import CONF_SOURCES, DOMAIN  # noqa: PLC0415

    filler = "Molluscs are soft bodied animals found in the sea and on land. " * 20  # pushes the later words out of the opening
    folder = tmp_path / "books"
    folder.mkdir()
    _make_zim(folder, "animals", {"Mollusca": f"<p>{filler}</p><p>The muscular foot is used for crawling.</p>"})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await manager.lookup(hass, "foot", None, 2)
    assert result["found"] is False and result["alternatives"] == []  # full text finds it, but it is not about "foot"
    assert (await manager.lookup(hass, "Mollusca", None, 2))["found"] is True


async def test_lookup_says_when_the_page_exists_but_is_empty(hass, tmp_path) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: PLC0415

    from custom_components.kiwix import manager  # noqa: PLC0415
    from custom_components.kiwix.const import CONF_SOURCES, DOMAIN  # noqa: PLC0415
    from custom_components.kiwix.voice import build_reply, load_sentences  # noqa: PLC0415

    folder = tmp_path / "med"
    folder.mkdir()
    _make_zim(
        folder,
        "med",
        {
            "Headache": "<html><body><h1>Headache</h1><table><tr><td>infobox only</td></tr></table></body></html>",
            "Short": "<p>Short is a stub page.</p>",
            "Mollusca": "<p>" + "Molluscs are soft bodied animals found in the sea. " * 20 + "A headache is not one.</p>",
        },
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await manager.lookup(hass, "headaches", None, 2)
    assert result["found"] is False and result["empty"]["title"] == "Headache"  # not Mollusca: say the page is empty
    texts = load_sentences()["en"]
    assert build_reply(result, "headaches", texts, "en") == "I found Headache in your library, but that page has no text to read."
    assert (await manager.lookup(hass, "Short", None, 2))["found"] is True  # a one-line page is still read out


def test_quick_search_looks_at_titles_only(library: ZimLibrary) -> None:
    assert [h.title for h in library.search("Merc", quick=True)] == ["Mercury"]
    # words that are only inside a page: found by the full search, not by the quick one
    assert library.search("planet from the Sun", quick=True) == []
    assert library.search("planet from the Sun")


def test_search_can_be_limited_to_some_books(library: ZimLibrary) -> None:
    assert library.search("Mercury", books=[]) == []
    assert library.search("Mercury", books=["planets", "gone"])


@pytest.mark.parametrize(
    ("tags", "name", "category"),
    [
        ("_pictures:no;_category:wikipedia", "anything", "wikipedia"),
        ("_ftindex:no", "maps_en_niue", "maps"),
        ("", "devdocs_en_python", "devdocs"),
        ("", "ux.stackexchange.com_en_all", "stack_exchange"),
        ("", "wiktionary_fr_all", "wiktionary"),
        ("", "my_own_book", ""),
    ],
)
def test_category_from_tags_or_name(tmp_path: Path, tags: str, name: str, category: str) -> None:
    _make_zim(tmp_path, name, {"Home": "<p>x</p>"}, meta={"Tags": tags})
    assert ZimLibrary([str(tmp_path)]).rescan()[0].category == category
