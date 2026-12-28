"""Order-grade invariants and the gate that decides whether anything may be ordered."""

from __future__ import annotations

from .catalog import sheet_fastener
from .fea import run_fea
from .impact import impact_invariants
from .plywood import is_plywood
from .plywood_gate import WOOD_PHYSICAL_ONLY, plywood_invariants, without_glue
from .schema import (
    AirflowReport,
    DesignGraph,
    FeaReport,
    InvariantResult,
    MeasurementItem,
    MujocoReport,
    OrderReadiness,
)

MIN_BITE = 3.0
SCREW_SLIP_MIN = 0.67


def worst_bite(design: DesignGraph, fea: FeaReport) -> tuple[float, str]:
    """Smallest slot engagement left on any pane edge after every loss is stacked up."""
    pull = {p.panel_id: p.edge_pull_in_mm for p in fea.panel_flex}
    rows = [
        (g.nominal_bite_mm - g.thermal_loss_mm - g.cut_tolerance_loss_mm - g.position_loss_mm - pull.get(g.panel_id, 0.0), g.panel_id)
        for g in design.glazing
    ]
    return min(rows) if rows else (0.0, "none")


PLUG_SPACE_MM = 70.0


def rear_face_mm(design: DesignGraph) -> float:
    w = next(p for p in design.panels if p.id == "wall-back-left")
    return w.center_mm[1] + w.size_mm[1] / 2


def left_reach_mm(design: DesignGraph) -> float:
    """How far the left door reaches out from the wall face as it swings."""
    wall = next(p for p in design.panels if p.id == "wall-left-front")
    face = wall.center_mm[0] - wall.size_mm[0] / 2
    return max(d.leaf_width_mm + 3.0 + face - d.hinge_pivot_mm[0] for d in design.doors if d.side == "left-rear")


