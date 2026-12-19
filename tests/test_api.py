"""Contract tests. All requests terminate in a local double."""

import asyncio
import base64
import json
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.beltelecom_video.api import (
    API,
    InvalidAuth,
    NoStream,
    ServiceError,
    VideoClient,
)

URL = "https://video.example.org/live.m3u8?sig=test%2Bonly"
VIDEO = [{"url": URL}]


def response(status, data=None):
    resp = MagicMock(status=status)
    resp.json = AsyncMock(return_value=data)
    resp.__aenter__.return_value = resp
    return resp


def client(*responses, token="", last_login=0):
    session = MagicMock()
    session.post.side_effect = responses
    return VideoClient(session, "demo", "example", token, last_login), session.post


@pytest.mark.parametrize("key", ["access_token", "token"])
async def test_initial_login_and_reuse(key):
    api, post = client(
        response(200, {key: "first"}), response(200, VIDEO), response(200, VIDEO)
    )
    assert await asyncio.gather(api.stream_url(42), api.stream_url(42)) == [URL, URL]
    auth, video, again = post.call_args_list
    assert auth.args == (API + "/token",)
    assert auth.kwargs["json"] == {"login": "demo", "password": "example"}
    assert auth.kwargs["allow_redirects"] is False
    assert video == again
    assert video.args == (API + "/cameras/video",)
    assert video.kwargs["headers"]["Authorization"] == "Bearer first"
    assert video.kwargs["json"] == {"cameras": [{"id": 42}], "source": "hls"}


async def test_rotate_after_401_and_release_previous():
    api, post = client(
        response(401),
        response(200, {"token": "new"}),
        response(204),
        response(200, VIDEO),
        token="old",
    )
    assert await api.stream_url(42) == URL
    assert api.token == "new"
    logout = post.call_args_list[2]
    assert logout.args == (API + "/logout",)
    assert logout.kwargs["headers"]["Authorization"] == "Bearer old"


async def test_no_infinite_retry():
    api, post = client(
        response(401),
        response(200, {"token": "new"}),
        response(204),
        response(401),
        token="old",
    )
    with pytest.raises(InvalidAuth):
        await api.stream_url(42)
    assert post.call_count == 4


async def test_proactive_renewal_and_failed_logout():
    payload = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 30}).encode()).decode()
    api, post = client(
        response(200, {"token": "new"}),
        response(502),
        response(200, VIDEO),
        token=f"header.{payload}.sig",
    )
    assert await api.stream_url(42) == URL
    assert post.call_args_list[0].args == (API + "/token",)


async def test_login_backoff():
    api, post = client(response(401), token="old", last_login=time.time())
    with pytest.raises(ServiceError) as exc:
        await api.stream_url(42)
    assert not isinstance(exc.value, InvalidAuth)
    assert post.call_count == 1


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        [],
        [None],
        [{"url": 123}],
        [{"url": "http://video.example.org"}],
        [{"url": "file:///tmp/demo"}],
        [{"url": "https://127.0.0.1/"}],
        [{"url": "https://user@video.example.org"}],
        [{"url": "https://example.org/a\nb"}],
    ],
)
async def test_unusable_response(data):
    api, _ = client(response(200, data), token="ok")
    with pytest.raises(NoStream):
        await api.stream_url(42)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, InvalidAuth),
        (403, InvalidAuth),
        (429, ServiceError),
        (500, ServiceError),
        (302, ServiceError),
    ],
)
async def test_login_errors_do_not_expose_body(status, error):
    api, _ = client(response(status, {"sensitive": "private"}))
    with pytest.raises(error) as exc:
        await api.stream_url(42)
    assert "private" not in str(exc.value)


async def test_timeout_and_backoff():
    api, post = client(TimeoutError("private"))
    for _ in range(2):
        with pytest.raises(ServiceError) as exc:
            await api.stream_url(42)
        assert "private" not in str(exc.value)
    assert post.call_count == 1


async def test_discovery_uses_numeric_pages_and_shared_token():
    api, post = client(
        response(200, {"token": "shared"}), response(200, VIDEO), response(200, VIDEO)
    )
    api._session.get.side_effect = [
        response(200, {"data": [{"id": 42, "name": "A"}], "meta": {"last_page": 2}}),
        response(200, {"data": [{"id": 57, "name": "B"}]}),
    ]
    assert await api.cameras() == {"42": "A", "57": "B"}
    assert [c.kwargs["params"]["page"] for c in api._session.get.call_args_list] == [1, 2]
    await asyncio.gather(api.stream_url(42), api.stream_url(57))
    assert post.call_count == 3
    assert [c.kwargs["json"]["cameras"][0]["id"] for c in post.call_args_list[1:]] == [42, 57]


async def test_duplicate_page_rejected():
    api, _ = client(token="shared")
    api._session.get.return_value = response(200, {"data": [{"id": 42}], "total": 2})
    with pytest.raises(ServiceError):
        await api.cameras()


async def test_overlapping_unauthorized_requests_share_one_login():
    api, _ = client(token="old")
    barrier = asyncio.Barrier(2)
    calls = []

    async def request(endpoint, data, token=""):
        calls.append(endpoint)
        if endpoint == "token":
            return {"token": "new"}
        if endpoint == "logout":
            return None
        if token == "old":
            await barrier.wait()
            raise InvalidAuth
        assert token == "new"
        return VIDEO

    api._request = request
    assert await asyncio.gather(api.stream_url(7), api.stream_url(8)) == [URL, URL]
    assert calls.count("token") == calls.count("logout") == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"data": [{"id": 1}, None]},
        {"data": [{"id": 1}, {"id": "x"}]},
        {"data": [{"id": 1}], "meta": {"current_page": 2}},
    ],
)
async def test_invalid_catalog_page(bad):
    api, _ = client(token="shared")
    api._session.get.return_value = response(200, bad)
    with pytest.raises(ServiceError):
        await api.cameras()


@pytest.mark.parametrize(
    ("status", "headers", "retry"),
    [
        (403, {}, False),
        (429, {}, False),
        (503, {"Retry-After": "900"}, False),
        (503, {}, True),
        (502, {}, True),
        (500, {}, True),
        (504, {}, True),
    ],
)
async def test_video_retry_classification(status, headers, retry):
    from custom_components.beltelecom_video.api import TemporaryError

    failure = response(status)
    failure.headers = headers
    api, post = client(failure, token="shared")
    with pytest.raises(ServiceError) as error:
        await api.stream_url(42)
    assert isinstance(error.value, TemporaryError) is retry
    assert post.call_count == 1
