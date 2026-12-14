"""Account boundaries, old entries, automatic discovery and partial outages."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed

from custom_components.beltelecom_video.api import InvalidAuth, NoStream, ServiceError
from custom_components.beltelecom_video.camera import VideoCamera, async_setup_entry
from custom_components.beltelecom_video.config_flow import BeltelecomFlow
from custom_components.beltelecom_video.const import (
    AUTO_ADD,
    KNOWN,
    LAST_LOGIN,
    SELECTED,
)
from custom_components.beltelecom_video.coordinator import VideoCoordinator


def entry(uid, login, **values):
    return MagicMock(
        entry_id=uid,
        title=uid,
        state=ConfigEntryState.SETUP_IN_PROGRESS,
        data={
            CONF_USERNAME: login,
            CONF_PASSWORD: "demo",
            CONF_ACCESS_TOKEN: "old",
            LAST_LOGIN: 1,
            **values,
        },
    )


@pytest.fixture
async def home(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries.return_value = []

    def update(entry, *, data):
        entry.data = data

    hass.config_entries.async_update_entry.side_effect = update
    with patch("custom_components.beltelecom_video.coordinator.async_get_clientsession"):
        yield hass


async def test_legacy_pool_and_account_isolation(home):
    a = entry("front", "one", camera_id=7)
    b = entry("side", "one", camera_id=8)
    c = entry("other", "two", selected={"7": "Front"})
    home.config_entries.async_entries.return_value = [a, b, c]
    for item in (a, b, c):
        item.runtime_data = VideoCoordinator(home, item)
    assert a.runtime_data.client is b.runtime_data.client
    assert a.runtime_data.client is not c.runtime_data.client
    a.runtime_data.client.token = "rotated"
    a.runtime_data.save_session()
    assert b.data[CONF_ACCESS_TOKEN] == "rotated"
    assert c.data[CONF_ACCESS_TOKEN] == "old"
    assert VideoCamera(a, "7").unique_id == "7"
    assert VideoCamera(c, "7").unique_id == "other_7"
    a.runtime_data.client.cameras = AsyncMock(return_value={"7": "X", "8": "Y", "9": "Z"})
    await a.runtime_data._discover()
    assert set(a.runtime_data.catalog) == {"7", "9"}


async def test_discovery_and_partial_failure(home):
    e = entry(
        "account", "demo", selected={"1": "A", "2": "B"}, auto_add=True, known=["1", "2", "3"]
    )
    e.runtime_data = coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(
        side_effect=[
            {"1": "A", "2": "B", "3": "C"},
            {"1": "A", "2": "B", "3": "C", "4": "D"},
            ServiceError(),
        ]
    )

    async def video(key):
        if key == 2:
            raise NoStream
        return f"https://example.org/{key}"

    coord.client.stream_url = AsyncMock(side_effect=video)
    await coord.async_config_entry_first_refresh()
    added = []
    await async_setup_entry(home, e, added.extend)
    assert [x.available for x in added] == [True, False]
    await coord.async_refresh()
    assert [x.name for x in added] == ["A", "B", "D"]
    assert set(e.data[SELECTED]) == {"1", "2", "4"}
    assert await added[-1].stream_source() == "https://example.org/4"
    await coord.async_refresh()
    assert len(added) == 3
    assert added[0].available
    await coord.async_shutdown()


async def test_account_auth_error_and_persistence(home):
    e = entry("account", "demo", selected={"1": "A"})
    coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(side_effect=InvalidAuth)
    coord.client.last_login = 42
    with pytest.raises(ConfigEntryAuthFailed):
        await coord._async_update_data()
    assert e.data[LAST_LOGIN] == 42


async def test_reconfigure_without_auto_add(home):
    e = entry("account", "demo", selected={"1": "A"})
    e.runtime_data = coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(return_value={"1": "A", "2": "B"})
    coord.client.stream_url = AsyncMock(return_value="https://example.org/1")
    await coord.async_config_entry_first_refresh()
    assert list(coord.names) == ["1"]
    flow = BeltelecomFlow()
    flow.hass = home
    with (
        patch.object(flow, "_get_reconfigure_entry", return_value=e),
        patch.object(flow, "async_show_form") as form,
        patch.object(flow, "async_update_reload_and_abort") as update,
    ):
        await flow.async_step_reconfigure()
        assert form.call_args.kwargs["data_schema"]({SELECTED: ["2"]})[AUTO_ADD] is False
        await flow.async_step_cameras({SELECTED: ["2"], AUTO_ADD: True})
        data = update.call_args.kwargs["data_updates"]
        assert data[SELECTED] == {"2": "B"}
        assert set(data[KNOWN]) == {"1", "2"}
    await coord.async_shutdown()


async def test_duplicate_before_login(home):
    flow = BeltelecomFlow()
    flow.hass = home
    with (
        patch.object(flow, "async_set_unique_id", new_callable=AsyncMock),
        patch.object(flow, "_abort_if_unique_id_configured"),
        patch.object(
            flow, "_async_current_entries", return_value=[entry("one", "demo", camera_id=42)]
        ),
        patch.object(flow, "async_abort") as abort,
        patch.object(flow, "_connect") as connect,
    ):
        await flow.async_step_user({"name": "Demo", "username": "demo", "password": "example"})
        abort.assert_called_once_with(reason="already_configured")
        connect.assert_not_called()


async def test_removing_one_legacy_entry_preserves_shared_session(home):
    from custom_components.beltelecom_video import async_remove_entry

    first = entry("a", "demo", camera_id=1)
    second = entry("b", "demo", camera_id=2)
    home.config_entries.async_entries.return_value = [second]
    with patch("custom_components.beltelecom_video.make_client") as make:
        await async_remove_entry(home, first)
        make.assert_not_called()


async def test_reauth_is_scoped_to_login(home):
    first = entry("a", "demo", camera_id=1)
    second = entry("b", "demo", camera_id=2)
    unrelated = entry("c", "different", camera_id=1)
    home.config_entries.async_entries.return_value = [first, second, unrelated]
    coordinator = VideoCoordinator(home, first)
    flow = BeltelecomFlow()
    flow.hass = home
    with (
        patch.object(flow, "_get_reauth_entry", return_value=first),
        patch.object(flow, "async_update_reload_and_abort") as update,
        patch(
            "custom_components.beltelecom_video.api.VideoClient._request",
            side_effect=[{"token": "new"}, {"data": [{"id": 1}]}, None],
        ),
    ):
        await flow.async_step_reauth_confirm({CONF_PASSWORD: "changed"})
        assert coordinator.client.token == "new"
        assert update.call_args.kwargs["data_updates"][CONF_ACCESS_TOKEN] == "new"
        assert second.data[CONF_PASSWORD] == "changed"
        assert unrelated.data[CONF_PASSWORD] == "demo"
        home.config_entries.async_schedule_reload.assert_called_once_with("b")


async def test_cancel_selection_logs_out(home):
    flow = BeltelecomFlow()
    flow.hass = home
    pending = flow._pending = MagicMock()
    pending.logout = AsyncMock()
    flow.async_remove()
    await home.async_block_till_done()
    pending.logout.assert_awaited_once()


async def test_legacy_sessions_released_once(home):
    a = entry("a", "demo", camera_id=1)
    b = entry("b", "demo", camera_id=2, access_token="second")
    home.config_entries.async_entries.return_value = [a, b]
    coord = VideoCoordinator(home, a)
    coord.catalog = {"1": "A"}
    with patch("custom_components.beltelecom_video.api.VideoClient._request") as send:
        coord.save_session()
        coord.save_session()
        await home.async_block_till_done()
        send.assert_awaited_once_with("logout", {}, "second")
    assert b.data[CONF_ACCESS_TOKEN] == a.data[CONF_ACCESS_TOKEN]
