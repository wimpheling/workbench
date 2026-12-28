"""Plywood alternative: passes as designed, fails when broken, and leaves the aluminium design alone."""

from __future__ import annotations

import csv
import io

import ezdxf
import pytest
from enclosure_v4.compiler import compile_variant
from enclosure_v4.exports import export_cutlist_csv, export_fabrication_guide_md, export_panels_dxf
from enclosure_v4.plywood import PINE_LEAF, audit_plywood
from enclosure_v4.plywood_gate import SHEET, STOCK_MM, pack_lengths, pack_sheets, strip_bending
from enclosure_v4.schema import DesignGraph, VariantEvaluation, VariantSpec
from enclosure_v4.scoring import compute_ablation_impacts, evaluate_variant
from enclosure_v4.variants import get_preset_by_id


@pytest.fixture(scope="module")
def ev() -> VariantEvaluation:
    return evaluate_variant(get_preset_by_id("plywood-pine"))


@pytest.fixture(scope="module")
def design(ev: VariantEvaluation) -> DesignGraph:
    return ev.design


def moved(design: DesignGraph, prefix: str, delta: tuple[float, float, float]) -> DesignGraph:
    parts = [p.model_copy(update={"center_mm": tuple(a + b for a, b in zip(p.center_mm, delta, strict=True))}) if p.id.startswith(prefix) else p for p in design.visual_parts]
    return design.model_copy(update={"visual_parts": parts})


def test_passes_digitally_but_waits_for_measurements(ev: VariantEvaluation) -> None:
    assert ev.order is not None
    assert ev.order.failed_checks == []
    assert ev.order.digital_pass and not ev.order.ready_to_order
    assert "batten_size_mm" in {m.id for m in ev.order.measurements}
    assert "MEASURE BEFORE ORDERING" in export_fabrication_guide_md(ev)


def test_wrong_battens_block_the_gate(ev: VariantEvaluation) -> None:
    assert ev.order is not None
    good = {m.id: m.design_value for m in ev.order.measurements}
    spec = get_preset_by_id("plywood-pine")
    ready = evaluate_variant(spec.model_copy(update={"measurements": good}))
    assert ready.order is not None and ready.order.ready_to_order
    thick = evaluate_variant(spec.model_copy(update={"measurements": {**good, "batten_size_mm": 47.0}}))
    assert thick.order is not None and not thick.order.ready_to_order


def test_it_is_an_extra_option_with_the_same_interior() -> None:
    alu, wood = get_preset_by_id("hybrid-3060-hinged"), get_preset_by_id("plywood-pine")
    assert alu.detail_level == wood.detail_level == "order"
    assert alu.dimensions == wood.dimensions
    d = compile_variant(alu)
    assert not any(p.category == "timber" for p in d.visual_parts)
    assert not any(p.category == "extrusion" for p in compile_variant(wood).visual_parts)


def test_wood_choices_cannot_be_mixed_with_aluminium() -> None:
    wood = get_preset_by_id("plywood-pine").model_dump()
    for key, value in (("frame_profile", "3060-full"), ("hinge_class", "metal-heavy-duty"), ("detail_level", "concept"), ("roof_style", "three-panel-clamped")):
        with pytest.raises(ValueError, match="plywood design"):
            VariantSpec.model_validate({**wood, key: value})


def test_audit_catches_broken_parts(design: DesignGraph) -> None:
    clean = audit_plywood(design)
    assert not any((clean.static_collisions, clean.swept_collisions, clean.machine_conflicts, clean.unseated, clean.unfixed, clean.unsupported, clean.unmounted))
    assert audit_plywood(moved(design, "wall-left-front", (3.0, 0.0, 0.0))).static_collisions
    assert audit_plywood(moved(design, "wall-left-front", (0.0, 20.0, 0.0))).swept_collisions  # in the way of the near door
    assert audit_plywood(moved(design, "elec-stop-cradle", (0.0, 5.0, 0.0))).unmounted
    assert audit_plywood(moved(design, "elec-stop-cradle", (300.0, -500.0, 0.0))).machine_conflicts
    assert audit_plywood(moved(design, "hw-roofbar-l", (0.0, 0.0, -4.0))).unseated
    off = [f.model_copy(update={"points_mm": [(x, y + 25.0, z) for x, y, z in f.points_mm]}) if f.id == "fix-wall-left-front" else f for f in design.fixings]
    assert audit_plywood(design.model_copy(update={"fixings": off})).unsupported
    long = [f.model_copy(update={"screw_length_mm": 40.0}) if f.id.startswith("fix-trim-") else f for f in design.fixings]
    assert audit_plywood(design.model_copy(update={"fixings": long})).unfixed


def test_doors_open_only_in_the_right_order(design: DesignGraph) -> None:
    """The cover strips lock the second door of each pair until the first is open."""
    same = [d.model_copy(update={"opening_order": 0}) for d in design.doors]
    hits = audit_plywood(design.model_copy(update={"doors": same})).swept_collisions
    assert any("front-left" in h for h in hits) and any("left-far" in h for h in hits)


