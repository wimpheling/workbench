"""Order-grade design: every check must pass as designed and fail when the design is broken."""

from __future__ import annotations

import csv
import io
import math

import ezdxf
import numpy as np
import pytest
from enclosure_v4 import fea, mujoco_sim
from enclosure_v4.airflow import run_airflow
from enclosure_v4.catalog import PANELS
from enclosure_v4.compiler import compile_variant
from enclosure_v4.exports import export_fabrication_guide_md, export_fixings_csv, export_panels_dxf
from enclosure_v4.geometry_checks import audit
from enclosure_v4.order_gate import left_reach_mm, worst_bite
from enclosure_v4.schema import DesignGraph, VariantEvaluation, VariantSpec
from enclosure_v4.scoring import evaluate_variant
from enclosure_v4.variants import get_preset_by_id

ORDERABLE = "hybrid-3060-hinged"


@pytest.fixture(scope="module")
def ev() -> VariantEvaluation:
    return evaluate_variant(get_preset_by_id(ORDERABLE))


@pytest.fixture(scope="module")
def design(ev: VariantEvaluation) -> DesignGraph:
    return ev.design


def moved(design: DesignGraph, part: str, delta: tuple[float, float, float]) -> DesignGraph:
    parts = [
        p.model_copy(update={"center_mm": tuple(a + b for a, b in zip(p.center_mm, delta, strict=True))}) if p.id == part else p
        for p in design.visual_parts
    ]
    return design.model_copy(update={"visual_parts": parts})


def test_passes_digitally_but_waits_for_measurements(ev: VariantEvaluation) -> None:
    assert ev.order is not None
    assert ev.order.failed_checks == []
    assert ev.order.digital_pass and not ev.order.ready_to_order
    assert all(m.status == "unknown" for m in ev.order.measurements)


def test_measurements_open_or_block_the_gate(ev: VariantEvaluation) -> None:
    assert ev.order is not None
    good = {m.id: m.design_value for m in ev.order.measurements}
    spec = get_preset_by_id(ORDERABLE)
    ready = evaluate_variant(spec.model_copy(update={"measurements": good}))
    assert ready.order is not None and ready.order.ready_to_order
    tall = evaluate_variant(spec.model_copy(update={"measurements": {**good, "machine_height_mm": 850.0}}))
    assert tall.order is not None and not tall.order.ready_to_order
    assert tall.order.summary.startswith("Do not order")


def test_concepts_can_never_be_ordered() -> None:
    e = evaluate_variant(get_preset_by_id("hybrid-3060-liftoff-framed"))
    assert e.scorecard.all_hard_passed
    assert e.order is not None and not e.order.digital_pass and not e.order.ready_to_order
    assert "NOT ORDERABLE" in export_fabrication_guide_md(e)
    with pytest.raises(ValueError, match="Order-level detail"):
        VariantSpec.model_validate({**get_preset_by_id("v3-baseline").model_dump(), "detail_level": "order"})


def test_geometry_audit_catches_broken_parts(design: DesignGraph) -> None:
    clean = audit(design)
    assert not any((clean.static_collisions, clean.swept_collisions, clean.machine_conflicts, clean.unseated, clean.unfixed, clean.unsupported, clean.unmounted))
    assert audit(moved(design, "wall-left-front", (3.0, 0.0, 0.0))).static_collisions
    # The E-stop holder left in the path of the open left door.
    assert audit(moved(design, "elec-stop-cradle", (-350.0, -500.0, 0.0))).swept_collisions
    assert audit(moved(design, "elec-stop-cradle", (300.0, -400.0, 0.0))).machine_conflicts
    heel = [c.model_copy(update={"heel_mm": (c.heel_mm[0], c.heel_mm[1], c.heel_mm[2] + 4.0)}) if c.id == "hw-post-fl-b" else c
            for c in design.connectors]
    assert audit(design.model_copy(update={"connectors": heel})).unseated
    long = [f.model_copy(update={"screw_length_mm": 25.0}) if f.id == "fix-roof-panel-0-0" else f for f in design.fixings]
    assert audit(design.model_copy(update={"fixings": long})).unfixed
    off = [f.model_copy(update={"points_mm": [(x + 9.0, y, z) for x, y, z in f.points_mm]}) if f.id == "fix-hatch" else f
           for f in design.fixings]
    assert audit(design.model_copy(update={"fixings": off})).unsupported


