"""The tw-book command."""

import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import typer

from . import __version__, report, stats
from .classify.default_rules import OTHER
from .classify.llm_local import LocalModel
from .classify.rules import RULES_FILE, Classifier, UserRules, load_rules
from .config import (
    CONFIG_FILE,
    DEFAULT_DIR,
    Config,
    DataDir,
    load_config,
    remember_confirmation,
    too_open,
    write_private,
)
from .importers import eml, imap, import_messages, mbox, paste, table
from .masking import mask_sensitive
from .models import TAIPEI, BookError, ImportSummary, ParsedTransaction, Transaction, TxType, money
from .parsers.base import normalize_merchant, parse_amount, parse_datetime_tw
from .storage import Pending, Store, restore_backup

app = typer.Typer(
    help="把銀行與信用卡通知變成本機帳本。資料只留在這台電腦。",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)
rules_app = typer.Typer(help="分類規則", no_args_is_help=True)
app.add_typer(rules_app, name="rules")

DirOption = Annotated[Path, typer.Option("--data-dir", help="資料目錄")]
MonthOption = Annotated[str | None, typer.Option("--month", help="YYYY-MM，預設最近有資料的月份")]

REASONS = {
    "no_parser": "認不得這種通知",
    "nothing_found": "通知裡沒有找到交易",
    "decode_error": "文字編碼讀不出來",
    "missing_field:amount": "找不到金額",
    "missing_field:date": "找不到日期",
}


class Book:
    """The open store with the settings around it."""

    def __init__(self, path: Path) -> None:
        self.data = DataDir(path.expanduser())
        self.store = Store(self.data.db)
        self.config: Config = load_config(self.data)
        self.user_rules: UserRules = load_rules(self.data.rules)

    def classifier(self) -> Classifier:
        c = self.config.classify
        model = LocalModel(c.llm_local_endpoint, c.llm_local_model) if c.llm_local_enabled else None
        return Classifier(self.user_rules, self.store.merchant_rules(), model)

    def month(self, month: str | None) -> str:
        return stats.check_month(month) if month else self.store.latest_month() or f"{datetime.now(TAIPEI):%Y-%m}"


@contextmanager
def _book(path: Path) -> Iterator[Book]:
    book = Book(path)
    try:
        yield book
    finally:
        book.store.close()


def _version(show: bool) -> None:
    if show:
        typer.echo(__version__)
        raise typer.Exit


@app.callback()
def _main(
    version: Annotated[bool, typer.Option("--version", callback=_version, is_eager=True, help="版本")] = False,
) -> None:
    pass


@app.command()
def init(data_dir: DirOption = DEFAULT_DIR) -> None:
    """建立帳本、設定檔和規則檔。已經有的不會動。"""
    data = DataDir(data_dir.expanduser())
    data.path.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path, text in ((data.config, CONFIG_FILE), (data.rules, RULES_FILE)):
        if not path.exists():
            write_private(path, text)
    if data.db.exists():
        typer.echo(f"帳本已經在 {data.path}")
        return
    Store.create(data.db).close()
    typer.echo(f"帳本建立在 {data.path}，只有你的帳號讀得到")


def _echo_summary(s: ImportSummary) -> None:
    typer.echo(f"讀了 {s.messages} 封：新增 {s.added} 筆，合併重複 {s.merged} 筆，待確認 {s.pending} 筆")
    for count, text in (
        (s.already_imported, "封以前匯入過，沒有重複記帳"),
        (s.skipped, "封主旨不是交易通知，已略過"),
        (s.suspected, "筆可能和既有的交易重複，目前分開記"),
        (s.uncategorized, "筆分不出類別，歸在「其他」"),
        (s.llm_unanswered, "筆因為本地 LLM 沒有回應，沒有用它分類"),
    ):
        if count:
            typer.echo(f"  {count} {text}")
    if s.pending or s.suspected or s.uncategorized:
        typer.echo("執行 tw-book review 處理")


