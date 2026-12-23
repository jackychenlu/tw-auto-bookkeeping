"""Decides whether a new notice is about a purchase that is already in the book."""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from .models import ParsedTransaction, SourceKind, Transaction

# the notice that says most about the final amount leads the group
PRIORITY: dict[SourceKind, int] = {"settlement": 4, "statement": 3, "authorization": 2, "notice": 1}
SETTLE_DAYS = 3
SUSPECT_DAYS = 7


def fingerprint(when: datetime, cents: int, merchant: str, last4: str) -> str:
    return hashlib.sha256(f"{when:%Y-%m-%d}|{cents}|{merchant}|{last4}".encode()).hexdigest()


@dataclass(frozen=True)
class Group:
    """A transaction in the book with the notices already merged into it, itself included."""

    main: Transaction
    members: Sequence[Transaction]


@dataclass(frozen=True)
class Decision:
    kind: Literal["new", "same", "suspect"]
    group: Group | None = None


def _compare(new: ParsedTransaction, auth: str | None, group: Group) -> tuple[Literal["same", "suspect"], int] | None:
    """The verdict on one group and how far apart the dates are, or None when they have nothing in common."""
    main = group.main
    if new.tx_type != main.tx_type or new.amount != main.amount_cents or new.currency != main.currency:
        return None
    days = min(abs((new.occurred_at.date() - m.occurred_at.date()).days) for m in group.members)
    if days > SUSPECT_DAYS:
        return None

    codes = {m.auth_code_hash for m in group.members if m.auth_code_hash}
    if auth and codes:
        # approval numbers are only six digits, so a match also needs the same amount in the same week
        return ("same", days) if auth in codes else None
    if new.merchant_normalized != main.merchant_normalized:
        return None
    if new.last4 != main.last4:
        # a payment service does not say which card it charged
        unknown = not new.last4 or not main.last4
        return ("suspect", days) if unknown and days == 0 and new.source_kind != main.source_kind else None

    alike = [m for m in group.members if m.source_kind == new.source_kind]
    if days == 0:
        clocks = [m.occurred_at for m in alike if m.time_known and new.time_known]
        if clocks and new.occurred_at not in clocks:
            return "suspect", days  # two notices of one kind at different times: probably bought twice
        return "same", days
    if alike:
        return None  # the group already has its notice of this kind: another purchase on another day
    if new.source_kind == "settlement" and main.source_kind == "authorization":
        in_order = main.occurred_at <= new.occurred_at
    elif new.source_kind == "authorization" and main.source_kind == "settlement":
        in_order = new.occurred_at <= main.occurred_at
    else:
        return None
    return ("same" if days <= SETTLE_DAYS else "suspect", days) if in_order else None


def decide(new: ParsedTransaction, auth: str | None, groups: Sequence[Group]) -> Decision:
    """The closest group that is the same purchase, else the closest that might be."""
    verdicts = [(v[0], v[1], g) for g in groups if (v := _compare(new, auth, g))]
    verdicts.sort(key=lambda v: (v[0] != "same", v[1], v[2].main.occurred_at))
    return Decision(verdicts[0][0], verdicts[0][2]) if verdicts else Decision("new")
