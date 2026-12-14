"""Invariant checker, BOM cost estimator, mountability scorer, and A/B comparator."""

from __future__ import annotations

import math
from collections import defaultdict

from .catalog import HINGES, JOINTS, MISC_HARDWARE, PANELS, PROFILES
from .compiler import compile_variant
from .fea import run_fea
from .mujoco_sim import run_mujoco_suite
from .schema import (
    BomLineItem,
    BomReport,
    ComparisonSummary,
    DesignGraph,
    FeaReport,
    InvariantResult,
    MountabilityReport,
    MujocoReport,
    RangeValue,
    ScoreCard,
    VariantEvaluation,
    VariantSpec,
)


def _mul_range(r: RangeValue, factor: float, add_fixed: float = 0.0) -> RangeValue:
    return RangeValue(
        min=round(r.min * factor + add_fixed, 2),
        nominal=round(r.nominal * factor + add_fixed, 2),
        max=round(r.max * factor + add_fixed, 2),
        unit="EUR",
        provenance=r.provenance,
        note=r.note,
    )


def build_bom(design: DesignGraph) -> BomReport:
    """Aggregate complete Bill of Materials with [min, nominal, max] EUR pricing."""
    lines: list[BomLineItem] = []
    variant = design.variant

    # 1. Extrusions (frame + door perimeter frames)
    ext_cuts: dict[str, list[float]] = defaultdict(list)
    for bm in design.beams:
        ext_cuts[bm.catalog_id].append(round(bm.length_mm, 1))
    # Door frame extrusions (4 bars per hinged door leaf)
    for d in design.doors:
        if d.mechanism == "lift-off":
            continue
        ext_cuts["AST03003004"].extend(
            [round(d.leaf_width_mm, 1), round(d.leaf_width_mm, 1), round(d.leaf_height_mm, 1), round(d.leaf_height_mm, 1)]
        )
        if d.secondary_width_mm > 0:
            ext_cuts["AST03003004"].extend(
                [round(d.secondary_width_mm, 1), round(d.secondary_width_mm, 1), round(d.leaf_height_mm, 1), round(d.leaf_height_mm, 1)]
            )

    for cat_id, cuts in sorted(ext_cuts.items()):
        prof = PROFILES[cat_id]
        total_m = sum(cuts) / 1000.0
        cut_fees = len(cuts) * prof.cut_fee_eur
        total_price = _mul_range(prof.price_eur_per_m, total_m, add_fixed=cut_fees)
        lines.append(
            BomLineItem(
                catalog_id=cat_id,
                name=prof.name,
                category="extrusion",
                supplier=prof.supplier,
                product_code=prof.product_code,
                quantity=len(cuts),
                unit="cut pcs",
                cut_lengths_mm=sorted(cuts, reverse=True),
                total_length_m=round(total_m, 2),
                mass_kg=round(total_m * prof.mass_kg_per_m, 2),
                unit_price_eur=prof.price_eur_per_m,
                total_price_eur=total_price,
                provenance=prof.provenance,
                notes=f"Includes {len(cuts)} cuts @ €{prof.cut_fee_eur:.2f}/cut.",
            )
        )

    # 2. Sheet & Glazing Panels
    panel_areas: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for pnl in design.panels:
        dims = sorted(pnl.size_mm)
        panel_areas[pnl.catalog_id].append((dims[1], dims[2]))
    # Bifold polycarbonate leaves (stored as visual_parts)
    for d in design.doors:
        if d.mechanism == "bifold-track":
            panel_areas["PC-4MM"].append((d.leaf_width_mm - 50.0, d.leaf_height_mm - 50.0))
            panel_areas["PC-4MM"].append((d.secondary_width_mm - 50.0, d.leaf_height_mm - 50.0))

    for cat_id, rects in sorted(panel_areas.items()):
        spec = PANELS[cat_id]
        area_m2 = sum((a * b) / 1e6 for a, b in rects)
        # Apply 12% sheet nesting waste allowance for wood/PC; 0% for custom glass
        bill_area = area_m2 * (1.0 if spec.material_kind == "glass" else 1.12)
        mass = area_m2 * (spec.thickness_mm / 1000.0) * spec.density_kg_per_m3
        lines.append(
            BomLineItem(
                catalog_id=cat_id,
                name=spec.name,
                category="glazing" if spec.material_kind in ("glass", "polycarbonate") else "panel",
                supplier=spec.supplier,
                product_code=spec.product_code,
                quantity=len(rects),
                unit="panels",
                total_area_m2=round(area_m2, 2),
                mass_kg=round(mass, 2),
                unit_price_eur=spec.price_eur_per_m2,
                total_price_eur=_mul_range(spec.price_eur_per_m2, bill_area),
                provenance=spec.provenance,
                notes="Includes 12% sheet cutting waste." if spec.material_kind != "glass" else "Custom tempered glass quote.",
            )
        )

    # 3. Structural Joint Hardware (corner brackets, gussets, blind connectors, rail adapters)
    joint_counts: dict[str, int] = defaultdict(int)
    for j in design.joints:
        spec = JOINTS[j.catalog_id]
        qty = max(1, round(j.fastener_count / max(1, spec.fastener_count)))
        joint_counts[j.catalog_id] += qty
    # Add 4 corner plates per hinged door leaf
    hinged_leaves = sum(
        (2 if d.mechanism == "bifold-track" else 1)
        for d in design.doors
        if d.mechanism != "lift-off"
    )
    joint_counts["CJP3030L"] += hinged_leaves * 4

    for cat_id, qty in sorted(joint_counts.items()):
        spec = JOINTS[cat_id]
        lines.append(
            BomLineItem(
                catalog_id=cat_id,
                name=spec.name,
                category="joinery",
                supplier=spec.supplier,
                product_code=spec.product_code,
                quantity=qty,
                unit="pcs",
                mass_kg=round(qty * spec.mass_kg, 2),
                unit_price_eur=spec.unit_price_eur,
                total_price_eur=_mul_range(spec.unit_price_eur, float(qty)),
                provenance=spec.provenance,
                notes=spec.notes,
            )
        )

    # 4. Hinges
    hinge_counts: dict[str, int] = defaultdict(int)
    for d in design.doors:
        if d.hinge_count > 0:
            hinge_counts[d.hinge_catalog_id] += d.hinge_count
    if variant.roof_style == "two-panel-hinged":
        hinge_counts["HINGE-ZN-HEAVY"] += 4

    for cat_id, qty in sorted(hinge_counts.items()):
        spec = HINGES[cat_id]
        lines.append(
            BomLineItem(
                catalog_id=cat_id,
                name=spec.name,
                category="hardware",
                supplier=spec.supplier,
                product_code=spec.product_code,
                quantity=qty,
                unit="pcs",
                mass_kg=round(qty * spec.mass_kg, 2),
                unit_price_eur=spec.unit_price_eur,
                total_price_eur=_mul_range(spec.unit_price_eur, float(qty)),
                provenance=spec.provenance,
                notes=spec.notes,
            )
        )

    # 5. Roof Fixings, Door Latches, Bifold Kits, Seals, Hose, Rear Electrical
    def add_misc(cat_id: str, qty: int, unit: str = "pcs", notes: str = "") -> None:
        if qty <= 0:
            return
        spec = MISC_HARDWARE[cat_id]
        lines.append(
            BomLineItem(
                catalog_id=cat_id,
                name=spec.name,
                category=spec.category,
                supplier=spec.supplier,
                product_code=spec.product_code,
                quantity=qty,
                unit=unit,
                mass_kg=round(qty * spec.mass_kg, 2),
                unit_price_eur=spec.unit_price_eur,
                total_price_eur=_mul_range(spec.unit_price_eur, float(qty)),
                provenance=spec.provenance,
                notes=notes or spec.notes,
            )
        )

    if variant.roof_style == "six-panel-bolted":
        add_misc("ROOF-BOLT-SET", 84, "sets", "14 individual M6 bolts/washers/slot-nuts × 6 roof panels (v3 spec).")
    elif variant.roof_style == "four-panel-clamped":
        add_misc("TOGGLE-CLAMP-KIT", 16, "pcs", "4 quick-release clamps × 4 roof panels.")
    elif variant.roof_style == "three-panel-clamped":
        add_misc("TOGGLE-CLAMP-KIT", 12, "pcs", "4 quick-release clamps × 3 roof panels.")
    else:  # two-panel-hinged
        add_misc("TOGGLE-CLAMP-KIT", 4, "pcs", "2 front draw latches × 2 hinged roof lids.")

    # Door latches & lift-off clamps
    n_swing = sum(1 for d in design.doors if d.mechanism == "swing")
    n_bifold = sum(1 for d in design.doors if d.mechanism == "bifold-track")
    n_liftoff = sum(1 for d in design.doors if d.mechanism == "lift-off")

    add_misc("MAG-LATCH-KIT", n_swing, "kits", "Handles + closure catch for swing doors.")
    add_misc("TOGGLE-CLAMP-KIT", n_liftoff * 4, "pcs", "Quarter-turn tool-free latches for lift-off side/rear panels.")
    add_misc("BIFOLD-TRACK-KIT", n_bifold, "door kits")

    # Seals & glazing profiles
    dims = variant.dimensions
    epdm_m = int(math.ceil((4 * (dims.width_mm + dims.depth_mm) + 8 * dims.height_mm) / 1000.0))
    add_misc("EPDM-GASKET-M", epdm_m, "m")
    glz_m = int(math.ceil(sum(2 * (d.leaf_width_mm + d.secondary_width_mm + d.leaf_height_mm) for d in design.doors if d.mechanism != "lift-off") / 1000.0))
    add_misc("FSP08-GLAZING-M", glz_m, "m")

    # Wall panel fastener packs
    add_misc("FASTENER-PACK-FRAME", 4, "packs", "Structural M6 screws/washers/slot-nuts for 4 fixed wall bays.")

    # Hose support kit
    if variant.hose_system == "overhead-boom":
        add_misc("HOSE-BOOM-KIT", 1, "kit")
    elif variant.hose_system == "xy-trolley":
        add_misc("HOSE-XY-TROLLEY-KIT", 1, "kit")
    else:
        add_misc("HOSE-COLLAR-BASIC", 1, "kit")

    # Rear electrical mounting kit
    add_misc("REAR-ELECTRICAL-KIT", 1, "kit")

    # Totals
    t_min = round(sum(item.total_price_eur.min for item in lines), 2)
    t_nom = round(sum(item.total_price_eur.nominal for item in lines), 2)
    t_max = round(sum(item.total_price_eur.max for item in lines), 2)

    by_cat: dict[str, float] = defaultdict(float)
    verified_eur = 0.0
    for item in lines:
        by_cat[item.category] += item.total_price_eur.nominal
        if item.provenance in ("verified-spec", "datasheet-estimate"):
            verified_eur += item.total_price_eur.nominal

    return BomReport(
        lines=lines,
        total_price_eur=RangeValue(
            min=t_min,
            nominal=t_nom,
            max=t_max,
            unit="EUR",
            provenance="datasheet-estimate",
            note="Portugal/EU retail estimate including cut fees and 12% sheet waste; excludes CNC & vacuum.",
        ),
        cost_by_category_eur={k: round(v, 2) for k, v in sorted(by_cat.items())},
        total_mass_kg=round(sum(item.mass_kg for item in lines), 2),
        verified_cost_share_pct=round(100.0 * verified_eur / max(1.0, t_nom), 1),
    )


