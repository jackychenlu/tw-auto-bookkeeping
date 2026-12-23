# tw-auto-bookkeeping — 實作規格（SPEC）

本文件是給實作者（本地 Claude）的完整規格。照此實作即可，不需要再猜產品決策；若規格與現實衝突，先在 issue 記錄衝突點再改規格，不要默默偏離隱私相關條款（§9 為硬性要求）。


## 0. 實作時的修正

和下面原規格不同的地方，以這一節為準。隱私要求（§9）沒有放寬，只有加嚴。

**隱私**

- 授權碼只有六位數，單純的 SHA-256 可以全部試一遍還原。寫入資料庫前再用每本帳本自己的隨機金鑰做 HMAC。
- 本地 LLM：Ollama 可以把請求轉到它的雲端執行，所以除了限制本機位址，也拒絕會在雲端執行的模型；連線不使用 proxy 設定，也不跟隨轉址。
- `.mbox` 和 IMAP 裡主旨不含 `subject_keywords` 的信直接略過，不進待確認，否則私人信件的片段會留在帳本裡。這個設定移到 `[general]`，兩邊共用。
- 待確認片段在處理完時刪除；`.db` 開啟 `secure_delete`。
- 遮罩另外涵蓋電話、電子郵件、連結、地址、居留證號、信用額度。

**去重**

- 授權碼相同時，還要金額、交易種類相同且日期相差 7 天內，才視為同一筆。授權碼只有六位數，會重複。
- 兩封同類通知的日期、金額、商家、卡號都相同，但**時間不同或授權碼不同**，不自動合併。原規則會把同一天買的兩杯咖啡吞成一筆。時間不同的會列為可能重複。
- 一筆授權只配一筆請款，請款不能早於授權。
- 4–7 天的提示只用在「一封授權、一封請款」，否則每週固定消費都會一直被問。
- 同一天的兩封通知，其中一封沒寫卡號（例如電子支付），列為可能重複。
- 「是兩筆」的決定記在 `suspected_pairs`，不用 `user_locked` 判斷；改過分類的交易仍然要能和之後的請款合併。
- 新增 `tw-book list` 和 `tw-book split`，自動合併錯了可以拆開。

**帳務**

- 新增類別「帳務互轉」：繳信用卡費不計入支出，否則每筆刷卡會算兩次。
- 外幣交易沒有台幣金額時不計入總額，另外列出。
- 解析信心低於 0.6 的交易狀態是 `pending_review`，使用者確認後才計入；`pending_reviews` 只放完全沒有解析出交易的信。

**介面與其他**

- 分類關鍵字：如果命中的關鍵字只是另一個命中關鍵字的一部分就不算，所以 `ubereats` 不會被 `uber` 搶走。
- 月報的圓餅圖改成排序長條加佔比：類別有十幾個，圓餅圖分不清顏色，也畫不出退款後的負數。
- parser 用 `MissingField` 例外回報缺少的欄位，由匯入流程接住；`can_parse` 是共用函式，parser 只宣告寄件者、主旨、內文的樣式。
- `raw_hash` 由日期、主旨和內文算出，同一封信從檔案或信箱匯入都認得。
- IMAP 先抓主旨再在本機比對，不用伺服器的中文搜尋（支援程度不一）。指令是 `tw-book imap`。
- 時區固定 UTC+8，沒有設定項。
- 新增 `tw-book backup` 和 `tw-book restore`。備份用 SQLite 的線上備份，寫完檢查完整性，權限 0600，預設放在資料目錄的 `backups/`。還原前先檢查備份的完整性、資料表和版本，再把現在的帳本存成一份備份；檢查沒過就什麼都不動。
- 只有使用者執行 `backup` 或 `restore` 才會產生備份。`purge --all` 連 `backups/` 裡的備份一起刪除，並提醒使用者自行處理存到別處的備份，所以 §9 第 7 點仍然成立。
- IMAP 密碼可以改放環境變數，`app_password_env` 填變數名稱。和 `app_password` 只能填一個。
- `tw-book import` 可以還原自己匯出的 CSV。待確認的通知不是交易，不會匯出。
- 新增格式 E（信用卡請款通知），用來測試授權和請款的合併：

```text
From: notify@fictional-bank.example
Subject: 【虛構銀行】信用卡請款通知

您的信用卡（末四碼 0000）於 2026/12/03 請款 NT$185，
商家：範例咖啡店（台北範例店）。
本信件為虛構範例，請勿回覆。
```

