import re

import pytest
from conftest import tx

from tw_bookkeeping import report, stats
from tw_bookkeeping.models import BookError, TxType


def render(store, month="2026-12", waiting=0):
    rows = store.month(month)
    earlier = store.month(stats.previous(month))
    before = stats.of(stats.previous(month), earlier) if earlier else None
    return report.render(stats.of(month, rows), before, rows, waiting)


def test_figures(store, add):
    add(tx())
    add(tx("2026-12-03", -8500))
    add(tx("2026-12-05", 100000, "範例書店"), "教育", "x")
    add(tx("2026-12-05", -5000000, "範例公司", tx_type=TxType.TRANSFER_IN), "收入", "x")
    add(tx("2026-12-10", 300000, "信用卡費", tx_type=TxType.PAYMENT), "帳務互轉", "x")
    add(tx("2026-12-11", 1000, "範例網站", currency="USD"), "購物", "x")
    add(tx("2026-12-12", 2000, "範例網站", currency="USD", amount_twd=64000), "購物", "x")
    m = stats.of("2026-12", store.month("2026-12"))
    assert (m.spent, m.income, m.net) == (174000, 5000000, 4826000)
    assert m.categories == [("教育", 100000), ("購物", 64000), ("餐飲", 10000)]
    assert (m.internal, m.foreign) == (300000, {"USD": 1000})
    assert sum(m.days) == m.spent and m.days[2] == -8500 and len(m.days) == 31
    assert m.merchants == [("範例書店", 100000, 1), ("範例網站", 64000, 1), ("範例咖啡店", 10000, 2)]


def test_purchase_and_full_refund(store, add):
    add(tx())
    add(tx("2026-12-01", -18500))
    assert stats.of("2026-12", store.month("2026-12")).spent == 0
    assert "這個月沒有支出" in render(store)


def test_loads_nothing(store, add):
    add(tx())
    page = render(store)
    assert not re.search(r"https?:|//|@import|url\(|<script|<img|<link|<iframe|\bsrc=", page)
    assert "default-src 'none'" in page


def test_names_are_escaped(store, add):
    add(tx(merchant='<script>alert("x")</script>&'), "<b>類</b>", "x")
    page = render(store)
    assert "<script" not in page and "<b>類" not in page
    assert "&lt;script&gt;" in page


def test_compared_with_last_month(store, add):
    add(tx("2026-11-05", 10000))
    add(tx("2026-11-06", 7000, "範例書店"), "教育", "x")
    add(tx())
    page = render(store, waiting=2)
    assert "+NT$85（+85%）" in page
    assert "-NT$70（-100%）" in page
    assert "有 2 筆待確認" in page
    assert "上個月沒有資料" in render(store, "2026-11")


def test_merged_notices_count_once(store, add):
    add(tx())
    add(tx("2026-12-02", source_kind="settlement"))
    assert stats.of("2026-12", store.month("2026-12")).spent == 18500
    assert "全部 1 筆" in render(store)


def test_months():
    assert stats.previous("2026-01") == "2025-12"
    assert stats.previous("2026-12") == "2026-11"
    for bad in ("2026-13", "2026-1", "12", "2026-12-01"):
        with pytest.raises(BookError):
            stats.check_month(bad)


@pytest.mark.parametrize("most", [1, 100, 400, 401, 18500, 123456789])
def test_grid_steps(most):
    step = report._step(most)
    assert step >= 100 and step * 4 >= most


def test_empty_month(store):
    assert "全部 0 筆" in render(store)
