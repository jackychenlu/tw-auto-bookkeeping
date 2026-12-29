<div align="center">

<h1>tw-auto-bookkeeping 📒</h1>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.12%2B-3776ab?style=for-the-badge" alt="python: 3.12+">
  <img src="https://img.shields.io/badge/data-stays%20on%20your%20computer-2c7a4b?style=for-the-badge" alt="data: stays on your computer">
  <img src="https://img.shields.io/badge/built--in%20formats-made--up%20samples-d97706?style=for-the-badge" alt="built-in formats: made-up samples">
  <img src="https://img.shields.io/badge/license-MIT-30363d?style=for-the-badge" alt="license: MIT">
</p>

<h3>English | <a href="README.md">繁體中文</a></h3>

Turn bank, credit card and e-payment <b>notices into an account book on your own computer</b>:<br>
sorted into categories, with repeated notices merged, and an offline monthly report.

<br>

![A monthly report: total spending, a bar chart of the categories, and spending per day](docs/images/report.png)

<i>The shops and amounts in the picture are made up. Output is in Traditional Chinese: across the top are<br>total spending, total income and the net amount, then the categories, then spending per day.</i>

</div>

> [!IMPORTANT]
> **All three built-in formats are made-up samples. No real bank's format is included yet.** Real notices you import are put aside for review. You can enter them by hand in `tw-book review`, or add your own bank by following [docs/adding-a-parser.md](docs/adding-a-parser.md) (Chinese). One format takes about 40 lines.

## Features 🎯

- [x] **Nothing is counted twice**: a message counts once however many times you import it, and the notices for an authorisation and its settlement become one entry
- [x] **Asks when it isn't sure**: possible duplicates, notices it can't read and purchases it can't categorise are left for you to decide, and never disappear silently
- [x] **Sensitive data is masked first**: only the last four digits of a card are kept. Names, balances, authorisation codes and national ID numbers are never stored
- [x] **Works offline**: no telemetry. Only the mailbox reader connects to the network, and only if you turn it on
- [x] **Offline monthly report**: one HTML file that opens in a browser
- [x] **Backup and restore**, and export to CSV or JSON

## Requirements 📦

