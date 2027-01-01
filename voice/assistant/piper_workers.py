import asyncio
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

HELP_WORKERS = 4
HELP_NUMBER = re.compile(r"\b(?:call|ring|dial|phone|text)\b[^.!?\n]{0,30}?(?<!\d)(?:999|112)(?!\d)|(?<!\d)(?:116 ?123|85258|0800 ?1111|0808 ?\d{4} ?\d{3}|0808 ?\d{3} ?\d{4})(?!\d)", re.I)

for_help = ThreadPoolExecutor(HELP_WORKERS, thread_name_prefix="help")


def has_a_help_number(text: str) -> bool:
    return bool(HELP_NUMBER.search(text))


async def said_by_piper(wav: Callable[[str], bytes], text: str, is_help: bool = False) -> bytes:
    if not is_help:
        return await asyncio.to_thread(wav, text)
    return await asyncio.get_running_loop().run_in_executor(for_help, wav, text)
