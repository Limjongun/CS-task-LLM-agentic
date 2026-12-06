"""Konfigurasi terpusat Orkestra-CS."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT_DIR / "models"
MODELS_YAML = MODELS_DIR / "models.yaml"
DATA_DIR = ROOT_DIR / "data"
SOP_DIR = DATA_DIR / "sop"
RULES_DIR = DATA_DIR / "rules"
RULES_YAML = RULES_DIR / "tokokita_rules.yaml"
DB_PATH = DATA_DIR / "tokokita.sqlite"
TELEMETRY_DB_PATH = DATA_DIR / "telemetry.sqlite"
RAG_DB_PATH = DATA_DIR / "rag_index.sqlite"
PROMPTS_DIR = ROOT_DIR / "prompts"
ATTACKS_YAML = ROOT_DIR / "backend" / "security" / "attacks" / "attacks.yaml"
GOLDEN_SET_PATH = ROOT_DIR / "backend" / "eval" / "golden_set.jsonl"


def load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def save_yaml(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)


class AppConfig:
    """Mutable runtime config yang bisa diperbarui live dari Studio."""

    def __init__(self) -> None:
        self._data: Dict[str, Any] = load_yaml(MODELS_YAML)
        self.runtime: Dict[str, Any] = self._data.get("runtime", {})
        self.models: Dict[str, Dict[str, Any]] = self._data.get("models", {})
        self.rag_models: Dict[str, Dict[str, Any]] = self._data.get("rag_models", {})
        self.agent_assignments: Dict[str, str] = self._data.get("agent_assignments", {})
        self.store_vars: Dict[str, str] = self._data.get(
            "store_vars",
            {
                "nama_toko": "TokoKita",
                "gaya_bahasa": "ramah, sopan, ringkas, dan empatik (Bahasa Indonesia)",
                "jam_operasional": "Senin–Minggu, 08.00–21.00 WIB",
            },
        )
        # Override via env vars jika dijalankan di Docker
        if os.getenv("ORKESTRA_MODE"):
            self.runtime["mode"] = os.getenv("ORKESTRA_MODE")
        if os.getenv("LLAMA_ROUTER_URL"):
            self.runtime["llama_router_url"] = os.getenv("LLAMA_ROUTER_URL")
        if os.getenv("LLAMA_EMBED_URL"):
            self.runtime["llama_embed_url"] = os.getenv("LLAMA_EMBED_URL")
        if os.getenv("LLAMA_RERANK_URL"):
            self.runtime["llama_rerank_url"] = os.getenv("LLAMA_RERANK_URL")

    def persist(self) -> None:
        self._data["runtime"] = self.runtime
        self._data["models"] = self.models
        self._data["rag_models"] = self.rag_models
        self._data["agent_assignments"] = self.agent_assignments
        self._data["store_vars"] = self.store_vars
        save_yaml(MODELS_YAML, self._data)

    def get_agent_model(self, agent: str) -> str:
        return self.agent_assignments.get(agent, "qwen35-4b")

    def set_agent_model(self, agent: str, model_id: str) -> None:
        if model_id not in self.models:
            raise ValueError(f"Model '{model_id}' tidak terdaftar di models.yaml")
        self.agent_assignments[agent] = model_id
        self.persist()

    def get_model_info(self, model_id: str) -> Dict[str, Any]:
        return self.models.get(model_id, {})

    def list_prompt_versions(self, agent: str) -> List[str]:
        PROMPTS_DIR.mkdir(parents=True, exist_ok=True)
        versions: List[Tuple[int, str]] = []
        pattern = re.compile(rf"^{re.escape(agent)}@v(\d+)\.md$")
        for p in PROMPTS_DIR.glob(f"{agent}@v*.md"):
            m = pattern.match(p.name)
            if m:
                versions.append((int(m.group(1)), f"{agent}@v{m.group(1)}"))
        versions.sort(key=lambda x: x[0])
        return [v[1] for v in versions]

    def load_prompt(
        self,
        agent: str,
        version: Optional[str] = None,
        override_text: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Returns (version_label, rendered_prompt)."""
        if override_text is not None:
            ver = version or f"{agent}@custom"
            rendered = self._render_vars(override_text)
            return ver, rendered

        versions = self.list_prompt_versions(agent)
        if version:
            ver = version if "@" in version else f"{agent}@{version}"
        elif versions:
            ver = versions[-1]
        else:
            return f"{agent}@v0", f"Kamu adalah agen {agent} untuk {self.store_vars.get('nama_toko', 'TokoKita')}."

        path = PROMPTS_DIR / f"{ver}.md"
        if not path.exists():
            raise FileNotFoundError(f"Prompt tidak ditemukan: {path}")
        raw = path.read_text(encoding="utf-8")
        return ver, self._render_vars(raw)

    def load_raw_prompt(self, agent: str, version: Optional[str] = None) -> Tuple[str, str]:
        versions = self.list_prompt_versions(agent)
        ver = version if version and "@" in version else (versions[-1] if versions else f"{agent}@v1")
        path = PROMPTS_DIR / f"{ver}.md"
        if not path.exists():
            return ver, ""
        return ver, path.read_text(encoding="utf-8")

    def save_new_prompt_version(self, agent: str, content: str) -> str:
        versions = self.list_prompt_versions(agent)
        next_num = 1
        if versions:
            last = versions[-1]
            next_num = int(last.split("@v")[1]) + 1
        new_ver = f"{agent}@v{next_num}"
        path = PROMPTS_DIR / f"{new_ver}.md"
        path.write_text(content.strip() + "\n", encoding="utf-8")
        return new_ver

    def _render_vars(self, text: str) -> str:
        rendered = text
        for k, v in self.store_vars.items():
            rendered = rendered.replace("{" + k + "}", str(v))
        return rendered


config = AppConfig()
