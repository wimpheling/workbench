"""Wood-specific checks, shopping list and build steps for the plywood design."""

from __future__ import annotations

import math
from collections import defaultdict

from .airflow import seam_length_m
from .catalog import HINGES, JOINTS, MISC_HARDWARE, PANELS, PINE_E, PINE_FM, PROFILES
from .plywood import (
    FOAM,
    FOAM_FREE,
    LEAF_GAP,
    LEAF_T,
    PC_HOLE,
    SCREW_D,
    B,
    cut_length_mm,
    is_double,
)
from .schema import AssemblyStep, BomLineItem, DesignGraph, FeaReport, InvariantResult, RangeValue

STOCK_MM = 2400.0
KERF = 4.0
SHEET = (2440.0, 1220.0)
PC_EXPANSION = 65e-6  # per K
TEMP_SWING_K = 35.0
MOISTURE_SWING_PCT = 6.0  # wood moisture content over a year in an unheated Lisbon shop, assumed
PINE_MOVEMENT = 0.0025  # across the grain, per 1 % moisture
BOW_MM_PER_M = 2.0  # straightness to insist on when choosing battens
FAULT_PA = 400.0


def strip_bending(width_mm: float, span_mm: float, b: float, h: float) -> tuple[float, float]:
    """Deflection (mm) and stress (MPa) of a batten carrying `width_mm` of a sheet at the fault pressure."""
    w = FAULT_PA * 1e-6 * width_mm
    i = b * h**3 / 12
    return 5 * w * span_mm**4 / (384 * PINE_E * i), w * span_mm**2 / 8 * (h / 2) / i


def without_glue(design: DesignGraph) -> DesignGraph:
    return design.model_copy(update={"fixings": [f.model_copy(update={"glued": False}) for f in design.fixings]})


def plywood_invariants(design: DesignGraph, screws_only: FeaReport) -> list[InvariantResult]:
    out: list[InvariantResult] = []

    def check(cid: str, cat: str, title: str, val: float, lim: float, unit: str, cmp: str, msg: str) -> None:
        ok = val <= lim if cmp == "<=" else val >= lim
        out.append(InvariantResult(id=cid, category=cat, severity="hard", status="pass" if ok else "fail", title=title, measured=round(val, 2),  # type: ignore[arg-type]
                                   limit=round(lim, 2), unit=unit, comparison=cmp, provenance="assumed", message=msg))  # type: ignore[arg-type]

    panes = [p for p in design.panels if p.id.endswith("-glazing")]
    reach = max(math.hypot(*sorted(p.size_mm)[1:]) / 2 for p in panes)
    growth = reach * PC_EXPANSION * TEMP_SWING_K
    play = (PC_HOLE - SCREW_D) / 2
    check("ORD-05", "geometry", "Clear sheets can expand around their screws", growth, play, "mm", "<=",
          f"The furthest screw sees {growth:.1f} mm of movement; a {PC_HOLE:.0f} mm hole allows {play:.1f} mm.")
    # Two door stiles face each other across the gap, and both can swell.
    swell = 2 * B * PINE_MOVEMENT * MOISTURE_SWING_PCT
    check("ORD-06", "geometry", "Doors still clear each other when the wood swells", LEAF_GAP - swell, 1.0, "mm", ">=",
          f"Two stiles swell up to {swell:.1f} mm in total, out of a {LEAF_GAP:.0f} mm gap.")
    tall = max(d.leaf_height_mm for d in design.doors if d.mechanism == "swing")
    bow = BOW_MM_PER_M * tall / 1000
    check("ORD-11", "geometry", "Foam still seals against a slightly bowed door", FOAM_FREE - FOAM - bow, 0.5, "mm", ">=",
          f"A {tall:.0f} mm door bowed {bow:.1f} mm still squeezes the foam by {FOAM_FREE - FOAM - bow:.1f} mm.")
    # A front door's middle rail hands the stiles a point load, but less in total than the even load assumed here.
    lower = next(d for d in design.doors if d.id == "back-lower")
    bars = [("door edge", *strip_bending(d.leaf_width_mm / 2, d.leaf_height_mm, B, LEAF_T)) for d in design.doors if d.mechanism == "swing"]
    bars.append(("rear panel batten", *strip_bending(lower.leaf_height_mm, lower.leaf_width_mm, B, LEAF_T)))
    what, sag, _ = max(bars, key=lambda r: r[1])
    stress = max(r[2] for r in bars)
    check("STR-10", "structure", "Door edges and rear batten at full suction", sag, 10.0, "mm", "<=",
          f"The {what} bends {sag:.1f} mm at {FAULT_PA:.0f} Pa, twice what a blocked inlet produces.")
    check("STR-11", "structure", "Door and batten bending strength", PINE_FM / max(stress, 1e-9), 1.5, "SF", ">=",
          f"Peak {stress:.1f} MPa against a design strength of {PINE_FM:.0f} MPa.")
    # Glue can fail unseen, so the screws must be enough on their own.
    f = screws_only
    check("STR-12", "structure", "Lean under a 150 N push if all the sheet glue failed", f.conservative_max_racking_mm, 3.5, "mm", "<=",
          f"Screws alone: {f.conservative_max_racking_mm:.2f} mm of lean, first vibration at {f.first_modal_freq_hz:.1f} Hz.")
    check("STR-13", "structure", "Strength if all the sheet glue failed", f.structural_safety_factor, 1.5, "SF", ">=", f"Screws alone keep a safety factor of {f.structural_safety_factor:.2f}.")
    return out


