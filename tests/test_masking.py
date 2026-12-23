import pytest

from tw_bookkeeping.masking import SNIPPET_LENGTH, mask_sensitive, snippet


@pytest.mark.parametrize(
    ("text", "secret", "kept"),
    [
        ("卡號 4000123456780000", "400012345678", "****0000"),
        ("卡號 4000-1234-5678-0000。", "1234-5678", "****0000"),
        ("卡號 4000 1234 5678 0000", "1234 5678", "****0000"),
        ("卡號 ４０００１２３４５６７８００００", "４０００", "****0000"),
        ("卡號 4000-12**-****-0000", "4000", "****0000"),
        ("帳號 012-345-6789012", "345", "****9012"),
        ("手機 0912345678", "5678", "****"),
        ("手機 0912-345-678", "345", "****"),
        ("身分證 A123456789", "A123456789", "****"),
        ("居留證 a800000014", "a800000014", "****"),
        ("授權碼：ab1234", "ab1234", "授權碼:***"),
        ("驗證碼為 123456", "123456", "***"),
        ("扣款後餘額：新台幣 98,765 元", "98,765", "***"),
        ("可用額度 NT$120,000", "120,000", "***"),
        ("親愛的王範例您好：", "王範例", "親愛的***"),
        ("王範例 先生您好", "王範例", "先生"),
        ("戶名：王範例，", "王範例", "戶名:***"),
        ("寄到 reader@example.com", "reader", "[電子郵件]"),
        ("查詢 https://x.example/o?token=abc。", "token", "[連結]"),
        ("地址：範例市範例路 1 號", "範例路", "***"),
    ],
)
def test_hides(text, secret, kept):
    masked = mask_sensitive(text)
    assert secret not in masked
    assert kept in masked


@pytest.mark.parametrize(
    "text",
    [
        "於 2026/12/01 12:30 消費 NT$1,234,567",
        "交易時間 2026-12-06 19:45:01",
        "115/12/01 08:00",
        "末四碼 0000",
        "訂單 12345678",
        "****-****-****-****",
    ],
)
def test_leaves_dates_and_amounts(text):
    assert mask_sensitive(text) == text


def test_masks_before_cutting():
    text = "字" * (SNIPPET_LENGTH - 6) + " 4000123456780000"
    assert "4000" not in snippet(text)
    assert len(snippet(text)) <= SNIPPET_LENGTH


def test_twice_is_the_same():
    once = mask_sensitive("親愛的王範例您好：授權碼：000000，卡號 4000123456780000，餘額 NT$1,000")
    assert mask_sensitive(once) == once
