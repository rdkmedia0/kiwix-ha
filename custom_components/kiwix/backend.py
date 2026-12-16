"""Async content backends. libzim runs in a helper process (see worker.py)."""

from __future__ import annotations

import asyncio
import builtins
import io
import logging
import os
import pickle
import sys
from abc import ABC, abstractmethod
from dataclasses import asdict
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import library
from .library import Article, Book, Resource, SearchHit
from .worker import HEADER

_LOGGER = logging.getLogger(__name__)

# Bump when rescan reads something new or differently, so that saved book details are read again.
CACHE_VERSION = 1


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


class _Reply(pickle.Unpickler):
    """Reads a reply from the helper, building nothing but book data and ordinary errors.

    The helper parses files from the internet with native code: a plain unpickle would let one that took it
    over run code in Home Assistant.
    """

    _DATA = ("Article", "Book", "Resource", "SearchHit")

    def find_class(self, module: str, name: str) -> Any:
        if module == library.__name__ and name in self._DATA:
            return getattr(library, name)
        if module == "builtins":
            found = getattr(builtins, name, None)
            if isinstance(found, type) and issubclass(found, Exception):
                return found
        raise pickle.UnpicklingError(f"the library helper sent {module}.{name}")


class LibzimBackend(KiwixBackend):
    """Reads ZIM files from local folders, through a helper process that holds libzim.

    Opening a large shelf on a slow disk takes minutes, so it is done after setup: whoever asks about the books
    before the first scan has finished waits for it, and Home Assistant carries on meanwhile.
    """

    def __init__(self, hass: HomeAssistant, folders: list[str]) -> None:
        self._hass = hass
        self._folders = folders
        self._books: list[Book] = []
        self._store: Store[dict[str, list]] = Store(hass, CACHE_VERSION, "kiwix.books")
        self._saved: list[dict[str, Any]] | None = None
        self._scanned = asyncio.Event()  # set once the first scan is over, however it ended
        self._process: asyncio.subprocess.Process | None = None
        self._starting = asyncio.Lock()
        self._changing = asyncio.Lock()  # one rescan or delete at a time
        self._waiting: dict[int, asyncio.Future] = {}
        self._number = 0
        self._closed = False
        self._reader: asyncio.Task | None = None
        self._done, self._total = 0, 0  # files looked at by the first scan
        self._loaded: list[Book] = []  # and the books found so far

    @property
    def scanning(self) -> bool:
        """True until the books have been read for the first time."""
        return not self._scanned.is_set()

    def progress(self, loaded_from: int = 0) -> dict[str, Any]:
        """How far the first scan is, and the books it has found from number `loaded_from` on."""
        start = min(loaded_from, len(self._loaded))
        return {"done": self._done, "total": self._total, "from": start, "books": self._loaded[start:]}

    async def async_wait_scanned(self, timeout: float | None = None) -> None:
        try:
            await asyncio.wait_for(self._scanned.wait(), timeout)
        except TimeoutError:
            pass

    async def async_rescan(self) -> list[Book]:
        try:
            async with self._changing:
                if self._saved is None:
                    self._books = await self._async_load_saved()
                try:
                    self._books = await self._call("rescan", self._books)
                except RuntimeError:
                    if not self._closed:
                        raise
                    return list(self._books)
                await self._async_save()
                return list(self._books)
        finally:
            self._scanned.set()
            self._loaded = []  # the shelf has them all now

    async def async_warm(self) -> None:
        """Open the books that were listed from their saved details."""
        await self._scanned.wait()
        try:
            await self._call("warm")
        except RuntimeError:
            if not self._closed:  # stopping in the middle of it is not an error
                raise

    async def _async_load_saved(self) -> list[Book]:
        """Book details from the last run; an empty list if there are none, or they no longer fit."""
        try:
            self._saved = (await self._store.async_load() or {}).get("books", [])
            return [Book(**item) for item in self._saved]
        except Exception:  # noqa: BLE001 - only a cache: read the files instead
            _LOGGER.warning("The saved book details could not be read; reading the files again")
            self._saved = []
            return []

    async def _async_save(self) -> None:
        books = [asdict(b) for b in self._books]
        if books != self._saved:
            self._saved = books
            await self._store.async_save({"books": books})

    async def async_list_books(self) -> list[Book]:
        await self._scanned.wait()
        return list(self._books)

    async def async_search(
        self, query: str, book: str | None = None, limit: int = 5, quick: bool = False, books: list[str] | None = None
    ) -> list[SearchHit]:
        await self._scanned.wait()
        return await self._call("search", query, book, limit, quick, books)

    async def async_get_article(self, book: str, path: str) -> Article | None:
        await self._scanned.wait()
        return await self._call("get_article", book, path)

    async def async_get_resource(self, book: str, path: str) -> Resource | None:
        await self._scanned.wait()
        return await self._call("get_resource", book, path)

    async def async_list_documents(self, book: str) -> list[dict[str, object]]:
        await self._scanned.wait()
        return await self._call("documents", book)

    async def async_delete_book(self, book: str) -> str:
        await self._scanned.wait()
        async with self._changing:
            path = await self._call("delete", book)
            self._books = [b for b in self._books if b.id != book]
            await self._async_save()
            return path

    async def async_close(self) -> None:
        """Stop the helper. Anything still waiting for it gets an error."""
        self._closed = True
        process, self._process = self._process, None
        self._fail_waiting()
        self._scanned.set()
        if process is None:
            return
        process.stdin.close()
        done, _ = await asyncio.wait({self._reader}, timeout=5)  # it ends when the helper does
        if not done:
            process.kill()  # stuck on a disk; not waited for
            self._reader.cancel()

    async def _call(self, method: str, *args: Any) -> Any:
        process = await self._running(method)
        return await self._send(process, method, args)

    async def _send(self, process: asyncio.subprocess.Process, method: str, args: tuple) -> Any:
        self._number += 1
        number = self._number
        future = self._waiting[number] = self._hass.loop.create_future()
        data = pickle.dumps((number, method, args))
        try:
            process.stdin.write(HEADER.pack(len(data)) + data)
            await process.stdin.drain()
            return await future
        finally:
            self._waiting.pop(number, None)

    async def _running(self, method: str) -> asyncio.subprocess.Process:
        """The helper, started if need be. One that died is replaced and reads the shelf again first."""
        async with self._starting:
            if self._closed:
                raise RuntimeError("the Kiwix library is shutting down")
            if self._process is not None and self._process.returncode is None:
                return self._process
            restarted = self._process is not None
            # the same interpreter and import path as Home Assistant, which is where libzim was installed
            self._process = await asyncio.create_subprocess_exec(
                sys.executable, "-P", str(Path(__file__).with_name("worker.py")), library.__name__, *self._folders,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
            )
            # a plain task: it lasts as long as the helper, and Home Assistant must not count it as work to finish
            self._reader = self._hass.loop.create_task(self._receive(self._process), name="kiwix library replies")
        if restarted:
            _LOGGER.warning("The Kiwix library helper had stopped and was started again")
            if method != "rescan":
                await self._send(self._process, "rescan", (self._books,))
        return self._process

    async def _receive(self, process: asyncio.subprocess.Process) -> None:
        try:
            while True:
                size = HEADER.unpack(await process.stdout.readexactly(HEADER.size))[0]
                number, ok, result = _Reply(io.BytesIO(await process.stdout.readexactly(size))).load()
                if ok is None:  # a step of a scan
                    if not self._scanned.is_set():
                        self._done, self._total, book = result
                        if book is not None:
                            self._loaded.append(book)
                    continue
                future = self._waiting.get(number)
                if future is None or future.done():
                    continue
                if ok:
                    future.set_result(result)
                else:
                    future.set_exception(result)
        except (asyncio.IncompleteReadError, ConnectionError, pickle.UnpicklingError) as err:
            if isinstance(err, pickle.UnpicklingError):
                process.kill()
            await process.wait()
            if process is self._process:
                _LOGGER.error("The Kiwix library helper stopped unexpectedly (exit code %s)", process.returncode)
                self._fail_waiting()

    def _fail_waiting(self) -> None:
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(RuntimeError("the Kiwix library helper stopped"))