def compute_mountability(design: DesignGraph, bom: BomReport) -> MountabilityReport:
    """Quantify ease of assembly, custom metalwork burden, and maintenance speed."""
    variant = design.variant
    roof_fasteners = {
        "six-panel-bolted": 84,
        "four-panel-clamped": 16,
        "three-panel-clamped": 12,
        "two-panel-hinged": 4,
    }[variant.roof_style]
    roof_remove_s = {
        "six-panel-bolted": 420.0,  # unthreading 14 M6 screws + catching loose slot nuts
        "four-panel-clamped": 25.0,
        "three-panel-clamped": 20.0,
        "two-panel-hinged": 10.0,
    }[variant.roof_style]

    joint_fasteners = sum(j.fastener_count for j in design.joints)
    door_fasteners = sum(d.hinge_count * 4 + (58 if d.mechanism == "bifold-track" else 6) for d in design.doors)
    wall_fasteners = 48 if variant.include_shear_walls else 32
    total_fasteners = joint_fasteners + door_fasteners + roof_fasteners + wall_fasteners

    printed_parts = sum(d.printed_parts_count for d in design.doors) + 3  # rear STOP + cable covers
    if variant.hose_system in ("overhead-boom", "xy-trolley"):
        printed_parts += 4

    onsite_ops: list[str] = []
    for j in design.joints:
        for op in j.onsite_ops:
            if op not in onsite_ops:
                onsite_ops.append(op)
    if variant.side_access == "bifold-printed-track":
        onsite_ops.extend(["align-5-segment-PETG-track", "shim-bifold-roller-clearance"])
    if variant.front_doors == "glass-4mm-inset":
        onsite_ops.append("custom-glazier-lead-time-and-fragile-handling")
    if variant.hose_system == "xy-trolley":
        onsite_ops.append("align-parallel-overhead-Y-rails")
    onsite_ops = sorted(set(onsite_ops))
    onsite_metal_ops = sum(
        1 for op in onsite_ops if any(k in op for k in ("steel", "tap", "drill", "bevel", "rail"))
    )

    total_parts = (
        len(design.beams)
        + len(design.panels)
        + len(design.joints)
        + sum(d.hardware_parts_count for d in design.doors)
        + roof_fasteners
    )

    # Assembly hour model (realistic 1-person workshop pace)
    base_h = 3.5 + total_fasteners * 0.018 + printed_parts * 0.15 + onsite_metal_ops * 1.4
    if variant.side_access == "bifold-printed-track":
        base_h += 5.0
    if variant.hose_system == "xy-trolley":
        base_h += 2.5
    elif variant.hose_system == "overhead-boom":
        base_h += 1.0

    two_person_steps = 1  # lifting enclosure onto table
    if variant.front_doors == "glass-4mm-inset":
        two_person_steps += 2
    if variant.roof_style == "two-panel-hinged":
        two_person_steps += 1

    # Score (0-100): penalize excessive fasteners, onsite metalwork, printed structural parts, slow roof access
    score = 100.0
    score -= min(30.0, max(0.0, (total_fasteners - 140) * 0.12))
    score -= min(22.0, roof_fasteners * 0.24)
    score -= min(25.0, onsite_metal_ops * 7.5)
    score -= min(18.0, max(0.0, (printed_parts - 6) * 1.1))
    score -= min(10.0, max(0.0, (base_h - 6.0) * 1.2))
    score = round(max(5.0, min(100.0, score)), 1)

    notes: list[str] = []
    if roof_fasteners >= 60:
        notes.append(f"{roof_fasteners} roof bolts make routine overhead CNC access slow (~7 min/panel).")
    else:
        notes.append(f"Tool-free roof access in ~{roof_remove_s:.0f} s ({roof_fasteners} latches).")
    if variant.side_access == "bifold-printed-track":
        notes.append("Printed bifold tracks add ~300 parts, M4 steel tapping, and tight alignment tolerances.")
    elif variant.side_access == "lift-off-panels":
        notes.append("Lift-off panels eliminate side hinges/tracks and require zero swing radius.")
    if variant.front_doors == "glass-4mm-inset":
        notes.append("Tempered glass cannot be trimmed on site; requires exact pre-order tolerance.")

    return MountabilityReport(
        score_0_to_100=score,
        total_part_count=total_parts,
        unique_sku_count=len(bom.lines),
        total_fastener_count=total_fasteners,
        roof_fastener_count=roof_fasteners,
        printed_part_count=printed_parts,
        onsite_metal_ops_count=onsite_metal_ops,
        onsite_ops_list=onsite_ops,
        estimated_assembly_hours=RangeValue(
            min=round(base_h * 0.75, 1),
            nominal=round(base_h, 1),
            max=round(base_h * 1.35, 1),
            unit="hours",
            provenance="assumed",
        ),
        roof_panel_removal_seconds=roof_remove_s,
        two_person_steps=two_person_steps,
        notes=notes,
    )


