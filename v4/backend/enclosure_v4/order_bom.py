"""Bill of materials counted from the modelled parts and fixings, not from rules of thumb."""

from __future__ import annotations

import math
from collections import defaultdict

from .airflow import seam_length_m
from .catalog import HINGES, JOINTS, MISC_HARDWARE, PANELS, PROFILES
from .plywood import is_plywood
from .plywood_gate import plywood_bom_lines, plywood_steps
from .schema import AssemblyStep, BomLineItem, DesignGraph, RangeValue


def _times(r: RangeValue, f: float, add: float = 0.0) -> RangeValue:
    return RangeValue(min=round(r.min * f + add, 2), nominal=round(r.nominal * f + add, 2), max=round(r.max * f + add, 2),
                      unit="EUR", provenance=r.provenance, note=r.note)


def order_bom_lines(design: DesignGraph) -> list[BomLineItem]:
    if is_plywood(design.variant):
        return plywood_bom_lines(design)
    lines: list[BomLineItem] = []
    cuts: dict[str, list[float]] = defaultdict(list)
    for p in design.visual_parts:
        if p.category == "extrusion" and p.catalog_id in PROFILES:
            cuts[p.catalog_id].append(round(max(p.size_mm), 1))
    for cid, ls in sorted(cuts.items()):
        prof = PROFILES[cid]
        m = sum(ls) / 1000
        lines.append(BomLineItem(
            catalog_id=cid, name=prof.name, category="extrusion", supplier=prof.supplier, product_code=prof.product_code,
            quantity=len(ls), unit="cut pcs", cut_lengths_mm=sorted(ls, reverse=True), total_length_m=round(m, 2),
            mass_kg=round(m * prof.mass_kg_per_m, 2), unit_price_eur=prof.price_eur_per_m,
            total_price_eur=_times(prof.price_eur_per_m, m, len(ls) * prof.cut_fee_eur), provenance=prof.provenance,
            notes=f"{len(ls)} square cuts, +/-0.5 mm."))

    rects: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for p in design.panels:
        d = sorted(p.size_mm)
        rects[p.catalog_id].append((d[1], d[2]))
    for cid, rs in sorted(rects.items()):
        spec = PANELS[cid]
        area = sum(a * b for a, b in rs) / 1e6
        lines.append(BomLineItem(
            catalog_id=cid, name=spec.name, category="glazing" if spec.material_kind == "polycarbonate" else "panel",
            supplier=spec.supplier, product_code=spec.product_code, quantity=len(rs), unit="panels", total_area_m2=round(area, 2),
            mass_kg=round(area * spec.thickness_mm / 1000 * spec.density_kg_per_m3, 2), unit_price_eur=spec.price_eur_per_m2,
            total_price_eur=_times(spec.price_eur_per_m2, area * 1.12), provenance=spec.provenance,
            notes="Sizes in cutlist.csv; pane sizes include 6 mm slot engagement on every edge. 12% waste allowed."))

    joints: dict[str, int] = defaultdict(int)
    for c in design.connectors:
        joints[c.catalog_id] += 1
    anchors = sum(1 for p in design.visual_parts if p.id.startswith("hw-table-anchor-"))
    n_cbr, n_cjp = joints["CBR3030"], joints["CJP3030L"]
    for cid, n, note in (("CBR3030", n_cbr + anchors, f"{n_cbr} in the frame, {anchors} as table hold-downs."),
                         ("CJP3030L", n_cjp, "Frame corners and four per framed door leaf.")):
        spec = JOINTS[cid]
        lines.append(BomLineItem(
            catalog_id=cid, name=spec.name, category="joinery", supplier=spec.supplier, product_code=spec.product_code, quantity=n,
            unit="pcs", mass_kg=round(n * spec.mass_kg, 2), unit_price_eur=spec.unit_price_eur,
            total_price_eur=_times(spec.unit_price_eur, n), provenance=spec.provenance, notes=note + " Screws listed separately."))

    n_hinge = sum(d.hinge_count for d in design.doors)
    h = HINGES["HINGE-ZN-HEAVY"]
    lines.append(BomLineItem(
        catalog_id=h.catalog_id, name=h.name, category="hardware", supplier=h.supplier, product_code=h.product_code, quantity=n_hinge,
        unit="pcs", mass_kg=round(n_hinge * h.mass_kg, 2), unit_price_eur=h.unit_price_eur, total_price_eur=_times(h.unit_price_eur, n_hinge),
        provenance=h.provenance, notes="Three per hinged leaf. No published load rating."))

    qty: dict[str, float] = defaultdict(float)
    for f in design.fixings:
        qty[f.fastener_catalog_id] += len(f.points_mm)
    qty["SLOT8-M6X14-SET"] = 2 * n_cbr + anchors
    qty["SLOT8-M6X10-SET"] = 5 * n_cjp
    qty["TABLE-ANCHOR-SET"] = anchors
    for p in design.visual_parts:
        if p.catalog_id in ("DOOR-HANDLE-M443", "GN4470-CATCH", "RELIEF-MESH-60"):
            qty[p.catalog_id] += 1
    qty["SETTING-BLOCKS"] = len(design.glazing)
    qty["GLAZING-TAPE-M"] = sum(4 * sum(g.cut_mm) for g in design.glazing) / 1000
    dims = design.variant.dimensions
    qty["BASE-SEAL-M"] = 2 * (dims.width_mm + dims.depth_mm + 120) / 1000
    qty["EPDM-GASKET-M"] = seam_length_m(design)
    for cid in ("HOSE-ARM-KIT", "HOSE-COLLAR-BASIC", "AIR-INTAKE-LABYRINTH-KIT", "REAR-ELECTRICAL-KIT"):
        qty[cid] = 1
    spares = {"fasteners"}
    for cid, q in sorted(qty.items()):
        spec = MISC_HARDWARE[cid]
        n = math.ceil(q * 1.05) if spec.category in spares or cid.endswith("-M") else math.ceil(q)
        note = spec.notes + (f" {q:.0f} used, 5% spare." if n != q and spec.category in spares else "")
        lines.append(BomLineItem(
            catalog_id=cid, name=spec.name, category=spec.category, supplier=spec.supplier, product_code=spec.product_code,
            quantity=n, unit="m" if cid.endswith("-M") else "pcs", mass_kg=round(n * spec.mass_kg, 2), unit_price_eur=spec.unit_price_eur,
            total_price_eur=_times(spec.unit_price_eur, n), provenance=spec.provenance, notes=note.strip()))
    return lines


