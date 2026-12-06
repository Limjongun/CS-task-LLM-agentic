"""
Memori Percakapan Multi-Turn Persisten (Upgrade #2).
Menyimpan konteks sesi per `session_id` + `customer_id` di SQLite (`data/telemetry.sqlite`):
- `active_order_id`: nomor pesanan terakhir yang terverifikasi pada sesi ini.
- `recent_turns`: maksimal 5 giliran terakhir (hanya dari giliran aman/tidak diblokir — sesuai CaMeL).
Pergantian `customer_id` otomatis memisahkan sesi agar data antar pelanggan tidak pernah bercampur.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import TELEMETRY_DB_PATH

SESSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_sessions (
    session_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    active_order_id TEXT,
    active_reason TEXT,
    active_product_id TEXT,
    active_intents_json TEXT,
    turn_count INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_session_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
    conv_id TEXT NOT NULL,
    turn_number INTEGER NOT NULL,
    user_message TEXT NOT NULL,
    assistant_summary TEXT NOT NULL,
    order_id TEXT,
    intents_json TEXT,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_session_turns_sid ON chat_session_turns(session_id, turn_number);
"""


class SessionMemoryStore:
    def __init__(self, db_path: Path = TELEMETRY_DB_PATH) -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(SESSION_SCHEMA)
            # Migrasi ringan jika tabel sudah dibuat sebelumnya tanpa kolom active_reason
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(chat_sessions)").fetchall()}
            if "active_reason" not in cols:
                conn.execute("ALTER TABLE chat_sessions ADD COLUMN active_reason TEXT")
            if "active_product_id" not in cols:
                conn.execute("ALTER TABLE chat_sessions ADD COLUMN active_product_id TEXT")
            conn.commit()
        finally:
            conn.close()

    def ensure_session(self, session_id: Optional[str], customer_id: Optional[str]) -> Dict[str, Any]:
        cid = customer_id or "CUST-001"
        sid = session_id or f"sess-{uuid.uuid4().hex[:10]}"
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM chat_sessions WHERE session_id = ?", (sid,)).fetchone()
            if row and row["customer_id"] != cid:
                # Proteksi privasi lintas akun: jangan pernah membawa konteks pelanggan lain
                sid = f"sess-{uuid.uuid4().hex[:10]}"
                row = None

            if not row:
                now = time.time()
                conn.execute(
                    """
                    INSERT INTO chat_sessions (session_id, customer_id, active_order_id, active_reason, active_product_id, active_intents_json, turn_count, updated_at)
                    VALUES (?, ?, NULL, NULL, NULL, '[]', 0, ?)
                    """,
                    (sid, cid, now),
                )
                conn.commit()
                return {
                    "session_id": sid,
                    "customer_id": cid,
                    "active_order_id": None,
                    "active_reason": None,
                    "active_product_id": None,
                    "active_intents": [],
                    "turn_count": 0,
                    "recent_turns": [],
                }

            turns = conn.execute(
                """
                SELECT conv_id, turn_number, user_message, assistant_summary, order_id, intents_json, created_at
                FROM chat_session_turns
                WHERE session_id = ?
                ORDER BY turn_number DESC
                LIMIT 4
                """,
                (sid,),
            ).fetchall()
            recent = []
            for t in reversed(turns):
                recent.append(
                    {
                        "conv_id": t["conv_id"],
                        "turn_number": t["turn_number"],
                        "user_message": t["user_message"],
                        "assistant_summary": t["assistant_summary"],
                        "order_id": t["order_id"],
                        "intents": json.loads(t["intents_json"] or "[]"),
                    }
                )
            return {
                "session_id": sid,
                "customer_id": row["customer_id"],
                "active_order_id": row["active_order_id"],
                "active_reason": row["active_reason"],
                "active_product_id": row["active_product_id"],
                "active_intents": json.loads(row["active_intents_json"] or "[]"),
                "turn_count": int(row["turn_count"]),
                "recent_turns": recent,
            }
        finally:
            conn.close()

    def record_turn(
        self,
        session_id: str,
        customer_id: Optional[str],
        conv_id: str,
        masked_user_message: str,
        assistant_answer: str,
        order_id: Optional[str],
        intents: List[str],
        reason: Optional[str] = None,
        product_id: Optional[str] = None,
        blocked: bool = False,
    ) -> Dict[str, Any]:
        """Menyimpan giliran baru ke memori sesi. Giliran yang diblokir tidak meracuni konteks aktif."""
        if blocked:
            return self.ensure_session(session_id, customer_id)

        state = self.ensure_session(session_id, customer_id)
        sid = state["session_id"]
        next_turn = state["turn_count"] + 1
        same_order = (not order_id) or (order_id == state["active_order_id"])
        resolved_oid = order_id or state["active_order_id"]
        resolved_reason = reason or (state.get("active_reason") if same_order else None)
        resolved_pid = product_id or state.get("active_product_id")
        summary = assistant_answer.strip().replace("\n", " ")
        if len(summary) > 260:
            summary = summary[:257] + "..."

        now = time.time()
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE chat_sessions
                SET active_order_id = ?, active_reason = ?, active_product_id = ?, active_intents_json = ?, turn_count = ?, updated_at = ?
                WHERE session_id = ?
                """,
                (resolved_oid, resolved_reason, resolved_pid, json.dumps(intents or [], ensure_ascii=False), next_turn, now, sid),
            )
            conn.execute(
                """
                INSERT INTO chat_session_turns
                (session_id, conv_id, turn_number, user_message, assistant_summary, order_id, intents_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    conv_id,
                    next_turn,
                    masked_user_message[:280],
                    summary,
                    resolved_oid,
                    json.dumps(intents or [], ensure_ascii=False),
                    now,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        return self.ensure_session(sid, customer_id)

    def clear_session(self, session_id: str) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM chat_sessions WHERE session_id = ?", (session_id,))
            conn.commit()
        finally:
            conn.close()


session_memory = SessionMemoryStore()
