"""The only module that touches the database."""

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, fields
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from .dedupe import PRIORITY, SUSPECT_DAYS, Group, decide, fingerprint
from .models import LOW_CONFIDENCE, TAIPEI, BookError, ParsedTransaction, Transaction, TxType

SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE transactions (
    id INTEGER PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    time_known INTEGER NOT NULL DEFAULT 1,
    amount_cents INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'TWD',
    amount_twd_cents INTEGER,
    merchant_raw TEXT NOT NULL,
    merchant_normalized TEXT NOT NULL,
    card_last4 TEXT,
    account_last4 TEXT,
    tx_type TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '其他',
    category_source TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    auth_code_hash TEXT,
    source_parser TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    raw_hash TEXT NOT NULL,
    raw_index INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    merged_into_id INTEGER REFERENCES transactions(id),
    user_locked INTEGER NOT NULL DEFAULT 0,
    masked_snippet TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (raw_hash, raw_index)
);
CREATE INDEX idx_tx_occurred ON transactions(occurred_at);
CREATE INDEX idx_tx_fingerprint ON transactions(fingerprint);
CREATE INDEX idx_tx_status ON transactions(status);
CREATE INDEX idx_tx_merged ON transactions(merged_into_id);

CREATE TABLE import_batches (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    total_messages INTEGER NOT NULL,
    parsed_ok INTEGER NOT NULL,
    duplicates_merged INTEGER NOT NULL,
    pending_review INTEGER NOT NULL
);

