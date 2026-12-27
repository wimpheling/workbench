"""BOM CSV, cut-list CSV, 1:1 mm DXF outlines, ISO-10303-21 STEP AP214 solids,
dynamic Fabrication Guide Markdown, Quotation ZIP pack, and JSON Schema exports.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import ezdxf as _ezdxf

from .catalog import sheet_fastener
from .order_detail import mount_holes, panel_axes, panel_holes
from .plywood import cut_length_mm, is_plywood
from .schema import ComparisonSummary, DesignGraph, VariantEvaluation, VariantSpec

ezdxf: Any = _ezdxf


def export_bom_csv(ev: VariantEvaluation) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "catalog_id",
            "category",
            "name",
            "supplier",
            "product_code",
            "quantity",
            "unit",
            "total_length_m",
            "total_area_m2",
            "mass_kg",
            "price_min_eur",
            "price_nominal_eur",
            "price_max_eur",
            "provenance",
            "notes",
        ]
    )
    for line in ev.bom.lines:
        w.writerow(
            [
                line.catalog_id,
                line.category,
                line.name,
                line.supplier,
                line.product_code,
                line.quantity,
                line.unit,
                line.total_length_m,
                line.total_area_m2,
                line.mass_kg,
                line.total_price_eur.min,
                line.total_price_eur.nominal,
                line.total_price_eur.max,
                line.provenance,
                line.notes,
            ]
        )
    w.writerow(
        [
            "TOTAL",
            "",
            f"Variant: {ev.design.variant.name} (rev {ev.design.revision})",
            "",
            "",
            "",
            "",
            "",
            "",
            ev.bom.total_mass_kg,
            ev.bom.total_price_eur.min,
            ev.bom.total_price_eur.nominal,
            ev.bom.total_price_eur.max,
            ev.bom.total_price_eur.provenance,
            f"Verified/datasheet cost share: {ev.bom.verified_cost_share_pct}%",
        ]
    )
    return buf.getvalue()


def export_cutlist_csv(ev: VariantEvaluation) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["kind", "id", "name", "catalog_id", "assembly", "dim_a_mm", "dim_b_mm", "thickness_mm"])
    for vp in ev.design.visual_parts:
        if vp.category not in ("extrusion", "timber") or not vp.catalog_id:
            continue
        dims = sorted(vp.size_mm)
        w.writerow(
            [
                vp.category,
                vp.id,
                vp.name,
                vp.catalog_id,
                vp.assembly,
                cut_length_mm(vp),
                round(dims[1], 1),
                round(dims[0], 1),
            ]
        )
    for pnl in ev.design.panels:
        dims = sorted(pnl.size_mm)
        w.writerow(
            [
                "panel",
                pnl.id,
                pnl.name,
                pnl.catalog_id,
                pnl.assembly,
                round(dims[2], 1),
                round(dims[1], 1),
                round(dims[0], 1),
            ]
        )
    return buf.getvalue()


def export_fixings_csv(ev: VariantEvaluation) -> str:
    """Every bracket and screw with its world position (mm)."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["kind", "group", "item", "x_mm", "y_mm", "z_mm", "holds", "into"])
    for c in ev.design.connectors:
        w.writerow(["bracket", c.id, c.catalog_id, *c.heel_mm, c.joins_part_ids[0], c.joins_part_ids[1]])
    for f in ev.design.fixings:
        for pt in f.points_mm:
            w.writerow(["screw", f.id, f.fastener_catalog_id, *pt, f.clamps_part_id, " or ".join(f.into_part_ids)])
    for m in ev.design.mounts:
        for pt in m.points_mm:
            w.writerow([m.kind, m.id, f"{m.hole_mm:g} mm hole" if m.hole_mm else "drill to suit", *(round(c, 1) for c in pt), m.part_id, m.host_part_id])
    return buf.getvalue()


