"""Beltelecom Video for Home Assistant."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .card import async_register
from .coordinator import VideoCoordinator, VideoEntry, make_client, siblings

PLATFORMS = [Platform.CAMERA]


async def async_setup_entry(hass: HomeAssistant, entry: VideoEntry) -> bool:
    """Start polling before exposing the camera."""
    coordinator = VideoCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_register(hass, entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VideoEntry) -> bool:
    """Unload the camera and retain the session across restarts."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: VideoEntry) -> None:
    """Release this session on explicit removal only."""
    if siblings(hass, entry):
        return
    await make_client(hass, dict(entry.data)).logout()
