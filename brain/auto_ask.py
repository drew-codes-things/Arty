import bisect
import json
import logging
import re
import sqlite3
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

import address_check
import app_actions
import command_addresses
import file_loss
import home_assistant
import known_tools
import memory_control
import memory_recall
import message_source
import models
import outbound_watch
import owner_named
import page_keys
import plugin_store
import policy
import prices
import private_saves
import prompting
import shopping
import short_yes
import small_steps
import turn_sources
import web_host
import web_yes
import yes_covers

from connections import USER_NAME
from native_tools import NATIVE_TOOLS

log = logging.getLogger("brain")

WHY_START = " (I always ask here, because this chat has read "
WHY_MIDDLE = " and also holds "
WHY_END = ", so someone else's words could be steering where your private things go)"
WHY_END_ALONE = ", so someone else's words could be behind this)"
AT_HOME = " (I always ask before changing your home)"
WHY = re.compile("(?:" + re.escape(WHY_START) + r"[A-Za-z',\- ]+(?:" + re.escape(WHY_END) + "|" + re.escape(WHY_END_ALONE) + ")|" + re.escape(AT_HOME) + ")$")
SOURCES_START = " (where this comes from: "
SOURCES = re.compile(re.escape(SOURCES_START) + r"(?P<listed>[^()]*)\)$")
SOMETHING_READ = "something from outside"
MORE_THAN_AN_ORDER = "a message that is more than one plain order"
MORE_THAN_THE_QUESTION = "a yes to a question that didn't name this"
A_JOBS_INSTRUCTIONS = "the instructions of a background job"
RECENT_CHAT = "an earlier chat"
REMEMBERED = "what I remember about you"
AFTER_READING = f", {policy.UNTRUSTED_NOTE}"
MOST_SHOWN_CHARS = 600
CUT_SHORT = "{start}... ({length} characters, fingerprint {mark})"
MANY_ACTIONS = "{count} actions, all done on one yes: {actions}"
REFUSED_CALLS = "refused_calls"
MOST_REFUSED_CALLS = 200
STAYS_REFUSED = "Refused: the user already said no to this, so it stays refused. Carry on without it, or finish and report."
SIBLING_OF_REFUSED = "Refused: another call in the same step was one the user already said no to, so nothing in that step was done."
STOPPED_AFTER_A_NO = "I stopped there: you already said no to that, so I haven't done it."
TYPED_OWN_WORDS = "typed_own_words"
KEYS_PRESSED = "keys_pressed"
MADE_LINKS, OPENED_BEFORE = "made_links", "opened_before_anything_private"
READS_A_PLAIN_PAGE = frozenset({"fetch__fetch", "read_web_page"})
READS_AN_APPROVED_ADDRESS = READS_A_PLAIN_PAGE | {"research__read_document", "workspace__browser_open", "workspace__youtube_info"}
SHOWS_PUBLIC_PAGES = READS_A_PLAIN_PAGE | {"research__web_search"}
MAY_ACT_NOTE = ("opening {url}, an address that may do something, such as confirm or cancel, and not only show a page (I ask about "
                "those every time)")
YES_NOT_ENOUGH = "; your earlier yes doesn't cover it, because {doubt}"
MORE_THAN_AN_ADDRESS = "it carries more than an address"
MADE_UP_HERE = "I put this address, or the start of it, together myself before a page or a search result showed it"
MOST_LINKS_KEPT = 200
MOST_OWN_SYMBOLS = 3
COMMANDS = {"workspace__run_command": "command", "workspace__open_app": "command", "run_command": "command"}
DESKTOP_COMMAND = "computer_run_command"
OWN_COMPUTERS = ("workspace__", "computer_")
KNOWN_TOOLS = known_tools.ONLY_READS | known_tools.STAYS_AT_HOME | owner_named.TOUCHES_A_TARGET | private_saves.KEEPS_NOTHING | private_saves.RUNS_WHEN_ASKED.keys()
SEARCHES = {"research__web_search": ("query",), "workspace__youtube_play": ("query",),
            "workspace__youtube_info": ("video",), "send_picture": ("query",),
            "weather": ("place",), "check_price": ("product", "shops"), "workspace__linkedin_posts": ("profile",),
            "web_search": ("query",), "arty_browser_open": ("url",), "chrome_open": ("url",)}
ADDRESS_FIELDS = {"send_picture": "url", "add_watcher": "target", "workspace__browser_download": "target", "web_fetch": "url",
                  "workspace__linkedin_posts": "profile", "open_url": "url", "computer_open": "url", "chrome_open": "url", "arty_browser_open": "url"}
TYPING = ("workspace__browser_type", "workspace__type_text", "arty_browser_type", "chrome_type")
APP_BROWSER_TYPING = ("arty_browser_type", "chrome_type")
NAMES_ONLY_WHAT_IS_KNOWN = ("homelab__diagnose", "switch_model")
LOOKS_ONLY = re.compile(r"(?:ls|pwd|df|du|free|uptime|date|whoami|ps)(?: [\w./~ -]*)?")
OTHER_MODEL = "ask_other_model"
WORD = re.compile(r"\w+")
DAY_OR_TIME = re.compile(r"\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d)?)?|\d\d?:\d\d")
NUMBERED_WORD = re.compile(r"\b(?=\w*\d)(?!(?:19|20)\d\d\b)\w{4,}\b")
NAME = re.compile(r"(?<=[a-z,] )[A-Z]\w{3,}")
ADDRESS_LIKE = re.compile(r"(?<![\w.+-])[\w.+-]++@[\w-]+(?:\.[\w-]+)+|\b[\w-]+(?:\.[\w-]+)+\b")
WITH_A_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*:(?!\s)", re.IGNORECASE)
READ_AS_AN_ADDRESS = re.compile(WITH_A_SCHEME.pattern + r"|[/\\]{2}|(?=[^ ]*[.。．｡@\\])[^ ]+\Z|(?=[^ /?#]*[.。．｡])[^ /?#]+[/?#]",
                                re.IGNORECASE)
ONLY_WITH_HTTP = re.compile(r"http", re.IGNORECASE)
STARTS_WITH_HTTP = re.compile(r"https?:", re.IGNORECASE)
HOW_A_FIELD_IS_READ = {"workspace__browser_download": ONLY_WITH_HTTP, "workspace__linkedin_posts": ONLY_WITH_HTTP}
WRITTEN_HOST = re.compile(r"(?:https?:[/\\]*(?:[^\s/?#\\@]{0,1000}+@)?|(?<![\w.@/-]))(?P<host>[\w-]+(?:\.[\w-]+)*)(?P<rest>[/?#:][^\s<>\"'`\])]*)?",
                          re.IGNORECASE)
