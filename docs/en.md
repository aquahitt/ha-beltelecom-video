# Beltelecom Video

Watch a camera from the Belarusian **Видеоконтроль** service on a Home Assistant dashboard. This independent community integration uses the provider's cloud API. You need an existing account, authorized access to the camera, HTTPS HLS and Home Assistant Core 2026.3.0 or newer.

![Illustrated dashboard with synthetic footage](media/cover.png)

1. [Add this custom HACS repository](https://my.home-assistant.io/redirect/hacs_repository/?owner=aquahitt&repository=ha-beltelecom-video&category=integration) as **Integration**, download it and restart Home Assistant. Alternatively, extract `beltelecom_video.zip` from the [release](https://github.com/aquahitt/ha-beltelecom-video/releases/latest) next to `configuration.yaml`. Check `custom_components/beltelecom_video/manifest.json` and restart.
2. In **Settings → Devices & services → Add integration**, choose **Beltelecom Video**. Enter the account name, login and password. Select cameras from the list. Use **Reconfigure** to change the selection. Optional automatic discovery adds newly seen cameras only. Add another entry for a different account.
3. Open the camera and use **Add to dashboard**. For live playback set `camera_view: live` on a `picture-entity` card with your actual camera entity ID.

Each login shares one session across its cameras. Home Assistant refreshes the catalog and selected streams every ten minutes. Disable old polling scripts before migration. Streams can be delayed or interrupted as signed URLs rotate. If setup fails, close other viewers, check access on the portal and verify connectivity from the server. For changed credentials follow the reauthentication prompt. Remove the entry before uninstalling so it can attempt to log out.

Credentials and the provider token are stored in Home Assistant. Protect backups and redact logs. No archive browsing, PTZ, talkback or motion events. [MIT](../LICENSE) · [Russian guide](guide.md) · [Video v1.0](https://github.com/aquahitt/ha-beltelecom-video/releases/download/v1.0.0/demo.mp4).
