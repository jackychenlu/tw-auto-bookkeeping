<div align="center">

<h1>tw-auto-bookkeeping 📒</h1>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.12%2B-3776ab?style=for-the-badge" alt="python: 3.12+">
  <img src="https://img.shields.io/badge/%E8%B3%87%E6%96%99-%E5%8F%AA%E7%95%99%E5%9C%A8%E4%BD%A0%E7%9A%84%E9%9B%BB%E8%85%A6-2c7a4b?style=for-the-badge" alt="資料: 只留在你的電腦">
  <img src="https://img.shields.io/badge/%E5%85%A7%E5%BB%BA%E6%A0%BC%E5%BC%8F-%E8%99%9B%E6%A7%8B%E7%A4%BA%E7%AF%84-d97706?style=for-the-badge" alt="內建格式: 虛構示範">
  <img src="https://img.shields.io/badge/%E6%8E%88%E6%AC%8A-MIT-30363d?style=for-the-badge" alt="授權: MIT">
</p>

把銀行、信用卡、電子支付的<b>消費通知變成本機帳本</b>：<br>
自動分類、合併重複通知、產生離線月報。

<br>

![月報：總支出、各類別的長條圖，以及每天的支出](docs/images/report.png)

<i>圖裡的商家和金額都是虛構的。</i>

</div>

> **English:** Turns Taiwanese bank, card and e-payment notices into a local account book. It categorises purchases,
> merges several notices about the same purchase, and writes an offline monthly HTML report. No cloud, no telemetry;
> card numbers, names and balances are masked and the original messages are not stored. The formats that ship with it
> are made up; add a parser for your own bank.

> [!IMPORTANT]
> **內建的三種格式都是虛構的示範，還沒有任何真實銀行的格式。** 真實通知匯入後會列入待確認，可以在 `tw-book review` 手動輸入，或照 [docs/adding-a-parser.md](docs/adding-a-parser.md) 加上你的銀行，一種格式約 40 行。

## 功能特色 🎯

- [x] **不重複記帳**：同一封信匯入幾次都只算一次；授權和請款兩封通知會合成一筆
- [x] **沒把握就問你**：可能重複、看不懂、分不出類別的，都留給你決定，不會默默消失
- [x] **敏感資料先遮罩**：卡號只留末四碼，姓名、餘額、授權碼、身分證字號都不存
- [x] **不連網也能用**：沒有遙測；只有你自己啟用的信箱讀取會連網
- [x] **離線月報**：一個 HTML 檔，用瀏覽器打開就能看
- [x] **備份和還原**，也能匯出 CSV 或 JSON

## 環境需求 📦