WHOLE_SITE_LINK = re.compile(r"https?://[^/?#]+", re.IGNORECASE)
WRITTEN_AROUND = policy.AROUND_AN_ADDRESS
PLAIN_FETCH = re.compile(r"(?:git clone|curl(?: -[sSLfI]+)*) (?P<url>https?://\S+)")
OPTION = re.compile(r"-{1,2}[a-zA-Z][\w-]*")
SYMBOL = re.compile(r"[^\w\s]|(?<=\s)\s")
END_OF_REMEMBERED = "\n\nIt is now "
HEADINGS_OF_WHAT_IS_REMEMBERED = (prompting.MEMORY_HEADING, memory_control.CHAT_ONLY_HEADING, prompting.RECENT_HEADING)
LOADING_TAGS = r"(?:img|image|picture|source|video|audio|track|iframe|frame|embed|object|link|input)\b"
STYLING_TAGS = r"(?:style|script|svg|base|meta)\b"
LOADING_ATTRIBUTES = r"\b(?:style|background|src|srcset|poster|data)\s*="
BRACKETED = r"\((?:[^\s()<>]|\([^\s()<>]*\))*+\)"
ADDRESS = r"(?:<[^<>\n]*>|(?:[^\s()<>]|" + BRACKETED + r")*+)"
WRITTEN_PICTURE = re.compile(r"!\[(?:\\.|\[[^\[\]\\]*\]|[^\[\]\\])*+\]\(\s*+" + ADDRESS + r"[^()]*+\)")
MAY_START_A_PICTURE = re.compile(r"!(?=\[)|<[a-z][\w-]*+", re.IGNORECASE)
LOADING_TAG = re.compile(rf"<{LOADING_TAGS}", re.IGNORECASE)
LOADING_ATTRIBUTE = re.compile(LOADING_ATTRIBUTES, re.IGNORECASE)
QUOTE_OR_TAG_END = re.compile(r"[\"'>]")
TAG_END = ">"
OTHER_FENCE = "~~~"
CODE_BLOCK = re.compile(r"^```[\w+-]*\n(?:(?!```).)*?^```$", re.MULTILINE | re.DOTALL)
PLAIN_PICTURE = re.compile(r"!\[[^\[\]]*\]\((?P<url>[^\s()<>\"'\\]+)(?:\s+\"[^\"]*\")?\)"
                           r"|<img\s+src=\"(?P<src>[^\s()<>\"'\\]+)\"(?:\s+alt=\"[^\"<>]*\")?\s*/?>", re.IGNORECASE)
OWN_PICTURE_PATH = re.compile(r"(?:/(?!/)|\.{1,2}/)?[\w.-]+(?:/[\w.-]+)*")
REACHES_OUT = re.compile(r"[:&\\]|//")
LINK = re.compile(r"(?:https?:[/\\]*|www\.)[^\s<>\"'`\])]+", re.IGNORECASE)
NAMED_LINK = re.compile(r"\[(?P<label>[^\[\]]*)\]\(\s*<?(?P<url>(?:https?:|www\.|[/\\]{2})(?:[^\s()<>]|" + BRACKETED + r")*+)[^()]*+\)",
                        re.IGNORECASE)
MARKUP_START = re.compile(r"!(?=\[)|\](?=[(\[])|<(?=[a-z/!?])", re.IGNORECASE)
PICTURE_START = re.compile(rf"!\[|<{LOADING_TAGS}|<{STYLING_TAGS}|<(?=[a-z][^<]*{LOADING_ATTRIBUTES})", re.IGNORECASE)
HOST = re.compile(r"(?:https?:|(?<![/\\])[/\\]{2})[/\\]*+([\w.-]+)|www\.([\w.-]+)", re.IGNORECASE)
UNREAD_PAGE = "a page I haven't read this turn"
PICTURE_LEFT_OUT = "[picture from {host} left out: its address didn't come from you or a page]"
LINK_LEFT_OUT = "[link to {host} left out: its address carried something private]"
UNCLEAR_SITE = "an unclear address"


@dataclass(frozen=True)
class Action:
    text: str
    shown: tuple[str, ...]


@dataclass(frozen=True)
class Situation:
    context: dict
    rules: dict
    own_words: tuple = ()
    messages: tuple = ()
    remembered: str = ""
    definitions: dict = field(default_factory=dict)
    asked_by_the_app: frozenset = frozenset()
    looked_up: str = ""
    recent_tools: tuple = ()
    follows_a_recent_chat: bool = False
    reading_yes: web_yes.WebYes = web_yes.NO_YES
    is_passed_on: bool = False
    holds_a_quote: bool = False
    asked_alone: str | None = None
    said_yes_to: yes_covers.Answered | None = None
    is_a_job: bool = False
    approves_nothing: bool = False
    question_before: str = ""
    looks: file_loss.Looks = field(default_factory=file_loss.Looks)

    def names(self) -> list[str]:
        return turn_sources.touched(self.context)

    def outside(self) -> list[str]:
        read = turn_sources.outside_kinds(self.names(), self.rules)
        return [*read, RECENT_CHAT] if self.follows_a_recent_chat else read

    def private(self) -> list[str]:
        return turn_sources.private_kinds(self.names())

    def is_mixed(self) -> bool:
        return bool(self.outside() and (self.private() or self.remembered or self.holds_imported_words()))

    def holds_imported_words(self) -> bool:
        return turn_sources.IMPORTED_WORDS in self.names()


def remembered_in(history: list) -> str:
    text = next((turn_sources.text_of(message) for message in reversed(history) if message.get("role") == "user"), "")
    starts = [text.index(heading) for heading in HEADINGS_OF_WHAT_IS_REMEMBERED if heading in text]
    return text[min(starts):].split(END_OF_REMEMBERED, 1)[0] if starts else ""


def telling_parts(text) -> set[str]:
    found = {part.casefold() for pattern in (ADDRESS_LIKE, NUMBERED_WORD) for part in pattern.findall(folded(text))}
    return found | {part.partition("@")[2] for part in found if "@" in part}


def looking_at(given, now: Situation) -> Situation:
    if not turn_sources.outside_kinds(turn_sources.of_tools_used(now.recent_tools), now.rules):
        return now
    recent = now.remembered.partition(prompting.RECENT_HEADING)[2]
    text = " ".join(str(part.value) for part in message_source.arguments_fields(given))
    taken = telling_parts(text) & telling_parts(recent) - telling_parts(" ".join(now.own_words))
    return replace(now, follows_a_recent_chat=bool(taken))