def evaluate_invariants(
    design: DesignGraph,
    fea: FeaReport,
    mujoco: MujocoReport,
    mount: MountabilityReport,
) -> list[InvariantResult]:
    """Evaluate all explicit engineering invariants against physical simulation outputs."""
    dims = design.variant.dimensions
    front_h = min(d.leaf_height_mm for d in design.doors if d.side.startswith("front"))

    # Workshop door swing clearance check for left-rear & back-right doors
    max_left_swing = 0.0
    max_rear_swing = 0.0
    for d in design.doors:
        if d.side == "left-rear":
            max_left_swing = (
                d.leaf_width_mm if d.mechanism == "swing" else (d.leaf_width_mm if d.mechanism == "bifold-track" else 80.0)
            )
        elif d.side == "back-right":
            max_rear_swing = (
                d.leaf_width_mm if d.mechanism == "swing" else (d.leaf_width_mm if d.mechanism == "bifold-track" else 80.0)
            )
    worst_swing_margin = min(
        dims.left_wall_clearance_mm - max_left_swing,
        dims.rear_wall_clearance_mm - max_rear_swing,
    )

    invs: list[InvariantResult] = []

    def check(
        inv_id: str,
        cat: str,
        sev: str,
        title: str,
        measured: float,
        limit: float,
        unit: str,
        cmp: str,
        prov: str,
        msg: str,
    ) -> None:
        ok = (measured <= limit) if cmp == "<=" else (measured >= limit)
        status = "pass" if ok else ("fail" if sev == "hard" else "warn")
        invs.append(
            InvariantResult(
                id=inv_id,
                category=cat,  # type: ignore[arg-type]
                severity=sev,  # type: ignore[arg-type]
                status=status,  # type: ignore[arg-type]
                title=title,
                measured=round(measured, 2),
                limit=round(limit, 2),
                unit=unit,
                comparison=cmp,  # type: ignore[arg-type]
                provenance=prov,  # type: ignore[arg-type]
                message=msg,
            )
        )

    check(
        "STR-01", "structure", "hard",
        "Lateral racking drift under 150 N push (conservative joints)",
        fea.conservative_max_racking_mm, 3.5, "mm", "<=", "datasheet-estimate",
        f"Conservative drift {fea.conservative_max_racking_mm:.2f} mm (nominal {fea.nominal_max_racking_mm:.2f} mm).",
    )
    check(
        "STR-02", "structure", "hard",
        "Front header sag under gravity + 200 N live load (conservative)",
        fea.conservative_front_sag_mm, 2.5, "mm", "<=", "verified-spec",
        f"Front header sags {fea.conservative_front_sag_mm:.2f} mm at midspan (nominal {fea.nominal_front_sag_mm:.2f} mm).",
    )
    check(
        "STR-03", "structure", "hard",
        "Worst open door cantilever tip sag",
        fea.worst_door_sag_mm, 3.5, "mm", "<=", "assumed",
        f"Max door tip drop is {fea.worst_door_sag_mm:.2f} mm (includes hinge compliance + post lean + bifold twist).",
    )
    check(
        "STR-04", "structure", "hard",
        "Worst hinge load utilization (conservative rating)",
        fea.worst_hinge_utilization * 100.0, 80.0, "%", "<=", "datasheet-estimate",
        f"Peak hinge utilization is {fea.worst_hinge_utilization*100:.1f}% of lower-bound rating.",
    )
    check(
        "STR-05", "structure", "hard",
        "Minimum structural safety factor (beams, joints, panels, hinges)",
        fea.structural_safety_factor, 1.5, "SF", ">=", "datasheet-estimate",
        f"Governing safety factor is {fea.structural_safety_factor:.2f}×.",
    )
    check(
        "STR-06", "structure", "advisory",
        "First natural vibration frequency (avoid CNC booming/rattle)",
        fea.first_modal_freq_hz, 12.0, "Hz", ">=", "datasheet-estimate",
        f"Lowest structural mode at {fea.first_modal_freq_hz:.1f} Hz (2nd mode {fea.second_modal_freq_hz:.1f} Hz).",
    )
    check(
        "DYN-01", "dynamics", "hard",
        "Zero jammed doors in MuJoCo friction/misalignment test",
        float(sum(1 for dt in mujoco.door_tests if dt.jammed)), 0.0, "jammed", "<=", "assumed",
        "All doors reach >=90% target opening smoothly." if not mujoco.any_door_jammed else "At least one door jammed under FEA-coupled track/hinge binding.",
    )
    check(
        "DYN-02", "dynamics", "advisory",
        "Peak hand opening force across hinged/bifold doors",
        mujoco.max_door_pull_force_n, 30.0, "N", "<=", "assumed",
        f"Peak opening force measured by MuJoCo is {mujoco.max_door_pull_force_n:.1f} N.",
    )
    check(
        "DYN-03", "dynamics", "hard",
        "Tip-over resistance with all doors open (MuJoCo stability)",
        mujoco.stability_test.tip_over_push_force_n, 200.0, "N", ">=", "datasheet-estimate",
        f"Tip-over requires {mujoco.stability_test.tip_over_push_force_n:.0f} N; tilt at 150 N is {mujoco.stability_test.max_tilt_under_150n_deg:.2f}°.",
    )
    check(
        "GEO-01", "geometry", "hard",
        "Front loading height clearance (board & machine access)",
        front_h, 750.0, "mm", ">=", "verified-spec",
        f"Clear front door opening height is {front_h:.0f} mm.",
    )
    check(
        "GEO-02", "geometry", "hard",
        "Workshop wall clearance for left/rear door swing",
        worst_swing_margin, 50.0, "mm", ">=", "assumed",
        f"Remaining wall margin with left/rear access open: {worst_swing_margin:.0f} mm.",
    )
    check(
        "HOS-01", "hose", "hard",
        "Overhead dust-hose headroom margin (PR #23 loop budget)",
        mujoco.hose_test.headroom_margin_mm, 0.0, "mm", ">=", "assumed",
        mujoco.hose_test.note,
    )
    check(
        "HOS-02", "hose", "hard",
        "MuJoCo full-travel hose sweep drag force & snag-free check",
        mujoco.hose_test.peak_carriage_drag_n if not mujoco.hose_test.snagged_or_kinked else max(25.0, mujoco.hose_test.peak_carriage_drag_n),
        22.0, "N", "<=", "assumed",
        f"Peak X-carriage drag {mujoco.hose_test.peak_carriage_drag_n:.1f} N; max bend {mujoco.hose_test.max_hose_bend_angle_deg:.0f}°.",
    )
    check(
        "MNT-01", "mounting", "advisory",
        "Roof fastener count for practical overhead servicing",
        float(mount.roof_fastener_count), 24.0, "fasteners", "<=", "verified-spec",
        f"Roof uses {mount.roof_fastener_count} fasteners (~{mount.roof_panel_removal_seconds:.0f} s panel removal).",
    )
    check(
        "MNT-02", "mounting", "advisory",
        "Zero custom on-site metal drilling/tapping/cutting ops",
        float(mount.onsite_metal_ops_count), 0.0, "ops", "<=", "verified-spec",
        f"{mount.onsite_metal_ops_count} custom metal prep ops: {', '.join(mount.onsite_ops_list) or 'none'}.",
    )

    return invs