def _times(r: RangeValue, f: float) -> RangeValue:
    return RangeValue(min=round(r.min * f, 2), nominal=round(r.nominal * f, 2), max=round(r.max * f, 2), unit="EUR", provenance=r.provenance, note=r.note)


def pack_lengths(cuts: list[float], stock: float = STOCK_MM) -> list[list[float]]:
    """First-fit decreasing: which cuts come out of which stock length."""
    bins: list[list[float]] = []
    for c in sorted(cuts, reverse=True):
        if c > stock:
            raise ValueError(f"{c:.0f} mm cut is longer than {stock:.0f} mm stock")
        for b in bins:
            if sum(b) + len(b) * KERF + c <= stock:
                b.append(c)
                break
        else:
            bins.append([c])
    return bins


def pack_sheets(rects: list[tuple[float, float]], sheet: tuple[float, float] = SHEET) -> int:
    """Guillotine packing with rotation; returns the number of whole sheets."""
    free: list[list[tuple[float, float]]] = []
    for r in sorted(rects, key=lambda r: -r[0] * r[1]):
        best: tuple[float, int, int, float, float] | None = None
        for si, spaces in enumerate(free):
            for fi, (fw, fh) in enumerate(spaces):
                for w, h in (r, r[::-1]):
                    if w <= fw and h <= fh and (best is None or min(fw - w, fh - h) < best[0]):
                        best = (min(fw - w, fh - h), si, fi, w, h)
            if best:
                break
        if best is None:
            w, h = max(r), min(r)
            if w > sheet[0] or h > sheet[1]:
                raise ValueError(f"{r} does not fit on a sheet")
            free.append([sheet])
            best = (0.0, len(free) - 1, 0, w, h)
        _, si, fi, w, h = best
        fw, fh = free[si].pop(fi)
        rw, rh = fw - w - KERF, fh - h - KERF
        # Keep the larger leftover in one piece.
        free[si] += [(rw, fh), (w, rh)] if rw * fh > fw * rh else [(rw, h), (fw, rh)]
        free[si] = [f for f in free[si] if min(f) > 20.0]
    return len(free)


