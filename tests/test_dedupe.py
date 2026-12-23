import pytest
from conftest import tx

from tw_bookkeeping.models import BookError, TxType


def active(store):
    return [t for t in store.all() if t.status == "active"]


def test_same_message_twice(store, add):
    p = tx()
    assert [add(p), add(p)] == ["added", "already_imported"]
    assert len(store.all()) == 1


def test_authorization_then_settlement(store, add):
    assert add(tx("2026-12-01 12:30")) == "added"
    assert add(tx("2026-12-03", source_kind="settlement")) == "merged"
    (main,) = active(store)
    assert f"{main.occurred_at:%m-%d}" == "12-03"


def test_settlement_imported_first(store, add):
    add(tx("2026-12-03", source_kind="settlement"))
    assert add(tx("2026-12-01 12:30")) == "merged"
    assert [f"{t.occurred_at:%m-%d}" for t in active(store)] == ["12-03"]


def test_different_cards(store, add):
    add(tx())
    assert add(tx(card_last4="1111")) == "added"


def test_purchase_and_refund(store, add):
    add(tx())
    assert add(tx("2026-12-01", -18500, source_kind="notice")) == "added"
    assert sum(t.amount_cents for t in active(store)) == 0


def test_the_same_breakfast_every_day(store, add):
    for day in ("01", "02"):
        assert add(tx(f"2026-12-{day} 08:00", 8500, "範例早餐店")) == "added"
    # each settlement finds a purchase of its own
    for day in ("03", "04"):
        assert add(tx(f"2026-12-{day}", 8500, "範例早餐店", source_kind="settlement")) == "merged"
    assert [f"{t.occurred_at:%d}" for t in active(store)] == ["03", "04"]


def test_two_coffees_on_one_day_are_not_swallowed(store, add):
    add(tx("2026-12-01 08:00"))
    assert add(tx("2026-12-01 15:00")) == "suspect"
    assert len(active(store)) == 2


def test_approval_codes(store, add):
    add(tx(code="000001"))
    assert add(tx(merchant="範例咖啡", code="000001")) == "merged"
    assert add(tx(code="000002")) == "added"
    assert add(tx(amount=100, code="000001")) == "added"
    assert add(tx("2026-12-20 12:30", code="000001")) == "added"


def test_refund_with_the_same_code(store, add):
    add(tx(code="000001"))
    assert add(tx(amount=-18500, code="000001")) == "added"


def test_notice_without_card_number(store, add):
    add(tx())
    assert add(tx(card_last4=None, source_kind="notice")) == "suspect"


@pytest.mark.parametrize(("day", "outcome"), [("04", "merged"), ("05", "suspect"), ("08", "suspect"), ("09", "added")])
def test_days_until_settlement(add, day, outcome):
    add(tx("2026-12-01 12:30"))
    assert add(tx(f"2026-12-{day}", source_kind="settlement")) == outcome


def test_settlement_before_the_purchase(add):
    add(tx("2026-12-03 12:30"))
    assert add(tx("2026-12-01", source_kind="settlement")) == "added"


def test_other_differences(add):
    add(tx())
    assert add(tx(merchant="範例書店")) == "added"
    assert add(tx(currency="USD")) == "added"
    assert add(tx(tx_type=TxType.PAYMENT)) == "added"


def test_user_joins_or_keeps_apart(store, add):
    add(tx("2026-12-01 08:00"))
    add(tx("2026-12-01 15:00"))
    ((pair, *_),) = store.suspects()
    store.decide_pair(pair, same=False)
    assert not store.suspects()
    assert len(active(store)) == 2 and all(t.user_locked for t in active(store))

    add(tx("2026-12-10 08:00"))
    add(tx("2026-12-10 15:00"))
    ((pair, a, b),) = store.suspects()
    store.decide_pair(pair, same=True)
    assert store.get(b.id).merged_into_id == a.id
    assert len(active(store)) == 3


def test_split(store, add):
    add(tx("2026-12-01 12:30"))
    add(tx("2026-12-03", source_kind="settlement"))
    (merged,) = [t for t in store.all() if t.status == "duplicate"]
    store.split(merged.id)
    assert len(active(store)) == 2
    with pytest.raises(BookError):
        store.split(merged.id)


def test_what_the_user_chose_survives_a_merge(store, add):
    add(tx("2026-12-01 12:30"))
    store.set_category(1, "人情/禮金")
    add(tx("2026-12-03", source_kind="settlement"))
    (main,) = active(store)
    assert (main.id, main.category, main.user_locked) == (2, "人情/禮金", True)


def test_third_notice_joins_the_group(store, add):
    add(tx("2026-12-01 12:30", source_kind="notice"))
    add(tx("2026-12-01 12:30"))
    add(tx("2026-12-02", source_kind="settlement"))
    assert {t.merged_into_id for t in store.all()} == {None, 3}
