import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

import store
import tryout_places

log = logging.getLogger("brain.online_budget")

UNITS_PER_COIN = 1_000_000_000
TOKENS_PER_PRICE = 1_000_000
HIDDEN_PROMPT_TOKENS = 1000
LIKELY_BYTES_PER_TOKEN = 4
MOST_TIMES_THE_ESTIMATE = 4
SPENT_DECIMALS = 6
SCHEMA = """CREATE TABLE IF NOT EXISTS online_spend (
  provider TEXT NOT NULL,
  month TEXT NOT NULL,
  spent INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (provider, month)
)"""
RESERVE = """UPDATE online_spend SET spent = spent + :amount
WHERE provider = :provider AND month = :month AND (:cap IS NULL OR spent + :amount <= :cap)"""


class NoPrices(Exception):
    pass


class OverBudget(Exception):
    pass


class SpendingUnknown(Exception):
    pass


@dataclass(frozen=True)
class Usage:
    prompt: int
    written: int


@dataclass(frozen=True)
class Reservation:
    provider: str
    month: str
    amount: int


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def month_of(zone) -> str:
    return utc_now().astimezone(zone).strftime("%Y-%m")


def cost(choice, usage: Usage) -> int:
    coins = (Decimal(str(choice.input_price)) * usage.prompt + Decimal(str(choice.output_price)) * usage.written) / TOKENS_PER_PRICE
    return int((coins * UNITS_PER_COIN).to_integral_value(ROUND_CEILING))


def most_usage(sent_bytes: int, reply_tokens: int) -> Usage:
    return Usage(sent_bytes + HIDDEN_PROMPT_TOKENS, reply_tokens)


def likely_usage(sent_bytes: int, written_bytes: int) -> Usage:
    return Usage(sent_bytes // LIKELY_BYTES_PER_TOKEN, written_bytes // LIKELY_BYTES_PER_TOKEN)


def is_believable(reported: Usage, most: Usage) -> bool:
    return reported.prompt <= most.prompt * MOST_TIMES_THE_ESTIMATE and reported.written <= most.written * MOST_TIMES_THE_ESTIMATE


def checked_usage(reported: Usage | None, most: Usage, likely: Usage) -> Usage | None:
    if reported is None or not is_believable(reported, most):
        return None
    return Usage(max(reported.prompt, likely.prompt), max(reported.written, likely.written))


def in_units(cap: float | None) -> int | None:
    return None if cap is None else int((Decimal(str(cap)) * UNITS_PER_COIN).to_integral_value(ROUND_FLOOR))


def reserve(choice, most: Usage, zone) -> Reservation | None:
    if not choice.has_prices:
        if choice.monthly_cap is None:
            return None
        raise NoPrices(choice.provider)
    held = Reservation(choice.provider, month_of(zone), cost(choice, most))
    try:
        with tryout_places.outside_the_test(), store.write_lock, store.connect() as connection:
            connection.execute(SCHEMA)
            connection.execute("INSERT OR IGNORE INTO online_spend (provider, month) VALUES (?, ?)", (held.provider, held.month))
            taken = connection.execute(RESERVE, {"amount": held.amount, "provider": held.provider, "month": held.month,
                                                 "cap": in_units(choice.monthly_cap)}).rowcount
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't record online spending for %s: %s", choice.provider, type(error).__name__)
        if choice.monthly_cap is None:
            return None
        raise SpendingUnknown(choice.provider) from None
    if not taken:
        raise OverBudget(choice.provider)
    return held


def settle(held: Reservation | None, actual: int) -> None:
    if held is None:
        return
    try:
        with tryout_places.outside_the_test(), store.write_lock, store.connect() as connection:
            connection.execute("UPDATE online_spend SET spent = spent + ? WHERE provider = ? AND month = ?",
                               (actual - held.amount, held.provider, held.month))
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't correct the online spending for %s, so the estimate stays counted: %s", held.provider,
                    type(error).__name__)


def settle_usage(held: Reservation | None, choice, usage: Usage | None) -> None:
    if held is not None and usage is not None:
        settle(held, cost(choice, usage))


def spent_this_month(provider: str, zone) -> float:
    with tryout_places.outside_the_test(), store.write_lock, store.connect() as connection:
        connection.execute(SCHEMA)
        row = connection.execute("SELECT spent FROM online_spend WHERE provider = ? AND month = ?",
                                 (provider, month_of(zone))).fetchone()
    return round(row["spent"] / UNITS_PER_COIN, SPENT_DECIMALS) if row else 0.0