def test_estop_and_controller_are_outside_the_back_wall(design: DesignGraph) -> None:
    by_id = {p.id: p for p in design.visual_parts}
    face = by_id["wall-back-left"].center_mm[1] + by_id["wall-back-left"].size_mm[1] / 2
    for pid in ("elec-stop-cradle", "elec-shapeoko-controller"):
        assert by_id[pid].center_mm[1] - by_id[pid].size_mm[1] / 2 >= face
    assert by_id["elec-stop-cradle"].center_mm[0] < 200


def test_sheets_carry_the_racking_load(design: DesignGraph, ev: VariantEvaluation) -> None:
    from enclosure_v4.fea import run_fea

    bare = design.model_copy(update={"fixings": [f for f in design.fixings if not f.clamps_part_id.startswith(("wall-", "roof-"))]})
    assert run_fea(bare).conservative_max_racking_mm > 5 * ev.fea.conservative_max_racking_mm


def test_front_sill_needs_its_bolts(design: DesignGraph, ev: VariantEvaluation) -> None:
    from enclosure_v4.fea import run_fea

    loose = design.model_copy(update={"visual_parts": [p for p in design.visual_parts if p.catalog_id != "TABLE-BOLT-SET"]})
    vac = {tag: next(c for c in r.load_cases if c.id == "vacuum-suction-400pa").max_displacement_mm for tag, r in (("held", ev.fea), ("loose", run_fea(loose)))}
    assert vac["loose"] > 2 * vac["held"]


def test_stock_packing() -> None:
    bins = pack_lengths([1749.0, 1749.0, 600.0, 600.0, 640.0])
    assert len(bins) == 2 + 1 and all(sum(b) + 4 * (len(b) - 1) <= STOCK_MM for b in bins)
    assert pack_sheets([(1200.0, 1200.0)] * 2) == 1
    assert pack_sheets([(1300.0, 1200.0)] * 2) == 2
    with pytest.raises(ValueError, match="does not fit"):
        pack_sheets([(2500.0, 300.0)])
    assert SHEET == (2440.0, 1220.0)


def test_strip_bending_matches_hand_calculation() -> None:
    # 0.4 kPa over 425 mm = 0.17 N/mm on a 1070 mm span of 45x27 batten.
    sag, stress = strip_bending(425.0, 1070.0, 45.0, 27.0)
    assert stress == pytest.approx(0.17 * 1070**2 / 8 / (45 * 27**2 / 6), rel=1e-6)
    assert sag == pytest.approx(5 * 0.17 * 1070**4 / (384 * 6000 * 45 * 27**3 / 12), rel=1e-6)


def test_parts_list_covers_every_batten_and_is_cheaper(ev: VariantEvaluation) -> None:
    leaf = next(line for line in ev.bom.lines if line.catalog_id == PINE_LEAF)
    assert len(leaf.cut_lengths_mm) == sum(1 for p in ev.design.visual_parts if p.catalog_id == PINE_LEAF)
    alu = evaluate_variant(get_preset_by_id("hybrid-3060-hinged"))
    assert ev.bom.total_price_eur.nominal < 0.6 * alu.bom.total_price_eur.nominal
    assert ev.bom.total_mass_kg < alu.bom.total_mass_kg


def test_cut_list_includes_the_door_half_laps(ev: VariantEvaluation) -> None:
    rows = {r["id"]: r for r in csv.DictReader(io.StringIO(export_cutlist_csv(ev)))}
    doors = {d.id: d.leaf_width_mm for d in ev.design.doors}
    for did in ("front-left", "left-near"):
        assert float(rows[f"{did}-rail-top"]["dim_a_mm"]) == doors[did]


def test_front_door_middle_rails_stop_the_sheets_bowing(ev: VariantEvaluation) -> None:
    flex = {p.panel_id: p.vacuum_400pa_sag_mm for p in ev.fea.panel_flex}
    assert flex["front-left-glazing"] < 7.0
    assert next(i for i in ev.invariants if i.id == "STR-07").status == "pass"
    screws = next(f for f in ev.design.fixings if f.id == "fix-front-left-glazing")
    rail = next(p for p in ev.design.visual_parts if p.id == "front-left-rail-mid")
    assert sum(abs(z - rail.center_mm[2]) < 1 for _, _, z in screws.points_mm) >= 3


def test_dxf_holes_and_ablations(ev: VariantEvaluation) -> None:
    doc = ezdxf.read(io.StringIO(export_panels_dxf(ev).decode()))
    holes = {round(2 * c.dxf.radius, 1) for c in doc.modelspace().query("CIRCLE") if c.dxf.layer == "FIXING_HOLES"}
    assert {4.5, 8.0, 5.5} <= holes
    assert [i.field for i in compute_ablation_impacts(ev.design.variant)] == ["height_mm"]