def test_floating_parts_are_caught(design: DesignGraph) -> None:
    """The E-stop holder once hung in mid-air off a corner while every check passed."""
    for part, delta in (("elec-stop-cradle", (0.0, 5.0, 0.0)), ("elec-stop-cradle", (-190.0, -2000.0, 0.0)),
                        ("airflow-inlet-g4-cassette", (-33.0, 0.0, 0.0)), ("front-left-handle", (0.0, -5.0, 0.0))):
        assert any(part in issue for issue in audit(moved(design, part, delta)).unmounted), part
    bare = design.model_copy(update={"mounts": [m for m in design.mounts if m.part_id != "elec-shapeoko-controller"]})
    assert any("elec-shapeoko-controller" in i for i in audit(bare).unmounted)


def test_estop_and_controller_are_outside_the_back_wall(design: DesignGraph) -> None:
    by_id = {p.id: p for p in design.visual_parts}
    wall = by_id["wall-back-left"]
    for pid in ("elec-stop-cradle", "elec-shapeoko-controller"):
        p = by_id[pid]
        assert p.center_mm[1] - p.size_mm[1] / 2 >= wall.center_mm[1] + wall.size_mm[1] / 2
    assert by_id["elec-stop-cradle"].center_mm[0] < 200


def test_left_door_needs_its_aisle() -> None:
    spec = get_preset_by_id(ORDERABLE)
    tight = compile_variant(spec.model_copy(update={"dimensions": spec.dimensions.model_copy(update={"left_wall_clearance_mm": 720.0})}))
    assert tight.variant.dimensions.left_wall_clearance_mm - left_reach_mm(tight) < 50.0


def test_every_joint_has_real_connectors(design: DesignGraph) -> None:
    ids = {p.id for p in design.visual_parts}
    assert all(j.connector_ids for j in design.joints)
    assert all(c.visual_part_id in ids and set(c.joins_part_ids) <= ids for c in design.connectors)


def test_bom_is_counted_from_the_model(ev: VariantEvaluation) -> None:
    qty = {line.catalog_id: line.quantity for line in ev.bom.lines}
    parts = ev.design.visual_parts
    assert qty["CBR3030"] == sum(p.step_mesh_id == "CBR3030" for p in parts)
    assert qty["CJP3030L"] == sum(p.step_mesh_id == "CJP3030L" for p in parts)
    hinge_screws = sum(len(f.points_mm) for f in ev.design.fixings if f.fastener_catalog_id == "HINGE-BOLT-M8")
    assert hinge_screws == 4 * qty["HINGE-ZN-HEAVY"] <= qty["HINGE-BOLT-M8"]
    assert "FSP08-GLAZING-M" not in qty


def test_exports_carry_every_hole(ev: VariantEvaluation) -> None:
    doc = ezdxf.read(io.StringIO(export_panels_dxf(ev).decode()))
    holes = [e for e in doc.modelspace().query("CIRCLE") if e.dxf.layer == "FIXING_HOLES"]
    rows = list(csv.DictReader(io.StringIO(export_fixings_csv(ev))))
    through = [r for r in rows if r["kind"] == "screw" and r["item"] != "HINGE-BOLT-M8"]
    # The controller board's four holes appear on both the board and the wall.
    bolts = sum(len(m.points_mm) * (2 if m.part_id == "elec-controller-board" else 1) for m in ev.design.mounts if m.kind == "bolt" and m.hole_mm)
    assert len(holes) == len(through) + bolts


