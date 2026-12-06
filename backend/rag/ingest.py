"""
Ingesti SOP ke indeks SQLite lokal (`data/rag_index.sqlite`) dengan versioning.
Hanya versi terbaru (`tanggal_berlaku` paling baru per `sop_id`) yang aktif di pencarian;
versi lama tetap disimpan untuk jejak audit.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import RAG_DB_PATH, SOP_DIR
from backend.rag.chunker_sop import SOPChunk, chunk_sop_markdown, extract_text_from_upload

RAG_SCHEMA = """
CREATE TABLE IF NOT EXISTS sop_documents (
    doc_key TEXT PRIMARY KEY,
    sop_id TEXT NOT NULL,
    judul TEXT NOT NULL,
    kategori TEXT NOT NULL,
    versi TEXT NOT NULL,
    tanggal_berlaku TEXT NOT NULL,
    aktif INTEGER NOT NULL DEFAULT 1,
    source_file TEXT NOT NULL,
    raw_content TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sop_chunks (
    chunk_uid TEXT PRIMARY KEY,
    chunk_id TEXT NOT NULL,
    doc_key TEXT NOT NULL REFERENCES sop_documents(doc_key) ON DELETE CASCADE,
    sop_id TEXT NOT NULL,
    pasal TEXT NOT NULL,
    judul TEXT NOT NULL,
    kategori TEXT NOT NULL,
    versi TEXT NOT NULL,
    tanggal_berlaku TEXT NOT NULL,
    aktif INTEGER NOT NULL DEFAULT 1,
    content TEXT NOT NULL,
    embedding_json TEXT
);
"""


class SOPStore:
    def __init__(self, db_path: Path = RAG_DB_PATH) -> None:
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
            conn.executescript(RAG_SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def sync_from_directory(self, sop_dir: Path = SOP_DIR) -> Dict[str, Any]:
        """Memindai semua file Markdown/TXT di data/sop/ dan mengindeks ulang."""
        sop_dir.mkdir(parents=True, exist_ok=True)
        count_docs = 0
        count_chunks = 0
        for p in sorted(sop_dir.glob("*.md")):
            text = p.read_text(encoding="utf-8")
            res = self.ingest_text(text=text, source_file=p.name, default_sop_id=p.stem.split("_")[0])
            count_docs += 1
            count_chunks += res["chunks"]
        self._refresh_active_versions()
        return {"documents_synced": count_docs, "chunks_indexed": count_chunks}

    def ingest_text(
        self,
        text: str,
        source_file: str,
        default_sop_id: str = "SOP-CUSTOM-01",
        default_kategori: str = "umum",
        default_versi: str = "1.0",
        default_tanggal: str = "2026-12-03",
        save_to_disk: bool = False,
    ) -> Dict[str, Any]:
        chunks = chunk_sop_markdown(
            text=text,
            default_sop_id=default_sop_id,
            default_kategori=default_kategori,
            default_versi=default_versi,
            default_tanggal=default_tanggal,
            source_file=source_file,
        )
        if not chunks:
            raise ValueError("Dokumen SOP tidak menghasilkan chunk valid.")

        first = chunks[0]
        doc_key = f"{first.sop_id}@{first.versi}"

        if save_to_disk:
            SOP_DIR.mkdir(parents=True, exist_ok=True)
            safe_fname = source_file if source_file.endswith(".md") else f"{first.sop_id}_{first.versi}.md"
            (SOP_DIR / safe_fname).write_text(text, encoding="utf-8")

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO sop_documents
                (doc_key, sop_id, judul, kategori, versi, tanggal_berlaku, aktif, source_file, raw_content)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_key,
                    first.sop_id,
                    first.judul,
                    first.kategori,
                    first.versi,
                    first.tanggal_berlaku,
                    1 if first.aktif else 0,
                    source_file,
                    text,
                ),
            )
            conn.execute("DELETE FROM sop_chunks WHERE doc_key = ?", (doc_key,))
            for ch in chunks:
                chunk_uid = f"{doc_key}::{ch.chunk_id}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO sop_chunks
                    (chunk_uid, chunk_id, doc_key, sop_id, pasal, judul, kategori, versi, tanggal_berlaku, aktif, content, embedding_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                    """,
                    (
                        chunk_uid,
                        ch.chunk_id,
                        doc_key,
                        ch.sop_id,
                        ch.pasal,
                        ch.judul,
                        ch.kategori,
                        ch.versi,
                        ch.tanggal_berlaku,
                        1 if ch.aktif else 0,
                        ch.content,
                    ),
                )
            conn.commit()
        finally:
            conn.close()

        self._refresh_active_versions()
        return {"doc_key": doc_key, "sop_id": first.sop_id, "versi": first.versi, "chunks": len(chunks)}

    def ingest_upload(
        self,
        filename: str,
        content_bytes: bytes,
        sop_id: str,
        kategori: str,
        versi: str,
        tanggal_berlaku: str,
    ) -> Dict[str, Any]:
        raw_text = extract_text_from_upload(filename, content_bytes)
        if not raw_text.lstrip().startswith("---"):
            header = (
                f"---\n"
                f"sop_id: {sop_id}\n"
                f"judul: {Path(filename).stem}\n"
                f"kategori: {kategori}\n"
                f"versi: {versi}\n"
                f"tanggal_berlaku: {tanggal_berlaku}\n"
                f"aktif: true\n"
                f"---\n\n"
            )
            raw_text = header + raw_text
        return self.ingest_text(
            text=raw_text,
            source_file=filename,
            default_sop_id=sop_id,
            default_kategori=kategori,
            default_versi=versi,
            default_tanggal=tanggal_berlaku,
            save_to_disk=True,
        )

    def _refresh_active_versions(self) -> None:
        """Menandai hanya tanggal_berlaku terbaru per sop_id sebagai aktif."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT doc_key, sop_id, tanggal_berlaku, versi FROM sop_documents ORDER BY sop_id, tanggal_berlaku DESC, versi DESC"
            ).fetchall()
            seen: set[str] = set()
            for r in rows:
                is_active = 1 if r["sop_id"] not in seen else 0
                seen.add(r["sop_id"])
                conn.execute("UPDATE sop_documents SET aktif = ? WHERE doc_key = ?", (is_active, r["doc_key"]))
                conn.execute("UPDATE sop_chunks SET aktif = ? WHERE doc_key = ?", (is_active, r["doc_key"]))
            conn.commit()
        finally:
            conn.close()

    def list_documents(self) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT d.doc_key, d.sop_id, d.judul, d.kategori, d.versi, d.tanggal_berlaku, d.aktif, d.source_file,
                       COUNT(c.chunk_uid) as chunk_count
                FROM sop_documents d
                LEFT JOIN sop_chunks c ON c.doc_key = d.doc_key
                GROUP BY d.doc_key
                ORDER BY d.sop_id, d.tanggal_berlaku DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_document_raw(self, doc_key: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            r = conn.execute("SELECT * FROM sop_documents WHERE doc_key = ?", (doc_key,)).fetchone()
            return dict(r) if r else None
        finally:
            conn.close()

    def delete_document(self, doc_key: str) -> bool:
        conn = self._connect()
        try:
            cur = conn.execute("DELETE FROM sop_documents WHERE doc_key = ?", (doc_key,))
            conn.commit()
            deleted = cur.rowcount > 0
        finally:
            conn.close()
        if deleted:
            self._refresh_active_versions()
        return deleted

    def get_active_chunks(self, kategori: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            if kategori:
                rows = conn.execute(
                    "SELECT * FROM sop_chunks WHERE aktif = 1 AND LOWER(kategori) = LOWER(?) ORDER BY chunk_id",
                    (kategori,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM sop_chunks WHERE aktif = 1 ORDER BY chunk_id").fetchall()
            result = []
            for r in rows:
                d = dict(r)
                if d.get("embedding_json"):
                    try:
                        d["embedding"] = json.loads(d["embedding_json"])
                    except Exception:
                        d["embedding"] = None
                else:
                    d["embedding"] = None
                result.append(d)
            return result
        finally:
            conn.close()

    def update_chunk_embedding(self, chunk_uid: str, vector: List[float]) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE sop_chunks SET embedding_json = ? WHERE chunk_uid = ?",
                (json.dumps(vector), chunk_uid),
            )
            conn.commit()
        finally:
            conn.close()


sop_store = SOPStore()
