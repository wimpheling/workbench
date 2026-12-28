"""Second plywood layer everywhere: an extra variant that stops more and changes nothing else."""

from __future__ import annotations

import pytest
from enclosure_v4.compiler import compile_variant
from enclosure_v4.impact import impact_invariants
from enclosure_v4.plywood import audit_plywood
from enclosure_v4.schema import DesignGraph, VariantEvaluation, VariantSpec
from enclosure_v4.scoring import evaluate_variant
from enclosure_v4.variants import get_preset_by_id


@pytest.fixture(scope="module")
def ev() -> VariantEvaluation:
    return evaluate_variant(get_preset_by_id("plywood-pine-double"))


@pytest.fixture(scope="module")
def single() -> VariantEvaluation:
    return evaluate_variant(get_preset_by_id("plywood-pine"))


def moved(design: DesignGraph, pid: str, delta: tuple[float, float, float]) -> DesignGraph:
    parts = [p.model_copy(update={"center_mm": tuple(a + b for a, b in zip(p.center_mm, delta, strict=True))}) if p.id == pid else p for p in design.visual_parts]
    return design.model_copy(update={"visual_parts": parts})


def haz(design: DesignGraph) -> dict[str, float]:
    return {i.id: i.measured for i in impact_invariants(design)}


def test_passes_and_every_wall_and_rear_panel_is_doubled(ev: VariantEvaluation) -> None:
    assert ev.order is not None and ev.order.digital_pass and not ev.order.ready_to_order
    ids = [p.id for p in ev.design.panels]
    for host in (i for i in ids if i.startswith(("wall-", "hatch-"))):
        assert any(i.startswith(f"liner-{host}-") for i in ids), host


def test_single_layer_variant_is_untouched(single: VariantEvaluation) -> None:
    assert {p.id for p in single.design.panels if p.id.startswith("liner-")} == {"liner-wall-left-front-low", "liner-wall-left-front-up"}


def test_it_stops_what_the_single_layer_does_not(ev: VariantEvaluation, single: VariantEvaluation) -> None:
    assert haz(single.design)["HAZ-03"] < 1.0 < haz(ev.design)["HAZ-03"]


def test_suction_is_counted_once(ev: VariantEvaluation, single: VariantEvaluation) -> None:
    """The same air pushes on the same area however many layers the wall has."""
    a, b = (next(c for c in e.fea.load_cases if c.id == "vacuum-suction-400pa") for e in (single, ev))
    assert a.base_shear_n == pytest.approx(b.base_shear_n, abs=1.0)
    assert a.max_displacement_mm == pytest.approx(b.max_displacement_mm, rel=0.02)


def test_openings_fit_what_passes_through_them(ev: VariantEvaluation) -> None:
    assert not audit_plywood(ev.design).static_collisions
    for pid in ("airflow-inlet-g4-cassette", "elec-cable-grommet"):
        delta = (0.0, 8.0, 0.0) if pid.startswith("airflow") else (8.0, 0.0, 0.0)
        assert any("liner-" in h and pid in h for h in audit_plywood(moved(ev.design, pid, delta)).static_collisions)
    hole = next(p for p in ev.design.panels if p.id == "liner-wall-right-front-up").cutouts_mm[0]
    assert hole["d"] >= 60.0


def test_rear_panels_carry_their_second_layer(ev: VariantEvaluation, single: VariantEvaluation) -> None:
    new, old = ({d.id: d for d in e.design.doors} for e in (ev, single))
    for did in ("back-upper", "back-lower"):
        assert f"liner-hatch-{did}-in" in new[did].part_ids_primary
        assert new[did].leaf_mass_kg > old[did].leaf_mass_kg + 1.0


def test_double_layer_belongs_to_the_plywood_design_only() -> None:
    alu = get_preset_by_id("hybrid-3060-hinged").model_dump()
    with pytest.raises(ValueError, match="plywood design"):
        VariantSpec.model_validate({**alu, "wall_material": "wood-6mm-double"})
    assert compile_variant(get_preset_by_id("plywood-pine-double")).variant.wall_material == "wood-6mm-double"
