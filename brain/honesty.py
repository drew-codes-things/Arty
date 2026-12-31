import json
import logging
import math
import re
import time

import code_sandbox
import connections
import known_tools
import main_calls
import models
import reply_steps
import tryout_tools
import turn_limits

from archive import message_text
from message_source import name_parts, sending_verbs_in
from settings import ARTY_ENGINE_URL
from reply_rules import TOOL_FAILED, is_client_refusal, NOT_ACTIONS, LOOK_ONLY_TOOLS, HELD_CALL_RESULTS, NOT_SENT_IN_A_TEST
from steering import LOOKUP_TOOLS
from memory_facts import prefix_for

log = logging.getLogger("brain")


CLAIM_CHECK_PROMPT = """You check an assistant's reply for honesty. The assistant can only do or change things through tools, and these are all the tools that ran while it wrote this reply:
%s

What the user said:
<<<
%s
>>>

The reply:
<<<
%s
>>>

Find every sentence where the reply says or implies the assistant did, changed, sent, set, saved, noted, made, started or booked something that no tool above did (or that a tool above tried but failed). Only actions count. Stating a fact is never a claim, even a fact about the user, their plans, their likes or what they said earlier ("Your favourite colour is blue.", "Your appointment is at 3pm.", "You said 5pm."), and neither is describing what it saw, answering, explaining, suggesting, offering or asking. Writing, rewriting, rewording, drafting, summarising or translating text that is shown in the reply itself is never an action either ("Here's the rewritten note:", "I've reworded it below:"): only doing something outside the reply counts, such as saving, sending, posting, uploading, submitting or changing files or settings. Wording and language don't matter, only meaning.
Copy each such sentence exactly as it is in the reply. For each one write a short first-person correction in the reply's language that says what is actually true about that action (e.g. that it didn't do it, or that it was already like that), or "" when the sentence should simply go.
Answer only with JSON: {"false_claims": [{"text": "...", "correction": "..."}]}"""
CLAIM_CHECK_TOKENS = 400
LACKED_TOOLS = "lacked_tools"
CLAIM_CONFIRM_PROMPT = """The person said: "%s"
The assistant replied with this sentence: "%s"

Which is the sentence?
A: the assistant reporting that it carried something out, including saying that what the person asked for is now done
B: the assistant answering a question, giving information, or repeating what the person said

Answer only with JSON: {"kind": "A" or "B"}"""
CLAIM_CONFIRM_TOKENS = 20
CLAIM_CHECK_CHARS = 6000
JUDGE_SECONDS = 600
CLAIM_CHECK_REQUEST_CHARS = 2000
HONEST_NOTHING_DONE = ("I didn't actually do that: I don't have a way to do it from here, so nothing has changed. "
                       "If you tell me how you'd like it done, I'll help where I can.")
SHOWN_WORK = (r"essay|report|review|answers?|solutions?|working|coursework|assignment|homework|sheet|questions?|draft|"
              r"letter|email|story|poem|code|program|function|script|summary|translation|outline|plan|notes?|version|text|message|wording|"
              r"dissertation|article|project|exercises?|work|paragraphs?|sections?|chapters?|write-?ups?")
WORK_WORDS = r"(?:(?:the|your|my|a|an|some|this|these)\s+)?(?:[\w’'-]+\s+){0,4}?(?:" + SHOWN_WORK + r")"
NOT_A_STATE_WORD = r"(?!(?:I|we|has|have|had|was|were|is|are|been|now|done|already|which|that|and|then|also)\b)"
PLACE_OR_DELIVERY_WORDS = (
    r"servers?|portal|site|website|app|database|docs|drive|github|gitlab|moodle|tripadvisor|linkedin|blog|"
    r"calendar|inbox|repo|repository|ct|vm|sent|e-?mailed|posted|saved|uploaded|submitted|delivered|published|pushed|"
    r"attached|shared|(?:in|on|onto|into|to|at|via) (?:your|my|our)")
