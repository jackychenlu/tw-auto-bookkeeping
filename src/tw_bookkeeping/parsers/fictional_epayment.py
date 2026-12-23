"""Made-up example: the transaction notice of an e-payment service that does not exist."""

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


class FictionalEpayment:
    name = "fictional_epayment"
    sender_patterns = (r"@fictional-pay\.example\b",)
    subject_patterns = (r"交易完成通知",)
    body_patterns = (r"交易時間:", r"金額:", r"付款方式:")

    def parse(self, msg: EmailMessage) -> list[ParsedTransaction]:
        text = extract_text(msg)
        amount = first(r"金額:\s*([^\n]+)", text)
        if not amount:
            raise MissingField("amount")
        currency, cents = parse_money(amount)
        when = parse_datetime_tw(first(r"交易時間:\s*([^\n]+)", text) or "", message_date(msg))
        merchant = first(r"商家:\s*([^\n]+)", text)
        return [
            ParsedTransaction(
                occurred_at=when.value,
                time_known=when.time_known,
                amount=cents,
                currency=currency,
                merchant_raw=mask_sensitive(merchant or "（未標示商家）"),
                merchant_normalized=normalize_merchant(mask_sensitive(merchant or "（未標示商家）")),
                tx_type=TxType.PURCHASE,
                source_parser=self.name,
                source_kind="notice",
                raw_hash=raw_hash(msg),
                confidence=when.confidence if merchant else min(when.confidence, 0.5),
            )
        ]
