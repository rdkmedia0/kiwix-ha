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

PAGES = {"Mercury": MERCURY, "Venus": "<p>Venus is the second planet from the Sun.</p>"}


@pytest.fixture
def default_dir(tmp_path: Path):
    """Stand-in for /share/kiwix: its parent exists, the folder itself does not yet."""
    path = tmp_path / "kiwix"
    with patch("custom_components.kiwix.storage.DEFAULT_SOURCE", str(path)), patch(
        "custom_components.kiwix.config_flow.list_mounts", return_value=[]
    ):
        yield path


async def test_flow_defaults_to_and_creates_default_folder(hass: HomeAssistant, default_dir: Path) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    assert default_dir.is_dir()  # created for the user, no manual step
    schema_default = next(iter(result["data_schema"].schema)).default()
    assert schema_default == [str(default_dir)]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_SOURCES: [str(default_dir)]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_SOURCES] == [str(default_dir)]


async def test_flow_accepts_custom_path_under_media(hass: HomeAssistant, default_dir: Path) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SOURCES: [str(default_dir), "/media/usb-disk/zim"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "/media/usb-disk/zim" in result["options"][CONF_SOURCES]


@pytest.mark.parametrize("bad", ["/config/zim", "/media/../config", "/etc", "relative/path"])
async def test_flow_rejects_paths_outside_media_and_share(hass: HomeAssistant, default_dir: Path, bad: str) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_SOURCES: [bad]})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_SOURCES: "invalid_path"}


async def test_empty_sources_fall_back_to_default_and_lookup_works(hass: HomeAssistant, default_dir: Path) -> None:
    default_dir.mkdir()
    _make_zim(default_dir, "planets", PAGES)
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    result = await hass.services.async_call(
        DOMAIN, "lookup", {"query": "smallest planet", "sentences": 2}, blocking=True, return_response=True
    )
    assert result["found"] is True
    assert result["title"] == "Mercury"
    assert result["summary"] == "Mercury is the smallest planet in the Solar System. It is closest to the Sun."
    assert "<" not in result["summary"]


async def test_setup_creates_missing_default_folder(hass: HomeAssistant, default_dir: Path) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(default_dir)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert default_dir.is_dir()


async def test_lookup_not_found(hass: HomeAssistant, default_dir: Path) -> None:
    default_dir.mkdir()
    _make_zim(default_dir, "planets", PAGES)
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(default_dir)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    result = await hass.services.async_call(DOMAIN, "lookup", {"query": "zzzxqv"}, blocking=True, return_response=True)
    assert result["found"] is False


async def test_missing_non_default_source_does_not_fail_setup_or_get_created(hass: HomeAssistant, default_dir: Path) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: ["/media/unplugged"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert not Path("/media/unplugged").exists()


@pytest.mark.parametrize("platform", ["ollama", "llama_cpp", "openai_conversation"])
async def test_any_ai_assistant_can_be_chosen(hass: HomeAssistant, default_dir: Path, platform: str) -> None:
    """Local is the design, but a cloud assistant is the person's choice: it is flagged in the log, not refused."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    from custom_components.kiwix.const import CONF_AI_AGENT  # noqa: PLC0415

    agent = er.async_get(hass).async_get_or_create("conversation", platform, f"{platform}-x", suggested_object_id="agent").entity_id
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_SOURCES: [str(default_dir)], CONF_AI_AGENT: agent})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["options"][CONF_AI_AGENT] == agent
