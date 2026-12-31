import re

import check_in_words
import coach_words
import code_check
import code_sandbox
import date_gap
import desktop_look
import docs_reading
import email_watch
import example_checks
import fact_check
import fresh_answer
import honesty
import lectures
import made_moves
import meetings
import memory_facts
import memory_tidy
import mood_notes
import opener_words
import private_check
import prompting
import quick_first
import reply_rules
import research
import revision_plan
import run_requests
import security_reference
import sharing
import shortcut_prompts
import shown_output
import steering
import style
import timing
import tool_guide
import turn_manner
import turn_moves
import understanding
import unknowable
import voice_check
import window_fit
import written_calls
from archive import message_text
from private_text import NOTHING_KNOWN, SET_UP_LABEL, HiddenText, KnownText, hidden_text

FORMAT_FIELD = re.compile(r"\{[^{}]*\}|%[sd]")
CLIENT_ROLES = ("system", "user", "tool")
EARLIER_REPLIES = 8
SHOWN_TO_USERS = (timing.HELP,)

INSTRUCTION_TEMPLATES = (
    prompting.BACKGROUND_INSTRUCTIONS, prompting.PRIVATE_INSTRUCTIONS, prompting.IMPORTED_STYLE_NOTE, prompting.PERSONA_HEADING,
    prompting.PERSONA_END, prompting.MEMORY_HEADING,
    prompting.RECENT_HEADING, reply_rules.TOOLLESS_NOTE,
)
NOTE_TEMPLATES = (
    steering.WRITE_ONLY_NOTE, steering.WRITE_AND_RUN_NOTE, steering.RUN_THE_CODE_NOTE, steering.DONT_RUN_NOTE,
    steering.WRITE_ONLY_UNCHECKED_NOTE, steering.DONT_RUN_UNCHECKED_NOTE, steering.HOW_TO_NOTE, steering.READ_LINK_NOTE,
    steering.NOTHING_TO_SIGN_IN, steering.SEARCH_RESULTS_NOTE, steering.NOTHING_DONE_NOTE, steering.PRETEND_TOOLS_NOTE,
    steering.HALF_WRITTEN_CALL_NOTE, steering.EMPTY_REPLY_NOTE, steering.LAST_STEP_NOTE, steering.COURSEWORK_NOTE, steering.UNASKED_PRIVACY_NOTE,
    understanding.NOTE, understanding.ANSWERED_NOTE, steering.HARMFUL_REWRITE_NOTE, steering.REMOTE_COMPUTER_NOTE, steering.OWN_SCREEN_NOTE, steering.ANSWER_ONLY_NOTE,
    steering.TOPIC_GIVEN_NOTE, unknowable.UNKNOWABLE_NOTE, turn_manner.MOOD_NOTE, mood_notes.GENTLE_NOTE, turn_manner.LONG_GAP_NOTE,
    check_in_words.NOTE, check_in_words.NOTE_RUNG, check_in_words.NOTE_CALM, coach_words.REMINDER_NOTE, turn_manner.TYPED_NOTE, turn_manner.SPOKEN_NOTE, quick_first.NOTE, quick_first.SAID_NOTE,
    revision_plan.PLAN_NOTE, date_gap.DATES_NOTE, date_gap.DATES_LINE,
    reply_rules.FAILED_NOTE, docs_reading.DOCS_NOTE,
    security_reference.HOW_TO_USE_IT, security_reference.TEXT_START, security_reference.SAY_SO,
    docs_reading.UNCONFIRMED_NOTE, sharing.SENT_NOTE, window_fit.LEFT_OUT_ASK, window_fit.SHORTENED_NOTE, fresh_answer.FRESH_ANSWER,
    fact_check.FOUND_NOTE, fact_check.NOT_FOUND_NOTE, code_check.REWRITE_NOTE, example_checks.REWRITE_NOTE, research.CORRECTION_NOTE,
    turn_moves.SHOWN_NOTE, turn_moves.IN_FEW_WORDS, turn_moves.IN_CALM_WORDS, turn_moves.WITH_THE_TAGS, code_sandbox.rewrite_note([]), shown_output.rewrite_note([]), written_calls.missing_tool_note([], []),
    written_calls.wrong_arguments_note("", []),
)
SIDE_PROMPT_TEMPLATES = (
    honesty.CLAIM_CHECK_PROMPT, honesty.CLAIM_CONFIRM_PROMPT, run_requests.RUN_REQUEST_PROMPT, reply_rules.ADDRESSED_PROMPT,
    research.PAGE_PROMPT, research.PREMISE_PROMPT, research.CORRECTION_PROMPT, research.SUBJECT_PROMPT,
    research.ANSWER_PROMPT, shortcut_prompts.RECAP_PROMPT, shortcut_prompts.QUIZ_JUDGE_PROMPT, style.PROFILE_PROMPT, style.DRAFT_PROMPT,
    style.CHECK_PROMPT, lectures.SECTION_PROMPT, lectures.COMBINE_PROMPT, lectures.CARDS_PROMPT,
    meetings.SUMMARY_PROMPT, meetings.COMBINE_PROMPT, meetings.ACTION_ITEMS_PROMPT, check_in_words.QUESTION_PROMPT, opener_words.PROMPT,
    memory_tidy.REPLACED_PROMPT, memory_facts.EXTRACT_PROMPT, email_watch.JUDGE_PROMPT, desktop_look.PICK_PROMPT,
    example_checks.WRITER_PROMPT, private_check.CHECK_PROMPT, private_check.CHECK_SYSTEM, unknowable.UNKNOWABLE_PROMPT,
    unknowable.UNKNOWABLE_IN_CONTEXT_PROMPT, coach_words.READ_PROMPT, fact_check.CHECK_PROMPT, made_moves.MAKE_PROMPT, voice_check.REWRITE_PROMPT,
    voice_check.SAME_PROMPT, understanding.PROMPT,
)
TOOL_GUIDE_TEMPLATES = (tool_guide.HEADING, tool_guide.ADDED_HEADING, *(rule.template for rule in tool_guide.GUIDE),
                        *tool_guide.BROWSER_CONDUCT, tool_guide.OUTSIDE_TEXT_RULE, tool_guide.LEFT_OUT_TOOLS,
                        tool_guide.GROUPS_TO_ASK_FOR)


