"""Resumable, verified ZIM downloads."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote, urlparse

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.core import HomeAssistant

from .const import USER_AGENT

_LOGGER = logging.getLogger(__name__)

CHUNK = 1 << 20
FREE_SPACE_MARGIN = 256 * 1024 * 1024
_TIMEOUT = ClientTimeout(total=None, sock_connect=30, sock_read=120)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+\.zim$")


class DownloadError(Exception):
    """A download failed; the message is safe to show the user. `retryable` = trying again may work."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


def filename_from_url(url: str) -> str:
    """Validate the URL and return a safe file name. Only https .zim links are allowed."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise DownloadError("Only https:// links are allowed")
    name = unquote(Path(parsed.path).name)
    if not _SAFE_NAME.match(name):
        raise DownloadError("The link must point to a .zim file")
    return name


def _free_bytes(folder: str) -> int:
    return shutil.disk_usage(folder).free


def _hash_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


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
) -> str:
    """Download `url` into `folder`, returning the final path.

    Resumes a leftover `.part` file, refuses when disk space is short, verifies the
    published SHA-256 when there is one, and only then moves the file into place.
    """
    name = filename_from_url(url)
    final = os.path.join(folder, name)
    part = final + ".part"
    if await hass.async_add_executor_job(os.path.exists, final):
        raise DownloadError(f"{name} is already in the library")

    for attempt in range(2):
        existing = await hass.async_add_executor_job(lambda: os.path.getsize(part) if os.path.exists(part) else 0)
        headers = {"User-Agent": USER_AGENT}
        if existing:
            headers["Range"] = f"bytes={existing}-"
        try:
            async with session.get(url, headers=headers, timeout=_TIMEOUT) as resp:
                if resp.status == 416 and attempt == 0:  # stale partial file: start over
                    await hass.async_add_executor_job(os.remove, part)
                    continue
                if resp.status not in (200, 206):
                    raise DownloadError(f"Server answered {resp.status}", retryable=resp.status >= 500 or resp.status in (408, 429))
                resumed = resp.status == 206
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
                try:
                    async for chunk in resp.content.iter_chunked(CHUNK):
                        await hass.async_add_executor_job(fh.write, chunk)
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
        actual = await hass.async_add_executor_job(_hash_file, part)
        if actual != expected:
            await hass.async_add_executor_job(os.remove, part)
            raise DownloadError("Checksum mismatch; the partial file was deleted", retryable=True)

    await hass.async_add_executor_job(os.replace, part, final)
    return final