def order_invariants(design: DesignGraph, fea: FeaReport, mj: MujocoReport, air: AirflowReport) -> list[InvariantResult]:
    out: list[InvariantResult] = []

    def check(cid: str, cat: str, sev: str, title: str, val: float, lim: float, unit: str, cmp: str, prov: str, msg: str) -> None:
        ok = val <= lim if cmp == "<=" else val >= lim
        out.append(InvariantResult(
            id=cid, category=cat, severity=sev, status="pass" if ok else ("fail" if sev == "hard" else "warn"),  # type: ignore[arg-type]
            title=title, measured=round(val, 2), limit=round(lim, 2), unit=unit, comparison=cmp, provenance=prov, message=msg))  # type: ignore[arg-type]

    clr = design.clearance
    wood = is_plywood(design.variant)
    # Wood sheets are glued as well as screwed; screw loads are judged as if the glue were gone.
    bare = run_fea(without_glue(design)) if wood else fea

    def none_of(cid: str, cat: str, title: str, items: list[str], ok_msg: str, prov: str = "verified-spec") -> None:
        check(cid, cat, "hard", title, float(len(items)), 0.0, "issues", "<=", prov, ok_msg if not items else "; ".join(items[:4]))

    none_of("ORD-01", "geometry", "Every joint has a bracket seated on both bars", clr.seating_issues,
            f"{len(design.connectors)} brackets each seat flat on both bars they join.")
    none_of("ORD-02", "geometry", "Every sheet and hinge is screwed to the frame", clr.fixing_issues,
            f"{sum(len(f.points_mm) for f in design.fixings)} screws land on a bar, have enough grip and keep 10 mm of edge.")
    none_of("ORD-03", "geometry", "Doors move through full travel without hitting anything", clr.swept_collisions,
            "Every hinged door and lift-off panel moves clear.")
    none_of("ORD-04", "geometry", "Machine travel envelope is clear of every part", clr.machine_conflicts,
            "Nothing enters the assumed machine travel envelope.", "assumed")
    if wood:
        out += plywood_invariants(design, bare)
    else:
        bite, pane = worst_bite(design, fea)
        check("ORD-05", "geometry", "hard", "Polycarbonate stays in its slots (cold, badly cut, under suction)", bite, MIN_BITE, "mm", ">=",
              "datasheet-estimate", f"Worst remaining engagement {bite:.1f} mm on {pane}.")
        need = max((g.thermal_growth_need_mm - g.edge_gap_mm for g in design.glazing), default=99.0)
        check("ORD-06", "geometry", "hard", "Polycarbonate can expand without jamming in the frame", need, 0.0, "mm short", "<=",
              "datasheet-estimate", f"Edge gap exceeds worst expansion by {-need:.1f} mm.")
    none_of("ORD-07", "mounting", "Every part is held by something real", clr.mounting_issues,
            f"All {len(design.visual_parts)} parts trace back to the frame, and {len(design.mounts)} accessories have declared fixings.")
    dims = design.variant.dimensions
    left = max((d for d in design.doors if d.side == "left-rear"), key=lambda d: d.leaf_width_mm)
    spare = dims.left_wall_clearance_mm - left_reach_mm(design)
    check("ORD-08", "geometry", "hard", "Open left door leaves room in the aisle", spare, 50.0, "mm", ">=", "assumed",
          f"The open {left.leaf_width_mm:.0f} mm door leaves {spare:.0f} mm of the {dims.left_wall_clearance_mm:.0f} mm aisle.")
    deep = max(p.center_mm[1] + p.size_mm[1] / 2 for p in design.visual_parts if p.id.startswith("elec-")) - rear_face_mm(design)
    check("ORD-09", "geometry", "hard", "Controller, plugs and hand space fit behind the enclosure", dims.rear_wall_clearance_mm - deep - PLUG_SPACE_MM,
          0.0, "mm", ">=", "assumed", f"Controller stands {deep:.0f} mm off the wall; {PLUG_SPACE_MM:.0f} mm is kept for plugs.")
    hatch = max((d for d in design.doors if d.mechanism == "lift-off-hatch"), key=lambda d: d.leaf_mass_kg)
    check("ORD-10", "mounting", "hard", "Rear hatch is light enough for one person", hatch.leaf_mass_kg, 10.0, "kg", "<=", "datasheet-estimate",
          f"Heaviest lift-off panel weighs {hatch.leaf_mass_kg:.1f} kg" + ("." if wood else " and rests on a ledge while the knobs go in."))
    vac = max((t.vacuum_on_peak_force_n for t in mj.door_tests), default=0.0)
    check("DYN-04", "dynamics", "advisory", "Pull to open a hinged door with the vacuum running", vac, 90.0, "N", "<=", "assumed",
          f"Peak pull {vac:.0f} N against suction and the magnetic catch.")
    slip = sheet_fastener(next(f.fastener_catalog_id for f in design.fixings if f.clamps_part_id.startswith("wall-"))).slip_load_n
    fast = max(lc.panel_fastener_utilization for lc in bare.load_cases)
    check("STR-08", "structure", "hard", "Most loaded panel screw against joint slip", fast * 100, SCREW_SLIP_MIN * 100, "%", "<=", "assumed",
          f"Worst screw carries {fast*100:.0f}% of an assumed {slip:.0f} N limit.")
    anchors = len({p.id.split("-")[3] for p in design.visual_parts if p.id.startswith("hw-table-anchor-")})
    pull_n = max(max(lc.max_uplift_n for lc in fea.load_cases), max(lc.base_shear_n for lc in fea.load_cases) / max(1, anchors))
    check("STR-09", "structure", "hard", "Table hold-down load per bracket", pull_n, 200.0, "N", "<=", "assumed", f"Worst hold-down sees {pull_n:.0f} N.")
    check("AIR-02", "airflow", "hard", "Suction with the inlet completely blocked", air.fault_pa, 400.0, "Pa", "<=", "datasheet-estimate",
          f"The relief hole limits a blocked inlet to {air.fault_pa:.0f} Pa; structure is checked at 400 Pa.")
    rise = max(c.air_rise_k for c in air.cases)
    check("AIR-03", "airflow", "advisory", "Air temperature rise at full router power", rise, 20.0, "K", "<=", "assumed",
          f"Up to {rise:.0f} K above the room with the router at full input power.")
    diverged = [t.door_id for t in mj.door_tests if not t.solver_stable] + ([] if mj.hose_test.solver_stable else ["hose"])
    resid = max(lc.equilibrium_residual for lc in fea.load_cases)
    out += impact_invariants(design)
    none_of("SOL-01", "solver", "Simulations stayed stable and in equilibrium", diverged,
            f"No solver resets; worst force residual {resid:.0e} of the applied load.")
    return out


