"""Invariant checker, BOM cost estimator, mountability scorer, ablations & A/B comparator."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable

from .airflow import run_airflow
from .catalog import HINGES, JOINTS, MISC_HARDWARE, PANELS, PROFILES
from .compiler import compile_variant
from .fea import run_fea
from .mujoco_sim import run_mujoco_suite
from .order_bom import order_assembly_steps, order_bom_lines
from .order_gate import order_invariants, order_readiness
from .plywood import is_plywood
from .schema import (
    AblationImpact,
    AssemblyStep,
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


def _generate_assembly_steps(design: DesignGraph) -> list[AssemblyStep]:
    v = design.variant
    if v.detail_level == "order":
        return order_assembly_steps(design)
    steps: list[AssemblyStep] = [
        AssemblyStep(
            step_number=1,
            title="Prep 20 mm MDF tabletop, EPDM base seal, square & anchor base frame",
            estimated_minutes=45,
            people_required=1,
            tools=["5 mm hex key", "10 mm wrench", "6.5 mm drill bit", "Tape measure", "Carpenter square"],
            details=(
                f"Lay the continuous 30×4 mm closed-cell EPDM perimeter strip on the 20 mm MDF tabletop, "
                f"assemble the {v.frame_profile} bottom rails with {v.joinery} hardware, and confirm diagonals "
                "match within ±1.5 mm. Bolt all 8 interior Wolweiss CBR3030 hold-down brackets (220 mm from each "
                "corner, 55 mm inward from MDF edge) down through the 20 mm MDF with M6×45 hex bolts + 60×30×4 mm "
                "underside load-spreader plates (or Ø30 mm DIN 9021 fender washers) + nyloc nuts so the MDF is "
                "clamped strictly in compression (never use bare wood screws in MDF!)."
            ),
        ),
        AssemblyStep(
            step_number=2,
            title="Erect vertical corner & midposts + top headers",
            estimated_minutes=50,
            people_required=2,
            tools=["5 mm hex key", "Torque wrench / Allen T-handle", "Spirit level"],
            details=(
                f"Bolt all 7 vertical posts and the top perimeter rails ({v.dimensions.height_mm:.0f} mm "
                "clear height). Confirm upright orientation on 30×60 front header before final torque."
            ),
        ),
        AssemblyStep(
            step_number=3,
            title="Bolt fixed walls (shear diaphragm) & CNC-cut acoustic intake maze",
            estimated_minutes=55,
            people_required=1,
            tools=["5 mm hex key", "Cordless drill/driver", "Shapeoko / jigsaw (DXF cutouts)"],
            details=(
                "Cut the 240×80 mm intake aperture in wall-right-rear and Ø50 mm cable hole in wall-back-left "
                "using panels.dxf, glue/screw the CNC-cut 3-turn plywood acoustic maze lined with 15 mm foam "
                "over the 3D-printed TPU 95A gasket, and fit the inside-serviceable G4 filter cassette. "
                + (
                    "Torque perimeter M6 screws firmly into slot nuts to engage structural shear diaphragm."
                    if v.include_shear_walls
                    else "Seat against 2 mm EPDM perimeter gasket (non-structural)."
                )
            ),
        ),
        AssemblyStep(
            step_number=4,
            title="Mount rear Shapeoko controller, E-STOP cradle & cable entry",
            estimated_minutes=30,
            people_required=1,
            tools=["Drill + 6 mm wood bit", "5 mm hex key"],
            details=(
                "Transfer exact Shapeoko 5 Pro controller mounting holes to rear-left panel with "
                "interior 12 mm plywood backing pads, mount printed STOP cradle within left-side reach, "
                "and fit split cable cover."
            ),
        ),
        AssemblyStep(
            step_number=5,
            title=f"Install front doors ({v.front_doors}) and side/rear access ({v.side_access})",
            estimated_minutes=180 if v.side_access == "bifold-printed-track" else 55,
            people_required=2 if v.front_doors == "glass-4mm-inset" else 1,
            tools=(
                ["5 mm hex key", "3.3 mm drill + M4 tap", "Metal saw/file", "Feeler gauge"]
                if v.side_access == "bifold-printed-track"
                else ["5 mm hex key", "2 mm spacer shims"]
            ),
            details=(
                "Assemble 3030 door frames with CJP3030L plates and FSP08 glazing strips, hang on "
                f"{v.hinge_class} hinges, and check open tip sag and smooth latch engagement."
                + (
                    " Fit 8 mm steel track adapters, 5 PETG track modules, steel keepers, and rollers per bifold."
                    if v.side_access == "bifold-printed-track"
                    else (
                        " Bolt top & bottom exterior sliding tracks to the outer T-slots and hang the framed polycarbonate sliding doors (zero Lexan holes)."
                        if v.side_access == "sliding-exterior"
                        else (
                            " Assemble 30×30 perimeter frames around side/rear Lexan (FSP08 rubber, zero holes), bolt handles to T-slots, and fit bottom drop-in channels + quarter-turn latches."
                            if v.side_access == "lift-off-framed"
                            else (
                                " Bond 3M VHB aluminium J-edge pulls onto the vertical edges of the 4 mm Lexan sheets (zero holes) and fit bottom drop-in channels + frame-mounted turn-button clamps."
                                if v.side_access == "lift-off-vhb"
                                else " Hang simple outward-swing polycarbonate access doors on left-rear and back-right."
                            )
                        )
                    )
                )
            ),
        ),
        AssemblyStep(
            step_number=6,
            title=f"Install roof crossbars, hose support ({v.hose_system}), and roof panels ({v.roof_style})",
            estimated_minutes=95 if v.roof_style == "six-panel-bolted" else 40,
            people_required=1,
            tools=["5 mm hex key", "Jigsaw / hole saw (hose bulkhead)"],
            details=(
                f"Install overhead crossbars and {v.hose_system} support hardware under roof level "
                f"({design.hose.available_headroom_mm:.0f} mm clear above assumed machine box), cut hose "
                f"bulkhead opening, then secure roof panels ({v.roof_style})."
            ),
        ),
        AssemblyStep(
            step_number=7,
            title="Physical commissioning & dry-run CNC travel check",
            estimated_minutes=30,
            people_required=1,
            tools=["Tape measure", "Spring scale (optional)"],
            details=(
                "Jog Shapeoko 5 Pro slowly across full 4×4 XY perimeter and Z-home with Nilfisk "
                "vacuum ON and OFF. Verify zero hose kink/snag, smooth door cycling, and inward airflow "
                "at the right-wall passive inlet."
            ),
        ),
    ]
    return steps


def build_bom(design: DesignGraph) -> BomReport:
    """Aggregate complete Bill of Materials with [min, nominal, max] EUR pricing."""
    lines: list[BomLineItem] = []
    variant = design.variant

    if variant.detail_level == "order":
        return _bom_report(design, order_bom_lines(design))

    # 1. Extrusions (physical full-length frame & roof cut bars + door perimeter frames)
    ext_cuts: dict[str, list[float]] = defaultdict(list)
    for vp in design.visual_parts:
        if (
            vp.category == "extrusion"
            and vp.assembly in ("frame", "roof")
            and vp.catalog_id in PROFILES
        ):
            ext_cuts[vp.catalog_id].append(round(max(vp.size_mm), 1))
    for d in design.doors:
        if d.mechanism == "lift-off-vhb":
            continue
        ext_cuts["AST03003004"].extend(
            [
                round(d.leaf_width_mm, 1),
                round(d.leaf_width_mm, 1),
                round(d.leaf_height_mm, 1),
                round(d.leaf_height_mm, 1),
            ]
        )
        if d.secondary_width_mm > 0:
            ext_cuts["AST03003004"].extend(
                [
                    round(d.secondary_width_mm, 1),
                    round(d.secondary_width_mm, 1),
                    round(d.leaf_height_mm, 1),
                    round(d.leaf_height_mm, 1),
                ]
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
    for d in design.doors:
        if d.mechanism == "bifold-track":
            panel_areas["PC-4MM"].append((d.leaf_width_mm - 50.0, d.leaf_height_mm - 50.0))
            panel_areas["PC-4MM"].append((d.secondary_width_mm - 50.0, d.leaf_height_mm - 50.0))

    for cat_id, rects in sorted(panel_areas.items()):
        spec = PANELS[cat_id]
        area_m2 = sum((a * b) / 1e6 for a, b in rects)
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
                notes="Includes 12% sheet cutting waste."
                if spec.material_kind != "glass"
                else "Custom tempered glass quote.",
            )
        )

    # 3. Structural Joint Hardware
    joint_counts: dict[str, int] = defaultdict(int)
    for j in design.joints:
        spec = JOINTS[j.catalog_id]
        qty = max(1, round(j.fastener_count / max(1, spec.fastener_count)))
        joint_counts[j.catalog_id] += qty
    framed_leaves = sum(
        (2 if d.mechanism == "bifold-track" else 1)
        for d in design.doors
        if d.mechanism != "lift-off-vhb"
    )
    joint_counts["CJP3030L"] += framed_leaves * 4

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
    elif variant.roof_style == "two-panel-bolted":
        add_misc("ROOF-SCREW-M6X18", 36, "sets", "Screws at 300 mm spacing round both roof sheets.")
    elif variant.roof_style == "four-panel-clamped":
        add_misc("TOGGLE-CLAMP-KIT", 16, "pcs", "4 quick-release clamps × 4 roof panels.")
    elif variant.roof_style == "three-panel-clamped":
        add_misc("TOGGLE-CLAMP-KIT", 12, "pcs", "4 quick-release clamps × 3 roof panels.")
    elif variant.roof_style == "one-piece-single-beam":
        add_misc("TOGGLE-CLAMP-KIT", 6, "pcs", "6 perimeter draw latches securing one solid roof deck over stout 30×60 beam.")
    else:
        add_misc("TOGGLE-CLAMP-KIT", 4, "pcs", "2 front draw latches × 2 hinged roof lids.")

    n_swing = sum(1 for d in design.doors if d.mechanism == "swing")
    n_bifold = sum(1 for d in design.doors if d.mechanism == "bifold-track")
    n_liftoff_framed = sum(1 for d in design.doors if d.mechanism == "lift-off-framed")
    n_liftoff_vhb = sum(1 for d in design.doors if d.mechanism == "lift-off-vhb")
    n_sliding = sum(1 for d in design.doors if d.mechanism == "sliding-exterior")

    add_misc("MAG-LATCH-KIT", n_swing + n_liftoff_framed, "kits", "T-slot bolted handles + latches (zero Lexan holes).")
    add_misc("TOGGLE-CLAMP-KIT", (n_liftoff_framed + n_liftoff_vhb) * 4, "pcs", "Frame-mounted quarter-turn latches for lift-off doors (zero Lexan holes).")
    add_misc("VHB-EDGE-PULL-PAIR", n_liftoff_vhb, "pairs", "Anodized J-profile 3M VHB edge pulls (zero Lexan holes).")
    add_misc("SLIDING-TRACK-KIT", n_sliding, "door kits", "Exterior top/bottom sliding rails + V-wheel carriages + pull.")
    add_misc("BIFOLD-TRACK-KIT", n_bifold, "door kits")

    dims = variant.dimensions
    epdm_m = int(math.ceil((4 * (dims.width_mm + dims.depth_mm) + 8 * dims.height_mm) / 1000.0))
    add_misc("EPDM-GASKET-M", epdm_m, "m")
    glz_m = int(
        math.ceil(
            sum(
                2 * (d.leaf_width_mm + d.secondary_width_mm + d.leaf_height_mm)
                for d in design.doors
                if d.mechanism != "lift-off-vhb"
            )
            / 1000.0
        )
    )
    add_misc("FSP08-GLAZING-M", glz_m, "m")
    add_misc("FASTENER-PACK-FRAME", 4, "packs", "Structural M6 screws/washers/slot-nuts for 4 fixed wall bays.")
    add_misc("TABLE-ANCHOR-MDF20-KIT", 1, "kit", "8× CBR3030 interior hold-downs + M6×45 through-bolts + 60×30×4 mm MDF underside spreader plates + 7 m 30×4 mm EPDM base seal.")

    if variant.hose_system == "overhead-boom":
        add_misc("HOSE-ARM-KIT", 1, "kit")
    elif variant.hose_system == "xy-trolley":
        add_misc("HOSE-XY-TROLLEY-KIT", 1, "kit")
    add_misc(
        "HOSE-COLLAR-BASIC",
        1,
        "kit",
        "3D-printed PETG + TPU 95A gasket 40 mm roof exhaust bulkhead + 90° swept elbow.",
    )
    add_misc(
        "AIR-INTAKE-LABYRINTH-KIT",
        1,
        "kit",
        "CNC-cut 3-turn acoustic maze (plywood offcuts) + 15 mm foam + G4 filter mat + TPU gasket & inside cassette.",
    )

    add_misc("REAR-ELECTRICAL-KIT", 1, "kit")

    return _bom_report(design, lines)


def _bom_report(design: DesignGraph, lines: list[BomLineItem]) -> BomReport:
    t_min = round(sum(item.total_price_eur.min for item in lines), 2)
    t_nom = round(sum(item.total_price_eur.nominal for item in lines), 2)
    t_max = round(sum(item.total_price_eur.max for item in lines), 2)

    by_cat: dict[str, float] = defaultdict(float)
    by_sup: dict[str, float] = defaultdict(float)
    verified_eur = 0.0
    for item in lines:
        by_cat[item.category] += item.total_price_eur.nominal
        by_sup[item.supplier] += item.total_price_eur.nominal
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
        cost_by_supplier_eur={k: round(v, 2) for k, v in sorted(by_sup.items(), key=lambda kv: -kv[1])},
        total_mass_kg=round(sum(item.mass_kg for item in lines), 2),
        verified_cost_share_pct=round(100.0 * verified_eur / max(1.0, t_nom), 1),
        assembly_steps=_generate_assembly_steps(design),
    )


def compute_mountability(design: DesignGraph, bom: BomReport) -> MountabilityReport:
    """Quantify ease of assembly, custom metalwork burden, and maintenance speed."""
    variant = design.variant
    roof_fasteners = {
        "six-panel-bolted": 84,
        "four-panel-clamped": 16,
        "three-panel-clamped": 12,
        "two-panel-hinged": 4,
        "two-panel-bolted": sum(len(f.points_mm) for f in design.fixings if f.clamps_part_id.startswith("roof-panel-")) or 36,
        "one-piece-single-beam": 6,
    }[variant.roof_style]
    roof_remove_s = {
        "six-panel-bolted": 420.0,
        "four-panel-clamped": 25.0,
        "three-panel-clamped": 20.0,
        "two-panel-hinged": 10.0,
        "two-panel-bolted": 300.0,
        "one-piece-single-beam": 30.0,
    }[variant.roof_style]

    joint_fasteners = sum(j.fastener_count for j in design.joints)
    door_fasteners = sum(
        d.hinge_count * 4 + (58 if d.mechanism == "bifold-track" else 6) for d in design.doors
    )
    wall_fasteners = 48 if variant.include_shear_walls else 32
    if design.fixings:
        joint_fasteners = sum(JOINTS[c.catalog_id].fastener_count for c in design.connectors)
        door_fasteners = 0
        wall_fasteners = sum(len(f.points_mm) for f in design.fixings if not f.clamps_part_id.startswith("roof-panel-"))
    total_fasteners = joint_fasteners + door_fasteners + roof_fasteners + wall_fasteners

    printed_parts = sum(d.printed_parts_count for d in design.doors) + 3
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

    base_h = 3.5 + total_fasteners * 0.018 + printed_parts * 0.15 + onsite_metal_ops * 1.4
    if variant.side_access == "bifold-printed-track":
        base_h += 5.0
    if variant.hose_system == "xy-trolley":
        base_h += 2.5
    elif variant.hose_system == "overhead-boom":
        base_h += 1.0

    two_person_steps = 1
    if variant.front_doors == "glass-4mm-inset":
        two_person_steps += 2
    if variant.roof_style in ("two-panel-hinged", "two-panel-bolted", "one-piece-single-beam"):
        two_person_steps += 1

    if is_plywood(variant):
        # Everything is cut, glued and varnished by hand, so use the step times.
        base_h = sum(s.estimated_minutes for s in bom.assembly_steps) / 60

    score = 100.0
    score -= min(30.0, max(0.0, (total_fasteners - 140) * 0.12))
    score -= min(22.0, roof_fasteners * 0.24)
    score -= min(25.0, onsite_metal_ops * 7.5)
    score -= min(18.0, max(0.0, (printed_parts - 6) * 1.1))
    score -= min(10.0, max(0.0, (base_h - 6.0) * 1.2))
    score = round(max(5.0, min(100.0, score)), 1)

    notes: list[str] = []
    if variant.roof_style == "two-panel-bolted":
        notes.append(f"Roof is bolted down with {roof_fasteners} screws; it braces the frame and is not a service hatch.")
    elif roof_fasteners >= 60:
        notes.append(f"{roof_fasteners} roof bolts make routine overhead CNC access slow (~7 min/panel).")
    else:
        notes.append(f"Tool-free roof access in ~{roof_remove_s:.0f} s ({roof_fasteners} latches).")
    if variant.side_access == "bifold-printed-track":
        notes.append("Printed bifold tracks add ~300 parts, M4 steel tapping, and tight alignment tolerances.")
    elif variant.side_access == "left-hinged-rear-hatch":
        notes.append("One hinged left door needs about 720 mm of aisle; the rear hatch lifts off for the air filter.")
    elif variant.side_access == "sliding-exterior":
        notes.append("Exterior 1D sliding doors need ~45 mm projection (zero swing clearance, zero lifting, zero Lexan holes).")
    elif variant.side_access == "lift-off-framed":
        notes.append("Alum-framed lift-off doors use FSP08 rubber + T-slot handles (zero Lexan holes, zero swing space).")
    elif variant.side_access == "lift-off-vhb":
        notes.append("3M VHB edge-pull lift-off sheets weigh ~4.6 kg with zero holes in the Lexan and zero swing space.")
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
    clr = design.clearance
    front_h = clr.front_aperture_height_mm

    max_left_swing = 0.0
    max_rear_swing = 0.0
    for d in design.doors:
        if d.side == "left-rear":
            max_left_swing = (
                d.leaf_width_mm
                if d.mechanism in ("swing", "bifold-track")
                else 80.0
            )
        elif d.side == "back-right":
            max_rear_swing = (
                d.leaf_width_mm
                if d.mechanism in ("swing", "bifold-track")
                else 80.0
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
        f"Governing SF is {fea.structural_safety_factor:.2f}× (column Euler buckling SF {fea.min_column_buckling_sf:.1f}×).",
    )
    check(
        "STR-06", "structure", "advisory",
        "First natural vibration frequency (avoid CNC booming/rattle)",
        fea.first_modal_freq_hz, 12.0, "Hz", ">=", "datasheet-estimate",
        f"Lowest structural mode at {fea.first_modal_freq_hz:.1f} Hz (2nd mode {fea.second_modal_freq_hz:.1f} Hz).",
    )
    check(
        "STR-07", "structure", "advisory",
        "Roof/door panel deflection under -400 Pa vacuum suction",
        fea.vacuum_400pa_max_panel_sag_mm, 8.0, "mm", "<=", "datasheet-estimate",
        f"Max panel flex under -400 Pa clogged-inlet suction is {fea.vacuum_400pa_max_panel_sag_mm:.2f} mm.",
    )
    check(
        "DYN-01", "dynamics", "hard",
        "Zero jammed doors in MuJoCo friction/misalignment test",
        float(sum(1 for dt in mujoco.door_tests if dt.jammed)), 0.0, "jammed", "<=", "assumed",
        "All doors reach >=90% target opening smoothly."
        if not mujoco.any_door_jammed
        else "At least one door jammed under FEA-coupled track/hinge binding.",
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
        f"Tip-over requires {mujoco.stability_test.tip_over_push_force_n:.0f} N; 180 N E-stop tilt {mujoco.stability_test.cnc_estop_tilt_deg:.2f}°.",
    )
    check(
        "GEO-01", "geometry", "hard",
        "Front loading height clearance (board & machine access)",
        front_h, 750.0, "mm", ">=", "verified-spec",
        f"Clear front door opening height is {front_h:.0f} mm (workpiece height margin +{clr.loading_margin_height_mm:.0f} mm).",
    )
    check(
        "GEO-02", "geometry", "hard",
        "Workshop wall clearance for left/rear door swing",
        worst_swing_margin, 50.0, "mm", ">=", "assumed",
        f"Remaining wall margin with left/rear access open: {worst_swing_margin:.0f} mm.",
    )
    check(
        "GEO-03", "geometry", "hard",
        "Full 4×4 workpiece front loading width margin",
        clr.loading_margin_width_mm, 80.0, "mm", ">=", "verified-spec",
        f"Front loading width margin +{clr.loading_margin_width_mm:.0f} mm over {dims.workpiece_width_mm:.0f} mm sheet.",
    )
    check(
        "GEO-04", "geometry", "hard",
        "Zero 3D physical part collisions (>0.5 mm AABB overlap)",
        float(clr.collision_pair_count), 0.0, "pairs", "<=", "verified-spec",
        (
            "All physical extrusions, panels, doors, tracks, and joinery clear cleanly (0 colliding pairs)."
            if clr.collision_pair_count == 0
            else f"{clr.collision_pair_count} colliding pairs: {', '.join(clr.collision_pairs[:3])}."
        ),
    )
    check(
        "AIR-01", "airflow", "hard",
        "Passive right-wall baffled inlet area ratio (>= 2× hose bore)",
        clr.inlet_to_hose_ratio, 2.0, "×hose", ">=", "datasheet-estimate",
        f"Baffled inlet passage {clr.air_inlet_min_passage_mm2:.0f} mm² vs {clr.hose_cross_section_mm2:.0f} mm² hose bore ({clr.inlet_to_hose_ratio:.1f}×).",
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
        mujoco.hose_test.peak_carriage_drag_n
        if not mujoco.hose_test.snagged_or_kinked
        else max(25.0, mujoco.hose_test.peak_carriage_drag_n),
        22.0, "N", "<=", "assumed",
        f"Peak X-carriage drag {mujoco.hose_test.peak_carriage_drag_n:.1f} N; max bend {mujoco.hose_test.max_hose_bend_angle_deg:.0f}°.",
    )
    check(
        "HOS-03", "hose", "hard",
        "Roof hose bulkhead clears every roof metal beam",
        design.hose.bulkhead_beam_clearance_mm,
        20.0, "mm", ">=", "verified-spec",
        f"Bulkhead collar sits {design.hose.bulkhead_beam_clearance_mm:.1f} mm clear of nearest roof extrusion.",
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

    p_nom = bom.total_price_eur.nominal
    price_s = round(max(5.0, min(100.0, 100.0 - (p_nom - 650.0) * (90.0 / 1550.0))), 1)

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
    air = run_airflow(design)
    fea = run_fea(design, max(400.0, air.fault_pa) if variant.detail_level == "order" else 400.0)
    mujoco = run_mujoco_suite(design, fea, air.operating_pa)
    bom = build_bom(design)
    mount = compute_mountability(design, bom)
    invariants = evaluate_invariants(design, fea, mujoco, mount)
    if variant.detail_level == "order":
        invariants += order_invariants(design, fea, mujoco, air)
    scorecard = compute_scorecard(fea, mujoco, bom, mount, invariants)
    return VariantEvaluation(
        design=design,
        fea=fea,
        mujoco=mujoco,
        bom=bom,
        mountability=mount,
        invariants=invariants,
        scorecard=scorecard,
        airflow=air,
        order=order_readiness(design, invariants, mujoco),
    )


def compute_ablation_impacts(variant: VariantSpec) -> list[AblationImpact]:
    """Run single-factor what-if A/B ablations from a chosen baseline variant."""
    # Compare like with like: the detailed hardware exists for one design only.
    wood = is_plywood(variant)
    variant = variant.model_copy(update={"measurements": {}} if wood else {"detail_level": "concept", "measurements": {}})
    base = evaluate_variant(variant)
    candidates: list[tuple[str, str, str, VariantSpec]] = []

    def add_mod(label: str, field: str, new_val: str, **updates: object) -> None:
        mod = variant.model_copy(update=updates)
        # The plywood design is one fixed set of parts; only its size can change.
        if mod != variant and (not wood or field == "height_mm"):
            candidates.append((label, field, new_val, mod))

    add_mod(
        "Toggle structural shear walls",
        "include_shear_walls",
        str(not variant.include_shear_walls),
        include_shear_walls=not variant.include_shear_walls,
    )
    if variant.frame_profile != "4040":
        add_mod("Upgrade frame to 40×40", "frame_profile", "4040", frame_profile="4040")
    if variant.frame_profile != "3060-headers":
        add_mod("Use 3030 + upright 3060 header", "frame_profile", "3060-headers", frame_profile="3060-headers")
    if variant.joinery != "cbr-plus-gussets":
        add_mod("Add CJP3030L corner gussets", "joinery", "cbr-plus-gussets", joinery="cbr-plus-gussets")
    if variant.side_access != "sliding-exterior":
        add_mod("Switch side/rear to exterior sliding doors", "side_access", "sliding-exterior", side_access="sliding-exterior")
    if variant.side_access != "lift-off-framed":
        add_mod("Switch side/rear to alum-framed lift-off", "side_access", "lift-off-framed", side_access="lift-off-framed")
    if variant.side_access != "lift-off-vhb":
        add_mod("Switch side/rear to 3M VHB lift-off", "side_access", "lift-off-vhb", side_access="lift-off-vhb")
    if variant.front_doors != "polycarb-5mm-inset":
        add_mod("Switch front glazing to 5 mm polycarbonate", "front_doors", "polycarb-5mm-inset", front_doors="polycarb-5mm-inset")
    if variant.hinge_class != "metal-heavy-duty":
        add_mod("Upgrade to metal heavy-duty hinges", "hinge_class", "metal-heavy-duty", hinge_class="metal-heavy-duty")
    if variant.roof_style != "three-panel-clamped":
        add_mod("Switch roof to 3-panel clamped", "roof_style", "three-panel-clamped", roof_style="three-panel-clamped")
    if variant.hose_system != "overhead-boom":
        add_mod("Switch hose to overhead arm", "hose_system", "overhead-boom", hose_system="overhead-boom")
    if variant.dimensions.height_mm < 1060.0:
        dims_tall = variant.dimensions.model_copy(update={"height_mm": 1080.0})
        add_mod("Raise height to 1080 mm", "height_mm", "1080", dimensions=dims_tall)
    else:
        dims_low = variant.dimensions.model_copy(update={"height_mm": 900.0})
        add_mod("Lower height to 900 mm", "height_mm", "900", dimensions=dims_low)

    impacts: list[AblationImpact] = []
    for label, field, new_val, mod_spec in candidates:
        ev = evaluate_variant(mod_spec)
        impacts.append(
            AblationImpact(
                change_label=label,
                field=field,
                new_value=new_val,
                delta_solidity=round(ev.scorecard.solidity_score - base.scorecard.solidity_score, 1),
                delta_mountability=round(ev.scorecard.mountability_score - base.scorecard.mountability_score, 1),
                delta_price_eur=round(ev.bom.total_price_eur.nominal - base.bom.total_price_eur.nominal, 0),
                delta_racking_mm=round(ev.fea.conservative_max_racking_mm - base.fea.conservative_max_racking_mm, 2),
                delta_hard_passed=ev.scorecard.hard_invariants_passed - base.scorecard.hard_invariants_passed,
                all_hard_passed_after=ev.scorecard.all_hard_passed,
            )
        )
    impacts.sort(key=lambda x: (-x.delta_hard_passed, -x.delta_solidity, x.delta_price_eur))
    return impacts


def compare_variants(
    variants: list[VariantSpec], evaluate: Callable[[VariantSpec], VariantEvaluation] = evaluate_variant
) -> ComparisonSummary:
    """Evaluate a batch of variants and compute Pareto frontier & top recommendation."""
    evals = [evaluate(v) for v in variants]

    pareto_ids: list[str] = []
    for a in evals:
        sa = a.scorecard
        dominated = False
        for b in evals:
            if a.design.variant.id == b.design.variant.id:
                continue
            sb = b.scorecard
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

    passing = [e for e in evals if e.scorecard.all_hard_passed]
    # A design that can actually be ordered beats a concept, whatever the concept scores.
    orderable = [e for e in passing if e.order and e.order.digital_pass]
    pool = orderable or passing or evals
    best = max(pool, key=lambda e: e.scorecard.overall_score)

    return ComparisonSummary(
        evaluations=evals,
        recommended_variant_id=best.design.variant.id,
        pareto_frontier_ids=pareto_ids,
    )
