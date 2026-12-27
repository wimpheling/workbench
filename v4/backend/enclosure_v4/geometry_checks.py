"""Static, swept-door, machine-travel, seating and fixing audits for order-grade designs.

Boxes are exact for every part except brackets and moulded hardware, for which
they are conservative outer bounds. L-plates are split into their two legs.
Overlap is only excused where the design *declares* a slot capture (bracket lugs
in the bars they join, panes in their own frame), and only to the declared depth.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .order_detail import (
    CBR_BBOX,
    CBR_BOLT_RANGE,
    CBR_LUG,
    CJP_HOLE_EDGE,
    CJP_SIZE,
    CJP_T,
    PANE_BITE,
    euler_matrix,
    panel_holes,
)
from .schema import ConnectorSpec, DesignGraph, DoorMechanism, VisualPart

TOL = 0.05
Box = tuple[np.ndarray, np.ndarray]


def _cbr_body(vp: VisualPart) -> Box:
    """CBR3030 envelope with its 2.12 mm locating lugs trimmed off both seat faces."""
    c, s = np.array(vp.center_mm), np.array(vp.size_mm)
    legs = euler_matrix(vp.rotation_deg) @ np.array((0.0, 1.0, 1.0))  # both leg directions summed
    lo, hi = c - s / 2, c + s / 2
    for k in range(3):
        if legs[k] > 0.5:
            lo[k] += CBR_LUG
        elif legs[k] < -0.5:
            hi[k] -= CBR_LUG
    return lo, hi


def part_boxes(vp: VisualPart, connectors: dict[str, ConnectorSpec]) -> list[Box]:
    c, s = np.array(vp.center_mm), np.array(vp.size_mm)
    conn = connectors.get(vp.id)
    if vp.step_mesh_id == "CBR3030" and max(vp.size_mm) == CBR_BBOX:
        # Body only. The lugs occupy the slot mouth, which `_touches` checks by slot line.
        return [_cbr_body(vp)]
    if conn is None or conn.catalog_id != "CJP3030L":
        return [(c - s / 2, c + s / 2)]
    out: list[Box] = []
    n = "xyz".index(conn.plane_normal_axis)
    for a, b in (conn.leg_dirs, conn.leg_dirs[::-1]):
        lo, hi = c - s / 2, c + s / 2
        # Leg runs along `a` and is one leg-width wide along `b`.
        k = [abs(v) for v in b].index(1)
        edge = conn.heel_mm[k] - CJP_HOLE_EDGE * b[k]
        far = conn.heel_mm[k] + CJP_HOLE_EDGE * b[k]
        lo[k], hi[k] = min(edge, far), max(edge, far)
        assert k != n and abs((hi - lo)[n] - CJP_T) < 1e-6 and max(hi - lo) <= CJP_SIZE + 1e-6
        out.append((lo, hi))
    return out


def _overlap(a: Box, b: Box) -> np.ndarray:
    return np.minimum(a[1], b[1]) - np.maximum(a[0], b[0])


def _hinge_pair(a: str, b: str) -> bool:
    return "-hinge-" in a and a.rsplit("-", 1)[0] == b.rsplit("-", 1)[0]


@dataclass(frozen=True)
class GeometryAudit:
    static_collisions: list[str]
    swept_collisions: list[str]
    machine_conflicts: list[str]
    unseated: list[str]
    unfixed: list[str]
    unsupported: list[str]


def _excused(a: VisualPart, b: VisualPart, o: np.ndarray) -> bool:
    for p, q in ((a, b), (b, a)):
        if p.category == "glazing" and q.category == "extrusion" and p.motion_group == q.motion_group:
            if sorted(o)[1] <= PANE_BITE + TOL:
                return True
    return _hinge_pair(a.id, b.id)


def _swing_poly(box: Box, pivot: tuple[float, float], ang: float) -> np.ndarray:
    (x0, y0, _), (x1, y1, _) = box
    pts = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]) - pivot
    c, s = math.cos(ang), math.sin(ang)
    return pts @ np.array([[c, s], [-s, c]]) + pivot


def _poly_depth(p: np.ndarray, q: np.ndarray) -> float:
    """Separating-axis penetration depth of two convex quads (<=0 means apart)."""
    best = math.inf
    for poly in (p, q):
        for i in range(len(poly)):
            e = poly[(i + 1) % len(poly)] - poly[i]
            n = np.array([-e[1], e[0]]) / max(1e-9, float(np.hypot(*e)))
            a, b = p @ n, q @ n
            best = min(best, float(min(a.max(), b.max()) - max(a.min(), b.min())))
    return best


def slide_vector(door: DoorMechanism, travel: float) -> np.ndarray:
    return np.array((0.0, -travel, 0.0)) if door.side == "left-rear" else np.array((-travel, 0.0, 0.0))


def swept_collisions(design: DesignGraph, conns: dict[str, ConnectorSpec], steps: int = 40, tol: float = 0.5) -> list[str]:
    phys = [p for p in design.visual_parts if p.category != "reference"]
    travel = {t.door_id: t.travel_mm for t in design.sliding_tracks}
    boxes = {p.id: part_boxes(p, conns) for p in phys}
    found: dict[tuple[str, str], str] = {}
    for d in design.doors:
        mg = f"{d.id}-a"
        moving = [p for p in phys if p.motion_group == mg and "-hinge-" not in p.id]
        # The left leaf opens second, so the right one is already out of its way.
        fixed = [p for p in phys if p.motion_group != mg and not (d.side == "front-left" and p.motion_group == "front-right-a")
                 and not p.id.startswith((f"{d.id}-hinge-", f"{d.id}-mag-catch"))]
        if d.mechanism == "sliding-exterior":
            v = slide_vector(d, travel[d.id])
            for p in moving:
                for q in fixed:
                    for a in boxes[p.id]:
                        # Straight-line travel sweeps an exact box.
                        sweep = (np.minimum(a[0], a[0] + v), np.maximum(a[1], a[1] + v))
                        if any(float(_overlap(sweep, b).min()) > tol for b in boxes[q.id]):
                            found.setdefault((p.id, q.id), f"{p.id} hits {q.id} while sliding")
            continue
        piv = np.array(d.hinge_pivot_mm[:2])
        reach = max(float(np.hypot(*(np.maximum(np.abs(a[0][:2] - piv), np.abs(a[1][:2] - piv))))) for p in moving for a in boxes[p.id])
        near = []
        for q in fixed:
            for b in boxes[q.id]:
                gap = np.maximum(0.0, np.maximum(b[0][:2] - piv, piv - b[1][:2]))
                if float(np.hypot(*gap)) < reach:
                    near.append((q, b, np.array([(b[0][0], b[0][1]), (b[1][0], b[0][1]), (b[1][0], b[1][1]), (b[0][0], b[1][1])])))
        for p in moving:
            for a in boxes[p.id]:
                cand = [n for n in near if min(a[1][2], n[1][1][2]) - max(a[0][2], n[1][0][2]) > tol]
                for i in range(1, steps + 1):
                    deg = d.open_angle_deg * i / steps
                    poly = _swing_poly(a, (float(piv[0]), float(piv[1])), math.radians(deg) * d.swing_sign)
                    lo, hi = poly.min(axis=0), poly.max(axis=0)
                    for q, b, sq in cand:
                        if (np.minimum(hi, b[1][:2]) - np.maximum(lo, b[0][:2])).min() > tol and _poly_depth(poly, sq) > tol:
                            found.setdefault((p.id, q.id), f"{p.id} hits {q.id} at {deg:.0f} deg")
    return list(found.values())


MIN_HOLE_EDGE = 10.0
THREAD_IN_SLOT = (5.0, 8.2)  # past the 2 mm lip and into the nut, short of the 8.4 mm slot floor


def fixing_geometry(design: DesignGraph) -> list[str]:
    """Screws must grip the nut without bottoming, and holes must not tear out of the sheet."""
    out: list[str] = []
    for f in design.fixings:
        stick = f.screw_length_mm - f.stack_mm
        if not THREAD_IN_SLOT[0] <= stick <= THREAD_IN_SLOT[1]:
            out.append(f"{f.id}: screw reaches {stick:.1f} mm into the slot")
    for p in design.panels:
        su, sv = sorted((p.size_mm[i] for i in range(3) if i != "xyz".index(p.normal_axis)), reverse=True)
        for u, v, _ in panel_holes(p, design.fixings):
            e = min(u, su - u, v, sv - v)
            if e < MIN_HOLE_EDGE:
                out.append(f"{p.id}: hole ({u}, {v}) only {e:.1f} mm from the edge")
    return out


def machine_conflicts(design: DesignGraph) -> list[str]:
    m = design.machine
    if m is None:
        return ["machine placement not defined"]
    x0, y0 = m.origin_xy_mm
    env = (
        np.array((x0 - m.overhang_left_mm, y0 - m.overhang_front_mm, m.table_z_mm)),
        np.array((x0 + m.footprint_mm[0] + m.overhang_right_mm, y0 + m.footprint_mm[1] + m.overhang_rear_mm, m.top_z_mm)),
    )
    out: list[str] = []
    for p in design.visual_parts:
        if p.category == "reference":
            continue
        for b in part_boxes(p, {}):
            if float(_overlap(env, b).min()) > 0.0:
                out.append(p.id)
    return out


def _touches(points_part: VisualPart, conn: ConnectorSpec) -> bool:
    """The bracket's seat plane must lie on a face of the bar, with a bolt hole over it."""
    c, s = np.array(points_part.center_mm), np.array(points_part.size_mm)
    lo, hi = c - s / 2, c + s / 2
    heel = np.array(conn.heel_mm)
    if conn.catalog_id == "CJP3030L":
        n = "xyz".index(conn.plane_normal_axis)
        if min(abs(heel[n] - lo[n]), abs(heel[n] - hi[n])) > TOL:
            return False
        holes = [heel] + [heel + r * np.array(d) for d in conn.leg_dirs for r in (30.0, 60.0)]
        return sum(all(lo[k] - TOL <= h[k] <= hi[k] + TOL for k in range(3) if k != n) for h in holes) >= 2
    for i in (0, 1):
        leg, face = np.array(conn.leg_dirs[i]), np.array(conn.leg_dirs[1 - i])
        k = int(np.argmax(np.abs(face)))
        plane = hi[k] if face[k] > 0 else lo[k]
        if abs(heel[k] - plane) > TOL:
            continue
        # The lugs only drop in if the bracket is centred on a slot of this bar.
        w = "xyz".index(conn.plane_normal_axis)
        run = int(np.argmax(s))
        lateral = [a for a in range(3) if a not in (k, run)][0]
        if run == w:
            return False
        pos = heel[lateral] - lo[lateral]
        if lateral == w and not any(abs(pos - v) <= 0.5 for v in (15.0, 45.0)):
            continue
        bolts = [heel + r * leg for r in CBR_BOLT_RANGE]
        if any(all(lo[a] - TOL <= b[a] <= hi[a] + TOL for a in range(3) if a != k) for b in bolts):
            return True
    return False