def measurement_items(design: DesignGraph, mj: MujocoReport) -> list[MeasurementItem]:
    m, h, dims = design.machine, design.hose, design.variant.dimensions
    wood = is_plywood(design.variant)
    rim = 102.0 if wood else 60.0  # both frame sides, plus the plywood overhang
    assert m is not None
    got = design.variant.measurements
    rows: list[tuple[str, str, str, str, float, float | None, float | None, list[str]]] = [
        ("machine_height_mm", "Machine height with the Z axis fully up",
         "Table surface to the highest point of the router, Sweepy and hose cuff.", "mm",
         dims.machine_obstacle_height_mm, None, dims.machine_obstacle_height_mm + h.available_headroom_mm - h.required_loop_height_mm,
         ["posts", "wall panels", "doors"]),
        ("overhang_front_mm", "Front overhang past the machine feet",
         "Jog fully forward; frame front face to the furthest point, dust boot included.", "mm",
         m.overhang_front_mm, None, m.overhang_front_mm + m.clearance_front_mm, ["depth cuts"]),
        ("overhang_rear_mm", "Rear overhang past the machine feet", "Jog fully back; include cables and connectors.", "mm",
         m.overhang_rear_mm, None, m.overhang_rear_mm + m.clearance_rear_mm, ["depth cuts"]),
        ("overhang_left_mm", "Left overhang past the machine feet", "Jog fully left.", "mm",
         m.overhang_left_mm, None, m.overhang_left_mm + m.clearance_left_mm, ["width cuts"]),
        ("overhang_right_mm", "Right overhang past the machine feet", "Jog fully right; include the cable chain.", "mm",
         m.overhang_right_mm, None, m.overhang_right_mm + m.clearance_right_mm, ["width cuts"]),
        ("hose_od_mm", "Vacuum hose outside diameter", "Calipers on the ribs and on the cuff that passes through the roof.", "mm",
         dims.hose_od_mm, None, dims.hose_od_mm + 20.0, ["roof panel hole", "printed collar"]),
        ("hose_bend_radius_mm", "Smallest hose bend before it kinks", "Bend it by hand; measure the inside radius just before it flattens.",
         "mm", dims.hose_min_bend_radius_mm, None, mj.hose_test.min_bend_radius_mm, ["hose boom"]),
        ("table_width_mm", "Table top width", "Left to right, clear flat surface.", "mm", dims.width_mm + rim, dims.width_mm + rim, None, ["width cuts"]),
        ("table_depth_mm", "Table top depth", "Front to back. The enclosure grew 100 mm in depth.", "mm",
         dims.depth_mm + rim, dims.depth_mm + rim, None, ["depth cuts"]),
        ("left_clearance_mm", "Free space left of the enclosure", "From the enclosure's left face to the nearest obstacle. The hinged door swings here.", "mm",
         dims.left_wall_clearance_mm, left_reach_mm(design) + 50.0, None, ["left door width"]),
        ("rear_clearance_mm", "Free space behind the enclosure", "From where the back wall will be. The enclosure is 100 mm deeper than before.", "mm",
         dims.rear_wall_clearance_mm, 300.0, None, ["controller position", "rear hatch"]),
        ("pendant_width_mm", "E-stop pendant width", "Widest point of the pendant body. It must also be under 35 mm thick to fit the holder.", "mm", 100.0, None, 104.0, ["printed E-stop holder"]),
        ("controller_cable_reach_mm", "Shortest controller cable, free length",
         "From the machine's cable exit to the plug. The controller sits outside the back wall, near the middle.", "mm", 2000.0, 2000.0, None, ["controller mount"]),
    ]
    if wood:
        rows.append(("batten_size_mm", "Real size of the 45 mm battens", "Calipers on several battens, both ways. Shops sell 44, 45 and 47 mm under similar names.", "mm",
                     45.0, 44.5, 45.5, ["every cut length", "doors", "bracket positions"]))
    out: list[MeasurementItem] = []
    for cid, title, how, unit, design_v, lo, hi, blocks in rows:
        v = got.get(cid)
        ok = v is not None and (lo is None or v >= lo) and (hi is None or v <= hi)
        out.append(MeasurementItem(
            id=cid, title=title, how=how, unit=unit, design_value=round(design_v, 1), accept_min=None if lo is None else round(lo, 1),
            accept_max=None if hi is None else round(hi, 1), measured=v, status="unknown" if v is None else ("pass" if ok else "fail"), blocks=blocks))
    return out


PHYSICAL_ONLY = [
    "Bracket stiffness and slip: build one CBR3030 + CJP3030L corner and load it before trusting the drift figures.",
    "GN 237 hinge strength: the maker publishes no load rating.",
    "Seam leakage: assumed; it sets how hard the doors pull shut.",
    "E-stop reach: stand where you work and check you can hit it with every door open.",
    "Noise and dust escape: not simulated.",
    "60x60 roof beam: section properties are catalogue estimates; confirm the profile Reiman supplies.",
]


def order_readiness(design: DesignGraph, invariants: list[InvariantResult], mj: MujocoReport) -> OrderReadiness:
    failed = [f"{i.id}: {i.title}" for i in invariants if i.severity == "hard" and i.status != "pass"]
    if design.variant.detail_level != "order":
        return OrderReadiness(
            detail_level="concept", digital_pass=False, ready_to_order=False, failed_checks=failed,
            summary="Comparison concept only. Connectors, fixings and door hardware are not modelled, so it cannot be ordered.")
    items = measurement_items(design, mj)
    open_ = [i for i in items if i.status != "pass"]
    ok = not failed
    if not ok:
        summary = f"{len(failed)} hard check(s) fail. Do not order."
    elif outside := [i for i in items if i.status == "fail"]:
        summary = f"Do not order: {', '.join(i.title.lower() for i in outside)} is outside what this design allows."
    elif open_:
        summary = f"Every digital check passes. {len(open_)} measurement(s) still needed before ordering."
    else:
        summary = "Every digital check passes and every measurement is inside its limits."
    return OrderReadiness(detail_level="order", digital_pass=ok, ready_to_order=ok and not open_, failed_checks=failed,
                          measurements=items, physical_only=WOOD_PHYSICAL_ONLY if is_plywood(design.variant) else PHYSICAL_ONLY, summary=summary)


__all__ = ["order_invariants", "order_readiness", "worst_bite"]
