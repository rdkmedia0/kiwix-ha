"""Config flow and kiwix.lookup against a real HA core."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kiwix.const import CONF_SOURCES, DOMAIN

from .test_library import MERCURY, _make_zim


@pytest.fixture
def zim_dir(tmp_path: Path) -> Path:
    _make_zim(tmp_path, "planets", {"Mercury": MERCURY, "Venus": "<p>Venus is the second planet from the Sun.</p>"})
    return tmp_path


async def test_flow_lists_mounts_and_creates_entry(hass: HomeAssistant, zim_dir: Path) -> None:
    with patch("custom_components.kiwix.config_flow.list_mounts", return_value=[(str(zim_dir), 5_000_000_000)]):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_SOURCES: [str(zim_dir)]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_SOURCES] == [str(zim_dir)]


async def test_flow_works_with_no_storage(hass: HomeAssistant) -> None:
    with patch("custom_components.kiwix.config_flow.list_mounts", return_value=[]):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        assert "No storage found" in result["description_placeholders"]["storage_help"]
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_SOURCES] == []


async def test_lookup_returns_opening_sentences(hass: HomeAssistant, zim_dir: Path) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(zim_dir)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.services.async_call(
        DOMAIN, "lookup", {"query": "smallest planet", "sentences": 2}, blocking=True, return_response=True
    )
    assert result["found"] is True
    assert result["title"] == "Mercury"
    assert result["summary"] == "Mercury is the smallest planet in the Solar System. It is closest to the Sun."
    assert "<" not in result["summary"]


async def test_lookup_not_found(hass: HomeAssistant, zim_dir: Path) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(zim_dir)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    result = await hass.services.async_call(
        DOMAIN, "lookup", {"query": "zzzxqv"}, blocking=True, return_response=True
    )
    assert result["found"] is False


async def test_lookup_with_missing_source_does_not_fail_setup(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: ["/media/unplugged"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
