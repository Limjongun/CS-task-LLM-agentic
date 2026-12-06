"""
Penyimpanan Span Telemetri SQLite sesuai skema Bagian 10.2 Blueprint:
`span_id`, `parent_id`, `conv_id`, `agent`, `model`, `prompt_version`, `status`,
`t_queued`, `t_start`, `t_first_token`, `t_end`, `tok_prompt`, `tok_cached`, `tok_output`,
`input_json`, `output_json`, `taint_labels`, `retry_count`, `json_valid_first`,
plus `swap_ms`, `vram_peak_mb`, `deps_json` untuk Gantt, Inspector, & Time-Travel Replay.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import TELEMETRY_DB_PATH

TELEMETRY_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    conv_id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    customer_id TEXT,
    user_message TEXT NOT NULL,
    final_answer TEXT,
    mode TEXT NOT NULL DEFAULT 'orkestra_full',
    status TEXT NOT NULL DEFAULT 'running',
    defense_json TEXT,
    blackboard_json TEXT,
    metrics_json TEXT,
    parent_conv_id TEXT,
    forked_from_node TEXT
);

CREATE TABLE IF NOT EXISTS spans (
    span_id TEXT PRIMARY KEY,
    parent_id TEXT,
    conv_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    status TEXT NOT NULL,
    t_queued REAL NOT NULL,
    t_start REAL,
    t_first_token REAL,
    t_end REAL,
    swap_ms REAL NOT NULL DEFAULT 0,
    tok_prompt INTEGER NOT NULL DEFAULT 0,
    tok_cached INTEGER NOT NULL DEFAULT 0,
    tok_output INTEGER NOT NULL DEFAULT 0,
    tok_per_sec REAL NOT NULL DEFAULT 0,
    vram_peak_mb REAL NOT NULL DEFAULT 0,
    input_json TEXT,
    output_json TEXT,
    taint_labels TEXT,
    deps_json TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    json_valid_first INTEGER NOT NULL DEFAULT 1,
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS idx_spans_conv ON spans(conv_id);
"""


class TelemetryStore:
    def __init__(self, db_path: Path = TELEMETRY_DB_PATH) -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(TELEMETRY_SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def create_conversation(
        self,
        conv_id: str,
        customer_id: Optional[str],
        user_message: str,
        mode: str = "orkestra_full",
        defense: Optional[Dict[str, bool]] = None,
        parent_conv_id: Optional[str] = None,
        forked_from_node: Optional[str] = None,
    ) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO conversations
                (conv_id, created_at, customer_id, user_message, mode, status, defense_json, parent_conv_id, forked_from_node)
                VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?)
                """,
                (
                    conv_id,
                    time.time(),
                    customer_id,
                    user_message,
                    mode,
                    json.dumps(defense or {}, ensure_ascii=False),
                    parent_conv_id,
                    forked_from_node,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def finish_conversation(
        self,
        conv_id: str,
        final_answer: str,
        status: str,
        blackboard: Dict[str, Any],
        metrics: Dict[str, Any],
    ) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE conversations
                SET final_answer = ?, status = ?, blackboard_json = ?, metrics_json = ?
                WHERE conv_id = ?
                """,
                (
                    final_answer,
                    status,
                    json.dumps(blackboard, ensure_ascii=False),
                    json.dumps(metrics, ensure_ascii=False),
                    conv_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def record_span(self, span: Dict[str, Any]) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO spans (
                    span_id, parent_id, conv_id, node_id, agent, model, prompt_version, status,
                    t_queued, t_start, t_first_token, t_end, swap_ms,
                    tok_prompt, tok_cached, tok_output, tok_per_sec, vram_peak_mb,
                    input_json, output_json, taint_labels, deps_json,
                    retry_count, json_valid_first, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    span["span_id"],
                    span.get("parent_id"),
                    span["conv_id"],
                    span.get("node_id", span["agent"]),
                    span["agent"],
                    span.get("model", "python"),
                    span.get("prompt_version", "deterministic"),
                    span["status"],
                    span["t_queued"],
                    span.get("t_start"),
                    span.get("t_first_token"),
                    span.get("t_end"),
                    float(span.get("swap_ms", 0.0)),
                    int(span.get("tok_prompt", 0)),
                    int(span.get("tok_cached", 0)),
                    int(span.get("tok_output", 0)),
                    float(span.get("tok_per_sec", 0.0)),
                    float(span.get("vram_peak_mb", 0.0)),
                    json.dumps(span.get("input_json", {}), ensure_ascii=False),
                    json.dumps(span.get("output_json", {}), ensure_ascii=False),
                    json.dumps(span.get("taint_labels", []), ensure_ascii=False),
                    json.dumps(span.get("deps", []), ensure_ascii=False),
                    int(span.get("retry_count", 0)),
                    1 if span.get("json_valid_first", True) else 0,
                    span.get("error_message"),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def get_conversation(self, conv_id: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM conversations WHERE conv_id = ?", (conv_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            for k in ("defense_json", "blackboard_json", "metrics_json"):
                if d.get(k):
                    try:
                        d[k.replace("_json", "")] = json.loads(d[k])
                    except Exception:
                        d[k.replace("_json", "")] = {}
                else:
                    d[k.replace("_json", "")] = {}
            d["spans"] = self.get_spans(conv_id)
            return d
        finally:
            conn.close()

    def get_spans(self, conv_id: str) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM spans WHERE conv_id = ? ORDER BY t_queued ASC, t_start ASC",
                (conv_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                for k in ("input_json", "output_json", "taint_labels", "deps_json"):
                    if d.get(k):
                        try:
                            d[k] = json.loads(d[k])
                        except Exception:
                            pass
                d["json_valid_first"] = bool(d["json_valid_first"])
                d["duration_ms"] = (
                    round((d["t_end"] - d["t_start"]) * 1000, 1)
                    if d.get("t_end") and d.get("t_start")
                    else 0.0
                )
                d["ttft_ms"] = (
                    round((d["t_first_token"] - d["t_start"]) * 1000, 1)
                    if d.get("t_first_token") and d.get("t_start")
                    else 0.0
                )
                d["queue_ms"] = (
                    round((d["t_start"] - d["t_queued"]) * 1000, 1)
                    if d.get("t_start") and d.get("t_queued")
                    else 0.0
                )
                out.append(d)
            return out
        finally:
            conn.close()

    def list_conversations(self, limit: int = 30) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT conv_id, created_at, customer_id, user_message, final_answer, mode, status,
                       metrics_json, parent_conv_id, forked_from_node
                FROM conversations
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                if d.get("metrics_json"):
                    try:
                        d["metrics"] = json.loads(d["metrics_json"])
                    except Exception:
                        d["metrics"] = {}
                else:
                    d["metrics"] = {}
                d.pop("metrics_json", None)
                out.append(d)
            return out
        finally:
            conn.close()


telemetry_store = TelemetryStore()