def export_panels_dxf(ev: VariantEvaluation) -> bytes:
    """Export 1:1 millimetre closed DXF outlines + interior CNC cutouts (intake, exhaust, cable) of all panels."""
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    msp = doc.modelspace()
    doc.layers.add("CUT_OUTLINE", color=1)
    doc.layers.add("CUTOUTS", color=5)
    doc.layers.add("FIXING_HOLES", color=6)
    doc.layers.add("LABELS", color=3)

    cursor_x = 0.0
    cursor_y = 0.0
    row_h = 0.0
    max_row_w = 3200.0
    gap = 60.0

    for pnl in ev.design.panels:
        dims = sorted(pnl.size_mm)
        t, h, w = dims[0], dims[1], dims[2]
        if cursor_x + w > max_row_w and cursor_x > 0:
            cursor_x = 0.0
            cursor_y += row_h + gap
            row_h = 0.0

        pts = [
            (cursor_x, cursor_y),
            (cursor_x + w, cursor_y),
            (cursor_x + w, cursor_y + h),
            (cursor_x, cursor_y + h),
            (cursor_x, cursor_y),
        ]
        msp.add_lwpolyline(pts, dxfattribs={"layer": "CUT_OUTLINE"})
        for cut in pnl.cutouts_mm:
            cx_c = cursor_x + float(cut.get("cx", w / 2.0))
            cy_c = cursor_y + float(cut.get("cy", h / 2.0))
            if float(cut.get("kind", 0.0)) >= 0.5:
                # Circular cutout (e.g. Ø64 mm roof hose bulkhead, Ø50 mm cable pass-through)
                rad = float(cut.get("d", 50.0)) / 2.0
                msp.add_circle((cx_c, cy_c), rad, dxfattribs={"layer": "CUTOUTS"})
            else:
                # Rectangular cutout (e.g. 240×80 mm acoustic intake aperture)
                rw = float(cut.get("w", 80.0))
                rh = float(cut.get("h", 80.0))
                rpts = [
                    (cx_c - rw / 2.0, cy_c - rh / 2.0),
                    (cx_c + rw / 2.0, cy_c - rh / 2.0),
                    (cx_c + rw / 2.0, cy_c + rh / 2.0),
                    (cx_c - rw / 2.0, cy_c + rh / 2.0),
                    (cx_c - rw / 2.0, cy_c - rh / 2.0),
                ]
                msp.add_lwpolyline(rpts, dxfattribs={"layer": "CUTOUTS"})
        holes = panel_holes(pnl, ev.design.fixings)
        for hu, hv, screw_id in holes:
            hole = 8.0 if pnl.id.endswith("-glazing") else sheet_fastener(screw_id).hole_mm
            msp.add_circle((cursor_x + hu, cursor_y + hv), hole / 2, dxfattribs={"layer": "FIXING_HOLES"})
        for hu, hv, dia in mount_holes(pnl, ev.design.mounts):
            msp.add_circle((cursor_x + hu, cursor_y + hv), dia / 2, dxfattribs={"layer": "FIXING_HOLES"})
        up = ""
        if ev.design.fixings:
            au, av = panel_axes(pnl)
            k = "xyz".index(pnl.normal_axis)
            towards = 1 if (au, av) in ((0, 1), (1, 2), (2, 0)) else -1
            up = f" | seen from the {'+' if towards > 0 else '-'}{'XYZ'[k]} side"
            if any("CSK" in f for _, _, f in holes):
                up += " | countersink the outer face" if not pnl.id.startswith(("front-stop", "left-stop")) else " | countersink the inner face"
        msp.add_text(
            f"{pnl.id} ({pnl.catalog_id}) {w:.1f}x{h:.1f}x{t:.1f}mm{up}",
            dxfattribs={"layer": "LABELS", "height": 22.0, "insert": (cursor_x + 20.0, cursor_y + h / 2.0)},
        )
        cursor_x += w + gap
        row_h = max(row_h, h)

    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _clean_step_str(text: str) -> str:
    return text.replace("'", "").replace("\n", " ")[:60]


