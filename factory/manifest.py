"""Event logging, resume checkpoints, SHA256 manifests, and split isolation guards."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from factory.spec import SplitType

FORBIDDEN_PUBLIC_TARGETS = ("tasks", "seeds", "docs")


def resolve_output_root(split: SplitType, base_dir: Path | None = None) -> Path:
    """Route `hosted_private` artifacts into a gitignored directory isolated from public code."""
    root = base_dir if base_dir is not None else Path(".")
    if split == "hosted_private":
        return root / "hosted_output"
    return root / "factory_output" / split


def assert_split_isolation(split: SplitType, run_dir: Path) -> None:
    """Block `hosted_private` outputs from landing inside public repo directories."""
    if split != "hosted_private":
        return
    resolved = run_dir.resolve()
    parts = set(resolved.parts)
    if parts.intersection(FORBIDDEN_PUBLIC_TARGETS):
        raise ValueError(
            f"Refusing to write hosted_private artifacts inside public repo folder: {resolved}"
        )


def derive_hosted_private_seed(spec_id: str, period: str, secret_env: str = "LIVEOS_HOSTED_HMAC_SECRET") -> int:
    """Derive a deterministic `hosted_private` seed via HMAC(secret, spec_id|period) with zero plaintext seed table."""
    secret = os.environ.get(secret_env, "liveos_ephemeral_dev_fallback").encode("utf-8")
    digest = hmac.new(secret, f"{spec_id}|{period}".encode("utf-8"), hashlib.sha256).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class RunnerEventLog:
    """Append-only JSONL progress log mirroring SoftwareGym `runner-events.jsonl`."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, event: str, stage: str = "", variant_id: str = "global", **extra: Any) -> dict[str, Any]:
        rec: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "stage": stage,
            "variant_id": variant_id,
            **extra,
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows

    def completed_keys(self) -> set[tuple[str, str]]:
        done: set[tuple[str, str]] = set()
        for rec in self.read_all():
            if rec.get("event") == "stage_completed":
                done.add((str(rec.get("stage", "")), str(rec.get("variant_id", "global"))))
        return done


class SplitManifest(BaseModel):
    """Run-level provenance manifest with split tag and SHA256 artifact fingerprints."""

    run_id: str
    spec_id: str
    split: SplitType
    backend_mode: str = "deterministic_offline"
    style_count: int = 0
    variant_ids: list[str] = Field(default_factory=list)
    completed_stages: list[str] = Field(default_factory=list)
    admitted_tasks: int = 0
    rejected_tasks: int = 0
    diversity_passed: bool = False
    rendered_diversity_passed: bool = False
    artifact_sha256: dict[str, str] = Field(default_factory=dict)

    def record_hashes(self, run_dir: Path, rel_paths: list[str]) -> None:
        for rel in rel_paths:
            p = run_dir / rel
            if p.exists() and p.is_file():
                self.artifact_sha256[rel] = sha256_file(p)

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: Path) -> "SplitManifest":
        return cls.model_validate_json(path.read_text(encoding="utf-8"))
