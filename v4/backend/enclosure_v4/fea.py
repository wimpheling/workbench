"""3D Semi-Rigid Frame + Shear Diaphragm + Plate Bending + Modal FEA Engine.

Units: mm, N, MPa (N/mm^2), mass in N*s^2/mm (= kg * 1e-3), g = 9810 mm/s^2.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from scipy import linalg, sparse
from scipy.sparse.linalg import eigsh

from .catalog import HINGES, PANELS, PINE_DENSITY, PROFILES, sheet_fastener
from .schema import (
    BeamMember,
    DesignGraph,
    DoorMechanism,
    DoorSagResult,
    FeaReport,
    JointConnection,
    JointLoadResult,
    LoadCaseResult,
    ModalMode,
    PanelElement,
    PanelFlexResult,
    UncertaintySensitivityItem,
)

G_MM_S2 = 9810.0


def _beam_rotation_matrix(
    pi: np.ndarray, pj: np.ndarray, roll_deg: float = 0.0
) -> tuple[np.ndarray, float]:
    """Build 3x3 direction-cosine matrix R (rows = local x, y, z axes in global coords)."""
    vec = pj - pi
    L = float(np.linalg.norm(vec))
    if L <= 1e-9:
        raise ValueError("Zero-length beam member")
    ex = vec / L

    world_z = np.array([0.0, 0.0, 1.0])
    world_y = np.array([0.0, 1.0, 0.0])
    if abs(float(np.dot(ex, world_z))) > 0.99:
        ey = np.cross(world_y, ex)
        if np.linalg.norm(ey) < 1e-6:
            ey = np.array([1.0, 0.0, 0.0])
        ey = ey / np.linalg.norm(ey)
        ez = np.cross(ex, ey)
    else:
        ey = np.cross(world_z, ex)
        ey = ey / np.linalg.norm(ey)
        ez = np.cross(ex, ey)

    if abs(roll_deg) > 1e-9:
        rad = math.radians(roll_deg)
        c, s = math.cos(rad), math.sin(rad)
        ey_r = c * ey + s * ez
        ez_r = -s * ey + c * ez
        ey, ez = ey_r, ez_r

    return np.vstack([ex, ey, ez]), L


def _bending_4x4_semirigid(
    E: float,
    inertia: float,
    G: float,
    A_s: float,
    L: float,
    k_i: float | None,
    k_j: float | None,
) -> np.ndarray:
    """Exact 4x4 Timoshenko bending stiffness [v_i, th_i, v_j, th_j] with semi-rigid end springs."""
    phi = 12.0 * E * inertia / (G * A_s * L * L) if (G * A_s > 0.0) else 0.0
    c = E * inertia / ((1.0 + phi) * L**3)
    k_rigid = c * np.array(
        [
            [12.0, 6.0 * L, -12.0, 6.0 * L],
            [6.0 * L, (4.0 + phi) * L * L, -6.0 * L, (2.0 - phi) * L * L],
            [-12.0, -6.0 * L, 12.0, -6.0 * L],
            [6.0 * L, (2.0 - phi) * L * L, -6.0 * L, (4.0 + phi) * L * L],
        ],
        dtype=float,
    )
    if k_i is None and k_j is None:
        return k_rigid

    has_i = k_i is not None
    has_j = k_j is not None
    n_int = int(has_i) + int(has_j)
    K_aug = np.zeros((4 + n_int, 4 + n_int), dtype=float)

    idx_th_i = 4 if has_i else 1
    idx_th_j = (5 if has_i else 4) if has_j else 3
    beam_map = [0, idx_th_i, 2, idx_th_j]
    for a in range(4):
        for b in range(4):
            K_aug[beam_map[a], beam_map[b]] += k_rigid[a, b]

    if has_i:
        assert k_i is not None
        K_aug[1, 1] += k_i
        K_aug[idx_th_i, idx_th_i] += k_i
        K_aug[1, idx_th_i] -= k_i
        K_aug[idx_th_i, 1] -= k_i
    if has_j:
        assert k_j is not None
        K_aug[3, 3] += k_j
        K_aug[idx_th_j, idx_th_j] += k_j
        K_aug[3, idx_th_j] -= k_j
        K_aug[idx_th_j, 3] -= k_j

    K_ee = K_aug[:4, :4]
    K_ei = K_aug[:4, 4:]
    K_ii = K_aug[4:, 4:]
    return K_ee - K_ei @ np.linalg.solve(K_ii, K_ei.T)


def local_beam_stiffness_12x12(
    E: float,
    G: float,
    A: float,
    Ix: float,
    Iy: float,
    J: float,
    L: float,
    k_rot_i: float | tuple[float, float, float] | None = None,
    k_rot_j: float | tuple[float, float, float] | None = None,
    shear_kappa: float = 0.45,
) -> np.ndarray:
    """12x12 3D Timoshenko beam stiffness with optional semi-rigid end springs.

    A scalar spring acts on both bending axes (torsion rigid). A tuple gives separate
    springs about local x (torsion), y and z, for connectors that are only stiff in-plane.
    """
    (tx_i, ty_i, tz_i) = k_rot_i if isinstance(k_rot_i, tuple) else (None, k_rot_i, k_rot_i)
    (tx_j, ty_j, tz_j) = k_rot_j if isinstance(k_rot_j, tuple) else (None, k_rot_j, k_rot_j)
    k_loc = np.zeros((12, 12), dtype=float)
    ea_l = E * A / L
    k_loc[0, 0] = k_loc[6, 6] = ea_l
    k_loc[0, 6] = k_loc[6, 0] = -ea_l

    gj_l = 1.0 / (L / (G * J) + sum(1.0 / k for k in (tx_i, tx_j) if k is not None))
    k_loc[3, 3] = k_loc[9, 9] = gj_l
    k_loc[3, 9] = k_loc[9, 3] = -gj_l

    A_s = A * shear_kappa

    k_xy = _bending_4x4_semirigid(E, Iy, G, A_s, L, tz_i, tz_j)
    xy_idx = [1, 5, 7, 11]
    for a in range(4):
        for b in range(4):
            k_loc[xy_idx[a], xy_idx[b]] += k_xy[a, b]

    k_xz = _bending_4x4_semirigid(E, Ix, G, A_s, L, ty_i, ty_j)
    xz_idx = [2, 4, 8, 10]
    signs = [1.0, -1.0, 1.0, -1.0]
    for a in range(4):
        for b in range(4):
            k_loc[xz_idx[a], xz_idx[b]] += signs[a] * signs[b] * k_xz[a, b]

    return k_loc


def _transform_12x12(R: np.ndarray) -> np.ndarray:
    T = np.zeros((12, 12), dtype=float)
    for blk in range(4):
        T[3 * blk : 3 * blk + 3, 3 * blk : 3 * blk + 3] = R
    return T


Scenario = Literal["conservative", "nominal", "rigid", "stiff"]
HOSE_SUPPORT_KG = 4.6  # boom, plates and the hose it carries
SEGMENTS = 4  # elements per member between design nodes


def _joint_spring_value(
    joint: JointConnection | None, scenario: Scenario, R: np.ndarray
) -> tuple[float, float, float] | None:
    """Joint rotational stiffness resolved onto the member's local x, y, z axes."""
    if joint is None or scenario == "rigid":
        return None
    r = joint.rotational_stiffness_nmm_per_rad
    k = {"conservative": r.min, "nominal": r.nominal, "stiff": r.max}[scenario]
    local = (R**2) @ (k * np.array(joint.axis_stiffness_factors))
    return (float(local[0]), float(local[1]), float(local[2]))