CREATE TABLE pending_reviews (
    id INTEGER PRIMARY KEY,
    masked_snippet TEXT NOT NULL,
    raw_hash TEXT NOT NULL UNIQUE,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE suspected_pairs (
    id INTEGER PRIMARY KEY,
    a_id INTEGER NOT NULL REFERENCES transactions(id),
    b_id INTEGER NOT NULL REFERENCES transactions(id),
    created_at TEXT NOT NULL,
    decision TEXT
);

CREATE TABLE merchant_rules (
    id INTEGER PRIMARY KEY,
    merchant_pattern TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    origin TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

TABLES = set(re.findall(r"CREATE TABLE (\w+)", SCHEMA))

Outcome = Literal["added", "merged", "suspect", "pending", "already_imported"]


@dataclass(frozen=True)
class Pending:
    id: int
    masked_snippet: str
    raw_hash: str
    reason: str


def _now() -> str:
    return datetime.now(TAIPEI).isoformat(timespec="seconds")


def _transaction(row: sqlite3.Row) -> Transaction:
    values: dict[str, Any] = {f.name: row[f.name] for f in fields(Transaction)}
    values |= {
        "occurred_at": datetime.fromisoformat(row["occurred_at"]),
        "time_known": bool(row["time_known"]),
        "tx_type": TxType(row["tx_type"]),
        "user_locked": bool(row["user_locked"]),
    }
    return Transaction(**values)


def _copy(source: sqlite3.Connection, target: Path, name: Path) -> None:
    """A checked copy that only its owner can read. When the source is no good, no file is left behind."""
    os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        with closing(sqlite3.connect(target)) as db:
            source.backup(db)
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BookError(f"{name} 已經損毀", 1)
            if not {r[0] for r in db.execute("SELECT name FROM sqlite_master")} >= TABLES:
                raise BookError(f"{name} 不是這個工具的帳本")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version != SCHEMA_VERSION:
                raise BookError(f"{name} 的版本是 {version}，這個程式需要 {SCHEMA_VERSION}")
    except BaseException as e:
        target.unlink()
        if isinstance(e, sqlite3.DatabaseError):
            raise BookError(f"{name} 讀不出來，可能已經損毀（{e}）", 1) from e
        raise


def restore_backup(backup: Path, path: Path, part: Path, aside: Path) -> bool:
    """Puts a backup in place of the book at `path`; what was there is kept as `aside`. Returns whether there was
    a book. The backup is copied to `part` and checked first, so a bad one changes nothing."""
    try:
        source = sqlite3.connect(f"{backup.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    except sqlite3.DatabaseError as e:
        raise BookError(f"讀不到 {backup}（{e}）") from e
    part.unlink(missing_ok=True)  # left by a run that was interrupted
    with closing(source):
        _copy(source, part, backup)
    existed = path.exists()
    try:
        if existed:
            _set_aside(path, aside)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)
    return existed


def _set_aside(path: Path, aside: Path) -> None:
    try:
        store = Store(path)
        with closing(store):
            store.backup(aside)
    except BookError as e:
        if "locked" in str(e.__cause__):
            raise BookError("帳本正被其他程式使用，請先關掉再還原", 1) from e
        # a damaged book cannot be copied through SQLite. Its journal belongs to it and must not meet the new book
        for suffix in ("", "-journal", "-wal", "-shm"):
            if (file := Path(f"{path}{suffix}")).exists():
                os.replace(file, f"{aside}{suffix}")


class Store:
    def __init__(self, path: Path) -> None:
        if not path.exists():
            raise BookError(f"找不到帳本 {path}，請先執行 tw-book init")
        self.path = path
        try:
            self.db = sqlite3.connect(path, isolation_level=None, timeout=5)
            self.db.row_factory = sqlite3.Row
            # deleted snippets are overwritten, not only unlinked
            self.db.executescript("PRAGMA foreign_keys = ON; PRAGMA secure_delete = ON;")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.DatabaseError as e:
            raise BookError(
                f"帳本打不開（{e}）。可能損毀，或正被其他程式使用。"
                f"請先把 {path} 複製一份，再用 tw-book restore 還原之前的備份",
                1,
            ) from e
        if version != SCHEMA_VERSION:
            self.db.close()
            raise BookError(f"帳本的版本是 {version}，這個程式需要 {SCHEMA_VERSION}", 1)

    @classmethod
    def create(cls, path: Path) -> "Store":
        """A new, empty book that only its owner can read. An existing file is never touched."""
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        db = sqlite3.connect(path)
        db.executescript(f"BEGIN; {SCHEMA} PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;")
        db.execute("INSERT INTO meta VALUES ('salt', ?)", (secrets.token_hex(32),))
        db.commit()
        db.close()
        return cls(path)

    def close(self) -> None:
        self.db.close()

    def backup(self, target: Path) -> None:
        """Writes a checked copy. Raises FileExistsError rather than overwrite."""
        _copy(self.db, target, self.path)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All or nothing."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    # --- reading ----------------------------------------------------------------------------------------------------

    def _select(self, where: str, args: Sequence[object] = ()) -> list[Transaction]:
        rows = self.db.execute(f"SELECT * FROM transactions WHERE {where} ORDER BY occurred_at, id", args)
        return [_transaction(r) for r in rows]

    def get(self, id_: int) -> Transaction:
        rows = self._select("id = ?", (id_,))
        if not rows:
            raise BookError(f"沒有編號 {id_} 的交易")
        return rows[0]

    def all(self) -> list[Transaction]:
        return self._select("1")

    def month(self, month: str, *, everything: bool = False) -> list[Transaction]:
        """The transactions of YYYY-MM that count, or with `everything` the merged and waiting ones too."""
        status = "1" if everything else "status = 'active'"
        return self._select(f"substr(occurred_at, 1, 7) = ? AND {status}", (month,))

    def latest_month(self) -> str | None:
        row = self.db.execute("SELECT max(substr(occurred_at, 1, 7)) FROM transactions WHERE status = 'active'")
        value = row.fetchone()[0]
        return str(value) if value else None

    def waiting(self) -> list[Transaction]:
        return self._select("status = 'pending_review'")

    def uncategorized(self) -> list[Transaction]:
        return self._select("status = 'active' AND category_source = 'default' AND user_locked = 0")

    def pending(self) -> list[Pending]:
        rows = self.db.execute("SELECT * FROM pending_reviews WHERE resolved_at IS NULL ORDER BY id")
        return [Pending(r["id"], r["masked_snippet"], r["raw_hash"], r["reason"]) for r in rows]

    def suspects(self) -> list[tuple[int, Transaction, Transaction]]:
        rows = self.db.execute(
            "SELECT p.id, p.a_id, p.b_id FROM suspected_pairs p"
            " JOIN transactions a ON a.id = p.a_id JOIN transactions b ON b.id = p.b_id"
            " WHERE p.decision IS NULL AND a.status != 'duplicate' AND b.status != 'duplicate' ORDER BY p.id"
        ).fetchall()
        return [(r["id"], self.get(r["a_id"]), self.get(r["b_id"])) for r in rows]

    def merchant_rules(self) -> list[tuple[str, str]]:
        rows = self.db.execute("SELECT merchant_pattern, category FROM merchant_rules")
        return [(r[0], r[1]) for r in rows]

    # --- adding -----------------------------------------------------------------------------------------------------

    def _keyed(self, code_hash: str | None) -> str | None:
        """Approval codes have a million possible values, so a plain hash of one could be looked up."""
        if code_hash is None:
            return None
        salt = self.db.execute("SELECT value FROM meta WHERE key = 'salt'").fetchone()[0]
        return hmac.new(bytes.fromhex(salt), code_hash.encode(), hashlib.sha256).hexdigest()

    def _groups(self, p: ParsedTransaction) -> list[Group]:
        def near(days: int) -> str:
            return f"{p.occurred_at + timedelta(days=days):%Y-%m-%d}"

        mains = self._select(
            "amount_cents = ? AND tx_type = ? AND status != 'duplicate' AND id IN ("
            " SELECT coalesce(merged_into_id, id) FROM transactions"
            " WHERE amount_cents = ? AND substr(occurred_at, 1, 10) BETWEEN ? AND ?)",
            (p.amount, p.tx_type, p.amount, near(-SUSPECT_DAYS), near(SUSPECT_DAYS)),
        )
        return [Group(m, [m, *self._select("merged_into_id = ?", (m.id,))]) for m in mains]

    def has_message(self, raw_hash: str) -> bool:
        query = "SELECT 1 FROM transactions WHERE raw_hash = ? UNION SELECT 1 FROM pending_reviews WHERE raw_hash = ?"
        return self.db.execute(query, (raw_hash, raw_hash)).fetchone() is not None

    def add(
        self,
        p: ParsedTransaction,
        category: str,
        category_source: str,
        *,
        raw_index: int = 0,
        masked_snippet: str | None = None,
    ) -> Outcome:
        if self.db.execute(
            "SELECT 1 FROM transactions WHERE raw_hash = ? AND raw_index = ?", (p.raw_hash, raw_index)
        ).fetchone():
            return "already_imported"

        auth = self._keyed(p.auth_code_hash)
        decision = decide(p, auth, self._groups(p))
        waits = p.confidence < LOW_CONFIDENCE
        now = _now()
        id_ = self._insert(
            {
                "occurred_at": p.occurred_at.isoformat(timespec="seconds"),
                "time_known": p.time_known,
                "amount_cents": p.amount,
                "currency": p.currency,
                "amount_twd_cents": p.amount_twd,
                "merchant_raw": p.merchant_raw,
                "merchant_normalized": p.merchant_normalized,
                "card_last4": p.card_last4,
                "account_last4": p.account_last4,
                "tx_type": p.tx_type.value,
                "category": category,
                "category_source": category_source,
                "fingerprint": fingerprint(p.occurred_at, p.amount, p.merchant_normalized, p.last4),
                "auth_code_hash": auth,
                "source_parser": p.source_parser,
                "source_kind": p.source_kind,
                "raw_hash": p.raw_hash,
                "raw_index": raw_index,
                "status": "pending_review" if waits else "active",
                "masked_snippet": masked_snippet,
                "created_at": now,
                "updated_at": now,
            }
        )
        if decision.kind == "same" and decision.group:
            self._merge(self.get(id_), decision.group.main)
            return "merged"
        if decision.kind == "suspect" and decision.group:
            self.db.execute(
                "INSERT INTO suspected_pairs (a_id, b_id, created_at) VALUES (?, ?, ?)",
                (decision.group.main.id, id_, now),
            )
            return "suspect"
        return "pending" if waits else "added"

    def _insert(self, values: dict[str, object]) -> int:
        names = ", ".join(values)
        marks = ", ".join("?" * len(values))
        cursor = self.db.execute(f"INSERT INTO transactions ({names}) VALUES ({marks})", list(values.values()))
        assert cursor.lastrowid is not None
        return cursor.lastrowid

    def _merge(self, new: Transaction, old: Transaction, *, lock: bool = False) -> int:
        """Joins two groups. The notice with the higher priority leads and takes over what the user decided."""
        main, other = (new, old) if PRIORITY[new.source_kind] > PRIORITY[old.source_kind] else (old, new)
        keep = other if other.user_locked and not main.user_locked else main
        if keep is main and main.category_source == "default" and other.category_source != "default":
            keep = other
        status = "active" if "active" in (main.status, other.status) else main.status
        now = _now()
        self.db.execute(
            "UPDATE transactions SET category = ?, category_source = ?, user_locked = ?, status = ?,"
            " amount_twd_cents = coalesce(amount_twd_cents, ?), updated_at = ? WHERE id = ?",
            (
                keep.category,
                keep.category_source,
                main.user_locked or other.user_locked or lock,
                status,
                other.amount_twd_cents,
                now,
                main.id,
            ),
        )
        self.db.execute(
            "UPDATE transactions SET status = 'duplicate', merged_into_id = ?, updated_at = ?"
            " WHERE id = ? OR merged_into_id = ?",
            (main.id, now, other.id, other.id),
        )
        return main.id

    def add_pending(self, masked_snippet: str, raw_hash: str, reason: str) -> bool:
        """False when the same message is already waiting or was dealt with."""
        cursor = self.db.execute(
            "INSERT OR IGNORE INTO pending_reviews (masked_snippet, raw_hash, reason, created_at) VALUES (?, ?, ?, ?)",
            (masked_snippet, raw_hash, reason, _now()),
        )
        return cursor.rowcount == 1

    def add_batch(self, source: str, messages: int, parsed: int, merged: int, pending: int) -> None:
        self.db.execute(
            "INSERT INTO import_batches (source, imported_at, total_messages, parsed_ok, duplicates_merged,"
            " pending_review) VALUES (?, ?, ?, ?, ?, ?)",
            (source, _now(), messages, parsed, merged, pending),
        )

    # --- what the user decides --------------------------------------------------------------------------------------

    def set_category(self, id_: int, category: str) -> None:
        self.get(id_)
        self.db.execute(
            "UPDATE transactions SET category = ?, category_source = 'manual', user_locked = 1, updated_at = ?"
            " WHERE id = ?",
            (category, _now(), id_),
        )

    def add_merchant_rule(self, pattern: str, category: str, origin: str) -> int:
        """Remembers a merchant and applies it to what is already in the book. Returns how many changed."""
        now = _now()
        self.db.execute(
            "INSERT INTO merchant_rules (merchant_pattern, category, origin, created_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (merchant_pattern) DO UPDATE SET category = excluded.category, origin = excluded.origin",
            (pattern, category, origin, now),
        )
        cursor = self.db.execute(
            "UPDATE transactions SET category = ?, category_source = 'manual', updated_at = ?"
            " WHERE instr(merchant_normalized, ?) > 0 AND user_locked = 0 AND tx_type != 'transfer_in'",
            (category, now, pattern),
        )
        return cursor.rowcount

    def confirm(self, id_: int) -> None:
        """A transaction the parser was not sure about counts from now on."""
        self.db.execute(
            "UPDATE transactions SET status = 'active', masked_snippet = NULL, updated_at = ?"
            " WHERE id = ? AND status = 'pending_review'",
            (_now(), id_),
        )

    def discard(self, id_: int) -> None:
        """Deletes a waiting transaction. The message counts as dealt with, so importing it again changes nothing."""
        tx = self.get(id_)
        if tx.status != "pending_review":
            raise BookError(f"編號 {id_} 不是待確認的交易")
        self.db.execute("DELETE FROM suspected_pairs WHERE a_id = ? OR b_id = ?", (id_, id_))
        self.db.execute(
            "UPDATE transactions SET merged_into_id = NULL, status = 'pending_review' WHERE merged_into_id = ?", (id_,)
        )
        self.db.execute("DELETE FROM transactions WHERE id = ?", (id_,))
        self.add_pending("", tx.raw_hash, "discarded")
        self.db.execute("UPDATE pending_reviews SET resolved_at = ? WHERE raw_hash = ?", (_now(), tx.raw_hash))

    def resolve_pending(self, id_: int) -> None:
        """The snippet is deleted with the question; the hash stays, so the message is not asked about again."""
        self.db.execute("UPDATE pending_reviews SET resolved_at = ?, masked_snippet = '' WHERE id = ?", (_now(), id_))

    def decide_pair(self, pair_id: int, *, same: bool) -> None:
        row = self.db.execute("SELECT a_id, b_id FROM suspected_pairs WHERE id = ?", (pair_id,)).fetchone()
        if same:
            self._merge(self.get(row["b_id"]), self.get(row["a_id"]), lock=True)
        else:
            self.db.execute("UPDATE transactions SET user_locked = 1 WHERE id IN (?, ?)", (row["a_id"], row["b_id"]))
        self.db.execute(
            "UPDATE suspected_pairs SET decision = ? WHERE id = ?", ("same" if same else "separate", pair_id)
        )

    def split(self, id_: int) -> None:
        """Takes a merged notice out again: it was a purchase of its own."""
        tx = self.get(id_)
        if tx.status != "duplicate":
            raise BookError(f"編號 {id_} 沒有被合併，不需要拆開")
        self.db.execute(
            "UPDATE transactions SET status = 'active', merged_into_id = NULL, user_locked = 1, updated_at = ?"
            " WHERE id = ?",
            (_now(), id_),
        )

    # --- moving a book ----------------------------------------------------------------------------------------------

    def restore(self, rows: Sequence[dict[str, object]]) -> tuple[int, int]:
        """Puts exported rows back as they were. Returns how many were added and how many were already here."""
        ids: dict[object, int] = {}
        links: list[tuple[int, object]] = []
        added = 0
        for row in rows:
            values = dict(row)
            old_id, parent = values.pop("id"), values.pop("merged_into_id")
            known = self.db.execute(
                "SELECT id FROM transactions WHERE raw_hash = ? AND raw_index = ?",
                (values["raw_hash"], values["raw_index"]),
            ).fetchone()
            if known:
                ids[old_id] = known["id"]
                continue
            now = _now()
            ids[old_id] = self._insert(values | {"created_at": now, "updated_at": now})
            added += 1
            if parent is not None:
                links.append((ids[old_id], parent))
        for id_, parent in links:
            if parent not in ids:
                raise BookError(f"匯入檔不完整：找不到編號 {parent} 的交易")
            self.db.execute("UPDATE transactions SET merged_into_id = ? WHERE id = ?", (ids[parent], id_))
        return added, len(rows) - added
