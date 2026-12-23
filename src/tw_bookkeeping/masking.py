"""Removes what must never be stored or shown. Every snippet, log line and merchant name goes through here."""

import re

SNIPPET_LENGTH = 500

_WIDE = {c: c - 0xFEE0 for c in (*range(0xFF10, 0xFF1A), *range(0xFF21, 0xFF3B), *range(0xFF41, 0xFF5B))}
_WIDE |= {ord("："): ":", ord("．"): ".", ord("＄"): "$", ord("／"): "/", ord("－"): "-", ord("　"): " "}
_WIDE |= {ord("＊"): "*", ord("＠"): "@"}


def half_width(text: str) -> str:
    """Full-width digits, letters and a few signs as ASCII, so one pattern catches both."""
    return text.translate(_WIDE)


_DATE = r"\d{2,4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[ T]+\d{1,2}:\d{2}(?::\d{2})?)?(?!\d)"
# ten or more digits or mask signs, however they are grouped
_NUMBER = r"(?<![\d*xX●•])(?:[\d*xX●•][ -]?){9,}[\d*xX●•]"
_DATE_OR_NUMBER = re.compile(rf"(?P<date>(?<!\d){_DATE})|(?P<number>{_NUMBER})")


def _number(match: re.Match[str]) -> str:
    if match["date"]:
        return match["date"]
    signs = re.sub(r"[ -]", "", match["number"])
    if not any(c.isdigit() for c in signs):
        return match["number"]
    if re.fullmatch(r"09\d{8}", signs):
        return "****"
    return "****" + signs[-4:] if signs[-4:].isdigit() else "****"


_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?:https?://|www\.)[^\s<>\"'，。）]+", re.I), "[連結]"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[電子郵件]"),
    # national id, and the old and new resident certificate numbers
    (re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Da-d1289]\d{8}(?!\d)"), "****"),
    (re.compile(r"((?:授權|驗證|認證|交易密)碼|OTP|密碼)(\s*(?:為|是)?\s*:?\s*)[A-Za-z0-9]{3,}", re.I), r"\1\2***"),
    (re.compile(r"((?:餘額|可用額度|信用額度)[^\d\n。]{0,12})[\d,]+(?:\.\d+)?"), r"\1***"),
    (re.compile(r"((?:親愛的|敬愛的|尊敬的)\s*)[^\s,，:。!！\n]+"), r"\1***"),
    (re.compile(r"((?:姓名|戶名|持卡人|收款人|付款人|受款人|匯款人)\s*:?\s*)[^\s,，。;；\n]+"), r"\1***"),
    (re.compile(r"[\u4e00-\u9fff○*]{1,4}\s?(先生|小姐|女士|君)(?=[\s,，:。您你!！]|$)"), r"***\1"),
    (re.compile(r"((?:地址|住址)\s*:?\s*)[^\n。]+"), r"\1***"),
]


def mask_sensitive(text: str) -> str:
    """Card and account numbers keep their last four digits; codes, ids, names, balances and links are removed."""
    text = half_width(text)
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return _DATE_OR_NUMBER.sub(_number, text)


def snippet(text: str) -> str:
    """A masked piece of a message for the user to look at. Masked before it is cut, so no number is cut in half."""
    lines = (" ".join(line.split()) for line in mask_sensitive(text).splitlines())
    return "\n".join(line for line in lines if line)[:SNIPPET_LENGTH]
