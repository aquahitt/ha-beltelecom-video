"""Allow-listed account health counters without provider or entity identifiers."""

from collections import Counter
from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import VideoEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VideoEntry
) -> dict[str, Any]:
    """Report existing observations only. No video or network access is required."""
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is None:
        return {"loaded": False}
    sources = (coordinator.data or {}) if coordinator.last_update_success else {}
    previews = Counter(
        coordinator.previews.get(key, "not_checked") if sources.get(key) else "no_source"
        for key in coordinator.names
    )
    streams = {
        "created": 0,
        "unavailable": 0,
        "hls_outputs": 0,
        "last_sequence_sum": 0,
        "start_worker": 0,
        "worker_error": 0,
        "update_source": 0,
    }
    for stream in list(coordinator.streams.values()):
        streams["created"] += 1
        streams["unavailable"] += int(not stream.available)
        if (output := stream.outputs().get("hls")) is not None:
            streams["hls_outputs"] += 1
            streams["last_sequence_sum"] += max(0, output.last_sequence)
        stats = stream.get_diagnostics()
        for key in ("start_worker", "worker_error", "update_source"):
            value = stats.get(key)
            if type(value) is int and value >= 0:
                streams[key] += value
    return {
        "loaded": True,
        "streams": streams,
        "coordinator_success": coordinator.last_update_success,
        "has_source": any(sources.values()),
        "previews": dict(previews),
        "full_refreshes": coordinator.full_refreshes,
        "source_changes": coordinator.source_changes,
        "source_recoveries": coordinator.source_recoveries,
        "catalog": coordinator.catalog_status,
        "selected_count": len(coordinator.names),
        "sources": dict(Counter(coordinator.status.values())),
        "retry_count": coordinator.pending_retries,
    }