@app.command("import")
def import_(
    paths: Annotated[list[Path], typer.Argument(help=".eml、.mbox，或本工具匯出的 .csv")],
    data_dir: DirOption = DEFAULT_DIR,
) -> None:
    """匯入通知信檔案。"""
    for path in paths:
        if not path.exists():
            raise BookError(f"找不到檔案 {path}")
        if path.suffix.lower() not in (".eml", ".mbox", ".csv"):
            raise BookError(f"不支援 {path.name}，只能匯入 .eml、.mbox 和本工具匯出的 .csv")
    with _book(data_dir) as book:
        classifier = book.classifier()
        for path in paths:
            if len(paths) > 1:
                typer.echo(f"{path.name}：")
            if path.suffix.lower() == ".csv":
                rows = table.from_csv(path)
                with book.store.transaction():
                    added, known = book.store.restore(rows)
                typer.echo(f"還原 {added} 筆，{known} 筆原本就在")
                continue
            whole = path.suffix.lower() == ".mbox"
            messages = mbox.read(path) if whole else eml.read(path)
            source = "mbox" if whole else "eml"
            _echo_summary(
                import_messages(book.store, messages, source, classifier, book.config.general, only_notices=whole)
            )


@app.command("paste")
def paste_(data_dir: DirOption = DEFAULT_DIR) -> None:
    """從標準輸入讀一則貼上的通知。"""
    if sys.stdin.isatty():
        typer.echo("貼上通知內容，結束時按 Enter 再按 Ctrl-D：", err=True)
    text = sys.stdin.read()
    if not text.strip():
        raise BookError("沒有讀到內容")
    with _book(data_dir) as book:
        _echo_summary(import_messages(book.store, paste.read(text), "paste", book.classifier(), book.config.general))


@app.command("imap")
def imap_(
    days: Annotated[int, typer.Option(min=1, max=3650, help="往回看幾天")] = 35,
    data_dir: DirOption = DEFAULT_DIR,
) -> None:
    """從信箱讀交易通知（預設關閉，要先在 config.toml 啟用）。"""
    with _book(data_dir) as book:
        settings, general = book.config.imap, book.config.general
        if not settings.enabled:
            raise BookError(f"IMAP 沒有啟用。要用的話，請在 {book.data.config} 的 [imap] 填好設定並改成 enabled = true")
        if settings.app_password and too_open(book.data.config):
            raise BookError(f"設定檔裡有密碼，但其他人也讀得到。請先執行 chmod 600 {book.data.config}")
        settings.password()  # a mistake here is reported before any question is asked
        if not settings.confirmed:
            kept = (
                "- 密碼從環境變數讀取，不寫進設定檔"
                if settings.app_password_env
                else "- 密碼存在 config.toml，沒有加密，能用你帳號的程式都讀得到"
            )
            typer.echo(
                "第一次使用請確認：\n"
                "- 請用「應用程式密碼」，不要用主密碼；不用時可以到信箱的安全設定撤銷\n"
                f"{kept}\n"
                f"- 只讀收件匣最近 {days} 天、主旨含「{'、'.join(general.subject_keywords)}」的信，"
                "不下載附件，也不會更動信箱"
            )
            if typer.prompt("輸入 yes 繼續", default="", show_default=False) != "yes":
                raise BookError("已取消")
            remember_confirmation(book.data)
        messages = imap.read(settings, general.subject_keywords, days)
        _echo_summary(import_messages(book.store, messages, "imap", book.classifier(), general))


@app.command()
def summary(month: MonthOption = None, data_dir: DirOption = DEFAULT_DIR) -> None:
    """一個月的總支出、類別佔比與待確認筆數。"""
    with _book(data_dir) as book:
        m = stats.of(book.month(month), book.store.month(book.month(month)))
        typer.echo(f"{m.month}　支出 {money(m.spent)}　收入 {money(m.income)}　共 {m.count} 筆")
        for name, cents in m.categories:
            typer.echo(f"  {name}  {money(cents)}  {stats.percent(cents, m.spent)}")
        if m.internal:
            typer.echo(f"帳務互轉 {money(m.internal)}，不算支出")
        for currency, cents in m.foreign.items():
            typer.echo(f"{money(cents, currency)} 沒有台幣金額，不在總額裡")
        if waiting := _waiting(book.store):
            typer.echo(f"待確認 {waiting} 筆，執行 tw-book review 處理")


