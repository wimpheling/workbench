"""Pine-and-plywood alternative: 45 mm battens, 6 mm sheets, doors that close over the frame.

Shares the interior size, machine position, hose arm, air inlet and rear electrics with the
aluminium design, which is compiled once and used as the source of those parts. Everything
that carries load is modelled here, then goes through the same FEA, MuJoCo and airflow code.

The frame is a ring of battens whose inner faces sit on the clear interior (0..W, 0..D, 0..H).
Doors and rear panels overlap the frame on a squeezed foam strip, so small errors do not matter.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable

import numpy as np

from .catalog import HINGES, JOINTS, PANELS, PROFILES
from .geometry_checks import (
    TOL,
    GeometryAudit,
    machine_conflicts,
    mounting_issues,
    part_boxes,
    swept_collisions,
)
from .order_detail import (
    IVec,
    Vec,
    _Builder,
    _spaced,
    mount_holes,
    panel_axes,
    panel_holes,
    panel_local,
)
from .schema import (
    BeamMember,
    ConnectorSpec,
    DesignGraph,
    DoorMechanism,
    FixingGroup,
    JointConnection,
    Node3D,
    PanelElement,
    VariantSpec,
    VisualPart,
)

B = 45.0  # batten
BEAM_H = 95.0  # front header and roof beam, on edge
T = 6.0  # plywood
LEAF_T = 27.0  # door frame battens
PC_T = 4.0
FOAM = 3.0  # 6 mm foam squeezed to half
FOAM_FREE = 6.0
OVERLAP = 15.0  # doors over the posts
OVERLAP_Z = 20.0
HATCH_OVERLAP = 25.0
LEAF_GAP = 3.0
BASE_SEAL = 4.0
RIB_UP = 90.0  # wall ribs sit this far above mid-height, clear of the E-stop and controller bolts
SCREW_STEP = 150.0
PC_HOLE = 8.0
SCREW_D = 4.0
PINE = "PINE-45X45"
PINE_BEAM = "PINE-45X95"
PINE_LEAF = "PINE-45X27"
PLY = "WOOD-6MM"
PINE_COLOR = "#dfbf8a"
PLY_COLOR = "#d4b483"
SCREW_LENGTH = {"WOOD-SCREW-4X35": 35.0, "PC-SCREW-4X30": 30.0, "TRIM-SCREW-4X35": 35.0, "HINGE-SCREW-4X30": 30.0}

Pt = Callable[[float, float, float], Vec]


def is_plywood(variant: VariantSpec) -> bool:
    return variant.frame_profile == "pine-4545"


def is_double(variant: VariantSpec) -> bool:
    """A second layer glued inside every fixed wall and rear panel, not only beside the operator."""
    return variant.wall_material == "wood-6mm-double"


def _sorted_box(a: Vec, b: Vec) -> tuple[Vec, Vec]:
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    return (float(lo[0]), float(lo[1]), float(lo[2])), (float(hi[0]), float(hi[1]), float(hi[2]))


class _Wood(_Builder):
    def __init__(self, variant: VariantSpec, base: DesignGraph) -> None:
        d = variant.dimensions
        super().__init__(d, 0.0, 0.0, 0.0)
        self.variant, self.base = variant, base
        self.double = is_double(variant)
        self.nodes: dict[str, Node3D] = {}
        self.beams: list[BeamMember] = []
        self.y_beam = base.hose.boom_pivot_xy_mm[1]
        self.x_back = self.W - d.back_opening_width_mm - BEAM_H / 2
        self.z_bar = self.H + B
        self.rib_z = self.H / 2 + RIB_UP
        self.z_hdr = self.z_bar - BEAM_H
        self.rafters = (self.W / 3, 2 * self.W / 3)
        self.dz_table = -B - BASE_SEAL - (base.machine.table_z_mm if base.machine else 0.0)

    # -- frame --------------------------------------------------------------
    def node(self, nid: str, x: float, y: float, z: float, tag: str = "") -> None:
        self.nodes[nid] = Node3D(id=nid, xyz_mm=(round(x, 2), round(y, 2), round(z, 2)), support="table-contact" if nid.endswith("_B") else "free", tag=tag)

    def batten(self, pid: str, name: str, cat: str, lo: Vec, hi: Vec, chain: list[str], ends: tuple[str | None, str | None],
            roll: float = 0.0, explode: Vec = (0.0, 0.0, 0.0)) -> None:
        prof = PROFILES[cat]
        self.part(pid, name, "timber", "frame", lo, hi, color=PINE_COLOR, catalog_id=cat, provenance="assumed", explode_dir=explode,
                  mass_kg=round(float(max(np.subtract(hi, lo))) / 1000 * prof.mass_kg_per_m, 3))
        for i, (a, b) in enumerate(zip(chain[:-1], chain[1:], strict=True)):
            self.beams.append(BeamMember(
                id=f"{pid}~{i}", name=name, catalog_id=cat, node_i=a, node_j=b, section_width_mm=prof.width_mm, section_height_mm=prof.height_mm,
                roll_deg=roll, length_mm=round(math.dist(self.nodes[a].xyz_mm, self.nodes[b].xyz_mm), 2), assembly="frame", color=PINE_COLOR,
                joint_i_id=f"J_{ends[0]}" if i == 0 and ends[0] else None, joint_j_id=f"J_{ends[1]}" if i == len(chain) - 2 and ends[1] else None))

    def angle(self, cid: str, cat: str, heel: Vec, d1: IVec, d2: IVec, joins: tuple[str, str], node: str) -> None:
        """Steel angle in an inside corner: one leg along d1 on joins[0], one along d2 on joins[1]."""
        leg, wide, t = {"ANGLE-90": (90.0, 40.0, 2.5), "ANGLE-50": (50.0, 35.0, 2.0)}[cat]
        n = np.abs(np.cross(d1, d2))
        spec = JOINTS[cat]
        a1, a2, h = np.array(d1, float), np.array(d2, float), np.array(heel)
        for tag, lo, hi in (("a", h - n * wide / 2, h + leg * a1 + t * a2 + n * wide / 2),
                            ("b", h + t * a2 - n * wide / 2, h + leg * a2 + t * a1 + n * wide / 2)):
            p, q = _sorted_box(tuple(lo), tuple(hi))
            self.part(f"{cid}-{tag}", f"{leg:.0f} mm steel angle: {joins[0]} to {joins[1]}", "hardware", "joinery", p, q, color="#94a3b8",
                      catalog_id=cat, mass_kg=spec.mass_kg / 2, provenance="assumed", explode_dir=tuple(30.0 * (a1 + a2)))
        axis = "xyz"[int(np.argmax(n))]
        self.out.connectors.append(ConnectorSpec(id=cid, catalog_id=cat, visual_part_id=f"{cid}-a", joins_part_ids=joins, joint_ids=[f"J_{cid}"],
                                                 plane_normal_axis=axis, heel_mm=heel, leg_dirs=(d1, d2)))  # type: ignore[arg-type]
        # An angle is stiff in its own plane and much softer across it.
        soft = [0.4, 0.4, 0.4]
        soft["xyz".index(axis)] = 1.0
        self.out.joints.append(JointConnection(
            id=f"J_{cid}", catalog_id=cat, node_id=node, member_ids=list(joins), kind="corner-bracket",
            rotational_stiffness_nmm_per_rad=spec.rotational_stiffness_nmm_per_rad, max_moment_nmm=spec.max_moment_nmm, max_shear_n=spec.max_shear_n,
            fastener_count=spec.fastener_count, onsite_ops=[], connector_ids=[cid], axis_stiffness_factors=(soft[0], soft[1], soft[2])))

    def frame(self) -> None:
        W, D, H, c = self.W, self.D, self.H, B / 2
        zb, zt, yb, xb = -c, H + c, self.y_beam, self.x_back
        xs, ys = {"L": -c, "R": W + c}, {"F": -c, "R": D + c}
        for fy, y in ys.items():
            for fx, x in xs.items():
                k = f"N_{fy}{fx}"
                self.node(f"{k}_B", x, y, zb, "corner-base")
                self.node(f"{k}_N", x, y, self.rib_z, "rib")
                self.node(f"{k}_T", x, y, zt, "corner-top")
        for k, x in (("LM", -c), ("RM", W + c)):
            for s, z in (("B", zb), ("N", self.rib_z), ("T", zt)):
                self.node(f"N_{k}_{s}", x, yb, z, "mid")
        for s, z in (("B", zb), ("N", self.rib_z), ("T", zt)):
            self.node(f"N_BM_{s}", xb, D + c, z, "mid")
        self.node("N_FM_B", W / 2, -c, zb, "front-base-mid")
        for i, x in enumerate(self.rafters):
            self.node(f"N_S{i}_B", x, -c, zb)
        self.node("N_FM_T", W / 2, -c, zt, "front-header-mid")
        self.node("N_RB0_M", W / 2, yb, zt, "roof-bar-mid")
        for i, x in enumerate(self.rafters):
            self.node(f"N_R{i}_F", x, -c, zt)
            self.node(f"N_R{i}_M", x, yb, zt)
            self.node(f"N_R{i}_R", x, D + c, zt)

        zlo, zhi = -B, self.z_bar
        for fy, y in ys.items():
            for fx, x in xs.items():
                k = f"{fy}{fx}"
                ex = (90.0 if fx == "R" else -90.0, 90.0 if fy == "R" else -90.0, 0.0)
                self.batten(f"post-{k.lower()}", f"Corner post {k}", PINE, (x - c, y - c, zlo), (x + c, y + c, zhi), [f"N_{k}_B", f"N_{k}_N", f"N_{k}_T"], (None, None), explode=ex)
        self.batten("post-left-mid", "Left middle post, 95 mm face", PINE_BEAM, (-B, yb - BEAM_H / 2, 0.0), (0.0, yb + BEAM_H / 2, H),
                 ["N_LM_B", "N_LM_N", "N_LM_T"], ("hw-midpost-left-b", "hw-midpost-left-t"), explode=(-90.0, 0.0, 0.0))
        self.batten("post-right-mid", "Right middle post", PINE, (W, yb - c, 0.0), (W + B, yb + c, H),
                 ["N_RM_B", "N_RM_N", "N_RM_T"], ("hw-midpost-right-b", "hw-midpost-right-t"), explode=(90.0, 0.0, 0.0))
        self.batten("post-back-mid", "Back middle post, 95 mm face", PINE_BEAM, (xb - BEAM_H / 2, D, 0.0), (xb + BEAM_H / 2, D + B, H),
                 ["N_BM_B", "N_BM_N", "N_BM_T"], ("hw-midpost-back-b", "hw-midpost-back-t"), roll=90.0, explode=(0.0, 90.0, 0.0))

        self.batten("rail-front-bot", "Front sill", PINE, (0.0, -B, -B), (W, 0.0, 0.0), ["N_FL_B", "N_S0_B", "N_FM_B", "N_S1_B", "N_FR_B"], ("hw-bot-corner-fl-x", "hw-bot-corner-fr-x"))
        self.batten("rail-front-top", "Front header, 95 mm on edge", PINE_BEAM, (0.0, -B, self.z_hdr), (W, 0.0, self.z_bar),
                 ["N_FL_T", "N_R0_F", "N_FM_T", "N_R1_F", "N_FR_T"], ("hw-post-top-fl-x", "hw-post-top-fr-x"), explode=(0.0, 0.0, 120.0))
        self.batten("rail-back-bot", "Back bottom rail", PINE, (0.0, D, -B), (W, D + B, 0.0), ["N_RL_B", "N_BM_B", "N_RR_B"], ("hw-bot-corner-rl-x", "hw-bot-corner-rr-x"))
        back_top = sorted([("N_R0_R", self.rafters[0]), ("N_BM_T", xb), ("N_R1_R", self.rafters[1])], key=lambda r: r[1])
        self.batten("rail-back-top", "Back top rail", PINE, (0.0, D, H), (W, D + B, self.z_bar), ["N_RL_T", *(n for n, _ in back_top), "N_RR_T"],
                 ("hw-post-top-rl-x", "hw-post-top-rr-x"), explode=(0.0, 0.0, 120.0))
        for s, k, x0 in (("left", "L", -B), ("right", "R", W)):
            self.batten(f"rail-{s}-bot", f"{s.title()} bottom rail", PINE, (x0, 0.0, -B), (x0 + B, D, 0.0), [f"N_F{k}_B", f"N_{k}M_B", f"N_R{k}_B"],
                     (f"hw-bot-corner-f{k.lower()}-y", f"hw-bot-corner-r{k.lower()}-y"))
            self.batten(f"rail-{s}-top", f"{s.title()} top rail", PINE, (x0, 0.0, H), (x0 + B, D, self.z_bar), [f"N_F{k}_T", f"N_{k}M_T", f"N_R{k}_T"],
                     (f"hw-post-top-f{k.lower()}-y", f"hw-post-top-r{k.lower()}-y"), explode=(0.0, 0.0, 120.0))
        self.batten("roof-bar-0", "Roof beam, 95 mm on edge", PINE_BEAM, (0.0, yb - c, self.z_hdr), (W, yb + c, self.z_bar),
                 ["N_LM_T", "N_R0_M", "N_RB0_M", "N_R1_M", "N_RM_T"], ("hw-roofbar-l", "hw-roofbar-r"), explode=(0.0, 0.0, 180.0))
        for i, x in enumerate(self.rafters):
            for s, y0, y1, a, b in (("f", 0.0, yb - c, "F", "M"), ("r", yb + c, D, "M", "R")):
                self.batten(f"rafter-{i}-{s}", "Roof rib", PINE, (x - c, y0, H), (x + c, y1, self.z_bar), [f"N_R{i}_{a}", f"N_R{i}_{b}"],
                         (f"hw-rafter-{i}-{s}-a", f"hw-rafter-{i}-{s}-b"), explode=(0.0, 0.0, 180.0))
        for pid, name, lo, hi, a, b in (
            ("rib-left-front", "Left wall rib", (-B, 0.0), (0.0, yb - BEAM_H / 2), "N_FL_N", "N_LM_N"),
            ("rib-right-front", "Right wall rib, front", (W, 0.0), (W + B, yb - c), "N_FR_N", "N_RM_N"),
            ("rib-right-rear", "Right wall rib, rear", (W, yb + c), (W + B, D), "N_RM_N", "N_RR_N"),
            ("rib-back-left", "Back wall rib", (0.0, D), (xb - BEAM_H / 2, D + B), "N_RL_N", "N_BM_N")):
            self.batten(pid, name, PINE, (*lo, self.rib_z - c), (*hi, self.rib_z + c), [a, b], (f"hw-{pid}-a", f"hw-{pid}-b"))
        # Blocks either side of the beam give the hose-arm plate something to bolt to.
        for s, y in (("f", yb - c - B), ("r", yb + c)):
            self.part(f"roof-cheek-{s}", "Hose-arm block, glued and screwed to the roof beam", "timber", "frame", (W / 2 - 80, y, self.z_hdr), (W / 2 + 80, y + B, self.z_bar),
                      color=PINE_COLOR, catalog_id=PINE_BEAM, provenance="assumed", mass_kg=0.29, explode_dir=(0.0, 0.0, 180.0))
        self.angles()

    def angles(self) -> None:
        W, D, H, c, yb, xb = self.W, self.D, self.H, B / 2, self.y_beam, self.x_back
        up, dn = (0, 0, 1), (0, 0, -1)
        px, nx, py, ny = (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)
        for fy, y in (("f", -c), ("r", D + c)):
            side = "front" if fy == "f" else "back"
            for fx, x, d in (("l", 0.0, px), ("r", W, nx)):
                node = f"N_{fy.upper()}{fx.upper()}"
                self.angle(f"hw-bot-corner-{fy}{fx}-x", "ANGLE-90", (x, y, 0.0), d, up, (f"rail-{side}-bot", f"post-{fy}{fx}"), f"{node}_B")
                self.angle(f"hw-post-top-{fy}{fx}-x", "ANGLE-90", (x, y, self.z_hdr if fy == "f" else H), d, dn, (f"rail-{side}-top", f"post-{fy}{fx}"), f"{node}_T")
        for fx, x in (("l", -c), ("r", W + c)):
            side = "left" if fx == "l" else "right"
            for fy, y, d in (("f", 0.0, py), ("r", D, ny)):
                node = f"N_{fy.upper()}{fx.upper()}"
                self.angle(f"hw-bot-corner-{fy}{fx}-y", "ANGLE-90", (x, y, 0.0), d, up, (f"rail-{side}-bot", f"post-{fy}{fx}"), f"{node}_B")
                self.angle(f"hw-post-top-{fy}{fx}-y", "ANGLE-90", (x, y, H), d, dn, (f"rail-{side}-top", f"post-{fy}{fx}"), f"{node}_T")
        for s, h, d, n in (("left", (-c, yb - BEAM_H / 2), ny, "N_LM"), ("right", (W + c, yb - c), ny, "N_RM"), ("back", (xb - BEAM_H / 2, D + c), nx, "N_BM")):
            self.angle(f"hw-midpost-{s}-b", "ANGLE-90", (*h, 0.0), d, up, (f"rail-{s}-bot", f"post-{s}-mid"), f"{n}_B")
            self.angle(f"hw-midpost-{s}-t", "ANGLE-90", (*h, H), d, dn, (f"rail-{s}-top", f"post-{s}-mid"), f"{n}_T")
        self.angle("hw-roofbar-l", "ANGLE-90", (0.0, yb, self.z_hdr), px, dn, ("roof-bar-0", "post-left-mid"), "N_LM_T")
        self.angle("hw-roofbar-r", "ANGLE-90", (W, yb, self.z_hdr), nx, dn, ("roof-bar-0", "post-right-mid"), "N_RM_T")
        for i, x in enumerate(self.rafters):
            z = H + c
            for tag, y, d, other, node in (("f-a", 0.0, py, "rail-front-top", "F"), ("f-b", yb - c, ny, "roof-bar-0", "M"),
                                           ("r-a", yb + c, py, "roof-bar-0", "M"), ("r-b", D, ny, "rail-back-top", "R")):
                self.angle(f"hw-rafter-{i}-{tag}", "ANGLE-50", (x + c, y, z), d, px, (f"rafter-{i}-{tag[0]}", other), f"N_R{i}_{node}")
        z = self.rib_z + c
        for rib, (hx, y0, y1, a, b, na, nb) in {
            "rib-left-front": (-c, 0.0, yb - BEAM_H / 2, "post-fl", "post-left-mid", "N_FL_N", "N_LM_N"),
            "rib-right-front": (W + c, 0.0, yb - c, "post-fr", "post-right-mid", "N_FR_N", "N_RM_N"),
            "rib-right-rear": (W + c, yb + c, D, "post-right-mid", "post-rr", "N_RM_N", "N_RR_N")}.items():
            self.angle(f"hw-{rib}-a", "ANGLE-50", (hx, y0, z), py, up, (rib, a), na)
            self.angle(f"hw-{rib}-b", "ANGLE-50", (hx, y1, z), ny, up, (rib, b), nb)
        self.angle("hw-rib-back-left-a", "ANGLE-50", (0.0, D + c, z), px, up, ("rib-back-left", "post-rl"), "N_RL_N")
        self.angle("hw-rib-back-left-b", "ANGLE-50", (xb - BEAM_H / 2, D + c, z), nx, up, ("rib-back-left", "post-back-mid"), "N_BM_N")

    # -- table --------------------------------------------------------------
    def table(self) -> None:
        W, D = self.W, self.D
        z0 = -B - BASE_SEAL
        for s, lo, hi in (("front", (-B, -B), (W + B, 0.0)), ("back", (-B, D), (W + B, D + B)), ("left", (-B, 0.0), (0.0, D)), ("right", (W, 0.0), (W + B, D))):
            self.part(f"seal-base-epdm-{s}", "EPDM base strip, 4 mm", "hardware", "joinery", (*lo, z0), (*hi, -B), color="#0f172a", catalog_id="BASE-SEAL-M", mass_kg=0.09, provenance="assumed")
        rows: list[tuple[float, float, IVec]] = [(0.0, y, (1, 0, 0)) for y in (250.0, D / 2, D - 250)] + [(W, y, (-1, 0, 0)) for y in (250.0, D / 2, D - 250)]
        rows += [(x, D, (0, -1, 0)) for x in (300.0, W - 300)]
        for i, (x, y, d) in enumerate(rows):
            along = np.array((0.0, 20.0, 0.0)) if d[0] else np.array((20.0, 0.0, 0.0))
            h, a = np.array((x, y, z0)), np.array(d, float)
            for tag, end in (("a", h + 3.0 * a + (0, 0, 40.0)), ("b", h + 40.0 * a + (0, 0, 3.0))):
                start = h + (3.0 * a if tag == "b" else 0.0)
                lo, hi = _sorted_box(tuple(start - along), tuple(end + along))
                self.part(f"hw-table-anchor-{i}-{tag}", "Table hold-down angle, bolted through the table top", "hardware", "joinery", lo, hi,
                          color="#94a3b8", catalog_id="TABLE-ANGLE-SET", mass_kg=0.06, provenance="assumed")
        # The machine passes too close for an angle behind the front sill, so bolt straight down through it.
        for i, x in enumerate((W / 3, 2 * W / 3), start=len(rows)):
            self.part(f"hw-table-anchor-{i}-a", "M6 bolt head and washer, down through sill and table", "hardware", "joinery", (x - 15, -B / 2 - 15, 0.0), (x + 15, -B / 2 + 15, 7.0),
                      color="#94a3b8", catalog_id="TABLE-BOLT-SET", mass_kg=0.05, provenance="assumed")

    # -- fixed sheets -------------------------------------------------------
    def sheet(self, pid: str, name: str, lo: Vec, hi: Vec, normal: str, assembly: str, us: list[tuple[float, str]], vs: list[tuple[float, str]],
              span: tuple[float, float], explode: Vec, cutouts: list[dict[str, float]] | None = None, corners: tuple[str, ...] = ()) -> None:
        """6 mm sheet screwed along every bar behind it: `us`/`vs` are bar lines across its two axes."""
        self.panel(pid, name, PLY, lo, hi, normal, assembly, PLY_COLOR, explode, nodes=[], cutouts=cutouts)
        self.out.panels[-1] = self.out.panels[-1].model_copy(update={"free_span_mm": span, "structural_shear": True})
        k = "xyz".index(normal)
        iu, iv = [i for i in range(3) if i != k]
        mid = (lo[k] + hi[k]) / 2
        pts: list[Vec] = []

        def at(u: float, v: float) -> None:
            p = [0.0, 0.0, 0.0]
            p[k], p[iu], p[iv] = mid, round(u, 1), round(v, 1)
            if (p[0], p[1], p[2]) not in pts:
                pts.append((p[0], p[1], p[2]))

        ulines, vlines = sorted(u for u, _ in us), sorted(v for v, _ in vs)
        for u in ulines:
            for a, b in zip(vlines[:-1], vlines[1:], strict=True):
                for v in _spaced(a, b, SCREW_STEP):
                    at(u, v)
        for v in vlines:
            for a, b in zip(ulines[:-1], ulines[1:], strict=True):
                for u in _spaced(a, b, SCREW_STEP):
                    at(u, v)
        self.out.fixings.append(FixingGroup(
            id=f"fix-{pid}", fastener_catalog_id="WOOD-SCREW-4X35", clamps_part_id=pid, into_part_ids=sorted({n for _, n in us + vs} | set(corners)), points_mm=pts,
            max_spacing_mm=SCREW_STEP, screw_length_mm=SCREW_LENGTH["WOOD-SCREW-4X35"], stack_mm=T, glued=True, note="Glue along every batten, on bare wood"))

    def liner(self, host: str, tag: str, lo: Vec, hi: Vec, normal: str, assembly: str, explode: Vec, name: str = "Second 6 mm layer, glued inside the wall",
              openings: tuple[tuple[Vec, float, float], ...] = (), motion: str = "static") -> str:
        """Second sheet on the inside face of `host`. Openings are (centre, width, height), or (centre, diameter, 0) for a round one."""
        lid = f"liner-{host}-{tag}"
        self.panel(lid, name, PLY, lo, hi, normal, assembly, PLY_COLOR, explode, motion=motion)
        cuts: list[dict[str, float]] = []
        for at, w, h in openings:
            u, v = panel_local(self.out.panels[-1], at)
            cuts.append({"kind": 0.0 if h else 1.0, "cx": round(u, 1), "cy": round(v, 1), **({"w": w, "h": h} if h else {"d": w})})
        self.out.panels[-1] = self.out.panels[-1].model_copy(update={"cutouts_mm": cuts})
        k = "xyz".index(normal)
        face = self.part_named(host)
        inner = face.center_mm[k] - face.size_mm[k] / 2 if face.center_mm[k] > 0 else face.center_mm[k] + face.size_mm[k] / 2
        iu = 1 - k
        pts: list[Vec] = [(inner, u, z) if k == 0 else (u, inner, z) for u in (lo[iu] + 20, hi[iu] - 20) for z in (lo[2] + 20, hi[2] - 20)]
        self.mount(lid, host, "glue", pts, 0.0, 0.0, "Glue the whole face and weight or clamp it until dry")
        return lid

    def part_named(self, pid: str) -> VisualPart:
        return next(p for p in self.out.parts if p.id == pid)

    def sheets(self) -> None:
        W, D, H, c, yb, xb = self.W, self.D, self.H, B / 2, self.y_beam, self.x_back
        z0, z1 = -B, self.z_bar
        low = self.rib_z - c
        lz = [(-c, "rail-{}-bot"), (self.rib_z, "rib-{}"), (H + c, "rail-{}-top")]

        def zs(side: str, rib: str) -> list[tuple[float, str]]:
            return [(z, n.format(rib if n.startswith("rib") else side)) for z, n in lz]

        relief = {"kind": 1.0, "cx": 900.0 - z0, "cy": 430.0 + B, "d": 60.0}
        # The sheet stops short of the left middle post's edge to leave room for door hinges.
        yl = yb - BEAM_H / 2 + 38.0
        self.sheet("wall-left-front", "Left fixed wall, 6 mm plywood", (-B - T, -B, z0), (-B, yl, z1), "x", "walls", [(-c, "post-fl"), (yl - 14, "post-left-mid")],
                   zs("left", "left-front"), (yb - BEAM_H / 2, low), (-240.0, 0.0, 0.0))
        # Second layer beside the operator. The 5 mm margin clears the steel angles lying on the battens.
        for tag, za, zb in (("low", 0.0, low), ("up", low + B, H)):
            self.liner("wall-left-front", tag, (-B, 5.0, za + 5), (-B + T, yb - BEAM_H / 2 - 5, zb - 5), "x", "walls", (-160.0, 0.0, 0.0),
                       "Second 6 mm layer, glued inside the wall beside the operator")
        self.sheet("wall-right-front", "Right fixed wall, front (60 mm relief hole)", (W + B, -B, z0), (W + B + T, yb, z1), "x", "walls",
                   [(-c, "post-fr"), (yb - 11, "post-right-mid")], zs("right", "right-front"), (yb - c, low), (240.0, 0.0, 0.0), [relief])
        y_in, z_in = self.part_of("airflow-right-inlet-hood").center_mm[1:]
        self.sheet("wall-right-rear", "Right fixed wall, rear (240x80 mm air inlet)", (W + B, yb, z0), (W + B + T, D + B, z1), "x", "walls",
                   [(yb + 11, "post-right-mid"), (D + c, "post-rr")], zs("right", "right-rear"), (D - yb - c, low), (240.0, 0.0, 0.0),
                   [{"kind": 0.0, "cx": round(z_in - z0, 1), "cy": round(y_in - yb, 1), "w": 80.0, "h": 240.0}])
        xw = xb + 0.0 - 2.0
        self.sheet("wall-back-left", "Back fixed wall (controller, E-stop and cable entry)", (-B, D + B, z0), (xw, D + B + T, z1), "y", "walls",
                   [(-c, "post-rl"), (xw - 14, "post-back-mid")], zs("back", "back-left"), (xb - BEAM_H / 2, low), (0.0, 240.0, 0.0))
        if self.double:
            xo, yo = W + B, D + B
            g4 = self.part_of("airflow-inlet-g4-cassette")
            # The filter holder stays on the outer sheet, inside a window with 5 mm to spare all round.
            window = ((xo, g4.center_mm[1], g4.center_mm[2]), g4.size_mm[1] + 10.0, g4.size_mm[2] + 10.0)
            for tag, za, zb in (("low", 0.0, low), ("up", low + B, H)):
                up = tag == "up"
                self.liner("wall-right-front", tag, (xo - T, 5.0, za + 5), (xo, yb - c - 5, zb - 5), "x", "walls", (160.0, 0.0, 0.0),
                           openings=(((xo, 430.0, 900.0), 70.0, 0.0),) if up else ())
                self.liner("wall-right-rear", tag, (xo - T, yb + c + 5, za + 5), (xo, D - 5, zb - 5), "x", "walls", (160.0, 0.0, 0.0), openings=() if up else (window,))
                self.liner("wall-back-left", tag, (5.0, yo - T, za + 5), (xb - BEAM_H / 2 - 5, yo, zb - 5), "y", "walls", (0.0, 160.0, 0.0),
                           openings=() if up else (((self.x_grommet, yo, 100.0), 74.0, 74.0),))
        # Roof halves meet on the beam and cover the top edges of the walls.
        rib_x = [(x, f"rafter-{i}-{{}}") for i, x in enumerate(self.rafters)]
        for s, ya, yc, edge, meet in (("f", -B, yb, (-c, "rail-front-top"), (yb - 11, "roof-bar-0")), ("r", yb, D + B + T, (D + c, "rail-back-top"), (yb + 11, "roof-bar-0"))):
            i = 0 if s == "f" else 1
            hole = None
            if s == "r":
                hx, hy = self.roof_hole
                hole = [{"kind": 1.0, "cx": round(hx + B + T, 1), "cy": round(hy - ya, 1), "d": self.dims.hose_od_mm + 24.0}]
            self.sheet(f"roof-panel-0-{i}", f"Roof sheet, {'front' if s == 'f' else 'rear, with hose hole'}", (-B - T, ya, self.z_bar), (W + B + T, yc, self.z_bar + T), "z", "roof",
                       [(-c, "rail-left-top"), *((x, n.format(s)) for x, n in rib_x), (W + c, "rail-right-top")], [edge, meet],
                       (W / 3 - B, yb - c if s == "f" else D - yb - c), (0.0, 0.0, 260.0), hole, corners=(f"post-{s}l", f"post-{s}r"))
        self.part("airflow-relief-mesh", "Mesh over the 60 mm relief hole, never filtered", "hardware", "walls", (W + B + T, 394.0, 864.0), (W + B + T + 1.5, 466.0, 936.0),
                  color="#64748b", catalog_id="RELIEF-MESH-60", mass_kg=0.02, provenance="assumed", explode_dir=(300.0, 0.0, 0.0))

    @property
    def x_grommet(self) -> float:
        # A second layer needs a wider hole round the grommet's flange, so it moves away from the post.
        return self.x_back - BEAM_H / 2 - (80.0 if self.double else 40.0)

    @property
    def roof_hole(self) -> tuple[float, float]:
        return self.W / 2, self.y_beam + 120.0

    def part_of(self, pid: str) -> VisualPart:
        return next(p for p in self.base.visual_parts if p.id == pid)

    # -- doors --------------------------------------------------------------
    def leaf(self, did: str, side: str, lo: float, hi: float, z1: float, hinge_lo: bool, order: int, strip: bool, posts: tuple[str, str], header: str) -> None:
        """Pine-framed clear door closing over the frame. `lo..hi` runs along the wall it sits on."""
        front = side.startswith("front")
        z0 = -OVERLAP_Z

        def at(u: float, out: float, z: float) -> Vec:
            return (u, -B - out, z) if front else (-B - out, u, z)

        mg, ex = f"{did}-a", (0.0, -260.0, 0.0) if front else (-260.0, 0.0, 0.0)
        s = 1.0 if hinge_lo else -1.0
        edge, free = (lo, hi) if hinge_lo else (hi, lo)
        o0, o1, o2 = FOAM, FOAM + LEAF_T, FOAM + LEAF_T + PC_T
        ids: list[str] = []
        mass = 0.0

        def add(tag: str, name: str, cat: str, a: Vec, b: Vec, **kw: object) -> None:
            nonlocal mass
            p, q = _sorted_box(a, b)
            self.part(f"{did}-{tag}", name, cat, side if side == "left-rear" else did, p, q, motion_group=mg, explode_dir=ex, **kw)
            ids.append(f"{did}-{tag}")
            mass += self.out.parts[-1].mass_kg

        m = PROFILES[PINE_LEAF].mass_kg_per_m / 1000
        wood = {"color": PINE_COLOR, "catalog_id": PINE_LEAF, "provenance": "assumed"}
        for tag, a, b in (("stile-hinge", edge, edge + s * B), ("stile-meet", free, free - s * B)):
            add(tag, "Door stile, half-lapped and glued", "timber", at(a, o0, z0), at(b, o1, z1), mass_kg=round((z1 - z0) * m, 3), **wood)
        # The wide front sheets get a middle rail: it halves their free span, so they bow and drum less.
        zm = (z0 + z1 - B) / 2
        for tag, za in (("rail-bot", z0), ("rail-top", z1 - B), *((("rail-mid", zm),) if front else ())):
            add(tag, f"Door rail, cut {hi - lo:.1f} mm long including the half laps", "timber", at(lo + B, o0, za), at(hi - B, o1, za + B), mass_kg=round((hi - lo) * m, 3), **wood)
        p, q = _sorted_box(at(lo, o1, z0), at(hi, o2, z1))
        gid = f"{did}-glazing"
        self.panel(gid, "4 mm clear polycarbonate, screwed over the door frame", "PC-4MM", p, q, "y" if front else "x", side if side == "left-rear" else did,
                   "#7dd3fc", ex, opacity=0.35, motion=mg, category="glazing")
        self.out.panels[-1] = self.out.panels[-1].model_copy(update={"free_span_mm": (hi - lo - 2 * B, zm - z0 - B if front else z1 - z0 - 2 * B)})
        ids.append(gid)
        mass += self.out.parts[-1].mass_kg

        # Clear sheet: screws on every frame line. Where a cover strip sits, its own screws hold the sheet.
        c = B / 2
        pts: list[Vec] = []
        stiles = [edge + s * c] + ([] if strip else [free - s * c])
        for u in stiles:
            pts += [at(round(u, 1), o2, round(z, 1)) for z in _spaced(z0 + c, z1 - c, 200.0)]
        inner = _spaced(lo + c, hi - c, 200.0)[1:-1]
        pts += [at(round(u, 1), o2, z) for u in inner for z in (z0 + c, z1 - c, *((zm + c,) if front else ()))]
        frame = [f"{did}-{t}" for t in ("stile-hinge", "stile-meet", "rail-bot", "rail-top", *(("rail-mid",) if front else ()))]
        self.out.fixings.append(FixingGroup(id=f"fix-{gid}", fastener_catalog_id="PC-SCREW-4X30", clamps_part_id=gid, into_part_ids=frame, points_mm=pts, max_spacing_mm=200.0,
                                            screw_length_mm=SCREW_LENGTH["PC-SCREW-4X30"], stack_mm=PC_T, note="8 mm holes: the sheet must be free to expand"))
        if strip:
            u0, u1 = free - s * 28.0, free + s * (LEAF_GAP + 22.0)
            p, q = _sorted_box(at(u0, o2, z0), at(u1, o2 + T, z1))
            tid = f"trim-{did}"
            self.panel(tid, "Cover strip over the gap between the two doors", PLY, p, q, "y" if front else "x", side if side == "left-rear" else did, PLY_COLOR, ex, motion=mg)
            ids.append(tid)
            mass += self.out.parts[-1].mass_kg
            self.out.fixings.append(FixingGroup(
                id=f"fix-{tid}", fastener_catalog_id="TRIM-SCREW-4X35", clamps_part_id=tid, into_part_ids=[f"{did}-stile-meet"],
                points_mm=[at(round(free - s * 14.0, 1), o2 + T, round(z, 1)) for z in _spaced(z0 + 40, z1 - 40, 200.0)], max_spacing_mm=200.0,
                screw_length_mm=SCREW_LENGTH["TRIM-SCREW-4X35"], stack_mm=PC_T + T, note="Also holds the clear sheet on this stile"))

        # Handle on the meeting stile, clear of the strip.
        hu = free - s * (38.0 if strip else 34.0)
        zc = (z0 + z1) / 2
        add("handle", "Bridge handle", "hardware", at(hu - 9, o2, zc - 57.5), at(hu + 9, o2 + 36, zc + 57.5), color="#1e293b", catalog_id="DOOR-HANDLE-M443", mass_kg=0.05, provenance="datasheet-estimate")
        self.mount(f"{did}-handle", gid, "bolt", [at(hu, o2, zc - 45), at(hu, o2, zc + 45)], 0.0, 0.0, "Drill to match the real handle, through the stile")

        # Butt hinges: one plate on the post face, one on the door edge, pin on the corner between them.
        pu, po = edge - s * 4.0, 4.0
        zst = [z0 + 120.0, zc, z1 - 120.0]
        screws: list[Vec] = []
        for i, z in enumerate(zst):
            for tag, a, b, moving, shape in (
                ("post", at(pu - s * 25, 0.0, z - 40), at(pu, 2.0, z + 40), False, "box"),
                ("leaf", at(edge - s * 2, 5.0, z - 40), at(edge, 28.0, z + 40), True, "box"),
                ("pin", at(pu - 4, 0.0, z - 40), at(pu + 4, 8.0, z + 40), False, "cylinder")):
                p, q = _sorted_box(a, b)
                self.part(f"{did}-hinge-{i}-{tag}", "Steel butt hinge 80x50", "hardware", side if side == "left-rear" else did, p, q, shape=shape, color="#94a3b8",
                          catalog_id="HINGE-BUTT-80", motion_group=mg if moving else "static", mass_kg=0.03, provenance="assumed", explode_dir=ex if moving else (0.0, 0.0, 0.0))
            screws += [at(pu - s * 14.0, 0.0, round(z + dz, 1)) for dz in (-28.0, 0.0, 28.0)]
        self.out.fixings.append(FixingGroup(id=f"fix-{did}-hinges", fastener_catalog_id="HINGE-SCREW-4X30", clamps_part_id=f"{did}-hinges", into_part_ids=[posts[0 if hinge_lo else 1]],
                                            points_mm=screws, max_spacing_mm=28.0, screw_length_mm=SCREW_LENGTH["HINGE-SCREW-4X30"], stack_mm=2.0, note="Same again into the door edge"))

        # Foam on the frame, squeezed by the closed door.
        zr = 0.0 if front else self.H
        z_head = self.z_hdr if front else zr
        for tag, a, b in (("hinge", at(edge + s * 3, 0.0, -13.0), at(edge + s * 13, FOAM, z_head + 5)),
                          ("top", at(lo + 14, 0.0, z_head + 5), at(hi - 14, FOAM, z_head + 15)),
                          ("bot", at(lo + 14, 0.0, -B + 28), at(hi - 14, FOAM, -B + 32))):
            p, q = _sorted_box(a, b)
            self.part(f"seal-{did}-{tag}", "Foam strip 10x6 mm, squeezed to 3 mm", "hardware", "front-stops", p, q, color="#0f172a", catalog_id="DOOR-FOAM-M", mass_kg=0.01, provenance="assumed", explode_dir=ex)
        # Magnet under the header, strike on the back of the door's top rail.
        mu = free - s * 90.0
        zb = z_head
        p, q = _sorted_box(at(mu - 23, -14.0, zb - 15), at(mu + 23, FOAM - 1.0, zb))
        self.part(f"{did}-mag-catch", "Magnetic catch under the top rail", "hardware", side if side == "left-rear" else did, p, q, color="#e2e8f0", catalog_id="WOOD-CATCH", mass_kg=0.02, provenance="assumed")
        add("strike", "Catch strike plate", "hardware", at(mu - 20, FOAM - 1.0, zb - 14), at(mu + 20, FOAM, zb - 2), color="#94a3b8", catalog_id=None, mass_kg=0.01, provenance="assumed")

        # Turn buttons on the frame, drawn open. Closed, the steel bar covers the door edge by 25 mm.
        if strip:
            lu = free - s * 75.0
            for tag, za in (("top", z1 + 2.0), ("bot", z0 - 24.0)):
                asm = side if side == "left-rear" else did
                p, q = _sorted_box(at(lu - 35, 0.0, za), at(lu + 35, o2, za + 22))
                self.part(f"latch-{did}-{tag}-block", "Pine block for the turn button, glued and screwed", "hardware", asm, p, q, color=PINE_COLOR, catalog_id="TURN-LATCH", mass_kg=0.03, provenance="assumed")
                p, q = _sorted_box(at(lu - 35, o2, za - 4 if tag == "bot" else za), at(lu + 35, o2 + 5, za + 22))
                self.part(f"latch-{did}-{tag}-bar", "Steel turn button, shown open", "hardware", asm, p, q, color="#94a3b8", catalog_id="TURN-LATCH", mass_kg=0.08, provenance="assumed", explode_dir=ex)

        pivot = at(pu, po, zc)
        sign = (-1 if hinge_lo else 1) if front else (1 if hinge_lo else -1)
        self.out.doors.append(DoorMechanism(
            id=did, name=f"{did} door", side=side, mechanism="swing", hinge_pivot_mm=pivot, open_angle_deg=100.0, swing_sign=sign,  # type: ignore[arg-type]
            leaf_width_mm=round(hi - lo, 1), leaf_height_mm=round(z1 - z0, 1), leaf_mass_kg=round(mass + 3 * HINGES["HINGE-BUTT-80"].mass_kg / 2, 3), hinge_count=3,
            hinge_catalog_id="HINGE-BUTT-80", hinge_z_stations_mm=zst, opening_order=order, part_ids_primary=ids, hardware_parts_count=6))

    def doors(self) -> None:
        W, D, H, yb, g = self.W, self.D, self.H, self.y_beam, LEAF_GAP / 2
        zf = self.z_hdr + OVERLAP_Z
        # Right door carries the cover strip, so it opens first.
        self.leaf("front-left", "front-left", -OVERLAP, W / 2 - g, zf, True, 2, False, ("post-fl", "post-fr"), "rail-front-top")
        self.leaf("front-right", "front-right", W / 2 + g, W + OVERLAP, zf, False, 1, True, ("post-fl", "post-fr"), "rail-front-top")
        y0, y1 = yb + BEAM_H / 2 - OVERLAP, D + OVERLAP
        ym = (y0 + y1) / 2
        zl = H + OVERLAP_Z
        self.leaf("left-near", "left-rear", y0, ym - g, zl, True, 1, True, ("post-left-mid", "post-rl"), "rail-left-top")
        self.leaf("left-far", "left-rear", ym + g, y1, zl, False, 2, False, ("post-left-mid", "post-rl"), "rail-left-top")

    # -- rear panels --------------------------------------------------------
    def rear_panels(self) -> None:
        W, D, H, xb, h = self.W, self.D, self.H, self.x_back, HATCH_OVERLAP
        x0, x1 = xb + BEAM_H / 2 - h, W + h
        y0, y1 = D + B + FOAM, D + B + FOAM + T
        seam, k = H / 2, 12.5
        cx = (x0 + x1) / 2
        ex = (0.0, 320.0, 0.0)
        for did, za, zb, order in (("back-upper", seam + 1.5, H + h, 1), ("back-lower", -h, seam - 1.5, 2)):
            mg, pid = f"{did}-a", f"hatch-{did}"
            self.panel(pid, f"Lift-off rear panel, {did[5:]}", PLY, (x0, y0, za), (x1, y1, zb), "y", "back-right", PLY_COLOR, ex, motion=mg)
            self.out.panels[-1] = self.out.panels[-1].model_copy(update={"free_span_mm": (x1 - x0 - 2 * h, seam)})
            ids, mass = [pid], self.out.parts[-1].mass_kg
            if self.double:
                # Sits inside the opening with 8 mm to spare, and clear of the seam batten.
                lz = (seam + B / 2 + 8, H - 8) if order == 1 else (8.0, seam - B / 2 - 4)
                ids.append(self.liner(pid, "in", (xb + BEAM_H / 2 + 8, y0 - T, lz[0]), (W - 8, y0, lz[1]), "y", "back-right", (0.0, 280.0, 0.0),
                                      "Second 6 mm layer, glued inside the rear panel", motion=mg))
                mass += self.out.parts[-1].mass_kg
            zs = (za + 40, zb - 40)
            knobs = [(x, y1, z) for x in (x0 + k, x1 - k) for z in zs]
            for i, (x, y, z) in enumerate(knobs):
                self.part(f"{did}-knob-{i}", "M6 star knob into a threaded insert", "hardware", "back-right", (x - 11, y, z - 11), (x + 11, y + 20, z + 11), color="#111827",
                          motion_group=mg, catalog_id="KNOB-INSERT-M6", mass_kg=0.02, provenance="assumed", explode_dir=ex)
                ids.append(f"{did}-knob-{i}")
            self.out.fixings.append(FixingGroup(id=f"fix-{pid}", fastener_catalog_id="KNOB-INSERT-M6", clamps_part_id=pid, into_part_ids=["post-back-mid", "post-rr"],
                                                points_mm=knobs, max_spacing_mm=round(zs[1] - zs[0], 1), screw_length_mm=25.0, stack_mm=T + FOAM, note="Hand-tight"))
            zh = (za + zb) / 2
            self.part(f"{did}-handle", "Bridge handle", "hardware", "back-right", (cx - 57.5, y1, zh - 9), (cx + 57.5, y1 + 36, zh + 9), color="#1e293b", motion_group=mg,
                      catalog_id="DOOR-HANDLE-M443", mass_kg=0.05, provenance="datasheet-estimate", explode_dir=ex)
            self.mount(f"{did}-handle", pid, "bolt", [(cx - 45, y1, zh), (cx + 45, y1, zh)], 0.0, 0.0, "Drill to match the real handle; washers inside")
            ids.append(f"{did}-handle")
            mass += 4 * 0.02 + 0.05
            if order == 2:
                # Batten on the lower panel: stiffens the seam and seals the upper one.
                bid = "back-lower-batten"
                bx0, bx1 = xb + BEAM_H / 2 + 6, W - 6
                self.part(bid, "Seam batten, glued and screwed to the lower panel", "timber", "back-right", (bx0, y0 - LEAF_T, seam - B / 2), (bx1, y0, seam + B / 2), color=PINE_COLOR,
                          motion_group=mg, catalog_id=PINE_LEAF, mass_kg=round((bx1 - bx0) / 1000 * PROFILES[PINE_LEAF].mass_kg_per_m, 3), provenance="assumed", explode_dir=ex)
                ids.append(bid)
                mass += self.out.parts[-1].mass_kg
            self.out.doors.append(DoorMechanism(
                id=did, name=f"rear panel, {did[5:]}", side="back-right", mechanism="lift-off-hatch", hinge_pivot_mm=(cx, (y0 + y1) / 2, zh), leaf_width_mm=round(x1 - x0, 1),
                leaf_height_mm=round(zb - za, 1), leaf_mass_kg=round(mass, 3), hinge_count=0, hinge_catalog_id="HINGE-BUTT-80", opening_order=order, part_ids_primary=ids, hardware_parts_count=6))
        for tag, lo, hi in (("l", (xb + BEAM_H / 2 - 10, D + B, 0.0), (xb + BEAM_H / 2, D + B + FOAM, H)), ("r", (W, D + B, 0.0), (W + 10, D + B + FOAM, H)),
                            ("bot", (x0 + 2, D + B, -12.0), (x1 - 2, D + B + FOAM, -2.0)), ("top", (x0 + 2, D + B, H + 2), (x1 - 2, D + B + FOAM, H + 12))):
            self.part(f"seal-back-{tag}", "Foam strip 10x6 mm, squeezed to 3 mm", "hardware", "front-stops", lo, hi, color="#0f172a", catalog_id="DOOR-FOAM-M", mass_kg=0.01, provenance="assumed")

    # -- parts shared with the aluminium design --------------------------------
    def shared(self) -> None:
        d_out = self.D + B + T - (self.wall("wall-back-left", 1))
        dx_out = self.W + B + T - self.wall("wall-right-rear", 0)
        drop = self.z_hdr - self.base.hose.roof_underside_z_mm
        old = self.base.hose.roof_entry_xy_mm
        roof = self.z_bar + T - max(p.center_mm[2] + p.size_mm[2] / 2 for p in self.base.panels if p.id.startswith("roof-panel-"))
        hx, hy = self.roof_hole
        shift: dict[str, Vec] = {
            "elec-": (-40.0, d_out, 0.0), "elec-stop-cradle": (0.0, d_out, 0.0), "elec-cable-grommet": (self.x_grommet - self.part_of("elec-cable-grommet").center_mm[0], d_out, 0.0),
            "airflow-inlet-tpu": (dx_out, 0.0, 0.0), "airflow-right": (dx_out, 0.0, 0.0), "airflow-inlet-g4": (dx_out - T + PANELS["PLY-9MM"].thickness_mm, 0.0, 0.0),
            "hose-boom": (0.0, 0.0, drop), "hose-roof": (hx - old[0], hy - old[1], roof), "ref-": (0.0, 0.0, self.dz_table),
        }

        def delta(pid: str) -> Vec | None:
            hits = [k for k in shift if pid.startswith(k)]
            return shift[max(hits, key=len)] if hits else None

        def add(a: Vec, b: Vec) -> Vec:
            return (round(a[0] + b[0], 2), round(a[1] + b[1], 2), round(a[2] + b[2], 2))

        for p in self.base.visual_parts:
            if (d := delta(p.id)) is not None:
                self.out.parts.append(p.model_copy(update={"center_mm": add(p.center_mm, d), "name": p.name.replace("60×60 roof beam", "roof beam").replace("twin-slot ", "")}))
        for q in self.base.panels:
            if (d := delta(q.id)) is not None:
                self.out.panels.append(q.model_copy(update={"center_mm": add(q.center_mm, d)}))
        for m in self.base.mounts:
            if (d := delta(m.part_id)) is not None:
                self.out.mounts.append(m.model_copy(update={"points_mm": [add(pt, d) for pt in m.points_mm]}))
        for i, w in enumerate(self.out.panels):
            if w.id == "wall-back-left":
                u, v = panel_local(w, (self.x_grommet, 0.0, 100.0))
                self.out.panels[i] = w.model_copy(update={"cutouts_mm": [{"kind": 1.0, "cx": round(u, 1), "cy": round(v, 1), "d": 50.0}]})
        if (mc := self.base.machine) is not None:
            self.out.machine = mc.model_copy(update={"table_z_mm": mc.table_z_mm + self.dz_table, "top_z_mm": round(mc.top_z_mm + self.dz_table, 1)})

    def wall(self, pid: str, k: int) -> float:
        p = self.part_of(pid)
        return p.center_mm[k] + p.size_mm[k] / 2


def cut_length_mm(p: VisualPart) -> float:
    """Saw length of a batten. Door rails run the full door width, half-lapped over the stiles."""
    lap = 2 * B if p.catalog_id == PINE_LEAF and p.id.endswith(("-rail-top", "-rail-bot", "-rail-mid")) else 0.0
    return round(max(p.size_mm) + lap, 1)


def _bar_hit(p: VisualPart, pt: Vec, k: int) -> float:
    """Smallest edge distance if the screw axis (along k) enters this part, else a negative number."""
    return min(p.size_mm[i] / 2 - abs(pt[i] - p.center_mm[i]) for i in range(3) if i != k)


def in_opening(panel: PanelElement, p: VisualPart) -> bool:
    """True if the part passes through one of the sheet's openings without touching its edge."""
    u, v = panel_axes(panel)
    cu, cv = panel_local(panel, p.center_mm)
    for c in panel.cutouts_mm:
        du, dv = abs(cu - c["cx"]) + p.size_mm[u] / 2, abs(cv - c["cy"]) + p.size_mm[v] / 2
        if c["kind"] == 0:
            clear = du <= c["w"] / 2 and dv <= c["h"] / 2
        elif p.shape == "cylinder":
            clear = math.hypot(cu - c["cx"], cv - c["cy"]) + max(p.size_mm[u], p.size_mm[v]) / 2 <= c["d"] / 2
        else:
            clear = math.hypot(du, dv) <= c["d"] / 2
        if clear:
            return True
    return False


