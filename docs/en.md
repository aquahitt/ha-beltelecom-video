# Beltelecom Video

Watch a camera from the Belarusian **Видеоконтроль** service on a Home Assistant dashboard. This independent community integration uses the provider's cloud API. You need an existing account, authorized access to the camera, a numeric camera ID, HTTPS HLS and Home Assistant Core 2026.3.0 or newer.

![Illustrated dashboard with synthetic footage](media/cover.png)

1. [Add this custom HACS repository](https://my.home-assistant.io/redirect/hacs_repository/?owner=aquahitt&repository=ha-beltelecom-video&category=integration) as **Integration**, download it and restart Home Assistant. Alternatively, extract `beltelecom_video.zip` from the [release](https://github.com/aquahitt/ha-beltelecom-video/releases/latest) next to `configuration.yaml`. Check `custom_components/beltelecom_video/manifest.json` and restart.
2. In **Settings → Devices & services → Add integration**, choose **Beltelecom Video**. Enter a display name, your provider login and password and the numeric ID. Look for `CAMERA_ID` in the old script or `cameras[0].id` in the request body for `cameras/video` when opening your own camera on the provider portal. Never share request headers or signed links.
3. Open the camera and use **Add to dashboard**. For live playback set `camera_view: live` on a `picture-entity` card with your actual camera entity ID.

Each entry manages its own session and refreshes the stream URL every ten minutes. Disable old polling scripts before migration. Streams can be delayed or interrupted as signed URLs rotate. If setup fails, close other viewers, check access on the portal and verify connectivity from the server. For changed credentials follow the reauthentication prompt. Remove the entry before uninstalling so it can attempt to log out.

Credentials and the provider token are stored in Home Assistant. Protect backups and redact logs. No archive browsing, PTZ, talkback or motion events. [MIT](../LICENSE) · [Russian guide](guide.md) · [Video](https://github.com/aquahitt/ha-beltelecom-video/releases/download/v1.0.0/demo.mp4).
