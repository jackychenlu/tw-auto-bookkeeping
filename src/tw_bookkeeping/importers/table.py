"""The CSV and JSON files this program exports, and reading the CSV back."""

import csv
import io
import json
from collections.abc import Sequence
from pathlib import Path

from ..dedupe import PRIORITY, fingerprint
from ..models import BookError, ParsedTransaction, Transaction, TxType

COLUMNS = (
    "id", "occurred_at", "time_known", "amount", "currency", "amount_twd", "merchant_raw", "merchant_normalized",
    "card_last4", "account_last4", "tx_type", "category", "category_source", "status", "merged_into_id",
    "user_locked", "source_parser", "source_kind", "raw_hash", "raw_index",
)  # fmt: skip
TEXT = ("merchant_raw", "merchant_normalized", "category", "category_source")


def _decimal(cents: int | None) -> str | None:
    if cents is None:
        return None
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def _cents(text: str) -> int:
    whole, _, rest = text.lstrip("-").partition(".")
    if not whole.isdecimal() or (rest and not rest.isdecimal()) or len(rest) > 2:
        raise ValueError(f"金額不正確：{text}")
    return (-1 if text.startswith("-") else 1) * (int(whole) * 100 + int(rest.ljust(2, "0")))


def _row(t: Transaction) -> dict[str, object]:
    values: dict[str, object] = {name: getattr(t, name, None) for name in COLUMNS}
    return values | {
        "occurred_at": t.occurred_at.isoformat(timespec="seconds"),
        "amount": _decimal(t.amount_cents),
        "amount_twd": _decimal(t.amount_twd_cents),
        "tx_type": t.tx_type.value,
    }


def to_json(rows: Sequence[Transaction]) -> str:
    return json.dumps([_row(t) for t in rows], ensure_ascii=False, indent=2) + "\n"


def to_csv(rows: Sequence[Transaction]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    writer.writeheader()
    for t in rows:
        row = _row(t)
        for name in TEXT:
            # a cell that starts like this is run as a formula by a spreadsheet
            if str(row[name]).startswith(("=", "+", "-", "@", "'", "\t")):
                row[name] = f"'{row[name]}"
        writer.writerow({k: int(v) if isinstance(v, bool) else v for k, v in row.items()})
    return out.getvalue()


def from_csv(path: Path) -> list[dict[str, object]]:
    """The rows of an exported file, checked like a parser's output."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise BookError(f"{path} 不是 tw-book export 匯出的 CSV")
        rows = []
        for raw in reader:
            try:
                rows.append(_read_row(raw))
            except (ValueError, TypeError, AttributeError, KeyError) as e:
                raise BookError(f"{path} 第 {reader.line_num} 行不正確：{e}") from e
    return rows


def _read_row(raw: dict[str, str]) -> dict[str, object]:
    for name in TEXT:
        raw[name] = raw[name].removeprefix("'")
    p = ParsedTransaction.model_validate(
        {
            "occurred_at": raw["occurred_at"],
            "time_known": raw["time_known"],
            "amount": _cents(raw["amount"]),
            "currency": raw["currency"],
            "amount_twd": _cents(raw["amount_twd"]) if raw["amount_twd"] else None,
            "merchant_raw": raw["merchant_raw"],
            "merchant_normalized": raw["merchant_normalized"],
            "card_last4": raw["card_last4"] or None,
            "account_last4": raw["account_last4"] or None,
            "tx_type": TxType(raw["tx_type"]),
            "source_parser": raw["source_parser"],
            "source_kind": raw["source_kind"],
            "raw_hash": raw["raw_hash"],
            "confidence": 1.0,
        }
    )
    if raw["status"] not in ("active", "duplicate", "pending_review") or p.source_kind not in PRIORITY:
        raise ValueError(f"status {raw['status']}")
    parent = int(raw["merged_into_id"]) if raw["merged_into_id"] else None
    if (raw["status"] == "duplicate") != (parent is not None):
        raise ValueError("status 和 merged_into_id 不一致")
    return {
        "id": int(raw["id"]),
        "occurred_at": p.occurred_at.isoformat(timespec="seconds"),
        "time_known": p.time_known,
        "amount_cents": p.amount,
        "currency": p.currency,
        "amount_twd_cents": p.amount_twd,
        "merchant_raw": p.merchant_raw,
        "merchant_normalized": p.merchant_normalized,
        "card_last4": p.card_last4,
        "account_last4": p.account_last4,
        "tx_type": p.tx_type.value,
        "category": raw["category"],
        "category_source": raw["category_source"],
        "fingerprint": fingerprint(p.occurred_at, p.amount, p.merchant_normalized, p.last4),
        "source_parser": p.source_parser,
        "source_kind": p.source_kind,
        "raw_hash": p.raw_hash,
        "raw_index": int(raw["raw_index"]),
        "status": raw["status"],
        "merged_into_id": parent,
        "user_locked": bool(int(raw["user_locked"])),
    }
