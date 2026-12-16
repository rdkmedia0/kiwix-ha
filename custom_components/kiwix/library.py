"""Blocking libzim access. Call from Home Assistant only via the executor."""

from __future__ import annotations

import base64
import os
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import zip_longest
from pathlib import Path

from libzim.reader import Archive, Entry
from libzim.search import Query, Searcher
from libzim.suggestion import SuggestionSearcher


@dataclass(frozen=True)
class Book:
    """One ZIM file in a library source."""

    id: str  # file name without extension; stable across rescans
    path: str
    title: str
    language: str
    entry_count: int
    size_bytes: int = 0
    folder: str = ""  # the library source it was found in
    description: str = ""
    icon: str = ""  # data: URL of the 48 px illustration, or ""
    main_path: str = ""  # entry the book opens on
    articles: int = 0  # readable pages (entry_count also counts images and stylesheets); 0 = unknown
    # The ZIM's own identity, which matches the Kiwix catalog: `name` is the series (for example
    # wikipedia_en_medicine), `flavour` the edition (mini, nopic, maxi, or ""), `date` as published.
    name: str = ""
    flavour: str = ""
    date: str = ""
    pictures: bool | None = None  # from the _pictures:yes|no tag; None = unknown
    category: str = ""  # kind of content, as the Kiwix catalog names it (wikipedia, ted, maps...); "" = unknown
    modified: int = 0  # the file's modification time: with path and size it says whether the file has changed


@dataclass(frozen=True)
class SearchHit:
    """One full-text search result."""

    book: str
    path: str
    title: str


@dataclass(frozen=True)
class Article:
    """A ZIM entry with its raw HTML."""

    book: str
    path: str
    title: str
    html: str


MAX_SCAN_ENTRIES = 50_000  # books larger than this are not scanned for PDF files

_ASSET = re.compile(r"\.(?:css|js|mjs|json|png|jpe?g|gif|webp|svg|ico|woff2?|ttf|otf|eot|mp[34]|webm|ogg|pdf)$", re.IGNORECASE)


@dataclass(frozen=True)
class Resource:
    """One raw ZIM entry (page, stylesheet, image...) or a redirect to another path."""

    mimetype: str = ""
    content: bytes = b""
    redirect_to: str = ""


