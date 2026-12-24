"""Serve the bundled card once per Core process, independently of account data."""

import asyncio
import json
import logging
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_PATH = f"/{DOMAIN}/live-card.js"
_STATE = f"{DOMAIN}_card"


def _version() -> str:
    return json.loads(Path(__file__).with_name("manifest.json").read_text())["version"]


class _Card:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.url: str | None = None
        self.users = 0


async def async_register(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Do not require a frontend for server-only installations."""
    if "frontend" not in hass.config.components:
        return
    try:
        from homeassistant.components import frontend
        from homeassistant.components.http import StaticPathConfig

        state = hass.data.setdefault(_STATE, _Card())
        async with state.lock:
            if state.url is None:
                version = await hass.async_add_executor_job(_version)
                path = Path(__file__).with_name("live-card.js")
                await hass.http.async_register_static_paths(
                    [StaticPathConfig(_PATH, str(path), False)]
                )
                state.url = f"{_PATH}?v={version}"
            if not state.users:
                frontend.add_extra_js_url(hass, state.url)
            state.users += 1

        @callback
        def release() -> None:
            state.users -= 1
            if not state.users and state.url:
                frontend.remove_extra_js_url(hass, state.url)

        entry.async_on_unload(release)
    except Exception:
        _LOGGER.exception(
            "Cannot register Beltelecom Live. Standard camera cards remain available"
        )