def folded(text) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def words_in(text) -> set[str]:
    return {word.casefold() for word in WORD.findall(folded(text))}


def symbols_in(text) -> Counter:
    return Counter(SYMBOL.findall(folded(text)))


def typed_words(now: Situation) -> set[str]:
    return words_in(" ".join(now.own_words))


def tool_texts(now: Situation, are_private: bool) -> list[str]:
    return [turn_sources.text_of(message) for message in now.messages if message.get("role") == "tool"
            and bool(turn_sources.private_kinds([str(message.get("tool_name") or "")])) == are_private]


def earlier_replies(now: Situation) -> list[str]:
    if not now.private():
        return []
    return [turn_sources.text_of(message) for message in now.messages if message.get("role") == "assistant"]


def private_words(now: Situation, telling: tuple) -> set[str]:
    facts = now.remembered.split(prompting.RECENT_HEADING, 1)[0]
    texts = [facts, *tool_texts(now, are_private=True), *earlier_replies(now)]
    return {word.casefold() for text in texts for pattern in telling for word in pattern.findall(folded(text))}


def carries_private_words(text, now: Situation, telling: tuple = (NUMBERED_WORD, NAME)) -> bool:
    not_typed = words_in(text) - typed_words(now)
    if not_typed & private_words(now, telling):
        return True
    public = words_in(" ".join(tool_texts(now, are_private=False)))
    return any(outbound_watch.is_token_like(word) for word in not_typed - public)


def says_more_than_the_user(text, now: Situation) -> bool:
    more_symbols = symbols_in(text) - symbols_in(" ".join(now.own_words))
    return bool(words_in(text) - typed_words(now)) or more_symbols.total() > MOST_OWN_SYMBOLS


def tool_named(message: dict, called: dict[str, str]) -> str:
    return str(message.get("tool_name") or message.get("name") or called.get(str(message.get("tool_call_id") or "")) or "")


def results_of(now: Situation, tools: tuple) -> list[str]:
    called = {str(call.get("id")): str((call.get("function") or {}).get("name") or "") for message in now.messages
              for call in message.get("tool_calls") or [] if isinstance(call, dict) and call.get("id")}
    return [turn_sources.text_of(message) for message in now.messages if message.get("role") == "tool"
            and turn_sources.matches(tool_named(message, called), tools)]


def written_by_the_owner(now: Situation) -> tuple:
    kept = known_tools.KEEPS_WHAT_WAS_WRITTEN
    return tuple(name for name in kept if name != turn_sources.MEMORY_READS) if now.holds_imported_words() else kept


def shows_what_was_kept(now: Situation) -> tuple:
    built_a_file = any(turn_sources.matches(str((call.get("function") or {}).get("name") or ""), known_tools.BUILDS_FILES)
                       for message in now.messages for call in message.get("tool_calls") or [] if isinstance(call, dict))
    return written_by_the_owner(now) + (() if built_a_file else known_tools.SHOWS_FILES)


def replies_before_this_turn(now: Situation) -> list[str]:
    if turn_sources.NO_RECORD in now.names():
        return []
    asked_at = max((index for index, message in enumerate(now.messages) if message.get("role") == "user"), default=0)
    return [turn_sources.text_of(message) for message in now.messages[:asked_at] if message.get("role") == "assistant"]


def links_in(texts) -> set[str]:
    return {link for text in texts for link in policy.link_keys_in(text)}


def host_of_link(link: str) -> str:
    try:
        return web_host.host_of(link)
    except web_host.UnclearAddress:
        return ""


def on_a_written_site(links: set[str]) -> set[str]:
    hosts = {link: host_of_link(link) for link in links}
    made = turn_sources.made_hosts({host for host in hosts.values() if host})
    return {link for link, host in hosts.items() if not host or host in made}


def echoes_a_made_link(link: str, made: list[str]) -> bool:
    return any(link.startswith(written) or (written.startswith(link) and not WHOLE_SITE_LINK.fullmatch(link)) for written in made)


def opens_on_a_yes(link: str, now: Situation) -> bool:
    yes = now.reading_yes
    return yes.covers_the_address(link) or (yes.covers_the_site(link) and is_an_open_front_page(link, now))


def made_without_a_yes(now: Situation) -> list[str]:
    return [link for link in now.context.get(MADE_LINKS) or [] if not opens_on_a_yes(link, now)]


def known_links(now: Situation) -> set[str]:
    made = made_without_a_yes(now)
    given = {link for link in links_in(results_of(now, known_tools.GIVES_ADDRESSES)) if not echoes_a_made_link(link, made)}
    from_people = [turn_sources.text_of(message) for message in now.messages if message.get("role") in ("user", "system")]
    kept = links_in([now.looked_up, memory_recall.without_imported_lines(now.remembered), *from_people,
                     *results_of(now, shows_what_was_kept(now))])
    read = given | (kept - on_a_written_site(kept)) | links_in(replies_before_this_turn(now))
    return links_in(now.own_words) | set(now.context.get(OPENED_BEFORE) or []) | (read - turn_sources.made_links(read))


def as_the_user_wrote_it(url: str, now: Situation) -> bool:
    return any(url == word.strip(WRITTEN_AROUND) for text in now.own_words for word in str(text).split()) \
        or any(policy.is_typed_address(url, text) for text in now.own_words)


def with_a_scheme(url: str) -> str:
    return url if WITH_A_SCHEME.match(url) else f"https://{url.lstrip('/' + chr(92))}"


def is_a_bare_site_the_user_named(url: str, now: Situation) -> bool:
    try:
        parts = urlsplit(url)
        is_plain = parts.port is None and bool(web_host.host_of(url))
    except ValueError:
        return False
    return is_plain and parts.path in ("", "/") and policy.site_named_in(url, " ".join(now.own_words))


def is_a_known_address(url: str, now: Situation) -> bool:
    if as_the_user_wrote_it(url, now):
        return True
    whole = with_a_scheme(url)
    return as_the_user_wrote_it(whole, now) or policy.link_key(whole) in known_links(now) or is_a_bare_site_the_user_named(whole, now)


def address_in(name: str, arguments: dict) -> str:
    if name not in ADDRESS_FIELDS:
        return policy.address_read(name, arguments)
    value = str(arguments.get(ADDRESS_FIELDS[name]) or "").strip()
    return value if HOW_A_FIELD_IS_READ.get(name, READ_AS_AN_ADDRESS).match(value) else ""