## 1. 目標與非目標

目標

1. 解析台灣常見的銀行／信用卡消費通知信（先以虛構範例信件定義 parser 介面，真實格式由使用者／貢獻者以虛構化範例逐步加入）。
2. 自動分類：規則分類為主，可選本地 LLM 分類為輔。
3. 去重：同筆消費的多封通知合併為一筆帳。
4. 月報：單一離線 HTML 檔，含類別佔比、每日支出、商家 Top 10、月比。
5. 隱私：本地 SQLite、無遙測、原文不外送、敏感欄位遮罩、匯出／刪除完整。

非目標（v1 不做）

- 銀行 API 串接、網路銀行爬蟲、自動登入任何網站。
- 雲端同步、帳號系統、多人帳本、手機 App。
- 投資、報稅、發票兌獎功能。
- 呼叫任何雲端 LLM／分析 API（硬性禁止，見 §9）。

## 2. 技術棧建議

| 項目 | 選擇 | 理由 |
|---|---|---|
| 語言 | Python 3.12+ | 信件解析（email 標準函式庫）、文字處理成熟；目標使用者多半有 Python |
| 套件管理 | uv（開發）＋ pyproject.toml | 鎖定依賴、可重現；發布到 PyPI 後支援 pipx install |
| CLI | Typer | 型別提示產生 CLI，子指令結構清楚 |
| 資料模型 | Pydantic v2 | parser 輸出驗證、設定檔驗證 |
| 資料庫 | SQLite（標準函式庫 sqlite3） | 單檔、零伺服器、使用者可自行備份／刪除 |
| 信件解析 | 標準函式庫 email + mailbox | .eml／.mbox 不需第三方依賴 |
| 圖表 | 自行產生 inline SVG（不引入圖表函式庫） | 月報單檔離線、無 CDN、無外部請求 |
| 本地 LLM（可選） | Ollama 本機 HTTP API（http://127.0.0.1:11434） | 使用者自備；未安裝時功能自動停用，不報錯中斷 |
| 測試 | pytest + pytest-cov | fixture 驅動的 parser 測試 |
| Lint／格式 | ruff（lint + format） | 單一工具、速度快 |
| 型別檢查 | mypy（strict 於核心模組） | parser 介面靠型別約束 |

依賴原則：runtime 依賴越少越好（目標：typer、pydantic 兩者；其餘標準函式庫）。新增 runtime 依賴需在 PR 說明理由。

## 3. 目錄結構

```text
tw-auto-bookkeeping/
├── README.md
├── SPEC.md
├── LICENSE
├── .gitignore
├── pyproject.toml
├── src/
│   └── tw_bookkeeping/
│       ├── __init__.py
│       ├── cli.py                  # Typer 入口：init/import/paste/summary/review/report/export/purge
│       ├── config.py               # 設定載入（TOML）、預設值、權限檢查
│       ├── models.py               # Pydantic 模型：ParsedTransaction, Transaction, Category...
│       ├── masking.py              # 敏感欄位遮罩（卡號/帳號/姓名/授權碼）
│       ├── storage.py              # SQLite 存取層（唯一碰 DB 的模組）
│       ├── dedupe.py               # 指紋計算與合併邏輯（§7）
│       ├── classify/
│       │   ├── __init__.py
│       │   ├── rules.py            # 規則分類引擎
│       │   ├── default_rules.py    # 預設類別與關鍵字（§6）
│       │   └── llm_local.py        # 可選本地 LLM 分類（Ollama，預設關閉）
│       ├── parsers/
│       │   ├── __init__.py         # parser 註冊表（registry）
│       │   ├── base.py             # Parser 介面（Protocol）與共用工具
│       │   ├── fictional_bank_card.py      # 虛構範例：信用卡消費通知
│       │   ├── fictional_bank_account.py   # 虛構範例：帳戶扣款通知
│       │   └── fictional_epayment.py       # 虛構範例：電子支付通知
│       ├── importers/
│       │   ├── __init__.py
│       │   ├── eml.py              # .eml 單封
│       │   ├── mbox.py             # .mbox 整批
│       │   ├── paste.py            # 貼上文字
│       │   └── imap.py             # 可選 IMAP（預設關閉，§10）
│       └── report.py               # 月報 HTML + inline SVG 圖表
├── tests/
│   ├── fixtures/                   # 全部虛構範例信件（.eml），檔名標明 fictional_
│   │   ├── fictional_card_purchase.eml
│   │   ├── fictional_card_refund.eml
│   │   ├── fictional_account_debit.eml
│   │   └── fictional_epayment.eml
│   ├── test_parsers.py
│   ├── test_classify_rules.py
│   ├── test_dedupe.py
│   ├── test_masking.py
│   ├── test_storage.py
│   ├── test_importers.py
│   └── test_report.py
└── docs/
    └── adding-a-parser.md          # 貢獻新格式指南（含虛構化檢查清單）
```

