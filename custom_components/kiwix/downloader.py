"""Resumable, verified ZIM downloads."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO
from urllib.parse import unquote, urlparse

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.core import HomeAssistant

from .const import USER_AGENT

_LOGGER = logging.getLogger(__name__)

CHUNK = 1 << 20
FREE_SPACE_MARGIN = 256 * 1024 * 1024
FLUSH_BYTES = 64 * CHUNK  # how much may sit unwritten in memory before it is pushed to the disk
_TIMEOUT = ClientTimeout(total=None, sock_connect=30, sock_read=120)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+\.zim$")


class DownloadError(Exception):
    """A download failed; the message is safe to show the user. `retryable` = trying again may work."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


def filename_from_url(url: str) -> str:
    """Validate the URL and return a safe file name. Only http and https links to .zim files are allowed.

    http is allowed because home servers and mirrors often have nothing else; whoever is on the
    way could then change the file, and a checksum fetched the same way does not prevent that.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise DownloadError("Only http:// and https:// links are allowed")
    name = unquote(Path(parsed.path).name)
    if not _SAFE_NAME.match(name):
        raise DownloadError("The link must point to a .zim file")
    return name


def _free_bytes(folder: str) -> int:
    return shutil.disk_usage(folder).free


def _hash_file(path: str) -> hashlib._Hash:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest


def _flush_to_disk(fh: BinaryIO) -> None:
    """Write what is buffered and drop it from the page cache.

    A book can be far bigger than the memory of the machine. Left alone, the system piles up unwritten data and
    then stalls everything else (all of Home Assistant) while it catches up.
    """
    fh.flush()
    getattr(os, "fdatasync", os.fsync)(fh.fileno())
    if hasattr(os, "posix_fadvise"):
        os.posix_fadvise(fh.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


class _Writer:
    """Appends to the partial file, hashing as it goes so the finished file is not read back to check it."""

    def __init__(self, fh: BinaryIO, digest: hashlib._Hash) -> None:
        self.fh = fh
        self.digest = digest
        self._unflushed = 0

    def write(self, chunk: bytes) -> None:
        self.fh.write(chunk)
        self.digest.update(chunk)
        self._unflushed += len(chunk)
        if self._unflushed >= FLUSH_BYTES:
            _flush_to_disk(self.fh)
            self._unflushed = 0


async def _expected_sha256(session: ClientSession, url: str) -> str | None:
    try:
        async with session.get(url + ".sha256", headers={"User-Agent": USER_AGENT}, timeout=ClientTimeout(total=30)) as resp:
            if resp.status != 200:
                return None
            text = (await resp.content.read(4096)).decode("ascii", "replace")
    except (ClientError, TimeoutError):
        return None
    match = re.match(r"^([0-9a-fA-F]{64})\b", text.strip())
    return match.group(1).lower() if match else None


async def async_download(
    hass: HomeAssistant,
    session: ClientSession,
    url: str,
    folder: str,
    progress: Callable[[int, int], None] | None = None,
    checking: Callable[[], None] | None = None,
) -> str:
    """Download `url` into `folder`, returning the final path.

    Resumes a leftover `.part` file, refuses when disk space is short, verifies the
    published SHA-256 when there is one, and only then moves the file into place.
    `checking` is called before the partial file is read back, which takes a while for a big one.
    """
    name = filename_from_url(url)
    final = os.path.join(folder, name)
    part = final + ".part"
    if await hass.async_add_executor_job(os.path.exists, final):
        raise DownloadError(f"{name} is already in the library")

    digest = hashlib.sha256()
    for attempt in range(2):
        existing = await hass.async_add_executor_job(lambda: os.path.getsize(part) if os.path.exists(part) else 0)
        headers = {"User-Agent": USER_AGENT}
        digest = hashlib.sha256()
        if existing:
            if checking:
                checking()
            digest = await hass.async_add_executor_job(_hash_file, part)
            headers["Range"] = f"bytes={existing}-"
        try:
            async with session.get(url, headers=headers, timeout=_TIMEOUT) as resp:
                if resp.status == 416 and attempt == 0:
                    # Nothing left to ask for: either the file is already whole (interrupted just before it
                    # was moved into place) or the partial file is stale and we start over.
                    if digest.hexdigest() == await _expected_sha256(session, url):
                        break
                    await hass.async_add_executor_job(os.remove, part)
                    continue
                if resp.status not in (200, 206):
                    raise DownloadError(f"Server answered {resp.status}", retryable=resp.status >= 500 or resp.status in (408, 429))
                resumed = resp.status == 206
                if not resumed:  # the server is sending the whole file again
                    digest = hashlib.sha256()
                length = int(resp.headers.get("Content-Length", 0))
                start = existing if resumed else 0
                total = start + length
                if not length:
                    raise DownloadError("Server did not report a file size", retryable=True)

                free = await hass.async_add_executor_job(_free_bytes, folder)
                needed = length + FREE_SPACE_MARGIN
                if free < needed:
                    raise DownloadError(
                        f"Not enough free space: need {needed / 1e9:.1f} GB, have {free / 1e9:.1f} GB"
                    )

                done = start
                fh = await hass.async_add_executor_job(open, part, "ab" if resumed else "wb")
                writer = _Writer(fh, digest)
                try:
                    async for chunk in resp.content.iter_chunked(CHUNK):
                        await hass.async_add_executor_job(writer.write, chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
                finally:
                    await hass.async_add_executor_job(fh.close)
                if done != total:
                    raise DownloadError("Download ended early", retryable=True)
            break
        except (ClientError, TimeoutError) as err:
            raise DownloadError(f"Connection problem ({err or type(err).__name__})", retryable=True) from err

    expected = await _expected_sha256(session, url)
    if expected is None:
        _LOGGER.warning("No SHA-256 published for %s; skipping verification", name)
    else:
        if digest.hexdigest() != expected:
            await hass.async_add_executor_job(os.remove, part)
            raise DownloadError("Checksum mismatch; the partial file was deleted", retryable=True)

    await hass.async_add_executor_job(os.replace, part, final)
    return final
