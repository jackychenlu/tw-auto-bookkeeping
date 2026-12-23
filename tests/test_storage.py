import os
import sqlite3

import pytest
from conftest import fixture, tx

from tw_bookkeeping.importers.table import COLUMNS, from_csv, to_csv, to_json
from tw_bookkeeping.models import BookError, ParsedTransaction, TxType, money
from tw_bookkeeping.storage import Store


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_only_the_owner_can_read(store):
    assert store.path.stat().st_mode & 0o777 == 0o600


def test_create_never_replaces(store):
    with pytest.raises(FileExistsError):
        Store.create(store.path)


def test_missing_broken_and_newer_books(tmp_path, store):
    with pytest.raises(BookError, match="tw-book init"):
        Store(tmp_path / "none.db")
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not a database, long enough to be read as one" * 50)
    with pytest.raises(BookError, match="備份") as e:
        Store(broken)
    assert e.value.code == 1 and broken.stat().st_size > 0
    store.db.execute("PRAGMA user_version = 99")
    with pytest.raises(BookError, match="99"):
        Store(store.path)


def test_a_failed_import_leaves_nothing(store, add):
    with pytest.raises(RuntimeError), store.transaction():
        add(tx())
        raise RuntimeError
    assert store.all() == []


def test_low_confidence_waits(store, add):
    assert add(tx(confidence=0.5)) == "pending"
    assert store.month("2026-12") == []
    (t,) = store.waiting()
    store.confirm(t.id)
    assert len(store.month("2026-12")) == 1
    with pytest.raises(BookError):
        store.discard(t.id)


def test_discarded_stays_away(store, load):
    msg = fixture("epayment_no_date")
    load(msg)
    store.discard(store.waiting()[0].id)
    assert load(msg).already_imported == 1
    assert store.all() == [] and store.pending() == []


def test_a_sure_notice_confirms_a_waiting_one(store, add):
    add(tx(confidence=0.5, source_kind="notice"))
    assert add(tx()) == "merged"
    assert len(store.month("2026-12")) == 1


def test_remembering_a_shop(store, add):
    add(tx(), "其他", "default")
    add(tx("2026-12-02 09:00"), "其他", "default")
    store.set_category(1, "娛樂")
    assert store.add_merchant_rule("範例咖啡店", "購物", "user_manual") == 1
    assert [t.category for t in store.all()] == ["娛樂", "購物"]
    store.add_merchant_rule("範例咖啡店", "餐飲", "user_manual")
    assert store.merchant_rules() == [("範例咖啡店", "餐飲")]
    with pytest.raises(BookError):
        store.set_category(99, "餐飲")


def test_foreign_amount_is_filled_in(store, add):
    add(tx(amount=1000, currency="USD"))
    add(tx("2026-12-02", amount=1000, currency="USD", amount_twd=32400, source_kind="settlement"))
    assert [t.twd for t in store.month("2026-12")] == [32400]


def test_model_rules():
    with pytest.raises(ValueError):
        tx(amount=-1, tx_type=TxType.PURCHASE)
    with pytest.raises(ValueError):
        tx(amount=1, tx_type=TxType.REFUND)
    with pytest.raises(ValueError):
        tx(amount=1.5)
    with pytest.raises(ValueError):
        tx(card_last4="4000123456780000")
    assert ParsedTransaction.model_validate(tx().model_dump()).amount == 18500


def test_money():
    assert [money(c) for c in (18500, -123450, 5, 0)] == ["NT$185", "-NT$1,234.50", "NT$0.05", "NT$0"]
    assert money(101250, "USD") == "USD 1,012.50"


# --- moving a book --------------------------------------------------------------------------------------------------


def test_csv_there_and_back(tmp_path, store, load):
    load(*(fixture(n) for n in ("card_purchase", "card_settlement", "card_refund", "card_foreign_no_year")))
    load(fixture("epayment"), fixture("epayment_no_date"), fixture("account_debit"))
    store.set_category(1, "娛樂")
    path = tmp_path / "book.csv"
    path.write_text("\ufeff" + to_csv(store.all()), encoding="utf-8")

    other = Store.create(tmp_path / "other.db")
    count = len(store.all())
    assert other.restore(from_csv(path)) == (count, 0)
    assert other.restore(from_csv(path)) == (0, count)
    same = COLUMNS[1:3] + ("amount_cents", "category", "status", "user_locked", "fingerprint")
    assert [[getattr(t, k, None) for k in same] for t in other.all()] == [
        [getattr(t, k, None) for k in same] for t in store.all()
    ]
    parents = [[t.id for t in s.all() if t.status == "duplicate" and t.merged_into_id] for s in (store, other)]
    assert len(parents[0]) == len(parents[1]) == 1
    other.close()


def test_spreadsheet_formulas(tmp_path, store, add):
    add(tx(merchant='=HYPERLINK("x")'))
    text = to_csv(store.all())
    assert "'=HYPERLINK" in text
    path = tmp_path / "book.csv"
    path.write_text(text, encoding="utf-8")
    assert from_csv(path)[0]["merchant_raw"] == '=HYPERLINK("x")'
    assert '"amount": "185.00"' in to_json(store.all())


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("185.00", "185.5.0"),
        ("185.00", "1e5"),
        ("active", "whatever"),
        ("active", "duplicate"),
        ("purchase", "refund"),
        ("id,occurred_at", "no,occurred_at"),
    ],
)
def test_damaged_csv(tmp_path, store, add, old, new):
    add(tx())
    path = tmp_path / "book.csv"
    path.write_text(to_csv(store.all()).replace(old, new, 1), encoding="utf-8")
    with pytest.raises(BookError):
        from_csv(path)


def test_incomplete_csv(tmp_path, store, add):
    add(tx())
    add(tx("2026-12-02", source_kind="settlement"))
    rows = to_csv(store.all()).splitlines(keepends=True)
    path = tmp_path / "book.csv"
    path.write_text(rows[0] + rows[1], encoding="utf-8")
    other = Store.create(tmp_path / "other.db")
    with pytest.raises(BookError, match="不完整"), other.transaction():
        other.restore(from_csv(path))
    assert other.all() == []
    other.close()


# --- privacy --------------------------------------------------------------------------------------------------------


def test_nothing_private_reaches_the_disk(store, load):
    from tw_bookkeeping.config import General

    names = ("card_purchase", "account_debit", "account_debit_no_amount", "epayment", "unknown")
    load(*(fixture(n) for n in names), settings=General(store_masked_raw=True))
    data = b"".join(p.read_bytes() for p in store.path.parent.iterdir())
    for secret in (
        "4000-1234", "1234-5678", "A123456789", "98,765", "54,321", "王範例", "0912345678", "token=abc", "000000。",
    ):  # fmt: skip
        assert secret.encode() not in data, secret
    from tw_bookkeeping.parsers.base import hash_code

    # the plain hash of a six-digit code can be reversed by trying them all
    assert hash_code("000000").encode() not in data


def test_masked_text_is_kept_only_on_request(store, load):
    load(fixture("card_purchase"))
    assert store.all()[0].masked_snippet is None


def test_answered_snippets_are_gone(store, load):
    load(fixture("unknown"))
    (item,) = store.pending()
    store.resolve_pending(item.id)
    assert "虛構商店購物".encode() not in store.path.read_bytes()
    assert load(fixture("unknown")).already_imported == 1


def test_no_float_columns(store, load):
    load(fixture("card_refund_decimal"))
    db = sqlite3.connect(store.path)
    assert db.execute("SELECT typeof(amount_cents) FROM transactions").fetchone() == ("integer",)
    db.close()
