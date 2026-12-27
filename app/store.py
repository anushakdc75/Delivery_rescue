"""Durable store: SQLite by default, PostgreSQL when DATABASE_URL is set.

Document bodies are Fernet-encrypted, so transcripts, addresses and TMS keys are
not readable from a database dump. Events carry no customer PII.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager

from .config import env, now
from .security import fernet, mask_pii


class Conflict(Exception):
    pass


class Store:
    def __init__(self, url: str = ""):
        self.url = url or env("DATABASE_URL")
        self.pg = self.url.startswith(("postgres://", "postgresql://"))
        self.lock = threading.RLock()
        if self.pg:
            import psycopg
            self._psycopg = psycopg
            self.conn = None
        else:
            self.conn = sqlite3.connect(self.url or env("SQLITE_PATH", "rescue.db"),
                                        check_same_thread=False, isolation_level=None, timeout=30)
        serial = "BIGSERIAL PRIMARY KEY" if self.pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
        for ddl in (
            "CREATE TABLE IF NOT EXISTS docs(kind TEXT, tenant TEXT, id TEXT, version INTEGER,"
            " body TEXT, PRIMARY KEY(kind, tenant, id))",
            f"CREATE TABLE IF NOT EXISTS events(seq {serial}, tenant TEXT, awb TEXT, at TEXT, type TEXT, data TEXT)",
            "CREATE TABLE IF NOT EXISTS hits(tenant TEXT, ts DOUBLE PRECISION)",
        ):
            try:
                with self._tx() as q:
                    q(ddl)
            except Exception as e:
                # Two cold starts can create the same table at once; PostgreSQL reports 23505 or 42P07.
                if getattr(e, "sqlstate", None) not in ("23505", "42P07"):
                    raise

    def _ensure_connection(self):
        """A warm serverless instance can hold a connection the server has already dropped."""
        if self.conn is not None and not self.conn.closed:
            try:
                self.conn.execute("SELECT 1")
                return
            except self._psycopg.OperationalError:
                self.conn.close()
        self.conn = self._psycopg.connect(self.url, autocommit=True, prepare_threshold=None)

    @contextmanager
    def _tx(self, lock_key: str = ""):
        with self.lock:
            if self.pg:
                self._ensure_connection()
                with self.conn.transaction():
                    cur = self.conn.cursor()
                    if lock_key:
                        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (lock_key,))
                    yield lambda sql, args=(): cur.execute(sql.replace("?", "%s"), args)
            else:
                cur = self.conn.cursor()
                cur.execute("BEGIN IMMEDIATE")
                try:
                    yield lambda sql, args=(): cur.execute(sql, args)
                    cur.execute("COMMIT")
                except BaseException:
                    cur.execute("ROLLBACK")
                    raise

    def close(self) -> None:
        """Close the underlying database connection."""
        with self.lock:
            if self.conn is not None:
                self.conn.close()
                self.conn = None

    @staticmethod
    def _seal(data: dict) -> str:
        return fernet().encrypt(json.dumps(data).encode()).decode()

    @staticmethod
    def _open(body: str) -> dict:
        return json.loads(fernet().decrypt(body.encode()))

    def get(self, kind: str, tenant: str, id: str) -> tuple[dict, int] | None:
        with self._tx() as q:
            row = q("SELECT body, version FROM docs WHERE kind=? AND tenant=? AND id=?", (kind, tenant, id)).fetchone()
        return (self._open(row[0]), row[1]) if row else None

    def insert(self, kind: str, tenant: str, id: str, data: dict) -> bool:
        """Atomic create. False means somebody else already owns this id."""
        with self._tx() as q:
            cur = q("INSERT INTO docs VALUES(?,?,?,1,?) ON CONFLICT DO NOTHING", (kind, tenant, id, self._seal(data)))
            return cur.rowcount == 1

    def delete(self, kind: str, tenant: str, id: str) -> bool:
        """Delete one exact document; used for short-lived diagnostics and cleanup."""
        with self._tx() as q:
            cur = q("DELETE FROM docs WHERE kind=? AND tenant=? AND id=?", (kind, tenant, id))
            return cur.rowcount == 1

    def update(self, kind: str, tenant: str, id: str, data: dict, version: int) -> int:
        with self._tx() as q:
            cur = q("UPDATE docs SET body=?, version=version+1 WHERE kind=? AND tenant=? AND id=? AND version=?",
                    (self._seal(data), kind, tenant, id, version))
            if cur.rowcount != 1:
                raise Conflict(f"{kind} changed concurrently")
        return version + 1

    def put(self, kind: str, tenant: str, id: str, data: dict) -> None:
        with self._tx() as q:
            q("INSERT INTO docs VALUES(?,?,?,1,?) ON CONFLICT(kind, tenant, id) "
              "DO UPDATE SET body=excluded.body, version=docs.version+1", (kind, tenant, id, self._seal(data)))

    def list(self, kind: str, tenant: str | None = None) -> list[tuple[str, str, dict]]:
        sql, args = "SELECT tenant, id, body FROM docs WHERE kind=?", [kind]
        if tenant is not None:
            sql, args = sql + " AND tenant=?", [*args, tenant]
        with self._tx() as q:
            rows = q(sql, args).fetchall()
        return [(t, i, self._open(b)) for t, i, b in rows]

    def event(self, tenant: str, awb: str, type: str, **data) -> None:
        with self._tx() as q:
            q("INSERT INTO events(tenant, awb, at, type, data) VALUES(?,?,?,?,?)",
              (tenant, awb, now().isoformat(), type, json.dumps(mask_pii(data))))

    def events(self, tenant: str, awb: str) -> list[dict]:
        with self._tx() as q:
            rows = q("SELECT at, type, data FROM events WHERE tenant=? AND awb=? ORDER BY seq", (tenant, awb)).fetchall()
        return [{"at": a, "type": t, **json.loads(d)} for a, t, d in rows]

    def take_slot(self, tenant: str, limit: int, window: float) -> float:
        """Shared sliding-window limiter. Returns 0 if a slot was taken, else seconds to wait."""
        with self._tx(lock_key=tenant) as q:
            t = time.time()
            q("DELETE FROM hits WHERE ts < ?", (t - window,))
            count, oldest = q("SELECT COUNT(*), MIN(ts) FROM hits WHERE tenant=?", (tenant,)).fetchone()
            if count < limit:
                q("INSERT INTO hits VALUES(?,?)", (tenant, t))
                return 0.0
            return max(0.05, oldest + window - t)
