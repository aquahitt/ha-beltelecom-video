"""Home Assistant camera backed by a rotating HLS source."""

import asyncio

from av.error import InvalidDataError
from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.components.stream import Stream
from homeassistant.const import MAJOR_VERSION, MINOR_VERSION
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ALIASES, CONF_CAMERA_ID
from .coordinator import VideoCoordinator, VideoEntry

PARALLEL_UPDATES = 0
PREVIEW_TIMEOUT = 6
LEGACY_STREAM = (MAJOR_VERSION, MINOR_VERSION) < (2026, 12)


async def async_setup_entry(
    hass: HomeAssistant, entry: VideoEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up a camera without publishing the provider URL in its state."""
    coordinator = entry.runtime_data
    seen: set[str] = set()

    @callback
    def add_new() -> None:
        new = [key for key in coordinator.names if key not in seen]
        if new:
            seen.update(new)
            async_add_entities([VideoCamera(entry, key) for key in new])

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class VideoCamera(CoordinatorEntity[VideoCoordinator], Camera):
    """Use Home Assistant's own stream for both live video and still images."""

    _attr_supported_features = CameraEntityFeature.STREAM
    _attr_brand = "Beltelecom"
    _attr_has_entity_name = True

    def __init__(self, entry: VideoEntry, key: str) -> None:
        Camera.__init__(self)
        CoordinatorEntity.__init__(self, entry.runtime_data)
        self.key = key
        self._attr_unique_id = (
            key if str(entry.data.get(CONF_CAMERA_ID)) == key else f"{entry.entry_id}_{key}"
        )
        self._attr_name = entry.data.get(ALIASES, {}).get(key) or self.coordinator.names[key]

    @property
    def source(self) -> str | None:
        if not self.coordinator.last_update_success:
            return None
        return self.coordinator.data.get(self.key)

    @property
    def available(self) -> bool:
        return self.source is not None and (self.stream is None or self.stream.available)

    async def stream_source(self) -> str | None:
        """Return the current signed source to Home Assistant only."""
        return self.source

    async def async_create_stream(self) -> Stream | None:
        """Recheck the URL after Core awaits the camera settings during creation."""
        stream = await super().async_create_stream()
        if stream is None:
            return None
        self.coordinator.streams[self.key] = stream
        if not self.source:
            return None
        self._sync_source()
        return stream

    @callback
    def _sync_source(self) -> None:
        if self.stream and (source := self.source) and self.stream.source != source:
            # Before 2026.12, update_source shares a stop event with retry and
            # shutdown. Waking a sleeping worker drops HLS, and scheduling a
            # restart while idle can prevent the next stop. Both paths read
            # stream.source on their next start without needing a wake-up.
            if LEGACY_STREAM and (not self.stream.available or not self.stream.outputs()):
                self.stream.source = source
            else:
                self.stream.update_source(source)

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Read a frame from the same worker as the live stream."""
        source = self.source
        if not source:
            return None
        previews = self.coordinator.previews
        try:
            stream = await self.async_create_stream()
            if not stream or self.source != source:
                return None
            image = await stream.async_get_image(width=width, height=height)
            if not image and self.source == source:
                # Starting Core's worker does not guarantee a decodable keyframe yet.
                previews[self.key] = "waiting"
                try:
                    async with asyncio.timeout(PREVIEW_TIMEOUT):
                        image = await stream.async_get_image(
                            width=width, height=height, wait_for_next_keyframe=True
                        )
                except TimeoutError:
                    if self.source == source:
                        previews[self.key] = "timeout"
                    return None
        except asyncio.CancelledError:
            if self.source == source and previews.get(self.key) == "waiting":
                previews.pop(self.key, None)
            raise
        except InvalidDataError:
            if self.source == source:
                previews[self.key] = "decode_error"
            return None
        except Exception:
            if self.source == source:
                previews[self.key] = "failed"
            raise
        if self.source != source:
            return None
        previews[self.key] = "ok" if image else "no_frame"
        return image

    @callback
    def _handle_coordinator_update(self) -> None:
        """Switch the existing worker when the provider rotates a signed URL."""
        self._sync_source()
        super()._handle_coordinator_update()
