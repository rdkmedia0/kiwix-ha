"""Async content backends. Everything blocking runs in the executor."""

from __future__ import annotations

from abc import ABC, abstractmethod

from homeassistant.core import HomeAssistant

from .library import Article, Book, Resource, SearchHit, ZimLibrary


class KiwixBackend(ABC):
    """Interface shared by the libzim backend and the future kiwix-serve backend."""

    @abstractmethod
    async def async_rescan(self) -> list[Book]: ...

    @abstractmethod
    async def async_list_books(self) -> list[Book]: ...

    @abstractmethod
    async def async_search(
        self, query: str, book: str | None = None, limit: int = 5, quick: bool = False, books: list[str] | None = None
    ) -> list[SearchHit]: ...

    @abstractmethod
    async def async_get_article(self, book: str, path: str) -> Article | None: ...

    @abstractmethod
    async def async_get_resource(self, book: str, path: str) -> Resource | None: ...

    @abstractmethod
    async def async_list_documents(self, book: str) -> list[dict[str, object]]: ...

    @abstractmethod
    async def async_delete_book(self, book: str) -> str: ...


class LibzimBackend(KiwixBackend):
    """Reads ZIM files from local folders with libzim."""

    def __init__(self, hass: HomeAssistant, folders: list[str]) -> None:
        self._hass = hass
        self._library = ZimLibrary(folders)

    async def async_rescan(self) -> list[Book]:
        return await self._hass.async_add_executor_job(self._library.rescan)

    async def async_list_books(self) -> list[Book]:
        return self._library.books()

    async def async_search(
        self, query: str, book: str | None = None, limit: int = 5, quick: bool = False, books: list[str] | None = None
    ) -> list[SearchHit]:
        return await self._hass.async_add_executor_job(self._library.search, query, book, limit, quick, books)

    async def async_get_article(self, book: str, path: str) -> Article | None:
        return await self._hass.async_add_executor_job(self._library.get_article, book, path)

    async def async_get_resource(self, book: str, path: str) -> Resource | None:
        return await self._hass.async_add_executor_job(self._library.get_resource, book, path)

    async def async_list_documents(self, book: str) -> list[dict[str, object]]:
        return await self._hass.async_add_executor_job(self._library.documents, book)

    async def async_delete_book(self, book: str) -> str:
        return await self._hass.async_add_executor_job(self._library.delete, book)
