"""Order-grade hardware detailing for the 3060 sliding-door design.

The concept compiler lays parts out for comparison. This module replaces its
connectors, doors, tracks, roof retention and electrical mounts with geometry
that has to work as real parts: every bracket is seated from its measured STEP
datum, every pane has slot engagement, every panel has a fixing schedule, and
every door has something to close against.

Measured supplier geometry used here (see `docs/ORDER_EVIDENCE.md`):

- CBR3030: 26 mm wide, 29.12 mm bounding legs whose 2.12 mm locating lugs sit
  *inside* the slots, so the seat is 2.12 mm in from the bounding box. Its
  slotted hole accepts a bolt 9.25-17.75 mm from the heel.
- CJP3030L: 88 x 88 x 2 mm L-plate, 26 mm legs, holes on a 30 mm pitch starting
  13 mm from the corner.
- AST0300xx slot 8: 8.3 mm mouth, 8.4 mm deep at the centre.
- GN 237-ZD-60-60: 36 mm hole pitch, countersunk for M8, 15 mm tall.
- Mantion MA40B: 26.4 x 32.1 mm track, 21-24 mm track-to-door gap, 40 kg/door,
  rollers 0.2 x door width from each edge.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np

from .catalog import JOINTS, PANELS, PROFILES
from .schema import (
    ConnectorSpec,
    DoorMechanism,
    EnclosureDimensions,
    FixingGroup,
    GlazingRetention,
    JointConnection,
    MachinePlacement,
    PanelElement,
    RangeValue,
    SlidingTrackSpec,
    VisualPart,
)

Vec = tuple[float, float, float]
IVec = tuple[int, int, int]

P = 30.0  # profile module
CBR_WIDTH = 26.0
CBR_BBOX = 29.12
CBR_LUG = 2.12
CBR_BOLT_RANGE = (9.25, 17.75)
CJP_SIZE = 88.0
CJP_T = 2.0
CJP_HOLE_EDGE = 13.0
SLOT_DEPTH = 8.4
WALL_T = 9.0
WALL_GAP = 0.5  # nominal paint/flatness gap already used by the compiler
WALL_OUT = WALL_GAP + WALL_T  # wall outer face, measured from the frame face

PANE_BITE = 6.0
PC_EXPANSION = 7.0e-5  # 1/K, solid polycarbonate, rounded up
PANE_DELTA_T = 30.0
PANE_CUT_TOL = 0.5
PANE_POSITION = 0.5  # with setting blocks

FRONT_GAP = 6.0
HINGE_Z = (130.0, 525.0, 920.0)
HINGE_PIN_OUT = 6.4  # GN 237-60: pin axis above its mounting face
HINGE_BOX = 60.0

TRACK_W, TRACK_H = 26.4, 32.1
TRACK_TOP_Z = 1085.0
TRACK_DOOR_GAP = 22.5
DOOR_WALL_GAP = 5.0
DOOR_BOTTOM_Z = -19.6
GUIDE_ENGAGE = 7.0
TABLE_ANCHOR_PAD = 4.0

# Shapeoko 5 Pro 4x4: published footprint, and overhangs quoted by the
# manufacturer's staff for the Pro. None are measured on this machine.
MACHINE_FOOTPRINT = (1524.0, 1499.0)
OVERHANG_FRONT = 124.0
OVERHANG_REAR = 13.0
OVERHANG_RIGHT = 64.0
OVERHANG_LEFT = 0.0


def _rotations() -> list[tuple[Vec, np.ndarray]]:
    out: list[tuple[Vec, np.ndarray]] = []
    for rx, ry, rz in itertools.product((0.0, 90.0, 180.0, -90.0), repeat=3):
        out.append(((rx, ry, rz), euler_matrix((rx, ry, rz))))
    return out


def euler_matrix(deg: Vec) -> np.ndarray:
    """Rotation applied Rx, then Ry, then Rz (same convention as the viewport)."""
    rx, ry, rz = (math.radians(d) for d in deg)
    cx, sx, cy, sy, cz, sz = (
        math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz),
    )
    mx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    my = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    mz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return mz @ my @ mx


_ROTS = _rotations()


def solve_rotation(leg_a: IVec, leg_b: IVec, dir1: IVec, dir2: IVec, normal: IVec | None = None) -> Vec:
    """90-degree Euler angles taking mesh legs a/b onto world directions 1/2 (either order)."""
    d1, d2 = np.array(dir1), np.array(dir2)
    for deg, m in _ROTS:
        va, vb = np.round(m @ np.array(leg_a)), np.round(m @ np.array(leg_b))
        ok = (np.array_equal(va, d1) and np.array_equal(vb, d2)) or (
            np.array_equal(va, d2) and np.array_equal(vb, d1)
        )
        if ok and (normal is None or np.array_equal(np.abs(np.round(m @ np.array((0, 0, 1)))), np.abs(np.array(normal)))):
            return deg
    raise ValueError(f"No 90-degree rotation maps bracket onto {dir1}/{dir2}")


@dataclass
class OrderDetail:
    parts: list[VisualPart] = field(default_factory=list)
    panels: list[PanelElement] = field(default_factory=list)
    doors: list[DoorMechanism] = field(default_factory=list)
    joints: list[JointConnection] = field(default_factory=list)
    connectors: list[ConnectorSpec] = field(default_factory=list)
    fixings: list[FixingGroup] = field(default_factory=list)
    glazing: list[GlazingRetention] = field(default_factory=list)
    tracks: list[SlidingTrackSpec] = field(default_factory=list)
    machine: MachinePlacement | None = None


# Concept parts this module replaces outright.
_DROP_PREFIXES = (
    "hw-top-corner-", "hw-bot-corner-", "hw-cjp-", "hw-post-", "hw-midpost-", "hw-roofbar-",
    "hw-table-anchor-", "roof-clamp-", "roof-bolt-", "roof-panel-", "front-left-", "front-right-",
    "left-rear-", "back-right-", "elec-stop-cradle", "elec-shapeoko-controller", "ref-",
)


def _box(lo: Vec, hi: Vec) -> tuple[Vec, Vec]:
    return (
        ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2),
        (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]),
    )


def panel_axes(p: PanelElement) -> tuple[int, int]:
    """World axes of the sheet's DXF u (long) and v (short) directions."""
    k = "xyz".index(p.normal_axis)
    a, b = [i for i in range(3) if i != k]
    return (a, b) if p.size_mm[a] >= p.size_mm[b] else (b, a)


def panel_local(p: PanelElement, world: Vec) -> tuple[float, float]:
    u, v = panel_axes(p)
    return world[u] - p.center_mm[u] + p.size_mm[u] / 2, world[v] - p.center_mm[v] + p.size_mm[v] / 2