def plywood_bom_lines(design: DesignGraph) -> list[BomLineItem]:
    lines: list[BomLineItem] = []
    cuts: dict[str, list[float]] = defaultdict(list)
    for p in design.visual_parts:
        if p.category == "timber" and p.catalog_id:
            cuts[p.catalog_id].append(cut_length_mm(p))
    for cid, ls in sorted(cuts.items()):
        prof, n = PROFILES[cid], len(pack_lengths(ls))
        m = n * STOCK_MM / 1000
        lines.append(BomLineItem(
            catalog_id=cid, name=prof.name, category="timber", supplier=prof.supplier, product_code=prof.product_code, quantity=n, unit="x 2.4 m",
            cut_lengths_mm=sorted(ls, reverse=True), total_length_m=round(m, 2), mass_kg=round(sum(ls) / 1000 * prof.mass_kg_per_m, 2), unit_price_eur=prof.price_eur_per_m,
            total_price_eur=_times(prof.price_eur_per_m, m), provenance="assumed",
            notes=f"{len(ls)} cuts from {n} lengths. Buy one spare. Pick straight, dry battens (at most {BOW_MM_PER_M:.0f} mm bow per metre)."))
    rects: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for p in design.panels:
        a, b = sorted(p.size_mm)[1:]
        rects[p.catalog_id].append((b, a))
    for cid, rs in sorted(rects.items()):
        spec = PANELS[cid]
        area = sum(a * b for a, b in rs) / 1e6
        whole = pack_sheets(rs) if cid == "WOOD-6MM" else 0
        buy = whole * SHEET[0] * SHEET[1] / 1e6 if whole else area * (1.5 if spec.material_kind != "polycarbonate" else 1.12)
        lines.append(BomLineItem(
            catalog_id=cid, name=spec.name, category="glazing" if spec.material_kind == "polycarbonate" else "panel", supplier=spec.supplier, product_code=spec.product_code,
            quantity=whole or len(rs), unit="sheets 2440x1220" if whole else "panels", total_area_m2=round(area, 2), mass_kg=round(area * spec.thickness_mm / 1000 * spec.density_kg_per_m3, 2),
            unit_price_eur=spec.price_eur_per_m2, total_price_eur=_times(spec.price_eur_per_m2, buy), provenance=spec.provenance,
            notes=f"{len(rs)} pieces nested on {whole} whole sheets." if whole else "Cut to size; sizes in cutlist.csv."))

    joints: dict[str, int] = defaultdict(int)
    for c in design.connectors:
        joints[c.catalog_id] += 1
    for cid, n in sorted(joints.items()):
        spec = JOINTS[cid]
        lines.append(BomLineItem(catalog_id=cid, name=spec.name, category="joinery", supplier=spec.supplier, product_code=spec.product_code, quantity=n, unit="pcs", mass_kg=round(n * spec.mass_kg, 2),
                                 unit_price_eur=spec.unit_price_eur, total_price_eur=_times(spec.unit_price_eur, n), provenance="assumed", notes="Price includes its screws. " + spec.notes))
    h, n_hinge = HINGES["HINGE-BUTT-80"], sum(d.hinge_count for d in design.doors)
    lines.append(BomLineItem(catalog_id=h.catalog_id, name=h.name, category="hardware", supplier=h.supplier, product_code=h.product_code, quantity=n_hinge, unit="pcs", mass_kg=round(n_hinge * h.mass_kg, 2),
                             unit_price_eur=h.unit_price_eur, total_price_eur=_times(h.unit_price_eur, n_hinge), provenance="assumed", notes="Three per door. " + h.notes))

    qty: dict[str, float] = defaultdict(float)
    for f in design.fixings:
        # Hinges are screwed to the door as well as to the post.
        qty[f.fastener_catalog_id] += len(f.points_mm) * (2 if f.fastener_catalog_id == "HINGE-SCREW-4X30" else 1)
    anchors = {p.id.split("-")[3]: p.catalog_id for p in design.visual_parts if p.id.startswith("hw-table-anchor-")}
    for cid in anchors.values():
        qty[str(cid)] += 1
    for p in design.visual_parts:
        if p.catalog_id in ("DOOR-HANDLE-M443", "RELIEF-MESH-60", "WOOD-CATCH") or p.id.startswith("latch-") and p.id.endswith("-block"):
            qty[str(p.catalog_id)] += 1
        elif p.catalog_id in ("DOOR-FOAM-M", "BASE-SEAL-M"):
            qty[p.catalog_id] += max(p.size_mm) / 1000
    qty["DOOR-FOAM-M"] += seam_length_m(design) / 4  # under the cover strips and round the fixed sheets where gaps show
    for cid in ("HOSE-ARM-KIT", "HOSE-COLLAR-BASIC", "AIR-INTAKE-LABYRINTH-KIT", "REAR-ELECTRICAL-KIT", "VARNISH-2L5"):
        qty[cid] = 1
    qty["WOOD-GLUE"] = 4 if is_double(design.variant) else 3  # the second layer needs glue over its whole face
    for cid, q in sorted(qty.items()):
        spec = MISC_HARDWARE[cid]
        n = math.ceil(q * 1.1) if spec.category == "fasteners" and q > 20 or cid.endswith("-M") else math.ceil(q)
        lines.append(BomLineItem(catalog_id=cid, name=spec.name, category=spec.category, supplier=spec.supplier, product_code=spec.product_code, quantity=n, unit="m" if cid.endswith("-M") else "pcs",
                                 mass_kg=round(n * spec.mass_kg, 2), unit_price_eur=spec.unit_price_eur, total_price_eur=_times(spec.unit_price_eur, n), provenance=spec.provenance, notes=spec.notes))
    return lines