使用者資料目錄（不在 repo 內）：

```text
~/.tw-auto-bookkeeping/
├── config.toml          # 權限 0600；含 IMAP 設定（若啟用，含 app password）
├── bookkeeping.db       # 權限 0600；SQLite
└── rules.toml           # 使用者自訂分類規則（覆寫預設）
```

## 4. 資料模型

### 4.1 核心模型（Pydantic）

```python
from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field


class TxType(str, Enum):
    PURCHASE = "purchase"  # 消費
    REFUND = "refund"  # 退款（金額存負數）
    PAYMENT = "payment"  # 繳費（水電/電信/卡費）
    TRANSFER_OUT = "transfer_out"
    TRANSFER_IN = "transfer_in"  # 入帳/薪資
    FEE = "fee"  # 手續費/利息
    OTHER = "other"


class ParsedTransaction(BaseModel):
    """Parser 的輸出。尚未去重、尚未分類。"""

    occurred_at: datetime  # 交易時間（Asia/Taipei，存 ISO 8601 含時區）
    amount: int  # 以「分」為單位的整數，避免浮點；NT$185 -> 18500；退款為負
    currency: str = "TWD"  # ISO 4217
    merchant_raw: str  # 原始商家字串（已遮罩敏感欄位）
    merchant_normalized: str  # 正規化後（去分店後綴/全半形/空白），供分類與去重
    card_last4: str | None = None  # 只存末四碼；格式 ^\d{4}$
    account_last4: str | None = None
    tx_type: TxType
    auth_code_hash: str | None = None  # 授權碼只存 SHA-256 雜湊，供去重比對
    source_parser: str  # parser 名稱，如 "fictional_bank_card"
    source_kind: str  # "authorization" | "settlement" | "statement" | "notice"
    raw_hash: str  # 原文 SHA-256（不存原文，見 §9）
    confidence: float = Field(ge=0.0, le=1.0)  # parser 自評信心；<0.6 進待確認佇列
```

金額一律整數分（cents），顯示時才格式化為 NT$1,234。外幣交易：存原幣金額與幣別，若信件有台幣換算金額另存 amount_twd_cents（可空），月報以台幣金額優先、缺值時標示原幣。

### 4.2 SQLite 資料表

```sql
CREATE TABLE transactions (
    id INTEGER PRIMARY KEY,
    occurred_at TEXT NOT NULL,          -- ISO 8601
    amount_cents INTEGER NOT NULL,      -- 退款/入帳正負號依 tx_type 慣例：支出正、退款負、入帳負（見下）
    currency TEXT NOT NULL DEFAULT 'TWD',
    amount_twd_cents INTEGER,
    merchant_raw TEXT NOT NULL,
    merchant_normalized TEXT NOT NULL,
    card_last4 TEXT,
    account_last4 TEXT,
    tx_type TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '其他',
    category_source TEXT NOT NULL,      -- 'rule:<rule_id>' | 'llm_local' | 'manual' | 'default'
    fingerprint TEXT NOT NULL,          -- §7 指紋
    auth_code_hash TEXT,
    source_parser TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',  -- 'active' | 'duplicate' | 'pending_review'
    merged_into_id INTEGER REFERENCES transactions(id),
    user_locked INTEGER NOT NULL DEFAULT 0, -- 使用者手動合併/拆分/改分類後鎖定，自動邏輯不得覆寫
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_tx_occurred ON transactions(occurred_at);
CREATE INDEX idx_tx_fingerprint ON transactions(fingerprint);
CREATE INDEX idx_tx_status ON transactions(status);
```

```sql
CREATE TABLE import_batches (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,               -- 'eml' | 'mbox' | 'paste' | 'imap'
    imported_at TEXT NOT NULL,
    total_messages INTEGER NOT NULL,
    parsed_ok INTEGER NOT NULL,
    duplicates_merged INTEGER NOT NULL,
    pending_review INTEGER NOT NULL
);
```