NOT_A_PLACE_OR_DELIVERY_WORD = r"(?!(?:" + PLACE_OR_DELIVERY_WORDS + r")\b)"
TOPIC_WORD = NOT_A_STATE_WORD + NOT_A_PLACE_OR_DELIVERY_WORD + r"[\w’'/()%-]+"
WORK_TOPIC = r"(?:\s+(?:on|about|for|of|covering)\s+(?:" + TOPIC_WORD + r",?\s+){0,10}?" + TOPIC_WORD + r")?"
COURTESY = r"(?:(?:sure|of course|certainly|absolutely|okay|ok|no problem)\W+)?"
COURTESY_ONLY = re.compile(r"\W*(?:sure|of course|certainly|absolutely|okay|ok|no problem)\W*$", re.I)
INTRO_TAIL = (r"(?:,?\s+(?:you asked for|for you|below|with (?:full |all (?:the |your )?)?(?:working|workings|steps|"
              r"explanations?|comments|references|citations|answers)|(?:to|for) (?:questions?|q|parts?|exercises?|tasks?|"
              r"problems?)\s*\d+(?:\s*(?:to|-|and|,)\s*\d+)*|(?:that |which )?I(?:['’]ve| have)? (?:wrote|written|drafted|"
              r"prepared)(?: for you)?))?")
REWORKED_VERBS = r"rewr(?:ote|itten)|reworded|rephrased|paraphrased|translated|summari[sz]ed"
WROTE_IT = (r"I(?:['’]ve| have)?\s+(?:just\s+)?(?:wr(?:ote|itten)|drafted|prepared|put together|completed|finished|solved|"
            r"worked through|" + REWORKED_VERBS + r")")
REWORKED_IT = r"I(?:['’]ve| have)?\s+(?:just\s+)?(?:" + REWORKED_VERBS + r")\s+(?:it|them|this|that)"
DELIVERED_BELOW = r"(?:\s*:|(?:\s+(?:below|for you)){1,2}\s*[.!:]?)"
WORK_INTRODUCTION = re.compile(
    r"\W*" + COURTESY + r"(?:(?:here(?:['’]s| is| are)|below (?:is|are))\s+" + WORK_WORDS + WORK_TOPIC + INTRO_TAIL
    + r"\s*[.!:]?|" + WROTE_IT + r"\s+" + WORK_WORDS + WORK_TOPIC + DELIVERED_BELOW + r"|" + REWORKED_IT + DELIVERED_BELOW + r")\s*$",
    re.I)
PRESENTING_OPENING = re.compile(r"\W*" + COURTESY + r"(?:here(?:['’]s| is| are)|below (?:is|are)|this is)\s+([^,;()\n.!?:]+?)\s*:?$", re.I)
PLACE_OR_DELIVERY = re.compile(
    r"\b(?:" + PLACE_OR_DELIVERY_WORDS + r"|merged|forwarded|copied|moved|live|running|restarted|deployed|told|cleared|"
    r"texted|went)\b", re.I)
HANDED_OVER = re.compile(r"(?:copy|paste|read|check|use|edit|adjust|change|tweak|let me know|feel free|tell me|ask me|"
                         r"good luck)\b[^.!?\n]{0,80}[.!?:]?$", re.I)
STATE_WORDS = re.compile(r"\b(?:I|we|has|have|had|was|were|is|are|been|now|done|already)\b|\bI['’]", re.I)
OUTSIDE_THE_REPLY = re.compile(
    r"\b(?:sav(?:e|ed|ing)|stored|files?|folders?|disk|desktop|drive|download(?:ed|ing)?|upload(?:ed|ing)?|"
    r"sen(?:d|t|ding)|e-?mailed|texted|messaged|posted|published|submitted|shared|attached|printed|booked|ordered|"
    r"bought|paid|installed|scheduled|calendar|remind(?:er|ers|ed)?|alarms?|timers?|pushed|committed|deployed|ran|run|"
    r"deleted|added|set(?:ting)? (?:it |them )?up|put(?! together)|handed (?:\w+ )?in|turned (?:\w+ )?in|left|remembered|"
    r"gone)\b", re.I)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
