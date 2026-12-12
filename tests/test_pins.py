"""Saved map pins."""

from __future__ import annotations

import pytest

from .test_panel_api import lib  # noqa: F401 - fixture


async def _ask(ws, **message):
    await ws.send_json_auto_id(message)
    return await ws.receive_json()


async def _pins(ws):
    return (await _ask(ws, type="kiwix/pins"))["result"]["pins"]


async def test_save_change_and_delete(hass_ws_client, lib) -> None:  # noqa: F811
    ws = await hass_ws_client()
    assert await _pins(ws) == []
    saved = (await _ask(ws, type="kiwix/pin_save", name=" Spring ", lat=46.5, lon=7.25, note="filter it"))["result"]["pin"]
    assert (saved["name"], saved["lat"], saved["lon"], saved["note"]) == ("Spring", 46.5, 7.25, "filter it")
    await _ask(ws, type="kiwix/pin_save", name="Hut", lat=1, lon=2)
    await _ask(ws, type="kiwix/pin_save", name="Well", lat=46.5, lon=7.25, pin=saved["id"])
    assert [p["name"] for p in await _pins(ws)] == ["Well", "Hut"]
    await _ask(ws, type="kiwix/pin_delete", pin=saved["id"])
    assert [p["name"] for p in await _pins(ws)] == ["Hut"]


@pytest.mark.parametrize(
    "bad",
    [{"name": "  "}, {"lat": 91}, {"lon": -181}, {"lat": "nan"}, {"name": "x" * 81}, {"pin": "gone"}],
)
async def test_what_is_refused(hass_ws_client, lib, bad) -> None:  # noqa: F811
    ws = await hass_ws_client()
    res = await _ask(ws, **{"type": "kiwix/pin_save", "name": "A", "lat": 1, "lon": 2, **bad})
    assert not res["success"]
    assert await _pins(ws) == []


async def test_only_an_admin_sees_the_pins(hass_ws_client, hass_read_only_access_token, lib) -> None:  # noqa: F811
    ws = await hass_ws_client(access_token=hass_read_only_access_token)
    assert not (await _ask(ws, type="kiwix/pins"))["success"]
