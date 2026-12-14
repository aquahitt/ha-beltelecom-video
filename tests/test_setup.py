"""Drive the UI, initial coordinator refresh and entity setup with a fake provider."""

from unittest.mock import AsyncMock, MagicMock, patch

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
from custom_components.beltelecom_video.const import AUTO_ADD, SELECTED

FORM = {
    CONF_NAME: "Двор",
    CONF_USERNAME: "demo",
    CONF_PASSWORD: "example",
}


async def test_empty_selection():
    flow = BeltelecomFlow()
    flow._catalog = {"42": "Demo"}
    with patch.object(flow, "async_show_form") as form:
        await flow.async_step_cameras({SELECTED: []})
        assert form.call_args.kwargs["errors"] == {"base": "select_camera"}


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
        patch.object(flow, "_async_current_entries", return_value=[]),
        patch.object(flow, "async_show_form"),
        patch.object(
            VideoClient,
            "_request",
            side_effect=[
                {"token": "opaque"},
                {"data": [{"id": 42, "name": "Двор"}, {"id": 43, "name": "B"}]},
                {"data": [{"id": 42, "name": "Двор"}, {"id": 43, "name": "B"}]},
                [{"url": source}],
                {"data": [{"id": 42, "name": "Двор"}, {"id": 43, "name": "B"}]},
                [{"url": renewed}],
            ],
        ) as post,
        patch.object(flow, "async_set_unique_id", new_callable=AsyncMock) as identify,
        patch.object(flow, "_abort_if_unique_id_configured") as duplicates,
        patch.object(flow, "async_create_entry") as create,
    ):
        await flow.async_step_user(FORM)
        identify.assert_awaited_once()
        duplicates.assert_called_once()
        await flow.async_step_cameras({SELECTED: ["42"], AUTO_ADD: False})
        data = create.call_args.kwargs["data"]
        assert data[SELECTED] == {"42": "Двор"}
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
        assert [c.args[0] for c in post.await_args_list] == ["token", "cameras"] + [
            "cameras",
            "cameras/video",
        ] * 2
        assert await async_unload_entry(hass, entry)
        await entry.runtime_data.async_shutdown()
