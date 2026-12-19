"""Async client for the Beltelecom Video Control service."""

import asyncio
import base64
import json
import time
from contextlib import suppress
from ipaddress import ip_address
from typing import Any

from aiohttp import ClientError, ClientSession
from yarl import URL

API = "https://myvideo.beltelecom.by/api/v1"
LOGIN_INTERVAL = 600
RENEW_BEFORE = 14 * 86400


class ServiceError(Exception):
    """The service could not complete this request."""


class TemporaryError(ServiceError):
    """A network or server failure eligible for a bounded retry."""


class InvalidAuth(ServiceError):
    """The credentials were rejected."""


class NoStream(ServiceError):
    """There is no playable URL for the requested camera."""


def _expiry(token: str) -> int:
    """Read the expiry hint only. The server validates the token."""
    try:
        payload = token.split(".")[1]
        return int(json.loads(base64.urlsafe_b64decode(payload + "==="))["exp"])
    except (ValueError, IndexError, KeyError, TypeError, OverflowError):
        return 0


def _stream_url(response: Any) -> str:
    if not isinstance(response, list) or not response or not isinstance(response[0], dict):
        raise NoStream
    value = response[0].get("url")
    if not isinstance(value, str) or any(ord(c) < 33 for c in value):
        raise NoStream
    try:
        url = URL(value)
        host = url.host
        if url.scheme != "https" or not host or url.user is not None or not url.port:
            raise NoStream
        try:
            addr = ip_address(host)
        except ValueError:
            if "." not in host or host.lower().rstrip(".").endswith(
                (".local", ".localhost", ".internal")
            ):
                raise NoStream from None
        else:
            if not addr.is_global or addr.is_multicast:
                raise NoStream
    except ValueError:
        raise NoStream from None
    # Preserve the provider's exact signature, including percent encoding.
    return value


class VideoClient:
    """Manage one account session. Never expose signed URLs in errors."""

    def __init__(
        self,
        session: ClientSession,
        username: str,
        password: str,
        token: str = "",
        last_login: float = 0,
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._requests = asyncio.Semaphore(4)
        self.token = token
        self.last_login = last_login
        self._lock = asyncio.Lock()
        self.previous_sessions: set[str] = set()

    async def _request(self, endpoint: str, data: dict[str, Any], token: str = "") -> Any:
        headers = {"Accept": "application/json", "User-Agent": "HomeAssistant-Beltelecom/1.2"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            async with (
                asyncio.timeout(20),
                (self._session.get if endpoint == "cameras" else self._session.post)(
                    f"{API}/{endpoint}",
                    **({"params": data} if endpoint == "cameras" else {"json": data}),
                    headers=headers,
                    allow_redirects=False,
                ) as response,
            ):
                if response.status == 401 or (endpoint == "token" and response.status == 403):
                    raise InvalidAuth
                if response.status == 403 and endpoint == "cameras/video":
                    raise NoStream
                if (
                    endpoint == "cameras/video"
                    and response.status in (500, 502, 503, 504)
                    and "Retry-After" not in response.headers
                ):
                    raise TemporaryError
                if not 200 <= response.status < 300:
                    raise ServiceError
                if endpoint == "logout":
                    return None
                return await response.json(content_type=None)
        except (ClientError, TimeoutError):
            if endpoint == "cameras/video":
                raise TemporaryError from None
            raise ServiceError from None
        except (ValueError, LookupError):
            raise ServiceError from None

    async def adopt(self, authenticated: "VideoClient") -> None:
        """Keep existing listeners on the same client after reauthentication."""
        async with self._lock:
            self._password = authenticated._password
            self.token = authenticated.token
            self.last_login = authenticated.last_login

    async def logout(self) -> None:
        """Best-effort cleanup of this integration's session."""
        if self.token:
            with suppress(ServiceError):
                await self._request("logout", {}, self.token)
            self.token = ""

    async def _login(self) -> None:
        self.last_login = time.time()
        result = await self._request(
            "token", {"login": self._username, "password": self._password}
        )
        if not isinstance(result, dict):
            raise ServiceError
        token = result.get("access_token") or result.get("token")
        if (
            not isinstance(token, str)
            or not token
            or not token.isprintable()
            or not token.isascii()
        ):
            raise ServiceError
        previous, self.token = self.token, token
        if previous and previous != token:
            with suppress(ServiceError):
                await self._request("logout", {}, previous)

    async def _authorized(self, endpoint: str, data: dict[str, Any]) -> Any:
        async with self._lock:
            now = time.time()
            exp = _expiry(self.token)
            can_login = now - self.last_login >= LOGIN_INTERVAL
            renew = exp and exp - now <= min(RENEW_BEFORE, max(60, (exp - self.last_login) / 5))
            refreshed = False
            if not self.token or (renew and can_login):
                if not can_login:
                    raise ServiceError
                await self._login()
                refreshed = True
            token = self.token
        try:
            return await self._request(endpoint, data, token)
        except InvalidAuth:
            async with self._lock:
                if token == self.token:
                    if refreshed:
                        raise
                    if time.time() - self.last_login < LOGIN_INTERVAL:
                        raise ServiceError from None
                    await self._login()
                token = self.token
            return await self._request(endpoint, data, token)

    async def stream_url(self, camera_id: int) -> str:
        async with self._requests:
            return _stream_url(
                await self._authorized(
                    "cameras/video", {"cameras": [{"id": camera_id}], "source": "hls"}
                )
            )

    async def cameras(self) -> dict[str, str]:
        """Follow numeric pages only, never send credentials to a response URL."""
        cameras = {}
        for page in range(1, 101):
            result = await self._authorized("cameras", {"page": page, "per_page": 100})
            if not isinstance(result, dict) or not isinstance(result.get("data"), list):
                raise ServiceError
            before = len(cameras)
            for item in result["data"]:
                if not isinstance(item, dict):
                    raise ServiceError
                key = str(item.get("id", ""))
                if not (key.isascii() and key.isdecimal() and len(key) <= 18 and int(key) > 0):
                    raise ServiceError
                key = str(int(key))
                name = item.get("name") or item.get("title")
                cameras[key] = (
                    name.strip() if isinstance(name, str) and name.strip() else f"Camera {key}"
                )
            meta = result.get("meta") or result
            links = result.get("links") or {}
            if not isinstance(meta, dict) or not isinstance(links, dict):
                raise ServiceError
            try:
                if int(meta.get("current_page", page)) != page:
                    raise ServiceError
                more = (
                    bool(links.get("next") or result.get("next_page_url"))
                    or int(meta.get("last_page", page)) > page
                    or int(meta.get("total", 0)) > len(cameras)
                )
            except (ValueError, TypeError, OverflowError):
                raise ServiceError from None
            if result["data"] and len(cameras) == before:
                raise ServiceError
            if not more:
                return cameras
            if not result["data"]:
                raise ServiceError
        raise ServiceError
