import re
from datetime import datetime

import pytest
from conftest import FIXTURES, fixture

from tw_bookkeeping.importers import paste
from tw_bookkeeping.models import TAIPEI, TxType
from tw_bookkeeping.parsers import PARSERS
from tw_bookkeeping.parsers.base import (
    DecodeError,
    MissingField,
    can_parse,
    extract_text,
    hash_code,
    normalize_merchant,
    parse_amount,
    parse_datetime_tw,
    parse_money,
    raw_hash,
)

SENT = datetime(2026, 12, 5, 9, 0, tzinfo=TAIPEI)


def at(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=TAIPEI)


def parse(msg):
    parsers = [p for p in PARSERS if can_parse(p, msg)]
    assert len(parsers) == 1
    (found,) = parsers[0].parse(msg)
    return found


EXPECTED = {
    "card_purchase": {
        "occurred_at": at(2026, 12, 1, 12, 30), "time_known": True, "amount": 18500, "currency": "TWD",
        "amount_twd": None, "merchant_raw": "範例咖啡店（台北範例店）", "merchant_normalized": "範例咖啡店",
        "card_last4": "0000", "account_last4": None, "tx_type": TxType.PURCHASE, "auth_code_hash": hash_code("000000"),
        "source_parser": "fictional_bank_card", "source_kind": "authorization", "confidence": 1.0,
    },
    "card_settlement": {
        "occurred_at": at(2026, 12, 3), "time_known": False, "amount": 18500, "merchant_normalized": "範例咖啡店",
        "source_kind": "settlement", "auth_code_hash": None,
    },
    "card_foreign_no_year": {
        "occurred_at": at(2026, 12, 31, 23, 5), "amount": 101250, "currency": "USD", "amount_twd": 3280500,
        "merchant_normalized": "examplestore", "confidence": 0.8,
    },
    "card_refund": {
        "occurred_at": at(2026, 12, 3), "time_known": False, "amount": -18500, "merchant_raw": "範例咖啡店",
        "card_last4": "0000", "tx_type": TxType.REFUND, "source_kind": "notice",
    },
    "card_refund_decimal": {"amount": -123450, "merchant_normalized": "範例百貨", "tx_type": TxType.REFUND},
    "account_debit": {
        "occurred_at": at(2026, 12, 5), "amount": 120000, "merchant_raw": "範例電信費自動扣繳", "card_last4": None,
        "account_last4": "0000", "tx_type": TxType.PAYMENT, "source_parser": "fictional_bank_account",
        "source_kind": "notice",
    },
    "epayment": {
        "occurred_at": at(2026, 12, 6, 19, 45), "amount": 9000, "merchant_raw": "範例夜市小吃攤", "card_last4": None,
        "account_last4": None, "tx_type": TxType.PURCHASE, "source_parser": "fictional_epayment",
        "source_kind": "notice",
    },
    "epayment_no_date": {
        "occurred_at": at(2026, 12, 7), "time_known": False, "amount": 120000, "confidence": 0.5,
    },
}  # fmt: skip


@pytest.mark.parametrize("name", EXPECTED)
def test_fixture(name):
    msg = fixture(name)
    found = parse(msg)
    assert {k: getattr(found, k) for k in EXPECTED[name]} == EXPECTED[name]
    assert found.raw_hash == raw_hash(msg)


@pytest.mark.parametrize("name", ["card_purchase", "card_refund", "account_debit", "epayment"])
def test_pasted_text_gives_the_same(name):
    (msg,) = paste.read(extract_text(fixture(name)))
    assert parse(msg).model_dump(exclude={"raw_hash"}) == parse(fixture(name)).model_dump(exclude={"raw_hash"})


def test_missing_amount():
    msg = fixture("account_debit_no_amount")
    with pytest.raises(MissingField, match="amount"):
        parse(msg)


def test_unknown_message_and_other_senders():
    assert not any(can_parse(p, fixture("unknown")) for p in PARSERS)
    msg = fixture("card_purchase")
    msg.replace_header("From", "someone@example.com")
    assert not any(can_parse(p, msg) for p in PARSERS)


@pytest.mark.parametrize("path", sorted(FIXTURES.iterdir()), ids=lambda p: p.name)
def test_fixtures_are_made_up(path):
    assert path.name.startswith("fictional_") and path.suffix == ".eml"
    text = path.read_text(encoding="utf-8")
    assert "虛構" in text
    domains = re.findall(r"(?:@|//)([\w.-]+)", text)
    assert domains and all(d == "example.com" or d.endswith(".example") for d in domains)