@dataclass(frozen=True)
class Segment:
    beam: BeamMember
    T: np.ndarray
    k_loc: np.ndarray
    dofs: list[int]
    length_mm: float
    joint_i: str | None
    joint_j: str | None


@dataclass(frozen=True)
class Sheet:
    """A screwed sheet: an in-plane body with 3 DOF tied to the bars through each fastener group."""

    panel_id: str
    base_dof: int
    ties: list[tuple[int, float, np.ndarray]]  # (frame node, spring N/mm, 2x9 relative-displacement map)
    axes: tuple[int, int]
    slip_load_n: float


@dataclass(frozen=True)
class FrameSystem:
    """Refined frame mesh. Design nodes keep indices 0..n-1; interior beam nodes follow."""

    K: np.ndarray
    M: np.ndarray
    node_idx: dict[str, int]
    xyz: np.ndarray
    beam_nodes: dict[str, list[int]]
    segments: list[Segment]
    fixed: list[int]
    free: np.ndarray
    chol: Any
    shear_panels: list[tuple[str, int, int, np.ndarray, float]]
    sheets: list[Sheet]


def _bar_id(beam_id: str) -> str:
    beam_id = beam_id.split("~")[0]  # "~n" marks FEA pieces of one real bar
    return "-".join(beam_id.split("-")[:3]) if beam_id.startswith(("rail-", "roof-bar-")) else beam_id


def _fastener_slip_modulus(density: float, scenario: Scenario, diameter: float = 6.0) -> float:
    """EC5 slip modulus of a fixing in panel material (N/mm), widened for clearance holes."""
    return density**1.5 * diameter / 23.0 * {"conservative": 0.35, "nominal": 1.0, "stiff": 2.0, "rigid": 2.0}[scenario]


# Wood glue along a sheet edge, per screw pitch: 45 mm wide batten, layer 0.5 mm thick with 100 MPa shear modulus.
# The scenarios differ in how much of the line actually bonded. All assumed.
GLUE_WIDTH_MM, GLUE_K = 45.0, 100.0 / 0.5  # mm, N/mm per mm2
GLUE_BONDED: dict[Scenario, float] = {"conservative": 0.3, "nominal": 0.7, "stiff": 1.0, "rigid": 1.0}
GLUE_SHEAR_MPA = 1.0  # limited by plywood rolling shear, not by the glue


def panel_racking_stiffness(
    G: float, t: float, width: float, height: float, scenario: Scenario, spacing: float | None, density: float,
    diameter: float = 6.0, k_fastener: float | None = None,
) -> float:
    """In-plane shear stiffness (N/mm) of one sheathing panel.

    With a known fixing schedule: panel shear in series with fastener slip, using the EC5
    slip modulus for a bolt in panel material (rho^1.5 d / 23). Without one, the legacy
    fixed fraction of the panel's own shear stiffness.
    """
    k_panel = G * t * width / height
    if spacing is None:
        return {"conservative": 0.18, "nominal": 0.35, "stiff": 0.50, "rigid": 0.65}[scenario] * k_panel
    k_ser = k_fastener or _fastener_slip_modulus(density, scenario, diameter)
    k_fast = width * k_ser / (2.0 * spacing * (1.0 + height / width))
    return 1.0 / (1.0 / k_panel + 1.0 / k_fast)


def _panel_cells(pnl: PanelElement, n: int = 10) -> np.ndarray:
    k = "xyz".index(pnl.normal_axis)
    axes = [i for i in range(3) if i != k]
    pts = np.tile(np.array(pnl.center_mm), (n * n, 1))
    frac = (np.arange(n) + 0.5) / n - 0.5
    u, v = np.meshgrid(frac, frac)
    pts[:, axes[0]] += u.ravel() * pnl.size_mm[axes[0]]
    pts[:, axes[1]] += v.ravel() * pnl.size_mm[axes[1]]
    return pts


def _support_nodes(pnl: PanelElement, xyz: np.ndarray) -> np.ndarray:
    """Mesh nodes of bars lying in the panel's plane and within its outline."""
    k = "xyz".index(pnl.normal_axis)
    c, half = np.array(pnl.center_mm), np.array(pnl.size_mm) / 2
    ok = np.abs(xyz[:, k] - c[k]) < 90.0
    for i in range(3):
        if i != k:
            ok &= np.abs(xyz[:, i] - c[i]) < half[i] + 45.0
    idx = np.flatnonzero(ok)
    return idx if len(idx) else np.array([int(np.argmin(np.linalg.norm(xyz - c, axis=1)))])


def _spread(pnl: PanelElement, xyz: np.ndarray) -> list[tuple[int, float]]:
    """Fraction of a uniform panel load reaching each supporting node (nearest-edge tributary)."""
    sup = _support_nodes(pnl, xyz)
    cells = _panel_cells(pnl)
    near = sup[np.argmin(np.linalg.norm(cells[:, None, :] - xyz[sup][None, :, :], axis=2), axis=1)]
    ids, counts = np.unique(near, return_counts=True)
    return [(int(i), float(n) / len(cells)) for i, n in zip(ids, counts, strict=True)]


_DOOR_SIDES = ("front-left", "front-right", "left-rear", "back-right")


def _door_support_nodes(design: DesignGraph, door: DoorMechanism, sys_nodes: dict[str, list[int]], xyz: np.ndarray) -> list[int]:
    """Post nodes nearest the outer hinges, or top-rail nodes under a sliding door's rollers."""
    c = np.array(door.hinge_pivot_mm)
    if door.mechanism == "sliding-exterior":
        pre = "rail-left-top" if door.side == "left-rear" else "rail-back-top"
        rail = [i for b, ns in sys_nodes.items() if b.startswith(pre) for i in ns]
        ax = 1 if door.side == "left-rear" else 0
        return [min(rail, key=lambda i: abs(xyz[i, ax] - (c[ax] + s * 0.3 * door.leaf_width_mm))) for s in (-1, 1)]
    # The post the hinges are screwed to is the one nearest the pivot.
    posts = [ns for b, ns in sys_nodes.items() if b.startswith("post-")]
    def away(ns: list[int]) -> float:
        return float(np.linalg.norm(xyz[ns[0], :2] - c[:2]))

    best = min(map(away, posts))
    post = [i for ns in posts if away(ns) < best + 1.0 for i in ns]  # a post may be split where ribs join it
    zs = door.hinge_z_stations_mm or [c[2] - door.leaf_height_mm * 0.4, c[2] + door.leaf_height_mm * 0.4]
    return [min(post, key=lambda i: abs(xyz[i, 2] - z)) for z in (min(zs), max(zs))]