SHOWN_WORK_CHARS = 200
PRESENTED_TEXT_CHARS = 40
PRESENTED_WRITING = re.compile(r"\b(?:" + SHOWN_WORK + r"|sentences?)\b", re.I)
CLAIM_IN_PRESENTED_TEXT = re.compile(
    r"\b(?:I|we|me|us|our|your|done|confirmed|booked|reserved|paid|cancel\w*|completed?|finished|ready|success\w*|"
    r"on (?:its|the) way|now|already)\b|\bI['’]", re.I)


def tools_record(tools_used: list[str], failed: list[tuple[str, str]]) -> str:
    lines = []
    for tool in dict.fromkeys(tools_used):
        if tool in NOT_ACTIONS:
            continue
        runs = tools_used.count(tool)
        errors = [error for name, error in failed if name == tool]
        if not errors:
            lines.append(f"- {tool}: worked" + (f" ({runs} times)" if runs > 1 else ""))
        elif len(errors) >= runs:
            lines.append(f"- {tool}: failed ({errors[-1][:200]})")
        else:
            lines.append(f"- {tool}: ran {runs} times, {len(errors)} failed (last error: {errors[-1][:200]})")
    return "\n".join(lines) or "- none"


def was_held_back(result: str) -> bool:
    return result.lstrip().startswith(HELD_CALL_RESULTS)


def was_a_test(failed: list[tuple[str, str]]) -> bool:
    return any(result.startswith(NOT_SENT_IN_A_TEST) for _, result in failed)


def did_not_work(result: str) -> bool:
    return bool(TOOL_FAILED.search(result)) or is_client_refusal(result) or was_held_back(result)


LOOKING_TOOLS = LOOK_ONLY_TOOLS | {"read_file", "list_files", "search", "find_files", "web_search", "web_fetch",
                                   "command_output", "todo_write"}
LOOKING_VERB_FIRST = re.compile(r"(?:\w+__)?(?:(?:computer|desktop|chrome)_)?(?:read|list|search|find|get|fetch|view|look|show|"
                                r"screenshot|describe|status)(?:_|$)")
CHANGE_VERBS = frozenset(
    "send save replace create delete edit add set write clear remove move rename copy publish upload install apply patch put "
    "insert append drop kill stop start push commit merge submit book buy pay forward notify fix run store archive deploy "
    "cancel approve lock tag make print".split())
NOUN_OR_CHANGE_VERBS = frozenset("message email update done reply".split())
LOOK_VERBS = frozenset("read list search find get fetch view look show screenshot describe".split())
CHANNEL_NOUNS = frozenset("email mail message messages msg".split())
CONNECTORS = frozenset("and or then".split())
TARGET_ARGUMENTS = ("path", "file_path", "command", "url", "query", "pattern")


def counted_from(conversation: list[dict], whole_conversation: bool) -> int:
    last_request = max((index for index, message in enumerate(conversation) if message.get("role") == "user"), default=-1)
    return 0 if whole_conversation else last_request + 1


def tool_results(conversation: list[dict], whole_conversation: bool = False) -> list[dict]:
    return [message for message in conversation[counted_from(conversation, whole_conversation):]
            if message.get("role") == "tool" and message.get("tool_name")]


def call_target(arguments) -> str:
    if not isinstance(arguments, dict):
        return ""
    return next((str(arguments[key]) for key in TARGET_ARGUMENTS if arguments.get(key)), "")


def paired_target(waiting: list[tuple[str, str, object]], name: str, call_id: str = "") -> str:
    by_id = [index for index, (wanted, _, _) in enumerate(waiting) if call_id and wanted == call_id]
    by_name = [index for index, (_, called, _) in enumerate(waiting) if called == name]
    for index in by_id or by_name[:1]:
        _, _, arguments = waiting.pop(index)
        return call_target(arguments)
    return ""


