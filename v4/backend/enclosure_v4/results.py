"""Simulation results computed once and kept on disk.

Each file is keyed by the design and by a fingerprint of the simulation code and locked
dependencies, so any change to either makes a new entry instead of serving old numbers.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from .order_gate import order_readiness
from .schema import AblationImpact, VariantEvaluation, VariantSpec
from .scoring import compute_ablation_impacts, evaluate_variant

_V4 = Path(__file__).resolve().parents[2]
CACHE_DIR = _V4 / ".cache" / "results"


def _fingerprint() -> str:
    h = hashlib.sha256()
    for f in [*sorted(Path(__file__).parent.glob("*.py")), _V4 / "uv.lock"]:
        if f.exists():
            h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:16]


# Taken at import: a running server must label results with the code it loaded, not later edits.
CODE_VERSION = _fingerprint()


def _stored[R](kind: str, key: str, adapter: TypeAdapter[R], compute: Callable[[], R]) -> R:
    folder = CACHE_DIR / CODE_VERSION
    path = folder / f"{kind}-{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"
    try:
        return adapter.validate_json(path.read_bytes())
    except (OSError, ValidationError):
        pass  # missing or damaged: compute it again
    result = compute()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(adapter.dump_json(result))
        os.replace(tmp, path)
    except OSError:
        pass  # a read-only or full disk only costs speed
    return result


_EVALUATION = TypeAdapter(VariantEvaluation)
_ABLATIONS = TypeAdapter(list[AblationImpact])


@lru_cache(maxsize=64)
def _physics(spec_json: str) -> VariantEvaluation:
    return _stored("evaluation", spec_json, _EVALUATION, lambda: evaluate_variant(VariantSpec.model_validate_json(spec_json)))


def evaluation(spec: VariantSpec) -> VariantEvaluation:
    """Saved evaluation. Measurements only move the order gate, so they reuse the same physics."""
    ev = _physics(spec.model_copy(update={"measurements": {}}).model_dump_json())
    if not spec.measurements:
        return ev
    design = ev.design.model_copy(update={"variant": spec})
    return ev.model_copy(update={"design": design, "order": order_readiness(design, ev.invariants, ev.mujoco)})


@lru_cache(maxsize=32)
def _ablations(spec_json: str) -> list[AblationImpact]:
    return _stored("ablations", spec_json, _ABLATIONS, lambda: compute_ablation_impacts(VariantSpec.model_validate_json(spec_json)))


def ablations(spec: VariantSpec) -> list[AblationImpact]:
    return _ablations(spec.model_copy(update={"measurements": {}}).model_dump_json())


def drop_old_versions() -> int:
    """Delete results saved by other versions of the code."""
    old = [d for d in CACHE_DIR.glob("*") if d.is_dir() and d.name != CODE_VERSION]
    for d in old:
        shutil.rmtree(d, ignore_errors=True)
    return len(old)
