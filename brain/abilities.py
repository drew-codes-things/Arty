""""What can you do?": an honest list built from the tools Arty really has right now, not from the model's idea of
itself. A group of tools is listed only when at least one of its tools is installed, so a server that's down or a
tool that's removed never shows as something Arty can do.
"""
import fnmatch
import re

import home_assistant
import own_web_apps
import wake_pc
import web_app_tools

QUESTION = re.compile(r"\bwhat (?:else )?(?:can|could) you do\b|\bwhat are you (?:able|capable)\b|"
                      r"\bwhat are your (?:abilities|capabilities|skills|features)\b|\bwhat can i (?:ask|get) you\b|"
                      r"^\W*(?:help|commands)\W*$", re.IGNORECASE)

# How each tool group (brain.json "tool_groups") reads to the user. A group not here uses its own description.
FOR_THE_USER = {
    "email": "email: pick out the important emails and tell you about new ones, search and read them, draft replies, "
             "and, once your mailbox is connected, send or reply only after you say yes to the exact email",
    "calendar": "your calendar: what's on, and adding, moving or removing events (in your own Starfire Calendar app once it's "
                "connected, only after you say yes)",
    "drive": "your own Starfire Drive app, once it's connected: save files or make share links, only after you say yes",
    "app_undo": "undo the last change I made in your Starfire Calendar or Starfire Drive app (after you say yes)",
    "tasks_app": "your own Starfire Tasks app, once it's connected: what is due, add a task, tick one off (after you say yes)",
    "read_later_app": "your own Starfire Read Later app, once it's connected: save a link, see your reading list",
    "keep_app": "your own Starfire Notes app, once it's connected: save a note, find notes",
    "home_assistant": "your home through Home Assistant: read the devices you picked, and change one only after you say yes",
    "lists": "lists: shopping, to-do or any other list",
    "notes": "notes: save things and find them again",
    "study": "study: deadlines with reminders, and revision quizzes with flashcards",
    "weather": "the weather and forecasts",
    "tasks": "reminders and scheduled jobs, sent to Updates in the phone and desktop apps",
    "homelab": "your homelab: server status and IPs, websites up or down, diagnosing and restarting servers (with your OK)",
    "nextcloud": "your Nextcloud: list, search, fetch and upload files",
    "media": "your media library: what is new, playing or coming up, search it, scan it or ask for a title (with your OK)",
    "browser": "a web browser on my desktop: open sites, click, type, download, and read your LinkedIn posts",
    "screen": "my desktop: look at the screen, click, type and open apps",
    "computer": "a Linux computer of my own: run commands, read and write files, write and test code",
    "documents": "documents: read PDFs, Word, Excel and scans, and search your document library",
    "make_files": "make real files for you: Word documents, PDFs, PowerPoint slides, Excel spreadsheets and more",
    "files": "files you send me: convert pictures, audio and video to other formats",
    "models": "other AI models: hand a job to one (like a coding model) or switch my main model",
    "recap": "a recap of your week, and LinkedIn post ideas",
    "memory_admin": "my memory of you: show it, correct it or forget things",
    "thinking": "step-by-step planning for hard problems, and time zones",
    "security": "defensive security questions, answered from an offline library (CVE, CWE, MITRE ATT&CK, OWASP) with the source and date",
    "reckoning": "exact sums, date and clock maths, unit conversions and exchange rates",
}
# Done by Arty's own code, so always there.
ALWAYS = [
    "answer questions, searching the web when it helps (\"use your desktop to...\" for a full, sourced answer)",
    "write posts, emails and messages in your style (\"learn how I write\" to update it)",
    "check what I write in your name against your own writing habits (\"learn my writing voice from this: ...\", then \"does this sound "
    "like me?\")",
    "work things out exactly (\"what's 15% of 240\")",
    "remember what you tell me, and what we talked about before",
    "undo the last thing I set or added (\"undo that\")",
    "send you a regular digest on topics you pick, with your calendar, tasks, notes and unread mail count if you want (\"every "
    "Sunday at 9 send me a digest about electric cars\")",
    "check in with you on days you pick and ask how things are, with one question (\"check in with me every evening at 8\")",
    "in the phone app: open a call or a ready-written text for you to press call or send (\"text Sam saying I'm late\")",
]
CANT = ("place calls or send texts myself (in the phone app I'll open them for you to press call or send), {home}order, book or "
        "pay for things, or send emails or post anything without your OK")
CANT_RUN_THE_HOME = "control smart-home devices, "


def is_question(text: str) -> bool:
    return bool(QUESTION.search(text or ""))


def available_groups(tool_groups: dict, installed: set[str]) -> list[str]:
    """The groups that have at least one installed tool (group tool names may end in a * wildcard)."""
    return [group for group, spec in tool_groups.items()
            if any(fnmatch.filter(installed, pattern.replace("sequential_thinking", "sequential-thinking"))
                   for pattern in spec.get("tools", []))]


def _is_ready(group: str, config: dict | None) -> bool:
    if group == home_assistant.TOOL_GROUP:
        return runs_the_home()
    return group != "wake_pc" or wake_pc.is_set_up(config)


def runs_the_home() -> bool:
    return web_app_tools.is_set_up(own_web_apps.HOME_ASSISTANT)


def _for_the_user(group: str, tool_groups: dict, config: dict | None) -> str:
    if group == "wake_pc":
        return wake_pc.ability(config)
    return FOR_THE_USER.get(group) or tool_groups[group].get("description", group)


def describe(tool_groups: dict, installed: set[str], config: dict | None = None) -> str:
    groups = [group for group in available_groups(tool_groups, installed) if _is_ready(group, config)]
    lines = [f"- {_for_the_user(group, tool_groups, config)}" for group in groups]
    lines += [f"- {thing}" for thing in ALWAYS]
    return ("Here's what I can do right now:\n\n" + "\n".join(lines)
            + f"\n\nWhat I can't do: {CANT.format(home='' if runs_the_home() else CANT_RUN_THE_HOME)}. "
              "If something isn't working, I'll tell you rather than pretend.")