```sql
CREATE TABLE pending_reviews (
    id INTEGER PRIMARY KEY,
    masked_snippet TEXT NOT NULL,       -- 遮罩後片段（上限 500 字），不存原文
    raw_hash TEXT NOT NULL,
    reason TEXT NOT NULL,               -- 'no_parser' | 'low_confidence' | 'missing_field:amount' ...
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
```

```sql
CREATE TABLE merchant_rules (
    id INTEGER PRIMARY KEY,
    merchant_pattern TEXT NOT NULL,     -- 正規化商家子字串
    category TEXT NOT NULL,
    origin TEXT NOT NULL,               -- 'user_manual' | 'user_config'
    created_at TEXT NOT NULL
);
```

正負號慣例：支出類（purchase/payment/transfer_out/fee）amount_cents > 0；退款（refund）與入帳（transfer_in）amount_cents < 0。月報「總支出」= 支出類加總 + 退款（負值沖銷），入帳不計入支出、另列收入。

### 4.3 設定檔（config.toml）

```toml
[general]
timezone = "Asia/Taipei"
store_masked_raw = false        # 是否保存遮罩後原文片段，預設 false

[classify]
llm_local_enabled = false       # 本地 LLM 分類，預設關閉
llm_local_endpoint = "http://127.0.0.1:11434"   # 只允許 loopback，見 §9
llm_local_model = ""            # 使用者自備模型名

[imap]
enabled = false                 # 預設關閉，啟用流程見 §10
host = ""
username = ""
app_password = ""               # 使用者自備 app password；檔案權限必須 0600
subject_keywords = ["消費通知", "交易通知", "扣款通知"]
```

## 5. Parser 介面與虛構範例信件

### 5.1 介面定義

每個 parser 是一個模組，實作以下 Protocol，註冊到 parsers/__init__.py 的 registry。新增格式 = 新增一個模組 + fixture + 測試，不修改核心。

```python
from typing import Protocol
from email.message import EmailMessage


class NotificationParser(Protocol):
    name: str  # 唯一識別，如 "fictional_bank_card"
    sender_patterns: list[str]  # 寄件者比對（子字串或 regex）
    subject_patterns: list[str]  # 主旨比對

    def can_parse(self, msg: EmailMessage) -> bool:
        """快速判斷：寄件者/主旨是否符合。不得在此讀取敏感欄位做紀錄。"""
        ...

    def parse(self, msg: EmailMessage) -> list[ParsedTransaction]:
        """解析一封信，可回傳多筆（帳單彙總信）。解析不出來回傳空 list，
        並由呼叫端把信件送進待確認佇列；禁止在此拋未捕捉例外（見 §8）。"""
```

        ...

貼上文字輸入：把純文字包裝成最小 EmailMessage（無寄件者／主旨），parser 需能只靠內文關鍵字判斷；can_parse 對貼上文字改用內文特徵比對。

共用工具（parsers/base.py）：

- extract_text(msg) -> str：取 text/plain，無則把 HTML 去標籤；處理 Big5／UTF-8／quoted-printable 編碼。
- parse_amount(text) -> int：NT$1,234、新台幣 1,234 元、1,234.00 → 分（整數）。
- parse_datetime_tw(text) -> datetime：支援 2026/12/01 12:30、2026-12-01、12月01日（年份以信件日期補齊）等台灣常見格式。
- normalize_merchant(name) -> str：全半形統一、去空白、去分店後綴（（台北範例店）、-範例分行）、英文字母轉小寫。
- mask_sensitive(text) -> str：見 §9，parser 輸出前一律過遮罩。

### 5.2 虛構範例信件（定義介面的基準格式）

以下四種格式全部虛構：銀行／支付名稱、商家、金額、日期、末四碼（0000）、授權碼皆為杜撰，網域使用 .example。實作時以這些格式寫 parser 與 fixture；真實銀行格式之後以「虛構化範例」方式加入，流程見 docs/adding-a-parser.md。

**格式 A**：信用卡消費通知（授權）

```text
From: notify@fictional-bank.example
Subject: 【虛構銀行】信用卡消費通知

親愛的卡友您好：
您的信用卡（末四碼 0000）於 2026/12/01 12:30 消費 NT$185，
商家：範例咖啡店（台北範例店）。
授權碼：000000。本信件為虛構範例，請勿回覆。
```

**格式 B**：信用卡退款通知

