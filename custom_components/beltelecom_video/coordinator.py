"""Keep the stream URL and the persistent login session in sync."""

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import InvalidAuth, NoStream, ServiceError, VideoClient
from .const import CONF_CAMERA_ID, DOMAIN, LAST_LOGIN

_LOGGER = logging.getLogger(__name__)


def make_client(hass: HomeAssistant, data: dict[str, Any]) -> VideoClient:
    return VideoClient(
        async_get_clientsession(hass),
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
        data[CONF_CAMERA_ID],
        data.get(CONF_ACCESS_TOKEN, ""),
        data.get(LAST_LOGIN, 0),
    )


class VideoCoordinator(DataUpdateCoordinator[str]):
    """One refresh task for the camera, independent of the number of viewers."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=10),
            always_update=False,
        )
        self.entry = entry
        self.client = make_client(hass, dict(entry.data))

    async def _async_update_data(self) -> str:
        try:
            return await self.client.stream_url()
        except InvalidAuth:
            raise ConfigEntryAuthFailed("Sign in to Beltelecom Video again") from None
        except NoStream:
            raise UpdateFailed("Camera stream unavailable") from None
        except ServiceError:
            raise UpdateFailed("Could not refresh the stream") from None
        finally:
            if self.client.token != self.entry.data.get(
                CONF_ACCESS_TOKEN
            ) or self.client.last_login != self.entry.data.get(LAST_LOGIN):
                self.hass.config_entries.async_update_entry(
                    self.entry,
                    data={
                        **self.entry.data,
                        CONF_ACCESS_TOKEN: self.client.token,
                        LAST_LOGIN: self.client.last_login,
                    },
                )


type VideoEntry = ConfigEntry[VideoCoordinator]
