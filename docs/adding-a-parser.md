# 新增一種通知格式

一種格式是一個 parser、至少兩封虛構範例信，加上測試。不需要改其他程式。

## 1. 先把通知虛構化

**真實的通知不能進 repo，也不要貼到 issue 或 PR。** 保留版面和用字，把內容全部換掉：

- [ ] 銀行或服務名稱 → `虛構銀行`、`虛構支付`
- [ ] 寄件網域 → `.example` 結尾，例如 `notify@fictional-bank.example`
- [ ] 姓名與稱呼 → 刪掉，或寫「親愛的卡友」
- [ ] 卡號、帳號末四碼 → `0000`
- [ ] 授權碼、訂單編號、交易序號 → `000000`
- [ ] 商家、分店、地點 → `範例…`
- [ ] 日期、時間、金額 → 自己編的數字
- [ ] 餘額、額度、點數 → 自己編的數字
- [ ] 連結 → 刪掉，或用 `.example` 網域；真實連結常帶有識別碼
- [ ] 郵件標頭只留 `From`、`To`、`Subject`、`Date`、`Content-Type`、`Content-Transfer-Encoding`，其他全部刪掉
- [ ] 圖片與附件 → 刪掉
- [ ] 內文有「虛構」兩個字

存成 `tests/fixtures/fictional_<名稱>.eml`。測試會檢查檔名、「虛構」字樣和網域。

真正的寄件網域寫在 parser 的 `sender_patterns`，那是公開資訊，沒有問題。

## 2. 寫 parser

複製 `src/tw_bookkeeping/parsers/fictional_bank_card.py` 改成你的格式，再到 `parsers/__init__.py` 的 `PARSERS` 加上它。

- `sender_patterns`、`subject_patterns`：任一個符合就算，兩邊都要有符合的。寄件者用小寫比對。
- `body_patterns`：給貼上的文字用，**全部**都要符合。
- `parse` 回傳交易的 list；帳單可以有很多筆。

`extract_text` 會先把全形數字、英文字母和冒號轉成半形，所以樣式裡的冒號寫 `:`。

`parsers/base.py` 有現成的工具：

| 函式 | 用途 |
|---|---|
| `extract_text(msg)` | 取出內文，處理 HTML 和 Big5 |
| `parse_money(text)` | 第一個金額，回傳幣別和「分」 |
| `parse_datetime_tw(text, message_date(msg))` | 日期時間；沒寫年份會用信件日期補，信心較低 |
| `normalize_merchant(name)` | 去掉分店、空白、大小寫的差異 |
| `first(pattern, text)` | 第一個符合的群組 |

要遵守的規則：

- 金額是整數的「分」，不能用 `float`。退款和入帳是負數。
- 商家名稱先經過 `mask_sensitive`。
- 不讀餘額、姓名、完整卡號。授權碼只能用 `hash_code`。
- 找不到金額或日期就 `raise MissingField("amount")`，不要猜。
- 沒有把握時 `confidence` 給 0.6 以下，讓使用者確認。

`source_kind` 影響重複通知的合併：

| 值 | 意思 |
|---|---|
| `authorization` | 刷卡當下的通知 |
| `settlement` | 請款、入帳通知 |
| `statement` | 帳單裡的明細 |
| `notice` | 其他，例如扣款、電子支付、退款 |

## 3. 測試

在 `tests/test_parsers.py` 的 `EXPECTED` 加上你的範例和每個欄位的期望值。至少兩封：一封正常，一封特殊情況（千分位、沒有時間、外幣……）。

```bash
uv run ruff check . && uv run mypy && uv run pytest
```

## 4. 用真實通知試一次

在自己的電腦上用另一個資料夾試，試完刪掉：

```bash
uv run tw-book init --data-dir /tmp/try
uv run tw-book import 真實通知.eml --data-dir /tmp/try
uv run tw-book list --data-dir /tmp/try
uv run tw-book purge --all --data-dir /tmp/try
```

`.gitignore` 會擋下 `.eml`、`.mbox` 和 `.csv`，但送出 PR 前還是請再看一次 `git status`。
