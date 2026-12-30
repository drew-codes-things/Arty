import contextlib
import contextvars
import hashlib
import json
import os
import re
import stat
import tempfile
import threading
from datetime import datetime
from pathlib import Path

import crisis_turn
import models
import passed_on
import persona_state
import quick_first
import recall_left_out
import secret_scrub
import tryout_places
import turn_limits

from api_support import optional_int
from reply_rules import NOT_FOR_ME, is_a_refusal, is_only_a_deflection, is_only_a_quiz_question


RECENT_CHARS = 300
RECALL_EXCERPT_CHARS = 400
LED_BY_AN_IMPORT = "(left out: written with words from an imported persona file)"


ARCHIVE_READ_BLOCK = 64 * 1024
CHAT_KEY_CHARS = 16
SHARED_PLACE = "shared_place"
CHAT_ID_CHARS = 200
archive_lock = threading.Lock()
current_chat = contextvars.ContextVar("archive_current_chat", default="")
replying_chats: dict[str, int] = {}


class ChatIsReplying(Exception):
    pass


def chat_key(chat_id: str) -> str:
    chat_id = str(chat_id or "")[:CHAT_ID_CHARS]
    return hashlib.sha256(chat_id.encode()).hexdigest()[:CHAT_KEY_CHARS] if chat_id else ""


def begin_chat(key: str) -> None:
    if key:
        with archive_lock:
            replying_chats[key] = replying_chats.get(key, 0) + 1


def end_chat(key: str) -> None:
    if not key:
        return
    with archive_lock:
        remaining = replying_chats.get(key, 0) - 1
        if remaining > 0:
            replying_chats[key] = remaining
        else:
            replying_chats.pop(key, None)


@contextlib.contextmanager
def in_chat(key: str):
    if not key:
        yield
        return
    begin_chat(key)
    token = current_chat.set(key)
    try:
        yield
    finally:
        current_chat.reset(token)
        end_chat(key)


def is_overheard(answer: str) -> bool:
    return answer.strip().strip(".").lower() == NOT_FOR_ME


def message_text(message):
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(part.get("text", "") for part in content if isinstance(part, dict))
    return str(content or "")


def lines_backwards(path: Path):
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        position, leftover = handle.tell(), b""
        while position > 0:
            step = min(ARCHIVE_READ_BLOCK, position)
            position -= step
            handle.seek(position)
            lines = (handle.read(step) + leftover).split(b"\n")
            leftover = lines.pop(0)
            for line in reversed(lines):
                yield line.decode("utf-8", errors="replace")
        yield leftover.decode("utf-8", errors="replace")


def is_archive_record(record) -> bool:
    return isinstance(record, dict) and all(isinstance(record.get(key), str) for key in ("time", "user", "assistant"))


def own_folder(config) -> Path:
    return tryout_places.chat_folders(Path(config["conversations_dir"]))[0]


def archive_records(config):
    for folder in tryout_places.chat_folders(Path(config["conversations_dir"])):
        yield from records_in(folder)


def records_in(folder: Path):
    if not folder.exists():
        return
    for path in sorted(folder.glob("*.jsonl"), reverse=True):
        for line in lines_backwards(path):
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if is_archive_record(record):
                yield record


def is_from_a_remote_model(record: dict) -> bool:
    return models.is_remote(str(record.get("model") or ""))


def replayable_records(config):
    return (record for record in archive_records(config) if not is_from_a_remote_model(record))


def is_left_out_of_recent(reply: str) -> bool:
    return is_only_a_deflection(reply) or is_a_refusal(reply) or is_only_a_quiz_question(reply)


def recent_records(config) -> list[dict]:
    wanted = int(config.get("recent_exchanges", 6))
    if wanted <= 0:
        return []
    records, left = [], recall_left_out.left_out()
    for record in replayable_records(config):
        if recall_left_out.is_from_before_a_forget(record, left):
            break
        if recall_left_out.is_forgotten(record, left) or is_left_out_of_recent(record["assistant"]):
            continue
        records.append(record)
        if len(records) >= wanted:
            break
    return records


