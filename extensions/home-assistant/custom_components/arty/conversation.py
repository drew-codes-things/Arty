import logging
from typing import Literal

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import ArtyClient, ArtyError, ArtyIsBusy, ArtyRefusedTheKey
from .const import CONF_ADDRESS, CONF_KEY

_LOGGER = logging.getLogger(__name__)

SPOKEN_ROLES = ("user", "assistant")
KEY_REFUSED = "Arty no longer accepts the key Home Assistant uses, so I couldn't ask it."
BUSY = "Arty is busy. Try again in a moment."
NOT_REACHED = "I couldn't get an answer from Arty just now."


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    client = ArtyClient(async_get_clientsession(hass), config_entry.data[CONF_ADDRESS], config_entry.data[CONF_KEY])
    async_add_entities([ArtyConversationEntity(config_entry.entry_id, client)])


def said_so_far(text: str, content: list) -> list[dict[str, str]]:
    said = [{"role": item.role, "content": item.content} for item in content if item.role in SPOKEN_ROLES and item.content]
    asked = {"role": "user", "content": text}
    return said if said and said[-1] == asked else [*said, asked]


class ArtyConversationEntity(conversation.ConversationEntity):
    _attr_has_entity_name = True
    _attr_name = "Arty"

    def __init__(self, entry_id: str, client: ArtyClient) -> None:
        self._attr_unique_id = entry_id
        self._client = client

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        return MATCH_ALL

    async def _async_handle_message(self, user_input: conversation.ConversationInput,
                                    chat_log: conversation.ChatLog) -> conversation.ConversationResult:
        reply = await self._answer(said_so_far(user_input.text, chat_log.content))
        chat_log.async_add_assistant_content_without_tools(conversation.AssistantContent(agent_id=self.entity_id, content=reply))
        return conversation.async_get_result_from_chat_log(user_input, chat_log)

    async def _answer(self, messages: list[dict[str, str]]) -> str:
        try:
            return await self._client.reply(messages)
        except ArtyRefusedTheKey:
            _LOGGER.warning("Arty refused the key; make a new one and add Arty again")
            return KEY_REFUSED
        except ArtyIsBusy:
            return BUSY
        except ArtyError as error:
            _LOGGER.warning("No answer from Arty: %s", error)
            return NOT_REACHED
