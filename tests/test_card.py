"""Lifecycle of the optional card, independent of camera polling."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant

from custom_components.beltelecom_video import card


async def test_card_setup(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    http = Mock()
    http.async_register_static_paths = AsyncMock()
    hass.http = http
    entries = [Mock(), Mock()]
    await card.async_register(hass, entries[0])
    http.async_register_static_paths.assert_not_called()
    hass.config.components.add("frontend")
    manager = frontend.UrlManager(Mock(), [])
    hass.data[frontend.DATA_EXTRA_MODULE_URL] = manager
    http.async_register_static_paths.side_effect = OSError
    await card.async_register(hass, entries[0])
    assert not manager.urls
    http.async_register_static_paths.reset_mock(side_effect=True)
    await asyncio.gather(*(card.async_register(hass, entry) for entry in entries))
    http.async_register_static_paths.assert_awaited_once()
    (path,) = http.async_register_static_paths.await_args.args[0]
    assert Path(path.path) == Path(card.__file__).with_name("live-card.js")
    version = json.loads(Path(card.__file__).with_name("manifest.json").read_text())["version"]
    assert manager.urls == {f"{path.url_path}?v={version}"}
    entries[0].async_on_unload.call_args.args[0]()
    assert manager.urls
    entries[1].async_on_unload.call_args.args[0]()
    assert not manager.urls
    await card.async_register(hass, entries[1])
    assert manager.urls
    http.async_register_static_paths.assert_awaited_once()
