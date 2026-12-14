"""Keep the stream URL and the persistent login session in sync."""

import asyncio
import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import InvalidAuth, ServiceError, VideoClient
from .const import AUTO_ADD, CONF_CAMERA_ID, DOMAIN, KNOWN, LAST_LOGIN, SELECTED

_LOGGER = logging.getLogger(__name__)


def make_client(hass: HomeAssistant, data: dict[str, Any]) -> VideoClient:
    return VideoClient(
        async_get_clientsession(hass),
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
        data.get(CONF_ACCESS_TOKEN, ""),
        data.get(LAST_LOGIN, 0),
    )


def selected(entry: ConfigEntry) -> dict[str, str]:
    if SELECTED in entry.data:
        return dict(entry.data[SELECTED])
    return {str(entry.data[CONF_CAMERA_ID]): entry.title}


def siblings(hass: HomeAssistant, entry: ConfigEntry) -> list[ConfigEntry]:
    return [
        other
        for other in hass.config_entries.async_entries(DOMAIN)
        if other.entry_id != entry.entry_id
        and other.data[CONF_USERNAME] == entry.data[CONF_USERNAME]
    ]


def shared_client(hass: HomeAssistant, entry: ConfigEntry) -> VideoClient:
    """Older installations can have several entries for the same login."""
    pool = hass.data.setdefault(DOMAIN, {})
    login = entry.data[CONF_USERNAME]
    if login not in pool:
        client = make_client(hass, dict(entry.data))
        client.previous_sessions = {
            token
            for item in siblings(hass, entry)
            if (token := item.data.get(CONF_ACCESS_TOKEN)) and token != client.token
        }
        pool[login] = (client, set())
    client, owners = pool[login]
    owners.add(entry.entry_id)

    @callback
    def release() -> None:
        owners.discard(entry.entry_id)
        if not owners:
            pool.pop(login, None)

    entry.async_on_unload(release)
    return client


class VideoCoordinator(DataUpdateCoordinator[dict[str, str | None]]):
    """Independent stream results and a single account session."""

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
        self.client = shared_client(hass, entry)
        self.catalog: dict[str, str] = {}
        self.names = selected(entry)

    async def _discover(self) -> None:
        try:
            catalog = await self.client.cameras()
        except InvalidAuth:
            raise
        except ServiceError:
            return
        reserved = {key for other in siblings(self.hass, self.entry) for key in selected(other)}
        self.catalog = {k: v for k, v in catalog.items() if k not in reserved}
        if not self.entry.data.get(AUTO_ADD):
            return
        known = set(self.entry.data.get(KNOWN, self.names))
        added = {
            k: v for k, v in self.catalog.items() if k not in known and k not in self.names
        }
        if added:
            self.names.update(added)
            self.hass.config_entries.async_update_entry(
                self.entry,
                data={
                    **self.entry.data,
                    SELECTED: dict(self.names),
                    KNOWN: sorted(known | set(catalog)),
                },
            )

    async def _stream(self, key: str) -> str | None:
        try:
            return await self.client.stream_url(int(key))
        except InvalidAuth:
            raise
        except ServiceError:
            return None

    def save_session(self) -> None:
        if self.catalog:
            while self.client.previous_sessions:
                token = self.client.previous_sessions.pop()
                if token != self.client.token:
                    old = make_client(self.hass, {**self.entry.data, CONF_ACCESS_TOKEN: token})
                    self.hass.async_create_task(old.logout())
        for entry in [self.entry, *siblings(self.hass, self.entry)]:
            if self.client.token != entry.data.get(
                CONF_ACCESS_TOKEN
            ) or self.client.last_login != entry.data.get(LAST_LOGIN):
                self.hass.config_entries.async_update_entry(
                    entry,
                    data={
                        **entry.data,
                        CONF_ACCESS_TOKEN: self.client.token,
                        LAST_LOGIN: self.client.last_login,
                    },
                )

    async def _async_update_data(self) -> dict[str, str | None]:
        try:
            await self._discover()
            keys = list(self.names)
            results = await asyncio.gather(
                *(self._stream(k) for k in keys), return_exceptions=True
            )
            data = {}
            for key, result in zip(keys, results, strict=True):
                if isinstance(result, BaseException):
                    raise result
                data[key] = result
            return data
        except InvalidAuth:
            raise ConfigEntryAuthFailed("Sign in to Beltelecom Video again") from None
        finally:
            self.save_session()


type VideoEntry = ConfigEntry[VideoCoordinator]