def literal_parts(template: str) -> list[str]:
    return [part for part in FORMAT_FIELD.split(template) if part.strip()]


def labelled(label: str, templates: tuple) -> tuple[tuple[str, str], ...]:
    return tuple((label, part) for template in templates for part in literal_parts(template))


FIXED_TEXTS = (labelled(SET_UP_LABEL, INSTRUCTION_TEMPLATES) + labelled("notes", NOTE_TEMPLATES)
               + labelled("side prompts", SIDE_PROMPT_TEMPLATES) + labelled("tool guide", TOOL_GUIDE_TEMPLATES))


def without_user_help(description: str) -> str:
    for shown in SHOWN_TO_USERS:
        description = description.replace(shown, "\n\n")
    return description


def descriptions(node) -> list[str]:
    if isinstance(node, list):
        return [text for item in node for text in descriptions(item)]
    if not isinstance(node, dict):
        return []
    own = [without_user_help(node["description"])] if isinstance(node.get("description"), str) else []
    return own + [text for value in node.values() for text in descriptions(value)]


def known_to_the_client(messages: list, client_tools) -> KnownText:
    sent = [message_text(message) for message in messages if message.get("role") in CLIENT_ROLES]
    return KnownText(tuple(text for text in [*sent, *descriptions(client_tools or [])] if text.strip()))


def earlier_replies(messages: list) -> tuple:
    said = [message_text(message) for message in messages if message.get("role") == "assistant"]
    return tuple(text for text in said[-EARLIER_REPLIES:] if text.strip())


def private_text_for(instructions: str, tools: list, known: KnownText = NOTHING_KNOWN, earlier: tuple = ()) -> HiddenText:
    tool_texts = tuple(("tool descriptions", text) for text in descriptions(tools))
    return hidden_text(((SET_UP_LABEL, instructions),), tool_texts, FIXED_TEXTS, known=known, earlier=earlier)
