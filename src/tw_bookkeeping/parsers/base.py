"""The parser interface, and the tools parsers share for reading amounts, dates and merchant names."""

import hashlib
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Protocol

from ..masking import half_width
from ..models import TAIPEI, ParsedTransaction


class MissingField(Exception):
    """The message is the right kind, but a field that every transaction needs is not in it."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


class DecodeError(Exception):
    """The body cannot be read in any known encoding."""


class NotificationParser(Protocol):
    """Patterns are regular expressions. Senders are compared in lower case."""

    @property
    def name(self) -> str: ...
    @property
    def sender_patterns(self) -> Sequence[str]: ...
    @property
    def subject_patterns(self) -> Sequence[str]: ...
    @property
    def body_patterns(self) -> Sequence[str]: ...

    def parse(self, msg: EmailMessage) -> list[ParsedTransaction]:
        """The transactions in one message: several for a statement, none if nothing in it is a transaction.

        Raise MissingField when an amount or a date cannot be found; the importer puts the message up for review."""
        ...


def can_parse(parser: NotificationParser, msg: EmailMessage) -> bool:
    """By sender and subject; pasted text has neither and is recognised by its body."""

    def found(patterns: Sequence[str], text: str) -> bool:
        return any(re.search(p, text) for p in patterns)

    sender = str(msg.get("From", ""))
    if not sender:
        body = extract_text(msg)
        return all(re.search(p, body) for p in parser.body_patterns)
    return found(parser.sender_patterns, sender.lower()) and found(parser.subject_patterns, str(msg.get("Subject", "")))


# --- text -----------------------------------------------------------------------------------------------------------


class _Text(HTMLParser):
    BREAKS = frozenset({"br", "p", "div", "tr", "li", "table", "h1", "h2", "h3", "h4"})
    HIDDEN = frozenset({"style", "script", "head", "title"})

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.HIDDEN:
            self.hidden += 1
        elif tag in self.BREAKS:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.BREAKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def _decode(part: EmailMessage) -> str:
    payload = part.get_payload(decode=True)
    if not isinstance(payload, bytes):
        return ""
    # cp950 is Big5 as Windows and most Taiwanese senders write it
    for charset in (part.get_content_charset() or "utf-8", "utf-8", "cp950", "big5hkscs"):
        try:
            return payload.decode("cp950" if charset.lower() == "big5" else charset)
        except (UnicodeDecodeError, LookupError):
            continue
    raise DecodeError


def extract_text(msg: EmailMessage) -> str:
    """The plain text body, or the HTML body without its tags. Raises DecodeError."""
    part = msg.get_body(preferencelist=("plain", "html"))
    if not isinstance(part, EmailMessage):
        return ""
    text = _decode(part)
    if part.get_content_type() == "text/html":
        html = _Text()
        html.feed(text)
        text = "".join(html.parts)
    lines = (" ".join(line.split()) for line in half_width(text).splitlines())
    return "\n".join(line for line in lines if line)


def raw_hash(msg: EmailMessage) -> str:
    """Identifies a message by its date, subject and text, however it was stored or fetched."""
    try:
        body = extract_text(msg)
    except DecodeError:
        body = repr(msg.get_payload())
    text = "\n".join([str(msg.get("Date", "")), str(msg.get("Subject", "")), body])
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def message_date(msg: EmailMessage) -> datetime | None:
    try:
        return parsedate_to_datetime(str(msg["Date"])).astimezone(TAIPEI) if msg["Date"] else None
    except ValueError:
        return None


# --- fields ---------------------------------------------------------------------------------------------------------


_AMOUNT = r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?(?![\d.]*\d)(?!,\d)"
_CURRENCIES = {"NT$": "TWD", "NTD": "TWD", "新臺幣": "TWD", "新台幣": "TWD", "US$": "USD", "$": "TWD"}
_CODES = "TWD|NTD|USD|JPY|EUR|GBP|CNY|HKD|KRW|SGD|THB|AUD|NZD|CAD|CHF|MYR|VND|PHP|IDR|MOP|SEK"
_MONEY = re.compile(rf"(NT\$|US\$|新[臺台]幣|(?<![A-Z])(?:{_CODES})(?![A-Z])|\$)\s*{_AMOUNT}|{_AMOUNT}\s*元")


def parse_money(text: str) -> tuple[str, int]:
    """The first amount in the text as (currency, cents). Never goes through a float."""
    match = _MONEY.search(half_width(text))
    if not match:
        raise MissingField("amount")
    sign, whole, rest, whole_yuan, rest_yuan = match.groups()
    whole, rest = (whole, rest) if whole else (whole_yuan, rest_yuan)
    cents = int(whole.replace(",", "")) * 100 + int((rest or "").ljust(2, "0"))
    return _CURRENCIES.get(sign, sign) if sign else "TWD", cents


def parse_amount(text: str) -> int:
    """The first amount in the text, in cents."""
    return parse_money(text)[1]


@dataclass(frozen=True)
class When:
    value: datetime
    time_known: bool
    confidence: float


_FULL = re.compile(r"(?<!\d)(\d{4}|1\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})(?!\d)\s*日?")
_SHORT = re.compile(r"(?<![\d/])(\d{1,2})\s*[/月]\s*(\d{1,2})(?![\d/])\s*日?")
_TIME = re.compile(r"(上午|下午|晚上|中午|AM|PM)?\s*(?<!\d)([01]?\d|2[0-3])\s*[:時]\s*([0-5]\d)(?!\d)", re.I)


def parse_datetime_tw(text: str, sent: datetime | None = None) -> When:
    """The first date in the text, with the time that follows it.

    A date without a year gets the latest year that is not after the message was sent, and less confidence.
    A date without a time is midnight with `time_known` False. Without any date the day the message was sent
    is used, with a confidence so low that the transaction waits for the user."""
    text = half_width(text)
    if full := _FULL.search(text):
        year, month, day = (int(g) for g in full.groups())
        year, end, confidence = year + 1911 if year < 1000 else year, full.end(), 1.0
    elif sent and (short := _SHORT.search(text)):
        month, day = (int(g) for g in short.groups())
        # one day of slack: the notice may be sent from a server whose clock is behind
        later = (month, day) > ((sent + timedelta(days=1)).month, (sent + timedelta(days=1)).day)
        year, end, confidence = (sent + timedelta(days=1)).year - later, short.end(), 0.8
    elif sent:
        return When(sent.replace(hour=0, minute=0, second=0, microsecond=0), False, 0.5)
    else:
        raise MissingField("date")

    hour, minute, time_known = 0, 0, False
    if time := _TIME.match(text[end:].lstrip(" T(（,，")):
        half, hour, minute = (time[1] or "").upper(), int(time[2]), int(time[3])
        if half in ("下午", "晚上", "PM", "中午") and hour < 11:
            hour += 12
        elif half in ("下午", "晚上", "PM") and hour == 11:
            hour = 23
        elif half in ("上午", "AM") and hour == 12:
            hour = 0
        time_known = True
    try:
        return When(datetime(year, month, day, hour, minute, tzinfo=TAIPEI), time_known, confidence)
    except ValueError:
        raise MissingField("date") from None


_BRANCH = re.compile(
    r"\s*\([^()]*(?:店|分行|門市|分公司|館)\)$"
    r"|\s*[-–—_]\s*[\u4e00-\u9fff][^-–—_]*(?:店|分行|門市|分公司|館)$"
    r"|\s+[^\s()]+(?:分店|分行|門市|分公司)$"
)


def normalize_merchant(name: str) -> str:
    """The name for comparing and for the category rules: half width, lower case, no spaces, no branch."""
    name = unicodedata.normalize("NFKC", name).strip()
    shorter = _BRANCH.sub("", name)
    return re.sub(r"\s+", "", shorter or name).lower()


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def first(pattern: str, text: str) -> str | None:
    """The first group of the first match, trimmed."""
    match = re.search(pattern, text)
    return match[1].strip() if match else None
