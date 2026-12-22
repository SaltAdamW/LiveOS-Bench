"""Per-stage cost, token, call-count, and duration ledger (`cost_summary.json`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

BackendMode = Literal["deterministic_offline", "openai_compatible"]


class StageCostEntry(BaseModel):
    stage: str
    variant_id: str = "global"
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    duration_sec: float = 0.0
    estimated_usd: float = 0.0
    backend_mode: BackendMode = "deterministic_offline"


class CostSummary(BaseModel):
    run_id: str
    backend_mode: BackendMode = "deterministic_offline"
    total_calls: int = 0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_tokens: int = 0
    total_duration_sec: float = 0.0
    total_estimated_usd: float = 0.0
    entries: list[StageCostEntry] = Field(default_factory=list)


class CostLedger:
    """Append-only cost tracker persisted to `<run_dir>/cost_summary.json`."""

    def __init__(self, run_id: str, backend_mode: BackendMode = "deterministic_offline") -> None:
        self.run_id = run_id
        self.backend_mode = backend_mode
        self.entries: list[StageCostEntry] = []

    def record(
        self,
        stage: str,
        duration_sec: float,
        variant_id: str = "global",
        calls: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        estimated_usd: float = 0.0,
        backend_mode: BackendMode | None = None,
    ) -> None:
        self.entries.append(
            StageCostEntry(
                stage=stage,
                variant_id=variant_id,
                calls=calls,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                duration_sec=round(max(0.0, duration_sec), 4),
                estimated_usd=round(max(0.0, estimated_usd), 6),
                backend_mode=backend_mode or self.backend_mode,
            )
        )

    def summary(self) -> CostSummary:
        calls = sum(e.calls for e in self.entries)
        pt = sum(e.prompt_tokens for e in self.entries)
        ct = sum(e.completion_tokens for e in self.entries)
        dur = round(sum(e.duration_sec for e in self.entries), 4)
        usd = round(sum(e.estimated_usd for e in self.entries), 6)
        return CostSummary(
            run_id=self.run_id,
            backend_mode=self.backend_mode,
            total_calls=calls,
            total_prompt_tokens=pt,
            total_completion_tokens=ct,
            total_tokens=pt + ct,
            total_duration_sec=dur,
            total_estimated_usd=usd,
            entries=list(self.entries),
        )

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.summary().model_dump_json(indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: Path) -> "CostLedger":
        data = CostSummary.model_validate_json(path.read_text(encoding="utf-8"))
        ledger = cls(run_id=data.run_id, backend_mode=data.backend_mode)
        ledger.entries = list(data.entries)
        return ledger
