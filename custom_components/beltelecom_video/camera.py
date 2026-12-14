"""Home Assistant camera backed by a rotating HLS source."""

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CAMERA_ID
from .coordinator import VideoCoordinator, VideoEntry

PARALLEL_UPDATES = 0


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
        self._attr_name = self.coordinator.names[key]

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

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Read a frame from the same worker as the live stream."""
        if not self.source:
            return None
        stream = await self.async_create_stream()
        if stream is None:
            return None
        return await stream.async_get_image(width=width, height=height)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Switch the existing worker when the provider rotates a signed URL."""
        if self.stream and self.source and self.stream.source != self.source:
            self.stream.update_source(self.source)
        super()._handle_coordinator_update()