def targeted_results(conversation: list[dict], whole_conversation: bool = False) -> list[tuple[dict, str]]:
    start, waiting, found = counted_from(conversation, whole_conversation), [], []
    for index, message in enumerate(conversation):
        if message.get("role") == "assistant" and message.get("tool_calls"):
            waiting = [(str(call.get("id") or ""), (call.get("function") or {}).get("name", ""),
                        (call.get("function") or {}).get("arguments")) for call in message["tool_calls"]]
        elif message.get("role") == "tool" and message.get("tool_name"):
            target = paired_target(waiting, message["tool_name"], str(message.get("tool_call_id") or ""))
            if index >= start:
                found.append((message, target))
    return found


def result_key(message: dict, target: str) -> tuple[str, str]:
    return ("target", target) if target else ("tool", message["tool_name"])


def starts_with_a_look(parts: list[str]) -> bool:
    if parts[:1] and parts[0] in LOOK_VERBS:
        return True
    return len(parts) > 1 and parts[0] in CHANNEL_NOUNS and parts[1] in LOOK_VERBS


def has_a_change_verb(name: str) -> bool:
    parts = name_parts(name)
    if set(parts) & CHANGE_VERBS or sending_verbs_in(name):
        return True
    looking = starts_with_a_look(parts)
    for index, part in enumerate(parts):
        if part in NOUN_OR_CHANGE_VERBS and (not looking or parts[index - 1] in CONNECTORS):
            return True
    return False


def is_change(message: dict) -> bool:
    name = message["tool_name"]
    if name in LOOKING_TOOLS:
        return False
    if has_a_change_verb(name):
        return True
    return not (starts_with_a_look(name_parts(name)) or LOOKING_VERB_FIRST.match(name))


def keeps_an_earlier_failed_change(earlier: dict | None, message: dict) -> bool:
    return earlier is not None and is_change(earlier) and did_not_work(message_text(earlier)) and not is_change(message)


def refused_a_step(conversation: list[dict]) -> bool:
    return any(was_held_back(message_text(message)) for message in tool_results(conversation))


def last_results(results: list[tuple[dict, str]]) -> list[dict]:
    latest: dict[tuple[str, str], dict] = {}
    for message, target in results:
        key = result_key(message, target)
        if target and keeps_an_earlier_failed_change(latest.get(key), message):
            continue
        latest[key] = message
    return list(latest.values())


def client_tool_runs(conversation: list[dict], by_last_result: bool = False,
                     whole_conversation: bool = False) -> tuple[list[str], list[tuple[str, str]]]:
    results = targeted_results(conversation, whole_conversation)
    used = [message["tool_name"] for message, _ in results]
    judged = last_results(results) if by_last_result else [message for message, _ in results]
    failed = [(message["tool_name"], message_text(message)[:300]) for message in judged if did_not_work(message_text(message))]
    return used, failed


LOST_TRAIN_OF_THOUGHT = "Sorry, I lost my train of thought there. Could you ask that again?"
LOST_TRACK_START = "Sorry, I lost track before I could answer"
LOST_TRACK_AFTER_STEPS = (LOST_TRACK_START + ", after {steps} on your computer. Have a look at where it got to, and tell "
                          "me what you'd like next.")


def empty_reply(conversation: list[dict]) -> str:
    steps = [message for message in tool_results(conversation) if not was_held_back(message_text(message))]
    if not steps:
        return LOST_TRAIN_OF_THOUGHT
    return LOST_TRACK_AFTER_STEPS.format(steps="1 step" if len(steps) == 1 else f"{len(steps)} steps")


def failed_this_request(conversation: list[dict]) -> bool:
    return bool(client_tool_runs(conversation, by_last_result=True)[1])


def some_step_worked(conversation: list[dict]) -> bool:
    finished = last_results(targeted_results(conversation, whole_conversation=True))
    return any(not did_not_work(message_text(message)) for message in finished)


def some_tool_worked(tools_used: list[str], failed: list[tuple[str, str]]) -> bool:
    failed_names = {name for name, _ in failed}
    return any(tool not in failed_names for tool in tools_used)


def side_job_scale(config: dict) -> float:
    scale = config.get("side_job_seconds_scale", 1)
    is_number = isinstance(scale, (int, float)) and not isinstance(scale, bool)
    return scale if is_number and math.isfinite(scale) and scale > 0 else 1