```text
From: notify@fictional-bank.example
Subject: 【虛構銀行】信用卡退款通知

您的信用卡（末四碼 0000）於 2026/12/03 退款 NT$185，
原消費商家：範例咖啡店。退款將於次期帳單沖銷。
本信件為虛構範例，請勿回覆。
```

**格式 C**：銀行帳戶扣款通知

```text
From: alert@fictional-bank.example
Subject: 【虛構銀行】帳戶扣款通知

您的帳戶（末四碼 0000）於 2026/12/05 扣款新台幣 1,200 元，
項目：範例電信費自動扣繳。扣款後餘額：新台幣 00,000 元（虛構）。
本信件為虛構範例，請勿回覆。
```

注意：餘額欄位不解析、不儲存（隱私最小化）；parser 只取扣款金額與項目。

**格式 D**：電子支付交易通知

```text
From: notice@fictional-pay.example
Subject: 【虛構支付】交易完成通知

交易時間：2026-12-06 19:45
商家：範例夜市小吃攤
金額：NT$90
付款方式：虛構支付餘額
本信件為虛構範例，請勿回覆。
```

### 5.3 Parser 驗收要點

- 四種虛構格式各有 fixture 與期望解析結果（欄位逐一斷言）。
- 金額格式變體（千分位、無千分位、小數 .00、新台幣…元）各有測試。
- 日期缺年份、缺時間（只有日期）時不 crash，信心值降低並進待確認或以信件日期補齊（行為需在程式碼註解明示）。
- 無法辨識的信件：回傳空 list，由呼叫端進待確認佇列，不遺失、不 crash。

## 6. 分類規則（具體）

### 6.1 類別清單（預設，可由使用者在 rules.toml 增刪）

餐飲、交通、購物、訂閱、醫療、居家、娛樂、教育、人情/禮金、金融費用、收入、其他

### 6.2 預設關鍵字表（比對對象：merchant_normalized，子字串命中）

商家／服務名僅為關鍵字範例，不代表合作關係。規則依序比對，先命中先贏，順序即優先級（例如「藥局」在醫療而非購物）。

| 順序 | 類別 | 關鍵字範例 |
|---|---|---|
| 1 | 醫療 | 醫院、診所、藥局、牙醫、眼科、健保、掛號 |
| 2 | 訂閱 | netflix、spotify、youtube premium、icloud、google one、訂閱、月費方案 |
| 3 | 交通 | 加油站、中油、台塑石油、停車場、悠遊卡、一卡通、高鐵、台鐵、捷運、計程車、uber、租車、etag |
| 4 | 餐飲 | 餐廳、咖啡、早餐、便當、飲料、手搖、超商、便利商店、7-eleven、全家、萊爾富、ok超商、foodpanda、ubereats、麵店、小吃、烘焙、麵包 |
| 5 | 居家 | 台電、台水、瓦斯、電信、中華電信、台灣大哥大、遠傳、房租、管理費、網路費 |
| 6 | 購物 | 百貨、商城、momo、pchome、蝦皮、shopee、屈臣氏、康是美、全聯、家樂福、好市多、costco、藥妝 |
| 7 | 娛樂 | 電影、影城、steam、遊戲、ktv、演唱會、展覽、門票 |
| 8 | 教育 | 書店、課程、補習、學費、udemy、coursera（範例） |
| 9 | 人情/禮金 | 紅包、禮金、捐款、公益 |
| 10 | 金融費用 | 手續費、利息、年費、匯費 |
| — | 其他 | 以上皆未命中（category_source = 'default'，進待確認清單供使用者補規則） |

比對注意：

- 英文關鍵字一律小寫比對（merchant_normalized 已轉小寫）。
- uber 與 ubereats：先比對餐飲的 ubereats／uber eats 再比對交通的 uber，避免外送被分到交通——以規則順序或長關鍵字優先實作，並寫測試。
- 便利商店可能買任何東西，預設歸餐飲，使用者可在 rules.toml 覆寫；README／文件需說明此取捨。

### 6.3 規則引擎行為

1. 先查 merchant_rules（使用者手動改過的商家）→ 命中即用，category_source='manual'。
2. 再查使用者 rules.toml 自訂規則。
3. 再查預設關鍵字表 → category_source='rule:<類別>:<關鍵字>'。
4. 未命中 → 若本地 LLM 分類啟用，走 §6.4；否則 其他。
5. 使用者在 review 介面改分類時，詢問是否記住此商家（寫入 merchant_rules），並把該筆 user_locked=1。