def shown_reply(config: dict, record: dict) -> str:
    tools = record.get("tools")
    was_led_by_an_import = isinstance(tools, list) and persona_state.IMPORTED_WORDS in tools
    return LED_BY_AN_IMPORT if was_led_by_an_import and not config.get("persona_style") else record["assistant"]


def recent_exchanges(config):
    lines = [f"[{r['time'][:16].replace('T', ' ')}] User: {r['user'][:RECENT_CHARS]}\n  Arty (you): {shown_reply(config, r)[:RECENT_CHARS]}"
             for r in reversed(recent_records(config))]
    return "\n".join(lines)


def recent_tools(config) -> list[str]:
    used = [name for record in recent_records(config) if isinstance(record.get("tools"), list) for name in record["tools"]]
    return [name for name in dict.fromkeys(used) if isinstance(name, str) and name != persona_state.IMPORTED_WORDS]


def recall_records(config, query, limit=5, left_out=recall_left_out.LeftOut()):
    terms = [term for term in re.findall(r"\w+", (query or "").lower()) if len(term) > 2]
    found = []
    if not terms:
        return found
    for record in replayable_records(config):
        text = f"{record.get('user', '')} {record.get('assistant', '')}".lower()
        matches = all(term in text for term in terms) or (len(terms) > 2 and sum(term in text for term in terms) >= len(terms) - 1)
        if matches and not recall_left_out.is_forgotten(record, left_out):
            found.append(record)
            if len(found) >= max(1, optional_int(limit) or 5):
                break
    return found


def recall(config, query, limit=5):
    if not re.findall(r"\w{3,}", query or ""):
        return "Give me a few key words to search for."
    found = recall_records(config, query, limit, recall_left_out.left_out())
    excerpts = [f"[{r['time'][:16].replace('T', ' ')}] User: {r['user'][:RECALL_EXCERPT_CHARS]}\n  Arty (you): {shown_reply(config, r)[:RECALL_EXCERPT_CHARS]}" for r in found]
    return "\n\n".join(excerpts) if excerpts else f"No past conversations mention: {query}"


def archive_turn(config, user_text, answer, tools_used):
    answer = quick_first.whole(answer)
    tools_used = crisis_turn.marked(tools_used)
    if turn_limits.is_private():
        return
    folder = own_folder(config)
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    record = {"time": now.isoformat(timespec="seconds"), "user": secret_scrub.scrubbed_for_saving(passed_on.kept_words(config, user_text)),
              "assistant": secret_scrub.scrubbed_for_saving(answer), "tools": tools_used, "model": str(config.get("model") or "")}
    if chat := current_chat.get():
        record["chat"] = chat
    if config.get(SHARED_PLACE):
        record[SHARED_PLACE] = True
    with archive_lock, open(folder / f"{now:%Y-%m}.jsonl", "a") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def is_in_chat(line: str, key: str) -> bool:
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return False
    return isinstance(record, dict) and record.get("chat") == key


def split_by_chat(path: Path, key: str) -> tuple[list[str], list[str]]:
    removed, kept = [], []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True):
        (removed if is_in_chat(line, key) else kept).append(line)
    return removed, kept


def write_replacing(path: Path, text: str) -> None:
    mode = path.stat().st_mode
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, stat.S_IMODE(mode))
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def chat_files_with_records(folder: Path, key: str) -> list[tuple[Path, list[str], list[str]]]:
    found = []
    for path in sorted(folder.glob("*.jsonl")):
        removed, kept = split_by_chat(path, key)
        if removed:
            found.append((path, removed, kept))
    return found


def remove_chat(config, key: str, before_removing=lambda records: None) -> list[dict]:
    folder = own_folder(config)
    if not key:
        return []
    with archive_lock:
        if replying_chats.get(key):
            raise ChatIsReplying(key)
        found = chat_files_with_records(folder, key) if folder.exists() else []
        records = [json.loads(line) for _, removed, _ in found for line in removed]
        before_removing(records)
        for path, _, kept in found:
            write_replacing(path, "".join(kept))
        return records
