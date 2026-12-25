# Beltelecom Video

Watch a camera from the Belarusian **Видеоконтроль** service on a Home Assistant dashboard. This independent community integration uses the provider's cloud API. You need an existing account, authorized access to the camera, HTTPS HLS and Home Assistant Core 2026.3.0 or newer.

![Illustrated dashboard with synthetic footage](media/cover.png)

1. On Core 2026.11 or newer, open Settings → Marketplace and add `https://github.com/aquahitt/ha-beltelecom-video` by URL. Install the desired version and restart Home Assistant. On older versions, [add this custom HACS repository](https://my.home-assistant.io/redirect/hacs_repository/?owner=aquahitt&repository=ha-beltelecom-video&category=integration) as **Integration**, download it and restart Home Assistant. Alternatively, extract `beltelecom_video.zip` from the [release](https://github.com/aquahitt/ha-beltelecom-video/releases/latest) next to `configuration.yaml`. Check `custom_components/beltelecom_video/manifest.json` and restart.
2. In **Settings → Devices & services → Add integration**, choose **Beltelecom Video**. Enter the account name, login and password. Select cameras from the list. Use **Reconfigure** to change the selection. Enable **Customize camera names** to edit selected cameras together. Clear a field to restore the provider name. An entity name set in Home Assistant takes precedence. Renaming preserves the existing entity ID. Optional automatic discovery adds newly seen cameras only. Add another entry for a different account.
3. Open the camera and use **Add to dashboard**. For live playback set `camera_view: live` on a `picture-entity` card with your actual camera entity ID.

Starting with 1.2.0, compare two entry diagnostics snapshots 20–30 seconds apart with the camera open. Under `streams`, check `hls_outputs`, `last_sequence_sum`, `start_worker`, `worker_error` and `update_source`. The totals cover all current Stream objects in the entry. Sequence numbers can reset when outputs close. Segment progress alone cannot confirm browser playback.

Each login shares one session across its cameras. Home Assistant refreshes the catalog and selected streams every ten minutes. Transient stream URL failures trigger targeted retries after 1, 2 and 4 minutes until the next full refresh. Entry diagnostics report catalog and URL acquisition status, source changes, recoveries and the last preview result. When a preview is unavailable, the camera waits up to six seconds for a keyframe on the same stream. Preview diagnostics distinguish waiting (`waiting`), an expired wait (`timeout`), invalid video data (`decode_error`) and a missing image after waiting (`no_frame`). Downloading diagnostics never starts a video stream. Counters reset when the entry reloads. Verify actual playback on the dashboard. Disable old polling scripts before migration. Streams can be delayed or interrupted as signed URLs rotate. If setup fails, close other viewers, check access on the portal and verify connectivity from the server. For changed credentials follow the reauthentication prompt. Remove the entry before uninstalling so it can attempt to log out.

Credentials and the provider token are stored in Home Assistant. Protect backups and redact logs. No archive browsing, PTZ, talkback or motion events. [MIT](../LICENSE) · [Russian guide](guide.md) · [Video v1.0](https://github.com/aquahitt/ha-beltelecom-video/releases/download/v1.0.0/demo.mp4).

### Beltelecom Live in 1.4.0

Choose `profile: eco` for on-demand playback without an initial snapshot, a three-minute limit and a five-second background delay. Use `profile: standard` for autoplay, a 15-minute limit and a 30-second delay. Both stop when fully off screen. Use `profile: monitor` for continuous viewing with controls hidden until interaction. Explicit settings override the YAML profile. The editor saves individual settings.

Set `stop_offscreen` and `stop_in_background` independently. Both use `background_seconds` (0, 5, 15, 30 or 60). Set `monitor_mode: true` to hide the controls when idle. Leaving the page releases the player in every profile. Inspect `playbackDiagnostics` on the card element for the last 20 local playback events. No images or URLs are logged.

Set `auto_stop_seconds` to `30`, `60`, `180`, `300` or `900` to limit a viewing session. The countdown includes startup, pauses and reconnections. Switching cameras in live mode keeps the same deadline. After expiry, press the play button to start a new session. Reloading the page restarts live mode.

For a shared dashboard, try `playback: on_demand`, `auto_snapshot: false` and `auto_stop_seconds: 180`. For a dedicated monitor, use a separate card with `playback: live`, `stop_in_background: false` and `auto_stop_seconds: 0` (unlimited by default). Other viewers keep their streams. HA may keep HLS active briefly after the last viewer stops.

Choose the primary camera and use **Add camera** for more entities, including cameras from different accounts. Reorder with ↑ or ↓ and remove with ×. In YAML, keep `entity` and optionally add `additional_entities: [camera.parking, camera.entrance]`. Switch with arrows, the dropdown or a horizontal swipe in the normal view. Close the expanded view before switching. Reloading resets the selection. Single-camera cards keep their original layout.

Switching removes the previous player and cancels pending snapshot requests. A single selection waits 220 ms. Taps less than 1.4 seconds apart defer loading for 1.5 seconds.

**Save data while browsing cameras** defaults to on for multi-camera live cards. At 2–5 second intervals, the first two changes start video normally. From the third change the card waits for the previous interval plus half a second, up to 5.5 seconds. Switching again restarts the timer. Intermediate selections do not play live video during this delay. Normal stream startup time follows. Press **Play now** to bypass the delay. Disable the option in the editor or set `save_on_switch: false` to keep the previous behavior. On-demand and single-camera cards are unaffected.

While waiting, the card can show a labeled still from the selected camera. It keeps up to four frames in memory, displays only frames under 30 seconds old and makes no extra requests for them. On-demand cards return to preview or the placeholder. HA can retain previous upstream streams for a while even with only one player in this card.

Choose **Live** (existing default) or **On demand** in the editor. On demand requests one authenticated snapshot and starts video only on tap. The timestamp indicates receipt, not capture. Refresh manually with ↻ or start playback even if the preview fails. Stop with ■ to return to the previous image.

Disable **Load snapshot on open** (`auto_snapshot: false`) for a placeholder without camera requests until you explicitly refresh or play.

YAML options are `playback: live` or `playback: on_demand` and `stop_in_background: true` or `false`. Background stop defaults to enabled only for on-demand cards. After the configured delay (30 seconds by default), the card releases its player. If the browser suspends timers this may happen on return. Live mode resumes unless paused manually. On-demand mode waits for a tap. A snapshot can start an upstream stream. HA timeouts, preload settings and other viewers affect provider traffic.

Use the expand button below the video for fullscreen or an expanded tab view in narrower windows or when fullscreen is restricted. Pinch or use + and − for digital zoom up to 4×. Drag to pan. Tap the scale or press 0 to reset. Tap the video to show controls. Close with × or Escape. Zoom resets on exit. Existing cards need no configuration changes. Restart HA and refresh the dashboard after updating.

The card shows the camera name and hides the standard state label because the entity can remain idle during playback. Connection warnings, entity states and automations are unchanged.

The integration loads its dashboard module automatically. After setup, reload the page, add **Beltelecom Live**, choose a camera by name and entity ID and save. If you previously installed the JS manually, remove only the old /local/beltelecom-live.js resource and refresh the browser. Keep the file to restore the resource if you roll back. Existing dashboard configurations remain valid. The wrapper recreates the built-in live picture card after 20 seconds without progress, backing off to 120 seconds. Checks stop in hidden tabs. The standard more-info dialog is unchanged. If HA changes its internal player markup, revert to the built-in card.

For a 24-hour test, use a dashboard with just one live card. Append `?btc_test=TIMESTAMP` to its URL, replacing TIMESTAMP with the current Unix time in milliseconds. Use `&` if the URL already has a query. Keep the tab visible. The card samples playback every five seconds and stores aggregate counters in the tab’s session storage, or in memory if storage is blocked. Hidden time and gaps longer than ten seconds provide no evidence of playback. After 24 hours the card removes the player when it next runs. Save the summary before closing the tab.