def order_assembly_steps(design: DesignGraph) -> list[AssemblyStep]:
    if is_plywood(design.variant):
        return plywood_steps(design)
    n = {f.id: len(f.points_mm) for f in design.fixings}
    walls = sum(c for k, c in n.items() if k.startswith("fix-wall-"))
    trims = sum(c for k, c in n.items() if k.startswith("fix-trim-"))
    roof = sum(c for k, c in n.items() if k.startswith("fix-roof-"))
    anchors = sum(1 for p in design.visual_parts if p.id.startswith("hw-table-anchor-"))
    frame = sum(1 for c in design.connectors if not c.id.startswith(("front-", "left-rear-")))
    hexes = ["4 mm and 5 mm hex keys", "Torque driver, 5 Nm"]
    rows: list[tuple[str, int, int, list[str], str]] = [
        ("Bottom frame, squared and bolted to the table", 90, 2, [*hexes, "Tape measure", "6.5 mm drill"],
         "Lay the 30x4 mm base seal. Drop every slot nut the bottom rails need into the slots now: closed corners block them later. "
         f"Join the rails with CBR3030 brackets in the lower slot, match diagonals within 1.5 mm, then through-bolt the {anchors} hold-downs. "
         "Put a 4 mm rigid pad under each hold-down foot so it does not tilt on the seal."),
        ("Posts, top rails and roof beam", 120, 2, [*hexes, "Square", "Spirit level"],
         f"Fit the remaining frame hardware ({frame} brackets and plates in total). Each corner needs its CJP plate and its CBR brackets: "
         "one alone is soft out of plane. The roof beam uses eight brackets, four per end. Check diagonals before final torque."),
        ("Walls, opening trims and air inlet", 120, 1, [*hexes, "6.5 mm drill and countersink"],
         f"Drill the sheets from panels.dxf and countersink the outer faces. Fit {walls} wall screws and {trims} trim screws, all flush. "
         "Fit the inlet maze, filter and the mesh on the 60 mm relief hole. Never filter or cover that hole."),
        ("Controller, E-stop and cables", 45, 1, [*hexes],
         "Both go outside the back wall. Bolt the E-stop holder at the rear-left corner on 6 mm spacers. Bolt the controller board near the middle on "
         "10 mm spacers, rest the case on its shelf and strap it. Do not drill the case. Run cables through the 50 mm hole beside the middle post."),
        ("Doors, stops and rear hatch", 200, 2, [*hexes, "2.4 mm setting blocks"],
         "Build each door around its pane: tape both faces, set blocks on all four edges, then close the last rail. Hang the front and left doors on M8 "
         "countersunk screws with a 6 mm gap, then fit the stop strips and magnetic catches. Fit the hatch ledge, tape the back-right opening, rest the "
         "hatch on the ledge and close it with six star knobs."),
        ("Roof sheets and hose arm", 90, 2, [*hexes, "64 mm hole saw"],
         f"Bolt the swivel plate under the roof beam and fit the single 430 mm arm. Leave 850 mm of hose hanging from its tip. Screw down both roof sheets "
         f"with {roof} screws: they brace the frame, so do not leave any out."),
        ("Commissioning", 60, 1, ["Tape measure", "Spring scale"],
         "Push the front-left top corner with 150 N and measure drift: more than 1 mm means loose joints. Open every door with the vacuum running and check the E-stop is in reach. "
         "Jog the full travel with the vacuum off, then on, watching the hose."),
    ]
    return [AssemblyStep(step_number=i + 1, title=t, estimated_minutes=m, people_required=p, tools=tools, details=d)
            for i, (t, m, p, tools, d) in enumerate(rows)]