def _waiting(store: Store) -> int:
    return len(store.pending()) + len(store.waiting())


def _line(t: Transaction) -> str:
    shown = -t.amount_cents if t.tx_type == TxType.TRANSFER_IN else t.amount_cents
    card = f"  末四碼 {t.last4}" if t.last4 else ""
    when = f"{t.occurred_at:%Y-%m-%d %H:%M}" if t.time_known else f"{t.occurred_at:%Y-%m-%d}"
    return f"#{t.id}  {when}  {t.merchant_raw}  {money(shown, t.currency)}  {t.category}{card}"


@app.command("list")
def list_(month: MonthOption = None, data_dir: DirOption = DEFAULT_DIR) -> None:
    """列出一個月的交易，包括被合併的，前面是編號。"""
    with _book(data_dir) as book:
        for t in book.store.month(book.month(month), everything=True):
            state = {
                "active": "",
                "duplicate": f"  （已併入 #{t.merged_into_id}）",
                "pending_review": "  （待確認）",
            }[t.status]
            typer.echo(_line(t) + state)


@app.command()
def split(
    number: Annotated[int, typer.Argument(help="被合併的交易編號，見 tw-book list")],
    data_dir: DirOption = DEFAULT_DIR,
) -> None:
    """合併錯了：把一筆拆回來單獨計算。"""
    with _book(data_dir) as book:
        with book.store.transaction():
            book.store.split(number)
        typer.echo(f"#{number} 已經單獨計算")


# --- review ---------------------------------------------------------------------------------------------------------


def _ask(question: str, choices: str) -> str:
    """One of the letters. Enter leaves the item for next time."""
    while True:
        answer = str(typer.prompt(question, default="", show_default=False)).strip().lower()
        if answer == "" or answer in choices.split():
            return answer


def _ask_category(names: list[str]) -> str | None:
    typer.echo("  " + "  ".join(f"{i} {n}" for i, n in enumerate(names, 1)))
    while True:
        answer = str(typer.prompt("  類別編號（Enter 略過）", default="", show_default=False)).strip()
        if not answer:
            return None
        if answer.isdecimal() and 1 <= int(answer) <= len(names):
            return names[int(answer) - 1]


def _enter(book: Book, item: Pending) -> bool:
    """Types in the transaction of a notice that no parser understands."""
    while True:
        try:
            date = str(typer.prompt("  日期（2026-12-01，可加時間；Enter 取消）", default="", show_default=False))
            if not date:
                return False
            when = parse_datetime_tw(date)
            cents = parse_amount("NT$" + str(typer.prompt("  金額（元）")).strip().removeprefix("NT$"))
            break
        except Exception as e:
            if isinstance(e, typer.Abort):
                raise
            typer.echo("  日期或金額看不懂，再試一次")
    name = mask_sensitive(str(typer.prompt("  商家")).strip())
    kind = _ask("  p 消費　r 退款　i 收入", "p r i") or "p"
    tx_type = {"p": TxType.PURCHASE, "r": TxType.REFUND, "i": TxType.TRANSFER_IN}[kind]
    p = ParsedTransaction(
        occurred_at=when.value,
        time_known=when.time_known,
        amount=cents if kind == "p" else -cents,
        merchant_raw=name,
        merchant_normalized=normalize_merchant(name),
        tx_type=tx_type,
        source_parser="manual",
        source_kind="notice",
        raw_hash=item.raw_hash,
        confidence=1.0,
    )
    outcome = book.store.add(p, *book.classifier().classify(p))
    book.store.resolve_pending(item.id)
    typer.echo("  已記帳" + {"merged": "，和既有的一筆合併", "suspect": "，可能和既有的一筆重複"}.get(outcome, ""))
    return True


