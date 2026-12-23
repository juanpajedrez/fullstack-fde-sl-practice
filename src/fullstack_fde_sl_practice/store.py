"""SQLite storage for quotes and the append-only audit log."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .models import AuditEntry, Quote, State

SCHEMA = """
CREATE TABLE IF NOT EXISTS quotes (
    seq         INTEGER PRIMARY KEY,
    draft_id    TEXT NOT NULL UNIQUE,
    draft_hash  TEXT NOT NULL,
    rfq_id      TEXT NOT NULL,
    lines_key   TEXT NOT NULL,
    received_at REAL NOT NULL,
    state       TEXT NOT NULL,
    quote       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS quotes_duplicate ON quotes (rfq_id, lines_key);
CREATE TABLE IF NOT EXISTS audit_log (
    id       INTEGER PRIMARY KEY,
    at       TEXT NOT NULL,
    actor    TEXT NOT NULL,
    action   TEXT NOT NULL,
    quote_id TEXT,
    before   TEXT,
    after    TEXT,
    comment  TEXT
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;
"""


def _json(value: dict | None) -> str | None:
    return None if value is None else json.dumps(value)


def _quote(row: sqlite3.Row) -> Quote:
    # The state column is the only part that changes after processing.
    return Quote.model_validate(json.loads(row["quote"]) | {"state": row["state"]})


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """One connection and one transaction: commits on success, rolls back on error."""
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def add(self, quote: Quote, draft_hash: str, lines_key: str, entries: list[AuditEntry]) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO quotes (draft_id, draft_hash, rfq_id, lines_key, received_at, state,"
                " quote) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    quote.draft_id,
                    draft_hash,
                    quote.rfq_id,
                    lines_key,
                    quote.created_at.timestamp(),
                    quote.state,
                    quote.model_dump_json(),
                ),
            )
            for entry in entries:
                self._audit(db, entry)

    def get(self, draft_id: str) -> Quote | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM quotes WHERE draft_id = ?", (draft_id,)).fetchone()
        return _quote(row) if row else None

    def draft_hash(self, draft_id: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT draft_hash FROM quotes WHERE draft_id = ?", (draft_id,)
            ).fetchone()
        return row["draft_hash"] if row else None

    def all(self) -> list[Quote]:
        with self._connect() as db:
            return [_quote(row) for row in db.execute("SELECT * FROM quotes ORDER BY seq")]

    def find_original(
        self, rfq_id: str, lines_key: str, received_at: datetime, window_hours: float
    ) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT draft_id FROM quotes WHERE rfq_id = ? AND lines_key = ? AND state != ?"
                " AND ABS(received_at - ?) <= ? ORDER BY seq LIMIT 1",
                (rfq_id, lines_key, State.DUPLICATE, received_at.timestamp(), window_hours * 3600),
            ).fetchone()
        return row["draft_id"] if row else None

    def transition(self, draft_id: str, old: State, new: State, entry: AuditEntry) -> bool:
        """Change state and log it together. False if someone else got there first."""
        with self._connect() as db:
            updated = db.execute(
                "UPDATE quotes SET state = ? WHERE draft_id = ? AND state = ?",
                (new, draft_id, old),
            ).rowcount
            if updated:
                self._audit(db, entry)
        return bool(updated)

    def add_audit(self, entry: AuditEntry) -> None:
        with self._connect() as db:
            self._audit(db, entry)

    def audit(self, quote_id: str) -> list[AuditEntry]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM audit_log WHERE quote_id = ? ORDER BY id", (quote_id,)
            ).fetchall()
        return [
            AuditEntry(
                at=datetime.fromisoformat(r["at"]),
                actor=r["actor"],
                action=r["action"],
                quote_id=r["quote_id"],
                before=json.loads(r["before"]) if r["before"] else None,
                after=json.loads(r["after"]) if r["after"] else None,
                comment=r["comment"],
            )
            for r in rows
        ]

    @staticmethod
    def _audit(db: sqlite3.Connection, e: AuditEntry) -> None:
        db.execute(
            "INSERT INTO audit_log (at, actor, action, quote_id, before, after, comment)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                e.at.isoformat(),
                e.actor,
                e.action,
                e.quote_id,
                _json(e.before),
                _json(e.after),
                e.comment,
            ),
        )