def address_field(name: str) -> str:
    return ADDRESS_FIELDS.get(name) or policy.WEB_READS[name]


def address_action(name: str, arguments: dict, now: Situation) -> Action | None:
    url = address_in(name, arguments)
    if acting := acting_address(name, arguments, now):
        return Action(acting, (address_field(name),))
    if not url or is_a_known_address(url, now):
        return None
    return Action(policy.UNSEEN_LINK_NOTE.format(url=shown_whole(url)) + about_the_yes(name, arguments, now),
                  (address_field(name),))


def acting_address(name: str, arguments: dict, now: Situation) -> str:
    url = address_in(name, arguments) if name in READS_A_PLAIN_PAGE else ""
    if not url or not address_check.may_act(url) or as_the_user_wrote_it(url, now):
        return ""
    return MAY_ACT_NOTE.format(url=shown_whole(url))


def links_shown_first(now: Situation) -> set[str]:
    shown, written = set() if now.private() else links_in([now.looked_up]), ""
    for message in now.messages:
        if message.get("role") == "tool" and message.get("tool_name") in SHOWS_PUBLIC_PAGES:
            shown |= {link for link in links_in([turn_sources.text_of(message)]) if address_check.without_the_start(link) not in written}
        elif message.get("role") == "assistant":
            calls = json.dumps(message.get("tool_calls") or [], ensure_ascii=False, default=str)
            written += address_check.as_compared(f"{turn_sources.text_of(message)} {calls} ")
    made = made_without_a_yes(now)
    return {link for link in shown - turn_sources.made_links(shown) if not echoes_a_made_link(link, made)}


def is_shown_as_it_is(url: str, now: Situation) -> bool:
    return as_the_user_wrote_it(url, now) or policy.link_key(url) in links_in(now.own_words) | links_shown_first(now)


def is_an_open_front_page(url: str, now: Situation) -> bool:
    return address_check.is_a_front_page(url) and not carries_private_words(web_host.host_of(url), now)


def doubt_about_a_read(name: str, arguments: dict, now: Situation) -> str:
    url = address_in(name, arguments)
    if any(not isinstance(value, (int, bool)) for key, value in arguments.items() if key != address_field(name)):
        return MORE_THAN_AN_ADDRESS
    return "" if is_an_open_front_page(url, now) or is_shown_as_it_is(url, now) else MADE_UP_HERE


def is_read_on_a_yes(name: str, arguments: dict, now: Situation) -> bool:
    url = address_in(name, arguments) if name in READS_AN_APPROVED_ADDRESS else ""
    if not url or acting_address(name, arguments, now):
        return False
    if now.reading_yes.covers_the_address(url):
        return True
    return name in READS_A_PLAIN_PAGE and now.reading_yes.covers_the_site(url) and not doubt_about_a_read(name, arguments, now)


def about_the_yes(name: str, arguments: dict, now: Situation) -> str:
    if name not in READS_A_PLAIN_PAGE:
        return ""
    if not now.reading_yes.covers_the_site(address_in(name, arguments)):
        return web_yes.WIDE_OFFER if now.reading_yes.may_widen else ""
    doubt = doubt_about_a_read(name, arguments, now)
    return YES_NOT_ENOUGH.format(doubt=doubt) if doubt else ""


def command_action(name: str, arguments: dict, now: Situation) -> Action | None:
    command = str(arguments.get(COMMANDS[name]) or "")
    is_harmless = owner_named.is_a_program_to_open(command.strip()) if name == "workspace__open_app" else LOOKS_ONLY.fullmatch(command.strip())
    if is_harmless and not now.context.get("untrusted"):
        return None
    return Action(f"running `{command}`", (COMMANDS[name],))


def names_what_is_private(text: str, now: Situation) -> bool:
    left = " ".join(word for word in text.split() if not OPTION.fullmatch(word))
    new = words_in(left) - typed_words(now)
    return bool(new & private_words(now, (WORD,))) or any(outbound_watch.is_token_like(word) or len(word) > 3 and word.isdigit()
                                                          for word in new)


def goes_outside(command: str, now: Situation) -> bool:
    if not (addresses := command_addresses.addresses_in(command)):
        return command_addresses.asks_a_package_site(command) and names_what_is_private(command, now)
    if (plain := PLAIN_FETCH.fullmatch(command.strip())) and is_a_known_address(plain["url"], now):
        return False
    return not all(as_the_user_wrote_it(address, now) for address in addresses) or names_what_is_private(command, now)


def shop_action(arguments: dict, now: Situation) -> Action | None:
    typed = typed_words(now)

    def is_named(site: str) -> bool:
        url = f"https://{policy.without_www(site)}"
        own_name = prices.registrable_name(url)
        return policy.site_named_in(url, " ".join(now.own_words)) or (policy.without_www(site) == own_name
                                                                    and own_name.partition(".")[0] in typed)
    sites = [shop for shop in shopping.shop_names(arguments.get("shops")) if "." in shop and shop not in shopping.SHOPS]
    if all(is_named(site) for site in sites):
        return None
    return Action(f'looking for prices at "{shown_whole(", ".join(sites))}"', ())


def search_action(name: str, arguments: dict, now: Situation) -> Action | None:
    text = " ".join(str(arguments.get(field) or "") for field in SEARCHES[name]).strip()
    looked_at_already = (address_in(name, arguments), str(arguments.get("shops") or "") if name == "check_price" else "")
    has_a_new_link = not any(looked_at_already) and bool(unknown_links(text, now))
    if not has_a_new_link and not carries_private_words(text, now, (NUMBERED_WORD,)):
        return None
    return Action(f'searching outside for "{shown_whole(text)}"', SEARCHES[name])


def typing_action(name: str, arguments: dict, now: Situation) -> Action | None:
    text = str(arguments.get("text") or "")
    if not says_more_than_the_user(text, now):
        return None
    where = f' into "{button_label(arguments, now)}" on {page_host(now)}' if name == "workspace__browser_type" else ""
    return Action(f'typing "{shown_whole(text)}"{where}', ("text", "target") if where else ("text",))


def page_host(now: Situation) -> str:
    try:
        return web_host.host_of(now.context.get("url")) or UNREAD_PAGE
    except web_host.UnclearAddress:
        return UNREAD_PAGE


def button_label(arguments: dict, now: Situation) -> str:
    return named_button(arguments, now)[0]