MIN_PLY_EDGE = 10.0
MIN_PINE_EDGE = 10.0  # 2.5 screw diameters, drilled
MIN_PENETRATION = 24.0  # six screw diameters


def audit_plywood(design: DesignGraph) -> GeometryAudit:
    """The order-grade audits, with wood rules for screws and brackets in place of slot rules."""
    phys = [p for p in design.visual_parts if p.category != "reference"]
    by_id = {p.id: p for p in phys}
    boxes = {p.id: part_boxes(p, {}) for p in phys}
    in_hole = {frozenset((m.part_id, m.host_part_id)) for m in design.mounts if m.kind == "hole-fit"}
    liners = {p.id: p for p in design.panels if p.id.startswith("liner-")}
    static = []
    for i, a in enumerate(phys):
        for b in phys[i + 1:]:
            o = np.minimum(boxes[a.id][0][1], boxes[b.id][0][1]) - np.maximum(boxes[a.id][0][0], boxes[b.id][0][0])
            if float(o.min()) > TOL and any(x.id in liners and in_opening(liners[x.id], y) for x, y in ((a, b), (b, a))):
                continue
            if float(o.min()) > TOL and frozenset((a.id, b.id)) not in in_hole and not ("-hinge-" in a.id and a.id.rsplit("-", 1)[0] == b.id.rsplit("-", 1)[0]):
                static.append(f"{a.id} <-> {b.id} ({o[0]:.1f}x{o[1]:.1f}x{o[2]:.1f} mm)")

    unseated = []
    for c in design.connectors:
        for leg, pid in zip("ab", c.joins_part_ids, strict=True):
            la, lb = boxes[f"{c.id}-{leg}"][0]
            pa, pb = boxes[pid][0] if pid in boxes else (np.full(3, 1e9), np.full(3, 1e9))
            o = np.sort(np.minimum(lb, pb) - np.maximum(la, pa))
            # Flat against the bar: zero gap one way, most of the leg covered the other two ways.
            if abs(o[0]) > TOL or o[1] < 30.0:
                unseated.append(f"{c.id} does not seat on {pid}")
    unseated += [f"{j.id} has no connector" for j in design.joints if not j.connector_ids]
    used = {j for b in design.beams for j in (b.joint_i_id, b.joint_j_id) if j}
    unseated += [f"{j}: member end has no bracket" for j in used - {j.id for j in design.joints}]

    unfixed, unsupported = [], []
    for f in design.fixings:
        group = [p for p in phys if p.id == f.clamps_part_id or p.id.startswith(f.clamps_part_id.removesuffix("s") + "-")]
        if not group:
            unfixed.append(f"{f.id}: nothing to clamp")
            continue
        k = int(np.argmin(group[0].size_mm))
        for pt in f.points_mm:
            best = max((_bar_hit(by_id[i], pt, k) for i in f.into_part_ids if i in by_id), default=-1.0)
            # Knob inserts are glued into the wide post face.
            if best < MIN_PINE_EDGE:
                unsupported.append(f"{f.id} @ {pt}: {best:.1f} mm from the batten edge")
        grip = f.screw_length_mm - f.stack_mm
        depth = min(by_id[i].size_mm[k] for i in f.into_part_ids)
        need = 14.0 if f.fastener_catalog_id == "KNOB-INSERT-M6" else MIN_PENETRATION
        if not need <= grip < depth:
            unfixed.append(f"{f.id}: {grip:.0f} mm grip in a {depth:.0f} mm batten")
    held = {f.clamps_part_id for f in design.fixings} | {m.part_id for m in design.mounts}
    unfixed += [f"{p.id}: no fixings" for p in design.panels if p.id not in held]
    unfixed += [f"{d.id}: hinges have no screws" for d in design.doors if d.mechanism == "swing" and f"{d.id}-hinges" not in held]
    for p in design.panels:
        su, sv = sorted((p.size_mm[i] for i in range(3) if i != "xyz".index(p.normal_axis)), reverse=True)
        for u, v, _ in [*panel_holes(p, design.fixings), *mount_holes(p, design.mounts)]:
            if min(u, su - u, v, sv - v) < MIN_PLY_EDGE:
                unfixed.append(f"{p.id}: hole ({u}, {v}) too close to the edge")
    return GeometryAudit(static, swept_collisions(design, {}), machine_conflicts(design), unseated, unfixed, unsupported, mounting_issues(design, boxes))


