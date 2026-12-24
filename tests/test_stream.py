"""Exercise Core's real HLS worker using synthetic loopback video only."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import patch

import av
import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.components.camera import DynamicStreamSettings
from homeassistant.components.stream import Stream
from homeassistant.components.stream.core import StreamSettings
from homeassistant.components.stream.hls import HlsStreamOutput
from homeassistant.core import HomeAssistant

from custom_components.beltelecom_video.camera import LEGACY_STREAM, VideoCamera
from custom_components.beltelecom_video.diagnostics import async_get_config_entry_diagnostics


def make_video(folder, advance):
    with av.open(
        str(folder / "demo.m3u8"),
        "w",
        format="hls",
        options={"hls_time": "1", "hls_list_size": "0"},
    ) as container:
        video = container.add_stream("libx264", rate=5)
        video.width, video.height = 96, 64
        video.pix_fmt = "yuv420p"
        video.options = {"g": "5", "preset": "ultrafast", "sc_threshold": "0"}
        # Core may combine several input GOPs into one output segment.
        # Keep enough headroom to rotate before the VOD playlist ends.
        for n in range(5 * max(240, advance * 6 + 60)):
            frame = av.VideoFrame.from_ndarray(
                np.full((64, 96, 3), n % 255, np.uint8), format="rgb24"
            )
            frame.pts = n
            container.mux(video.encode(frame))
        container.mux(video.encode())
    return {p.name: p.read_bytes() for p in folder.iterdir() if p.suffix in {".m3u8", ".ts"}}


async def expire_source(camera, stream, base, hass, entry):
    """Observe a real HTTP 403 before replacing the expired source."""
    unavailable = asyncio.Event()
    stream.set_update_callback(lambda: None if stream.available else unavailable.set())
    camera.coordinator.data["1"] = f"{base}?generation=expired"
    camera._handle_coordinator_update()
    async with asyncio.timeout(5):
        await unavailable.wait()
    failed = (await async_get_config_entry_diagnostics(hass, entry))["streams"]
    assert failed["unavailable"] == failed["worker_error"] == 1


async def resume_after_idle(camera, stream, base, hass, entry):
    """Simulate a client returning after Core cleaned up the HLS output."""
    # A background client stops fetching segments, so Core drops HLS.
    removed = asyncio.Event()
    remove = stream.remove_provider

    async def track_removal(provider):
        await remove(provider)
        removed.set()

    with patch.object(stream, "remove_provider", track_removal):
        async with asyncio.timeout(5):
            await removed.wait()
    idle = (await async_get_config_entry_diagnostics(hass, entry))["streams"]
    assert idle["hls_outputs"] == idle["worker_error"] == 0
    camera.coordinator.data["1"] = f"{base}?generation=1"
    camera._handle_coordinator_update()
    assert not stream.outputs()
    assert await camera.async_create_stream() is stream
    output = stream.add_provider("hls")
    await stream.start()
    return output


@pytest.mark.parametrize("scenario", ["rotation", "expired", "idle", "preview"])
async def test_hls_rotations(tmp_path, scenario):
    rounds = int(os.environ.get("BTC_ROTATIONS", "3")) if scenario == "rotation" else 1
    advance = int(os.environ.get("BTC_SEGMENTS", "4")) if scenario == "rotation" else 4
    files = await asyncio.to_thread(make_video, tmp_path, advance)
    hass = HomeAssistant(str(tmp_path))
    seen = set()

    async def serve(request):
        name = request.match_info["name"]
        if name == "demo.m3u8":
            if request.query["generation"] == "expired":
                raise web.HTTPForbidden()
            seen.add(request.query["generation"])
            return web.Response(body=files[name], content_type="application/vnd.apple.mpegurl")
        await asyncio.sleep(0.01)
        return web.Response(body=files[name], content_type="video/mp2t")

    app = web.Application()
    app.router.add_get("/{name}", serve)
    async with TestServer(app, host="127.0.0.1") as server:
        base = str(server.make_url("/demo.m3u8"))
        coord = SimpleNamespace(
            data={"1": base + "?generation=0"},
            names={"1": "demo"},
            last_update_success=True,
            streams={},
            previews={},
            full_refreshes=0,
            source_changes=0,
            source_recoveries=0,
            catalog_status="ok",
            status={},
            pending_retries=0,
        )
        entry = SimpleNamespace(runtime_data=coord, data={}, entry_id="demo")
        camera = VideoCamera(entry, "1")
        camera.hass = hass
        stream = camera.stream = Stream(
            hass,
            camera.source,
            {},
            StreamSettings(True, 0.9, 0.2, 3, 3),
            DynamicStreamSettings(),
        )
        assert await camera.async_create_stream() is stream
        output = stream.add_provider("hls", timeout=1 if scenario == "idle" else None)
        assert isinstance(output, HlsStreamOutput)
        with patch.object(camera, "async_write_ha_state"):
            if scenario == "preview":
                try:
                    image = await camera.async_camera_image()
                    assert image and image.startswith(bytes.fromhex("ffd8"))
                    assert coord.previews == {"1": "ok"}
                    assert stream.get_diagnostics()["start_worker"] == 1
                finally:
                    await stream.remove_provider(output)
                return
            await stream.start()
            try:
                for generation in range(rounds + 1):
                    if generation and scenario == "expired":
                        await expire_source(camera, stream, base, hass, entry)
                    if generation and scenario == "idle":
                        output = await resume_after_idle(camera, stream, base, hass, entry)
                    before = output.last_sequence
                    if rounds >= 10 and generation % 10 == 0:
                        print(
                            generation,
                            before,
                            stream.get_diagnostics().get("worker_error", 0),
                            flush=True,
                        )
                    coord.data["1"] = f"{base}?generation={generation}"
                    camera._handle_coordinator_update()
                    async with asyncio.timeout(15):
                        while (
                            str(generation) not in seen
                            or output.last_sequence < before + advance
                            or output.last_segment is None
                            or (
                                scenario != "idle"
                                and output.last_segment.stream_id < generation
                            )
                        ):
                            output.idle_timer.awake()
                            await asyncio.sleep(0.02)
                    assert stream.outputs()["hls"] is output
                    if scenario == "rotation":
                        assert stream.get_diagnostics().get("worker_error", 0) == 0
                stats = (await async_get_config_entry_diagnostics(hass, entry))["streams"]
                print(stats)
                failures = int(scenario == "expired")
                deferred = int(LEGACY_STREAM and scenario in ("expired", "idle"))
                assert stats["update_source"] == rounds + failures - deferred
                assert stats["start_worker"] == rounds + 1 + failures
                assert stats["worker_error"] == failures
                assert stats["unavailable"] == 0
                assert stats["last_sequence_sum"] == output.last_sequence
            finally:
                await stream.remove_provider(output)
