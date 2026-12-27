"""Verify connector seating and hinge/door fit with supplier STEP solids in OpenCascade.

Independent of the box audit in `geometry_checks.py`: real bracket and plate
solids are placed exactly as the viewer places them, against real T-slot
sections, then measured for contact and interpenetration.

    cd v4 && uv run --extra cad python scripts/verify_exact_cad.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cadquery as cq
import numpy as np
from enclosure_v4.compiler import compile_variant
from enclosure_v4.schema import ConnectorSpec, DesignGraph, VisualPart
from enclosure_v4.variants import get_preset_by_id
from OCP.BRepExtrema import BRepExtrema_DistShapeShape

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "v3/backend/enclosure/assets"
MAX_GAP = 0.05  # mm
MAX_BITE = 2.0  # mm^3, numerical noise on coplanar faces
NUDGE = 0.1  # mm: pushing a seated bracket this far into a bar must bite across its face
MIN_SEAT = 80.0  # mm^2 of real face contact


def seat_area(body: cq.Shape, bar: cq.Shape, conn: ConnectorSpec) -> float:
    if conn.catalog_id == "CJP3030L":
        n = "xyz".index(conn.plane_normal_axis)
        dirs = [[s if k == n else 0 for k in range(3)] for s in (-1, 1)]
    else:
        dirs = [[-v for v in d] for d in conn.leg_dirs]
    return max(
        sum(abs(s.Volume()) for s in body.translate(cq.Vector(*[NUDGE * v for v in d])).intersect(bar).Solids()) / NUDGE
        for d in dirs
    )


def load(path: Path) -> cq.Shape:
    return cq.importers.importStep(str(path)).val()


def centred(shape: cq.Shape, pre: tuple[float, float, float]) -> cq.Shape:
    for axis, deg in zip(((1, 0, 0), (0, 1, 0), (0, 0, 1)), pre, strict=True):
        if deg:
            shape = shape.rotate(cq.Vector(0, 0, 0), cq.Vector(*axis), deg)
    return shape.translate(shape.BoundingBox().center * -1)


def placed(shape: cq.Shape, part: VisualPart) -> cq.Shape:
    for axis, deg in zip(((1, 0, 0), (0, 1, 0), (0, 0, 1)), part.rotation_deg, strict=True):
        if deg:
            shape = shape.rotate(cq.Vector(0, 0, 0), cq.Vector(*axis), deg)
    return shape.translate(cq.Vector(*part.center_mm))


def profile(part: VisualPart, near: np.ndarray, sections: dict[str, cq.Shape]) -> cq.Shape:
    """A 100 mm length of the real section, positioned on the bar as close to `near` as it fits."""
    size = np.array(part.size_mm)
    ax = int(np.argmax(size))
    sec = sections[part.catalog_id or ""]  # X along the bar, narrow Y, tall Z
    ey, ez = [k for k in range(3) if k != ax]
    if ax == 0:
        rot = (0, 0, 0) if size[2] >= size[1] else (90, 0, 0)
    elif ax == 1:
        rot = (0, 0, 90) if size[2] >= size[0] else (90, 0, 90)
    else:
        rot = (0, -90, 0) if size[0] >= size[1] else (0, -90, 90)
    for axis, deg in zip(((1, 0, 0), (0, 1, 0), (0, 0, 1)), rot, strict=True):
        if deg:
            sec = sec.rotate(cq.Vector(0, 0, 0), cq.Vector(*axis), deg)
    c = np.array(part.center_mm)
    half = size[ax] / 2 - 50.0
    c[ax] = float(np.clip(near[ax], c[ax] - half, c[ax] + half))
    bb = sec.BoundingBox()
    got = np.array((bb.xlen, bb.ylen, bb.zlen))
    assert abs(got[ey] - size[ey]) < 0.05 and abs(got[ez] - size[ez]) < 0.05, (part.id, got, size)
    return sec.translate(cq.Vector(*c))


def verify(design: DesignGraph) -> dict[str, object]:
    cbr = centred(load(ASSETS / "CBR3030.step"), (-90, 0, 0))
    cjp = centred(load(ROOT / "v4/assets/step/CJP3030L.stp"), (0, 0, 180))
    s30 = centred(load(ASSETS / "AST03003004.step"), (90, 90, 0))
    s60 = centred(load(ASSETS / "AST03006006.step"), (90, 90, 0))
    # No supplier STEP exists for the 60x60 beam: two real 30x60 sections side by side
    # reproduce its outer faces and slot lines, not its core.
    beam = cq.Compound.makeCompound([s60.translate(cq.Vector(0, -15, 0)), s60.translate(cq.Vector(0, 15, 0))])
    sections = {"AST03003004": s30, "AST03006006": s60, "AST06006008": beam}
    by_id = {p.id: p for p in design.visual_parts}
    rows, failures = [], []
    for c in design.connectors:
        body = placed(cbr if c.catalog_id == "CBR3030" else cjp, by_id[c.visual_part_id])
        for pid in c.joins_part_ids:
            bar = profile(by_id[pid], np.array(c.heel_mm), sections)
            gap = BRepExtrema_DistShapeShape(body.wrapped, bar.wrapped).Value()
            bite = sum(abs(s.Volume()) for s in body.intersect(bar).Solids())
            seat = seat_area(body, bar, c)
            ok = gap <= MAX_GAP and bite <= MAX_BITE and seat >= MIN_SEAT
            rows.append({"connector": c.id, "bar": pid, "gap_mm": round(gap, 4), "bite_mm3": round(bite, 2), "seat_mm2": round(seat), "ok": ok})
            if not ok:
                failures.append(rows[-1])
    return {"revision": design.revision, "pairs": len(rows), "failures": failures, "max_gap_mm": max(r["gap_mm"] for r in rows),
            "max_bite_mm3": max(r["bite_mm3"] for r in rows), "min_seat_mm2": min(r["seat_mm2"] for r in rows)}


if __name__ == "__main__":
    report = verify(compile_variant(get_preset_by_id("hybrid-3060-sliding")))
    print(json.dumps(report, indent=1))
    sys.exit(1 if report["failures"] else 0)