class ZimLibrary:
    """Scans folders for ZIM files and answers search and read requests (blocking)."""

    def __init__(self, folders: list[str]) -> None:
        self._folders = folders
        self._archives: dict[str, Archive] = {}
        self._books: dict[str, Book] = {}
        self._documents: dict[str, list[dict[str, object]]] = {}
        self._opening = threading.Lock()

    def rescan(
        self, known: list[Book] | None = None, progress: Callable[[int, int, Book | None], None] | None = None
    ) -> list[Book]:
        """Re-read all folders. Folders that are missing are skipped, not fatal.

        A file that has not changed since it was last described (here, or in `known`, saved from an earlier run)
        is not opened: opening reads the file's index, which adds up to minutes for a large shelf on a slow
        disk. It is opened when first needed, or by `warm`.

        `progress(done, total, book)` is called after each file, with no book for one that could not be read.
        """
        before = {b.id: b for b in (known or [])} | self._books
        archives: dict[str, Archive] = {}
        books: dict[str, Book] = {}
        files: dict[str, tuple[str, Path]] = {}  # book id -> (library folder, file); the first one found wins
        for folder in self._folders:
            root = Path(folder)
            if root.is_dir():
                for file in sorted(root.rglob("*.zim")):
                    files.setdefault(file.stem, (folder, file))
        for done, (book_id, (folder, file)) in enumerate(files.items(), 1):
            try:
                stat = file.stat()
                old = before.get(book_id)
                if old and (old.path, old.size_bytes, old.modified) == (str(file), stat.st_size, stat.st_mtime_ns):
                    books[book_id] = replace(old, folder=folder)
                    if book_id in self._archives:
                        archives[book_id] = self._archives[book_id]
                    continue
                archive = Archive(str(file))
                meta = {
                    k: _meta(archive, k)
                    for k in ("Title", "Language", "Description", "Counter", "Name", "Flavour", "Date", "Tags")
                }
                books[book_id] = Book(
                    id=book_id,
                    path=str(file),
                    title=meta["Title"] or book_id,
                    language=meta["Language"],
                    entry_count=archive.entry_count,
                    size_bytes=stat.st_size,
                    modified=stat.st_mtime_ns,
                    folder=folder,
                    description=meta["Description"],
                    icon=_icon(archive),
                    articles=_articles(meta["Counter"]),
                    name=meta["Name"],
                    flavour=meta["Flavour"],
                    date=meta["Date"],
                    pictures=_pictures(meta["Tags"]),
                    category=_category(meta["Tags"], meta["Name"] or book_id),
                    main_path=archive.main_entry.get_redirect_entry().path
                    if archive.has_main_entry and archive.main_entry.is_redirect
                    else (archive.main_entry.path if archive.has_main_entry else ""),
                )
                archives[book_id] = archive
            except (OSError, RuntimeError):
                continue  # unreadable or partial file (e.g. an unfinished download)
            finally:
                if progress:
                    progress(done, len(files), books.get(book_id))
        # a book may have been replaced by a newer file: forget what was listed for any that changed
        self._documents = {k: v for k, v in self._documents.items() if books.get(k) == self._books.get(k)}
        with self._opening:
            self._archives, self._books = archives, books
        return list(books.values())

    def warm(self) -> None:
        """Open, one at a time, the books not opened yet, so that the first search does not have to."""
        for book_id in list(self._books):
            self._archive(book_id)

    def _archive(self, book_id: str) -> Archive | None:
        """The open archive of a book on the shelf, opening it now if need be. None if it cannot be."""
        archive = self._archives.get(book_id)
        if archive is not None:
            return archive
        with self._opening:
            book = self._books.get(book_id)
            if book is None:
                return None
            if book_id not in self._archives:
                try:
                    self._archives[book_id] = Archive(book.path)
                except (OSError, RuntimeError):
                    return None
            return self._archives[book_id]

    def delete(self, book_id: str) -> str:
        """Delete a book's ZIM file and forget it. Returns the deleted path.

        Only files that were found in a configured folder can be deleted.
        """
        book = self._books.get(book_id)
        if book is None:
            raise KeyError(book_id)
        real = os.path.realpath(book.path)
        if not any(real.startswith(os.path.realpath(f) + os.sep) for f in self._folders):
            raise PermissionError("file is outside the library folders")
        with self._opening:
            self._archives.pop(book_id, None)  # release the open file before unlinking
            del self._books[book_id]
        os.remove(real)
        return book.path

    def books(self) -> list[Book]:
        return list(self._books.values())

    def search(
        self, query: str, book: str | None = None, limit: int = 5, quick: bool = False, books: list[str] | None = None
    ) -> list[SearchHit]:
        """Best matches first. Ranking, per book: exact title, title suggestions, full text.

        Full-text alone ranks long articles that merely mention the words above the
        article about the topic (for "Napoleon Bonaparte" it returned "Bonapartism").
        Several books are interleaved so each gets its best results shown first.

        `quick` looks at page titles only, which takes milliseconds: searching inside the pages costs far
        more and grows with the size of each book. `books` limits the search to those book ids.
        """
        ids = [book] if book else list(self._books) if books is None else books
        per_book = [self._search_book(i, query, limit, quick) for i in ids if self._archive(i) is not None]
        merged = [hit for tier in zip_longest(*per_book) for hit in tier if hit is not None]
        # Interleaving alone lets whichever book is first put its best guess on top ("Napoleon hat sign" from a
        # medical book above "Napoleon"). Rank by how close the title is to what was asked; the sort is stable,
        # so ties keep the interleaved order.
        merged.sort(key=lambda hit: _closeness(hit.title, query))
        return merged[:limit]

    def _search_book(self, book_id: str, query: str, limit: int, quick: bool = False) -> list[SearchHit]:
        archive = self._archives[book_id]
        hits: list[SearchHit] = []
        seen: set[str] = set()

        def add(entry: Entry) -> None:
            if entry.is_redirect:
                entry = entry.get_redirect_entry()
            if entry.path not in seen and len(hits) < limit:
                seen.add(entry.path)
                hits.append(SearchHit(book_id, entry.path, entry.title))

        for title in dict.fromkeys((query, query[:1].upper() + query[1:], query.title())):
            try:
                add(archive.get_entry_by_title(title))
                break
            except KeyError:
                continue
        for path in SuggestionSearcher(archive).suggest(query).get_results(0, limit):
            add(archive.get_entry_by_path(path))
        if not quick and archive.has_fulltext_index:
            for found in Searcher(archive).search(Query().set_query(query)).get_results(0, limit):
                add(archive.get_entry_by_path(found.path))  # libzim 4: SearchResult objects
        return hits

    def get_resource(self, book: str, path: str) -> Resource | None:
        """Raw bytes for `path`, a redirect target, or None.

        An empty path (the book's root address) redirects to the main page's own path rather
        than serving it in place: pages link with relative URLs such as ../Books/Cancer_care,
        and those only resolve correctly from the address the page really lives at.
        """
        archive = self._archive(book)
        if archive is None:
            return None
        if not path:
            main = self._books[book].main_path
            return Resource(redirect_to=main) if main else None
        try:
            entry = archive.get_entry_by_path(path)
            if entry.is_redirect:
                return Resource(redirect_to=entry.get_redirect_entry().path)
            item = entry.get_item()
            return Resource(item.mimetype or "application/octet-stream", bytes(item.content))
        except KeyError:
            alternative = self._same_title_other_spelling(archive, path)
            return Resource(redirect_to=alternative) if alternative else None

    @staticmethod
    def _same_title_other_spelling(archive: Archive, path: str) -> str | None:
        """Path of a page whose title differs from `path` only in letter case or _ versus space.

        Wikipedia links are exact, but a few differ by case from the page they mean
        (BOX_(drug) vs BOx_(drug)). Pages like images are never guessed.
        """
        if _ASSET.search(path):
            return None
        wanted = path.replace("_", " ")
        for candidate in dict.fromkeys((wanted, wanted[:1].upper() + wanted[1:], wanted.title())):
            try:
                entry = archive.get_entry_by_title(candidate)
                return entry.get_redirect_entry().path if entry.is_redirect else entry.path
            except KeyError:
                continue
        for found in SuggestionSearcher(archive).suggest(wanted).get_results(0, 5):
            if found.replace("_", " ").casefold() == wanted.casefold():
                entry = archive.get_entry_by_path(found)
                return entry.get_redirect_entry().path if entry.is_redirect else entry.path
        return None

    def documents(self, book: str) -> list[dict[str, object]]:
        """PDF files inside a book, for books whose own front page is built by scripts (so it shows no links here).

        Only small books are scanned: an encyclopedia has millions of entries and no PDFs worth listing.
        """
        archive = self._archive(book)
        if archive is None or archive.entry_count > MAX_SCAN_ENTRIES:
            return []
        if book in self._documents:
            return self._documents[book]
        found: list[dict[str, object]] = []
        for index in range(archive.entry_count):
            entry = archive.get_entry_by_id(index)
            if entry.is_redirect:
                continue
            item = entry.get_item()
            if item.mimetype == "application/pdf":
                name = entry.path.rsplit("/", 1)[-1]
                found.append({"path": entry.path, "title": name.removesuffix(".pdf").removesuffix(".PDF"), "size": item.size})
        found.sort(key=lambda d: str(d["title"]).casefold())
        self._documents[book] = found
        return found

    def get_article(self, book: str, path: str) -> Article | None:
        archive = self._archive(book)
        if archive is None:
            return None
        try:
            entry = archive.get_entry_by_path(path)
            if entry.is_redirect:
                entry = entry.get_redirect_entry()
            item = entry.get_item()
        except KeyError:
            return None
        return Article(book, entry.path, entry.title, bytes(item.content).decode("utf-8", "replace"))


