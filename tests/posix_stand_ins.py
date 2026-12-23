import importlib.util
import os
import sys
import types

ABSENT_OPEN_FLAGS = ("O_NOFOLLOW", "O_NONBLOCK", "O_CLOEXEC", "O_DIRECTORY")


def fill_in() -> None:
    if importlib.util.find_spec("fcntl") is not None:
        return
    sys.modules.setdefault("fcntl", types.SimpleNamespace(flock=lambda *arguments: None, fcntl=lambda *arguments: 0,
                                                          LOCK_SH=1, LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, F_GETFL=3, F_SETFL=4))
    for name in ABSENT_OPEN_FLAGS:
        if not hasattr(os, name):
            setattr(os, name, 0)