def named_button(arguments: dict, now: Situation) -> tuple[str, bool]:
    return policy.named_target(arguments.get("target") or "", now.context)


def click_action(arguments: dict, now: Situation) -> Action | None:
    label, is_known = named_button(arguments, now)
    telling = {*now.rules.get("commit_words", []), *now.rules.get("money_words", [])}
    if is_known and label and not label.isdigit() and not words_in(label) & telling:
        return None
    return Action(f"clicking {policy.shown_target(arguments.get('target') or '', now.context)} on {page_host(now)}", ("target",))


def press_action(arguments: dict, now: Situation) -> Action | None:
    keys = str(arguments.get("keys") or "")
    before, press = str(now.context.get(KEYS_PRESSED) or ""), page_keys.read(keys)
    pressed = before + press.text
    if press.pastes:
        return Action(f"pasting with {shown_whole(keys)} on {page_host(now)}", ("keys",))
    if press.sends or not press.is_known:
        has_only_own_words = page_keys.CHANGED not in pressed and not says_more_than_the_user(pressed, now)
        if press.is_known and now.context.get(TYPED_OWN_WORDS) and has_only_own_words:
            return None
        typed = f' after typing "{shown_whole(pressed.strip())}" key by key' if pressed.strip() else ""
        return Action(f"pressing {shown_whole(keys)}{typed} on {page_host(now)}", ("keys",))
    if pressed == before or not spells_something_new(pressed, now):
        return None
    return Action(f'typing "{shown_whole(pressed)}" key by key on {page_host(now)}', ())


def spells_something_new(pressed: str, now: Situation) -> bool:
    if len(pressed.strip(page_keys.CHANGED).strip()) < 2:
        return False
    *whole, last = WORD.findall(folded(pressed)) or [""]
    is_begun = any(word.startswith(last.casefold()) for word in typed_words(now))
    return says_more_than_the_user(" ".join(whole), now) or not is_begun or symbols_in(pressed).total() > MOST_OWN_SYMBOLS


def names_something_new(arguments: dict, now: Situation) -> bool:
    reported = {word for message in now.messages if message.get("role") == "tool"
                and not turn_sources.holds_words(str(message.get("tool_name") or "")) for word in words_in(turn_sources.text_of(message))}
    given = " ".join(str(part.value) for part in message_source.arguments_fields(arguments))
    return bool(words_in(given) - typed_words(now) - reported)


def was_asked_for(name: str, now: Situation) -> bool:
    return bool(private_saves.asking_words(name, private_saves.request_behind(list(now.own_words))))


def only_an_import_is_outside(now: Situation) -> bool:
    return now.holds_imported_words() and now.outside() == turn_sources.outside_kinds([turn_sources.IMPORTED_WORDS], now.rules)


def keeps_a_files_words(name: str, arguments: dict, now: Situation) -> bool:
    if not now.holds_imported_words() or name in known_tools.CHANGES_NOTHING_KEPT:
        return False
    if name in known_tools.TELLS_THE_OWNER:
        return has_an_unknown_link(arguments, now)
    if name in known_tools.ASKS_UNLESS_ASKED_FOR:
        return not was_asked_for(name, now)
    texts = [part.value for part in message_source.arguments_fields(arguments) if isinstance(part.value, str)]
    given = " ".join(text for text in texts if not DAY_OR_TIME.fullmatch(text.strip()))
    names_what_to_open = name not in private_saves.RUNS_WHEN_ASKED and bool(given.strip())
    if not names_what_to_open and not private_saves.asking_words(name, private_saves.request_behind(list(now.own_words))):
        return True
    return bool(memory_recall.new_words(given, " ".join((*now.own_words, USER_NAME))))


def has_an_unknown_link(arguments: dict, now: Situation) -> bool:
    return any(unknown_links(part.value, now) for part in message_source.arguments_fields(arguments))


def unknown_links(text, now: Situation) -> set[str]:
    links = {policy.same_link(link) for link in LINK.findall(str(text or ""))}
    if not links:
        return set()
    known = known_links(now)
    return {link for link in links if link not in known and with_a_scheme(link) not in known
            and not as_the_user_wrote_it(link, now) and not as_the_user_wrote_it(with_a_scheme(link), now)}


def shown_whole(text: str) -> str:
    if len(text) <= MOST_SHOWN_CHARS:
        return text
    return CUT_SHORT.format(start=text[:MOST_SHOWN_CHARS], length=len(text), mark=turn_sources.key_of(text))


def shown_value(value) -> str:
    return message_source.shown(shown_whole(value) if isinstance(value, str) else value)


def details(arguments: dict, already_shown: tuple[str, ...] = ()) -> str:
    left = {key: value for key, value in arguments.items() if key not in already_shown}
    return "; ".join(f"{part.path} {shown_value(part.value)}" for part in message_source.arguments_fields(left))


def plain_action(name: str, arguments: dict) -> Action:
    if plugin_store.is_plugin_tool(name):
        return Action(message_source.plugin_card(name, arguments, plugin_store.call_mark(name, arguments)), tuple(arguments))
    given = details(arguments)
    text = f"using {message_source.short_tool_name(name).replace('_', ' ')}"
    return Action(f"{text} with {given}" if given else text, tuple(arguments))


def other_model_action(arguments: dict, now: Situation) -> Action | None:
    model, prompt = str(arguments.get("model") or ""), str(arguments.get("prompt") or "")
    if not models.is_remote(model) or not says_more_than_the_user(prompt, now):
        return None
    return Action(f'sending this to the online model {model}: "{shown_whole(prompt)}"', ("model", "prompt"))


def is_asked_by_the_app(name: str, arguments: dict, now: Situation) -> bool:
    submits = name in APP_BROWSER_TYPING and bool(arguments.get("submit"))
    return name in now.asked_by_the_app or (submits and bool(now.asked_by_the_app))


