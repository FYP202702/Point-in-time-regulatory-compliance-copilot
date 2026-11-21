"""
Database connection: one small class that speaks to SQLite or PostgreSQL.

Why both:
  * SQLite needs no server: one file, perfect for development, tests and the
    week 1 gate.
  * PostgreSQL is what the deployed system should use (Tony's backend, several
    processes, backups). The schema and queries are written in the subset of
    SQL both understand, so switching is a change of COPILOT_DB_URL only.

Rules the rest of the package follows so both engines work:
  * placeholders are written "?"; this class converts them to "%s" for PostgreSQL
  * dates are TEXT "YYYY-MM-DD" (sorts correctly as text in both engines)
  * ids are TEXT built by our code (no AUTOINCREMENT / SERIAL differences)
  * upserts use "INSERT ... ON CONFLICT (...) DO UPDATE SET x = excluded.x",
    supported by SQLite >= 3.24 and PostgreSQL >= 9.5
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence


class DatabaseError(RuntimeError):
    pass


class Database:
    def __init__(self, url: str):
        self.url = url
        if url.startswith("sqlite:///"):
            self.kind = "sqlite"
            path = url[len("sqlite:///"):]
            if path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            if path != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL")   # readers don't block the ingester
        elif url.startswith(("postgresql://", "postgres://")):
            self.kind = "postgres"
            try:
                import psycopg  # type: ignore
                from psycopg.rows import dict_row  # type: ignore
            except ImportError as exc:  # pragma: no cover - depends on environment
                raise DatabaseError("PostgreSQL URL given but psycopg is not installed: pip install 'psycopg[binary]'") from exc
            self._conn = psycopg.connect(url, row_factory=dict_row, autocommit=False)
        else:
            raise DatabaseError(f"Unsupported COPILOT_DB_URL '{url}'. Use sqlite:///path or postgresql://...")
        self._in_tx = False

    # ------------------------------------------------------------------ core
    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.kind == "postgres" else sql

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        cur = self._conn.cursor()
        cur.execute(self._sql(sql), tuple(params))
        n = cur.rowcount
        if not self._in_tx:
            self._conn.commit()
        return n

    def executemany(self, sql: str, rows: list[Sequence[Any]]) -> None:
        if not rows:
            return
        cur = self._conn.cursor()
        cur.executemany(self._sql(sql), [tuple(r) for r in rows])
        if not self._in_tx:
            self._conn.commit()

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        cur = self._conn.cursor()
        cur.execute(self._sql(sql), tuple(params))
        rows = [dict(r) for r in cur.fetchall()]
        if self.kind == "postgres" and not self._in_tx:
            self._conn.commit()   # psycopg opens a transaction even for SELECT; don't leave it idle
        return rows

    def one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        row = self.one(sql, params)
        return next(iter(row.values())) if row else None

    @contextmanager
    def transaction(self) -> Iterator["Database"]:
        """All-or-nothing block: a failed rebuild never leaves half-written versions."""
        if self._in_tx:
            yield self
            return
        self._in_tx = True
        try:
            yield self
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        finally:
            self._in_tx = False

    def executescript(self, script: str) -> None:
        statements = [s.strip() for s in script.split(";") if s.strip()]
        with self.transaction():
            for st in statements:
                self.execute(st)

    def ping(self) -> bool:
        return self.scalar("SELECT 1 AS ok") == 1

    def close(self) -> None:
        self._conn.close()


def connect(url: str) -> Database:
    return Database(url)
