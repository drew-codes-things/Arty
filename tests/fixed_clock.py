import contextlib
import datetime as datetime_module
import sys
import time
import unittest.mock
from datetime import date as real_date, datetime as real_datetime

START = real_datetime(2027, 1, 12, 9, 30)
real_time, real_localtime, real_gmtime, real_strftime = time.time, time.localtime, time.gmtime, time.strftime


class Ahead:
    seconds = 0.0


def now() -> float:
    return real_time() + Ahead.seconds


def restart() -> None:
    Ahead.seconds = START.timestamp() - real_time()


def fixed_strftime(form: str, moment=None) -> str:
    return real_strftime(form, moment or real_localtime(now()))


class LooksLikeTheRealOne(type(real_datetime)):
    def __instancecheck__(cls, thing) -> bool:
        return isinstance(thing, cls.__base__)

    def __subclasscheck__(cls, kind) -> bool:
        return issubclass(kind, cls.__base__)


class FixedDatetime(real_datetime, metaclass=LooksLikeTheRealOne):
    def __new__(cls, *arguments, **named):
        return real_datetime(*arguments, **named)

    @classmethod
    def now(cls, tz=None):
        return real_datetime.fromtimestamp(now(), tz)

    @classmethod
    def today(cls):
        return cls.now()


class FixedDate(real_date, metaclass=LooksLikeTheRealOne):
    def __new__(cls, *arguments, **named):
        return real_date(*arguments, **named)

    @classmethod
    def today(cls):
        return real_datetime.fromtimestamp(now()).date()


@contextlib.contextmanager
def fixed():
    with contextlib.ExitStack() as entered:
        for name, stand_in in (("time", now), ("strftime", fixed_strftime),
                               ("localtime", lambda seconds=None: real_localtime(now() if seconds is None else seconds)),
                               ("gmtime", lambda seconds=None: real_gmtime(now() if seconds is None else seconds))):
            entered.enter_context(unittest.mock.patch.object(time, name, stand_in))
        entered.callback(setattr, Ahead, "seconds", 0.0)
        for module in [datetime_module, *sys.modules.values()]:
            for name, real, stand_in in (("datetime", real_datetime, FixedDatetime), ("date", real_date, FixedDate)):
                if getattr(module, "__dict__", {}).get(name) is real:
                    entered.enter_context(unittest.mock.patch.object(module, name, stand_in))
        restart()
        yield