@app.command()
def review(data_dir: DirOption = DEFAULT_DIR) -> None:
    """逐一處理待確認、可能重複和分不出類別的項目。每題按 Enter 就是下次再說。"""
    with _book(data_dir) as book:
        store = book.store
        for item in store.pending():
            typer.echo(f"\n{REASONS.get(item.reason, '解析時發生錯誤')}：\n{item.masked_snippet}")
            answer = _ask("e 自己輸入　d 不是交易，移除", "e d")
            with store.transaction():
                if answer == "e":
                    _enter(book, item)
                elif answer == "d":
                    store.resolve_pending(item.id)
        for t in store.waiting():
            typer.echo(f"\n解析結果不確定：\n  {_line(t)}")
            answer = _ask("y 正確，記帳　d 不要這筆", "y d")
            with store.transaction():
                if answer == "y":
                    store.confirm(t.id)
                elif answer == "d":
                    store.discard(t.id)
        for pair, a, b in store.suspects():
            typer.echo(f"\n可能是同一筆：\n  {_line(a)}\n  {_line(b)}")
            answer = _ask("s 同一筆，合併　t 是兩筆", "s t")
            if answer:
                with store.transaction():
                    store.decide_pair(pair, same=answer == "s")
        names = [n for n in book.user_rules.names if n != OTHER]
        done: set[int] = set()
        for t in store.uncategorized():
            if t.id in done:
                continue
            typer.echo(f"\n分不出類別：\n  {_line(t)}")
            if not (category := _ask_category(names)):
                continue
            with store.transaction():
                if typer.confirm(f"  以後「{t.merchant_raw}」都歸在{category}？", default=True):
                    before = {x.id for x in store.uncategorized()}
                    store.add_merchant_rule(t.merchant_normalized, category, "user_manual")
                    done |= before - {x.id for x in store.uncategorized()}
                store.set_category(t.id, category)
        left = _waiting(store) + len(store.suspects()) + len(store.uncategorized())
        typer.echo(f"\n還有 {left} 項沒處理" if left else "\n都處理完了")


# --- output ---------------------------------------------------------------------------------------------------------


@app.command("report")
def report_(
    out: Annotated[Path, typer.Option("--out", help="HTML 檔的位置")],
    month: MonthOption = None,
    data_dir: DirOption = DEFAULT_DIR,
) -> None:
    """產生一個月的離線 HTML 月報。"""
    with _book(data_dir) as book:
        name = book.month(month)
        rows = book.store.month(name)
        earlier = book.store.month(stats.previous(name))
        before = stats.of(stats.previous(name), earlier) if earlier else None
        _write(out, report.render(stats.of(name, rows), before, rows, _waiting(book.store)))


@app.command()
def export(
    out: Annotated[Path, typer.Option("--out", help="輸出檔案的位置")],
    format: Annotated[Literal["csv", "json"], typer.Option("--format")] = "csv",
    data_dir: DirOption = DEFAULT_DIR,
) -> None:
    """匯出全部交易，包括被合併的。"""
    with _book(data_dir) as book:
        rows = book.store.all()
        # Excel only reads UTF-8 correctly with this mark in front
        _write(out, "\ufeff" + table.to_csv(rows) if format == "csv" else table.to_json(rows))


def _write(path: Path, text: str) -> None:
    """Spending records, so the file is private like the book itself. Replaces an earlier export."""
    path = path.expanduser()
    if path.is_dir():
        raise BookError(f"{path} 是資料夾，請寫出檔名")
    if path.exists():
        path.unlink()
    write_private(path, text)
    typer.echo(f"已寫到 {path}")


def _backup_path(folder: Path, label: str = "") -> Path:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    stem = f"bookkeeping-{label}{datetime.now(TAIPEI):%Y%m%d-%H%M%S}"
    path, count = folder / f"{stem}.db", 1
    while path.exists():
        count += 1
        path = folder / f"{stem}-{count}.db"
    return path