def _assemble_frame_system(design: DesignGraph, scenario: Scenario) -> FrameSystem:
    """Assemble stiffness and lumped mass on a refined mesh, and factorise the free block."""
    node_idx = {n.id: i for i, n in enumerate(design.nodes)}
    coords = [np.array(n.xyz_mm, dtype=float) for n in design.nodes]
    joints = {j.id: j for j in design.joints}
    beam_nodes: dict[str, list[int]] = {}
    for bm in design.beams:
        pi, pj = coords[node_idx[bm.node_i]], coords[node_idx[bm.node_j]]
        inner = []
        for k in range(1, SEGMENTS):
            inner.append(len(coords))
            coords.append(pi + (pj - pi) * k / SEGMENTS)
        beam_nodes[bm.id] = [node_idx[bm.node_i], *inner, node_idx[bm.node_j]]
    xyz = np.array(coords)
    screwed = [f for f in design.fixings if f.clamps_part_id.startswith(("wall-", "roof-panel-"))]
    n_frame = 6 * len(xyz)
    ndof = n_frame + 3 * len(screwed)
    K = np.zeros((ndof, ndof))
    M = np.zeros((ndof, ndof))
    segments: list[Segment] = []

    for bm in design.beams:
        prof = PROFILES[bm.catalog_id]
        chain = beam_nodes[bm.id]
        for s_i, (a, b) in enumerate(zip(chain[:-1], chain[1:], strict=True)):
            R, L = _beam_rotation_matrix(xyz[a], xyz[b], bm.roll_deg)
            ji = bm.joint_i_id if s_i == 0 else None
            jj = bm.joint_j_id if s_i == SEGMENTS - 1 else None
            k_loc = local_beam_stiffness_12x12(
                E=prof.e_mpa, G=prof.g_mpa, A=prof.area_mm2, Ix=prof.ix_mm4, Iy=prof.iy_mm4, J=prof.j_mm4, L=L,
                k_rot_i=_joint_spring_value(joints.get(ji) if ji else None, scenario, R),
                k_rot_j=_joint_spring_value(joints.get(jj) if jj else None, scenario, R),
            )
            T = _transform_12x12(R)
            dofs = list(range(6 * a, 6 * a + 6)) + list(range(6 * b, 6 * b + 6))
            K[np.ix_(dofs, dofs)] += T.T @ k_loc @ T
            m_half = 0.5 * (L / 1000.0) * prof.mass_kg_per_m * 1e-3
            for e in (a, b):
                for k in range(3):
                    M[6 * e + k, 6 * e + k] += m_half
                    M[6 * e + 3 + k, 6 * e + 3 + k] += m_half * L * L / 24.0
            segments.append(Segment(bm, T, k_loc, dofs, L, ji, jj))

    spacing = {f.clamps_part_id: f.max_spacing_mm for f in design.fixings}
    shear: list[tuple[str, int, int, np.ndarray, float]] = []
    for pnl in design.panels:
        spec = PANELS[pnl.catalog_id]
        m_panel = pnl.size_mm[0] * pnl.size_mm[1] * pnl.size_mm[2] / 1e9 * spec.density_kg_per_m3 * 1e-3
        if pnl.assembly not in _DOOR_SIDES:
            for i, f in _spread(pnl, xyz):
                for k in range(3):
                    M[6 * i + k, 6 * i + k] += f * m_panel
        if pnl.structural_shear and len(pnl.corner_node_ids) == 4 and pnl.id not in spacing:
            c0, c1, c2, c3 = (node_idx[c] for c in pnl.corner_node_ids)
            width = float(np.linalg.norm(xyz[c1] - xyz[c0]))
            height = float(np.linalg.norm(xyz[c3] - xyz[c0]))
            if width > 10.0 and height > 10.0:
                k_shear = panel_racking_stiffness(
                    spec.g_mpa, pnl.thickness_mm, width, height, scenario, spacing.get(pnl.id), spec.density_kg_per_m3
                )
                cos_a = width / math.hypot(width, height)
                k_diag = k_shear / max(0.05, 2.0 * cos_a * cos_a)
                for ia, ib in ((c0, c2), (c1, c3)):
                    u = (xyz[ib] - xyz[ia]) / float(np.linalg.norm(xyz[ib] - xyz[ia]))
                    ke = k_diag * np.outer(u, u)
                    da, db = np.arange(6 * ia, 6 * ia + 3), np.arange(6 * ib, 6 * ib + 3)
                    K[np.ix_(da, da)] += ke
                    K[np.ix_(db, db)] += ke
                    K[np.ix_(da, db)] -= ke
                    K[np.ix_(db, da)] -= ke
                    shear.append((pnl.id, ia, ib, u, k_diag))

    sheets: list[Sheet] = []
    panels = {p.id: p for p in design.panels}
    for si, fg in enumerate(screwed):
        pnl = panels[fg.clamps_part_id]
        spec = PANELS[pnl.catalog_id]
        base = n_frame + 3 * si
        k_ax = "xyz".index(pnl.normal_axis)
        ax = [i for i in range(3) if i != k_ax]
        w, h = pnl.size_mm[ax[0]], pnl.size_mm[ax[1]]
        # Per-fastener spring, softened so the sheet's own shear flexibility is included.
        screw = sheet_fastener(fg.fastener_catalog_id)
        rho = math.sqrt(spec.density_kg_per_m3 * PINE_DENSITY) if screw.into_wood else spec.density_kg_per_m3
        k_ser, limit_n = _fastener_slip_modulus(rho, scenario, screw.diameter_mm), screw.slip_load_n
        if fg.glued:
            bond = GLUE_WIDTH_MM * fg.max_spacing_mm * GLUE_BONDED[scenario]
            k_ser, limit_n = max(k_ser, bond * GLUE_K), max(limit_n, bond * GLUE_SHEAR_MPA)
        ratio = panel_racking_stiffness(spec.g_mpa, pnl.thickness_mm, w, h, scenario, fg.max_spacing_mm, rho, screw.diameter_mm, k_ser) / (
            w * k_ser / (2.0 * fg.max_spacing_mm * (1.0 + h / w))
        )
        bars = np.array(sorted({i for bid, c in beam_nodes.items() if _bar_id(bid) in fg.into_part_ids for i in c}))
        count: dict[int, int] = {}
        for pt in fg.points_mm:
            i = int(bars[np.argmin(np.linalg.norm(xyz[bars] - np.array(pt), axis=1))])
            count[i] = count.get(i, 0) + 1
        ties: list[tuple[int, float, np.ndarray]] = []
        c0_xy = np.array(pnl.center_mm)[ax]
        for i, n in count.items():
            dx, dy = xyz[i, ax] - c0_xy
            B = np.zeros((2, 5))  # node u, node v, sheet u, sheet v, sheet rotation (scaled by 1000 mm)
            B[0] = (1, 0, -1, 0, dy / 1000.0)
            B[1] = (0, 1, 0, -1, -dx / 1000.0)
            kt = n * k_ser * ratio
            dofs = [6 * i + ax[0], 6 * i + ax[1], base, base + 1, base + 2]
            K[np.ix_(dofs, dofs)] += kt * B.T @ B
            ties.append((i, kt / n, B))
        for k in range(3):
            M[base + k, base + k] += 1e-9
        sheets.append(Sheet(pnl.id, base, ties, (ax[0], ax[1]), limit_n))

    for d in design.doors:
        for i in _door_support_nodes(design, d, beam_nodes, xyz):
            for k in range(3):
                M[6 * i + k, 6 * i + k] += 0.5 * (d.leaf_mass_kg + d.secondary_mass_kg) * 1e-3

    if design.variant.hose_system != "straight-placeholder":
        mids = [node_idx[n.id] for n in design.nodes if n.tag == "roof-bar-mid"]
        for i in mids:
            for k in range(3):
                M[6 * i + k, 6 * i + k] += HOSE_SUPPORT_KG / len(mids) * 1e-3

    fixed = _constrained_dofs(design, node_idx, beam_nodes, xyz)
    free = np.setdiff1d(np.arange(ndof), fixed)
    try:
        chol = linalg.cho_factor(K[np.ix_(free, free)])
    except linalg.LinAlgError as exc:
        raise ValueError(f"{design.variant.id}: frame is a mechanism (stiffness is not positive definite)") from exc
    return FrameSystem(K, M, node_idx, xyz, beam_nodes, segments, fixed, free, chol, shear, sheets)


