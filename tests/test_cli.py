import os
import re
import sys

import pytest
from conftest import FIXTURES
from typer.testing import CliRunner

from tw_bookkeeping import __version__, cli
from tw_bookkeeping.config import DataDir, load_config
from tw_bookkeeping.importers import imap
from tw_bookkeeping.models import BookError


@pytest.fixture
def home(tmp_path):
    return tmp_path / "book"


@pytest.fixture
def run(home):
    def call(*args, input="", code=0):
        result = CliRunner().invoke(cli.app, [*args, "--data-dir", str(home)], input=input)
        if isinstance(result.exception, BookError):
            assert result.exception.code == code
            return str(result.exception)
        assert result.exit_code == code, result.output
        return result.output

    return call


def eml(*names):
    return [str(FIXTURES / f"fictional_{n}.eml") for n in names]


def test_whole_month(run, home, tmp_path):
    run("init")
    assert "已經在" in run("init")
    if os.name == "posix":
        assert home.stat().st_mode & 0o777 == 0o700
        assert all(f.stat().st_mode & 0o777 == 0o600 for f in home.iterdir())
    out = run("import", *eml("card_purchase", "card_settlement", "account_debit", "epayment", "unknown"))
    assert "合併重複 1 筆" in out
    out = run("summary", "--month", "2026-12")
    assert "支出 NT$1,475" in out and "居家  NT$1,200  81.3%" in out and "待確認 1 筆" in out
    assert "已併入 #" in run("list")
    assert "單獨計算" in run("split", "1")
    assert "支出 NT$1,660" in run("summary")

    page = tmp_path / "report.html"
    run("report", "--month", "2026-12", "--out", str(page))
    assert "NT$1,660" in page.read_text(encoding="utf-8")
    book = tmp_path / "book.csv"
    run("export", "--out", str(book))
    run("export", "--out", str(book))
    run("export", "--format", "json", "--out", str(tmp_path / "book.json"))
    if os.name == "posix":
        assert book.stat().st_mode & 0o777 == 0o600

    before = run("summary")
    run("purge", "--all", input="DELETE\n")
    assert not home.exists()
    assert "沒有這個工具的資料" in run("purge", "--all")
    run("init")
    assert "還原 4 筆" in run("import", str(book))
    # notices nobody understood are not transactions, so they are not exported
    assert run("summary").splitlines() == before.splitlines()[:-1]


def test_paste(run):
    run("init")
    text = "您的信用卡（末四碼 0000）於 2026/12/01 12:30 消費 NT$185，\n商家：範例咖啡店。\n授權碼：000000。虛構"
    assert "新增 1 筆" in run("paste", input=text)
    assert "以前匯入過" in run("paste", input=text)
    assert "沒有讀到" in run("paste", input=" ", code=2)


def test_review(run):
    run("init")
    run("import", *eml("account_debit_no_amount", "unknown", "epayment_no_date", "card_foreign_no_year"))
    run("paste", input="交易時間：2026-12-06 08:00\n商家：範例早餐\n金額：NT$90\n付款方式：虛構")
    run("paste", input="交易時間：2026-12-06 09:00\n商家：範例早餐\n金額：NT$90\n付款方式：虛構")
    assert "還有 5 項沒處理" in run("review", input="\n" * 9)
    answers = [
        "e", "很久以前", "1", "2026-12-05", "1,234", "範例水費", "p",  # typed in, once wrongly
        "d",  # not a transaction
        "y",  # the date was right
        "s",  # bought once
        "3", "y",  # 購物, remembered
    ]  # fmt: skip
    out = run("review", input="\n".join(answers) + "\n")
    assert "都處理完了" in out
    out = run("list")
    assert "範例水費  NT$1,234  居家" in out and "EXAMPLE STORE  USD 1,012.50  購物" in out
    assert "examplestore → 購物" in run("rules", "list")


