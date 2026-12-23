import email
import imaplib
import mailbox
import re
from email.policy import default

import pytest
from conftest import FIXTURES, fixture

from tw_bookkeeping.config import Imap
from tw_bookkeeping.importers import eml, imap, mbox
from tw_bookkeeping.models import BookError
from tw_bookkeeping.parsers import PARSERS


def test_all_kinds_at_once(store, load):
    s = load(*(fixture(n) for n in ("card_purchase", "card_settlement", "unknown", "account_debit_no_amount")))
    assert (s.messages, s.added, s.merged, s.pending) == (4, 1, 1, 2)
    assert {p.reason for p in store.pending()} == {"no_parser", "missing_field:amount"}
    batch = store.db.execute("SELECT * FROM import_batches").fetchone()
    assert tuple(batch)[1::2][0] == "eml" and batch["total_messages"] == 4 and batch["parsed_ok"] == 2


class Broken:
    name = "broken"
    sender_patterns = (".",)
    subject_patterns = (".",)
    body_patterns = (".",)

    def parse(self, msg):
        raise ValueError(f"secret {msg['Subject']}")


class Statement(Broken):
    """Two purchases in one message."""

    def parse(self, msg):
        (one,) = PARSERS[0].parse(msg)
        return [one, one.model_copy(update={"amount": 9900, "auth_code_hash": None})]


class Nothing(Broken):
    def parse(self, msg):
        return []


def test_a_broken_parser_does_not_stop_the_rest(store, load, capsys):
    s = load(fixture("card_purchase"), fixture("epayment"), parsers=[Broken()])
    assert (s.messages, s.pending) == (2, 2)
    assert {p.reason for p in store.pending()} == {"parser_error:ValueError"}
    assert "secret" not in capsys.readouterr().err


def test_statement(store, load):
    assert load(fixture("card_purchase"), parsers=[Statement()]).added == 2
    assert load(fixture("card_purchase"), parsers=[Statement()]).already_imported == 1
    load(fixture("epayment"), parsers=[Nothing()])
    assert store.pending()[0].reason == "nothing_found"


def undecodable(subject="交易通知"):
    msg = email.message_from_bytes(b"Content-Type: text/plain; charset=utf-8\n\n\xff\xff\xff", policy=default)
    msg["Subject"] = subject
    return msg


def test_mailbox(tmp_path, store, load):
    box = mailbox.mbox(tmp_path / "all.mbox")
    for name in ("card_purchase", "epayment", "unknown"):
        box.add((FIXTURES / f"fictional_{name}.eml").read_bytes())
    box.add(undecodable().as_bytes())
    box.add("From: friend@example.com\nSubject: 吃飯嗎\n\n這是私人信件\n".encode())
    box.close()
    s = load(*mbox.read(tmp_path / "all.mbox"), only_notices=True)
    assert (s.messages, s.added, s.pending, s.skipped) == (5, 2, 2, 1)
    assert "decode_error" in {p.reason for p in store.pending()}
    assert "私人信件".encode() not in store.path.read_bytes()

    # the same message is recognised in another container
    assert load(*eml.read(FIXTURES / "fictional_epayment.eml")).already_imported == 1

    folder = tmp_path / "Apple.mbox"
    folder.mkdir()
    (tmp_path / "all.mbox").rename(folder / "mbox")
    assert len(list(mbox.read(folder))) == 5


# --- IMAP -----------------------------------------------------------------------------------------------------------

SETTINGS = Imap(enabled=True, host="imap.example.com", username="reader", app_password="made-up-password")
KEYWORDS = ["消費通知", "交易完成"]

PLAIN = b'("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 200 6 NIL NIL NIL NIL)'
HTML = b'("TEXT" "HTML" ("CHARSET" "utf-8") NIL NIL "8BIT" 200 6 NIL NIL NIL NIL)'
PDF = (
    b'("APPLICATION" "PDF" ("NAME" "x (1).pdf") NIL NIL "BASE64" 9000 NIL ("ATTACHMENT" ("FILENAME" "x.pdf")) NIL NIL)'
)
TXT = b'("TEXT" "PLAIN" ("NAME" "a.txt") NIL NIL "7BIT" 9 1 NIL ("ATTACHMENT" ("FILENAME" "a.txt")) NIL NIL)'


@pytest.mark.parametrize(
    ("structure", "expected"),
    [
        (PLAIN, [("1", "text/plain")]),
        (b"(" + PLAIN + HTML + b' "ALTERNATIVE" ("BOUNDARY" "b") NIL NIL)', [("1", "text/plain"), ("2", "text/html")]),
        (
            b"(("
            + PLAIN
            + HTML
            + b' "ALTERNATIVE" ("BOUNDARY" "b") NIL NIL)'
            + PDF
            + TXT
            + b' "MIXED" ("B" "a") NIL NIL)',
            [("1.1", "text/plain"), ("1.2", "text/html")],
        ),
        (PDF, []),
    ],
)
def test_text_parts(structure, expected):
    assert imap.text_parts(imap._tree(structure)[0]) == expected


