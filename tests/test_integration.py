"""Test the integration against Home Assistant classes without a live account."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.camera import CameraEntityFeature
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_PASSWORD, CONF_USERNAME
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.beltelecom_video import async_remove_entry, async_unload_entry
from custom_components.beltelecom_video.api import InvalidAuth, NoStream, ServiceError
from custom_components.beltelecom_video.camera import VideoCamera
from custom_components.beltelecom_video.config_flow import BeltelecomFlow
from custom_components.beltelecom_video.const import CONF_CAMERA_ID, LAST_LOGIN
from custom_components.beltelecom_video.coordinator import VideoCoordinator


def camera():
    coordinator = SimpleNamespace(data="https://example.org/a", last_update_success=True)
    entry = SimpleNamespace(runtime_data=coordinator, title="Demo", unique_id="42")
    return VideoCamera(entry)


async def test_camera_and_stream_rotation():
    entity = camera()
    assert entity.supported_features == CameraEntityFeature.STREAM
    assert entity.unique_id == "42"
    assert entity.available
    assert entity.name == "Demo"
    assert await entity.stream_source() == entity.coordinator.data
    entity.stream = MagicMock(source=entity.coordinator.data, available=True)
    entity.stream.async_get_image = AsyncMock(return_value=b"still")
    with patch.object(entity, "async_write_ha_state"):
        entity._handle_coordinator_update()
        entity.stream.update_source.assert_not_called()
        entity.coordinator.data = "https://example.org/b"
        entity._handle_coordinator_update()
        entity.stream.update_source.assert_called_once_with(entity.coordinator.data)
    assert await entity.async_camera_image(640, 360) == b"still"
    entity.stream.async_get_image.assert_awaited_once_with(width=640, height=360)
    entity.coordinator.last_update_success = False
    assert not entity.available
    assert await entity.stream_source() is None
    assert await entity.async_camera_image() is None


@pytest.mark.parametrize(
    ("err", "code"),
    [(NoStream, "no_stream"), (ServiceError, "cannot_connect"), (InvalidAuth, "invalid_auth")],
)
async def test_setup_releases_session_on_error(err, code):
    flow = BeltelecomFlow()
    flow.hass = MagicMock()
    with patch("custom_components.beltelecom_video.config_flow.make_client") as make:
        client = make.return_value
        client.stream_url = AsyncMock(side_effect=err)
        client.logout = AsyncMock()
        assert await flow._validate({}) == code
        client.logout.assert_awaited_once()


async def test_setup_never_persists_hls():
    flow = BeltelecomFlow()
    flow.hass = MagicMock()
    data = {CONF_CAMERA_ID: 42, CONF_USERNAME: "demo", CONF_PASSWORD: "example"}
    with patch("custom_components.beltelecom_video.config_flow.make_client") as make:
        client = make.return_value
        client.stream_url = AsyncMock(return_value="https://example.org/not-saved")
        client.token = "opaque"
        client.last_login = 1
        assert await flow._validate(data) is None
        assert data[CONF_ACCESS_TOKEN] == "opaque"
        assert data[LAST_LOGIN] == 1
        assert "not-saved" not in str(data)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (NoStream, UpdateFailed),
        (ServiceError, UpdateFailed),
        (InvalidAuth, ConfigEntryAuthFailed),
    ],
)
async def test_update_error_translation_and_session_persistence(error, expected):
    coordinator = MagicMock()
    coordinator.entry.data = {CONF_ACCESS_TOKEN: "old"}
    coordinator.client.stream_url = AsyncMock(side_effect=error)
    coordinator.client.token = "renewed"
    coordinator.client.last_login = 123
    with pytest.raises(expected):
        await VideoCoordinator._async_update_data(coordinator)
    saved = coordinator.hass.config_entries.async_update_entry.call_args.kwargs["data"]
    assert saved == {CONF_ACCESS_TOKEN: "renewed", LAST_LOGIN: 123}


async def test_logout_on_removal_only():
    hass, entry = MagicMock(), MagicMock()
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    with patch("custom_components.beltelecom_video.make_client") as make:
        make.return_value.logout = AsyncMock()
        assert await async_unload_entry(hass, entry)
        make.assert_not_called()
        await async_remove_entry(hass, entry)
        make.return_value.logout.assert_awaited_once()
