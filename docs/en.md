# Beltelecom Video

Watch a camera from the Belarusian **Видеоконтроль** service on a Home Assistant dashboard. This independent community integration uses the provider's cloud API. You need an existing account, authorized access to the camera, HTTPS HLS and Home Assistant Core 2026.3.0 or newer.

![Illustrated dashboard with synthetic footage](media/cover.png)

1. [Add this custom HACS repository](https://my.home-assistant.io/redirect/hacs_repository/?owner=aquahitt&repository=ha-beltelecom-video&category=integration) as **Integration**, download it and restart Home Assistant. Alternatively, extract `beltelecom_video.zip` from the [release](https://github.com/aquahitt/ha-beltelecom-video/releases/latest) next to `configuration.yaml`. Check `custom_components/beltelecom_video/manifest.json` and restart.
2. In **Settings → Devices & services → Add integration**, choose **Beltelecom Video**. Enter the account name, login and password. Select cameras from the list. Use **Reconfigure** to change the selection. Enable **Customize camera names** to edit selected cameras together. Clear a field to restore the provider name. An entity name set in Home Assistant takes precedence. Renaming preserves the existing entity ID. Optional automatic discovery adds newly seen cameras only. Add another entry for a different account.
3. Open the camera and use **Add to dashboard**. For live playback set `camera_view: live` on a `picture-entity` card with your actual camera entity ID.

Starting with 1.2.0, compare two entry diagnostics snapshots 20–30 seconds apart with the camera open. Under `streams`, check `hls_outputs`, `last_sequence_sum`, `start_worker`, `worker_error` and `update_source`. The totals cover all current Stream objects in the entry. Sequence numbers can reset when outputs close. Segment progress alone cannot confirm browser playback.

Each login shares one session across its cameras. Home Assistant refreshes the catalog and selected streams every ten minutes. Transient stream URL failures trigger targeted retries after 1, 2 and 4 minutes until the next full refresh. Entry diagnostics report catalog and URL acquisition status, source changes, recoveries and the last preview result. Downloading diagnostics never starts a video stream. Counters reset when the entry reloads. Verify actual playback on the dashboard. Disable old polling scripts before migration. Streams can be delayed or interrupted as signed URLs rotate. If setup fails, close other viewers, check access on the portal and verify connectivity from the server. For changed credentials follow the reauthentication prompt. Remove the entry before uninstalling so it can attempt to log out.

Credentials and the provider token are stored in Home Assistant. Protect backups and redact logs. No archive browsing, PTZ, talkback or motion events. [MIT](../LICENSE) · [Russian guide](guide.md) · [Video v1.0](https://github.com/aquahitt/ha-beltelecom-video/releases/download/v1.0.0/demo.mp4).

### Optional dashboard recovery in 1.2.0

Copy only `custom_components/beltelecom_video/live-card.js` to `/config/www/beltelecom-live.js`. Restart HA if you just created www. Add `/local/beltelecom-live.js?v=1.2.0` as a JavaScript module under dashboard resources and reload the page. Use `type: custom:beltelecom-live` and `entity: camera.dvor` with your camera ID. The wrapper recreates the built-in live picture card after 20 seconds without progress, backing off to 120 seconds. Checks stop in hidden tabs. The standard more-info dialog is unchanged. If HA changes its internal player markup, revert to the built-in card.

For a 24-hour test, use a dashboard with just one live card. Append `?btc_test=TIMESTAMP` to its URL, replacing TIMESTAMP with the current Unix time in milliseconds. Use `&` if the URL already has a query. Keep the tab visible. The card samples playback every five seconds and stores aggregate counters in the tab’s session storage, or in memory if storage is blocked. Hidden time and gaps longer than ten seconds provide no evidence of playback. After 24 hours the card removes the player when it next runs. Save the summary before closing the tab.
