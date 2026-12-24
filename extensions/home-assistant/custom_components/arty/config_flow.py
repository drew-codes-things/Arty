from typing import Any

try:
    import probatio as schemas
except ImportError:
    import voluptuous as schemas

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import ArtyClient, ArtyError, ArtyRefusedTheKey, BadAddress, cleaned_address
from .const import CONF_ADDRESS, CONF_KEY, DOMAIN

FORM = schemas.Schema({schemas.Required(CONF_ADDRESS): str, schemas.Required(CONF_KEY): str})


class ArtyConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            key = user_input[CONF_KEY].strip()
            try:
                address = cleaned_address(user_input[CONF_ADDRESS])
                await ArtyClient(async_get_clientsession(self.hass), address, key).check()
            except BadAddress:
                errors[CONF_ADDRESS] = "bad_address"
            except ArtyRefusedTheKey:
                errors[CONF_KEY] = "invalid_auth"
            except ArtyError:
                errors["base"] = "cannot_connect"
            else:
                self._async_abort_entries_match({CONF_ADDRESS: address})
                return self.async_create_entry(title="Arty", data={CONF_ADDRESS: address, CONF_KEY: key})
        return self.async_show_form(step_id="user", data_schema=FORM, errors=errors)