def test_panes_hold_and_the_old_cut_size_would_not(ev: VariantEvaluation) -> None:
    assert worst_bite(ev.design, ev.fea)[0] >= 3.0
    old = [g.model_copy(update={"nominal_bite_mm": 0.0}) for g in ev.design.glazing]
    assert worst_bite(ev.design.model_copy(update={"glazing": old}), ev.fea)[0] < 0


def test_relief_hole_caps_blocked_inlet_suction(design: DesignGraph) -> None:
    air = run_airflow(design)
    assert air.fault_pa < 400.0
    shut = [p.model_copy(update={"cutouts_mm": []}) if p.id == "wall-right-front" else p for p in design.panels]
    assert run_airflow(design.model_copy(update={"panels": shut})).fault_pa > 1.5 * air.fault_pa


def test_plate_solution_matches_its_limits() -> None:
    e, nu, t, a = 2300.0, 0.37, 5.0, 800.0
    # Tiny load: Navier's exact centre deflection for a simply supported square plate.
    q = 1e-9
    d = e * t**3 / (12 * (1 - nu**2))
    w, _, _ = fea.plate_large_deflection(q, a, a, t, e, nu)
    assert w == pytest.approx(0.00406 * q * a**4 / d, rel=0.03)
    # Real load: stiffer than linear, and it satisfies its own equation.
    q = 4e-4
    w, stress, pull = fea.plate_large_deflection(q, a, a, t, e, nu)
    al = math.pi / a
    assert d * (2 * al**2) ** 2 * w + e * t * 2 * al**4 / 16 * w**3 == pytest.approx(16 * q / math.pi**2, rel=1e-9)
    assert w < 0.00406 * q * a**4 / d
    assert 0 < stress < PANELS["PC-5MM"].allowable_stress_mpa and pull > 0


def test_frame_load_cases_balance(ev: VariantEvaluation) -> None:
    for lc in ev.fea.load_cases:
        assert lc.equilibrium_residual < 1e-6
    rack = next(lc for lc in ev.fea.load_cases if lc.id == "lateral-racking-conservative")
    assert rack.base_shear_n == pytest.approx(math.hypot(106, 106), rel=1e-3)


def test_vacuum_pull_against_hand_statics(ev: VariantEvaluation) -> None:
    left = next(d for d in ev.design.doors if d.side == "left-rear")
    t = next(t for t in ev.mujoco.door_tests if t.door_id == "left-rear")
    p = run_airflow(ev.design).operating_pa
    half = p * left.leaf_width_mm * left.leaf_height_mm / 1e6 / 2
    assert t.vacuum_on_peak_force_n - t.peak_pull_force_n - mujoco_sim.MAGNET_N == pytest.approx(half, rel=0.05)


def test_diverged_simulation_is_never_reported_as_a_result(design: DesignGraph, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object, **__: object) -> None:
        raise mujoco_sim.SimulationDiverged("solver reset at t=0.024 s")

    monkeypatch.setattr(mujoco_sim, "_run_hose", boom)
    res = mujoco_sim._sim_hose_routing(design)
    assert res.snagged_or_kinked and not res.solver_stable


def test_guard_detects_a_real_solver_reset() -> None:
    mj = mujoco_sim.mujoco
    model = mj.MjModel.from_xml_string("<mujoco><worldbody><body><freejoint/><geom size='.1' mass='1'/></body></worldbody></mujoco>")
    data = mj.MjData(model)
    mujoco_sim._step(model, data)
    data.qvel[0] = np.nan
    with pytest.raises(mujoco_sim.SimulationDiverged):
        mujoco_sim._step(model, data)


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("back", [False, True])
@pytest.mark.parametrize("ei", [0.03, 0.07, 0.21])
def test_hose_drag_over_stiffness_side_and_direction(design: DesignGraph, ei: float, side: int, back: bool) -> None:
    drag, radius, _, _ = mujoco_sim._run_hose(design, ei, False, side, back, 0.5)
    assert drag < 22.0
    assert radius > design.hose.min_bend_radius_mm
