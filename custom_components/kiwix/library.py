"""Blocking libzim access. Call from Home Assistant only via the executor."""

from __future__ import annotations

import os
from dataclasses import dataclass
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


class ZimLibrary:
    """Scans folders for ZIM files and answers search and read requests (blocking)."""

    def __init__(self, folders: list[str]) -> None:
        self._folders = folders
        self._archives: dict[str, Archive] = {}
        self._books: dict[str, Book] = {}

    def rescan(self) -> list[Book]:
        """Re-read all folders. Folders that are missing are skipped, not fatal."""
        archives: dict[str, Archive] = {}
        books: dict[str, Book] = {}
        for folder in self._folders:
            root = Path(folder)
            if not root.is_dir():
                continue
            for file in sorted(root.rglob("*.zim")):
                book_id = file.stem
                if book_id in books:
                    continue
                try:
                    archive = Archive(str(file))
                    meta = {k: _meta(archive, k) for k in ("Title", "Language")}
                    books[book_id] = Book(
                        id=book_id,
                        path=str(file),
                        title=meta["Title"] or book_id,
                        language=meta["Language"],
                        entry_count=archive.entry_count,
                        size_bytes=file.stat().st_size,
                        folder=folder,
                    )
                    archives[book_id] = archive
                except RuntimeError:
                    continue  # unreadable or partial file (e.g. an unfinished download)
        self._archives, self._books = archives, books
        return list(books.values())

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
        self._archives.pop(book_id, None)  # release the open file before unlinking
        del self._books[book_id]
        os.remove(real)
        return book.path

    def books(self) -> list[Book]:
        return list(self._books.values())

    def search(self, query: str, book: str | None = None, limit: int = 5) -> list[SearchHit]:
        """Best matches first. Ranking, per book: exact title, title suggestions, full text.

        Full-text alone ranks long articles that merely mention the words above the
        article about the topic (for "Napoleon Bonaparte" it returned "Bonapartism").
        Several books are interleaved so each gets its best results shown first.
        """
        ids = [book] if book else list(self._archives)
        per_book = [self._search_book(i, query, limit) for i in ids if i in self._archives]
        merged = [hit for tier in zip_longest(*per_book) for hit in tier if hit is not None]
        return merged[:limit]

    def _search_book(self, book_id: str, query: str, limit: int) -> list[SearchHit]:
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
        if archive.has_fulltext_index:
            for found in Searcher(archive).search(Query().set_query(query)).get_results(0, limit):
                add(archive.get_entry_by_path(found.path))  # libzim 4: SearchResult objects
        return hits

    def get_article(self, book: str, path: str) -> Article | None:
        archive = self._archives.get(book)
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


def _meta(archive: Archive, key: str) -> str:
    try:
        return archive.get_metadata(key).decode("utf-8", "replace")
    except (KeyError, RuntimeError):
        return ""
