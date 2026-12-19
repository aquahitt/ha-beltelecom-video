"""Keep the stream URL and the persistent login session in sync."""

import asyncio
import logging
from datetime import timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any
from weakref import WeakValueDictionary

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import InvalidAuth, NoStream, ServiceError, TemporaryError, VideoClient
from .const import AUTO_ADD, CONF_CAMERA_ID, DOMAIN, KNOWN, LAST_LOGIN, SELECTED

if TYPE_CHECKING:
    from homeassistant.components.stream import Stream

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
        self.catalog_status = "unknown"
        self.status: dict[str, str] = {}
        self.previews: dict[str, str] = {}
        self.streams: WeakValueDictionary[str, Stream] = WeakValueDictionary()
        self.source_changes = 0
        self.source_recoveries = 0
        self.full_refreshes = 0
        self._full_due = 0.0
        self._retry: dict[str, tuple[float, int]] = {}

    @property
    def pending_retries(self) -> int:
        return len(self._retry)

    async def async_catalog(self) -> dict[str, str]:
        """Read a fresh selection without starting or changing any streams."""
        try:
            catalog = await self.client.cameras()
        finally:
            self.save_session()
        reserved = {key for other in siblings(self.hass, self.entry) for key in selected(other)}
        return {k: v for k, v in catalog.items() if k not in reserved}

    async def _discover(self) -> None:
        try:
            self.catalog = await self.async_catalog()
            self.catalog_status = "ok" if self.catalog else "empty"
        except InvalidAuth:
            raise
        except ServiceError:
            self.catalog_status = "error"
            self.catalog = {}
            return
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
                    KNOWN: sorted(known | set(self.catalog)),
                },
            )

    async def _stream(self, key: str) -> str | None:
        delay = self._retry.pop(key, (0, 30))[1]
        try:
            url = await self.client.stream_url(int(key))
        except InvalidAuth:
            raise
        except TemporaryError:
            self.status[key] = "temporary_error"
            delay = min(240, delay * 2)
            self._retry[key] = (monotonic() + delay, delay)
        except NoStream:
            self.status[key] = "no_stream"
        except ServiceError:
            self.status[key] = "error"
        else:
            self.status[key] = "ok"
            return url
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
            # Core rounds scheduled callbacks to the nearest second.
            now = monotonic() + 1
            keys = [key for key, (due, _) in self._retry.items() if due <= now]
            full = not keys or now >= self._full_due
            if full:
                await self._discover()
                keys = list(self.names)
                self._retry.clear()

            data = dict(self.data or {})
            remaining = len(keys)

            async def refresh(key: str) -> None:
                nonlocal remaining
                source = await self._stream(key)
                if source != data.get(key):
                    self.previews.pop(key, None)
                    if source and key in data:
                        if data[key]:
                            self.source_changes += 1
                        else:
                            self.source_recoveries += 1
                data[key] = source
                remaining -= 1
                # Publish intermediate snapshots without rescheduling Core's timer.
                if remaining and self.data is not None and self.data.get(key) != data[key]:
                    self.data = dict(data)
                    self.async_update_listeners()

            results = await asyncio.gather(*(refresh(k) for k in keys), return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result
            finished = monotonic()
            if full:
                self.full_refreshes += 1
                self._full_due = finished + 600
            next_due = min([self._full_due, *(due for due, _ in self._retry.values())])
            self.update_interval = timedelta(seconds=max(1, next_due - finished))
            return data
        except InvalidAuth:
            self._retry.clear()
            self.update_interval = timedelta(minutes=10)
            raise ConfigEntryAuthFailed("Sign in to Beltelecom Video again") from None
        finally:
            self.save_session()


type VideoEntry = ConfigEntry[VideoCoordinator]
