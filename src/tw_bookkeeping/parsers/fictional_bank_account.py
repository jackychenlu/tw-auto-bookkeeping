"""Made-up example: the account debit notice of a bank that does not exist. The balance is never read."""

import re
from email.message import EmailMessage

from ..masking import mask_sensitive
from ..models import ParsedTransaction, TxType
from .base import (
    MissingField,
    extract_text,
    first,
    message_date,
    normalize_merchant,
    parse_datetime_tw,
    parse_money,
    raw_hash,
)


class FictionalBankAccount:
    name = "fictional_bank_account"
    sender_patterns = (r"@fictional-bank\.example\b",)
    subject_patterns = (r"帳戶扣款通知",)
    body_patterns = (r"您的帳戶", r"扣款\s*(NT\$|新[臺台]幣)")

    def parse(self, msg: EmailMessage) -> list[ParsedTransaction]:
        text = extract_text(msg)
        event = re.search(r"於\s*(.*?)\s*扣款\s*([^\n。]*)", text)
        if not event:
            raise MissingField("amount")
        when = parse_datetime_tw(event[1], message_date(msg))
        currency, cents = parse_money(event[2])
        item = first(r"項目:\s*([^\n。]+)", text)
        return [
            ParsedTransaction(
                occurred_at=when.value,
                time_known=when.time_known,
                amount=cents,
                currency=currency,
                merchant_raw=mask_sensitive(item or "（未標示項目）"),
                merchant_normalized=normalize_merchant(mask_sensitive(item or "（未標示項目）")),
                account_last4=first(r"末四碼\s*(\d{4})", text),
                tx_type=TxType.PAYMENT,
                source_parser=self.name,
                source_kind="notice",
                raw_hash=raw_hash(msg),
                confidence=when.confidence if item else min(when.confidence, 0.5),
            )
        ]
