"""Saved results must match fresh ones and never outlive the code that made them."""

from __future__ import annotations

from pathlib import Path

import pytest
from enclosure_v4 import results
from enclosure_v4.scoring import evaluate_variant
from enclosure_v4.variants import get_preset_by_id


@pytest.fixture
def calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seen: list[str] = []

    def spy(spec):
        seen.append(spec.id)
        return evaluate_variant(spec)

    monkeypatch.setattr(results, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(results, "evaluate_variant", spy)
    results._physics.cache_clear()
    yield seen
    results._physics.cache_clear()


def test_second_process_reads_the_saved_result(calls: list[str], tmp_path: Path) -> None:
    spec = get_preset_by_id("hybrid-3060-liftoff-vhb")
    fresh = results.evaluation(spec)
    results._physics.cache_clear()  # as after a restart
    assert results.evaluation(spec) == fresh
    assert calls == [spec.id]
    # A damaged file is recomputed, not served.
    results._physics.cache_clear()
    next(tmp_path.rglob("*.json")).write_text("{")
    results.evaluation(spec)
    assert len(calls) == 2


def test_code_change_invalidates_and_old_results_are_dropped(calls: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = get_preset_by_id("hybrid-3060-liftoff-vhb")
    results.evaluation(spec)
    results._physics.cache_clear()
    monkeypatch.setattr(results, "CODE_VERSION", "edited")
    results.evaluation(spec)
    assert len(calls) == 2
    assert results.drop_old_versions() == 1
    assert [d.name for d in tmp_path.iterdir()] == ["edited"]


def test_measurements_reuse_physics_and_match_a_full_run(calls: list[str]) -> None:
    spec = get_preset_by_id("plywood-pine")
    base = results.evaluation(spec)
    assert base.order is not None
    values = {m.id: m.design_value for m in base.order.measurements} | {"batten_size_mm": 47.0}
    measured = spec.model_copy(update={"measurements": values})
    quick, full = results.evaluation(measured), evaluate_variant(measured)
    assert calls == [spec.id]
    assert quick.order == full.order
    assert quick.design == full.design
    assert results.evaluation(spec).order == base.order