def compute_scorecard(
    fea: FeaReport,
    mujoco: MujocoReport,
    bom: BomReport,
    mount: MountabilityReport,
    invariants: list[InvariantResult],
) -> ScoreCard:
    """Compute normalized 0-100 scores for Solidity, Mountability, Price & Overall."""
    hard = [i for i in invariants if i.severity == "hard"]
    hard_pass = sum(1 for i in hard if i.status == "pass")
    hard_fail = len(hard) - hard_pass
    warns = sum(1 for i in invariants if i.status == "warn")

    # 1. Solidity score (0-100): racking stiffness, beam sag, door sag, safety factor, modal freq, dynamics
    racking_s = max(0.0, min(100.0, 100.0 - fea.conservative_max_racking_mm * 14.0))
    beam_s = max(0.0, min(100.0, 100.0 - fea.conservative_front_sag_mm * 22.0))
    door_s = max(0.0, min(100.0, 100.0 - fea.worst_door_sag_mm * 16.0))
    sf_s = max(0.0, min(100.0, (fea.structural_safety_factor / 4.0) * 100.0))
    modal_s = max(0.0, min(100.0, (fea.first_modal_freq_hz / 25.0) * 100.0))
    dyn_s = 100.0
    if mujoco.any_door_jammed:
        dyn_s -= 55.0
    if not mujoco.hose_snag_free:
        dyn_s -= 30.0
    if not mujoco.stable:
        dyn_s -= 40.0
    dyn_s = max(0.0, dyn_s)

    solidity = round(
        0.25 * racking_s
        + 0.15 * beam_s
        + 0.20 * door_s
        + 0.15 * sf_s
        + 0.10 * modal_s
        + 0.15 * dyn_s,
        1,
    )

    # 2. Price score (0-100): €650 -> 100, €2200 -> 10
    p_nom = bom.total_price_eur.nominal
    price_s = round(max(5.0, min(100.0, 100.0 - (p_nom - 650.0) * (90.0 / 1550.0))), 1)

    # 3. Overall weighted score (Solidity 45%, Mountability 30%, Price 25%, minus hard-failure penalty)
    overall = 0.45 * solidity + 0.30 * mount.score_0_to_100 + 0.25 * price_s
    if hard_fail > 0:
        overall = max(5.0, overall - hard_fail * 12.0)

    return ScoreCard(
        solidity_score=solidity,
        mountability_score=mount.score_0_to_100,
        price_score=price_s,
        overall_score=round(overall, 1),
        hard_invariants_passed=hard_pass,
        hard_invariants_total=len(hard),
        hard_invariants_failed=hard_fail,
        warnings_count=warns,
        all_hard_passed=(hard_fail == 0),
    )