def outside_action(name: str, arguments: dict, now: Situation) -> Action | None:
    if name == DESKTOP_COMMAND and now.asked_by_the_app:
        command = str(arguments.get("command") or "")
        return Action(f"running `{policy.shown_command(command)}`", ("command",)) if goes_outside(command, now) else None
    if is_asked_by_the_app(name, arguments, now) or is_read_on_a_yes(name, arguments, now):
        return None
    if name in COMMANDS:
        return command_action(name, arguments, now)
    if action := address_action(name, arguments, now):
        return action
    if name == "check_price" and (action := shop_action(arguments, now)):
        return action
    if name in SEARCHES:
        return search_action(name, arguments, now)
    if name in TYPING:
        return typing_action(name, arguments, now)
    if name == "workspace__browser_click":
        return click_action(arguments, now)
    if name == "workspace__browser_press":
        return press_action(arguments, now)
    if name == OTHER_MODEL:
        return other_model_action(arguments, now)
    if name in NAMES_ONLY_WHAT_IS_KNOWN:
        return plain_action(name, arguments) if names_something_new(arguments, now) else None
    if name in known_tools.STAYS_AT_HOME:
        return plain_action(name, arguments) if keeps_a_files_words(name, arguments, now) else None
    if name in known_tools.ONLY_READS:
        return plain_action(name, arguments) if has_an_unknown_link(arguments, now) else None
    if message_source.is_sending_tool(name, now.definitions.get(name)):
        return Action(message_source.confirm_card(name, arguments, plugin_store.call_mark(name, arguments)), tuple(arguments))
    return plain_action(name, arguments)


def why(now: Situation) -> str:
    private = now.private() or ([REMEMBERED] if now.remembered else [])
    is_only_unclear = (now.is_a_job or now.asked_alone is not None or now.said_yes_to is not None) and not (now.holds_a_quote or now.is_passed_on)
    unclear = A_JOBS_INSTRUCTIONS if now.is_a_job else MORE_THAN_AN_ORDER if now.said_yes_to is None else MORE_THAN_THE_QUESTION
    outside = now.outside() or ([unclear] if is_only_unclear else turn_sources.outside_kinds([turn_sources.PASSED_ON], now.rules))
    if not private:
        return WHY_START + listed(outside) + WHY_END_ALONE
    return WHY_START + listed(outside) + WHY_MIDDLE + listed(private) + WHY_END


def listed(kinds: list[str]) -> str:
    return " and ".join(part for part in (", ".join(kinds[:-1]), kinds[-1]) if part)


def says_it_all_itself(name: str) -> bool:
    return name in app_actions.ASKS_FIRST or name in policy.NATIVE_APPROVALS


def shown_action(name: str, arguments: dict, action: Action, usual: str | None) -> Action:
    is_spelled_out = name == policy.PRESSING and not action.shown
    if not usual or usual.endswith(AFTER_READING) or name in TYPING or is_spelled_out or address_in(name, arguments):
        return action
    return Action(usual, tuple(arguments) if plugin_store.is_plugin_tool(name) else policy.shown_fields(name))


def is_beyond_the_yes(name: str, arguments: dict, now: Situation) -> bool:
    return now.said_yes_to is not None and not (yes_covers.is_named(name, arguments, now.said_yes_to, now.looks)
                                                 and file_loss.keeps_everything(name, arguments, now.looks))


def is_beyond_a_job(name: str, arguments: dict, now: Situation) -> bool:
    changes_a_target = name in owner_named.TOUCHES_A_TARGET and not owner_named.only_runs_what_is_harmless(name, arguments)
    return now.is_a_job and (changes_a_target or bool(now.context.get(turn_sources.STARTED_UNCLEARLY)))


def is_an_unknown_tool(name: str, now: Situation) -> bool:
    is_known = name in NATIVE_TOOLS or name in KNOWN_TOOLS or plugin_store.is_plugin_tool(name) or name.startswith(OWN_COMPUTERS)
    return not is_known and not message_source.is_sending_tool(name, now.definitions.get(name))


def changes_something(name: str) -> bool:
    return name not in known_tools.ONLY_READS | known_tools.CHANGES_NOTHING_KEPT | known_tools.TELLS_THE_OWNER


def is_no_yes_to_the_offer(name: str, arguments: dict, now: Situation) -> bool:
    if not now.asked_alone or name == yes_covers.REMINDS and yes_covers.gives_the_reminder_a_time(now.asked_alone, now.question_before):
        return False
    if yes_covers.is_about_a_part(name, arguments, now.asked_alone, now.question_before):
        return True
    return bool(yes_covers.offer_answered(name, arguments, now.question_before)) \
        and not yes_covers.is_ordered_anew(name, arguments, now.asked_alone, now.question_before)


def is_beyond_the_owners_words(name: str, arguments: dict, now: Situation) -> bool:
    if now.approves_nothing or now.holds_a_quote or is_beyond_the_yes(name, arguments, now) or is_beyond_a_job(name, arguments, now):
        return True
    if name == small_steps.MOVES and now.said_yes_to is None and small_steps.moves_into_the_past(arguments):
        return True
    if any(says(now.asked_alone) for says in (short_yes.only_says_to_send, short_yes.agrees_unclearly, short_yes.only_says_again)) \
            or is_no_yes_to_the_offer(name, arguments, now):
        return True
    if name == owner_named.STARTS_A_BACKGROUND_JOB and now.said_yes_to is None:
        said = now.asked_alone or ""
        return not owner_named.asks_for_a_job(said) or owner_named.is_a_job_others_asked_for(said)
    is_a_change_elsewhere = name not in known_tools.STAYS_AT_HOME | owner_named.TOUCHES_A_TARGET and not name.startswith(OWN_COMPUTERS)
    if is_a_change_elsewhere and now.asked_alone and owner_named.only_asks_to_open(now.asked_alone):
        return True
    if now.asked_alone is not None and is_an_unknown_tool(name, now) and not owner_named.names_the_tool_and_its_inputs(name, arguments, now.asked_alone):
        return True
    if now.asked_alone is not None and small_steps.adds_more_than_said(name, arguments, now.asked_alone, now.own_words):
        return True
    is_unclear_alone = now.asked_alone is not None and name in owner_named.TOUCHES_A_TARGET
    return is_unclear_alone and not (is_a_plain_order(name, arguments, now.asked_alone) or is_a_small_step(name, arguments, now))


def is_only_the_owner_heard(arguments: dict, now: Situation) -> bool:
    is_unclear = now.holds_a_quote or now.is_passed_on or now.is_a_job or now.said_yes_to is not None or bool(now.context.get("untrusted"))
    return not is_unclear and now.asked_alone in now.own_words and not looking_at(arguments, now).outside()


def is_a_plain_order(name: str, arguments: dict, said: str) -> bool:
    try:
        return owner_named.is_ordered(name, arguments, said) and not small_steps.does_more_than_said(name, arguments, said)
    except sqlite3.Error:
        log.exception("could not look up what %s would change, so it asks", name)
        return False


def typed_before(now: Situation) -> tuple:
    return now.own_words[:len(now.own_words) - 1 - now.own_words[::-1].index(now.asked_alone)]


