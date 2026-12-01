"""Catalog parsing and the downloader, against mocked HTTP."""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import patch

import pytest
import yarl
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.kiwix.catalog import parse_feed
from custom_components.kiwix.const import CONF_SOURCES, DOMAIN, USER_AGENT
from custom_components.kiwix.downloader import DownloadError, async_download, filename_from_url

from .test_library import MERCURY, _make_zim

URL = "https://dl.example.org/zim/planets_2026-12.zim"
FEED = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>Best of Wikipedia</title><updated>2026-09-14T00:00:00Z</updated>
    <summary>Top articles</summary><name>wikipedia_en_top</name>
    <link rel="http://opds-spec.org/acquisition/open-access" type="application/x-zim"
          href="https://lb.download.kiwix.org/zim/wikipedia/wikipedia_en_top_mini_2026-09.zim.meta4" length="296858624" />
  </entry>
  <entry><title>No link</title><name>x</name></entry>
</feed>"""


def test_parse_feed() -> None:
    (e,) = parse_feed(FEED)
    assert e.title == "Best of Wikipedia" and e.name == "wikipedia_en_top"
    assert e.url.endswith("wikipedia_en_top_mini_2026-09.zim")  # .meta4 stripped
    assert e.size_bytes == 296858624


@pytest.mark.parametrize(
    "bad", ["http://a.org/x.zim", "https://a.org/x.exe", "https://a.org/../x.zim.sh", "https://a.org/", "ftp://a.org/x.zim"]
)
def test_filename_rejects_bad_urls(bad: str) -> None:
    with pytest.raises(DownloadError):
        filename_from_url(bad)


def test_filename_ok() -> None:
    assert filename_from_url(URL) == "planets_2026-12.zim"


@pytest.fixture
def payload() -> bytes:
    return bytes(range(256)) * 4096  # 1 MiB


def _mock_server(mocker: AiohttpClientMocker, payload: bytes, folder: Path, sha: str | None = None) -> None:
    """Serve `payload`. The mock does not pass request headers to side_effect, so a leftover
    .part file stands in for 'the client sent a Range header' (the test asserts the header
    separately through mock_calls)."""
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

    sha = sha or hashlib.sha256(payload).hexdigest()
    part = folder / "planets_2026-12.zim.part"

    async def serve(method, url, data):
        start = part.stat().st_size if part.exists() else 0
        body = payload[start:]
        return AiohttpClientMockResponse(
            "GET", yarl.URL(URL), status=206 if start else 200, response=body, headers={"Content-Length": str(len(body))}
        )

    mocker.get(URL, side_effect=serve)
    mocker.get(URL + ".sha256", text=f"{sha}  planets_2026-12.zim\n")


async def test_download_verifies_and_moves(hass: HomeAssistant, aioclient_mock, tmp_path: Path, payload: bytes) -> None:
    _mock_server(aioclient_mock, payload, tmp_path)
    seen: list[tuple[int, int]] = []
    final = await async_download(hass, async_get_clientsession(hass), URL, str(tmp_path), lambda d, t: seen.append((d, t)))
    assert Path(final).read_bytes() == payload
    assert not (tmp_path / "planets_2026-12.zim.part").exists()
    assert seen[-1] == (len(payload), len(payload))


async def test_download_resumes_partial(hass: HomeAssistant, aioclient_mock, tmp_path: Path, payload: bytes) -> None:
    _mock_server(aioclient_mock, payload, tmp_path)
    (tmp_path / "planets_2026-12.zim.part").write_bytes(payload[:300_000])
    final = await async_download(hass, async_get_clientsession(hass), URL, str(tmp_path))
    assert Path(final).read_bytes() == payload
    assert aioclient_mock.mock_calls[0][3]["Range"] == "bytes=300000-"
    # every request to Kiwix's servers names this project
    assert all("kiwix-ha" in call[3]["User-Agent"] for call in aioclient_mock.mock_calls)
    assert all(call[3]["User-Agent"] == USER_AGENT for call in aioclient_mock.mock_calls)


async def test_download_checksum_mismatch_deletes_partial(hass: HomeAssistant, aioclient_mock, tmp_path: Path, payload: bytes) -> None:
    _mock_server(aioclient_mock, payload, tmp_path, sha="0" * 64)
    with pytest.raises(DownloadError, match="Checksum"):
        await async_download(hass, async_get_clientsession(hass), URL, str(tmp_path))
    assert list(tmp_path.iterdir()) == []


async def test_download_refuses_when_disk_too_small(hass: HomeAssistant, aioclient_mock, tmp_path: Path, payload: bytes) -> None:
    _mock_server(aioclient_mock, payload, tmp_path)
    with patch("custom_components.kiwix.downloader._free_bytes", return_value=1000), pytest.raises(DownloadError, match="free space"):
        await async_download(hass, async_get_clientsession(hass), URL, str(tmp_path))
    assert list(tmp_path.iterdir()) == []


async def test_download_refuses_existing_file(hass: HomeAssistant, aioclient_mock, tmp_path: Path, payload: bytes) -> None:
    (tmp_path / "planets_2026-12.zim").write_bytes(b"x")
    with pytest.raises(DownloadError, match="already"):
        await async_download(hass, async_get_clientsession(hass), URL, str(tmp_path))


async def test_download_action_end_to_end(hass: HomeAssistant, aioclient_mock, tmp_path: Path) -> None:
    """The action starts a background download, then the new book is searchable."""
    src = tmp_path / "src"
    src.mkdir()
    zim = _make_zim(src, "planets_2026-12", {"Mercury": MERCURY})
    lib = tmp_path / "lib"
    lib.mkdir()
    _mock_server(aioclient_mock, zim.read_bytes(), lib)
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(lib)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    events: list[dict] = []
    hass.bus.async_listen("kiwix_download_finished", lambda e: events.append(dict(e.data)))
    result = await hass.services.async_call(DOMAIN, "download", {"url": URL}, blocking=True, return_response=True)
    assert result == {"started": True, "file": "planets_2026-12.zim", "folder": str(lib)}
    await hass.async_block_till_done(wait_background_tasks=True)

    assert events == [{"file": "planets_2026-12.zim", "ok": True, "error": ""}]
    found = await hass.services.async_call(DOMAIN, "lookup", {"query": "smallest planet"}, blocking=True, return_response=True)
    assert found["found"] is True and found["title"] == "Mercury"


async def test_download_action_rejects_foreign_folder_and_bad_url(hass: HomeAssistant, tmp_path: Path) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(tmp_path)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    with pytest.raises(ServiceValidationError, match="not one of the library folders"):
        await hass.services.async_call(DOMAIN, "download", {"url": URL, "folder": "/config"}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "download", {"url": "http://x.org/a.zim"}, blocking=True)
