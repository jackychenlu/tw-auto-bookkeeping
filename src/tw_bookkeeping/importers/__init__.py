"""Messages from any source go through the same steps: recognise, parse, categorise, compare, store."""

import sys
from collections.abc import Iterable, Sequence
from email.message import EmailMessage

from ..classify.rules import Classifier
from ..config import General
from ..masking import mask_sensitive, snippet
from ..models import ImportSummary, ParsedTransaction
from ..parsers import PARSERS
from ..parsers.base import DecodeError, MissingField, NotificationParser, can_parse, extract_text, raw_hash
from ..storage import Store


def _subject(msg: EmailMessage) -> str:
    return str(msg.get("Subject", ""))


def _parse(msg: EmailMessage, parsers: Sequence[NotificationParser]) -> tuple[list[ParsedTransaction], str]:
    """The transactions, or an empty list and the reason. A broken parser never stops the import."""
    try:
        extract_text(msg)
        known = [p for p in parsers if can_parse(p, msg)]
        for parser in known:
            if found := parser.parse(msg):
                return found, ""
        return [], "nothing_found" if known else "no_parser"
    except DecodeError:
        return [], "decode_error"
    except MissingField as e:
        return [], f"missing_field:{e.field}"
    except Exception as e:
        # the message of the error could quote the notice, so only its type is shown
        print(f"解析時發生錯誤：{type(e).__name__}（這封信列入待確認）", file=sys.stderr)
        return [], f"parser_error:{type(e).__name__}"


def import_messages(
    store: Store,
    messages: Iterable[EmailMessage],
    source: str,
    classifier: Classifier,
    settings: General,
    *,
    only_notices: bool = False,
    parsers: Sequence[NotificationParser] = PARSERS,
) -> ImportSummary:
    """Imports as one unit. With `only_notices`, messages whose subject has none of the keywords are left alone:
    a whole mailbox is mostly other people's letters."""
    s = ImportSummary()
    parsed = 0
    with store.transaction():
        for msg in messages:
            s.messages += 1
            if only_notices and not any(k in _subject(msg) for k in settings.subject_keywords):
                s.skipped += 1
                continue
            key = raw_hash(msg)
            if store.has_message(key):
                s.already_imported += 1
                continue
            found, reason = _parse(msg, parsers)
            if not found:
                try:
                    text = snippet(f"{_subject(msg)}\n{extract_text(msg)}")
                except DecodeError:
                    text = mask_sensitive(_subject(msg))
                s.pending += store.add_pending(text, key, reason)
                continue
            parsed += 1
            keep = snippet(extract_text(msg)) if settings.store_masked_raw else None
            for index, p in enumerate(found):
                # the importer's own hash, so that a parser cannot get the "already imported" check wrong
                p = p.model_copy(update={"raw_hash": key})
                category, origin = classifier.classify(p)
                outcome = store.add(p, category, origin, raw_index=index, masked_snippet=keep)
                s.added += outcome in ("added", "suspect")
                s.merged += outcome == "merged"
                s.suspected += outcome == "suspect"
                s.pending += outcome == "pending"
                s.uncategorized += outcome in ("added", "suspect") and origin == "default"
        store.add_batch(source, s.messages, parsed, s.merged, s.pending)
    if classifier.model:
        s.llm_unanswered = classifier.model.unanswered
    return s
