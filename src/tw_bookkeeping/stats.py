"""The figures of one month, for the summary and the report alike."""

import calendar
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from .classify.default_rules import INTERNAL
from .models import BookError, Transaction, TxType


@dataclass(frozen=True)
class Month:
    month: str
    spent: int
    income: int
    internal: int
    categories: list[tuple[str, int]]
    days: list[int]
    merchants: list[tuple[str, int, int]]
    # foreign amounts that the notice did not convert, left out of every total
    foreign: dict[str, int]
    count: int

    @property
    def net(self) -> int:
        return self.income - self.spent


def check_month(month: str) -> str:
    if not re.fullmatch(r"[12]\d{3}-(0[1-9]|1[0-2])", month):
        raise BookError(f"月份要寫成 YYYY-MM，例如 2026-12，不是 {month}")
    return month


def previous(month: str) -> str:
    year, number = int(month[:4]), int(month[5:])
    return f"{year - 1}-12" if number == 1 else f"{year}-{number - 1:02d}"


def of(month: str, rows: Sequence[Transaction]) -> Month:
    """Refunds are negative, so adding up already takes them off their category, day and merchant."""
    days = [0] * calendar.monthrange(int(month[:4]), int(month[5:]))[1]
    categories: Counter[str] = Counter()
    merchants: Counter[str] = Counter()
    times: Counter[str] = Counter()
    names: dict[str, str] = {}
    foreign: Counter[str] = Counter()
    income = internal = 0
    for t in rows:
        if t.twd is None:
            foreign[t.currency] += t.amount_cents
        elif t.category == INTERNAL:
            internal += abs(t.twd)
        elif t.tx_type == TxType.TRANSFER_IN:
            income -= t.twd
        else:
            categories[t.category] += t.twd
            days[t.occurred_at.day - 1] += t.twd
            merchants[t.merchant_normalized] += t.twd
            times[t.merchant_normalized] += 1
            names.setdefault(t.merchant_normalized, t.merchant_raw)
    return Month(
        month=month,
        spent=sum(categories.values()),
        income=income,
        internal=internal,
        categories=categories.most_common(),
        days=days,
        merchants=[(names[m], cents, times[m]) for m, cents in merchants.most_common() if cents > 0],
        foreign=dict(foreign),
        count=len(rows),
    )


def percent(part: int, whole: int) -> str:
    return f"{part * 1000 // whole / 10:.1f}%" if whole > 0 and part >= 0 else "—"
