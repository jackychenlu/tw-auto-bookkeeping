"""Optional: reads notices from a mailbox. Off by default.

Only reads. The mailbox is opened read-only, subjects are fetched first, and only for matching messages are the
text parts fetched; attachments never are."""

import contextlib
import email
import imaplib
import re
import ssl
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.policy import default
from typing import Any

from ..config import Imap
from ..models import TAIPEI, BookError

HEADERS = "BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)]"
CHUNK = 100
ATTEMPTS = 2

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_TOKEN = re.compile(rb'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


def connect(host: str) -> imaplib.IMAP4:
    return imaplib.IMAP4_SSL(host, ssl_context=ssl.create_default_context(), timeout=30)


def _tree(data: bytes) -> list[Any]:
    """An IMAP list as nested Python lists."""
    stack: list[list[Any]] = [[]]
    for token in _TOKEN.findall(data):
        if token == b"(":
            stack.append([])
        elif token == b")":
            if len(stack) > 1:
                done = stack.pop()
                stack[-1].append(done)
        else:
            stack[-1].append(token.strip(b'"').decode("ascii", "replace"))
    return stack[0]


def text_parts(structure: list[Any], prefix: str = "") -> list[tuple[str, str]]:
    """The section number and kind of the text parts in a BODYSTRUCTURE that are not attachments."""
    if structure and isinstance(structure[0], list):
        found = []
        for number, part in enumerate((p for p in structure if isinstance(p, list) and p), 1):
            # after the parts come lists of parameters, which start with a name instead of a type
            if isinstance(part[0], list) or (len(part) >= 7 and isinstance(part[1], str)):
                found += text_parts(part, f"{prefix}{number}.")
        return found
    kind = "/".join(str(x).lower() for x in structure[:2])
    attached = any(isinstance(x, list) and x and str(x[0]).lower() == "attachment" for x in structure)
    return [(prefix.rstrip(".") or "1", kind)] if kind in ("text/plain", "text/html") and not attached else []


def _ok(answer: tuple[str, list[Any]]) -> list[Any]:
    if answer[0] != "OK":
        raise imaplib.IMAP4.error("the server refused the request")
    return answer[1]


def _literals(data: list[Any]) -> list[tuple[bytes, bytes]]:
    return [(x[0], x[1]) for x in data if isinstance(x, tuple)]


def _fetch(box: imaplib.IMAP4, uid: str, header: EmailMessage) -> EmailMessage | None:
    """The message rebuilt from its headers and its text."""
    raw = b" ".join(
        b"".join(x) if isinstance(x, tuple) else x for x in _ok(box.uid("FETCH", uid, "(BODYSTRUCTURE)")) if x
    )
    start = raw.find(b"BODYSTRUCTURE")
    if start < 0:
        return None
    tree = _tree(raw[start + len(b"BODYSTRUCTURE") :])
    parts = sorted(text_parts(tree[0]), key=lambda p: p[1] != "text/plain") if tree else []
    if not parts:
        return None
    section = parts[0][0]
    single = not isinstance(tree[0][0], list)
    mime = "HEADER" if single else f"{section}.MIME"
    data = _literals(_ok(box.uid("FETCH", uid, f"(BODY.PEEK[{mime}] BODY.PEEK[{section}])")))
    if len(data) < 2:
        return None
    # the server may answer in either order
    data.sort(key=lambda x: mime.encode() not in x[0].upper())
    part = email.message_from_bytes(data[0][1].rstrip() + b"\r\n\r\n" + data[1][1], policy=default)
    for name in ("From", "Subject", "Date"):
        del part[name]
        if header[name]:
            part[name] = header[name]
    return part


def read(
    settings: Imap,
    keywords: Sequence[str],
    days: int,
    connect: Callable[[str], imaplib.IMAP4] = connect,
) -> Iterator[EmailMessage]:
    password = settings.password()
    if not (settings.host and settings.username and password):
        raise BookError("config.toml 的 [imap] 要填 host、username，以及 app_password 或 app_password_env")
    box = _login(settings, password, connect)
    try:
        _ok(box.select("INBOX", readonly=True))
        since = datetime.now(TAIPEI) - timedelta(days=days)
        # searching for Chinese subjects depends on the server, so subjects are compared here
        found = _ok(box.uid("SEARCH", f"SINCE {since.day:02d}-{_MONTHS[since.month - 1]}-{since.year}"))
        uids = (found[0] or b"").decode().split()
        for start in range(0, len(uids), CHUNK):
            answer = _ok(box.uid("FETCH", ",".join(uids[start : start + CHUNK]), f"(UID {HEADERS})"))
            for about, raw in _literals(answer):
                uid = re.search(rb"UID (\d+)", about)
                header = email.message_from_bytes(raw, policy=default)
                wanted = any(k in str(header.get("Subject", "")) for k in keywords)
                if uid and wanted and (msg := _fetch(box, uid[1].decode(), header)):
                    yield msg
    except (imaplib.IMAP4.error, OSError) as e:
        raise BookError(f"讀取信箱時中斷：{type(e).__name__}", 1) from None
    finally:
        with contextlib.suppress(imaplib.IMAP4.error, OSError):
            box.logout()


def _login(settings: Imap, password: str, connect: Callable[[str], imaplib.IMAP4]) -> imaplib.IMAP4:
    """The errors of imaplib can quote the command, so they are never shown."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            box = connect(settings.host)
        except OSError as e:
            if attempt == ATTEMPTS:
                raise BookError(f"連不上 {settings.host}：{type(e).__name__}", 1) from None
            continue
        try:
            box.login(settings.username, password)
            return box
        except (imaplib.IMAP4.error, OSError, UnicodeEncodeError):
            # not tried again: repeated failures can lock the account
            raise BookError("登入信箱失敗。請檢查帳號，並確認用的是應用程式密碼而不是主密碼", 1) from None
    raise AssertionError