| You need | What for |
| :-- | :-- |
| Python 3.12 or later | Running it |
| [pipx](https://pipx.pypa.io/) | Installing it, since it isn't on PyPI yet |
| `.eml` or `.mbox` files exported from your mail program | Importing notices. You can also paste the text |
| [Ollama](https://ollama.com) | Optional. Guesses categories for unknown shops, on your own machine |

## Quick start 🚀

```bash
pipx install git+https://github.com/jackychenlu/tw-auto-bookkeeping

tw-book init                          # the account book is in ~/.tw-auto-bookkeeping
tw-book import notice.eml mailbox.mbox  # files exported from your mail program
tw-book summary
tw-book report --out report.html
```

To try it first, paste this made-up notice into `tw-book paste`. It says that a card ending in 0000 paid NT$185 at a sample café on 2026/12/01 at 12:30:

```text
您的信用卡（末四碼 0000）於 2026/12/01 12:30 消費 NT$185，
商家：範例咖啡店（台北範例店）。
授權碼：000000。本信件為虛構範例，請勿回覆。
```

`tw-book summary` prints a monthly summary like this (made-up data): spending, income and the number of entries, then food, home and shopping with their shares.

```text
2026-12　支出 NT$11,191　收入 NT$0　共 18 筆
  餐飲  NT$3,335  29.8%
  居家  NT$2,992  26.7%
  購物  NT$1,280  11.4%
  …
```

## How it works 🧭

```mermaid
flowchart LR
    A["Notices<br>eml, mbox, pasted, IMAP"] --> B{"Known format?"}
    B -->|"no"| R["For review<br>only a masked snippet is kept"]
    B -->|"yes"| M["Mask card numbers,<br>names, balances"]
    M --> D{"Same as an<br>earlier one?"}
    D -->|"surely"| J["Merged into one entry"]
    D -->|"not sure"| R
    D -->|"no"| C["Categorise<br>what you taught it,<br>rules.toml, keywords"]
    J --> C
    C --> L["Account book<br>on your computer"]
    R -->|"tw-book review"| L
    L --> O["Monthly summary,<br>report, export"]
```

## Commands 🎮

| Command | What it does |
|---|---|
| `tw-book import <files…>` | Imports `.eml` and `.mbox`, or restores a `.csv` you exported |
| `tw-book paste` | Takes the text of one notice that you paste |
| `tw-book imap` | Reads notices from a mailbox. Off by default |
| `tw-book summary --month 2026-12` | Monthly summary |
| `tw-book list --month 2026-12` | Lists every entry with its number, merged ones included |
| `tw-book review` | Goes through entries put aside, possible duplicates and those without a category |
| `tw-book split <number>` | Takes apart entries that were merged by mistake |
| `tw-book rules add <shop> <category>` | Remembers a shop's category, and applies it to earlier entries too |
| `tw-book rules list` | Lists your own rules and all the categories |
| `tw-book report --month 2026-12 --out report.html` | Offline monthly report |
| `tw-book export --format csv --out book.csv` | Exports every transaction. `json` works too |
| `tw-book backup --out <folder>` | Backs up the whole book |
| `tw-book restore <backup file>` | Replaces the current book with a backup |
| `tw-book purge --all` | Deletes all data for good, including the backups in the data folder |

All of them take `--data-dir <path>` to use another data folder. Exit codes: `0` success, `1` system error, `2` wrong usage or bad data.

## Categories 🏷️

Category names are in Chinese, and that is how you type them:

| Category | English | Category | English |
|---|---|---|---|
| 餐飲 | Food and drink | 教育 | Education |
| 交通 | Transport | 人情/禮金 | Gifts |
| 購物 | Shopping | 金融費用 | Bank fees |
| 訂閱 | Subscriptions | 收入 | Income |
| 醫療 | Medical | 帳務互轉 | Transfers between accounts |
| 居家 | Home | 其他 | Other |
| 娛樂 | Entertainment | | |

Shops you taught it come first, then `rules.toml`, then the built-in keywords.

- **Convenience stores count as food by default**, because the notice doesn't say what you bought. To change that for FamilyMart, for example, use `tw-book rules add 全家 購物`.
- **Paying a credit card bill counts as a transfer, not as spending**. Otherwise every card purchase would count twice. If you don't import card notices, `tw-book rules add 信用卡費 金融費用` makes it count.

## Merging repeated notices 🔗

| Situation | What happens |
|---|---|
| Same date, amount, shop and last four digits | Merged |
| Same authorisation code and same amount | Merged |
| Settled within 3 days of the authorisation | Merged, with the settlement date |
| Same day and amount, but two notices of the same kind at different times | Kept apart, and you are asked |
| Settled 4 to 7 days after the authorisation, or one of the two has no card number | Kept apart, and you are asked |
| Refund | Not merged. Entered as a negative amount that offsets the purchase |

## Backups 💾

```bash
tw-book backup --out /Volumes/ExternalDisk/book-backups
tw-book restore /Volumes/ExternalDisk/book-backups/bookkeeping-20261223-120000.db
```

It's a good idea to **make a backup each time you've imported a month of notices**, and before you upgrade this tool.

- A backup has the transactions, the entries waiting for review and the shops it remembers, but not `config.toml` or `rules.toml`.
- Without `--out` it goes to `~/.tw-auto-bookkeeping/backups`. That is on the same disk as the book, so if the disk fails, you lose both.
- Before restoring, the backup file is checked, and a damaged one isn't used. The current book is saved as a backup first. Close any other running `tw-book` before you restore.
- Backups are **not encrypted**. Keep them as safe as the book itself. Old backups are not deleted automatically.

## Optional features 🔌

Both are off by default. Set them up in `~/.tw-auto-bookkeeping/config.toml`.

- **Categories from a local LLM**: shops the rules don't know are left to [Ollama](https://ollama.com) on this computer to guess. Only the shop's name and a price range are sent. The address has to be this machine, and models that run in the cloud are refused.
- **Reading a mailbox (IMAP)**: only reads messages in the inbox whose subject matches. It doesn't download attachments or change the mailbox. Use an app password, kept in one of these places:

| How | Good | Bad |
|---|---|---|
| `app_password` in the config file | Simple, and works with scheduled runs | In plain text on the disk, and goes along into system backups and synced folders |
| `app_password_env` with the name of an environment variable | No password in the config file, and works with a password manager | Has to be set before each run. In `.zshrc`, it is in plain text on the disk all the same |

## Privacy 🔒

- Only your user account can read the book and the config file, **but they are not encrypted**. This tool protects you from cloud services collecting your data, not from someone who signs in to your computer. Use it together with disk encryption.
- The original messages are not kept. For a notice it can't read, a **masked** snippet of up to 500 characters is stored, and deleted once you've dealt with it. Masking works by rules, and can't be guaranteed to recognise all personal data.
- Exported CSV files and monthly reports contain the details of your spending. Keep them safe.

Exported fields: number `id`, time `occurred_at` (`time_known` is 0 when the notice had no time), amount `amount`, currency `currency`, amount in NT$ `amount_twd`, shop `merchant_raw` / `merchant_normalized`, last four digits `card_last4` / `account_last4`, kind `tx_type`, category `category`, how it was categorised `category_source`, state `status`, the entry it was merged into `merged_into_id`, whether you decided it `user_locked`, and source `source_parser` / `source_kind` / `raw_hash` / `raw_index`. Refunds and income are negative.

## FAQ 🤔

### ❓ I imported notices from my bank, and all of them were put aside for review

So far it only knows three made-up formats. Enter them by hand with `tw-book review`, or add your bank by following [docs/adding-a-parser.md](docs/adding-a-parser.md) (Chinese).

### ❓ Two separate purchases were merged into one

Find the number with `tw-book list`, then take them apart with `tw-book split <number>`.

### ❓ Why isn't my credit card payment counted as spending?

Because each card purchase was already counted. If you don't import card notices, `tw-book rules add 信用卡費 金融費用` makes it count.

### ❓ Is the book encrypted?

No. Only your user account can read the files. Use disk encryption as well, and keep your backups just as safe.

## Development 🛠️

```bash
uv sync
uv run ruff check . && uv run mypy && uv run pytest
```

To contribute, see [CONTRIBUTING.md](CONTRIBUTING.md). The specification is in [SPEC.md](SPEC.md). Both are in Chinese. **Please don't paste real notices in an issue or PR.**

## License 📝

[MIT](LICENSE)