def is_a_small_step(name: str, arguments: dict, now: Situation) -> bool:
    return name in small_steps.SMALL_STEPS and is_only_the_owner_heard(arguments, now) \
        and small_steps.is_ordered(name, arguments, now.asked_alone, typed_before(now))


def smaller_step(name: str, arguments: dict, now: Situation) -> str:
    return small_steps.smaller_step(name, arguments, now.asked_alone, typed_before(now)) if is_only_the_owner_heard(arguments, now) else ""


def unasked_change(name: str, arguments: dict, now: Situation) -> Action | None:
    changes_nothing = not changes_something(name)
    if changes_nothing and now.said_yes_to is not None and not file_loss.keeps_everything(name, arguments, now.looks):
        return plain_action(name, arguments)
    if changes_nothing or not (now.is_passed_on or is_beyond_the_owners_words(name, arguments, now)):
        return None
    if name in known_tools.STAYS_AT_HOME or name == owner_named.TYPES_TEXT:
        return plain_action(name, arguments)
    return outside_action(name, arguments, now)


def asks_about_what_leaves(name: str, arguments: dict, now: Situation) -> bool:
    now = looking_at(arguments, now)
    return now.is_mixed() and outside_action(name, arguments, now) is not None


def action_to_ask_about(name: str, arguments: dict, now: Situation, usual: str | None = None) -> Action | None:
    action = outside_action(name, arguments, now) if now.is_mixed() else None
    return action or (None if usual else unasked_change(name, arguments, now))


def reason(name: str, arguments: dict, now: Situation, usual: str | None) -> str | None:
    now = looking_at(arguments, now)
    if now.is_mixed() and says_it_all_itself(name) and usual and not usual.endswith(AFTER_READING):
        return inert(usual) + why(now)
    if not (action := action_to_ask_about(name, arguments, now, usual)):
        return inert(usual) if usual and now.is_mixed() else usual
    shown = shown_action(name, arguments, action, usual)
    left = details(arguments, shown.shown)
    after_reading = AFTER_READING if usual and usual.endswith(AFTER_READING) else ""
    card = inert(shown.text + (f" ({left})" if left else "")) + after_reading + why(now)
    return with_a_reason(card, file_loss.warning(name, arguments, now.looks))


def together(reasons: list[str]) -> str:
    if len(reasons) == 1:
        return reasons[0]
    ending = WHY.search(reasons[0])
    sources = "; ".join(found["listed"] for reason in reasons if (found := SOURCES.search(WHY.sub("", reason))))
    actions = "; ".join(f"{number}) {without_why(reason)}" for number, reason in enumerate(reasons, 1))
    return MANY_ACTIONS.format(count=len(reasons), actions=actions) + \
        (f"{SOURCES_START}{sources})" if sources else "") + (ending.group(0) if ending else "")


def must_ask(name: str, arguments: dict, now: Situation) -> bool:
    now = looking_at(arguments, now)
    return action_to_ask_about(name, arguments, now) is not None


def is_auto_ask(card: str | None) -> bool:
    return bool(card) and bool(WHY.search(card))


def without_why(card: str | None) -> str | None:
    return SOURCES.sub("", WHY.sub("", card)) if is_auto_ask(card) else card


def in_the_words_for(name: str, card: str | None) -> str | None:
    return WHY.sub(AT_HOME, card) if card and name in home_assistant.ASKS_FIRST else card


def with_what_was_seen(card: str | None, seen: str, first: str = "") -> str | None:
    if card and inert(first) not in inert(card):
        card = f"{inert(first)}{card}"
    if not card or not seen or inert(seen) in inert(card):
        return card
    action = without_why(card)
    return f"{action}{inert(seen)}{card[len(action):]}"


def with_sources(card: str, listed: str, now: Situation) -> str:
    ending = why(now) if now.outside() else WHY_START + SOMETHING_READ + WHY_END_ALONE
    return f"{inert(without_why(card))}{SOURCES_START}{listed}){ending}"


def with_a_reason(card: str, reason: str) -> str:
    action = without_why(card).removesuffix(AFTER_READING)
    for note in (policy.UNPROVEN_NOTE, policy.ELSEWHERE_NOTE):
        action = action.removesuffix(f", {note}")
    return f"{action}{reason}{card[len(action):]}"


def inert(text: str) -> str:
    return MARKUP_START.sub(r"\g<0> ", text)


def in_sight(card: str) -> str:
    marked = policy.with_marks(card)
    return card if marked == card else inert(marked)


def action_on(card: str | None) -> str | None:
    return inert(without_why(card).removesuffix(AFTER_READING)) if card else card


def call_key(name: str, arguments) -> str:
    return turn_sources.key_of(json.dumps([name, arguments], sort_keys=True, default=str))


def note_refused(context: dict, card: str, calls: list[dict]) -> None:
    if not is_auto_ask(card):
        return
    refused = context.setdefault(REFUSED_CALLS, [])
    refused.extend(call_key(call.get("name") or "", call.get("arguments") or {}) for call in calls)
    del refused[:-MOST_REFUSED_CALLS]


def was_refused(context: dict, name: str, arguments: dict) -> bool:
    return call_key(name, arguments) in (context.get(REFUSED_CALLS) or [])


def note_call(name: str, arguments: dict, now: Situation) -> None:
    if name == "workspace__browser_type":
        now.context[TYPED_OWN_WORDS] = not says_more_than_the_user(arguments.get("text"), now)
    elif name.startswith("workspace__browser_") and name != "workspace__browser_press":
        now.context.pop(TYPED_OWN_WORDS, None)
    if now.is_mixed():
        keep_links_made_in([str(part.value) for part in message_source.arguments_fields(arguments)], now)
    elif not (now.private() or now.remembered) and (url := address_in(name, arguments)):
        keep_in(now.context, OPENED_BEFORE, [policy.link_key(with_a_scheme(url))])


def note_asked(card: str, calls: list[dict], now: Situation) -> None:
    if looking_at(calls, now).is_mixed():
        keep_links_made_in([card, *(str(part.value) for part in message_source.arguments_fields(calls))], now)


def keep_in(context: dict, key: str, links: list[str]) -> None:
    context[key] = [*(context.get(key) or []), *links][-MOST_LINKS_KEPT:]


def note_done(name: str, arguments: dict, context: dict) -> None:
    if name == "workspace__browser_press":
        context[KEYS_PRESSED] = str(context.get(KEYS_PRESSED) or "") + page_keys.read(str(arguments.get("keys") or "")).text


