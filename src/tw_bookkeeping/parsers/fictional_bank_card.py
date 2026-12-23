"""Made-up example: the card notices of a bank that does not exist. Purchases, settlements and refunds."""

import re
from email.message import EmailMessage

from ..masking import mask_sensitive
from ..models import ParsedTransaction, SourceKind, TxType
from .base import (
    MissingField,
    extract_text,
    first,
    hash_code,
    message_date,
    normalize_merchant,
    parse_datetime_tw,
    parse_money,
    raw_hash,
)


class FictionalBankCard:
    name = "fictional_bank_card"
    sender_patterns = (r"@fictional-bank\.example\b",)
    subject_patterns = (r"信用卡(消費|請款|退款)通知",)
    body_patterns = (r"您的信用卡", r"(消費|請款|退款)\s*(NT\$|新[臺台]幣|[A-Z]{3})")

    def parse(self, msg: EmailMessage) -> list[ParsedTransaction]:
        text = extract_text(msg)
        event = re.search(r"於\s*(.*?)\s*(消費|請款|退款)\s*([^\n。]*)", text)
        if not event:
            raise MissingField("amount")
        when = parse_datetime_tw(event[1], message_date(msg))
        currency, cents = parse_money(event[3])
        converted = first(r"約((?:NT\$|新[臺台]幣)\s*[\d,.]+)", event[3])
        merchant = first(r"商家:\s*([^\n。]+)", text)
        code = first(r"授權碼:\s*(\w+)", text)
        refund = event[2] == "退款"
        sign = -1 if refund else 1
        kind: SourceKind = {"消費": "authorization", "請款": "settlement", "退款": "notice"}[event[2]]  # type: ignore[assignment]
        return [
            ParsedTransaction(
                occurred_at=when.value,
                time_known=when.time_known,
                amount=sign * cents,
                currency=currency,
                amount_twd=sign * parse_money(converted)[1] if converted else None,
                merchant_raw=mask_sensitive(merchant or "（未標示商家）"),
                merchant_normalized=normalize_merchant(mask_sensitive(merchant or "（未標示商家）")),
                card_last4=first(r"末四碼\s*(\d{4})", text),
                tx_type=TxType.REFUND if refund else TxType.PURCHASE,
                auth_code_hash=hash_code(code) if code else None,
                source_parser=self.name,
                source_kind=kind,
                raw_hash=raw_hash(msg),
                confidence=when.confidence if merchant else min(when.confidence, 0.5),
            )
        ]
