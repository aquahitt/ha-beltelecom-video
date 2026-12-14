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
    """Manage one camera session. Never expose signed URLs in errors."""

    def __init__(
        self,
        session: ClientSession,
        username: str,
        password: str,
        camera_id: int,
        token: str = "",
        last_login: float = 0,
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._camera_id = camera_id
        self.token = token
        self.last_login = last_login
        self._lock = asyncio.Lock()

    async def _post(self, endpoint: str, data: dict[str, Any], token: str = "") -> Any:
        headers = {"Accept": "application/json", "User-Agent": "HomeAssistant-Beltelecom/1.0"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            async with (
                asyncio.timeout(20),
                self._session.post(
                    f"{API}/{endpoint}", json=data, headers=headers, allow_redirects=False
                ) as response,
            ):
                if response.status == 401 or (endpoint == "token" and response.status == 403):
                    raise InvalidAuth
                if response.status == 403 and endpoint == "cameras/video":
                    raise NoStream
                if not 200 <= response.status < 300:
                    raise ServiceError
                if endpoint == "logout":
                    return None
                return await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError, LookupError):
            raise ServiceError from None

    async def logout(self) -> None:
        """Best-effort cleanup of this integration's session."""
        if self.token:
            with suppress(ServiceError):
                await self._post("logout", {}, self.token)
            self.token = ""

    async def _login(self) -> None:
        self.last_login = time.time()
        result = await self._post(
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
                await self._post("logout", {}, previous)

    async def _video(self) -> str:
        result = await self._post(
            "cameras/video", {"cameras": [{"id": self._camera_id}], "source": "hls"}, self.token
        )
        return _stream_url(result)

    async def stream_url(self) -> str:
        """Refresh ahead of expiry and retry an unauthorized request only once."""
        async with self._lock:
            now = time.time()
            exp = _expiry(self.token)
            can_login = now - self.last_login >= LOGIN_INTERVAL
            # Short-lived tokens must not cause a fresh login every poll.
            renew = exp and exp - now <= min(RENEW_BEFORE, max(60, (exp - self.last_login) / 5))
            if not self.token or (renew and can_login):
                if not can_login:
                    raise ServiceError
                await self._login()
                return await self._video()
            try:
                return await self._video()
            except InvalidAuth:
                if not can_login:
                    raise ServiceError from None
            await self._login()
            return await self._video()
