import logging
from pathlib import Path

import turn_limits

PLACES_SHOWN = 5
WHERE = " (private turn: %s at %s)"
UNKNOWN_PLACE = "an unknown place"


def places(trace) -> str:
    found = []
    while trace is not None:
        code = trace.tb_frame.f_code
        found.append(f"{Path(code.co_filename).name}:{trace.tb_lineno} {code.co_name}")
        trace = trace.tb_next
    return " > ".join(found[-PLACES_SHOWN:]) or UNKNOWN_PLACE


def shown(value):
    if isinstance(value, BaseException):
        return type(value).__name__
    may_quote = isinstance(value, (dict, list, tuple, set, frozenset, bytes)) or isinstance(value, str) and len(value.split()) > 1
    return turn_limits.PRIVATE_WORDS if value and may_quote else value


def shown_arguments(message, arguments):
    if isinstance(arguments, dict):
        return {name: shown(value) for name, value in arguments.items()} if "%(" in str(message) else (turn_limits.PRIVATE_WORDS,)
    return tuple(shown(value) for value in arguments or ())


def without_words(record: logging.LogRecord) -> logging.LogRecord:
    error = record.exc_info[1] if record.exc_info else None
    if not (turn_limits.is_private() or turn_limits.came_from_a_private_turn(error)):
        return record
    if record.args:
        record.args = shown_arguments(record.msg, record.args)
    if error is not None:
        record.msg = record.getMessage() + WHERE % (type(error).__name__, places(record.exc_info[2]))
        record.args = None
        record.exc_info = record.exc_text = None
    return record


def make_record(*arguments, **named) -> logging.LogRecord:
    return without_words(logging.LogRecord(*arguments, **named))


def install() -> None:
    logging.setLogRecordFactory(make_record)