def _on_slot(part: VisualPart, pt: tuple[float, float, float]) -> bool:
    """Point sits within the bar's plan and on one of its 15/45 mm slot lines."""
    c, s = part.center_mm, part.size_mm
    ax = int(np.argmax(s))
    rel = [pt[k] - (c[k] - s[k] / 2) for k in range(3)]
    if not -TOL <= rel[ax] <= s[ax] + TOL:
        return False
    hits = 0
    for k in range(3):
        if k == ax:
            continue
        # The fixing direction may stop on the panel's far face, one panel thickness off.
        if min(abs(rel[k]), abs(rel[k] - s[k])) <= 13.0 and not any(abs(rel[k] - v) <= 1.0 for v in (15.0, 45.0)):
            continue
        if any(abs(rel[k] - v) <= 1.0 for v in (15.0, 45.0)) and rel[k] < s[k]:
            hits += 1
    return hits >= 1


def audit(design: DesignGraph) -> GeometryAudit:
    conns = {c.id: c for c in design.connectors}
    by_id = {p.id: p for p in design.visual_parts}
    phys = [p for p in design.visual_parts if p.category != "reference"]
    boxes = {p.id: part_boxes(p, conns) for p in phys}
    static: list[str] = []
    for i, a in enumerate(phys):
        for b in phys[i + 1:]:
            for ba in boxes[a.id]:
                for bb in boxes[b.id]:
                    o = _overlap(ba, bb)
                    if float(o.min()) > TOL and not _excused(a, b, o):
                        static.append(f"{a.id} <-> {b.id} ({o[0]:.1f}x{o[1]:.1f}x{o[2]:.1f} mm)")
                        break
                else:
                    continue
                break

    unseated = [
        f"{c.id} does not seat on {pid}" for c in design.connectors for pid in c.joins_part_ids
        if pid not in by_id or not _touches(by_id[pid], c)
    ]
    unseated += [f"{j.id} has no connector" for j in design.joints if not j.connector_ids]

    unfixed: list[str] = []
    fixed_parts = {f.clamps_part_id for f in design.fixings}
    for p in design.panels:
        if p.id.endswith("-glazing"):
            if not any(g.panel_id == p.id and g.nominal_bite_mm > 0 for g in design.glazing):
                unfixed.append(f"{p.id}: no slot engagement")
        elif p.id not in fixed_parts:
            unfixed.append(f"{p.id}: no fixings")
    for d in design.doors:
        if d.mechanism == "swing" and f"{d.id}-hinges" not in fixed_parts:
            unfixed.append(f"{d.id}: hinges have no screws")
    unsupported = [
        f"{f.id} @ {pt}" for f in design.fixings for pt in f.points_mm
        if not any(pid in by_id and _on_slot(by_id[pid], pt) for pid in f.into_part_ids)
    ]
    return GeometryAudit(static, swept_collisions(design, conns), machine_conflicts(design), unseated, unfixed + fixing_geometry(design), unsupported)
