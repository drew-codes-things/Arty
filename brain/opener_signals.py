import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import bad_time
import digests
import group_words
import quick_first
import store
import world_names

WORK, MUSIC, DIGEST = "work", "music", "digest-{id}"
LOOKED_AT = timedelta(hours=24)
LULL = timedelta(minutes=5)
STRETCH_BREAK = timedelta(minutes=30)
LONG_STRETCH = timedelta(hours=2)
FEWEST_MESSAGES = 5
MUSIC_LASTS = timedelta(minutes=45)
ISSUE_SETTLES = timedelta(hours=1)
ISSUE_IS_NEW = timedelta(hours=24)
PLAYING_TOOLS = frozenset({"workspace__youtube_play", "workspace__browser_play"})
NOT_MUSIC = re.compile(r"\b(?:videos?|films?|movies?|trailers?|clips?|tutorials?|episodes?|podcasts?|lectures?|series|show|news)\b", re.IGNORECASE)
MUSIC_IS_OVER = re.compile(r"\b(?:stop|pause|mute|quiet|close)\b|\b(?:turn|switch|shut)\b[^.!?\n]{0,20}\b(?:off|down)\b", re.IGNORECASE)
STARTED_BY_ARTY = re.compile(r"\((?:back at the computer|been in .{1,200} a while)\)")
MORE_LIGHT = world_names.listed("""
cars, electric cars, bikes, e-bikes, steam trains, space, space travel, the moon, planets, gadgets, phones, laptops, keyboards, cameras, robots,
open source, web design, architecture, interior design, fashion, houseplants, wild flowers, recipes, bread making, board game design,
physics, chemistry, geology, languages, crosswords, city breaks, walks, festivals""")
CAN_BE_SORE = ("risk", "bridge", "crime novels", "counter-strike")
LIGHT = world_names.one_of(group_words.FOOD, group_words.DRINKS, group_words.SPORTS, group_words.GAMES, group_words.MUSIC, group_words.INSTRUMENTS,
                           group_words.ANIMALS, group_words.HOBBIES, MORE_LIGHT, without=CAN_BE_SORE)
KIND_OF = rf"(?:the|new|classic|vintage|modern|home|local|indie|electric|women['\u2019]s|men['\u2019]s|{world_names.one_of(world_names.PEOPLES)})"
ABOUT_IT = r"(?:news|recipes|tips|ideas|reviews|releases|leagues?|tournaments?|festivals?)"
LIGHT_SUBJECT = re.compile(rf"(?:{KIND_OF} )*{LIGHT}(?: {ABOUT_IT})?", re.IGNORECASE)
JOINS = re.compile(r"\s*(?:,|&|\band\b)\s*", re.IGNORECASE)
POINT_START = "- "


@dataclass(frozen=True)
class Signal:
    topic: str
    subject: str = ""


def sent_at(record: dict) -> datetime:
    return datetime.fromisoformat(record["time"])


def own_records(config: dict, now: datetime) -> list[dict]:
    if not config.get("conversations_dir"):
        return []
    records = bad_time.own_records_since(config, (now - LOOKED_AT).isoformat(timespec="seconds"))
    return [record for record in records if sent_at(record) < now + LULL]


def is_in_a_lull(records: list[dict], now: datetime) -> bool:
    return not records or now - sent_at(records[0]) >= LULL


def latest_stretch(records: list[dict]) -> list[dict]:
    stretch = records[:1]
    for record in records[1:]:
        if sent_at(stretch[-1]) - sent_at(record) > STRETCH_BREAK:
            break
        stretch.append(record)
    return stretch


def long_stretch(records: list[dict], now: datetime) -> Signal | None:
    stretch = latest_stretch(records)
    if len(stretch) < FEWEST_MESSAGES or now - sent_at(stretch[0]) > STRETCH_BREAK:
        return None
    if any(STARTED_BY_ARTY.match(record["user"]) for record in stretch):
        return None
    return Signal(WORK) if sent_at(stretch[0]) - sent_at(stretch[-1]) >= LONG_STRETCH else None


def started_music(record: dict) -> bool:
    tools = record.get("tools")
    return isinstance(tools, list) and any(tool in PLAYING_TOOLS for tool in tools if isinstance(tool, str)) \
        and not NOT_MUSIC.search(record["user"])


def music_playing(records: list[dict], now: datetime) -> Signal | None:
    for record in records:
        if now - sent_at(record) > MUSIC_LASTS:
            return None
        if started_music(record):
            return Signal(MUSIC)
        if MUSIC_IS_OVER.search(record["user"]):
            return None
    return None


def is_a_light_subject(subject: str) -> bool:
    return all(map(LIGHT_SUBJECT.fullmatch, JOINS.split(subject))) and not quick_first.needs_care([subject])


def topics_with_news(topics: list[str], text: str) -> list[str]:
    lines = text.split("\n")
    followed_by_a_point = {line for line, following in zip(lines, lines[1:]) if following.startswith(POINT_START)}
    return [topic for topic in topics if topic[:1].upper() + topic[1:] in followed_by_a_point]


def news_in(row: dict, job: dict, now: datetime) -> Signal | None:
    issues = store.digest_issues(row["id"]) if row["enabled"] else []
    if not issues or not ISSUE_SETTLES <= now - datetime.fromtimestamp(issues[0]["created"]) < ISSUE_IS_NEW:
        return None
    subject = next(filter(is_a_light_subject, topics_with_news(job["spec"]["topics"], issues[0]["text"])), "")
    return Signal(DIGEST.format(id=row["id"]), subject) if subject else None


def current(config: dict, now: datetime) -> list[Signal]:
    records = own_records(config, now)
    if not is_in_a_lull(records, now):
        return []
    found = [music_playing(records, now), long_stretch(records, now), *(news_in(row, job, now) for row, job in digests.rows())]
    return [signal for signal in found if signal]