def panel_holes(p: PanelElement, fixings: list[FixingGroup]) -> list[tuple[float, float, str]]:
    """Every screw that passes through this sheet, in its DXF coordinates."""
    k = "xyz".index(p.normal_axis)
    out: list[tuple[float, float, str]] = []
    for f in fixings:
        if f.fastener_catalog_id == "HINGE-BOLT-M8":
            continue
        for pt in f.points_mm:
            u, v = panel_local(p, pt)
            su, sv = sorted((p.size_mm[i] for i in range(3) if i != k), reverse=True)
            if abs(pt[k] - p.center_mm[k]) <= 12.0 and 0 < u < su and 0 < v < sv:
                out.append((round(u, 1), round(v, 1), f.fastener_catalog_id))
    return out


def _spaced(lo: float, hi: float, max_step: float) -> list[float]:
    n = max(1, math.ceil((hi - lo) / max_step - 1e-9))
    return [lo + (hi - lo) * i / n for i in range(n + 1)]


class _Builder:
    def __init__(self, dims: EnclosureDimensions, y_mid: float, x_mid: float, hinge_mass: float) -> None:
        self.W, self.D, self.H = dims.width_mm, dims.depth_mm, dims.height_mm
        self.dims = dims
        self.y_mid, self.x_mid = y_mid, x_mid
        self.z_hdr = self.H - P  # underside of the 60 mm tall top rails
        self.z_top = self.H + P
        self.hinge_mass = hinge_mass
        self.out = OrderDetail()

    # -- primitives ---------------------------------------------------------
    def part(
        self, pid: str, name: str, category: str, assembly: str, lo: Vec, hi: Vec, **kw: object
    ) -> None:
        c, s = _box(lo, hi)
        self.out.parts.append(
            VisualPart(id=pid, name=name, category=category, assembly=assembly,  # type: ignore[arg-type]
                       center_mm=c, size_mm=s, **kw)  # type: ignore[arg-type]
        )

    def panel(
        self, pid: str, name: str, cat: str, lo: Vec, hi: Vec, normal: str, assembly: str,
        color: str, explode: Vec, *, opacity: float = 0.92, motion: str = "static",
        category: str = "panel", nodes: list[str] | None = None,
        cutouts: list[dict[str, float]] | None = None,
    ) -> None:
        c, s = _box(lo, hi)
        spec = PANELS[cat]
        self.out.panels.append(
            PanelElement(id=pid, name=name, catalog_id=cat, center_mm=c, size_mm=s,
                         normal_axis=normal, thickness_mm=spec.thickness_mm, assembly=assembly,  # type: ignore[arg-type]
                         structural_shear=bool(nodes), corner_node_ids=nodes or [],
                         cutouts_mm=cutouts or [], color=color, opacity=opacity, motion_group=motion)
        )
        self.part(pid, name, category, assembly, lo, hi, color=color, opacity=opacity,
                  motion_group=motion, catalog_id=cat, provenance=spec.provenance, explode_dir=explode,
                  mass_kg=round(s[0] * s[1] * s[2] / 1e9 * spec.density_kg_per_m3, 2))

    def cbr(self, cid: str, heel: Vec, d1: IVec, d2: IVec, joins: tuple[str, str],
            assembly: str = "joinery", catalog: str = "CBR3030") -> None:
        n = tuple(int(v) for v in np.abs(np.cross(d1, d2)))
        off = CBR_BBOX / 2 - CBR_LUG
        c = tuple(heel[k] + off * (d1[k] + d2[k]) for k in range(3))
        size = tuple(CBR_WIDTH if n[k] else CBR_BBOX for k in range(3))
        self.out.parts.append(
            VisualPart(
                id=cid, name=f"CBR3030 bracket: {joins[0]} to {joins[1]}", category="hardware",
                assembly=assembly, center_mm=c, size_mm=size,  # type: ignore[arg-type]
                rotation_deg=solve_rotation((0, 1, 0), (0, 0, 1), d1, d2), color="#cbd5e1",
                catalog_id=catalog, step_mesh_id="CBR3030",
                step_source_file="v3/backend/enclosure/assets/CBR3030.step",
                mass_kg=JOINTS["CBR3030"].mass_kg, provenance="verified-spec",
                explode_dir=(35.0 * (d1[0] + d2[0]), 35.0 * (d1[1] + d2[1]), 35.0 * (d1[2] + d2[2])),
            )
        )
        if catalog == "CBR3030":
            self.out.connectors.append(
                ConnectorSpec(id=cid, catalog_id="CBR3030", visual_part_id=cid, joins_part_ids=joins,
                              plane_normal_axis="xyz"[n.index(1)], heel_mm=heel, leg_dirs=(d1, d2))  # type: ignore[arg-type]
            )

    def cjp(self, cid: str, hole: Vec, d1: IVec, d2: IVec, out_dir: IVec, joins: tuple[str, str],
            assembly: str = "joinery", motion: str = "static") -> None:
        """L-plate whose corner hole sits at `hole` on the face pointing along `out_dir`."""
        half = CJP_SIZE / 2 - CJP_HOLE_EDGE
        c = tuple(hole[k] + half * (d1[k] + d2[k]) + CJP_T / 2 * out_dir[k] for k in range(3))
        size = tuple(CJP_T if out_dir[k] else CJP_SIZE for k in range(3))
        self.out.parts.append(
            VisualPart(
                id=cid, name=f"CJP3030L plate: {joins[0]} to {joins[1]}", category="hardware",
                assembly=assembly, center_mm=c, size_mm=size,  # type: ignore[arg-type]
                rotation_deg=solve_rotation((1, 0, 0), (0, -1, 0), d1, d2), color="#eab308",
                catalog_id="CJP3030L", step_mesh_id="CJP3030L",
                step_source_file="v4/assets/step/CJP3030L.stp", mass_kg=0.095, motion_group=motion,
                provenance="verified-spec",
                explode_dir=(35.0 * out_dir[0], 35.0 * out_dir[1], 35.0 * out_dir[2]),
            )
        )
        self.out.connectors.append(
            ConnectorSpec(id=cid, catalog_id="CJP3030L", visual_part_id=cid, joins_part_ids=joins,
                          plane_normal_axis="xyz"[[abs(v) for v in out_dir].index(1)],  # type: ignore[arg-type]
                          heel_mm=hole, leg_dirs=(d1, d2))
        )

    def bar(self, pid: str, name: str, assembly: str, lo: Vec, hi: Vec, motion: str, explode: Vec) -> None:
        prof = PROFILES["AST03003004"]
        length = max(h - low for h, low in zip(hi, lo, strict=True))
        self.part(pid, name, "extrusion", assembly, lo, hi, color="#cbd5e1", motion_group=motion,
                  catalog_id="AST03003004", step_mesh_id="AST03003004",
                  step_source_file="v3/backend/enclosure/assets/AST03003004.step",
                  mass_kg=round(length / 1000 * prof.mass_kg_per_m, 2), provenance="verified-spec",
                  explode_dir=explode)

    # Screw length and clamped stack (washer + bracket + sheet + gap) per fastener type.
    SCREWS = {
        "PANEL-SCREW-M6-CSK": (16.0, WALL_OUT), "STOP-SCREW-M6X18-CSK": (18.0, WALL_T + 3.0),
        "ROOF-SCREW-M6X18": (18.0, WALL_T + 1.6), "HINGE-BOLT-M8": (16.0, 8.0),
        "TRACK-SCREW-M6X20": (20.0, WALL_OUT + 5.0),
    }

    def fix(self, gid: str, catalog: str, part: str, into: list[str], pts: list[Vec],
            spacing: float, note: str = "") -> None:
        self.out.fixings.append(
            FixingGroup(id=gid, fastener_catalog_id=catalog, clamps_part_id=part, into_part_ids=into,
                        points_mm=[(round(a, 1), round(b, 1), round(c, 1)) for a, b, c in pts],
                        max_spacing_mm=spacing, screw_length_mm=self.SCREWS[catalog][0], stack_mm=self.SCREWS[catalog][1], note=note)
        )

    # -- frame connectors ---------------------------------------------------
    def frame(self) -> None:
        W, D, zh = self.W, self.D, self.z_hdr
        for c, x, sx, front in (("fl", 0.0, 1, True), ("fr", W, -1, True), ("rl", 0.0, 1, False), ("rr", W, -1, False)):
            side = "left" if sx > 0 else "right"
            fb = "front" if front else "back"
            y, sy = (0.0, 1) if front else (D, -1)
            post = f"post-{c}"
            # Horizontal corner brackets use the slot the gusset plate leaves free.
            self.cbr(f"hw-bot-corner-{c}", (x, y, -45.0), (sx, 0, 0), (0, sy, 0), (f"rail-{fb}-bot", f"rail-{side}-bot"))
            self.cbr(f"hw-top-corner-{c}", (x, y, zh + 45.0), (sx, 0, 0), (0, sy, 0), (f"rail-{fb}-top", f"rail-{side}-top"))
            # Post to side rail: plate on the inner face plus a bracket in the corner.
            yh = y + sy * 15.0
            self.cjp(f"hw-cjp-{c}-b", (x, yh, -15.0), (0, sy, 0), (0, 0, 1), (sx, 0, 0), (post, f"rail-{side}-bot"))
            self.cjp(f"hw-cjp-{c}-t", (x, yh, zh + 15.0), (0, sy, 0), (0, 0, -1), (sx, 0, 0), (post, f"rail-{side}-top"))
            xc = x - sx * 15.0
            self.cbr(f"hw-post-{c}-b", (xc, y + sy * 30.0, 0.0), (0, sy, 0), (0, 0, 1), (post, f"rail-{side}-bot"))
            self.cbr(f"hw-post-{c}-t", (xc, y + sy * 30.0, zh), (0, sy, 0), (0, 0, -1), (post, f"rail-{side}-top"))
            # Post to front/back rail. The concept layout had nothing here.
            if front:
                self.cjp(f"hw-face-{c}-b", (xc, -P, -15.0), (sx, 0, 0), (0, 0, 1), (0, -1, 0), (post, "rail-front-bot"))
                self.cjp(f"hw-face-{c}-t", (xc, -P, zh + 15.0), (sx, 0, 0), (0, 0, -1), (0, -1, 0), (post, "rail-front-top"))
            else:
                self.cbr(f"hw-back-{c}-b", (x, D + 15.0, 0.0), (sx, 0, 0), (0, 0, 1), (post, "rail-back-bot"))
                self.cbr(f"hw-back-{c}-t", (x, D + 15.0, zh), (sx, 0, 0), (0, 0, -1), (post, "rail-back-top"))
        # Midposts: a bracket on each side of the post, top and bottom.
        for name, rail, x, y, axis in (
            ("left-mid", "left", -15.0, self.y_mid, 1), ("right-mid", "right", W + 15.0, self.y_mid, 1),
            ("back-mid", "back", self.x_mid, D + 15.0, 0),
        ):
            for sgn, tag in ((-1, "a"), (1, "b")):
                d: IVec = (0, sgn, 0) if axis == 1 else (sgn, 0, 0)
                hx, hy = (x, y + sgn * 30.0) if axis == 1 else (x + sgn * 30.0, y)
                self.cbr(f"hw-midpost-{name}-{tag}-b", (hx, hy, 0.0), d, (0, 0, 1), (f"post-{name}", f"rail-{rail}-bot"))
                self.cbr(f"hw-midpost-{name}-{tag}-t", (hx, hy, zh), d, (0, 0, -1), (f"post-{name}", f"rail-{rail}-top"))
        # Roof beam ends: both slots, both sides of the beam.
        for x, sx, side in ((0.0, 1, "left"), (W, -1, "right")):
            for sy, t1 in ((-1, "f"), (1, "r")):
                for dz, t2 in ((15.0, "lo"), (45.0, "hi")):
                    self.cbr(f"hw-roofbar-{side}-{t1}-{t2}", (x, self.y_mid + sy * 30.0, zh + dz),
                             (sx, 0, 0), (0, sy, 0), ("roof-bar-0", f"rail-{side}-top"))

    def anchors(self) -> None:
        W, D = self.W, self.D
        z = -60.0 - 4.1 + TABLE_ANCHOR_PAD
        for tag, heel, d in (
            ("front-l", (220.0, 0.0, z), (0, 1, 0)), ("front-r", (W - 220.0, 0.0, z), (0, 1, 0)),
            ("back-l", (220.0, D, z), (0, -1, 0)), ("back-r", (W - 220.0, D, z), (0, -1, 0)),
            ("left-f", (0.0, 220.0, z), (1, 0, 0)), ("left-r", (0.0, D - 220.0, z), (1, 0, 0)),
            ("right-f", (W, 220.0, z), (-1, 0, 0)), ("right-r", (W, D - 220.0, z), (-1, 0, 0)),
            # Mid-span: without these the rails bow inward under suction.
            ("front-m", (W / 2, 0.0, z), (0, 1, 0)), ("back-m", (self.x_mid, D, z), (0, -1, 0)),
            ("left-m", (0.0, self.y_mid, z), (1, 0, 0)), ("right-m", (W, self.y_mid, z), (-1, 0, 0)),
        ):
            self.cbr(f"hw-table-anchor-{tag}", heel, d, (0, 0, 1), ("table", f"rail-{tag.split('-')[0]}-bot"),
                     catalog="TABLE-ANCHOR-SET")
            if tag.endswith("-m"):
                x, y = heel[0] + 15 * d[0], heel[1] + 15 * d[1]
                hx, hy = (15.0, 30.0) if d[0] else (30.0, 15.0)
                self.part(f"hw-table-spreader-{tag}", f"Underside load-spreader plate ({tag}, 60x30x4)", "hardware", "joinery",
                          (x - hx, y - hy, -88.2), (x + hx, y + hy, -84.2), color="#64748b", catalog_id="TABLE-ANCHOR-MDF20-KIT",
                          step_mesh_id="MDF_SPREADER_PLATE", step_source_file="v4/assets/custom/cnc/mdf_spreader_plate_60x30x4.step",
                          rotation_deg=(0.0, 0.0, 90.0 if d[0] else 0.0), mass_kg=0.055, provenance="verified-spec", explode_dir=(0.0, 0.0, -110.0))

    # -- front doors --------------------------------------------------------
    def pane(self, side: str, name: str, cat: str, lo: Vec, hi: Vec, normal: str, motion: str, explode: Vec) -> None:
        """Pane covering daylight lo..hi grown into the slots by PANE_BITE."""
        t = PANELS[cat].thickness_mm
        k = "xyz".index(normal)
        lo2 = tuple(lo[i] + (P - t) / 2 if i == k else lo[i] - PANE_BITE for i in range(3))
        hi2 = tuple(hi[i] - (P - t) / 2 if i == k else hi[i] + PANE_BITE for i in range(3))
        self.panel(f"{side}-glazing", name, cat, lo2, hi2, normal, side, "#a5f3fc", explode,  # type: ignore[arg-type]
                   opacity=0.38, motion=motion, category="glazing")
        day = [hi[i] - lo[i] for i in range(3) if i != k]
        growth = PC_EXPANSION * PANE_DELTA_T * max(day)
        self.out.glazing.append(
            GlazingRetention(
                panel_id=f"{side}-glazing", daylight_mm=(round(day[0], 1), round(day[1], 1)),
                cut_mm=(round(day[0] + 2 * PANE_BITE, 1), round(day[1] + 2 * PANE_BITE, 1)),
                slot_depth_mm=SLOT_DEPTH, nominal_bite_mm=PANE_BITE, thermal_loss_mm=round(growth / 2, 2),
                cut_tolerance_loss_mm=PANE_CUT_TOL / 2, position_loss_mm=PANE_POSITION,
                edge_gap_mm=round(SLOT_DEPTH - PANE_BITE, 2),
                thermal_growth_need_mm=round(growth / 2 + PANE_CUT_TOL / 2 + PANE_POSITION, 2),
            )
        )

    def front(self) -> None:
        W = self.W
        leaf_w = (W - 3 * FRONT_GAP) / 2
        z0, z1 = FRONT_GAP, self.z_hdr - FRONT_GAP
        for side, x0, sgn, order in (("front-left", FRONT_GAP, -1, 2), ("front-right", W - FRONT_GAP - leaf_w, 1, 1)):
            mg, ex = f"{side}-a", (0.0, -220.0, 0.0)
            x1 = x0 + leaf_w
            left = side == "front-left"
            h_x0 = x0 if left else x1 - P
            m_x0 = x1 - P if left else x0
            self.pane(side, f"{side} glazing (5 mm polycarbonate, {PANE_BITE:.0f} mm slot bite)", "PC-5MM",
                      (x0 + P, -P, z0 + P), (x1 - P, 0.0, z1 - P), "y", mg, ex)
            self.bar(f"{side}-stile-hinge", f"{side} hinge stile", side, (h_x0, -P, z0), (h_x0 + P, 0.0, z1), mg, ex)
            self.bar(f"{side}-stile-meet", f"{side} meeting stile", side, (m_x0, -P, z0), (m_x0 + P, 0.0, z1), mg, ex)
            self.bar(f"{side}-rail-top", f"{side} top rail", side, (x0 + P, -P, z1 - P), (x1 - P, 0.0, z1), mg, ex)
            self.bar(f"{side}-rail-bot", f"{side} bottom rail", side, (x0 + P, -P, z0), (x1 - P, 0.0, z0 + P), mg, ex)
            for tag, hx, dx, stile in (("l", x0 + 15, 1, None), ("r", x1 - 15, -1, None)):
                st = f"{side}-stile-hinge" if (tag == "l") == left else f"{side}-stile-meet"
                self.cjp(f"{side}-plate-{tag}-b", (hx, -P, z0 + 15), (dx, 0, 0), (0, 0, 1), (0, -1, 0), (st, f"{side}-rail-bot"), side, mg)
                self.cjp(f"{side}-plate-{tag}-t", (hx, -P, z1 - 15), (dx, 0, 0), (0, 0, -1), (0, -1, 0), (st, f"{side}-rail-top"), side, mg)
            # 36 mm hole pitch lands on both slot centres because the gap is 6 mm.
            pin_x = x0 - FRONT_GAP / 2 if left else x1 + FRONT_GAP / 2
            pin_y = -P - HINGE_PIN_OUT
            for i, hz in enumerate(HINGE_Z):
                for leaf, mot, suf in (("frame", "static", "NEG" if left else "POS"), ("door", mg, "POS" if left else "NEG")):
                    self.part(f"{side}-hinge-{i}-{leaf}", f"GN 237-ZD-60-60-A-SW hinge ({side}, {leaf} leaf)", "hardware", side,
                              (pin_x - HINGE_BOX / 2, -P - 15.0, hz - HINGE_BOX / 2), (pin_x + HINGE_BOX / 2, -P, hz + HINGE_BOX / 2),
                              color="#94a3b8", motion_group=mot, catalog_id="HINGE-ZN-HEAVY", step_mesh_id=f"GN237_{suf}",
                              step_source_file="v4/assets/step/237-ZD-30-30-A-SW.step", mass_kg=0.08,
                              provenance="verified-spec", explode_dir=(0.0, -140.0, 0.0))
            sx_f, sx_d = (-15.0, x0 + 15) if left else (W + 15.0, x1 - 15)
            self.fix(f"fix-{side}-hinges", "HINGE-BOLT-M8", f"{side}-hinges", [f"post-{'fl' if left else 'fr'}", f"{side}-stile-hinge"],
                     [(x, -P, hz + dz) for hz in HINGE_Z for x in (sx_f, sx_d) for dz in (-18.0, 18.0)], 36.0,
                     "ISO 10642 M8x16 countersunk + slot-8 M8 nut")
            hx = m_x0 + 6
            zc = (z0 + z1) / 2
            self.part(f"{side}-handle", f"{side} U-handle", "hardware", side, (hx, -P - 36.0, zc - 57.5), (hx + 18, -P, zc + 57.5),
                      color="#0f172a", motion_group=mg, catalog_id="DOOR-HANDLE-M443", mass_kg=0.09, provenance="assumed", explode_dir=(0.0, -240.0, 0.0))
            # GN 4470 magnet on the header slot, strike on the door top-rail slot: both on plane y=0.
            cx = x1 - 85.0 if left else x0 + 85.0
            self.part(f"{side}-mag-catch", f"GN 4470-50-C2-L3 magnetic catch ({side})", "hardware", side,
                      (cx - 25, 0.0, self.z_hdr - 38.5), (cx + 25, 12.0, self.z_hdr + 30.0), color="#cbd5e1",
                      catalog_id="GN4470-CATCH", step_mesh_id="GN4470", rotation_deg=(180.0, 0.0, 180.0),
                      step_source_file="v3/backend/enclosure/assets/GN_4470-50-C2-L3-SR.step",
                      mass_kg=0.06, provenance="verified-spec", explode_dir=(0.0, 120.0, 0.0))
            prof = PROFILES["AST03003004"]
            pnl = self.out.panels[-1]
            glass = pnl.size_mm[0] * pnl.size_mm[1] * pnl.size_mm[2] / 1e9 * PANELS["PC-5MM"].density_kg_per_m3
            frame = 2 * (leaf_w + (z1 - z0) - 2 * P) / 1000 * prof.mass_kg_per_m
            self.out.doors.append(
                DoorMechanism(id=side, name=f"{side} door", side=side, mechanism="swing",  # type: ignore[arg-type]
                              hinge_pivot_mm=(pin_x, pin_y, zc), open_angle_deg=100.0, swing_sign=sgn,  # type: ignore[arg-type]
                              leaf_width_mm=leaf_w, leaf_height_mm=z1 - z0,
                              leaf_mass_kg=round(glass + frame + 4 * 0.095 + 3 * 0.08 + 0.25, 3),
                              hinge_count=3, hinge_catalog_id="HINGE-ZN-HEAVY", hinge_z_stations_mm=list(HINGE_Z),
                              opening_order=order, hardware_parts_count=12,
                              part_ids_primary=[p.id for p in self.out.parts if p.motion_group == mg])
            )
        # Positive stops. Without them the doors swing inward under suction.
        self.stops()

    def stops(self) -> None:
        W, t = self.W, WALL_T
        tape = 3.0
        zh = self.z_hdr
        lx = FRONT_GAP + (W - 3 * FRONT_GAP) / 2
        catch_l, catch_r = lx - 85 - 28, lx + FRONT_GAP + 85 + 28
        segs = [("top-l", 35.0, catch_l, zh - 30, zh + 29, "rail-front-top", zh + 15),
                ("top-r", catch_r, W - 35.0, zh - 30, zh + 29, "rail-front-top", zh + 15),
                ("bot", 35.0, W - 35.0, -29.0, 30.0, "rail-front-bot", -15.0)]
        for tag, x0, x1, z0, z1, rail, zs in segs:
            self.panel(f"front-stop-{tag}", f"Front door stop strip ({tag})", "PLY-9MM", (x0, tape, z0), (x1, tape + t, z1),
                       "y", "front-stops", "#d4b483", (0.0, 120.0, 0.0))
            self.fix(f"fix-front-stop-{tag}", "STOP-SCREW-M6X18-CSK", f"front-stop-{tag}", [rail],
                     [(x, tape, zs) for x in _spaced(x0 + 25, x1 - 25, 300.0)], 300.0, "3 mm EPDM tape behind and on the door side")
        # Meeting strip on the left leaf, which opens second.
        self.panel("front-stop-meeting", "Meeting strip on front-left leaf", "PLY-9MM",
                   (lx - P + 2, 0.0, 34.0), (lx + FRONT_GAP + 20, t, zh - 43.0), "y", "front-left", "#d4b483",
                   (0.0, 120.0, 0.0), motion="front-left-a")
        self.fix("fix-front-stop-meeting", "PANEL-SCREW-M6-CSK", "front-stop-meeting", ["front-left-stile-meet"],
                 [(lx - 15, 0.0, z) for z in _spaced(80.0, zh - 90.0, 300.0)], 300.0)

    # -- sliding doors ------------------------------------------------------
    def slider(self, side: str) -> None:
        """Build in (s, n) where s runs along the wall and n points outward, then map to world."""
        left = side == "left-rear"
        zh = self.z_hdr
        if left:
            open0, open1, park_limit = self.y_mid + 30, self.D - 30, -P
            leaf0, leaf1 = open0 - 44.5, open1 + 16
            span0, span1 = -P, 1770.0 if self.D >= 1740 else self.D + 20
            stock, cut = 1900.0, 0.0

            def box(s0: float, s1: float, n0: float, n1: float, z0: float, z1: float) -> tuple[Vec, Vec]:
                return (-P - n1, s0, z0), (-P - n0, s1, z1)
        else:
            open0, open1, park_limit = self.x_mid + 30, self.W, -P
            leaf0, leaf1 = open0 - 44.5, open1 + 16
            span0, span1 = 60.0, 1700.0
            stock, cut = 1650.0, 0.0

            def box(s0: float, s1: float, n0: float, n1: float, z0: float, z1: float) -> tuple[Vec, Vec]:
                return (s0, self.D + P + n0, z0), (s1, self.D + P + n1, z1)

        cut = span1 - span0
        ex = (-260.0, 0.0, 0.0) if left else (0.0, 260.0, 0.0)
        nrm = "x" if left else "y"
        mg = f"{side}-a"
        # 1. Trim strips continue the wall plane around the opening, so the door seals on one face.
        mid0 = (self.y_mid if left else self.x_mid) + 1.0
        end = self.D + P if left else self.W + P
        top_z0 = TRACK_TOP_Z - TRACK_H - TRACK_DOOR_GAP - 20.4
        rail = "left" if left else "back"
        mid_post = f"post-{rail}-mid"
        far_post = "post-rl" if left else "post-rr"
        for tag, s0, s1, z0, z1, into in (
            ("head", mid0, end, top_z0, self.z_top - 1, f"rail-{rail}-top"),
            ("sill", mid0, end, -59.0, -1.0, f"rail-{rail}-bot"),
            ("mid", mid0, open0 - 1, -0.5, top_z0 - 0.5, mid_post),
            ("far", open1 + 1, end, -0.5, top_z0 - 0.5, far_post),
        ):
            lo, hi = box(s0, s1, WALL_GAP, WALL_OUT, z0, z1)
            self.panel(f"trim-{side}-{tag}", f"{side} opening trim ({tag})", "PLY-9MM", lo, hi, nrm, "walls", "#d4b483", ex)
            if tag in ("head", "sill"):
                z_s = zh + 15 if tag == "head" else -15.0
                pts = [box(s, s, 0, 0, z_s, z_s)[0] for s in _spaced(s0 + 20, min(s1 - 20, self.D - 20) if left else s1 - 20, 300.0)]
            else:
                s_s = (self.y_mid + 15 if left else self.x_mid + 15) if tag == "mid" else (self.D + 15 if left else self.W + 15)
                pts = [box(s_s, s_s, 0, 0, z, z)[0] for z in _spaced(60.0, top_z0 - 60, 300.0)]
            self.fix(f"fix-trim-{side}-{tag}", "PANEL-SCREW-M6-CSK", f"trim-{side}-{tag}", [into], pts, 300.0,
                     "flush countersunk: the door runs 5 mm in front of this face")
        # 2. Door leaf.
        n0 = WALL_OUT + DOOR_WALL_GAP
        n1, nc = n0 + P, n0 + P / 2
        z0 = DOOR_BOTTOM_Z
        z1 = TRACK_TOP_Z - TRACK_H - TRACK_DOOR_GAP
        lw, lh = leaf1 - leaf0, z1 - z0
        lo, hi = box(leaf0 + P, leaf1 - P, n0, n1, z0 + P, z1 - P)
        self.pane(side, f"{side} sliding glazing (4 mm polycarbonate, {PANE_BITE:.0f} mm slot bite)", "PC-4MM", lo, hi, nrm, mg, ex)
        for tag, s0, s1, a, b in (
            ("stile-1", leaf0, leaf0 + P, z0, z1), ("stile-2", leaf1 - P, leaf1, z0, z1),
            ("rail-top", leaf0 + P, leaf1 - P, z1 - P, z1), ("rail-bot", leaf0 + P, leaf1 - P, z0, z0 + P),
        ):
            lo, hi = box(s0, s1, n0, n1, a, b)
            self.bar(f"{side}-slide-{tag}", f"{side} sliding door {tag}", side, lo, hi, mg, ex)
        outd: IVec = (-1, 0, 0) if left else (0, 1, 0)
        for tag, s, ds, st in (("1", leaf0 + 15, 1, "stile-1"), ("2", leaf1 - 15, -1, "stile-2")):
            d: IVec = (0, ds, 0) if left else (ds, 0, 0)
            for v, z, dz, r in (("b", z0 + 15, 1, "rail-bot"), ("t", z1 - 15, -1, "rail-top")):
                self.cjp(f"{side}-plate-{tag}-{v}", box(s, s, n1, n1, z, z)[0], d, (0, 0, dz), outd,
                         (f"{side}-slide-{st}", f"{side}-slide-{r}"), side, mg)
        hz = 450.0
        lo, hi = box(leaf0 + 6, leaf0 + 24, n1, n1 + 32, hz - 60, hz + 60)
        self.part(f"{side}-slide-handle", f"{side} pull handle", "hardware", side, lo, hi, color="#0f172a",
                  motion_group=mg, catalog_id="DOOR-HANDLE-M443", mass_kg=0.08, provenance="datasheet-estimate", explode_dir=ex)
        # 3. Track, wall brackets, rollers, floor guide.
        lo, hi = box(span0, span1, nc - TRACK_W / 2, nc + TRACK_W / 2, TRACK_TOP_Z - TRACK_H, TRACK_TOP_Z)
        track_cat = "SLIDING-TRACK-MA40B-190" if left else "SLIDING-TRACK-MA40B-165"
        self.part(f"{side}-track", f"{side} Mantion MA40B track, {cut:.0f} mm", "hardware", side, lo, hi,
                  color="#0ea5e9", catalog_id=track_cat, mass_kg=round(cut / 1000 * 0.62, 2),
                  provenance="verified-spec", explode_dir=ex)
        n_fix = max(2, math.ceil((cut - 210) / 440.0) + 1)
        f_pts: list[Vec] = []
        for i in range(n_fix):
            s = span0 + 120 + (cut - 210) * i / (n_fix - 1)  # offset keeps holes off the sheet joint
            lo, hi = box(s - 11, s + 11, WALL_OUT + 0.1, nc + 6, TRACK_TOP_Z + 0.1, TRACK_TOP_Z + 17)
            self.part(f"{side}-track-bracket-{i}", f"Mantion 2528 wall bracket + 3 mm packer ({side})", "hardware", side,
                      lo, hi, color="#94a3b8", catalog_id="TRACK-BRACKET-2528", mass_kg=0.03,
                      provenance="datasheet-estimate", explode_dir=ex)
            f_pts.append(box(s, s, 0, 0, zh + 45, zh + 45)[0])
        self.fix(f"fix-{side}-track", "TRACK-SCREW-M6X20", f"{side}-track", [f"rail-{rail}-top"], f_pts,
                 (cut - 210) / (n_fix - 1), "through trim/wall into the upper header slot")
        r_off = 0.2 * lw
        for i, s in enumerate((leaf0 + r_off, leaf1 - r_off)):
            lo, hi = box(s - 30, s + 30, nc - 12, nc + 12, z1 + 0.1, TRACK_TOP_Z - TRACK_H - 0.1)
            self.part(f"{side}-roller-{i}", f"MA40B roller stem + plate 10036 ({side})", "hardware", side, lo, hi,
                      color="#f59e0b", motion_group=mg, catalog_id=track_cat, mass_kg=0.12,
                      provenance="verified-spec", explode_dir=ex)
        g_s = (self.y_mid if left else self.x_mid) + 7.0
        shelf = z0 + GUIDE_ENGAGE - 21.0
        lo, hi = box(g_s - 20, g_s + 40, WALL_OUT + 0.1, WALL_OUT + 3.1, -58.0, shelf - 3)
        self.part(f"{side}-guide-angle", f"{side} floor-guide angle 40x40x3", "hardware", side, lo, hi,
                  color="#94a3b8", catalog_id="GUIDE-ANGLE-40", mass_kg=0.05, provenance="assumed", explode_dir=ex)
        lo, hi = box(g_s - 20, g_s + 40, WALL_OUT + 0.1, WALL_OUT + 40, shelf - 3, shelf)
        self.part(f"{side}-guide-shelf", f"{side} guide shelf with Mantion 1103 guide", "hardware", side, lo, hi,
                  color="#94a3b8", catalog_id="GUIDE-ANGLE-40", mass_kg=0.05, provenance="assumed", explode_dir=ex)
        self.fix(f"fix-{side}-guide", "TRACK-SCREW-M6X20", f"{side}-guide-angle", [f"rail-{rail}-bot"],
                 [box(g_s + 5, 0, 0, 0, -45.0, -45.0)[0], box(g_s + 30, 0, 0, 0, -45.0, -45.0)[0]], 25.0,
                 "add a 2 mm washer: the angle is thinner than the track bracket and packer")
        need = open1 + 16 - open0
        travel = min(need, leaf0 - park_limit - 2)
        pnl = self.out.panels[-1]
        mass = (2 * (lw + lh - 2 * P) / 1000 * PROFILES["AST03003004"].mass_kg_per_m
                + pnl.size_mm[0] * pnl.size_mm[1] * pnl.size_mm[2] / 1e9 * PANELS["PC-4MM"].density_kg_per_m3
                + 4 * 0.095 + 2 * 0.12 + 0.08)
        lo, hi = box(leaf0, leaf1, n0, n1, z0, z1)
        piv = _box(lo, hi)[0]
        self.out.doors.append(
            DoorMechanism(id=side, name=f"{side} sliding door", side=side, mechanism="sliding-exterior",  # type: ignore[arg-type]
                          hinge_pivot_mm=piv, open_angle_deg=100.0, swing_sign=1, leaf_width_mm=lw, leaf_height_mm=lh,
                          leaf_mass_kg=round(mass, 3), hinge_count=0, hinge_catalog_id="HINGE-ZN-HEAVY",
                          part_ids_primary=[p.id for p in self.out.parts if p.motion_group == mg], hardware_parts_count=16)
        )
        self.out.tracks.append(
            SlidingTrackSpec(door_id=side, product_code=f"MA40B-{stock / 10:.0f}", rated_door_kg=40.0, stock_length_mm=stock,
                             cut_length_mm=round(cut, 1), fixing_spacing_mm=round((cut - 210) / (n_fix - 1), 1),
                             roller_spacing_mm=round(lw - 2 * r_off, 1), travel_mm=round(travel, 1), required_travel_mm=round(need, 1),
                             wall_to_track_centre_mm=round(nc - WALL_OUT, 1), door_to_wall_gap_mm=DOOR_WALL_GAP,
                             top_overlap_mm=round(z1 - top_z0, 1), bottom_overlap_mm=round(-1.0 - z0, 1),
                             side_overlap_mm=round(min(open0 - 1 - leaf0, leaf1 - open1 - 1), 1), guide_engagement_mm=GUIDE_ENGAGE,
                             handle_below_track_mm=round(TRACK_TOP_Z - TRACK_H - hz, 1), handle_out_of_plane_mm=round(P / 2 + 32, 1),
                             seal_length_m=round(2 * (lw + lh) / 1000, 2))
        )

    # -- roof, walls, electrical, machine -----------------------------------
    def roof(self) -> None:
        W, D = self.W, self.D
        z0, z1 = self.z_top, self.z_top + WALL_T
        inset = 15.0
        for i, (y0, y1, ya, yb, ends) in enumerate((
            (-P, self.y_mid - 1, -inset, self.y_mid - 15, ("rail-front-top", "roof-bar-0")),
            (self.y_mid + 1, D + P, self.y_mid + 15, D + inset, ("roof-bar-0", "rail-back-top")),
        )):
            pid = f"roof-panel-0-{i}"
            self.panel(pid, f"Roof panel {i + 1} of 2", "PLY-9MM", (-P, y0, z0), (W + P, y1, z1), "z", "roof", "#c29b61",
                       (0.0, 0.0, 260.0 + 30 * i), opacity=0.82, motion="roof-panels",
                       nodes=["N_FL_T", "N_FR_T", "N_RM_T", "N_LM_T"] if i == 0 else ["N_LM_T", "N_RM_T", "N_RR_T", "N_RL_T"])
            xs = _spaced(-inset, W + inset, 300.0)
            ys = _spaced(ya, yb, 300.0)
            pts = [(x, y, z1) for x in xs for y in (ya, yb)] + [(x, y, z1) for y in ys[1:-1] for x in (-inset, W + inset)]
            self.fix(f"fix-{pid}", "ROOF-SCREW-M6X18", pid, [*ends, "rail-left-top", "rail-right-top"], pts, 300.0)
            for k, (x, y, z) in enumerate(pts):
                self.part(f"roof-bolt-{i}-{k}", "Roof M6x18 screw + wide washer", "hardware", "roof", (x - 11, y - 11, z + 0.1), (x + 11, y + 11, z + 7.6),
                          shape="cylinder", color="#e2e8f0", motion_group="roof-panels", catalog_id="ROOF-SCREW-M6X18",
                          mass_kg=0.018, provenance="datasheet-estimate", explode_dir=(0.0, 0.0, 320.0))

    def wall_fixings(self, panels: list[PanelElement]) -> None:
        W, D, zt, zb = self.W, self.D, self.z_hdr + 15.0, -15.0
        for pnl in panels:
            if not pnl.id.startswith("wall-"):
                continue
            k = 1 if pnl.normal_axis == "x" else 0
            a0, a1 = pnl.center_mm[k] - pnl.size_mm[k] / 2, pnl.center_mm[k] + pnl.size_mm[k] / 2
            mid = self.y_mid if k == 1 else self.x_mid
            low = a0 < 0
            s0, s1 = (-15.0, mid - 15.0) if low else (mid + 15.0, (D if k == 1 else W) + 15.0)
            assert a0 < s0 < s1 < a1, pnl.id
            side = {"wall-left-front": "left", "wall-right-front": "right", "wall-right-rear": "right", "wall-back-left": "back"}[pnl.id]
            posts = {"wall-left-front": ["post-fl", "post-left-mid"], "wall-right-front": ["post-fr", "post-right-mid"],
                     "wall-right-rear": ["post-right-mid", "post-rr"], "wall-back-left": ["post-rl", "post-back-mid"]}[pnl.id]
            face = {"left": -P, "right": W + P, "back": D + P}[side]
            # Side rails stop at the front/back rails, so their screws start inside the corner.
            r0 = 20.0 if k == 1 and low else s0
            r1 = self.D - 20.0 if k == 1 and not low else s1
            sz = [(s, z) for s in _spaced(r0, r1, 300.0) for z in (zb, zt)] + [(s, z) for z in _spaced(45.0, self.z_hdr - 45.0, 300.0) for s in (s0, s1)]
            pts: list[Vec] = [(face, s, z) if k == 1 else (s, face, z) for s, z in sz]
            self.fix(f"fix-{pnl.id}", "PANEL-SCREW-M6-CSK", pnl.id, [f"rail-{side}-bot", f"rail-{side}-top", *posts], pts, 300.0)

    def relief(self, panels: list[PanelElement]) -> list[PanelElement]:
        """Unfiltered 60 mm hole: caps enclosure suction even when the inlet filter is blocked."""
        d, y, z = 60.0, 430.0, 900.0
        self.part("airflow-relief-mesh", "Pressure-relief hole mesh (60 mm, never filter or cover)", "hardware", "walls",
                  (self.W + P + WALL_OUT + 0.1, y - 36, z - 36), (self.W + P + WALL_OUT + 1.6, y + 36, z + 36), color="#94a3b8",
                  catalog_id="RELIEF-MESH-60", mass_kg=0.02, provenance="assumed", explode_dir=(260.0, 0.0, 0.0))
        out = []
        for p in panels:
            if p.id == "wall-right-front":
                cu, cv = panel_local(p, (0.0, y, z))
                p = p.model_copy(update={"cutouts_mm": [*p.cutouts_mm, {"kind": 1.0, "cx": round(cu, 1), "cy": round(cv, 1), "d": d}]})
            out.append(p)
        return out

    def electrical(self) -> None:
        # Outside the dust, on the roof, clear of the hose elbow and the sliding door.
        z = self.z_top + WALL_T
        self.part("elec-shapeoko-controller", "Shapeoko 5 Pro controller (337x171x89 mm) on the roof, outside the dust", "electrical",
                  "rear-electrical", (60.0, self.D - 200.0, z + 0.5), (397.0, self.D - 29.0, z + 89.5), color="#334155",
                  catalog_id="REAR-ELECTRICAL-KIT", mass_kg=2.4, provenance="datasheet-estimate", explode_dir=(0.0, 160.0, 220.0))
        self.part("elec-stop-cradle", "E-STOP pendant cradle, outside, front-left corner", "printed", "rear-electrical",
                  (-80.0, -160.0, 300.0), (-32.0, -32.0, 454.0), color="#ef4444", rotation_deg=(0.0, 0.0, 90.0),
                  catalog_id="REAR-ELECTRICAL-KIT", step_mesh_id="ESTOP_CRADLE",
                  step_source_file="v4/assets/custom/printed/estop_pendant_cradle.step", mass_kg=0.28,
                  provenance="assumed", explode_dir=(-200.0, -120.0, 0.0))

    def place_machine(self) -> None:
        table = -64.1
        top = table + self.dims.machine_obstacle_height_mm
        fx, fy = MACHINE_FOOTPRINT
        x0 = 45.0
        spare_y = self.D - (OVERHANG_FRONT + fy + OVERHANG_REAR)
        y0 = OVERHANG_FRONT + min(50.0, max(0.0, spare_y / 2))
        # The filter cassette stands 25 mm in from the right wall.
        right_limit = self.W - 25.0
        self.out.machine = MachinePlacement(
            footprint_mm=MACHINE_FOOTPRINT, origin_xy_mm=(x0, round(y0, 1)), overhang_front_mm=OVERHANG_FRONT,
            overhang_rear_mm=OVERHANG_REAR, overhang_left_mm=OVERHANG_LEFT, overhang_right_mm=OVERHANG_RIGHT,
            table_z_mm=table, top_z_mm=round(top, 1), clearance_front_mm=round(y0 - OVERHANG_FRONT - 12.0, 1),
            clearance_rear_mm=round(self.D - y0 - fy - OVERHANG_REAR, 1), clearance_left_mm=round(x0 - OVERHANG_LEFT, 1),
            clearance_right_mm=round(right_limit - x0 - fx - OVERHANG_RIGHT, 1),
        )
        self.part("ref-shapeoko-machine", "Shapeoko 5 Pro 4x4 footprint (published)", "reference", "references",
                  (x0, y0, table), (x0 + fx, y0 + fy, top), color="#475569", opacity=0.18, motion_group="reference", provenance="datasheet-estimate")
        self.part("ref-shapeoko-travel", "Shapeoko 5 Pro full-travel envelope (unmeasured)", "reference", "references",
                  (x0 - OVERHANG_LEFT, y0 - OVERHANG_FRONT, table), (x0 + fx + OVERHANG_RIGHT, y0 + fy + OVERHANG_REAR, top),
                  color="#f97316", opacity=0.08, motion_group="reference", provenance="assumed")