def _constrained_dofs(
    design: DesignGraph, node_idx: dict[str, int], beam_nodes: dict[str, list[int]], xyz: np.ndarray
) -> list[int]:
    fixed: set[int] = set()
    for n in design.nodes:
        i = node_idx[n.id]
        if n.support == "fixed":
            fixed.update(range(6 * i, 6 * i + 6))
        elif n.support == "pinned":
            fixed.update((6 * i, 6 * i + 1, 6 * i + 2))
        elif n.support == "table-contact":
            fixed.add(6 * i + 2)
            if n.tag == "corner-base":
                fixed.update((6 * i, 6 * i + 1))
    # Bottom rails lie on the table along their whole length.
    for bid, chain in beam_nodes.items():
        if bid.startswith("rail-") and "-bot" in bid:
            fixed.update(6 * i + 2 for i in chain)
    if design.connectors:
        # Order-grade designs are held where their table brackets are, not at the bare corners.
        bottom = sorted({i for b, c in beam_nodes.items() if b.startswith("rail-") and "-bot" in b for i in c})
        for n in design.nodes:
            if n.tag == "corner-base":
                fixed.difference_update((6 * node_idx[n.id], 6 * node_idx[n.id] + 1))
        for p in design.visual_parts:
            if p.id.startswith("hw-table-anchor-"):
                i = min(bottom, key=lambda j: float(np.linalg.norm(xyz[j, :2] - np.array(p.center_mm[:2]))))
                fixed.update((6 * i, 6 * i + 1))
    return sorted(fixed)


def _gravity_load_vector(design: DesignGraph, fs: FrameSystem) -> np.ndarray:
    F = np.zeros(len(fs.K))
    for seg in fs.segments:
        w = seg.length_mm / 1000.0 * PROFILES[seg.beam.catalog_id].mass_kg_per_m * 9.81
        F[seg.dofs[2]] -= 0.5 * w
        F[seg.dofs[8]] -= 0.5 * w
    for pnl in design.panels:
        if pnl.assembly in _DOOR_SIDES:
            continue
        spec = PANELS[pnl.catalog_id]
        w = pnl.size_mm[0] * pnl.size_mm[1] * pnl.size_mm[2] / 1e9 * spec.density_kg_per_m3 * 9.81
        for i, f in _spread(pnl, fs.xyz):
            F[6 * i + 2] -= f * w
    for d in design.doors:
        w = (d.leaf_mass_kg + d.secondary_mass_kg) * 9.81
        for i in _door_support_nodes(design, d, fs.beam_nodes, fs.xyz):
            F[6 * i + 2] -= 0.5 * w
            if d.mechanism == "sliding-exterior":
                # The track hangs the door about 65 mm outboard of the rail axis.
                F[6 * i + (4 if d.side == "left-rear" else 3)] -= 0.5 * w * 65.0
    if design.variant.hose_system != "straight-placeholder":
        for i in _roof_mid(design, fs):
            F[6 * i + 2] -= HOSE_SUPPORT_KG * 9.81 / len(_roof_mid(design, fs))
    return F


def _roof_mid(design: DesignGraph, fs: FrameSystem) -> list[int]:
    ids = [fs.node_idx[n.id] for n in design.nodes if n.tag == "roof-bar-mid"]
    return ids or [fs.node_idx["N_FM_T"]]


def _open_door_loads(design: DesignGraph, fs: FrameSystem, F: np.ndarray, extra_n: dict[str, float] | None = None) -> None:
    """Hinge couple of each open swinging leaf, applied where its outer hinges are."""
    for d in design.doors:
        if d.mechanism not in ("swing", "bifold-track"):
            continue
        extra = (extra_n or {}).get(d.side, 0.0)
        m = (d.leaf_mass_kg + 0.55 * d.secondary_mass_kg) * 9.81 * d.leaf_width_mm / 2 + extra * (d.leaf_width_mm - 50.0)
        lo, hi = _door_support_nodes(design, d, fs.beam_nodes, fs.xyz)
        axis, sgn = {"front-left": (1, -1), "front-right": (1, -1), "left-rear": (0, -1), "back-right": (1, 1)}[d.side]
        h = m / max(100.0, fs.xyz[hi, 2] - fs.xyz[lo, 2])
        F[6 * hi + axis] += sgn * h
        F[6 * lo + axis] -= sgn * h
        F[6 * lo + 2] -= extra


def _suction_loads(design: DesignGraph, fs: FrameSystem, F: np.ndarray, pressure_pa: float) -> None:
    """Inward pressure on every roof, wall and door surface. A second layer shares the first one's load."""
    centre = fs.xyz.mean(axis=0)
    for pnl in design.panels:
        if pnl.assembly == "front-stops" or pnl.id.startswith(("trim-", "front-stop", "left-stop", "elec-", "liner-")):
            continue
        k = "xyz".index(pnl.normal_axis)
        area = float(np.prod([pnl.size_mm[i] for i in range(3) if i != k])) / 1e6
        sign = -1.0 if pnl.center_mm[k] > centre[k] else 1.0
        for i, f in _spread(pnl, fs.xyz):
            F[6 * i + k] += sign * f * pressure_pa * area


