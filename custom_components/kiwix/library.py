"""Blocking libzim access. Call from Home Assistant only via the executor."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from libzim.reader import Archive
from libzim.search import Query, Searcher


@dataclass(frozen=True)
class Book:
    """One ZIM file in a library source."""

    id: str  # file name without extension; stable across rescans
    path: str
    title: str
    language: str
    entry_count: int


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
                    )
                    archives[book_id] = archive
                except RuntimeError:
                    continue  # unreadable or partial file (e.g. an unfinished download)
        self._archives, self._books = archives, books
        return list(books.values())

    def books(self) -> list[Book]:
        return list(self._books.values())

    def search(self, query: str, book: str | None = None, limit: int = 5) -> list[SearchHit]:
        """Full-text search one book, or all books when `book` is None."""
        ids = [book] if book else list(self._archives)
        hits: list[SearchHit] = []
        for book_id in ids:
            archive = self._archives.get(book_id)
            if archive is None or not archive.has_fulltext_index:
                continue
            result = Searcher(archive).search(Query().set_query(query))
            for found in result.get_results(0, limit):  # libzim 4: SearchResult objects
                entry = archive.get_entry_by_path(found.path)
                hits.append(SearchHit(book_id, found.path, entry.title))
        return hits[:limit] if book else hits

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