| 需要 | 用途 |
| :-- | :-- |
| Python 3.12 以上 | 執行 |
| [pipx](https://pipx.pypa.io/) | 安裝，還沒有上架 PyPI |
| 郵件軟體匯出的 `.eml` 或 `.mbox` | 匯入通知；也可以直接貼上文字 |
| [Ollama](https://ollama.com) | 選用，在本機猜陌生商家的類別 |

## 快速開始 🚀

```bash
pipx install git+https://github.com/jackychenlu/tw-auto-bookkeeping

tw-book init                          # 帳本在 ~/.tw-auto-bookkeeping
tw-book import 通知.eml 信箱.mbox      # 郵件軟體匯出的檔案
tw-book summary
tw-book report --out 月報.html
```

想先試試看，把這段虛構通知貼進 `tw-book paste`：

```text
您的信用卡（末四碼 0000）於 2026/12/01 12:30 消費 NT$185，
商家：範例咖啡店（台北範例店）。
授權碼：000000。本信件為虛構範例，請勿回覆。
```

`tw-book summary` 會印出這樣的月摘要（虛構資料）：

```text
2026-12　支出 NT$11,191　收入 NT$0　共 18 筆
  餐飲  NT$3,335  29.8%
  居家  NT$2,992  26.7%
  購物  NT$1,280  11.4%
  …
```

## 運作方式 🧭

```mermaid
flowchart LR
    A["通知<br>eml、mbox、貼上、IMAP"] --> B{"認得格式？"}
    B -->|"不認得"| R["待確認<br>只存遮罩後的片段"]
    B -->|"認得"| M["遮罩卡號、姓名、餘額"]
    M --> D{"和舊的重複？"}
    D -->|"確定"| J["合併成一筆"]
    D -->|"不確定"| R
    D -->|"沒有"| C["分類<br>你教的、rules.toml、關鍵字"]
    J --> C
    C --> L["本機帳本"]
    R -->|"tw-book review"| L
    L --> O["月摘要、月報、匯出"]
```

## 指令 🎮

| 指令 | 作用 |
|---|---|
| `tw-book import 檔案…` | 匯入 `.eml`、`.mbox`，或還原自己匯出的 `.csv` |
| `tw-book paste` | 貼上一則通知文字 |
| `tw-book imap` | 從信箱讀通知，預設關閉 |
| `tw-book summary --month 2026-12` | 月摘要 |
| `tw-book list --month 2026-12` | 逐筆列出，含編號和被合併的 |
| `tw-book review` | 處理待確認、可能重複、分不出類別的 |
| `tw-book split 編號` | 合併錯了，拆回來 |
| `tw-book rules add 商家 類別` | 記住商家的類別，並套用到舊資料 |
| `tw-book rules list` | 列出自己的規則和全部類別 |
| `tw-book report --month 2026-12 --out 月報.html` | 離線月報 |
| `tw-book export --format csv --out 帳本.csv` | 匯出全部交易，也可以用 `json` |
| `tw-book backup --out 資料夾` | 備份整本帳 |
| `tw-book restore 備份檔` | 用備份取代現在的帳本 |
| `tw-book purge --all` | 永久刪除全部資料，包括資料目錄裡的備份 |

都可以加 `--data-dir 路徑` 換資料目錄。結束碼：`0` 成功、`1` 系統錯誤、`2` 用法或資料有誤。

## 分類 🏷️

預設類別：餐飲、交通、購物、訂閱、醫療、居家、娛樂、教育、人情/禮金、金融費用、收入、帳務互轉、其他。順序是你教過的商家、`rules.toml`、內建關鍵字。

- **便利商店預設算餐飲**，因為通知看不出買了什麼。要改就用 `tw-book rules add 全家 購物`。
- **繳信用卡費算「帳務互轉」，不計入支出**，否則每筆刷卡都會算兩次。如果你沒有匯入刷卡通知，可以用 `tw-book rules add 信用卡費 金融費用` 改成計入。

## 合併重複通知 🔗

| 情況 | 處理 |
|---|---|
| 日期、金額、商家、末四碼都相同 | 合併 |
| 授權碼相同，金額也相同 | 合併 |
| 授權後 3 天內請款 | 合併，日期用請款日 |
| 同一天同額，但是兩封時間不同的同類通知 | 分開記，並問你 |
| 授權後 4–7 天才請款，或其中一封沒寫卡號 | 分開記，並問你 |
| 退款 | 不合併，以負數沖銷 |

## 備份 💾

```bash
tw-book backup --out /Volumes/外接磁碟/帳本備份
tw-book restore /Volumes/外接磁碟/帳本備份/bookkeeping-20261223-120000.db
```

建議**每次匯入一個月的通知後備份一次**，升級這個工具之前也備份一次。

- 備份包含交易、待確認的項目和記住的商家，不包含 `config.toml` 和 `rules.toml`。
- 不加 `--out` 會放在 `~/.tw-auto-bookkeeping/backups`。和帳本在同一個磁碟，磁碟壞了會一起不見。
- 還原前會先檢查備份檔，損毀的不會用；現在的帳本會先存成一份備份。還原時請先關掉其他正在執行的 `tw-book`。
- 備份**沒有加密**，和帳本一樣要保管好。舊的備份不會自動刪除。

## 選用功能 🔌

兩個都預設關閉，在 `~/.tw-auto-bookkeeping/config.toml` 設定。

- **本地 LLM 分類**：規則認不得的商家，交給這台電腦上的 [Ollama](https://ollama.com) 猜。只送商家名稱和金額範圍；位址只能是本機，會在雲端執行的模型會被拒絕。
- **讀取信箱（IMAP）**：只讀收件匣中主旨符合的信，不下載附件，也不更動信箱。請用應用程式密碼，放在下面其中一個地方：

| 做法 | 優點 | 缺點 |
|---|---|---|
| `app_password` 寫在設定檔 | 簡單，排程也能用 | 明文存在磁碟上，會跟著進到系統備份或同步資料夾 |
| `app_password_env` 填環境變數的名稱 | 設定檔沒有密碼，可以搭配密碼管理工具 | 每次執行前要先設定；寫進 `.zshrc` 的話，一樣是明文存在磁碟上 |

## 隱私 🔒

- 帳本和設定檔只有你的帳號讀得到，**但沒有加密**。這個工具防的是資料被雲端服務收集，不防有人登入你的電腦；請搭配磁碟加密。
- 信件原文不保存。看不懂的通知會存最多 500 字的**遮罩後**片段，處理完就刪掉。遮罩靠規則，無法保證認出所有個人資料。
- 匯出的 CSV 和月報包含消費明細，請自己保管。

匯出欄位：編號 `id`、時間 `occurred_at`（`time_known` 為 0 表示通知沒寫時間）、金額 `amount`、幣別 `currency`、台幣金額 `amount_twd`、商家 `merchant_raw`／`merchant_normalized`、末四碼 `card_last4`／`account_last4`、種類 `tx_type`、類別 `category`、分類依據 `category_source`、狀態 `status`、併入哪一筆 `merged_into_id`、是否由你決定 `user_locked`、來源 `source_parser`／`source_kind`／`raw_hash`／`raw_index`。退款和收入是負數。

## 常見問題 🤔

### ❓ 匯入我的銀行通知後，全部變成待確認

目前只認得三種虛構格式。可以用 `tw-book review` 手動輸入，或照 [docs/adding-a-parser.md](docs/adding-a-parser.md) 加上你的銀行。

### ❓ 兩筆真的消費被合成一筆

用 `tw-book list` 找編號，再用 `tw-book split 編號` 拆回來。

### ❓ 繳信用卡費為什麼沒算進支出？

因為每筆刷卡已經算過了。沒有匯入刷卡通知的話，可以用 `tw-book rules add 信用卡費 金融費用` 改成計入。

### ❓ 帳本有加密嗎？

沒有。檔案只有你的帳號讀得到，請搭配磁碟加密，備份也一樣要保管好。

## 開發 🛠️

```bash
uv sync
uv run ruff check . && uv run mypy && uv run pytest
```

參與開發請看 [CONTRIBUTING.md](CONTRIBUTING.md)，規格在 [SPEC.md](SPEC.md)。**請不要在 issue 或 PR 貼上真實的通知。**

## 授權 📝

[MIT](LICENSE)