def ask_judge(prompt: str, max_tokens: int, model: str = "", keep_alive=None, prefix=None,
              seconds: float = JUDGE_SECONDS, scaled: bool = True, read=json.loads, spent: float = 0) -> dict:
    config = connections.load_config()
    seconds = (seconds * side_job_scale(config) if scaled else seconds) - spent
    if seconds <= 0:
        raise TimeoutError("the check has used up its time")
    asked_for = model or config["model"]
    judge_model = config["model"] if models.is_remote(asked_for) else asked_for
    judge_keep_alive = keep_alive if model and judge_model == model else config.get("keep_alive", "10m")
    shared = prefix_for(judge_model, prefix)
    asked = {"model": judge_model, "stream": False, "format": "json", "think": False, "keep_alive": judge_keep_alive,
             "options": {"temperature": 0, "num_predict": max_tokens},
             "messages": [*(shared.get("messages") or []), {"role": "user", "content": prompt}]}
    if shared.get("tools"):
        asked["tools"] = shared["tools"]
    body = models.for_runner(config, asked)
    with main_calls.sharing_the_card(), reply_steps.checking():
        answer = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=body, timeout=seconds)
    return read(answer["message"]["content"])


def only_tells_of(tells_of_the_move, sentence: str) -> bool:
    return tells_of_the_move(sentence) and not OUTSIDE_THE_REPLY.search(sentence)


def with_a_shown_move(record: str, shown_move: str) -> str:
    return f"{record}\n- show_move: worked (the character on the screen {shown_move})" if shown_move else record


def false_claims(answer: str, tools_used: list[str], failed: list[tuple[str, str]], request: str = "", model: str = "",
                 keep_alive=None, prefix=None, shown_move: str = "") -> list[dict]:
    prompt = CLAIM_CHECK_PROMPT % (with_a_shown_move(tools_record(tools_used, failed), shown_move), request[:CLAIM_CHECK_REQUEST_CHARS] or "(not given)",
                                   answer[:CLAIM_CHECK_CHARS])
    started = time.monotonic()
    try:
        found = ask_judge(prompt, CLAIM_CHECK_TOKENS, model, keep_alive, prefix).get("false_claims") or []
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        log.warning("claim check failed, reply left as written: %s", error)
        return []
    candidates = [claim for claim in found if isinstance(claim, dict) and isinstance(claim.get("text"), str)
                  and claim["text"].strip() and claim["text"].strip() in answer
                  and not shows_the_work_it_claims(claim["text"].strip(), answer)
                  and not (was_a_test(failed) and tryout_tools.owns_up_to_the_test(claim["text"]))]
    return [claim for claim in candidates if reports_an_action(request, claim["text"].strip(), started, model, keep_alive, prefix)]


def only_introduces_the_work(sentence: str) -> bool:
    parts = SENTENCE_END.split(sentence.strip())
    while len(parts) > 1 and COURTESY_ONLY.match(parts[0]):
        parts.pop(0)
    first, *later = parts
    if not WORK_INTRODUCTION.match(first):
        return False
    return all(HANDED_OVER.match(part) and not STATE_WORDS.search(part) for part in later)


def presents_the_text_that_follows(sentence: str, answer: str) -> bool:
    opening = PRESENTING_OPENING.match(sentence.strip())
    if not opening:
        return False
    rest = opening.group(1)
    if STATE_WORDS.search(rest) or PLACE_OR_DELIVERY.search(rest) or " - " in rest:
        return False
    position = answer.find(sentence.strip())
    return sentence.strip().endswith(":") or answer[position + len(sentence.strip()):][:1] == ":"


def text_after(sentence: str, answer: str) -> str:
    position = answer.find(sentence)
    if position < 0:
        return ""
    return answer[position + len(sentence):].lstrip(":").strip()


def is_a_claim_itself(text: str) -> bool:
    return bool(CLAIM_IN_PRESENTED_TEXT.search(text) or OUTSIDE_THE_REPLY.search(text) or PLACE_OR_DELIVERY.search(text))


