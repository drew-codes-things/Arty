import asyncio
import ipaddress
import re
from http import HTTPStatus
from urllib.parse import urlsplit

import aiohttp

CHECK_PATH = "/v1/home-voice"
CHAT_PATH = "/v1/home-voice/chat"
CHECK_SECONDS = 10
ANSWER_SECONDS = 90
MOST_MESSAGES = 12
HOME_ENDINGS = (".local", ".lan", ".home.arpa", ".internal")
A_NUMBER = re.compile(r"\d+|0x[0-9a-f]*")


class ArtyError(Exception):
    pass


class ArtyRefusedTheKey(ArtyError):
    pass


class ArtyIsBusy(ArtyError):
    pass


class BadAddress(ValueError):
    pass


def is_at_home(host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        is_one_name = "." not in host and A_NUMBER.fullmatch(host) is None
        return host.isascii() and (is_one_name or host.endswith(HOME_ENDINGS))
    return address.is_private or address.is_loopback


def cleaned_address(typed: str) -> str:
    try:
        parts = urlsplit(typed.strip())
        host, _ = parts.hostname, parts.port
    except ValueError as error:
        raise BadAddress("not a web address") from error
    is_only_an_address = parts.path in ("", "/") and not parts.query and not parts.fragment and "@" not in parts.netloc
    if not host or not is_only_an_address or parts.scheme not in ("http", "https"):
        raise BadAddress("not a plain web address")
    if parts.scheme == "http" and not is_at_home(host):
        raise BadAddress("the key would cross the internet unprotected")
    return f"{parts.scheme}://{parts.netloc}"


class ArtyClient:
    def __init__(self, session, address: str, key: str) -> None:
        self._session = session
        self._address = address
        self._headers = {"Authorization": f"Bearer {key}"}

    async def check(self) -> None:
        await self._call("GET", CHECK_PATH, CHECK_SECONDS)

    async def reply(self, messages: list[dict[str, str]]) -> str:
        answer = await self._call("POST", CHAT_PATH, ANSWER_SECONDS, json={"messages": messages[-MOST_MESSAGES:]})
        reply = answer.get("reply") if isinstance(answer, dict) else None
        if not isinstance(reply, str) or not reply.strip():
            raise ArtyError("Arty sent no answer")
        return reply

    async def _call(self, method: str, path: str, seconds: int, **sent):
        try:
            async with asyncio.timeout(seconds):
                async with self._session.request(method, f"{self._address}{path}", headers=self._headers, allow_redirects=False,
                                                 **sent) as response:
                    if response.status in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
                        raise ArtyRefusedTheKey("Arty refused the key")
                    if response.status == HTTPStatus.TOO_MANY_REQUESTS:
                        raise ArtyIsBusy("Arty is busy")
                    if response.status != HTTPStatus.OK:
                        raise ArtyError(f"Arty answered {response.status}")
                    return await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise ArtyError(f"could not reach Arty ({type(error).__name__})") from None