@app.command()
def backup(
    out: Annotated[Path | None, typer.Option("--out", help="放備份的資料夾，預設是資料目錄裡的 backups")] = None,
    data_dir: DirOption = DEFAULT_DIR,
) -> None:
    """備份整本帳，檔名含日期時間。"""
    with _book(data_dir) as book:
        path = _backup_path(out.expanduser() if out else book.data.backups)
        book.store.backup(path)
        typer.echo(f"已備份到 {path}，內容檢查正常\n不包含 config.toml 和 rules.toml")
        if not out:
            typer.echo("備份和帳本在同一個磁碟，磁碟壞了會一起不見。可以用 --out 存到外接磁碟")


@app.command()
def restore(
    file: Annotated[Path, typer.Argument(help="tw-book backup 產生的檔案")],
    data_dir: DirOption = DEFAULT_DIR,
) -> None:
    """用備份取代現在的帳本。現在的帳本會先備份。"""
    if not file.expanduser().is_file():
        raise BookError(f"找不到檔案 {file}")
    data = DataDir(data_dir.expanduser())
    data.path.mkdir(mode=0o700, parents=True, exist_ok=True)
    aside = _backup_path(data.backups, "before-restore-")
    existed = restore_backup(file.expanduser(), data.db, data.part, aside)
    typer.echo(f"已還原 {file}")
    if existed:
        typer.echo(f"原本的帳本留在 {aside}")


@app.command()
def purge(
    all_: Annotated[bool, typer.Option("--all", help="刪除帳本、設定、規則和備份")] = False,
    data_dir: DirOption = DEFAULT_DIR,
) -> None:
    """永久刪除全部資料，包括資料目錄裡的備份。"""
    if not all_:
        raise BookError("要刪除全部資料，請加上 --all")
    data = DataDir(data_dir.expanduser())
    files = [f for f in data.files if f.exists()]
    if not files:
        typer.echo(f"{data.path} 沒有這個工具的資料")
        return
    typer.echo("會永久刪除：\n" + "\n".join(f"  {f}" for f in files))
    if typer.prompt("輸入 DELETE 確認", default="", show_default=False) != "DELETE":
        raise BookError("已取消，沒有刪除任何東西")
    for f in files:
        f.unlink()
    try:
        if data.backups.exists():
            data.backups.rmdir()
        data.path.rmdir()
    except OSError:
        typer.echo(f"{data.path} 裡還有其他檔案，資料夾留著")
    typer.echo(
        "已刪除。你自己匯出的檔案、月報、用 --out 存到別處的備份，以及系統備份（例如 Time Machine）裡的副本要自行處理"
    )


@rules_app.command("list")
def rules_list(data_dir: DirOption = DEFAULT_DIR) -> None:
    """列出記住的商家和 rules.toml 的規則。"""
    with _book(data_dir) as book:
        typer.echo("類別：" + "、".join(book.user_rules.names))
        for merchant, category in sorted(book.store.merchant_rules()):
            typer.echo(f"  {merchant} → {category}")
        for rule in book.user_rules.rule:
            typer.echo(f"  {'、'.join(rule.keywords)} → {rule.category}（rules.toml）")


@rules_app.command("add")
def rules_add(
    merchant: Annotated[str, typer.Argument(help="商家名稱或其中一段")],
    category: Annotated[str, typer.Argument(help="類別")],
    data_dir: DirOption = DEFAULT_DIR,
) -> None:
    """記住一個商家的類別，並套用到已經匯入的交易。"""
    with _book(data_dir) as book:
        if category not in book.user_rules.names:
            raise BookError(f"沒有「{category}」這個類別，可以用的有：{'、'.join(book.user_rules.names)}")
        if not (pattern := normalize_merchant(merchant)):
            raise BookError("商家名稱是空的")
        with book.store.transaction():
            changed = book.store.add_merchant_rule(pattern, category, "user_config")
        typer.echo(f"已記住 {merchant} → {category}，更新了 {changed} 筆")


def main() -> None:
    try:
        app()
    except BookError as e:
        typer.echo(f"錯誤：{e}", err=True)
        sys.exit(e.code)
    except (OSError, sqlite3.Error) as e:
        typer.echo(f"錯誤：{e}", err=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
