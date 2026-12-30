import logging
import secrets
import sqlite3

import store

log = logging.getLogger("brain.online_models")

MARK_BYTES = 16
SCHEMA = "CREATE TABLE IF NOT EXISTS given_trust (model TEXT PRIMARY KEY, mark TEXT NOT NULL)"


def new_mark() -> str:
    return secrets.token_hex(MARK_BYTES)


def marks() -> dict[str, str]:
    try:
        with store.connect() as connection:
            connection.execute(SCHEMA)
            return {row["model"]: row["mark"] for row in connection.execute("SELECT model, mark FROM given_trust")}
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't read which online models are trusted, so none is: %s", type(error).__name__)
        return {}


def keep_only(kept: dict[str, str]) -> None:
    try:
        with store.write_lock, store.connect() as connection:
            connection.execute(SCHEMA)
            connection.execute("DELETE FROM given_trust")
            connection.executemany("INSERT INTO given_trust (model, mark) VALUES (?, ?)", kept.items())
    except (sqlite3.Error, OSError) as error:
        log.error("couldn't note which online models are trusted: %s", type(error).__name__)
