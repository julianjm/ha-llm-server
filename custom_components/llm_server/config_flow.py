"""Config flow: ask for the server URL, check that /metrics is Basalt, SGLang or vLLM."""
from __future__ import annotations

import asyncio
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import callback
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .const import BACKEND_NAMES, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN, MAX_SCAN_INTERVAL, MIN_SCAN_INTERVAL
from .coordinator import AUTH_ERRORS, LlmServerConfigEntry, headers_for, normalize_url, probe, server_id


KEY_FIELD = {vol.Optional(CONF_API_KEY): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))}
SCHEMA = vol.Schema({vol.Required(CONF_URL): str, **KEY_FIELD})
# Only the key: the URL's host:port is the entry's unique id, which entity and device ids derive from
RECONFIGURE_SCHEMA = vol.Schema(KEY_FIELD)


class LlmServerConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _validate(self, user_input: dict[str, Any], errors: dict[str, str]) -> tuple[dict[str, str], str] | None:
        """Entry data and detected backend for the form's input, or None with `errors` filled in."""
        base = normalize_url(user_input[CONF_URL])
        key = (user_input.get(CONF_API_KEY) or "").strip()
        try:
            backend = await probe(self.hass, base, headers_for(key))
        except aiohttp.ClientResponseError as err:
            errors["base"] = "invalid_auth" if err.status in AUTH_ERRORS else "cannot_connect"
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            errors["base"] = "cannot_connect"
        else:
            if backend is None:
                errors["base"] = "unknown_backend"
            else:
                return {CONF_URL: base, **({CONF_API_KEY: key} if key else {})}, backend
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and (result := await self._validate(user_input, errors)):
            data, backend = result
            await self.async_set_unique_id(server_id(data[CONF_URL]))
            self._abort_if_unique_id_configured(updates={CONF_URL: data[CONF_URL]})
            return self.async_create_entry(title=f"LLM server {server_id(data[CONF_URL])}", data=data,
                                           description_placeholders={"backend": BACKEND_NAMES[backend]})
        return self.async_show_form(step_id="user", data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input),
                                    errors=errors)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change or remove the API key of an existing server."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None and (result := await self._validate({**user_input, CONF_URL: entry.data[CONF_URL]},
                                                                      errors)):
            return self.async_update_reload_and_abort(entry, data=result[0])
        # after an error, keep what was typed rather than going back to the stored key
        schema = self.add_suggested_values_to_schema(RECONFIGURE_SCHEMA,
                                                     user_input if user_input is not None else entry.data)
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors,
                                    description_placeholders={"url": entry.data[CONF_URL]})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: LlmServerConfigEntry) -> OptionsFlow:
        return LlmServerOptionsFlow()


class LlmServerOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        schema = vol.Schema({vol.Required(CONF_SCAN_INTERVAL, default=current):
                             vol.All(vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL))})
        return self.async_show_form(step_id="init", data_schema=schema)
