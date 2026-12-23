import re
from calendar import day_name, month_name
from zoneinfo import available_timezones

import reckon

NUMBERS_AND_SIGNS = r"[\d\s.,:()+=%*/^×÷-]|(?<=\d)e(?=[+-]\d)"
DAYS_AND_MONTHS = (*day_name, *month_name[1:])
SPAN_WORDS = ("today", "day", "days", "week", "weeks", "month", "months", "is", "a", "and", "after", "before", "from", "ago")
NO_DATES = "No dates found in the message; use date_maths with the dates."
UNIT_NAMES = (*(unit for scale in reckon.SCALES for unit in scale), *reckon.TEMPERATURES)
ZONES = "|".join(map(re.escape, sorted(available_timezones())))
MOMENT = (rf'\{{(?:"timezone":\s*"(?:{ZONES})"|"datetime":\s*"[\dT:.+Z-]+"|"day_of_week":\s*"(?:{"|".join(day_name)})"'
          r'|"is_dst":\s*(?:true|false)|[,\s])+\}')
CONVERTED = rf'\{{(?:"(?:source|target)":\s*{MOMENT}|"time_difference":\s*"[+-][\d.]+h"|[,\s])+\}}'


def numbers_and(*phrases: str) -> str:
    listed = "|".join(map(re.escape, sorted(phrases, key=len, reverse=True)))
    return rf"(?:{NUMBERS_AND_SIGNS}|(?i:(?:{listed})(?![a-z])))++"


OWN_RESULTS = {name: re.compile(whole_result) for name, whole_result in {
    "calculate": numbers_and("of"),
    "date_maths": numbers_and(*DAYS_AND_MONTHS, *SPAN_WORDS),
    "date_facts": numbers_and(*DAYS_AND_MONTHS, *SPAN_WORDS, *reckon.NAMED_DAYS, "easter sunday", "the date", NO_DATES),
    "clock_maths": numbers_and("h", "m", "day", "days", "later", "earlier"),
    "convert_units": numbers_and(*UNIT_NAMES),
    "time__get_current_time": MOMENT,
    "time__convert_time": CONVERTED,
    "use_tools": (r"Unlocked: (?:[a-z_]+(?:, [a-z_]+)*|nothing \(unknown group\))\. "
                  r"Those tools are available from your next step\."),
    "notify_user": (r"sent to Updates in the phone and desktop apps|held until your quiet hours end"
                    r"|notification failed: the apps' feed isn't set up"),
    "start_background_task": r"Started background task #\d+\. You'll get a notification when it's done\.",
    "cancel_scheduled": r"Cancelled\.",
    "note_save": r"Noted \(#\d+\)\.",
    "note_delete": r"Deleted that note\.|There's no note #\d+\.",
}.items()}


def is_outside(name: str, result: str | None = None) -> bool:
    whole_result = OWN_RESULTS.get(name)
    return whole_result is None or result is not None and not whole_result.fullmatch(result)