@pytest.mark.parametrize(
    ("text", "currency", "cents"),
    [
        ("NT$1,234", "TWD", 123400),
        ("NT$ 185", "TWD", 18500),
        ("新台幣 1,234 元", "TWD", 123400),
        ("新臺幣1200元", "TWD", 120000),
        ("1,234.00 元", "TWD", 123400),
        ("NT$1234567", "TWD", 123456700),
        ("＄５０", "TWD", 5000),
        ("USD 12.5", "USD", 1250),
        ("US$0.99", "USD", 99),
        ("TWD 88", "TWD", 8800),
        ("商品 3 件，共 90 元", "TWD", 9000),
    ],
)
def test_amounts(text, currency, cents):
    assert parse_money(text) == (currency, cents)
    assert parse_amount(text) == cents


@pytest.mark.parametrize("text", ["", "185", "ABC 185", "NT$", "NT$1,2345"])
def test_not_an_amount(text):
    with pytest.raises(MissingField):
        parse_amount(text)


@pytest.mark.parametrize(
    ("text", "value", "time_known", "confidence"),
    [
        ("2026/12/01 12:30", at(2026, 12, 1, 12, 30), True, 1.0),
        ("2026-12-01", at(2026, 12, 1), False, 1.0),
        ("2026年12月1日 下午 2:05", at(2026, 12, 1, 14, 5), True, 1.0),
        ("115/12/01 上午12:10", at(2026, 12, 1, 0, 10), True, 1.0),
        ("民國115年12月01日 08時30分", at(2026, 12, 1, 8, 30), True, 1.0),
        ("2026/12/01 中午 12:10", at(2026, 12, 1, 12, 10), True, 1.0),
        ("2026/12/01 下午 11:10", at(2026, 12, 1, 23, 10), True, 1.0),
        ("12月01日", at(2026, 12, 1), False, 0.8),
        ("12/31 10:00", at(2025, 12, 31, 10, 0), True, 0.8),
        ("沒有日期", at(2026, 12, 5), False, 0.5),
    ],
)
def test_dates(text, value, time_known, confidence):
    when = parse_datetime_tw(text, SENT)
    assert (when.value, when.time_known, when.confidence) == (value, time_known, confidence)


@pytest.mark.parametrize("text", ["12/01", "", "2026/13/45"])
def test_no_date_at_all(text):
    with pytest.raises(MissingField, match="date"):
        parse_datetime_tw(text)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("範例咖啡店（台北範例店）", "範例咖啡店"),
        ("範例咖啡-範例分行", "範例咖啡"),
        ("範例咖啡 範例門市", "範例咖啡"),
        ("７－ＥＬＥＶＥＮ 範例門市", "7-eleven"),
        ("7-ELEVEN", "7-eleven"),
        ("Example  Store", "examplestore"),
        ("（範例店）", "(範例店)"),
        ("範例書店", "範例書店"),
    ],
)
def test_merchant_names(name, expected):
    assert normalize_merchant(name) == expected


def test_encodings_and_html():
    body = "交易時間：2026-12-06 19:45\n商家：範例小吃（虛構）\n金額：NT$90\n付款方式：虛構"
    head = "From: notice@fictional-pay.example\nSubject: =?utf-8?b?5Lqk5piT5a6M5oiQ6YCa55+l?=\n"
    import email
    from email.policy import default

    def message(content: str, data: bytes):
        return email.message_from_bytes(f"{head}Content-Type: {content}\n\n".encode() + data, policy=default)

    html = "<style>p{}</style><table><tr><td>" + body.replace("\n", "</td></tr><tr><td>") + "</td></tr></table>"
    for msg in (
        message("text/plain; charset=big5", body.encode("cp950")),
        message("text/plain; charset=utf-8", body.encode("cp950")),
        message("text/plain; charset=no-such", body.encode()),
        message("text/html; charset=utf-8", html.encode()),
    ):
        assert parse(msg).amount == 9000
        assert parse(msg).merchant_raw == "範例小吃（虛構）"
    with pytest.raises(DecodeError):
        extract_text(message("text/plain; charset=utf-8", b"\xff\xff\xff"))
    assert len(raw_hash(message("text/plain; charset=utf-8", b"\xff\xff\xff"))) == 64
    assert extract_text(message("application/pdf", b"x")) == ""