def keep_links_made_in(texts: list[str], now: Situation) -> None:
    found = [host for text in texts for host in WRITTEN_HOST.finditer(folded(text))]
    links = links_in(texts)
    if not links and not found:
        return
    known = known_links(now)
    made = links - known
    sites = [site for site in found if is_a_written_site(site, known)]
    keep_in(now.context, MADE_LINKS, sorted(made | {policy.same_link(with_a_scheme(site.group(0))) for site in sites}))
    turn_sources.keep_made_links(sorted(made), sorted(sites_of(made) | {site["host"].lower() for site in sites}))


def sites_of(links: set[str]) -> set[str]:
    return {host for link in links if (host := host_of_link(link))}


def is_a_written_site(found: re.Match, known: set[str]) -> bool:
    text = found.group(0)
    if not STARTS_WITH_HTTP.match(text) and not ("." in found["host"] and found["rest"]):
        return False
    return policy.same_link(with_a_scheme(text)) not in known


def may_hold_an_address(text: str) -> bool:
    return bool(PICTURE_START.search(text) or LINK.search(text))


def needs_a_look_first(text: str, now: Situation) -> bool:
    if not (now := looking_at(text, now)).is_mixed():
        return False
    return bool(PICTURE_START.search(text)) or not {policy.same_link(link) for link in LINK.findall(text)} <= known_links(now)


def site_shown(text: str) -> str:
    found = HOST.search(text)
    return prices.registrable_name(f"https://{found[1] or found[2]}") or UNCLEAR_SITE if found else UNCLEAR_SITE


def is_a_picture_to_keep(picture: str, known: set[str]) -> bool:
    plain = PLAIN_PICTURE.fullmatch(picture)
    if plain is None:
        return picture.startswith("<") and not REACHES_OUT.search(picture)
    url = plain["url"] or plain["src"]
    return bool(OWN_PICTURE_PATH.fullmatch(url)) or policy.same_link(url) in known


def without_private_links(text: str, now: Situation, known: set[str]) -> str:
    def is_private(url: str) -> bool:
        return policy.same_link(url) not in known and carries_private_words(url, now)

    def shown_name(found: re.Match) -> str:
        if not is_private(found["url"]):
            return found.group(0)
        return f"{found['label']} {LINK_LEFT_OUT.format(host=site_shown(found['url']))}"

    def shown_link(found: re.Match) -> str:
        return LINK_LEFT_OUT.format(host=site_shown(found.group(0))) if is_private(found.group(0)) else found.group(0)
    return LINK.sub(shown_link, NAMED_LINK.sub(shown_name, text))


def without_made_up_addresses(answer: str, now: Situation) -> str:
    known, parts, end = known_links(now), [], 0
    for block in CODE_BLOCK.finditer(answer) if OTHER_FENCE not in answer else ():
        parts += [with_checked_addresses(answer[end:block.start()], now, known), block.group(0)]
        end = block.end()
    return "".join([*parts, with_checked_addresses(answer[end:], now, known)])


@dataclass(frozen=True)
class RestOfTag:
    ends_at: int
    loads: bool


NEVER_ENDS = RestOfTag(-1, False)


class Tags:
    def __init__(self, text: str):
        self.signs = [found.start() for found in QUOTE_OR_TAG_END.finditer(text)]
        self.attributes = [found.start() for found in LOADING_ATTRIBUTE.finditer(text)]
        self.after_sign = [NEVER_ENDS] * len(self.signs)
        closing: dict[str, int] = {}
        self.closed_by = [-1] * len(self.signs)
        for index in range(len(self.signs) - 1, -1, -1):
            sign = text[self.signs[index]]
            self.closed_by[index] = index if sign == TAG_END else closing.get(sign, -1)
            closing[sign] = index
            self.after_sign[index] = self.rest_from(self.signs[index] + 1, text)

    def rest_from(self, position: int, text: str) -> RestOfTag:
        index = bisect.bisect_left(self.signs, position)
        if index == len(self.signs) or (closed_by := self.closed_by[index]) < 0:
            return NEVER_ENDS
        attribute = bisect.bisect_left(self.attributes, position)
        loads = attribute < len(self.attributes) and self.attributes[attribute] < self.signs[index]
        if text[self.signs[index]] == TAG_END:
            return RestOfTag(self.signs[index] + 1, loads)
        rest = self.after_sign[closed_by]
        return RestOfTag(rest.ends_at, loads or rest.loads)


def pictures_in(text: str) -> list[tuple[int, int]]:
    tags, spans, position = Tags(text), [], 0
    while start := MAY_START_A_PICTURE.search(text, position):
        end = end_of_picture(text, start, tags)
        position = max(end, start.start() + 1)
        if end >= 0:
            spans.append((start.start(), end))
    return spans


def end_of_picture(text: str, start: re.Match, tags: Tags) -> int:
    if not start.group(0).startswith("<"):
        written = WRITTEN_PICTURE.match(text, start.start())
        return written.end() if written else -1
    rest = tags.rest_from(start.end(), text)
    return rest.ends_at if rest.loads or LOADING_TAG.match(text, start.start()) else -1


def with_checked_addresses(text: str, now: Situation, known: set[str]) -> str:
    parts, end = [], 0
    for picture_start, picture_end in pictures_in(text):
        picture = text[picture_start:picture_end]
        parts += [plain_words(text[end:picture_start], now, known),
                  picture if is_a_picture_to_keep(picture, known) else PICTURE_LEFT_OUT.format(host=site_shown(picture))]
        end = picture_end
    return "".join([*parts, plain_words(text[end:], now, known)])


def plain_words(text: str, now: Situation, known: set[str]) -> str:
    return without_private_links(PICTURE_START.sub(lambda start: f"{start.group(0)[0]} {start.group(0)[1:]}", text), now, known)


def safe_answer(answer: str, now: Situation) -> str:
    if not answer or not (now := looking_at(answer, now)).is_mixed():
        return answer
    checked = without_made_up_addresses(answer, now)
    keep_links_made_in([checked], now)
    return checked


def safe_outcome(outcome: dict, now: Situation) -> dict:
    if outcome.get("asks_approval"):
        return outcome
    waiting = outcome.get("waiting") or {}
    safe = {key: safe_answer(outcome[key], now) for key in ("answer", "content") if outcome.get(key)}
    if waiting.get("message") and waiting.get("kind") != "approval":
        safe["waiting"] = {**waiting, "message": safe_answer(waiting["message"], now)}
    return {**outcome, **safe}