class Server:
    """Answers in the shapes imaplib returns, and keeps the commands."""

    def __init__(self, *messages, multipart=False):
        self.messages = {str(100 + i): m for i, m in enumerate(messages)}
        self.multipart = multipart
        self.commands = []

    def login(self, user, password):
        self.commands.append(("LOGIN",))

    def select(self, box, readonly):
        assert readonly
        return "OK", [b"3"]

    def logout(self):
        self.commands.append(("LOGOUT",))

    def uid(self, command, *args):
        self.commands.append((command, *args))
        if command == "SEARCH":
            return "OK", [" ".join(self.messages).encode()]
        uids, what = args
        data = []
        for number, uid in enumerate(uids.split(","), 1):
            head, _, body = self.messages[uid].partition(b"\n\n")
            if "HEADER.FIELDS" in what:
                data += [(f"{number} (UID {uid} BODY[HEADER.FIELDS (FROM SUBJECT DATE)] {{9}}".encode(), head), b")"]
            elif "BODYSTRUCTURE" in what:
                tree = b"(" + PLAIN + PDF + b' "MIXED" ("BOUNDARY" "b") NIL NIL)' if self.multipart else PLAIN
                data.append(f"{number} (UID {uid} BODYSTRUCTURE ".encode() + tree + b")")
            else:
                mime = b"Content-Type: text/plain; charset=utf-8\nContent-Transfer-Encoding: 8bit\n"
                kind = b"1.MIME" if self.multipart else b"HEADER"
                data += [
                    (f"{number} (UID {uid} BODY[1] {{9}}".encode(), body),
                    (b" BODY[" + kind + b"] {9}", mime if self.multipart else head),
                    b")",
                ]
        return "OK", data


def raw(name):
    return (FIXTURES / f"fictional_{name}.eml").read_bytes()


OTHER_MAIL = b"From: friend@example.com\nSubject: hello\n\nprivate"


@pytest.mark.parametrize("multipart", [False, True])
def test_reads_only_matching_text(store, load, multipart):
    server = Server(raw("card_purchase"), OTHER_MAIL, raw("epayment"), multipart=multipart)
    found = list(imap.read(SETTINGS, KEYWORDS, 35, lambda host: server))
    s = load(*found)
    assert (s.messages, s.added) == (2, 2)
    fetched = [c for c in server.commands if c[0] == "FETCH"]
    assert not any(c[1] == "101" for c in fetched)
    assert all("PEEK" in c[2] or c[2] == "(BODYSTRUCTURE)" for c in fetched)
    assert not any(re.search(r"BODY(\.PEEK)?\[(2|\])", c[2]) for c in fetched)
    assert {c[0] for c in server.commands} == {"LOGIN", "SEARCH", "FETCH", "LOGOUT"}
    # and the same notice from a file is recognised
    assert load(fixture("card_purchase")).already_imported == 1


def test_empty_mailbox():
    assert list(imap.read(SETTINGS, KEYWORDS, 35, lambda host: Server())) == []


def test_login_problems_never_show_the_password():
    calls = []

    def offline(host):
        calls.append(host)
        raise OSError("made-up-password")

    with pytest.raises(BookError) as e:
        list(imap.read(SETTINGS, KEYWORDS, 35, offline))
    assert len(calls) == 2 and "made-up-password" not in str(e.value)

    class Refuses(Server):
        def login(self, user, password):
            calls.append(user)
            raise imaplib.IMAP4.error(f"LOGIN {user} {password}")

    calls.clear()
    with pytest.raises(BookError) as e:
        list(imap.read(SETTINGS, KEYWORDS, 35, lambda host: Refuses()))
    assert len(calls) == 1 and "made-up-password" not in str(e.value)
    with pytest.raises(BookError, match="app_password"):
        list(imap.read(Imap(), KEYWORDS, 35, offline))


def test_password_from_the_environment(monkeypatch):
    used = []

    class Remembers(Server):
        def login(self, user, password):
            used.append(password)
            return super().login(user, password)

    settings = Imap(host="imap.example.com", username="reader", app_password_env="TW_BOOK_TEST")
    monkeypatch.delenv("TW_BOOK_TEST", raising=False)
    with pytest.raises(BookError, match="TW_BOOK_TEST"):
        list(imap.read(settings, KEYWORDS, 35, lambda host: Remembers()))
    monkeypatch.setenv("TW_BOOK_TEST", "made-up-password")
    list(imap.read(settings, KEYWORDS, 35, lambda host: Remembers()))
    assert used == ["made-up-password"]
    with pytest.raises(BookError, match="只能填一個"):
        settings.model_copy(update={"app_password": "x"}).password()
    # someone pasted the password itself
    with pytest.raises(BookError) as e:
        Imap(app_password_env="abcd efgh ijkl mnop").password()
    assert "abcd" not in str(e.value)


def test_connection_lost_midway():
    class Drops(Server):
        def uid(self, command, *args):
            return "NO", [None]

    with pytest.raises(BookError, match="中斷"):
        list(imap.read(SETTINGS, KEYWORDS, 35, lambda host: Drops()))
