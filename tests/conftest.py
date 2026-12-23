"""All notices, shops, numbers and codes in these tests are made up."""

import email
from datetime import datetime
from email.message import EmailMessage
from email.policy import default
from pathlib import Path

import pytest

from tw_bookkeeping.classify.rules import Classifier, UserRules
from tw_bookkeeping.config import General
from tw_bookkeeping.importers import import_messages
from tw_bookkeeping.models import TAIPEI, ImportSummary, ParsedTransaction, TxType
from tw_bookkeeping.parsers.base import hash_code, normalize_merchant
from tw_bookkeeping.storage import Store

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> EmailMessage:
    return email.message_from_bytes((FIXTURES / f"fictional_{name}.eml").read_bytes(), policy=default)


_count = 0


def tx(when: str = "2026-12-01 12:30", amount: int = 18500, merchant: str = "範例咖啡店", **more) -> ParsedTransaction:
    """A purchase from its own message. `when` without a time means the notice gave none."""
    global _count
    _count += 1
    values = {
        "occurred_at": datetime.fromisoformat(when).replace(tzinfo=TAIPEI),
        "time_known": len(when) > 10,
        "amount": amount,
        "merchant_raw": merchant,
        "merchant_normalized": normalize_merchant(merchant),
        "card_last4": "0000",
        "tx_type": TxType.PURCHASE if amount >= 0 else TxType.REFUND,
        "source_parser": "test",
        "source_kind": "authorization",
        "raw_hash": f"message {_count}",
        "confidence": 1.0,
    }
    if code := more.pop("code", None):
        values["auth_code_hash"] = hash_code(code)
    return ParsedTransaction(**(values | more))


@pytest.fixture
def store(tmp_path: Path):
    s = Store.create(tmp_path / "bookkeeping.db")
    yield s
    s.close()


@pytest.fixture
def add(store: Store):
    return lambda p, category="餐飲", source="rule:餐飲:咖啡", **more: store.add(p, category, source, **more)


@pytest.fixture
def load(store: Store):
    def run(*messages: EmailMessage, settings: General | None = None, **more) -> ImportSummary:
        classifier = Classifier(UserRules(), store.merchant_rules())
        return import_messages(store, messages, "eml", classifier, settings or General(), **more)

    return run