### 6.4 本地 LLM 分類（可選，預設關閉）

- 只呼叫 config.toml 指定的 loopback endpoint（啟動時驗證 host 為 127.0.0.1／localhost／::1，否則拒絕啟用並報錯）。程式碼中不得存在任何雲端 LLM endpoint 或 API key 設定欄位。
- 送出內容僅：merchant_normalized（已遮罩）、金額級距（如 100-500，不送精確金額）、類別清單。不送原文、日期、卡號末四碼。
- Prompt 要求只回傳類別名；回傳不在類別清單內 → 視為未命中，歸 其他，不重試超過 1 次。
- LLM 逾時／未啟動 → 靜默降級為 其他，匯入流程不中斷，摘要中提示「本地 LLM 未回應，N 筆歸其他」。
- category_source='llm_local'，使用者改過後鎖定。

## 7. 去重邏輯（同筆消費多封通知）

### 7.1 指紋

```text
fingerprint = SHA-256(
    occurred_date (YYYY-MM-DD, Asia/Taipei)
    + "|" + amount_cents
    + "|" + merchant_normalized
    + "|" + (card_last4 or account_last4 or "")
)
```

### 7.2 合併規則（依序套用）

1. 完全重複：指紋相同且 tx_type 相同 → 同一筆。保留 source_kind 優先級高者為主筆（settlement > statement > authorization > notice），其餘 status='duplicate'、merged_into_id 指向主筆。重複筆不計入統計，但保留可查。
2. 授權→請款跨日：金額、商家、末四碼相同，日期差 ≤ 3 天，一筆為 authorization、另一筆為 settlement → 合併，以請款日（settlement 的 occurred_at）為主筆日期。實作：查詢同金額＋商家＋末四碼、日期視窗 ±3 天的既有交易比對。
3. 授權碼相同：auth_code_hash 相同且非空 → 直接視為同一筆（優先級高於指紋，即使商家字串略有不同）。
4. 不合併的情況：
    - 退款（refund）永不與消費合併；月報以負值沖銷。
    - 同日同商家同金額但末四碼不同（不同卡）→ 不合併。
    - 同日同商家同金額同卡、但使用者已標記為兩筆（user_locked=1 的拆分決定）→ 不再自動合併。
    - 金額相同但商家正規化後不同 → 不合併（避免誤殺兩筆同額消費）。
5. 疑似重複提示：金額＋商家相同、日期差 4–7 天、無法自動判定 → 不合併，但在 review 佇列提示使用者確認。

### 7.3 使用者控制

- tw-book review 可對疑似重複選擇「合併」或「是兩筆」，決定寫入並鎖定（user_locked=1）。
- 匯入摘要必須報告合併筆數，讓使用者知道發生了什麼（不默默吞交易）。

### 7.4 去重測試案例（必備）

- 同封信匯入兩次 → 第二次全數合併，總筆數不變。
- 授權通知（12/01）＋請款通知（12/03）同額同商家 → 合併為一筆，日期 12/03。
- 同日同商家同金額、不同末四碼 → 兩筆。
- 消費＋全額退款 → 兩筆，月報淨額 0。
- 同商家連續兩天各消費同金額（早餐 NT$85 × 2 天）→ 兩筆，不誤合併。

## 8. 錯誤處理

| 情境 | 行為 |
|---|---|
| 信件編碼異常（Big5／亂碼） | 嘗試多種編碼解碼；全失敗 → 進待確認佇列，原因 decode_error，不 crash |
| 無 parser 能解析 | 進待確認佇列，原因 no_parser，保存遮罩片段 |
| 解析缺金額／日期 | 進待確認佇列，原因 missing_field:<欄位> |
| parser 拋例外 | 捕捉、記錄（遮罩後 log）、該封進待確認，整批匯入繼續 |
| DB 檔不存在 | 提示先 tw-book init，不自動建立在非預期位置 |
| DB 損毀／被鎖定 | 明確錯誤訊息＋建議備份路徑，不嘗試自動修復或刪除 |
| 設定檔權限過寬（含 app password 時非 0600） | 警告並拒絕啟用 IMAP，直到權限修正 |
| 本地 LLM 未回應 | 降級歸 其他，匯入不中斷（§6.4） |
| IMAP 連線／登入失敗 | 明確錯誤，不重試超過 2 次，不把密碼寫入 log |
| 匯入檔案不存在／格式不符 | 指出檔案與原因，exit code 非 0 |