def _solve_load_case(
    case_id: str, name: str, description: str, design: DesignGraph,
    scenario: Literal["conservative", "nominal", "rigid"], fs: FrameSystem, F: np.ndarray,
) -> tuple[LoadCaseResult, float]:
    """Solve one load case and also return minimum column Euler buckling SF."""
    u = np.zeros(len(F))
    u[fs.free] = linalg.cho_solve(fs.chol, F[fs.free])
    R = fs.K @ u - F
    # Reactions exist only at supports; anything else is solver error.
    residual = float(np.abs(R[fs.free]).max()) / max(1.0, float(np.abs(F).max()))
    if residual > 1e-6 or not np.isfinite(u).all():
        raise ValueError(f"{design.variant.id}/{case_id}: equilibrium residual {residual:.2e}")
    react = np.zeros(len(F))
    react[fs.fixed] = R[fs.fixed]

    node_disps: dict[str, tuple[float, float, float]] = {}
    node_rots: dict[str, tuple[float, float, float]] = {}
    max_disp, max_disp_node, racking = 0.0, design.nodes[0].id, 0.0
    for n in design.nodes:
        i = fs.node_idx[n.id]
        ux, uy, uz, rx, ry, rz = (float(v) for v in u[6 * i:6 * i + 6])
        node_disps[n.id] = (round(ux, 4), round(uy, 4), round(uz, 4))
        node_rots[n.id] = (round(rx, 6), round(ry, 6), round(rz, 6))
        mag = math.sqrt(ux * ux + uy * uy + uz * uz)
        if mag > max_disp:
            max_disp, max_disp_node = mag, n.id
        if n.tag == "corner-top":
            racking = max(racking, math.hypot(ux, uy))
    beam_disp = np.linalg.norm(u[: 6 * len(fs.xyz)].reshape(-1, 6)[:, :3], axis=1)
    max_disp = max(max_disp, float(beam_disp.max()))
    hdr = [i for b, ns in fs.beam_nodes.items() if b.startswith("rail-front-top") for i in ns]
    front_sag = max(0.0, *(-float(u[6 * i + 2]) for i in hdr))
    roof = [i for b, ns in fs.beam_nodes.items() if b.startswith("roof-") for i in ns]
    roof_sag = max(0.0, *(-float(u[6 * i + 2]) for i in roof)) if roof else 0.0

    joints_by_id = {j.id: j for j in design.joints}
    max_stress = max_beam_util = max_joint_util = 0.0
    worst_joint_id = design.joints[0].id if design.joints else "none"
    beam_utils: dict[str, float] = {}
    joint_loads: list[JointLoadResult] = []
    min_buckling_sf = 25.0
    for seg in fs.segments:
        bm, prof = seg.beam, PROFILES[seg.beam.catalog_id]
        f = seg.k_loc @ (seg.T @ u[seg.dofs])
        n_comp = max(0.0, float(f[0]))
        if bm.id.startswith("post-") and n_comp > 1.0:
            p_cr = math.pi**2 * prof.e_mpa * min(prof.ix_mm4, prof.iy_mm4) / (1.2 * bm.length_mm) ** 2
            min_buckling_sf = min(min_buckling_sf, p_cr / n_comp)
        n_axial = max(abs(float(f[0])), abs(float(f[6])))
        m_y = max(abs(float(f[4])), abs(float(f[10])))
        m_z = max(abs(float(f[5])), abs(float(f[11])))
        sigma = n_axial / prof.area_mm2 + m_y * prof.height_mm / 2 / prof.ix_mm4 + m_z * prof.width_mm / 2 / prof.iy_mm4
        util = sigma / prof.yield_mpa
        beam_utils[bm.id] = max(beam_utils.get(bm.id, 0.0), round(util, 4))
        max_stress, max_beam_util = max(max_stress, sigma), max(max_beam_util, util)
        for jid, o in ((seg.joint_i, 0), (seg.joint_j, 6)):
            if not jid or jid not in joints_by_id:
                continue
            jt = joints_by_id[jid]
            low = scenario == "conservative"
            m_cap = jt.max_moment_nmm.min if low else jt.max_moment_nmm.nominal
            v_cap = jt.max_shear_n.min if low else jt.max_shear_n.nominal
            force = math.sqrt(sum(float(f[o + k]) ** 2 for k in range(3)))
            moment = f[o + 3:o + 6]
            # Capacity falls with stiffness off the connector planes.
            fac = np.maximum((seg.T[:3, :3] ** 2) @ np.array(jt.axis_stiffness_factors), 1e-9)
            m_util = float(np.sqrt(np.sum((moment / (m_cap * np.minimum(fac, 1.0))) ** 2)))
            if fac.min() > 0.999:  # legacy joints: bending only
                m_util = float(math.hypot(moment[1], moment[2])) / m_cap
            j_util = max(m_util, force / v_cap)
            joint_loads.append(JointLoadResult(
                joint_id=jid, catalog_id=jt.catalog_id, node_id=jt.node_id,
                moment_nm=round(float(np.linalg.norm(moment)) / 1000.0, 2), shear_n=round(force, 1), utilization=round(j_util, 4),
            ))
            if j_util > max_joint_util:
                max_joint_util, worst_joint_id = j_util, jid
    joint_loads.sort(key=lambda j: j.utilization, reverse=True)

    # Load on the worst single screw of each sheet.
    fast_util = 0.0
    for sh in fs.sheets:
        for i, k_one, B in sh.ties:
            rel = B @ np.array([u[6 * i + sh.axes[0]], u[6 * i + sh.axes[1]], *u[sh.base_dof:sh.base_dof + 3]])
            fast_util = max(fast_util, k_one * float(np.hypot(*rel)) / sh.slip_load_n)

    n6 = 6 * len(fs.xyz)
    rz = react[:n6].reshape(-1, 6)[:, 2]
    rh = react[:n6].reshape(-1, 6)[:, :2].sum(axis=0)
    return (
        LoadCaseResult(
            id=case_id, name=name, description=description, joint_stiffness_scenario=scenario,
            max_displacement_mm=round(max_disp, 3), max_displacement_node=max_disp_node,
            front_beam_sag_mm=round(front_sag, 3), roof_beam_sag_mm=round(roof_sag, 3), racking_drift_mm=round(racking, 3),
            max_beam_stress_mpa=round(max_stress, 2), max_beam_utilization=round(max_beam_util, 4),
            max_joint_utilization=round(max_joint_util, 4), worst_joint_id=worst_joint_id,
            panel_fastener_utilization=round(fast_util, 4),
            max_uplift_n=round(max(0.0, -float(rz.min())), 1), base_shear_n=round(float(np.hypot(*rh)), 1),
            equilibrium_residual=residual,
            node_displacements_mm=node_disps, node_rotations_rad=node_rots, beam_utilizations=beam_utils,
            top_joint_loads=joint_loads[:8],
        ),
        min_buckling_sf,
    )


