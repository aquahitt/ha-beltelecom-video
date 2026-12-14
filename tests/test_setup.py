"""Drive the UI, initial coordinator refresh and entity setup with a fake provider."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_ACCESS_TOKEN,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import HomeAssistant

from custom_components.beltelecom_video import async_setup_entry, async_unload_entry, camera
from custom_components.beltelecom_video.api import VideoClient
from custom_components.beltelecom_video.config_flow import BeltelecomFlow
from custom_components.beltelecom_video.const import CONF_CAMERA_ID

FORM = {
    CONF_NAME: "Двор",
    CONF_USERNAME: "demo",
    CONF_PASSWORD: "example",
    CONF_CAMERA_ID: "0042",
}


@pytest.mark.parametrize("raw", ["", "-3", "4.5", "0", "1" * 19])
async def test_invalid_id_never_opens_session(raw):
    flow = BeltelecomFlow()
    flow.hass = MagicMock()
    with (
        patch.object(flow, "async_show_form") as form,
        patch.object(VideoClient, "_post") as post,
    ):
        await flow.async_step_user({**FORM, CONF_CAMERA_ID: raw})
        assert form.call_args.kwargs["errors"] == {CONF_CAMERA_ID: "invalid_camera"}
        post.assert_not_called()


async def test_form_to_live_camera(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    hass.config_entries = MagicMock()
    hass.config_entries.async_forward_entry_setups = AsyncMock()
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    flow = BeltelecomFlow()
    flow.hass = hass
    source = "https://video.example.org/live.m3u8"
    renewed = "https://video.example.org/next.m3u8"
    with (
        patch("custom_components.beltelecom_video.coordinator.async_get_clientsession"),
        patch.object(
            VideoClient,
            "_post",
            side_effect=[
                {"token": "opaque"},
                [{"url": source}],
                [{"url": source}],
                [{"url": renewed}],
            ],
        ) as post,
        patch.object(flow, "async_set_unique_id", new_callable=AsyncMock) as identify,
        patch.object(flow, "_abort_if_unique_id_configured") as duplicates,
        patch.object(flow, "async_create_entry") as create,
    ):
        await flow.async_step_user(FORM)
        identify.assert_awaited_once_with("42")
        duplicates.assert_called_once()
        data = create.call_args.kwargs["data"]
        assert data[CONF_CAMERA_ID] == 42
        assert data[CONF_ACCESS_TOKEN] == "opaque"
        assert source not in str(data)
        entry = MagicMock(
            data=data,
            title=create.call_args.kwargs["title"],
            unique_id="42",
            state=ConfigEntryState.SETUP_IN_PROGRESS,
        )
        assert await async_setup_entry(hass, entry)
        hass.config_entries.async_forward_entry_setups.assert_awaited_once_with(
            entry, [Platform.CAMERA]
        )
        entities = []
        await camera.async_setup_entry(hass, entry, entities.extend)
        (entity,) = entities
        assert entity.name == "Двор"
        assert await entity.stream_source() == source
        assert source not in str(entity.state_attributes)
        await entry.runtime_data.async_refresh()
        assert await entity.stream_source() == renewed
        assert [c.args[0] for c in post.await_args_list] == ["token"] + ["cameras/video"] * 3
        assert await async_unload_entry(hass, entry)
        await entry.runtime_data.async_shutdown()
