"""
Chunker sadar SOP (Bagian 6.1):
Memotong dokumen berdasarkan pasal atau langkah (bukan jumlah token acak),
sehingga setiap chunk memiliki ID sitasi seperti `SOP-RET-03#pasal-1` atau `SOP-RET-03#langkah-2`.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

import yaml


@dataclass
class SOPChunk:
    chunk_id: str
    sop_id: str
    pasal: str
    judul: str
    kategori: str
    versi: str
    tanggal_berlaku: str
    aktif: bool
    content: str
    source_file: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "sop_id": self.sop_id,
            "pasal": self.pasal,
            "judul": self.judul,
            "kategori": self.kategori,
            "versi": self.versi,
            "tanggal_berlaku": self.tanggal_berlaku,
            "aktif": self.aktif,
            "content": self.content,
            "source_file": self.source_file,
        }


FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
SECTION_RE = re.compile(r"(?m)^##\s+(.+)$")


def _slugify_pasal(heading: str, idx: int) -> str:
    m = re.search(r"(pasal|langkah|bab|bagian)\s*(\d+[a-z]?)", heading, re.IGNORECASE)
    if m:
        return f"{m.group(1).lower()}-{m.group(2).lower()}"
    slug = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")
    return slug[:32] if slug else f"bagian-{idx}"


def parse_frontmatter(text: str) -> Tuple[Dict[str, Any], str]:
    m = FRONTMATTER_RE.match(text.lstrip())
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except Exception:
        meta = {}
    body = text.lstrip()[m.end():]
    return meta, body


def chunk_sop_markdown(
    text: str,
    default_sop_id: str = "SOP-CUSTOM-01",
    default_kategori: str = "umum",
    default_versi: str = "1.0",
    default_tanggal: str = "2026-12-01",
    source_file: str = "",
) -> List[SOPChunk]:
    meta, body = parse_frontmatter(text)
    sop_id = str(meta.get("sop_id") or default_sop_id).strip()
    judul = str(meta.get("judul") or sop_id).strip()
    kategori = str(meta.get("kategori") or default_kategori).strip()
    versi = str(meta.get("versi") or default_versi).strip()
    tanggal_berlaku = str(meta.get("tanggal_berlaku") or default_tanggal).strip()
    aktif = bool(meta.get("aktif", True))

    matches = list(SECTION_RE.finditer(body))
    chunks: List[SOPChunk] = []

    if not matches:
        # Fallback: split berdasarkan paragraf kosong jika tidak ada heading ##
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        for i, para in enumerate(paragraphs, start=1):
            pasal_slug = f"langkah-{i}"
            chunks.append(
                SOPChunk(
                    chunk_id=f"{sop_id}#{pasal_slug}",
                    sop_id=sop_id,
                    pasal=f"Bagian {i}",
                    judul=judul,
                    kategori=kategori,
                    versi=versi,
                    tanggal_berlaku=tanggal_berlaku,
                    aktif=aktif,
                    content=para,
                    source_file=source_file,
                )
            )
        return chunks

    for i, match in enumerate(matches):
        heading = match.group(1).strip()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        section_body = body[start:end].strip()
        if not section_body:
            continue
        pasal_slug = _slugify_pasal(heading, i + 1)
        chunks.append(
            SOPChunk(
                chunk_id=f"{sop_id}#{pasal_slug}",
                sop_id=sop_id,
                pasal=heading,
                judul=judul,
                kategori=kategori,
                versi=versi,
                tanggal_berlaku=tanggal_berlaku,
                aktif=aktif,
                content=f"{judul} — {heading}\n{section_body}",
                source_file=source_file,
            )
        )
    return chunks


def extract_text_from_upload(filename: str, content_bytes: bytes) -> str:
    lower = filename.lower()
    if lower.endswith((".md", ".txt")):
        return content_bytes.decode("utf-8", errors="replace")
    if lower.endswith(".pdf"):
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(content_bytes))
            return "\n\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception as exc:
            raise ValueError(f"Gagal membaca PDF (pastikan pypdf terpasang): {exc}") from exc
    if lower.endswith(".docx"):
        try:
            from docx import Document
            doc = Document(io.BytesIO(content_bytes))
            return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())
        except Exception as exc:
            raise ValueError(f"Gagal membaca DOCX (pastikan python-docx terpasang): {exc}") from exc
    return content_bytes.decode("utf-8", errors="replace")