def _compute_door_sag(
    design: DesignGraph,
    doors_open_lc: LoadCaseResult,
    hinge_bound: Literal["min", "nominal", "max"] = "min",
) -> list[DoorSagResult]:
    results: list[DoorSagResult] = []
    beams_by_id = {b.id: b for b in design.beams}
    joints_by_id = {j.id: j for j in design.joints}

    for d in design.doors:
        if d.mechanism in ("lift-off-framed", "lift-off-vhb", "lift-off-hatch", "sliding-exterior"):
            results.append(
                DoorSagResult(
                    door_id=d.id,
                    mechanism=d.mechanism,
                    leaf_mass_kg=d.leaf_mass_kg,
                    open_tip_sag_mm=0.0,
                    closed_hinge_moment_nm=0.0,
                    hinge_load_utilization=0.0,
                    header_twist_deflection_mm=0.0,
                )
            )
            continue

        hinge = HINGES[d.hinge_catalog_id]
        if d.mechanism == "bifold-track":
            eff_mass = d.leaf_mass_kg + 0.55 * d.secondary_mass_kg
            eff_arm_mm = (
                d.leaf_mass_kg * (d.leaf_width_mm / 2.0)
                + 0.55 * d.secondary_mass_kg * (d.leaf_width_mm + 0.35 * d.secondary_width_mm)
            ) / max(0.01, eff_mass)
            frame_hinges = max(2, d.hinge_count // 2)
        else:
            eff_mass = d.leaf_mass_kg
            eff_arm_mm = d.leaf_width_mm / 2.0
            frame_hinges = max(2, d.hinge_count)

        w_n = eff_mass * 9.81
        moment_nmm = w_n * eff_arm_mm
        moment_nm = moment_nmm / 1000.0

        h_span = (
            max(d.hinge_z_stations_mm) - min(d.hinge_z_stations_mm)
            if len(d.hinge_z_stations_mm) >= 2
            else max(250.0, d.leaf_height_mm - 160.0)
        )
        radial_force = moment_nmm / h_span
        axial_force = w_n / frame_hinges

        util_rad = radial_force / hinge.max_radial_load_n.min
        util_ax = axial_force / hinge.max_axial_load_n.min
        hinge_util = math.hypot(util_rad, util_ax)

        k_hinge_base = getattr(hinge.rotational_sag_stiffness_nmm_per_rad, hinge_bound)
        k_hinge_eff = k_hinge_base * (frame_hinges / 2.0)
        theta_hinge = moment_nmm / k_hinge_eff
        sag_hinge = theta_hinge * d.leaf_width_mm

        post_top_id = {
            "front-left": "N_FL_T",
            "front-right": "N_FR_T",
            "left-rear": "N_RL_T",
            "back-right": "N_RR_T",
        }[d.side]
        dx, dy, _dz = doors_open_lc.node_displacements_mm.get(post_top_id, (0.0, 0.0, 0.0))
        post_lean_rad = math.hypot(dx, dy) / max(1.0, design.variant.dimensions.height_mm)
        sag_post = post_lean_rad * d.leaf_width_mm

        door_frame_sag = 0.00018 * moment_nm * (d.leaf_width_mm / max(200.0, d.leaf_height_mm))

        header_twist_mm = 0.0
        if d.mechanism == "bifold-track" and d.guide_header_member_id:
            guide_side_force = 45.0 + 0.45 * d.secondary_mass_kg * 9.81
            torque_nmm = guide_side_force * max(15.0, d.guide_rail_eccentricity_mm)
            hdr = beams_by_id.get(d.guide_header_member_id)
            if hdr:
                prof = PROFILES[hdr.catalog_id]
                delta_bend = guide_side_force * (hdr.length_mm**3) / (48.0 * prof.e_mpa * prof.iy_mm4)
                theta_torsion = torque_nmm * (hdr.length_mm / 4.0) / (prof.g_mpa * prof.j_mm4)
                adapter_roll = 0.0
                if hdr.catalog_id == "AST03003004":
                    ad_j = joints_by_id.get(f"J_{d.id}_adapter")
                    k_ad = ad_j.rotational_stiffness_nmm_per_rad.min if ad_j else 4.5e5
                    adapter_roll = (torque_nmm / k_ad) * 36.0
                header_twist_mm = delta_bend + theta_torsion * 36.0 + adapter_roll

        total_sag = sag_hinge + sag_post + door_frame_sag + 0.5 * header_twist_mm
        results.append(
            DoorSagResult(
                door_id=d.id,
                mechanism=d.mechanism,
                leaf_mass_kg=round(eff_mass, 2),
                open_tip_sag_mm=round(total_sag, 2),
                closed_hinge_moment_nm=round(moment_nm, 2),
                hinge_load_utilization=round(hinge_util, 3),
                header_twist_deflection_mm=round(header_twist_mm, 2),
            )
        )
    return results


def _compute_panel_flex(design: DesignGraph) -> list[PanelFlexResult]:
    """Kirchhoff rectangular plate bending under gravity, live load, and -400 Pa vacuum suction."""
    results: list[PanelFlexResult] = []
    for pnl in design.panels:
        if pnl.assembly not in ("roof", "front-left", "front-right"):
            continue
        spec = PANELS[pnl.catalog_id]
        dims = sorted(pnl.size_mm)
        t, a, b = dims[0], dims[1], dims[2]
        ratio = b / max(1.0, a)

        if ratio <= 1.0:
            alpha, beta = 0.00406, 0.2874
        elif ratio <= 1.5:
            f = (ratio - 1.0) / 0.5
            alpha = 0.00406 + f * (0.00772 - 0.00406)
            beta = 0.2874 + f * (0.4872 - 0.2874)
        elif ratio <= 2.0:
            f = (ratio - 1.5) / 0.5
            alpha = 0.00772 + f * (0.01013 - 0.00772)
            beta = 0.4872 + f * (0.6102 - 0.4872)
        else:
            alpha, beta = 0.01302, 0.7500

        D_plate = spec.e_mpa * (t**3) / (12.0 * (1.0 - spec.poisson**2))
        q_grav = (
            (spec.density_kg_per_m3 * 9.81 * (t / 1000.0)) / 1e6
            if pnl.normal_axis == "z"
            else 0.0
        )
        live_force_n = 150.0 if pnl.assembly == "roof" else 50.0
        q_live = live_force_n / max(1.0, a * b)
        # -400 Pa negative vacuum pressure = 4e-4 N/mm^2 = 0.0004 MPa
        q_vac = 0.0004

        w_grav = alpha * q_grav * (a**4) / D_plate
        w_live = alpha * (q_grav + q_live) * (a**4) / D_plate
        w_vac = alpha * (q_grav + q_vac) * (a**4) / D_plate
        q_gov = max(q_grav + q_live, q_grav + q_vac)
        sigma_max = beta * q_gov * (a**2) / (t**2)
        util = sigma_max / spec.allowable_stress_mpa

        results.append(
            PanelFlexResult(
                panel_id=pnl.id,
                assembly=pnl.assembly,
                span_short_mm=round(a, 1),
                span_long_mm=round(b, 1),
                thickness_mm=t,
                gravity_sag_mm=round(w_grav, 3),
                live_load_sag_mm=round(w_live, 3),
                vacuum_400pa_sag_mm=round(w_vac, 3),
                max_stress_mpa=round(sigma_max, 2),
                utilization=round(util, 4),
            )
        )
    return results


def plate_large_deflection(
    q: float, a: float, b: float, t: float, e: float, nu: float
) -> tuple[float, float, float]:
    """Simply supported plate with edges free to pull in: one-term von Karman solution.

    Returns centre deflection, peak bending + membrane stress, and total shortening of the
    short span. Matters once deflection passes about half the thickness, where the linear
    formula badly overstates sag.
    """
    al, be = math.pi / a, math.pi / b
    d = e * t**3 / (12 * (1 - nu**2))
    k1 = d * (al**2 + be**2) ** 2
    k3 = e * t * (al**4 + be**4) / 16
    rhs = 16 * q / math.pi**2
    # Depressed cubic with positive coefficients: exactly one real root.
    p_, q_ = k1 / k3, rhs / k3
    r = math.sqrt(q_**2 / 4 + p_**3 / 27)
    # Second cube root via its product, which avoids cancellation for stiff plates.
    c1 = (q_ / 2 + r) ** (1 / 3)
    w = c1 - p_ / (3 * c1)
    s_bend = e * t / (2 * (1 - nu**2)) * max(al**2 + nu * be**2, be**2 + nu * al**2) * w
    s_memb = e * al**2 * w**2 / 8
    return w, s_bend + s_memb, math.pi**2 * w**2 / (4 * a)


def _compute_order_panel_flex(design: DesignGraph, suction_pa: float) -> list[PanelFlexResult]:
    out: list[PanelFlexResult] = []
    for pnl in design.panels:
        if not (pnl.id.startswith(("roof-panel-", "wall-", "hatch-")) or pnl.id.endswith("-glazing")):
            continue
        spec = PANELS[pnl.catalog_id]
        t, a, b = sorted(pnl.size_mm)
        if pnl.free_span_mm:
            a, b = sorted(pnl.free_span_mm)
        q_g = spec.density_kg_per_m3 * 9.81e-9 * t if pnl.normal_axis == "z" else 0.0
        q_live = (150.0 if pnl.normal_axis == "z" else 50.0) / (a * b)

        def solve(q: float) -> tuple[float, float, float]:
            return plate_large_deflection(q, a, b, t, spec.e_mpa, spec.poisson) if q > 0 else (0.0, 0.0, 0.0)

        g, live = solve(q_g), solve(q_g + q_live)
        normal, fault = solve(q_g + 4e-4), solve(q_g + suction_pa * 1e-6)
        stress = max(live[1], fault[1])
        out.append(PanelFlexResult(
            panel_id=pnl.id, assembly=pnl.assembly, span_short_mm=round(a, 1), span_long_mm=round(b, 1), thickness_mm=t,
            gravity_sag_mm=round(g[0], 3), live_load_sag_mm=round(live[0], 3), vacuum_400pa_sag_mm=round(normal[0], 3),
            fault_pressure_pa=round(suction_pa, 1), edge_pull_in_mm=round(fault[2], 3),
            max_stress_mpa=round(stress, 2), utilization=round(stress / spec.allowable_stress_mpa, 4),
        ))
    return out


def _modal_analysis(design: DesignGraph, fs: FrameSystem) -> list[ModalMode]:
    """Solve lowest two 3D vibration modes and return normalized 3D eigenvectors."""
    free, node_idx = fs.free, fs.node_idx
    K_ff = sparse.csc_matrix(fs.K[np.ix_(free, free)])
    M_ff = sparse.csc_matrix(fs.M[np.ix_(free, free)])
    evals, evecs = eigsh(K_ff, k=6, M=M_ff, sigma=0.0, which="LM", v0=np.ones(len(free)))
    order = np.argsort(evals)
    evals, evecs = evals[order], evecs[:, order]

    modes: list[ModalMode] = []
    for k in range(len(evals)):
        ev = float(evals[k])
        if ev <= 1e-3:
            continue
        freq = math.sqrt(ev) / (2.0 * math.pi)
        full_v = np.zeros(fs.K.shape[0], dtype=float)
        full_v[free] = evecs[:, k]

        # Extract translational mode shape normalized to max nodal displacement = 1.0
        raw_map: dict[str, tuple[float, float, float]] = {}
        max_mag = 1e-9
        sx, sy, sz = 0.0, 0.0, 0.0
        for n in design.nodes:
            i = node_idx[n.id]
            vx, vy, vz = float(full_v[6 * i]), float(full_v[6 * i + 1]), float(full_v[6 * i + 2])
            mag = math.sqrt(vx * vx + vy * vy + vz * vz)
            max_mag = max(max_mag, mag)
            sx += abs(vx)
            sy += abs(vy)
            sz += abs(vz)
            raw_map[n.id] = (vx, vy, vz)

        norm_map = {
            nid: (round(v[0] / max_mag, 4), round(v[1] / max_mag, 4), round(v[2] / max_mag, 4))
            for nid, v in raw_map.items()
        }
        if sz >= sx and sz >= sy:
            dom: Literal["X", "Y", "Z", "torsion"] = "Z"
        elif sx > sy * 1.4:
            dom = "X"
        elif sy > sx * 1.4:
            dom = "Y"
        else:
            dom = "torsion"

        modes.append(
            ModalMode(
                mode_index=len(modes) + 1,
                freq_hz=round(freq, 2),
                dominant_axis=dom,
                node_mode_shape=norm_map,
            )
        )
        if len(modes) >= 2:
            break
    return modes


def run_fea(design: DesignGraph, suction_pa: float = 400.0) -> FeaReport:
    """Run full 3D structural FEA, sensitivity sweeps, door sag, plate bending & modal analysis."""
    t0 = time.perf_counter()

    fs_cons = _assemble_frame_system(design, "conservative")
    fs_nom = _assemble_frame_system(design, "nominal")
    fs_stiff = _assemble_frame_system(design, "stiff")
    node_idx = fs_cons.node_idx
    F_grav = _gravity_load_vector(design, fs_cons)

    # 200 N of live load: 120 N leaning on the front header, 80 N on the roof beam.
    F_live = F_grav.copy()
    F_live[6 * node_idx["N_FM_T"] + 2] -= 120.0
    for i in _roof_mid(design, fs_cons):
        F_live[6 * i + 2] -= 80.0 / len(_roof_mid(design, fs_cons))

    # Gravity + 150 N horizontal diagonal push at the front-left top corner.
    F_rack = F_grav.copy()
    F_rack[6 * node_idx["N_FL_T"] + 0] += 106.0
    F_rack[6 * node_idx["N_FL_T"] + 1] += 106.0

    F_doors = F_grav.copy()
    _open_door_loads(design, fs_cons, F_doors)
    F_abuse = F_grav.copy()
    _open_door_loads(design, fs_cons, F_abuse, {"front-left": 100.0})

    F_vac = F_grav.copy()
    _suction_loads(design, fs_cons, F_vac, suction_pa)

    lc_live_cons, b1 = _solve_load_case(
        "gravity-roof-live-conservative",
        "Gravity + 200 N Roof Live (Conservative Joints)",
        "Dead load of frame/panels/doors + 200 N live load on front header & roof with lower-bound joint stiffness.",
        design, "conservative", fs_cons, F_live,
    )
    lc_live_nom, b2 = _solve_load_case(
        "gravity-roof-live-nominal",
        "Gravity + 200 N Roof Live (Nominal Joints)",
        "Same gravity + 200 N roof live load with nominal joint stiffness.",
        design, "nominal", fs_nom, F_live,
    )
    lc_rack_cons, b3 = _solve_load_case(
        "lateral-racking-conservative",
        "150 N Lateral Racking Push (Conservative Joints)",
        "150 N diagonal push at front-left top corner (simulating accidental bump / CNC gantry inertia) with conservative joint & shear stiffness.",
        design, "conservative", fs_cons, F_rack,
    )
    lc_rack_nom, b4 = _solve_load_case(
        "lateral-racking-nominal",
        "150 N Lateral Racking Push (Nominal Joints)",
        "Same 150 N diagonal racking push with nominal joint & shear-wall stiffness.",
        design, "nominal", fs_nom, F_rack,
    )
    lc_doors_cons, b5 = _solve_load_case(
        "doors-open-cantilever-conservative",
        "All Doors Open 90° Cantilever (Conservative Joints)",
        "Gravity + cantilever bending/lean on corner posts with all hinged doors swung open.",
        design, "conservative", fs_cons, F_doors,
    )
    lc_abuse_cons, b6 = _solve_load_case(
        "door-handle-abuse-100n",
        "Open Door Handle Lean +100 N (Conservative Joints)",
        "Abuse test: 100 N downward force applied to open front-left door handle.",
        design, "conservative", fs_cons, F_abuse,
    )
    lc_vac_cons, b7 = _solve_load_case(
        "vacuum-suction-400pa",
        f"Vacuum -{suction_pa:.0f} Pa Negative Pressure (Blocked Inlet)",
        f"{suction_pa:.0f} Pa suction pulling every roof, wall and door panel inward (blocked inlet).",
        design, "conservative", fs_cons, F_vac,
    )

    # Extra stiff-bound racking solve for uncertainty sensitivity table
    lc_rack_stiff, _ = _solve_load_case(
        "lateral-racking-stiff-internal",
        "", "", design, "nominal", fs_stiff, F_rack
    )

    load_cases = [
        lc_live_cons,
        lc_live_nom,
        lc_rack_cons,
        lc_rack_nom,
        lc_doors_cons,
        lc_abuse_cons,
        lc_vac_cons,
    ]
    door_sag = _compute_door_sag(design, lc_doors_cons, "min")
    door_sag_nom = _compute_door_sag(design, lc_doors_cons, "nominal")
    door_sag_max = _compute_door_sag(design, lc_doors_cons, "max")

    panel_flex = (
        _compute_order_panel_flex(design, suction_pa)
        if design.variant.detail_level == "order"
        else _compute_panel_flex(design)
    )
    modal_modes = _modal_analysis(design, fs_cons)
    f1 = modal_modes[0].freq_hz if len(modal_modes) >= 1 else 0.0
    f2 = modal_modes[1].freq_hz if len(modal_modes) >= 2 else f1

    worst_door_sag = max((d.open_tip_sag_mm for d in door_sag), default=0.0)
    worst_door_sag_nom = max((d.open_tip_sag_mm for d in door_sag_nom), default=0.0)
    worst_door_sag_stiff = max((d.open_tip_sag_mm for d in door_sag_max), default=0.0)

    worst_hinge_util = max((d.hinge_load_utilization for d in door_sag), default=0.0)
    # Safety factor evaluated over normal operating load cases (exclude abuse case from nominal SF)
    normal_lcs = [lc_live_cons, lc_live_nom, lc_rack_cons, lc_rack_nom, lc_doors_cons, lc_vac_cons]
    worst_joint_util = max(lc.max_joint_utilization for lc in normal_lcs)
    worst_beam_util = max(lc.max_beam_utilization for lc in normal_lcs)
    worst_panel_sag = max((p.live_load_sag_mm for p in panel_flex), default=0.0)
    worst_vac_panel_sag = max((p.vacuum_400pa_sag_mm for p in panel_flex), default=0.0)
    worst_panel_util = max((p.utilization for p in panel_flex), default=0.0)
    min_buckling = round(min(25.0, b1, b2, b3, b4, b5, b6, b7), 1)

    peak_util = max(0.01, worst_joint_util, worst_beam_util, worst_hinge_util, worst_panel_util)
    safety_factor = round(min(25.0, 1.0 / peak_util), 2)

    # Uncertainty sensitivity summary for unconfirmed physical inputs
    hose_margin_nom = design.hose.available_headroom_mm - design.hose.required_loop_height_mm
    hose_margin_low_obs = hose_margin_nom + 20.0   # machine top 580 mm
    hose_margin_high_obs = hose_margin_nom - 50.0  # machine top 650 mm

    sensitivity = [
        UncertaintySensitivityItem(
            assumption="Corner bracket / shear-fastener rotational stiffness",
            metric="150 N Racking Drift",
            unit="mm",
            low_label="Loose/conservative",
            high_label="Tight/max preload",
            low_value=lc_rack_cons.racking_drift_mm,
            nominal_value=lc_rack_nom.racking_drift_mm,
            high_value=lc_rack_stiff.racking_drift_mm,
            limit=3.5,
            changes_pass_fail=(lc_rack_cons.racking_drift_mm > 3.5) != (lc_rack_stiff.racking_drift_mm > 3.5),
        ),
        UncertaintySensitivityItem(
            assumption="Hinge rotational couple stiffness",
            metric="Open Door Tip Sag",
            unit="mm",
            low_label="Lower bound",
            high_label="Upper bound",
            low_value=round(worst_door_sag, 2),
            nominal_value=round(worst_door_sag_nom, 2),
            high_value=round(worst_door_sag_stiff, 2),
            limit=3.5,
            changes_pass_fail=(worst_door_sag > 3.5) != (worst_door_sag_stiff > 3.5),
        ),
        UncertaintySensitivityItem(
            assumption="Unmeasured Shapeoko 5 Pro Z-home obstacle height (580–650 mm)",
            metric="Hose Headroom Margin",
            unit="mm",
            low_label="580 mm obstacle",
            high_label="650 mm obstacle",
            low_value=round(hose_margin_low_obs, 1),
            nominal_value=round(hose_margin_nom, 1),
            high_value=round(hose_margin_high_obs, 1),
            limit=0.0,
            changes_pass_fail=(hose_margin_low_obs >= 0.0) != (hose_margin_high_obs >= 0.0),
        ),
    ]

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    return FeaReport(
        solve_time_ms=elapsed_ms,
        load_cases=load_cases,
        door_sag=door_sag,
        panel_flex=panel_flex,
        modal_modes=modal_modes,
        sensitivity=sensitivity,
        first_modal_freq_hz=f1,
        second_modal_freq_hz=f2,
        conservative_max_racking_mm=lc_rack_cons.racking_drift_mm,
        nominal_max_racking_mm=lc_rack_nom.racking_drift_mm,
        conservative_front_sag_mm=lc_live_cons.front_beam_sag_mm,
        nominal_front_sag_mm=lc_live_nom.front_beam_sag_mm,
        vacuum_400pa_max_panel_sag_mm=round(worst_vac_panel_sag, 2),
        min_column_buckling_sf=min_buckling,
        worst_door_sag_mm=round(worst_door_sag, 2),
        worst_hinge_utilization=round(worst_hinge_util, 3),
        worst_joint_utilization=round(worst_joint_util, 3),
        worst_beam_utilization=round(worst_beam_util, 3),
        worst_panel_sag_mm=round(worst_panel_sag, 2),
        structural_safety_factor=safety_factor,
    )