原則：單封失敗不拖垮整批；任何失敗都不遺失資訊（進待確認佇列）；log 一律先遮罩。

## 9. 隱私設計（硬性要求，不得偏離）

1. 本地 SQLite：DB 在 ~/.tw-auto-bookkeeping/bookkeeping.db，建立時權限 0600；不連任何雲端資料庫。
2. 無遙測：不收集使用數據、不送 crash report、不做使用分析。程式碼中不得有 analytics SDK 或回傳端點。
3. 信件原文不外送、不預設保存：原文只在本機記憶體解析；DB 只存結構化欄位＋raw_hash（SHA-256）。store_masked_raw=true 時也只存遮罩後片段。
4. 敏感欄位遮罩（masking.py，所有輸出／log／待確認片段必經）：
    - 卡號：只保留末四碼，其餘 ****；完整卡號（13–19 位數字串）一律遮罩。
    - 帳號：同上，只留末四碼。
    - 身分證字號格式（[A-Z][12]\d{8}）：全遮罩。
    - 授權碼：只存雜湊，不存明文、不顯示。
    - 姓名：不解析、不儲存；遮罩片段中若出現「親愛的○○○」類稱呼，片段截取時避開或遮罩。
    - 餘額欄位：不解析、不儲存。
5. LLM 只跑本地：endpoint 限 loopback（§6.4）；無雲端 LLM 設定欄位。
6. 匯出：tw-book export --format csv|json 匯出全部交易（含分類、來源、狀態），欄位定義公開於 README／文件。
7. 刪除：tw-book purge --all 刪除 DB、設定、規則檔；需輸入確認字串 DELETE；刪除後不留備份、不留回收桶副本（直接 unlink 並提示使用者自行確認備份位置）。
8. 範例資料全虛構：repo 內 fixture／文件範例一律杜撰並標明；.gitignore 擋下 *.eml／*.mbox／*.db（fixture 以 !tests/fixtures/*.eml 例外，且 fixture 檔名須以 fictional_ 開頭）。
9. 威脅模型明示（寫入 README 與文件）：本工具防的是「資料被雲端服務收集」，不防本機入侵；DB 未加密（v1），建議使用者以作業系統帳號權限／磁碟加密保護；IMAP app password 的殘餘風險見 §10。

## 10. IMAP（可選，預設關閉）

- 啟用流程：使用者手動編輯 config.toml 將 imap.enabled=true 並填 host／username／app password；首次執行 IMAP 匯入時，CLI 印出警告（app password 專用、可撤銷、只抓符合主旨關鍵字的信）並要求輸入 yes 確認，確認紀錄存設定檔，之後不再重複詢問。
- 只搜尋主旨含 subject_keywords 的信；不下載附件；抓到的信走與 .eml 相同的解析管線。
- 密碼只存在 0600 設定檔；不寫入 log、不顯示在錯誤訊息；文件建議使用 app password 而非主密碼，並說明如何撤銷。
- 預設不刪除／不移動信箱中的信（唯讀模式 BODY.PEEK）。

## 11. CLI 介面

```bash
tw-book init                     # 建立資料目錄、DB、預設設定（權限 0600）
tw-book import <path>...         # .eml / .mbox，可多檔；印出匯入摘要
tw-book paste                    # 從 stdin 貼上通知文字解析
tw-book summary [--month YYYY-MM]  # 月摘要：總支出、類別佔比、待確認筆數
tw-book review                   # 互動處理待確認／未分類／疑似重複
tw-book report --month YYYY-MM --out <path.html>
tw-book export --format csv|json --out <path>
tw-book purge --all              # 刪除全部資料（二次確認）
tw-book rules list|add           # 查看/新增分類規則
```

所有指令支援 --data-dir 覆寫資料目錄（測試與進階使用者用）。Exit code：成功 0、使用者錯誤 2、系統錯誤 1。

## 12. 月報規格

- 單一 HTML 檔，inline CSS + inline SVG，零外部請求（測試需驗證產出不含 http://／https:// 資源引用；文件連結除外但預設不放）。
- 內容：月份、總支出、總收入、淨額；類別佔比圓餅圖＋金額表；每日支出長條圖；商家 Top 10；與上月同類別比較（增減金額與百分比）；待確認筆數提示。
- 退款以負值沖銷並在明細標示；重複筆（status='duplicate'）不計入。
- 所有商家字串輸出前 HTML escape（防範商家名含標籤字元）。

## 13. 測試要求

- 覆蓋率：核心模組（parsers、classify、dedupe、masking、storage）≥ 85%；整體 ≥ 75%。
- Fixture 驅動：每種格式至少 2 個虛構 fixture（正常＋邊界，如金額千分位、缺時間）。
- 必備測試：
    - §5.3 parser 驗收、§7.4 去重案例、§6.2 的 uber/ubereats 優先級。
    - 遮罩：完整卡號／帳號／身分證格式輸入 → 輸出不含原文（用虛構號碼測試）。
    - 隱私迴歸：匯入後 DB 中搜尋不到原文片段、搜不到完整卡號；月報 HTML 無外部資源引用；LLM endpoint 非 loopback 時拒絕啟用。
    - 匯出→清空→重新匯入 CSV 的往返一致性（筆數與金額加總一致）。
    - purge --all 後資料目錄無 DB／設定殘留（在暫存目錄測）。
- 禁止：測試 fixture 使用任何真實信件、真實卡號／帳號／姓名；CI 加檢查：fixture 檔名必須 fictional_ 開頭，內容必須含「虛構」字樣。
- 測試全離線可跑（IMAP／LLM 以 mock 或跳過，不得真的連外）。

## 14. 驗收標準

### MVP（v0.1）驗收

- [ ] tw-book init 建立 0600 的 DB 與設定。
- [ ] 四種虛構格式（§5.2）皆可由 .eml 與貼上文字正確解析，欄位斷言通過。
- [ ] 規則分類命中 §6.2 預設表，未命中歸 其他 並出現在待確認清單。
- [ ] 指紋去重：同封信匯入兩次不產生重複帳（§7.4 第一案例）。
- [ ] summary 顯示月總支出與類別佔比，數字與 fixture 手算一致。
- [ ] CSV 匯出欄位完整；DB 中無原文、無完整卡號（隱私迴歸測試通過）。
- [ ] 測試覆蓋率達 §13 門檻，CI 全綠。

### v1.0 驗收（在 MVP 之上）

- [ ] .mbox 整批匯入（含編碼異常信不中斷整批）。
- [ ] 授權→請款跨日合併、疑似重複提示、使用者合併／拆分鎖定（§7.2–7.3）。
- [ ] 月報 HTML：四種圖表／表齊全、零外部請求、離線可開。
- [ ] 本地 LLM 分類：預設關閉、loopback 驗證、遮罩後只送商家名＋金額級距、失敗降級。
- [ ] IMAP：預設關閉、警告＋確認流程、0600 檢查、唯讀抓取、主旨關鍵字篩選。
- [ ] purge --all 完整刪除並有測試證明。
- [ ] docs/adding-a-parser.md 完成，含虛構化檢查清單。

## 15. 分階段里程碑

| 階段 | 範圍 | 完成定義 |
|---|---|---|
| MVP v0.1 | 專案骨架、models、masking、storage、四種虛構格式 parser、規則分類、指紋去重、CLI（init/import/paste/summary/export） | §14 MVP 驗收全過 |
| v0.2 | .mbox 匯入、待確認佇列＋review 互動、商家規則記憶、月報 HTML 圖表 | 月報零外部請求測試通過；review 流程可處理 no_parser 項目 |
| v0.3 | 授權→請款跨日合併、疑似重複提示、退款沖銷顯示、本地 LLM 分類（Ollama） | §7.4 全部案例通過；LLM 降級行為有測試 |
| v1.0 | IMAP（預設關閉＋警告）、purge、文件補完、PyPI 發布準備（pipx install 可用） | §14 v1.0 驗收全過 |

每階段開一個 issue／PR 串，PR 內附測試結果與隱私檢查（§9 逐項自檢）。

## 16. 給實作者的注意事項

- 先寫 masking 與其測試，再寫 parser——遮罩是所有路徑的必經點，不要事後補。
- 金額永遠整數分；任何 float 出現在金額路徑都是 bug。
- 不要為了「方便除錯」把原文或完整卡號寫進 log／DB，哪怕暫時。
- 新增依賴、改隱私相關行為、改去重規則：先更新本 SPEC 並在 PR 說明，再寫程式。
- 所有範例／fixture 資料必須虛構並標明；看到疑似真實資料出現在 repo，立即移除並回報。
