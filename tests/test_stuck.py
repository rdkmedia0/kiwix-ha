"""Large downloads: nothing is read back after the last byte, and unchanged books are not reopened."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from unittest.mock import patch

import pytest
import yarl
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.kiwix import const, downloader
from custom_components.kiwix.downloader import async_download
from custom_components.kiwix.library import ZimLibrary

from .test_download import URL, _mock_server
from .test_library import MERCURY, _make_zim

PART = "planets_2026-12.zim.part"


@pytest.fixture
def payload() -> bytes:
    return bytes(range(256)) * 4096


async def _run(hass: HomeAssistant, folder: Path, checking: list[str] | None = None) -> str:
    note = (lambda: checking.append("part")) if checking is not None else None
    return await async_download(hass, async_get_clientsession(hass), URL, str(folder), None, note)


async def test_fresh_download_is_not_read_back(hass: HomeAssistant, aioclient_mock, tmp_path: Path, payload: bytes) -> None:
    _mock_server(aioclient_mock, payload, tmp_path)
    notes: list[str] = []
    with patch.object(downloader, "_hash_file", side_effect=AssertionError("read back")):
        final = await _run(hass, tmp_path, notes)
    assert Path(final).read_bytes() == payload
    assert notes == []


async def test_resumed_download_is_hashed_from_the_start(hass: HomeAssistant, aioclient_mock, tmp_path: Path, payload: bytes) -> None:
    (tmp_path / PART).write_bytes(payload[:5000])
    _mock_server(aioclient_mock, payload, tmp_path)
    notes: list[str] = []
    final = await _run(hass, tmp_path, notes)
    assert Path(final).read_bytes() == payload
    assert notes == ["part"]


async def test_complete_partial_file_is_kept(hass: HomeAssistant, aioclient_mock, tmp_path: Path, payload: bytes) -> None:
    """Interrupted after the last byte: the server answers 416, and the file must not be fetched again."""
    (tmp_path / PART).write_bytes(payload)

    async def serve(method, url, data):
        return AiohttpClientMockResponse("GET", yarl.URL(URL), status=416, response=b"")

    aioclient_mock.get(URL, side_effect=serve)
    aioclient_mock.get(URL + ".sha256", text=f"{hashlib.sha256(payload).hexdigest()}  planets_2026-12.zim\n")
    final = await _run(hass, tmp_path)
    assert Path(final).read_bytes() == payload
    assert not (tmp_path / PART).exists()


async def test_large_download_is_flushed_as_it_goes(hass: HomeAssistant, aioclient_mock, tmp_path: Path, payload: bytes) -> None:
    _mock_server(aioclient_mock, payload, tmp_path)
    with patch.object(downloader, "FLUSH_BYTES", 1024), patch.object(downloader, "_flush_to_disk") as flush:
        await _run(hass, tmp_path)
    assert flush.called


def test_rescan_keeps_unchanged_books_open(tmp_path: Path) -> None:
    file = _make_zim(tmp_path, "planets", {"Mercury": MERCURY})
    library = ZimLibrary([str(tmp_path)])
    library.rescan()
    first = library._archives["planets"]
    library.rescan()
    assert library._archives["planets"] is first

    os.utime(file, ns=(0, 0))  # replaced by another file of the same name
    library.rescan()
    assert library._archives["planets"] is not first

    file.unlink()
    assert library.rescan() == []


def test_every_action_is_described() -> None:
    """A lost line break once merged two actions in services.yaml, which only showed as a log warning."""
    path = Path(__file__).parents[1] / "custom_components" / "kiwix" / "services.yaml"
    text = path.read_text(encoding="utf-8")
    described = [line.rstrip(":") for line in text.splitlines() if line and not line[0].isspace() and line.endswith(":")]
    declared = {value for name, value in vars(const).items() if name.startswith("SERVICE_")}
    assert sorted(described) == sorted(declared)
