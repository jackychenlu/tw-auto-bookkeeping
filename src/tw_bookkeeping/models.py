"""The shapes that move between the parsers, the database and the reports."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Taiwan has had no daylight saving time since 1979, so no time zone database is needed
TAIPEI = timezone(timedelta(hours=8), "Asia/Taipei")

LOW_CONFIDENCE = 0.6

SourceKind = Literal["authorization", "settlement", "statement", "notice"]
Status = Literal["active", "duplicate", "pending_review"]


class BookError(Exception):
    """Something the user can act on. `code` becomes the exit code: 2 for a wrong request, 1 for the system."""

    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


class TxType(StrEnum):
    PURCHASE = "purchase"
    REFUND = "refund"
    PAYMENT = "payment"
    TRANSFER_OUT = "transfer_out"
    TRANSFER_IN = "transfer_in"
    FEE = "fee"
    OTHER = "other"


# money that comes back or comes in is stored negative
NEGATIVE = (TxType.REFUND, TxType.TRANSFER_IN)


class ParsedTransaction(BaseModel):
    """What a parser returns: not yet compared with other notices and not yet given a category."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    occurred_at: datetime
    time_known: bool = True
    amount: int = Field(description="in cents: NT$185 is 18500; refunds and income are negative", strict=True)
    currency: str = Field(default="TWD", pattern=r"^[A-Z]{3}$")
    amount_twd: int | None = Field(default=None, strict=True)
    merchant_raw: str
    merchant_normalized: str
    card_last4: str | None = Field(default=None, pattern=r"^\d{4}$")
    account_last4: str | None = Field(default=None, pattern=r"^\d{4}$")
    tx_type: TxType
    auth_code_hash: str | None = None
    source_parser: str
    source_kind: SourceKind
    raw_hash: str
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("occurred_at")
    @classmethod
    def _taipei(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=TAIPEI) if value.tzinfo is None else value.astimezone(TAIPEI)

    @model_validator(mode="after")
    def _sign(self) -> "ParsedTransaction":
        for value in (self.amount, self.amount_twd):
            if value and (value < 0) != (self.tx_type in NEGATIVE):
                raise ValueError(f"the sign of {self.tx_type} amounts is wrong")
        return self

    @property
    def last4(self) -> str:
        return self.card_last4 or self.account_last4 or ""


@dataclass(frozen=True)
class Transaction:
    """One row of the transactions table."""

    id: int
    occurred_at: datetime
    time_known: bool
    amount_cents: int
    currency: str
    amount_twd_cents: int | None
    merchant_raw: str
    merchant_normalized: str
    card_last4: str | None
    account_last4: str | None
    tx_type: TxType
    category: str
    category_source: str
    fingerprint: str
    auth_code_hash: str | None
    source_parser: str
    source_kind: SourceKind
    raw_hash: str
    raw_index: int
    status: Status
    merged_into_id: int | None
    user_locked: bool
    masked_snippet: str | None

    @property
    def last4(self) -> str:
        return self.card_last4 or self.account_last4 or ""

    @property
    def twd(self) -> int | None:
        """The amount in New Taiwan dollars (cents), or None for foreign money without a converted amount."""
        return self.amount_cents if self.currency == "TWD" else self.amount_twd_cents


def money(cents: int, currency: str = "TWD") -> str:
    """18500 as NT$185, 18550 as NT$185.50."""
    whole, rest = divmod(abs(cents), 100)
    text = f"{whole:,}" + (f".{rest:02d}" if rest else "")
    return ("-" if cents < 0 else "") + ("NT$" if currency == "TWD" else currency + " ") + text


@dataclass
class ImportSummary:
    messages: int = 0
    added: int = 0
    merged: int = 0
    already_imported: int = 0
    pending: int = 0
    suspected: int = 0
    skipped: int = 0
    uncategorized: int = 0
    llm_unanswered: int = 0
