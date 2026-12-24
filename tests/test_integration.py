"""Test the integration against Home Assistant classes without a live account."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.camera import CameraEntityFeature
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_PASSWORD, CONF_USERNAME

from custom_components.beltelecom_video import async_remove_entry, async_unload_entry
from custom_components.beltelecom_video.api import InvalidAuth, ServiceError
from custom_components.beltelecom_video.camera import VideoCamera
from custom_components.beltelecom_video.config_flow import BeltelecomFlow
from custom_components.beltelecom_video.const import CONF_CAMERA_ID, LAST_LOGIN


def camera():
    coordinator = SimpleNamespace(
        names={"42": "Demo"},
        previews={},
        streams={},
        data={"42": "https://example.org/a"},
        last_update_success=True,
    )
    entry = SimpleNamespace(
        data={CONF_CAMERA_ID: 42}, runtime_data=coordinator, title="Demo", unique_id="42"
    )
    return VideoCamera(entry, "42")


async def test_camera_and_stream_rotation():
    entity = camera()
    assert entity.supported_features == CameraEntityFeature.STREAM
    assert entity.unique_id == "42"
    assert entity.available
    assert entity.name == "Demo"
    assert await entity.stream_source() == entity.coordinator.data["42"]
    entity.stream = MagicMock(source=entity.coordinator.data["42"], available=True)
    entity.stream.update_source.side_effect = lambda url: setattr(entity.stream, "source", url)
    entity.stream.async_get_image = AsyncMock(return_value=b"still")
    with patch.object(entity, "async_write_ha_state"):
        entity._handle_coordinator_update()
        entity.stream.update_source.assert_not_called()
        entity.coordinator.data["42"] = "https://example.org/b"
        entity._handle_coordinator_update()
        entity.stream.update_source.assert_called_once_with(entity.coordinator.data["42"])
    assert await entity.async_camera_image(640, 360) == b"still"
    entity.stream.async_get_image.assert_awaited_once_with(width=640, height=360)
    entity.coordinator.last_update_success = False
    assert not entity.available
    assert await entity.stream_source() is None
    assert await entity.async_camera_image() is None


@pytest.mark.parametrize(
    ("err", "code"),
    [(ServiceError, "cannot_connect"), (InvalidAuth, "invalid_auth")],
)
async def test_setup_releases_session_on_error(err, code):
    flow = BeltelecomFlow()
    flow.hass = MagicMock()
    with patch("custom_components.beltelecom_video.config_flow.make_client") as make:
        client = make.return_value
        client.cameras = AsyncMock(side_effect=err)
        client.logout = AsyncMock()
        assert await flow._connect({}) == code
        client.logout.assert_awaited_once()


async def test_setup_never_persists_hls():
    flow = BeltelecomFlow()
    flow.hass = MagicMock()
    data = {CONF_CAMERA_ID: 42, CONF_USERNAME: "demo", CONF_PASSWORD: "example"}
    with patch("custom_components.beltelecom_video.config_flow.make_client") as make:
        client = make.return_value
        client.cameras = AsyncMock(return_value={"42": "Двор"})
        client.token = "opaque"
        client.last_login = 1
        assert await flow._connect(data) is None
        data = flow._data
        assert data[CONF_ACCESS_TOKEN] == "opaque"
        assert data[LAST_LOGIN] == 1
        assert "not-saved" not in str(data)


async def test_logout_on_removal_only():
    hass, entry = MagicMock(), MagicMock()
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    with patch("custom_components.beltelecom_video.make_client") as make:
        make.return_value.logout = AsyncMock()
        assert await async_unload_entry(hass, entry)
        make.assert_not_called()
        await async_remove_entry(hass, entry)
        make.return_value.logout.assert_awaited_once()


async def test_first_preview_reuses_stream():
    entity = camera()

    async def get_image(*, width, height, wait_for_next_keyframe=False):
        assert (width, height) == (640, 360)
        if wait_for_next_keyframe:
            assert entity.coordinator.previews["42"] == "waiting"
            return b"jpeg"
        return None

    stream = MagicMock()
    stream.async_get_image = AsyncMock(side_effect=get_image)
    with patch.object(entity, "async_create_stream", return_value=stream) as create:
        assert await entity.async_camera_image(640, 360) == b"jpeg"
        create.assert_awaited_once()
    assert stream.async_get_image.await_count == 2
    assert entity.coordinator.previews["42"] == "ok"


@pytest.mark.parametrize("cancel", [False, True])
async def test_preview_wait_is_bounded_and_cancellable(cancel):
    entity = camera()
    waiting = asyncio.Event()

    async def get_image(**kwargs):
        if kwargs.get("wait_for_next_keyframe"):
            waiting.set()
            await asyncio.Event().wait()
        return None

    stream = MagicMock()
    stream.async_get_image = get_image
    with (
        patch.object(entity, "async_create_stream", return_value=stream),
        patch(
            "custom_components.beltelecom_video.camera.PREVIEW_TIMEOUT",
            1 if cancel else 0.03,
            create=True,
        ),
    ):
        task = asyncio.create_task(entity.async_camera_image())
        await asyncio.wait_for(waiting.wait(), timeout=2)
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert "42" not in entity.coordinator.previews
        else:
            assert await asyncio.wait_for(task, timeout=2) is None
            assert entity.coordinator.previews["42"] == "timeout"


async def test_preview_rejects_late_frame():
    entity = camera()

    async def get_image(**kwargs):
        if kwargs.get("wait_for_next_keyframe"):
            entity.coordinator.data["42"] = "new"
            entity.coordinator.previews.clear()
            return b"old"
        return None

    stream = MagicMock()
    stream.async_get_image = get_image
    with patch.object(entity, "async_create_stream", return_value=stream):
        assert await entity.async_camera_image() is None
    assert not entity.coordinator.previews


async def test_preview_decode_error():
    from av.error import InvalidDataError

    entity = camera()
    stream = MagicMock()
    stream.async_get_image = AsyncMock(side_effect=[None, InvalidDataError(1, "private")])
    with patch.object(entity, "async_create_stream", return_value=stream):
        assert await entity.async_camera_image() is None
    assert entity.coordinator.previews == {"42": "decode_error"}


@pytest.mark.parametrize("available,active", [(False, True), (True, False)])
async def test_legacy_rotation_preserves_backoff_and_idle(available, active):
    entity = camera()
    stream = entity.stream = MagicMock(source="old", available=available)
    stream.outputs.return_value = {"hls": object()} if active else {}
    with patch("custom_components.beltelecom_video.camera.LEGACY_STREAM", True, create=True):
        entity._sync_source()
    stream.update_source.assert_not_called()
    assert stream.source == entity.source