def _pictures(tags: str) -> bool | None:
    """True or False from the ZIM's `_pictures:yes|no` tag, None when it has no such tag."""
    for tag in tags.split(";"):
        if tag.strip().lower() == "_pictures:no":
            return False
        if tag.strip().lower() == "_pictures:yes":
            return True
    return None


# Kinds of book that carry no `_category:` tag, told apart by the start of their series name.
_CATEGORY_BY_NAME = (
    ("maps_", "maps"), ("devdocs_", "devdocs"), ("freecodecamp", "education"), ("libretexts", "wikibooks"),
    ("wikipedia", "wikipedia"), ("wiktionary", "wiktionary"), ("wikibooks", "wikibooks"), ("wikivoyage", "wikivoyage"),
    ("wikiquote", "wikiquote"), ("wikisource", "wikisource"), ("wikiversity", "wikiversity"), ("vikidia", "vikidia"),
    ("gutenberg", "gutenberg"), ("phet", "phet"), ("ted_", "ted"), ("ifixit", "iFixit"),
)


def _category(tags: str, name: str) -> str:
    """The catalog's kind of content: the ZIM's `_category:` tag, else what its series name says, else ""."""
    for tag in tags.split(";"):
        key, _, value = tag.strip().partition(":")
        if key == "_category" and value:
            return value
    low = name.lower()
    if "stackexchange" in low or "stackoverflow" in low:
        return "stack_exchange"
    return next((category for start, category in _CATEGORY_BY_NAME if low.startswith(start)), "")


def _closeness(title: str, query: str) -> int:
    """0 = the title is the query, 1 = "query (disambiguation)", 2 = starts with it, 3 = contains it, 4 = other."""
    t, q = title.casefold().replace("_", " "), query.casefold().strip()
    if t == q:
        return 0
    if t.startswith(q + " ("):
        return 1
    if t.startswith(q):
        return 2
    return 3 if q in t else 4


def _articles(counter: str) -> int:
    """Pages in the ZIM's `Counter` metadata ("text/html=123;image/png=45"), or 0 if absent."""
    total = 0
    for part in counter.split(";"):
        mime, _, count = part.partition("=")
        if mime.strip().startswith("text/html") and count.strip().isdigit():
            total += int(count)
    return total


def _icon(archive: Archive) -> str:
    """The book's 48 px illustration as a data: URL, or "" when it has none."""
    try:
        if archive.has_illustration(48):
            item = archive.get_illustration_item(48)
            return f"data:{item.mimetype or 'image/png'};base64," + base64.b64encode(bytes(item.content)).decode()
    except (RuntimeError, KeyError):
        pass
    return ""


def _meta(archive: Archive, key: str) -> str:
    try:
        return archive.get_metadata(key).decode("utf-8", "replace")
    except (KeyError, RuntimeError):
        return ""
