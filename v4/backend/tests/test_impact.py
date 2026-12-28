"""Thrown pieces: hand-checked limits, and the fixes must be what makes the design pass."""

from __future__ import annotations

import math

import pytest
from enclosure_v4.compiler import compile_variant
from enclosure_v4.fea import run_fea
from enclosure_v4.impact import (
    EDGE_SPEED,
    OFFCUT,
    door_hits,
    hit_door,
    impact_invariants,
    stop_energy_j,
)
from enclosure_v4.plywood_gate import without_glue
from enclosure_v4.schema import DesignGraph
from enclosure_v4.variants import get_preset_by_id


@pytest.fixture(scope="module")
def design() -> DesignGraph:
    return compile_variant(get_preset_by_id("plywood-pine"))


def results(d: DesignGraph) -> dict[str, float]:
    return {i.id: i.measured for i in impact_invariants(d)}


def drop(d: DesignGraph, prefix: str) -> DesignGraph:
    return d.model_copy(update={"panels": [p for p in d.panels if not p.id.startswith(prefix)], "visual_parts": [p for p in d.visual_parts if not p.id.startswith(prefix)]})


def test_speed_and_puncture_by_hand() -> None:
    assert EDGE_SPEED == pytest.approx(math.pi * 0.025 * 300)
    assert stop_energy_j("polycarbonate", 3.0, 20.0) == pytest.approx(42.0)
    assert stop_energy_j("wood", 12.0, 30.0) == pytest.approx(4 * stop_energy_j("wood", 6.0, 30.0))
    # Published: 8 mm polycarbonate stops 100 g of steel, 20 mm wide, at 115 m/s. Our figure must not exceed that.
    assert stop_energy_j("polycarbonate", 8.0, 20.0) < 0.5 * 0.1 * 115**2


def test_operator_wall_needs_its_second_layer(design: DesignGraph) -> None:
    assert results(design)["HAZ-02"] == pytest.approx(1.71, abs=0.02)
    assert results(drop(design, "liner-"))["HAZ-02"] < 1.0


def test_doors_need_their_turn_buttons(design: DesignGraph) -> None:
    assert max(h.opens_mm for h in door_hits(design)) < 15.0
    loose = door_hits(drop(design, "latch-"))
    assert min(h.opens_mm for h in loose) > 50.0 and all(h.latch_n == 0 for h in loose)


def test_impact_run_does_not_depend_on_the_time_step(design: DesignGraph) -> None:
    door = next(d for d in design.doors if d.id == "left-near")
    pane = next(p for p in design.panels if p.id == "left-near-glazing")
    a, b = hit_door(door, pane, OFFCUT, True), hit_door(door, pane, OFFCUT, True, dt=2e-6)
    assert a.opens_mm == pytest.approx(b.opens_mm, rel=0.05)
    assert a.latch_n == pytest.approx(b.latch_n, rel=0.05)


def test_glue_stiffens_but_screws_are_enough(design: DesignGraph) -> None:
    glued, bare = run_fea(design), run_fea(without_glue(design))
    assert glued.conservative_max_racking_mm < 0.5 * bare.conservative_max_racking_mm
    assert glued.first_modal_freq_hz > bare.first_modal_freq_hz + 4
    assert bare.conservative_max_racking_mm < 3.5 and bare.structural_safety_factor > 1.5