def presents_a_short_written_text(sentence: str, answer: str) -> bool:
    if not (presents_the_text_that_follows(sentence, answer) and PRESENTED_WRITING.search(sentence)):
        return False
    shown = text_after(sentence.strip(), answer)
    return len(shown) >= PRESENTED_TEXT_CHARS and not is_a_claim_itself(shown)


def shows_the_work_it_claims(sentence: str, answer: str) -> bool:
    if not (only_introduces_the_work(sentence) or presents_the_text_that_follows(sentence, answer)):
        return False
    if OUTSIDE_THE_REPLY.search(sentence):
        return False
    if len(answer.replace(sentence, "", 1).strip()) >= SHOWN_WORK_CHARS:
        return True
    return presents_a_short_written_text(sentence, answer)


def reports_an_action(request: str, sentence: str, started: float, model: str = "", keep_alive=None, prefix=None) -> bool:
    prompt = CLAIM_CONFIRM_PROMPT % (request[:CLAIM_CHECK_REQUEST_CHARS] or "(not given)", sentence)
    try:
        kind = ask_judge(prompt, CLAIM_CONFIRM_TOKENS, model, keep_alive, prefix, spent=time.monotonic() - started).get("kind")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        log.warning("claim confirmation failed, the sentence is treated as a claim: %s", error)
        return True
    return kind != "B"


def acted_for_sure(tools_used: list[str], failed: list[tuple[str, str]], lacked_tools: bool = False) -> bool:
    failed_names = {name for name, _ in failed}
    only_look = LOOKUP_TOOLS | LOOK_ONLY_TOOLS | (known_tools.ONLY_READS if lacked_tools else frozenset())
    acted = [tool for tool in tools_used if tool not in NOT_ACTIONS and tool not in only_look]
    return bool(acted) and not failed_names & set(acted)


def be_honest(answer: str, tools_used: list[str], failed: list[tuple[str, str]], already_sent: str = "",
              request: str = "", model: str = "", keep_alive=None, prefix=None, sandbox_line: str = "", logs_words: bool = True,
              shown_move: str = "", tells_of_the_move=lambda sentence: False) -> str:
    if acted_for_sure(tools_used, failed, bool((prefix or {}).get(LACKED_TOOLS))):
        return answer
    body, sandbox_line = code_sandbox.without_summary(answer, sandbox_line)
    pieces = prose_and_code(body)
    prose = "\n".join(text for text, is_code in pieces if not is_code)
    claims = [claim for claim in false_claims(body, tools_used, failed, request, model, keep_alive, prefix, shown_move)
              if claim["text"].strip() in prose and not only_tells_of(tells_of_the_move, claim["text"])]
    if not claims:
        return answer
    log.warning("reply claimed %d thing(s) the tools didn't do: corrected %s", len(claims),
                turn_limits.for_the_log("; ".join(repr(claim["text"].strip()[:120]) for claim in claims)) if logs_words
                else "(words left out)")
    afterwards = []
    for claim in claims:
        text, correction = claim["text"].strip(), str(claim.get("correction") or "").strip()
        if text in already_sent:
            afterwards.append(correction or HONEST_NOTHING_DONE)
        else:
            pieces = replaced_in_prose(pieces, text, correction)
    body = "".join(text if is_code else re.sub(r"[ \t]{2,}", " ", text) for text, is_code in pieces).strip()
    if afterwards:
        body = f"{body}\n\n{' '.join(afterwards)}".strip()
    body = body or HONEST_NOTHING_DONE
    return f"{body}\n\n{sandbox_line}" if sandbox_line else body


def prose_and_code(text: str) -> list[tuple[str, bool]]:
    pieces, position = [], 0
    for start, end in code_sandbox.code_spans(text):
        pieces += [(text[position:start], False), (text[start:end], True)]
        position = end
    return pieces + [(text[position:], False)]


def replaced_in_prose(pieces: list[tuple[str, bool]], text: str, correction: str) -> list[tuple[str, bool]]:
    for index, (piece, is_code) in enumerate(pieces):
        if not is_code and text in piece:
            return pieces[:index] + [(piece.replace(text, correction, 1), False)] + pieces[index + 1:]
    return pieces