def _scale(r: RangeValue, f: float) -> RangeValue:
    return r.model_copy(update={"min": r.min * f, "nominal": r.nominal * f, "max": r.max * f})


# A single-plane bracket is far softer out of its plane than in it.
OUT_OF_PLANE = 0.15


def joints_from_connectors(
    joints: list[JointConnection], connectors: list[ConnectorSpec], node_xyz: dict[str, Vec], part_of_member: dict[str, str]
) -> tuple[list[JointConnection], list[ConnectorSpec]]:
    """Replace assumed joint hardware with the connectors that physically reach each member end."""
    by_conn: dict[str, list[str]] = {c.id: [] for c in connectors}
    out: list[JointConnection] = []
    for j in joints:
        part = part_of_member[j.member_ids[0]]
        node = node_xyz[j.node_id]
        hits = [c for c in connectors if part in c.joins_part_ids and math.dist(c.heel_mm, node) < 110.0]
        for c in hits:
            by_conn[c.id].append(j.id)
        k = RangeValue(min=0.0, nominal=0.0, max=0.0)
        m, v = k, k
        axis = [0.0, 0.0, 0.0]
        for c in hits:
            spec = JOINTS[c.catalog_id]
            rot, mom, shr = spec.rotational_stiffness_nmm_per_rad, spec.max_moment_nmm, spec.max_shear_n
            k = RangeValue(min=k.min + rot.min, nominal=k.nominal + rot.nominal, max=k.max + rot.max, unit=rot.unit, note="sum of seated connectors")
            m = RangeValue(min=m.min + mom.min, nominal=m.nominal + mom.nominal, max=m.max + mom.max, unit=mom.unit)
            v = RangeValue(min=v.min + shr.min, nominal=v.nominal + shr.nominal, max=v.max + shr.max, unit=shr.unit)
            n = "xyz".index(c.plane_normal_axis)
            for a in range(3):
                axis[a] += rot.nominal * (1.0 if a == n else OUT_OF_PLANE)
        fac = tuple(a / k.nominal if k.nominal else 0.0 for a in axis)
        gusset = any(c.catalog_id == "CJP3030L" for c in hits)
        out.append(j.model_copy(update={
            "catalog_id": "CJP3030L" if gusset else "CBR3030", "kind": "gusset-plate" if gusset else "corner-bracket",
            "rotational_stiffness_nmm_per_rad": k, "max_moment_nmm": m, "max_shear_n": v,
            "fastener_count": sum(JOINTS[c.catalog_id].fastener_count for c in hits),
            "connector_ids": [c.id for c in hits], "axis_stiffness_factors": fac,
        }))
    conns = [c.model_copy(update={"joint_ids": by_conn[c.id]}) for c in connectors]
    return out, conns


def build_order_detail(
    dims: EnclosureDimensions, y_mid: float, x_mid: float, parts: list[VisualPart], panels: list[PanelElement],
    joints: list[JointConnection], node_xyz: dict[str, Vec], part_of_member: dict[str, str],
) -> OrderDetail:
    b = _Builder(dims, y_mid, x_mid, 0.16)
    keep_parts = [p for p in parts if not p.id.startswith(_DROP_PREFIXES)]
    keep_panels = [p for p in panels if not p.id.startswith(_DROP_PREFIXES)]
    b.frame()
    b.anchors()
    b.roof()
    b.front()
    b.slider("left-rear")
    b.slider("back-right")
    b.wall_fixings(keep_panels)
    keep_panels = b.relief(keep_panels)
    b.electrical()
    b.place_machine()
    o = b.out
    o.joints, o.connectors = joints_from_connectors(joints, o.connectors, node_xyz, part_of_member)
    o.parts = keep_parts + o.parts
    o.panels = keep_panels + o.panels
    return o
