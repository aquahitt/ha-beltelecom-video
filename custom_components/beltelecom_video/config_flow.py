"""Set up and reauthenticate a Beltelecom camera."""

from hashlib import sha256
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_NAME, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers import selector

from .api import InvalidAuth, ServiceError, VideoClient
from .const import AUTO_ADD, DOMAIN, KNOWN, LAST_LOGIN, SELECTED
from .coordinator import make_client, selected, siblings

_PASSWORD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)


class BeltelecomFlow(ConfigFlow, domain=DOMAIN):
    """Connect an account and choose its cameras."""

    VERSION = 1
    _pending: VideoClient | None = None
    _editing = None

    @callback
    def async_remove(self) -> None:
        if self._pending is not None:
            self.hass.async_create_task(self._pending.logout())
            self._pending = None

    async def _connect(self, data: dict[str, Any]) -> str | None:
        client = make_client(self.hass, data)
        try:
            self._catalog = await client.cameras()
        except ServiceError as exc:
            await client.logout()
            return "invalid_auth" if isinstance(exc, InvalidAuth) else "cannot_connect"
        if not self._catalog:
            await client.logout()
            return "no_cameras"
        self._pending = client
        self._data = {**data, CONF_ACCESS_TOKEN: client.token, LAST_LOGIN: client.last_login}
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            login = user_input[CONF_USERNAME].strip()
            self._title = user_input[CONF_NAME].strip()
            if not login or not self._title or not user_input[CONF_PASSWORD]:
                errors["base"] = "missing_fields"
            else:
                await self.async_set_unique_id(sha256(login.encode()).hexdigest())
                self._abort_if_unique_id_configured()
                if any(e.data[CONF_USERNAME] == login for e in self._async_current_entries()):
                    return self.async_abort(reason="already_configured")
                error = await self._connect(
                    {CONF_USERNAME: login, CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
                if not error:
                    return await self.async_step_cameras()
                errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME, default="Beltelecom Video"): str,
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): _PASSWORD,
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input=None) -> ConfigFlowResult:
        self._editing = entry = self._get_reconfigure_entry()
        coordinator = getattr(entry, "runtime_data", None)
        if not coordinator:
            return self.async_abort(reason="not_loaded")
        await coordinator.async_request_refresh()
        if not coordinator.catalog:
            return self.async_abort(reason="no_cameras")
        self._catalog = {**selected(entry), **coordinator.catalog}
        return await self.async_step_cameras()

    async def async_step_cameras(self, user_input=None) -> ConfigFlowResult:
        entry = self._editing
        errors = {}
        if user_input is not None:
            keys = user_input.get(SELECTED, [])
            if not keys or not set(keys) <= self._catalog.keys():
                errors["base"] = "select_camera"
            else:
                choices = {
                    SELECTED: {k: self._catalog[k] for k in keys},
                    AUTO_ADD: user_input.get(AUTO_ADD, False),
                    KNOWN: list(self._catalog),
                }
                if entry:
                    if any(
                        set(keys).intersection(selected(other))
                        for other in siblings(self.hass, entry)
                    ):
                        return self.async_abort(reason="already_configured")
                    return self.async_update_reload_and_abort(entry, data_updates=choices)
                self._abort_if_unique_id_configured()
                self._pending = None
                return self.async_create_entry(
                    title=self._title, data={**self._data, **choices}
                )
        options = [{"value": k, "label": f"{v} · {k}"} for k, v in self._catalog.items()]
        return self.async_show_form(
            step_id="cameras",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        SELECTED, default=list(selected(entry)) if entry else []
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    ),
                    vol.Required(
                        AUTO_ADD, default=entry.data.get(AUTO_ADD, False) if entry else False
                    ): bool,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors = {}
        if user_input:
            error = await self._connect(
                {
                    CONF_USERNAME: entry.data[CONF_USERNAME],
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
            )
            if error:
                errors["base"] = error
            else:
                others = siblings(self.hass, entry)
                old = make_client(self.hass, dict(entry.data))
                active = self.hass.data.get(DOMAIN, {}).get(entry.data[CONF_USERNAME])
                if active:
                    await active[0].adopt(self._pending)
                self._pending = None
                for other in others:
                    self.hass.config_entries.async_update_entry(
                        other, data={**other.data, **self._data}
                    )
                    self.hass.config_entries.async_schedule_reload(other.entry_id)
                if old.token != self._data[CONF_ACCESS_TOKEN]:
                    await old.logout()
                return self.async_update_reload_and_abort(entry, data_updates=self._data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): _PASSWORD}),
            errors=errors,
        )