def test_review_other_answers(run):
    run("init")
    run("import", *eml("account_debit_no_amount", "epayment_no_date"))
    out = run("review", input="e\n\nd\n")
    assert "還有 1 項" in out
    out = run("review", input="e\n2026-12-05\n50\n範例退費\nr\n\n")
    assert "-NT$50" in run("list")


def test_rules(run):
    run("init")
    run("import", *eml("epayment"))
    assert "更新了 1 筆" in run("rules", "add", "範例夜市", "娛樂")
    assert "娛樂" in run("summary")
    assert "可以用的有" in run("rules", "add", "範例", "沒有", code=2)
    assert "空的" in run("rules", "add", " ", "餐飲", code=2)


def test_mistakes(run, home, tmp_path):
    assert "tw-book init" in run("summary", code=2)
    run("init")
    assert "找不到檔案" in run("import", str(tmp_path / "none.eml"), code=2)
    other = tmp_path / "x.pdf"
    other.touch()
    assert "不支援" in run("import", str(other), code=2)
    assert "YYYY-MM" in run("summary", "--month", "12", code=2)
    assert "--all" in run("purge", code=2)
    assert "已取消" in run("purge", "--all", input="yes\n", code=2)
    assert (home / "bookkeeping.db").exists()
    assert "資料夾" in run("export", "--out", str(tmp_path), code=2)
    assert "沒有編號 1" in run("split", "1", code=2)


def test_purge_leaves_other_files(run, home):
    run("init")
    (home / "mine.txt").touch()
    assert "資料夾留著" in run("purge", "--all", input="DELETE\n")
    assert [f.name for f in home.iterdir()] == ["mine.txt"]


def configure(home, **changes):
    path = home / "config.toml"
    text = path.read_text(encoding="utf-8")
    for key, value in changes.items():
        text = re.sub(rf"(?m)^{key} = .*$", f"{key} = {value}", text)
    path.write_text(text, encoding="utf-8")


def test_imap(run, home, monkeypatch):
    run("init")
    assert "沒有啟用" in run("imap", code=2)
    configure(home, enabled="true", host='"imap.example.com"', username='"reader"', app_password='"made-up"')
    seen = []
    monkeypatch.setattr(imap, "read", lambda settings, keywords, days: seen.append((settings, days)) or iter(()))
    if os.name == "posix":
        (home / "config.toml").chmod(0o644)
        assert "chmod 600" in run("imap", code=2)
        (home / "config.toml").chmod(0o600)
    assert "已取消" in run("imap", input="no\n", code=2)
    assert seen == []
    assert "應用程式密碼" in run("imap", "--days", "7", input="yes\n")
    assert "應用程式密碼" not in run("imap")
    assert [days for _, days in seen] == [7, 35]
    config = load_config(DataDir(home))
    assert config.imap.confirmed and config.imap.app_password == "made-up"


def test_local_model_must_be_local(run, home):
    run("init")
    configure(home, llm_local_enabled="true", llm_local_endpoint='"https://api.example.com"')
    assert "只能是這台電腦" in run("import", *eml("epayment"), code=2)


def test_bad_config_does_not_show_values(run, home):
    run("init")
    configure(home, app_password="12345")
    message = run("summary", code=2)
    assert "imap.app_password" in message and "12345" not in message
    (home / "config.toml").write_text("[[", encoding="utf-8")
    assert "讀不懂" in run("summary", code=2)


def test_defaults_match_the_file(run, home):
    run("init")
    assert load_config(DataDir(home)) == load_config(DataDir(home / "none"))


def test_main(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(sys, "argv", ["tw-book", "summary", "--data-dir", str(tmp_path)])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code == 2 and "錯誤" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["tw-book", "--version"])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert not e.value.code and capsys.readouterr().out.strip() == __version__


def test_nothing_can_call_out():
    """No module but the mailbox reader and the loopback model client can open a connection."""
    source = FIXTURES.parents[1] / "src"
    for path in source.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        network = re.search(r"(?m)^\s*(import|from) (socket|http|urllib\.request|requests|httpx|imaplib|smtplib)", text)
        assert not network or path.name in ("imap.py", "llm_local.py"), path
