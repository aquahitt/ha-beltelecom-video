"""Account boundaries, old entries, automatic discovery and partial outages."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.camera import Camera
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed

from custom_components.beltelecom_video.api import InvalidAuth, NoStream, ServiceError
from custom_components.beltelecom_video.camera import (
    LEGACY_STREAM,
    VideoCamera,
    async_setup_entry,
)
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
    first = entry("a", "demo", camera_id=1, aliases={"1": "Вход"})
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
        first.data.update(update.call_args.kwargs["data_updates"])
        first.runtime_data = coordinator
        assert VideoCamera(first, "1").name == "Вход"
        assert VideoCamera(first, "1").unique_id == "1"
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


async def test_exclusion_survives_incomplete_catalog(home):
    e = entry("account", "demo", selected={"1": "A"}, known=["1", "2"], auto_add=True)
    e.runtime_data = coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(return_value={"1": "A"})
    coord.client.stream_url = AsyncMock(return_value="https://example.org/1")
    await coord.async_config_entry_first_refresh()
    flow = BeltelecomFlow()
    flow.hass = home
    with (
        patch.object(flow, "_get_reconfigure_entry", return_value=e),
        patch.object(flow, "async_show_form"),
        patch.object(flow, "async_update_reload_and_abort") as save,
    ):
        await flow.async_step_reconfigure()
        await flow.async_step_cameras({SELECTED: ["1"], AUTO_ADD: True})
        e.data.update(save.call_args.kwargs["data_updates"])
    coord.client.cameras.return_value = {"1": "A", "2": "B", "3": "C"}
    await coord._discover()
    assert set(e.data[SELECTED]) == {"1", "3"}
    assert coord.client.stream_url.await_count == 1


@pytest.mark.parametrize(
    ("response", "reason"),
    [(ServiceError(), "cannot_connect"), (InvalidAuth(), "not_loaded"), ({}, "no_cameras")],
)
async def test_reconfigure_requires_fresh_catalog(home, response, reason):
    e = entry("a", "demo", selected={"1": "A"})
    e.runtime_data = coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(side_effect=[{"1": "A"}, response])
    coord.client.stream_url = AsyncMock(return_value="https://example.org/1")
    await coord.async_config_entry_first_refresh()
    flow = BeltelecomFlow()
    flow.hass = home
    with (
        patch.object(flow, "_get_reconfigure_entry", return_value=e),
        patch.object(flow, "async_abort") as abort,
        patch.object(flow, "async_show_form") as form,
    ):
        await flow.async_step_reconfigure()
        abort.assert_called_once_with(reason=reason)
        form.assert_not_called()
    assert coord.client.stream_url.await_count == 1
    assert coord.data["1"]


async def test_reconfigure_conflict(home):
    e = entry("a", "demo", selected={"1": "A"}, auto_add=True)
    e.runtime_data = coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(side_effect=[{"1": "A"}, {"1": "A", "2": "B"}])
    flow = BeltelecomFlow()
    flow.hass = home
    with (
        patch.object(flow, "_get_reconfigure_entry", return_value=e),
        patch.object(flow, "async_abort") as abort,
        patch.object(flow, "async_show_form"),
        patch.object(flow, "async_update_reload_and_abort") as update,
    ):
        await flow.async_step_reconfigure()
        await coord._discover()
        await flow.async_step_cameras({SELECTED: ["1"], AUTO_ADD: True})
        abort.assert_called_once_with(reason="selection_changed")
        update.assert_not_called()
    assert set(e.data[SELECTED]) == {"1", "2"}


async def test_fast_source_published_before_slow_one(home):
    import asyncio

    e = entry("a", "demo", selected={"1": "A", "2": "B"})
    e.runtime_data = coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(return_value=e.data[SELECTED])
    coord.client.stream_url = AsyncMock(return_value="old")
    await coord.async_config_entry_first_refresh()
    release = asyncio.Event()
    published = asyncio.Event()

    async def video(key):
        if key == 2:
            await release.wait()
        return "new"

    coord.client.stream_url.side_effect = video
    coord.async_add_listener(lambda: published.set() if coord.data["1"] == "new" else None)
    task = asyncio.create_task(coord.async_refresh())
    try:
        await asyncio.wait_for(published.wait(), 1)
        assert coord.data == {"1": "new", "2": "old"}
    finally:
        release.set()
        await task
        await coord.async_shutdown()
    assert coord.data == {"1": "new", "2": "new"}


async def test_retry_and_safe_diagnostics(home):
    from custom_components.beltelecom_video.api import TemporaryError
    from custom_components.beltelecom_video.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    e = entry(
        "private-title",
        "private-login",
        selected={"765": "private-name", "987": "private-other"},
    )
    e.runtime_data = coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(side_effect=ServiceError("private"))
    coord.client.stream_url = AsyncMock(
        side_effect=["private-url", TemporaryError("private"), TemporaryError(), "new"]
    )
    with patch(
        "custom_components.beltelecom_video.coordinator.monotonic", return_value=0
    ) as clock:
        await coord.async_config_entry_first_refresh()
        assert coord.update_interval.total_seconds() == 60
        diag = await async_get_config_entry_diagnostics(home, e)
        assert diag["catalog"] == "error"
        assert diag["sources"] == {"ok": 1, "temporary_error": 1}
        assert all(
            marker not in str(diag) for marker in ["765", "987", "private", "demo", "old"]
        )
        clock.return_value = 60
        await coord.async_refresh()
        assert coord.update_interval.total_seconds() == 120
        clock.return_value = 180
        await coord.async_refresh()
        assert coord.update_interval.total_seconds() == 420
        assert coord.data == {"765": "private-url", "987": "new"}
        assert [c.args[0] for c in coord.client.stream_url.await_args_list] == [
            765,
            987,
            987,
            987,
        ]
        coord.client.cameras.assert_awaited_once()
        assert (await async_get_config_entry_diagnostics(home, e))["sources"] == {"ok": 2}


async def test_all_down_and_next_full_refresh(home):
    from custom_components.beltelecom_video.api import TemporaryError
    from custom_components.beltelecom_video.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    e = entry("a", "demo", selected={"1": "A", "2": "B"})
    e.runtime_data = coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(return_value={})
    coord.client.stream_url = AsyncMock(
        side_effect=[
            NoStream(),
            TemporaryError(),
            TemporaryError(),
            TemporaryError(),
            TemporaryError(),
            "one",
            "two",
        ]
    )
    with patch(
        "custom_components.beltelecom_video.coordinator.monotonic", return_value=0
    ) as clock:
        await coord.async_config_entry_first_refresh()
        diag = await async_get_config_entry_diagnostics(home, e)
        assert not diag["has_source"]
        assert diag["catalog"] == "empty"
        assert diag["sources"] == {"no_stream": 1, "temporary_error": 1}
        for now, interval in [(60, 120), (180, 240), (420, 180), (600, 600)]:
            clock.return_value = now
            await coord.async_refresh()
            assert coord.update_interval.total_seconds() == interval
        assert coord.data == {"1": "one", "2": "two"}
        assert coord.client.cameras.await_count == 2
        assert coord.pending_retries == 0
        assert (await async_get_config_entry_diagnostics(home, e))["has_source"]


async def test_bulk_names_and_reset(home):
    e = entry(
        "account", "demo", selected={"1": "A", "2": "B"}, aliases={"1": "Old", "3": "Hidden"}
    )
    e.runtime_data = coord = VideoCoordinator(home, e)
    coord.client.cameras = AsyncMock(return_value={"1": "Provider", "2": "B", "3": "C"})
    flow = BeltelecomFlow()
    flow.hass = home
    with (
        patch.object(flow, "_get_reconfigure_entry", return_value=e),
        patch.object(flow, "async_show_form") as form,
        patch.object(flow, "async_update_reload_and_abort") as update,
    ):
        await flow.async_step_reconfigure()
        await flow.async_step_cameras({SELECTED: ["1", "2"], "edit_names": True})
        update.assert_not_called()
        assert form.call_args.kwargs["step_id"] == "names"
        schema = form.call_args.kwargs["data_schema"]
        assert set(schema.schema) == {"Provider · 1", "B · 2"}
        assert next(iter(schema.schema)).description["suggested_value"] == "Old"
        await flow.async_step_names(schema({"Provider · 1": "  ", "B · 2": "  Вход  "}))
        e.data.update(update.call_args.kwargs["data_updates"])
        assert e.data["aliases"] == {"2": "Вход", "3": "Hidden"}
        assert e.data[SELECTED] == {"1": "Provider", "2": "B"}
        e.runtime_data = VideoCoordinator(home, e)
        assert VideoCamera(e, "1").name == "Provider"
        assert VideoCamera(e, "2").name == "Вход"
        assert VideoCamera(e, "2").unique_id == "account_2"


async def test_initial_names_and_warning(home):
    flow = BeltelecomFlow()
    flow.hass = home
    flow._catalog = {"1": "A", "2": "B"}
    flow._data = {}
    flow._title = "Test"
    with (
        patch.object(flow, "async_show_form") as form,
        patch.object(flow, "_abort_if_unique_id_configured"),
        patch.object(flow, "async_create_entry") as create,
    ):
        await flow.async_step_cameras({SELECTED: ["1", "2"], "edit_names": True})
        create.assert_not_called()
        await flow.async_step_names({"A · 1": "x" * 101})
        assert form.call_args.kwargs["errors"] == {"base": "invalid_name"}
        names = {"A · 1": " Вход ", "B · 2": "вход"}
        await flow.async_step_names(names)
        assert form.call_args.kwargs["errors"] == {"base": "duplicate_names"}
        create.assert_not_called()
        await flow.async_step_names({**names, "allow_duplicates": True})
        assert create.call_args.kwargs["data"]["aliases"] == {"1": "Вход", "2": "вход"}


async def test_registry_rename_and_native_override(home):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    home.config_entries.async_wait_initialized = AsyncMock()
    if hasattr(dr, "async_setup"):
        dr.async_setup(home)
    await dr.async_load(home, load_empty=True)
    await er.async_load(home, load_empty=True)
    registry = er.async_get(home)
    e = entry("account", "demo", selected={"42": "Provider"})
    e.runtime_data = VideoCoordinator(home, e)

    def register():
        camera = VideoCamera(e, "42")
        return registry.async_get_or_create(
            "camera",
            "beltelecom_video",
            camera.unique_id,
            suggested_object_id=camera.name,
            original_name=camera.name,
            has_entity_name=True,
        )

    initial = register()
    e.data["aliases"] = {"42": "Вход"}
    renamed = register()
    assert renamed.original_name == "Вход"
    assert renamed.entity_id == initial.entity_id
    registry.async_update_entity(renamed.entity_id, name="Парадная")
    e.data["aliases"] = {"42": "Двор"}
    again = register()
    assert again.entity_id == initial.entity_id
    assert again.name == "Парадная"
    if hasattr(er, "async_get_legacy_friendly_name"):
        assert er.async_get_legacy_friendly_name(home, again) == "Парадная"


async def test_names_form_serialization_and_conflict(home):
    try:
        from probatio import to_field_list
    except ImportError:
        from voluptuous_serialize import convert as to_field_list
    from homeassistant.helpers import config_validation as cv

    e = entry("account", "demo", selected={"42": "Provider"}, aliases={"42": "Вход"})
    e.runtime_data = VideoCoordinator(home, e)
    e.runtime_data.client.cameras = AsyncMock(return_value={"42": "Provider"})
    flow = BeltelecomFlow()
    flow.hass = home
    with (
        patch.object(flow, "_get_reconfigure_entry", return_value=e),
        patch.object(flow, "async_show_form") as form,
        patch.object(flow, "async_abort") as abort,
    ):
        await flow.async_step_reconfigure()
        await flow.async_step_cameras({SELECTED: ["42"], "edit_names": True})
        schema = form.call_args.kwargs["data_schema"]
        data = to_field_list(schema, custom_serializer=cv.custom_serializer)
        assert data[0]["name"] == "Provider · 42"
        assert "text" in data[0]["selector"]
        e.data["aliases"]["42"] = "Concurrent"
        await flow.async_step_names({"Provider · 42": "Lost"})
        abort.assert_called_once_with(reason="selection_changed")


async def test_reselect_same_id_across_accounts(home):
    e = entry("a", "demo", selected={"1": "A", "2": "B"}, aliases={"1": "Дом"})
    other = entry("b", "work", selected={"1": "A"}, aliases={"1": "Офис"})
    home.config_entries.async_entries.return_value = [e, other]
    other.runtime_data = VideoCoordinator(home, other)
    for keys in (["2"], ["1", "2"]):
        e.runtime_data = VideoCoordinator(home, e)
        e.runtime_data.client.cameras = AsyncMock(return_value={"1": "Renamed", "2": "B"})
        flow = BeltelecomFlow()
        flow.hass = home
        with (
            patch.object(flow, "_get_reconfigure_entry", return_value=e),
            patch.object(flow, "async_show_form"),
            patch.object(flow, "async_update_reload_and_abort") as update,
        ):
            await flow.async_step_reconfigure()
            await flow.async_step_cameras({SELECTED: keys})
            e.data.update(update.call_args.kwargs["data_updates"])
            assert set(e.data[SELECTED]) == set(keys)
    e.runtime_data = VideoCoordinator(home, e)
    assert VideoCamera(e, "1").name == "Дом"
    assert VideoCamera(other, "1").name == "Офис"
    assert VideoCamera(e, "1").unique_id != VideoCamera(other, "1").unique_id


async def test_direct_fields_same_provider_name_and_clear(home):
    e = entry(
        "a", "demo", selected={"1": "Вход", "2": "Вход"}, aliases={"1": "Left", "2": "Right"}
    )
    e.runtime_data = VideoCoordinator(home, e)
    e.runtime_data.client.cameras = AsyncMock(return_value=e.data[SELECTED])
    flow = BeltelecomFlow()
    flow.hass = home
    with (
        patch.object(flow, "_get_reconfigure_entry", return_value=e),
        patch.object(flow, "async_show_form") as form,
        patch.object(flow, "async_update_reload_and_abort") as save,
    ):
        await flow.async_step_reconfigure()
        await flow.async_step_cameras({SELECTED: ["1", "2"], "edit_names": True})
        schema = form.call_args.kwargs["data_schema"]
        assert set(schema.schema) == {"Вход · 1", "Вход · 2"}
        await flow.async_step_names(schema({"Вход · 2": "Справа"}))
        assert save.call_args.kwargs["data_updates"]["aliases"] == {"2": "Справа"}


async def test_diagnostics_preview_and_rotation(home):
    from custom_components.beltelecom_video.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    e = entry("private", "private", selected={"42": "private"})
    e.runtime_data = c = VideoCoordinator(home, e)
    c.client.cameras = AsyncMock(return_value=e.data[SELECTED])
    c.client.stream_url = AsyncMock(
        side_effect=[
            "private-first",
            "private-first",
            "private-new",
            NoStream(),
            "private-final",
        ]
    )
    await c.async_config_entry_first_refresh()
    entity = VideoCamera(e, "42")

    async def report():
        result = await async_get_config_entry_diagnostics(home, e)
        assert "private" not in str(result)
        return result

    assert (await report())["previews"] == {"not_checked": 1}
    assert entity.stream is None
    assert c.client.stream_url.await_count == 1
    stream = MagicMock()
    stream.async_get_image = AsyncMock(
        side_effect=[b"private-frame", None, None, TimeoutError("private")]
    )
    with patch.object(entity, "async_create_stream", return_value=stream):
        assert await entity.async_camera_image()
        await c.async_refresh()
        assert (await report())["previews"] == {"ok": 1}
        assert (await report())["source_changes"] == 0
        await c.async_refresh()
        assert (await report())["previews"] == {"not_checked": 1}
        assert (await report())["source_changes"] == 1
        assert await entity.async_camera_image() is None
        assert (await report())["previews"] == {"no_frame": 1}
        with pytest.raises(TimeoutError):
            await entity.async_camera_image()
        await c.async_refresh()
        assert (await report())["previews"] == {"no_source": 1}
        await c.async_refresh()
        diag = await report()
        assert diag["source_changes"] == 1
        assert diag["source_recoveries"] == 1
        assert diag["previews"] == {"not_checked": 1}
        assert diag["full_refreshes"] == 5
        assert stream.async_get_image.await_count == 4


async def test_old_preview_cannot_confirm_new_source(home):
    e = entry("a", "demo", selected={"1": "A"})
    e.runtime_data = c = VideoCoordinator(home, e)
    c.client.cameras = AsyncMock(return_value=e.data[SELECTED])
    c.client.stream_url = AsyncMock(side_effect=["before", "after"])
    await c.async_config_entry_first_refresh()
    entity = VideoCamera(e, "1")

    async def late_image(**kwargs):
        await c.async_refresh()
        return b"old"

    stream = MagicMock()
    stream.async_get_image = AsyncMock(side_effect=late_image)
    with patch.object(entity, "async_create_stream", return_value=stream):
        await entity.async_camera_image()
    assert c.source_changes == 1
    assert not c.previews


async def test_rotation_while_core_loads_settings(home):
    from homeassistant.components.camera import DynamicStreamSettings
    from homeassistant.components.stream import Stream
    from homeassistant.components.stream.core import STREAM_SETTINGS_NON_LL_HLS

    from custom_components.beltelecom_video.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    e = entry("private", "private", selected={"42": "private"})
    e.runtime_data = c = VideoCoordinator(home, e)
    c.data = {"42": "private-old"}
    entity = VideoCamera(e, "42")
    entity.hass = home
    entity.entity_id = "camera.private"

    async def rotate(*args):
        c.data["42"] = "private-new"
        entity._handle_coordinator_update()
        return DynamicStreamSettings()

    def create(hass, source, **kwargs):
        return Stream(
            hass, source, {}, STREAM_SETTINGS_NON_LL_HLS, kwargs["dynamic_stream_settings"]
        )

    with (
        patch.object(entity, "async_write_ha_state"),
        patch(f"{Camera.__module__}.get_dynamic_camera_stream_settings", rotate),
        patch(f"{Camera.__module__}.create_stream", create),
    ):
        stream = await entity.async_create_stream()
        assert stream.source == "private-new"
        assert await entity.async_create_stream() is stream
        assert stream.get_diagnostics().get("update_source", 0) == int(not LEGACY_STREAM)
        assert not stream.outputs()
        result = await async_get_config_entry_diagnostics(home, e)
        assert result["streams"]["update_source"] == int(not LEGACY_STREAM)
        assert result["streams"]["hls_outputs"] == 0
        assert "private" not in str(result)


async def test_worker_diagnostics_are_passive_and_anonymous(home):
    from custom_components.beltelecom_video.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    e = entry("private", "private", selected={"42": "private", "43": "second"})
    e.runtime_data = c = VideoCoordinator(home, e)
    c.data = {"42": "private-url", "43": "private-secret"}
    entities = [VideoCamera(e, k) for k in c.data]
    assert (await async_get_config_entry_diagnostics(home, e))["streams"]["created"] == 0
    for i, entity in enumerate(entities):
        entity.stream = MagicMock(source=entity.source, available=not i)
        entity.stream.get_diagnostics.return_value = {
            "worker_error": i,
            "start_worker": 2,
            "update_source": "private",
            "url": "private",
        }
        entity.stream.outputs.return_value = (
            {"hls": MagicMock(last_sequence=13)} if not i else {}
        )
        await entity.async_create_stream()
    result = await async_get_config_entry_diagnostics(home, e)
    assert "private" not in str(result)
    assert result["streams"] == {
        "created": 2,
        "unavailable": 1,
        "hls_outputs": 1,
        "last_sequence_sum": 13,
        "start_worker": 4,
        "worker_error": 1,
        "update_source": 0,
    }
    for entity in entities:
        entity.stream.start.assert_not_called()
        entity.stream.update_source.assert_not_called()