def plywood_steps(design: DesignGraph) -> list[AssemblyStep]:
    n = {f.id: len(f.points_mm) for f in design.fixings}
    walls = sum(c for k, c in n.items() if k.startswith("fix-wall-"))
    roof = sum(c for k, c in n.items() if k.startswith("fix-roof-"))
    big = sum(1 for c in design.connectors if c.catalog_id == "ANGLE-90")
    double = is_double(design.variant)
    liner = ("Glue the second layer inside every fixed wall, over the whole face, and clamp or weight it until dry. Cut its openings first: 70 mm at the relief hole, "
             "74 mm square at the cable grommet, and the filter window. The filter holder screws to the outer sheet, inside that window. "
             if double else "Glue the second layer inside the left wall. ")
    bolts = ("Drill the mounting holes through both layers after the glue dries, and use bolts 6 mm longer than for a single sheet. Use wide washers inside. "
             if double else "Use wide washers inside, because 6 mm plywood is thin. ")
    rear = "Glue the second layer inside each rear panel, 8 mm clear of the opening all round. " if double else ""
    drill = ["Drill driver", "3 mm pilot bit", "Countersink"]
    rows: list[tuple[str, int, int, list[str], str]] = [
        ("Varnish, cut and bolt down the base", 240, 1, [*drill, "Mitre saw", "Square", "Tape measure"],
         "Cut every batten and sheet, mask every strip that will be glued, then varnish the rest twice before assembly. Glue does not hold on varnish. Lay the 4 mm base strip. The bottom rails meet at the corner posts, so stand and join the four posts at the same time. "
         "Match the diagonals within 2 mm. Bolt the eight angles through the table, plus two bolts straight down through the front sill. "
         "Support the table under all four edges; its top alone should not carry this."),
        ("Middle posts, top rails, roof beam and ribs", 240, 2, [*drill, "Clamps", "Spirit level"],
         f"Glue each joint, then fit its long screws and steel angle ({big} large angles in total). The front header and roof beam stand on edge, 95 mm tall. "
         "Glue and screw the two hose-arm blocks to the beam. Check the diagonals of every face before the glue sets."),
        ("Fixed plywood walls and air inlet", 240 if double else 150, 1, [*drill, "60 mm hole saw", "Jigsaw"],
         f"Glue and screw the four sheets with {walls} screws at 150 mm. They stop the frame leaning, so leave none out. Spread glue on the whole batten face, on bare wood, and screw within ten minutes. {liner}Fit the inlet maze, filter and the mesh on the 60 mm relief hole. Never cover that hole."),
        ("Controller, E-stop and cables", 45, 1, [*drill],
         f"Both go outside the back wall: the E-stop holder at the rear-left corner, the controller board near the middle. {bolts}Do not drill the controller case."),
        ("Doors and rear panels", 330 if double else 300, 2, [*drill, "8 mm bit", "Clamps"],
         "Half-lap and glue the four door frames on a flat surface; the two front ones have a middle rail. Drill the clear sheets 8 mm and screw them on with soft washers, not too tight. Stick the foam to the frame, hang the doors with a 3 mm gap, then add the cover strips, magnetic catches and two turn buttons per pair. Close the turn buttons before every cut. "
         f"{rear}Glue the threaded inserts into the back posts and fit the two rear panels, lower one first."),
        ("Roof and hose arm", 120, 2, [*drill, "64 mm hole saw"],
         f"Bolt the swivel plate to the blocks under the beam and fit the single 430 mm arm, leaving 850 mm of hose hanging. Glue and screw both roof sheets with {roof} screws: the roof braces the frame."),
        ("Checks before the first cut", 60, 1, ["Tape measure", "Spring scale", "Torch"],
         "Push the front-left top corner with 150 N: more than 1 mm of movement means a loose joint. Shine a torch from inside in the dark to find leaks. Open every door with the vacuum running, and reach for the E-stop. Jog the full travel, watching the hose. Recheck screws and door gaps after a month."),
    ]
    return [AssemblyStep(step_number=i + 1, title=t, estimated_minutes=m, people_required=p, tools=tools, details=d) for i, (t, m, p, tools, d) in enumerate(rows)]


WOOD_PHYSICAL_ONLY = [
    "Joint stiffness: build one glued corner with its angle and load it before trusting the drift figures.",
    "Real wood: battens vary. Reject bowed, wet or knotty ones, and check the doors again after a month.",
    "Seam leakage: assumed the same as the aluminium design. Wood may leak more; test with a torch and smoke.",
    "Hinges, catches and threaded inserts: no published load ratings.",
    "Thrown pieces: plywood strength against impact and the turn buttons are estimates. Stay clear of the back and right side while cutting, and wear eye protection.",
    "E-stop reach: stand where you work and check you can hit it with every door open.",
    "Noise and dust escape: not simulated. 6 mm plywood blocks less sound than 9 mm.",
    "Fire: wood dust and a wooden box. Never run it unattended, and keep an extinguisher by the exit.",
    "Table: its strength is not modelled.",
]

__all__ = ["WOOD_PHYSICAL_ONLY", "pack_lengths", "pack_sheets", "plywood_bom_lines", "plywood_invariants", "plywood_steps", "without_glue"]
