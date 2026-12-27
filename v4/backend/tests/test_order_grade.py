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
from enclosure_v4.exports import export_fabrication_guide_md, export_fixings_csv, export_panels_dxf
from enclosure_v4.geometry_checks import audit
from enclosure_v4.order_gate import worst_bite
from enclosure_v4.schema import DesignGraph, VariantEvaluation, VariantSpec
from enclosure_v4.scoring import evaluate_variant
from enclosure_v4.variants import get_preset_by_id

SLIDING = "hybrid-3060-sliding"


@pytest.fixture(scope="module")
def ev() -> VariantEvaluation:
    return evaluate_variant(get_preset_by_id(SLIDING))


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
    spec = get_preset_by_id(SLIDING)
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
    assert not any((clean.static_collisions, clean.swept_collisions, clean.machine_conflicts, clean.unseated, clean.unfixed, clean.unsupported))
    assert audit(moved(design, "wall-left-front", (3.0, 0.0, 0.0))).static_collisions
    # A bracket on the wall face that a sliding door has to pass.
    assert audit(moved(design, "left-rear-track-bracket-0", (0.0, 0.0, -60.0))).swept_collisions
    assert audit(moved(design, "elec-stop-cradle", (300.0, 300.0, 0.0))).machine_conflicts
    heel = [c.model_copy(update={"heel_mm": (c.heel_mm[0], c.heel_mm[1], c.heel_mm[2] + 4.0)}) if c.id == "hw-post-fl-b" else c
            for c in design.connectors]
    assert audit(design.model_copy(update={"connectors": heel})).unseated
    long = [f.model_copy(update={"screw_length_mm": 25.0}) if f.id == "fix-roof-panel-0-0" else f for f in design.fixings]
    assert audit(design.model_copy(update={"fixings": long})).unfixed
    off = [f.model_copy(update={"points_mm": [(x + 9.0, y, z) for x, y, z in f.points_mm]}) if f.id == "fix-trim-back-right-mid" else f
           for f in design.fixings]
    assert audit(design.model_copy(update={"fixings": off})).unsupported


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
    assert len(holes) == len(through)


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


def test_sliding_door_against_hand_statics(design: DesignGraph) -> None:
    door, trk = design.doors[2], design.sliding_tracks[0]
    base = mujoco_sim._run_hung_door(door, trk, roll_n=1.6, seal_n=8.0, guide_off=0.0)
    lean = mujoco_sim._run_hung_door(door, trk, roll_n=1.6, seal_n=8.0, guide_off=0.0, lean_n=40.0)
    weight = door.leaf_mass_kg * 9.81
    assert base["roll_min"] < weight / 2 < base["roll_max"]
    assert base["pct"] > 97 and base["steady"] == pytest.approx(9.6, abs=3.0)
    # 40 N at the handle, 0.6 m below the track, against a guide 1.08 m below it: about 23 N.
    assert 18 < lean["guide"] < 60
    slam = mujoco_sim._run_hung_door(door, trk, roll_n=1.6, seal_n=0.0, guide_off=0.0, slam=True)
    assert slam["stop"] > 50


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
