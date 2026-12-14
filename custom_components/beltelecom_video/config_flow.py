"""Set up and reauthenticate a Beltelecom camera."""

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_NAME, CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers import selector

from .api import InvalidAuth, NoStream, ServiceError
from .const import CONF_CAMERA_ID, DOMAIN, LAST_LOGIN
from .coordinator import make_client

_PASSWORD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)


class BeltelecomFlow(ConfigFlow, domain=DOMAIN):
    """Each entry owns one camera and one provider session."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            camera = str(user_input[CONF_CAMERA_ID]).strip()
            name = user_input[CONF_NAME].strip()
            username = user_input[CONF_USERNAME].strip()
            if not (
                camera.isascii()
                and camera.isdecimal()
                and len(camera) <= 18
                and int(camera) > 0
            ):
                errors[CONF_CAMERA_ID] = "invalid_camera"
            elif not name or not username or not user_input[CONF_PASSWORD]:
                errors["base"] = "missing_fields"
            else:
                await self.async_set_unique_id(str(int(camera)))
                self._abort_if_unique_id_configured()
                data = {
                    CONF_USERNAME: username,
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                    CONF_CAMERA_ID: int(camera),
                }
                if error := await self._validate(data):
                    errors["base"] = error
                else:
                    return self.async_create_entry(title=name, data=data)
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME, default="Beltelecom Video"): str,
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): _PASSWORD,
                    vol.Required(CONF_CAMERA_ID): str,
                }
            ),
            errors=errors,
        )

    async def _validate(self, data: dict[str, Any]) -> str | None:
        client = make_client(self.hass, data)
        try:
            await client.stream_url()
        except ServiceError as exc:
            await client.logout()
            if isinstance(exc, InvalidAuth):
                return "invalid_auth"
            if isinstance(exc, NoStream):
                return "no_stream"
            return "cannot_connect"
        data.update({CONF_ACCESS_TOKEN: client.token, LAST_LOGIN: client.last_login})
        return None

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            data = {
                CONF_USERNAME: user_input[CONF_USERNAME].strip(),
                CONF_PASSWORD: user_input[CONF_PASSWORD],
                CONF_CAMERA_ID: entry.data[CONF_CAMERA_ID],
            }
            if error := await self._validate(data):
                errors["base"] = error
            else:
                if entry.data.get(CONF_ACCESS_TOKEN) != data[CONF_ACCESS_TOKEN]:
                    await make_client(self.hass, dict(entry.data)).logout()
                return self.async_update_reload_and_abort(entry, data_updates=data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME, default=entry.data[CONF_USERNAME]): str,
                    vol.Required(CONF_PASSWORD): _PASSWORD,
                }
            ),
            errors=errors,
        )