def evaluate_variant(variant: VariantSpec) -> VariantEvaluation:
    """End-to-end deterministic evaluation of a single VariantSpec."""
    design = compile_variant(variant)
    fea = run_fea(design)
    mujoco = run_mujoco_suite(design, fea)
    bom = build_bom(design)
    mount = compute_mountability(design, bom)
    invariants = evaluate_invariants(design, fea, mujoco, mount)
    scorecard = compute_scorecard(fea, mujoco, bom, mount, invariants)
    return VariantEvaluation(
        design=design,
        fea=fea,
        mujoco=mujoco,
        bom=bom,
        mountability=mount,
        invariants=invariants,
        scorecard=scorecard,
    )


def compare_variants(variants: list[VariantSpec]) -> ComparisonSummary:
    """Evaluate a batch of variants and compute Pareto frontier & top recommendation."""
    evals = [evaluate_variant(v) for v in variants]

    # Pareto frontier across (solidity_score, mountability_score, price_score)
    pareto_ids: list[str] = []
    for a in evals:
        sa = a.scorecard
        dominated = False
        for b in evals:
            if a.design.variant.id == b.design.variant.id:
                continue
            sb = b.scorecard
            # Only let hard-passing variants dominate hard-passing variants
            if sa.all_hard_passed and not sb.all_hard_passed:
                continue
            ge_all = (
                sb.solidity_score >= sa.solidity_score
                and sb.mountability_score >= sa.mountability_score
                and sb.price_score >= sa.price_score
            )
            gt_one = (
                sb.solidity_score > sa.solidity_score
                or sb.mountability_score > sa.mountability_score
                or sb.price_score > sa.price_score
            )
            if ge_all and gt_one:
                dominated = True
                break
        if not dominated:
            pareto_ids.append(a.design.variant.id)

    # Prefer highest overall score among hard-passing variants (fallback to highest overall)
    passing = [e for e in evals if e.scorecard.all_hard_passed]
    pool = passing if passing else evals
    best = max(pool, key=lambda e: e.scorecard.overall_score)

    return ComparisonSummary(
        evaluations=evals,
        recommended_variant_id=best.design.variant.id,
        pareto_frontier_ids=pareto_ids,
    )