def export_assembly_step(ev: VariantEvaluation) -> bytes:
    """Export a valid ISO-10303-21 STEP AP214 B-rep solid assembly in millimetres.

    Every physical VisualPart (excluding reference envelopes) is emitted as a
    topologically valid, watertight 6-face MANIFOLD_SOLID_BREP so any CAD tool
    (FreeCAD, Fusion 360, SolidWorks, OpenCascade) imports it directly at 1:1 mm.
    """
    entities: list[str] = []

    def add(body: str) -> int:
        idx = len(entities) + 1
        entities.append(f"#{idx}={body};")
        return idx

    # Application context & mm unit system
    app_ctx = add("APPLICATION_CONTEXT('automotive design')")
    add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app_ctx})")
    prod_ctx = add(f"PRODUCT_CONTEXT('',#{app_ctx},'mechanical')")
    prod_name = _clean_step_str(ev.design.variant.id)
    prod = add(f"PRODUCT('{prod_name}','{prod_name}','Workbench V4 rev {ev.design.revision}',(#{prod_ctx}))")
    pdf = add(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    pdc = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app_ctx},'design')")
    pdef = add(f"PRODUCT_DEFINITION('design','',#{pdf},#{pdc})")
    pds = add(f"PRODUCT_DEFINITION_SHAPE('','',#{pdef})")

    u_len = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    u_ang = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    u_sol = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    unc = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-05),#{u_len},'distance_accuracy_value','confusion accuracy')")
    geom_ctx = add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))GLOBAL_UNIT_ASSIGNED_CONTEXT((#{u_len},#{u_ang},#{u_sol}))REPRESENTATION_CONTEXT('Context3D','3D Context'))")

    origin = add("CARTESIAN_POINT('',(0.,0.,0.))")
    dir_z = add("DIRECTION('',(0.,0.,1.))")
    dir_x = add("DIRECTION('',(1.,0.,0.))")
    world_ax = add(f"AXIS2_PLACEMENT_3D('',#{origin},#{dir_z},#{dir_x})")

    # 6 outward face definitions on a box with corners 0..7:
    # 0:(x0,y0,z0), 1:(x1,y0,z0), 2:(x1,y1,z0), 3:(x0,y1,z0),
    # 4:(x0,y0,z1), 5:(x1,y0,z1), 6:(x1,y1,z1), 7:(x0,y1,z1)
    # Each face: (v0, v1, v2, v3) ordered CCW looking from OUTSIDE, plus outward normal & ref_dir
    face_defs = [
        ((0, 3, 2, 1), (0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),  # bottom -Z
        ((4, 5, 6, 7), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),   # top +Z
        ((0, 1, 5, 4), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),  # front -Y
        ((2, 3, 7, 6), (0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)),  # back +Y
        ((3, 0, 4, 7), (-1.0, 0.0, 0.0), (0.0, -1.0, 0.0)), # left -X
        ((1, 2, 6, 5), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),   # right +X
    ]

    # 12 canonical undirected edges (a < b)
    def build_box_solid(name: str, center: tuple[float, float, float], size: tuple[float, float, float]) -> int:
        cx, cy, cz = center
        hx, hy, hz = max(0.5, size[0] / 2.0), max(0.5, size[1] / 2.0), max(0.5, size[2] / 2.0)
        x0, x1 = cx - hx, cx + hx
        y0, y1 = cy - hy, cy + hy
        z0, z1 = cz - hz, cz + hz

        coords = [
            (x0, y0, z0),
            (x1, y0, z0),
            (x1, y1, z0),
            (x0, y1, z0),
            (x0, y0, z1),
            (x1, y0, z1),
            (x1, y1, z1),
            (x0, y1, z1),
        ]
        cp_ids = [add(f"CARTESIAN_POINT('',({p[0]:.4f},{p[1]:.4f},{p[2]:.4f}))") for p in coords]
        vp_ids = [add(f"VERTEX_POINT('',#{cp})") for cp in cp_ids]

        # Cache canonical edge_curve for undirected pair (min, max)
        edge_cache: dict[tuple[int, int], int] = {}

        def get_oriented_edge(u: int, v: int) -> int:
            key = (u, v) if u < v else (v, u)
            forward = u < v
            if key not in edge_cache:
                a, b = key
                dx = coords[b][0] - coords[a][0]
                dy = coords[b][1] - coords[a][1]
                dz = coords[b][2] - coords[a][2]
                length = (dx * dx + dy * dy + dz * dz) ** 0.5
                d_id = add(f"DIRECTION('',({dx/length:.6f},{dy/length:.6f},{dz/length:.6f}))")
                vec_id = add(f"VECTOR('',#{d_id},1.)")
                line_id = add(f"LINE('',#{cp_ids[a]},#{vec_id})")
                edge_cache[key] = add(f"EDGE_CURVE('',#{vp_ids[a]},#{vp_ids[b]},#{line_id},.T.)")
            ec = edge_cache[key]
            flag = ".T." if forward else ".F."
            return add(f"ORIENTED_EDGE('',*,*,#{ec},{flag})")

        face_ids: list[int] = []
        for verts, norm, ref in face_defs:
            oes = [
                get_oriented_edge(verts[0], verts[1]),
                get_oriented_edge(verts[1], verts[2]),
                get_oriented_edge(verts[2], verts[3]),
                get_oriented_edge(verts[3], verts[0]),
            ]
            loop_id = add(f"EDGE_LOOP('',({','.join(f'#{o}' for o in oes)}))")
            bound_id = add(f"FACE_OUTER_BOUND('',#{loop_id},.T.)")
            n_id = add(f"DIRECTION('',({norm[0]:.1f},{norm[1]:.1f},{norm[2]:.1f}))")
            r_id = add(f"DIRECTION('',({ref[0]:.1f},{ref[1]:.1f},{ref[2]:.1f}))")
            ax_id = add(f"AXIS2_PLACEMENT_3D('',#{cp_ids[verts[0]]},#{n_id},#{r_id})")
            plane_id = add(f"PLANE('',#{ax_id})")
            face_ids.append(add(f"ADVANCED_FACE('',(#{bound_id}),#{plane_id},.T.)"))

        shell_id = add(f"CLOSED_SHELL('',({','.join(f'#{f}' for f in face_ids)}))")
        return add(f"MANIFOLD_SOLID_BREP('{_clean_step_str(name)}',#{shell_id})")

    solid_ids: list[int] = []
    for vp in ev.design.visual_parts:
        if vp.category == "reference":
            continue
        solid_ids.append(build_box_solid(vp.id, vp.center_mm, vp.size_mm))

    items_str = ",".join([f"#{world_ax}"] + [f"#{s}" for s in solid_ids])
    rep = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('{prod_name}',({items_str}),#{geom_ctx})")
    add(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{rep})")

    header = (
        "ISO-10303-21;\n"
        "HEADER;\n"
        f"FILE_DESCRIPTION(('Workbench V4 Enclosure Assembly: {prod_name}'),'2;1');\n"
        f"FILE_NAME('{prod_name}.step','2026-12-14T00:00:00',('Workbench V4'),('Workbench'),'v4.1','v4.1','');\n"
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\n"
        "ENDSEC;\n"
        "DATA;\n"
    )
    footer = "ENDSEC;\nEND-ISO-10303-21;\n"
    return (header + "\n".join(entities) + "\n" + footer).encode("utf-8")


def export_fabrication_guide_md(ev: VariantEvaluation) -> str:
    """Generate a complete Markdown engineering & fabrication summary for the quotation pack."""
    v = ev.design.variant
    sc = ev.scorecard
    f = ev.fea
    m = ev.mujoco
    b = ev.bom
    mt = ev.mountability
    status_banner = (
        "PASSES DIGITAL CHECKS — MEASURE BEFORE ORDERING" if ev.order and ev.order.digital_pass and not ev.order.ready_to_order
        else "READY TO ORDER" if ev.order and ev.order.ready_to_order
        else "CONCEPT COMPARISON ONLY — NOT ORDERABLE" if sc.all_hard_passed
        else "FAILS HARD INVARIANTS — DO NOT FABRICATE AS-IS"
    )

    lines = [
        f"# Workbench V4 Fabrication & Physics Dossier — `{v.id}`",
        "",
        f"**Variant:** {v.name} (`rev {ev.design.revision}`)",
        f"**Release Status:** `{status_banner}` ({sc.hard_invariants_passed}/{sc.hard_invariants_total} hard invariants passed, {sc.warnings_count} advisory warnings)",
        f"**Dimensions (clear interior):** {v.dimensions.width_mm:.0f} × {v.dimensions.depth_mm:.0f} × {v.dimensions.height_mm:.0f} mm",
        f"**Estimated Cost (Portugal/EU):** €{b.total_price_eur.nominal:.0f} (range €{b.total_price_eur.min:.0f} – €{b.total_price_eur.max:.0f}; {b.verified_cost_share_pct}% datasheet/verified)",
        f"**Total Mass:** {b.total_mass_kg:.1f} kg · **Assembly:** ~{mt.estimated_assembly_hours.nominal} h ({mt.total_fastener_count} fasteners, {mt.onsite_metal_ops_count} custom metal ops)",
        "",
        "## 1. Structural FEA & MuJoCo Physics Summary",
        "",
        "| Metric | Value | Limit / Status |",
        "|---|---:|---|",
        f"| 150 N Racking Drift (Conservative / Nominal) | {f.conservative_max_racking_mm:.2f} / {f.nominal_max_racking_mm:.2f} mm | <= 3.50 mm |",
        f"| Front Header Sag (Gravity + 200 N Live) | {f.conservative_front_sag_mm:.2f} mm | <= 2.50 mm |",
        f"| Worst Open Door Tip Sag | {f.worst_door_sag_mm:.2f} mm | <= 3.50 mm |",
        f"| Worst Hinge Utilization (Conservative) | {f.worst_hinge_utilization * 100:.1f}% | <= 80% |",
        f"| Governing Structural Safety Factor | {f.structural_safety_factor:.2f}× | >= 1.50× |",
        f"| Column Euler Buckling Safety Factor | {f.min_column_buckling_sf:.1f}× | >= 3.0× |",
        f"| 1st / 2nd Modal Natural Frequency | {f.first_modal_freq_hz:.1f} / {f.second_modal_freq_hz:.1f} Hz | >= 12.0 Hz (advisory) |",
        f"| Roof/Door Panel Flex @ -400 Pa Suction | {f.vacuum_400pa_max_panel_sag_mm:.2f} mm | <= 8.0 mm (advisory) |",
        f"| MuJoCo Tip-Over Force / 180 N E-Stop Tilt | {m.stability_test.tip_over_push_force_n:.0f} N / {m.stability_test.cnc_estop_tilt_deg:.2f}° | >= 200 N |",
        f"| MuJoCo Hose Margin / Peak Carriage Drag | {m.hose_test.headroom_margin_mm:+.0f} mm / {m.hose_test.peak_carriage_drag_n:.1f} N | >= 0 mm & <= 22 N |",
        "",
        "## 2. Invariant Results",
        "",
        "| ID | Status | Severity | Title | Measured | Limit |",
        "|---|---|---|---|---:|---:|",
    ]
    for inv in ev.invariants:
        lines.append(
            f"| {inv.id} | {inv.status.upper()} | {inv.severity} | {inv.title} | {inv.measured} {inv.unit} | {inv.comparison} {inv.limit} {inv.unit} |"
        )

    lines.extend(["", "## 3. Uncertainty Sensitivity (Unmeasured Hardware Assumptions)", ""])
    for s in f.sensitivity:
        flag = "**CHANGES PASS/FAIL**" if s.changes_pass_fail else "Stable across range"
        lines.append(
            f"- **{s.assumption}** → {s.metric}: `{s.low_value}` ({s.low_label}) / `{s.nominal_value}` (nom) / `{s.high_value}` ({s.high_label}) {s.unit} — {flag}"
        )

    order = ev.order
    if order and order.detail_level == "order":
        lines.extend(["", "## Order gate", "", f"**{order.summary}**", "", "| Measure | How | Design value | Must be | Measured | Holds up |", "|---|---|---:|---|---:|---|"])
        for i in order.measurements:
            band = " and ".join(x for x in (f">= {i.accept_min:g}" if i.accept_min is not None else "", f"<= {i.accept_max:g}" if i.accept_max is not None else "") if x)
            lines.append(f"| {i.title} | {i.how} | {i.design_value:g} {i.unit} | {band} | {'not measured' if i.measured is None else f'{i.measured:g}'} | {', '.join(i.blocks)} |")
        lines.extend(["", "Not provable by simulation:", "", *(f"- {x}" for x in order.physical_only)])
    elif order:
        lines.extend(["", "## Order gate", "", f"**{order.summary}**"])

    lines.extend(["", "## 4. Workshop Assembly Sequence", ""])
    for step in b.assembly_steps:
        lines.append(
            f"{step.step_number}. **{step.title}** (~{step.estimated_minutes} min, {step.people_required} person(s), tools: {', '.join(step.tools)})  \n   {step.details}"
        )

    if order and order.detail_level == "order":
        lines.extend(["", "## 5. Files in this pack", "",
                      "- `bom.csv`, `cutlist.csv`: quantities and cut sizes counted from the model.",
                      "- `panels.dxf`: 1:1 sheet outlines, cutouts and every screw hole ("
                      + ("4.5 mm in plywood, 8 mm in the clear sheets" if is_plywood(v) else "6.5 mm for M6") + ", 5.5 mm for the rear mounts). Labels say which side you are looking at.",
                      "- `fixings.csv`: position, screw and target part of every fixing, bracket and accessory mount.",
                      "- `assembly.step`: envelope blocks for layout only, not supplier geometry.",
                      "- `custom-parts/`: parts to machine or print.", ""])
        return "\n".join(lines)

    lines.extend(
        [
            "",
            "## 5. Self-Machined (CNC) & 3D-Printed CAD Pack (`custom-parts/`)",
            "",
            "Every custom part is included in this ZIP as ready-to-fabricate STEP, STL (3D print), and 1:1 mm DXF (CNC):",
            "",
            "- **CNC-machined (`custom-parts/cnc/`):**",
            "  - `boom_adapter_plate_160x160x5.{step,dxf}` — 5 mm 6061-T6 aluminium plate bridging both parallel T-slots of the 60×60 central roof beam to the 155×155 mm turntable swivel.",
            "  - `intake_acoustic_maze_270x260x68.{step,dxf}` — 3-turn birch plywood acoustic intake labyrinth (cut from 9 mm & 12 mm offcuts, line interior with 15 mm foam).",
            "  - `mdf_spreader_plate_60x30x4.{step,dxf}` — 8× underside load-spreader plates for through-bolting the enclosure to the 20 mm MDF tabletop in compression (or substitute Ø30 mm DIN 9021 fender washers).",
            "- **3D-printed (`custom-parts/printed/`):**",
            "  - `intake_tpu_gasket_270x110x4.{step,stl}` — TPU 95A right-wall intake flange seal.",
            "  - `intake_g4_filter_cassette.{step,stl}` — PETG inside-serviceable slide-in G4 filter cassette.",
            "  - `exhaust_roof_tpu_gasket_84x4.{step,stl}`, `exhaust_roof_bulkhead_40mm.{step,stl}`, `exhaust_90deg_elbow_nilfisk.{step,stl}` — TPU 95A seal + PETG 40 mm roof exhaust bulkhead & 90° swept elbow.",
            "  - `cable_grommet_split_50mm.{step,stl}` — TPU 95A split Ø50 mm rear cable pass-through grommet.",
            "  - `estop_pendant_cradle.{step,stl}` — PETG Shapeoko 5 Pro E-STOP pendant cradle.",
            "  - `turnbutton_standoff_boss.{step,stl}` — PETG T-slot alignment boss for GN 115 turn-button latches (`lift-off-vhb`).",
            "",
            "## 6. 20 mm MDF Tabletop Anchoring Notes",
            "",
            "- Never drive bare wood screws into 20 mm MDF to resist racking or door slam loads — they strip under cyclic vibration.",
            "- Use the 8× interior `CBR3030` hold-down brackets (220 mm from each corner, ~55 mm inward from the outer edge) with `M6×45` through-bolts + `60×30×4 mm` underside spreader plates (or `Ø30 mm` DIN 9021 fender washers) + nyloc nuts, compressing the continuous `30×4 mm` closed-cell EPDM perimeter strip.",
            "- If a table apron beam sits directly underneath a hold-down point, substitute `M6×15` hex-drive flanged threaded inserts (`Rampa SKD330`) bonded with epoxy in a `Ø8.5 mm` pilot hole.",
            "",
            "## 7. Mandatory Pre-Order Physical Checks",
            "",
            "- Measure actual Shapeoko 5 Pro 4×4 top-of-router/Z-carriage height at Z-home before cutting final post lengths.",
            "- Confirm Nilfisk AERO 21-21 PC hose cuff OD and dynamic bend radius before cutting roof bulkhead hole.",
            "- Confirm Reiman Portugal cut tolerances (±0.5 mm) and slot-8 M6 hardware compatibility before ordering.",
            "- Do NOT order custom tempered glass without confirming actual frame squareness & FSP08 engagement.",
            "",
        ]
    )
    return "\n".join(lines)


def export_quotation_pack_zip(ev: VariantEvaluation) -> bytes:
    """Bundle BOM CSV, Cut List CSV, 1:1 DXF, ISO STEP assembly, custom CNC/3D-print CAD files, Fabrication Guide & JSON report into a ZIP."""
    buf = io.BytesIO()
    slug = f"{ev.design.variant.id}-{ev.design.revision}"
    custom_root = Path(__file__).resolve().parents[2] / "assets" / "custom"
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{slug}/bom.csv", export_bom_csv(ev))
        zf.writestr(f"{slug}/cutlist.csv", export_cutlist_csv(ev))
        zf.writestr(f"{slug}/panels.dxf", export_panels_dxf(ev))
        zf.writestr(f"{slug}/assembly.step", export_assembly_step(ev))
        zf.writestr(f"{slug}/fabrication-guide.md", export_fabrication_guide_md(ev))
        zf.writestr(f"{slug}/physics-report.json", ev.model_dump_json(indent=2))
        if ev.design.fixings:
            zf.writestr(f"{slug}/fixings.csv", export_fixings_csv(ev))
        # The two-arm boom is gone, and only VHB lift-off doors use turn-buttons.
        unused = {"boom_elbow_clevis_608"} | (set() if ev.design.variant.side_access == "lift-off-vhb" else {"turnbutton_standoff_boss"})
        if custom_root.exists():
            for cad_file in sorted(custom_root.rglob("*")):
                if cad_file.stem in unused:
                    continue
                if cad_file.is_file() and cad_file.suffix.lower() in (".step", ".stp", ".stl", ".dxf"):
                    rel = cad_file.relative_to(custom_root).as_posix()
                    zf.write(cad_file, f"{slug}/custom-parts/{rel}")
    return buf.getvalue()


def write_json_schemas(schema_dir: Path) -> list[Path]:
    """Write authoritative JSON Schemas into `v4/schema/`."""
    schema_dir.mkdir(parents=True, exist_ok=True)
    outputs = [
        ("variant.schema.json", VariantSpec.model_json_schema()),
        ("design.schema.json", DesignGraph.model_json_schema()),
        ("evaluation.schema.json", VariantEvaluation.model_json_schema()),
        ("comparison.schema.json", ComparisonSummary.model_json_schema()),
    ]
    written: list[Path] = []
    for filename, payload in outputs:
        p = schema_dir / filename
        p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        written.append(p)
    return written