def compile_plywood(variant: VariantSpec, base: DesignGraph) -> DesignGraph:
    from .compiler import _classify_assembly_step

    b = _Wood(variant, base)
    b.frame()
    b.table()
    b.sheets()
    b.doors()
    b.rear_panels()
    b.shared()
    o = b.out
    parts = [p.model_copy(update={"assembly_step": _classify_assembly_step(p)}) for p in o.parts]
    solid = [p for p in parts if p.category != "reference"]
    mass = sum(p.mass_kg for p in solid)
    com = tuple(round(sum(p.mass_kg * p.center_mm[k] for p in solid) / mass, 1) for k in range(3))

    top = o.machine.top_z_mm if o.machine else 0.0
    hx, hy = b.roof_hole
    hose = base.hose.model_copy(update={
        "roof_entry_xy_mm": (round(hx, 1), round(hy, 1)), "roof_underside_z_mm": b.z_hdr, "obstacle_top_z_mm": top, "available_headroom_mm": round(b.z_hdr - top, 1),
        "bulkhead_beam_clearance_mm": round(hy - b.y_beam - B / 2 - (variant.dimensions.hose_od_mm + 24) / 2, 1)})
    opening = b.z_hdr
    clearance = base.clearance.model_copy(update={
        "front_aperture_height_mm": opening, "loading_margin_height_mm": opening - variant.dimensions.workpiece_thickness_mm,
        "notes": [f"Front opening {b.W:.0f}x{opening:.0f} mm.", f"Left opening {b.D - b.y_beam - BEAM_H / 2:.0f} mm, two doors.",
                  f"Rear opening {b.W - b.x_back - BEAM_H / 2:.0f} mm, two lift-off panels."]})
    design = DesignGraph(
        revision=hashlib.sha256(variant.model_dump_json(exclude={"measurements"}).encode()).hexdigest()[:12], variant=variant, nodes=list(b.nodes.values()),
        beams=b.beams, panels=o.panels, joints=o.joints, doors=o.doors, visual_parts=parts, hose=hose, clearance=clearance, total_mass_kg=round(mass, 2),
        center_of_mass_mm=com, connectors=o.connectors, fixings=o.fixings, mounts=o.mounts, machine=o.machine)  # type: ignore[arg-type]
    res = audit_plywood(design)
    return design.model_copy(update={"clearance": clearance.model_copy(update={
        "collision_pair_count": len(res.static_collisions) + len(res.swept_collisions), "collision_pairs": (res.static_collisions + res.swept_collisions)[:20],
        "swept_door_collision_free": not res.swept_collisions, "swept_collisions": res.swept_collisions[:20], "machine_conflicts": res.machine_conflicts,
        "seating_issues": res.unseated, "mounting_issues": res.unmounted, "fixing_issues": res.unfixed + res.unsupported})})


__all__ = ["cut_length_mm", "audit_plywood", "compile_plywood", "in_opening", "is_double", "is_plywood"]
