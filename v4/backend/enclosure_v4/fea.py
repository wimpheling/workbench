"""3D Semi-Rigid Frame + Shear Diaphragm + Plate Bending + Modal FEA Engine.

Units: mm, N, MPa (N/mm^2), mass in N*s^2/mm (= kg * 1e-3), g = 9810 mm/s^2.
"""

from __future__ import annotations

import math
import time
from typing import Literal

import numpy as np
from scipy import linalg

from .catalog import HINGES, PANELS, PROFILES
from .schema import (
    BeamMember,
    DesignGraph,
    DoorSagResult,
    FeaReport,
    JointConnection,
    JointLoadResult,
    LoadCaseResult,
    ModalMode,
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
    k_rot_i: float | None = None,
    k_rot_j: float | None = None,
    shear_kappa: float = 0.45,
) -> np.ndarray:
    """12x12 3D Timoshenko beam stiffness with optional semi-rigid bending springs."""
    k_loc = np.zeros((12, 12), dtype=float)
    ea_l = E * A / L
    k_loc[0, 0] = k_loc[6, 6] = ea_l
    k_loc[0, 6] = k_loc[6, 0] = -ea_l

    gj_l = G * J / L
    k_loc[3, 3] = k_loc[9, 9] = gj_l
    k_loc[3, 9] = k_loc[9, 3] = -gj_l

    A_s = A * shear_kappa

    k_xy = _bending_4x4_semirigid(E, Iy, G, A_s, L, k_rot_i, k_rot_j)
    xy_idx = [1, 5, 7, 11]
    for a in range(4):
        for b in range(4):
            k_loc[xy_idx[a], xy_idx[b]] += k_xy[a, b]

    k_xz = _bending_4x4_semirigid(E, Ix, G, A_s, L, k_rot_i, k_rot_j)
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


def _joint_spring_value(
    joint: JointConnection | None,
    scenario: Literal["conservative", "nominal", "rigid", "stiff"],
) -> float | None:
    if joint is None or scenario == "rigid":
        return None
    if scenario == "conservative":
        return joint.rotational_stiffness_nmm_per_rad.min
    if scenario == "stiff":
        return joint.rotational_stiffness_nmm_per_rad.max
    return joint.rotational_stiffness_nmm_per_rad.nominal


def _assemble_frame_system(
    design: DesignGraph,
    scenario: Literal["conservative", "nominal", "rigid", "stiff"],
) -> tuple[
    np.ndarray,
    np.ndarray,
    dict[str, int],
    list[tuple[BeamMember, np.ndarray, np.ndarray, float, float | None, float | None]],
]:
    """Assemble global K (stiffness) and M (lumped mass, N*s^2/mm) matrices."""
    node_idx = {n.id: idx for idx, n in enumerate(design.nodes)}
    node_xyz = {n.id: np.array(n.xyz_mm, dtype=float) for n in design.nodes}
    joints_by_id = {j.id: j for j in design.joints}

    ndof = 6 * len(design.nodes)
    K = np.zeros((ndof, ndof), dtype=float)
    M = np.zeros((ndof, ndof), dtype=float)
    beam_cache: list[tuple[BeamMember, np.ndarray, np.ndarray, float, float | None, float | None]] = []

    for bm in design.beams:
        prof = PROFILES[bm.catalog_id]
        pi = node_xyz[bm.node_i]
        pj = node_xyz[bm.node_j]
        R, L = _beam_rotation_matrix(pi, pj, bm.roll_deg)

        ji = joints_by_id.get(bm.joint_i_id) if bm.joint_i_id else None
        jj = joints_by_id.get(bm.joint_j_id) if bm.joint_j_id else None
        ki = _joint_spring_value(ji, scenario)
        kj = _joint_spring_value(jj, scenario)

        k_loc = local_beam_stiffness_12x12(
            E=prof.e_mpa,
            G=prof.g_mpa,
            A=prof.area_mm2,
            Ix=prof.ix_mm4,
            Iy=prof.iy_mm4,
            J=prof.j_mm4,
            L=L,
            k_rot_i=ki,
            k_rot_j=kj,
        )
        T = _transform_12x12(R)
        k_glob = T.T @ k_loc @ T

        ii = node_idx[bm.node_i]
        jj_idx = node_idx[bm.node_j]
        dofs = list(range(6 * ii, 6 * ii + 6)) + list(range(6 * jj_idx, 6 * jj_idx + 6))
        K[np.ix_(dofs, dofs)] += k_glob

        m_half = 0.5 * (L / 1000.0) * prof.mass_kg_per_m * 1e-3
        rot_inertia = m_half * (L * L / 24.0)
        for end_i in (ii, jj_idx):
            for a in range(3):
                M[6 * end_i + a, 6 * end_i + a] += m_half
            for a in range(3, 6):
                M[6 * end_i + a, 6 * end_i + a] += rot_inertia

        beam_cache.append((bm, T, k_loc, L, ki, kj))

    slip_factor = {
        "conservative": 0.18,
        "nominal": 0.35,
        "stiff": 0.50,
        "rigid": 0.65,
    }[scenario]

    for pnl in design.panels:
        spec = PANELS[pnl.catalog_id]
        vol_m3 = (pnl.size_mm[0] * pnl.size_mm[1] * pnl.size_mm[2]) / 1e9
        m_panel = vol_m3 * spec.density_kg_per_m3 * 1e-3

        if pnl.corner_node_ids:
            m_each = m_panel / len(pnl.corner_node_ids)
            for nid in pnl.corner_node_ids:
                ni = node_idx[nid]
                for a in range(3):
                    M[6 * ni + a, 6 * ni + a] += m_each
        elif pnl.assembly == "roof":
            top_nodes = [n.id for n in design.nodes if n.xyz_mm[2] > design.variant.dimensions.height_mm * 0.8]
            m_each = m_panel / max(1, len(top_nodes))
            for nid in top_nodes:
                ni = node_idx[nid]
                for a in range(3):
                    M[6 * ni + a, 6 * ni + a] += m_each

        if pnl.structural_shear and len(pnl.corner_node_ids) == 4:
            c0, c1, c2, c3 = pnl.corner_node_ids
            p0, p1, _p2, p3 = node_xyz[c0], node_xyz[c1], node_xyz[c2], node_xyz[c3]
            width = float(np.linalg.norm(p1 - p0))
            height = float(np.linalg.norm(p3 - p0))
            if width > 10.0 and height > 10.0:
                k_shear = slip_factor * spec.g_mpa * pnl.thickness_mm * width / height
                diag_len = math.hypot(width, height)
                cos_a = width / diag_len
                k_diag = k_shear / max(0.05, 2.0 * cos_a * cos_a)
                for na, nb in ((c0, c2), (c1, c3)):
                    pa, pb = node_xyz[na], node_xyz[nb]
                    dvec = pb - pa
                    dlen = float(np.linalg.norm(dvec))
                    u = dvec / dlen
                    ke = k_diag * np.outer(u, u)
                    ia, ib = node_idx[na], node_idx[nb]
                    da = list(range(6 * ia, 6 * ia + 3))
                    db = list(range(6 * ib, 6 * ib + 3))
                    K[np.ix_(da, da)] += ke
                    K[np.ix_(db, db)] += ke
                    K[np.ix_(da, db)] -= ke
                    K[np.ix_(db, da)] -= ke

    for d in design.doors:
        m_door = (d.leaf_mass_kg + d.secondary_mass_kg) * 1e-3
        target_nodes = {
            "front-left": ["N_FL_B", "N_FL_T"],
            "front-right": ["N_FR_B", "N_FR_T"],
            "left-rear": ["N_RL_B", "N_RL_T"],
            "back-right": ["N_RR_B", "N_RR_T"],
        }[d.side]
        for nid in target_nodes:
            ni = node_idx[nid]
            for a in range(3):
                M[6 * ni + a, 6 * ni + a] += 0.5 * m_door

    return K, M, node_idx, beam_cache


def _constrained_dofs(design: DesignGraph, node_idx: dict[str, int]) -> list[int]:
    fixed: list[int] = []
    for n in design.nodes:
        i = node_idx[n.id]
        if n.support == "fixed":
            fixed.extend(range(6 * i, 6 * i + 6))
        elif n.support == "pinned":
            fixed.extend([6 * i, 6 * i + 1, 6 * i + 2])
        elif n.support == "table-contact":
            fixed.append(6 * i + 2)
            if n.tag == "corner-base":
                fixed.extend([6 * i, 6 * i + 1])
    return sorted(set(fixed))


def _gravity_load_vector(design: DesignGraph, node_idx: dict[str, int]) -> np.ndarray:
    F = np.zeros(6 * len(design.nodes), dtype=float)
    for bm in design.beams:
        prof = PROFILES[bm.catalog_id]
        w_n = (bm.length_mm / 1000.0) * prof.mass_kg_per_m * 9.81
        F[6 * node_idx[bm.node_i] + 2] -= 0.5 * w_n
        F[6 * node_idx[bm.node_j] + 2] -= 0.5 * w_n

    top_nodes = [n.id for n in design.nodes if n.xyz_mm[2] > design.variant.dimensions.height_mm * 0.8]
    for pnl in design.panels:
        if pnl.assembly == "roof":
            spec = PANELS[pnl.catalog_id]
            vol_m3 = (pnl.size_mm[0] * pnl.size_mm[1] * pnl.size_mm[2]) / 1e9
            w_n = vol_m3 * spec.density_kg_per_m3 * 9.81
            for nid in top_nodes:
                F[6 * node_idx[nid] + 2] -= w_n / max(1, len(top_nodes))
        elif pnl.corner_node_ids:
            spec = PANELS[pnl.catalog_id]
            vol_m3 = (pnl.size_mm[0] * pnl.size_mm[1] * pnl.size_mm[2]) / 1e9
            w_n = vol_m3 * spec.density_kg_per_m3 * 9.81
            for nid in pnl.corner_node_ids:
                F[6 * node_idx[nid] + 2] -= w_n / len(pnl.corner_node_ids)

    for d in design.doors:
        w_n = (d.leaf_mass_kg + d.secondary_mass_kg) * 9.81
        post_top = {
            "front-left": "N_FL_T",
            "front-right": "N_FR_T",
            "left-rear": "N_RL_T",
            "back-right": "N_RR_T",
        }[d.side]
        F[6 * node_idx[post_top] + 2] -= w_n
    return F


def _solve_load_case(
    case_id: str,
    name: str,
    description: str,
    design: DesignGraph,
    scenario: Literal["conservative", "nominal", "rigid"],
    K: np.ndarray,
    node_idx: dict[str, int],
    beam_cache: list[tuple[BeamMember, np.ndarray, np.ndarray, float, float | None, float | None]],
    F: np.ndarray,
) -> tuple[LoadCaseResult, float]:
    """Solve one load case and also return minimum column Euler buckling SF."""
    ndof = K.shape[0]
    fixed = _constrained_dofs(design, node_idx)
    free = [i for i in range(ndof) if i not in fixed]

    K_ff = K[np.ix_(free, free)] + 1e-6 * np.eye(len(free))
    u = np.zeros(ndof, dtype=float)
    u[free] = linalg.solve(K_ff, F[free], assume_a="sym")

    node_disps: dict[str, tuple[float, float, float]] = {}
    node_rots: dict[str, tuple[float, float, float]] = {}
    max_disp = 0.0
    max_disp_node = design.nodes[0].id
    racking = 0.0

    for n in design.nodes:
        i = node_idx[n.id]
        ux, uy, uz = float(u[6 * i]), float(u[6 * i + 1]), float(u[6 * i + 2])
        rx, ry, rz = float(u[6 * i + 3]), float(u[6 * i + 4]), float(u[6 * i + 5])
        node_disps[n.id] = (round(ux, 4), round(uy, 4), round(uz, 4))
        node_rots[n.id] = (round(rx, 6), round(ry, 6), round(rz, 6))
        mag = math.sqrt(ux * ux + uy * uy + uz * uz)
        if mag > max_disp:
            max_disp = mag
            max_disp_node = n.id
        if n.tag == "corner-top":
            racking = max(racking, math.hypot(ux, uy))

    fm_idx = node_idx["N_FM_T"]
    front_sag = max(0.0, -float(u[6 * fm_idx + 2]))

    joints_by_id = {j.id: j for j in design.joints}
    max_stress = 0.0
    max_beam_util = 0.0
    max_joint_util = 0.0
    worst_joint_id = design.joints[0].id if design.joints else "none"
    beam_utils: dict[str, float] = {}
    joint_loads: list[JointLoadResult] = []
    min_buckling_sf = 25.0

    for bm, T, k_loc, L, _ki, _kj in beam_cache:
        prof = PROFILES[bm.catalog_id]
        ii = node_idx[bm.node_i]
        jj = node_idx[bm.node_j]
        dofs = list(range(6 * ii, 6 * ii + 6)) + list(range(6 * jj, 6 * jj + 6))
        f_loc = k_loc @ (T @ u[dofs])
        # Compression at node i is +Fx_i; check Euler buckling on vertical posts
        n_comp = max(0.0, float(f_loc[0]))
        if bm.id.startswith("post-") and n_comp > 1.0:
            i_min = min(prof.ix_mm4, prof.iy_mm4)
            p_cr = (math.pi**2 * prof.e_mpa * i_min) / ((1.2 * L) ** 2)
            min_buckling_sf = min(min_buckling_sf, p_cr / n_comp)

        n_axial = max(abs(float(f_loc[0])), abs(float(f_loc[6])))
        m_y = max(abs(float(f_loc[4])), abs(float(f_loc[10])))
        m_z = max(abs(float(f_loc[5])), abs(float(f_loc[11])))
        v_shear = max(
            math.hypot(float(f_loc[1]), float(f_loc[2])),
            math.hypot(float(f_loc[7]), float(f_loc[8])),
        )

        c_z = prof.height_mm / 2.0
        c_y = prof.width_mm / 2.0
        sigma = n_axial / prof.area_mm2 + m_y * c_z / prof.ix_mm4 + m_z * c_y / prof.iy_mm4
        util = sigma / prof.yield_mpa
        beam_utils[bm.id] = round(util, 4)
        max_stress = max(max_stress, sigma)
        max_beam_util = max(max_beam_util, util)

        for jid, m_end in (
            (bm.joint_i_id, math.hypot(float(f_loc[4]), float(f_loc[5]))),
            (bm.joint_j_id, math.hypot(float(f_loc[10]), float(f_loc[11]))),
        ):
            if jid and jid in joints_by_id:
                jt = joints_by_id[jid]
                m_cap = jt.max_moment_nmm.min if scenario == "conservative" else jt.max_moment_nmm.nominal
                v_cap = jt.max_shear_n.min if scenario == "conservative" else jt.max_shear_n.nominal
                j_util = max(m_end / m_cap, v_shear / v_cap)
                joint_loads.append(
                    JointLoadResult(
                        joint_id=jid,
                        catalog_id=jt.catalog_id,
                        node_id=jt.node_id,
                        moment_nm=round(m_end / 1000.0, 2),
                        shear_n=round(v_shear, 1),
                        utilization=round(j_util, 4),
                    )
                )
                if j_util > max_joint_util:
                    max_joint_util = j_util
                    worst_joint_id = jid

    joint_loads.sort(key=lambda j: j.utilization, reverse=True)

    return (
        LoadCaseResult(
            id=case_id,
            name=name,
            description=description,
            joint_stiffness_scenario=scenario,
            max_displacement_mm=round(max_disp, 3),
            max_displacement_node=max_disp_node,
            front_beam_sag_mm=round(front_sag, 3),
            racking_drift_mm=round(racking, 3),
            max_beam_stress_mpa=round(max_stress, 2),
            max_beam_utilization=round(max_beam_util, 4),
            max_joint_utilization=round(max_joint_util, 4),
            worst_joint_id=worst_joint_id,
            node_displacements_mm=node_disps,
            node_rotations_rad=node_rots,
            beam_utilizations=beam_utils,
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
        if d.mechanism in ("lift-off-framed", "lift-off-vhb", "sliding-exterior"):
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


def _modal_analysis(
    design: DesignGraph,
    K: np.ndarray,
    M: np.ndarray,
    node_idx: dict[str, int],
) -> list[ModalMode]:
    """Solve lowest two 3D vibration modes and return normalized 3D eigenvectors."""
    fixed = _constrained_dofs(design, node_idx)
    free = [i for i in range(K.shape[0]) if i not in fixed]
    K_ff = K[np.ix_(free, free)] + 1e-6 * np.eye(len(free))
    M_ff = M[np.ix_(free, free)]
    m_diag = np.diag(M_ff)
    min_m = max(1e-9, float(np.max(m_diag)) * 1e-6)
    M_reg = M_ff + np.diag(np.where(m_diag < min_m, min_m, 0.0))

    n_req = min(6, len(free))
    evals, evecs = linalg.eigh(K_ff, M_reg, subset_by_index=[0, n_req - 1])

    modes: list[ModalMode] = []
    for k in range(len(evals)):
        ev = float(evals[k])
        if ev <= 1e-3:
            continue
        freq = math.sqrt(ev) / (2.0 * math.pi)
        full_v = np.zeros(K.shape[0], dtype=float)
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


def run_fea(design: DesignGraph) -> FeaReport:
    """Run full 3D structural FEA, sensitivity sweeps, door sag, plate bending & modal analysis."""
    t0 = time.perf_counter()

    K_cons, M_cons, node_idx, cache_cons = _assemble_frame_system(design, "conservative")
    K_nom, _M_nom, _, cache_nom = _assemble_frame_system(design, "nominal")
    K_stiff, _, _, cache_stiff = _assemble_frame_system(design, "stiff")

    F_grav = _gravity_load_vector(design, node_idx)

    # Roof live load: 200 N vertical at front header midpoint + roof center
    F_live = F_grav.copy()
    F_live[6 * node_idx["N_FM_T"] + 2] -= 120.0
    roof_mid_nodes = [n.id for n in design.nodes if n.tag == "roof-bar-mid"]
    if roof_mid_nodes:
        for nid in roof_mid_nodes:
            F_live[6 * node_idx[nid] + 2] -= 80.0 / len(roof_mid_nodes)
    else:
        F_live[6 * node_idx["N_FM_T"] + 2] -= 80.0

    # Lateral racking load: gravity + 150 N horizontal diagonal push at front-left top corner
    F_rack = F_grav.copy()
    F_rack[6 * node_idx["N_FL_T"] + 0] += 106.0
    F_rack[6 * node_idx["N_FL_T"] + 1] += 106.0

    # Doors open cantilever load case
    F_doors = F_grav.copy()
    for d in design.doors:
        if d.mechanism in ("lift-off-framed", "lift-off-vhb", "sliding-exterior"):
            continue
        m_eff = d.leaf_mass_kg + 0.55 * d.secondary_mass_kg
        arm = d.leaf_width_mm * 0.5
        moment_nmm = m_eff * 9.81 * arm
        if d.side == "front-left":
            F_doors[6 * node_idx["N_FL_T"] + 3] -= moment_nmm
            F_doors[6 * node_idx["N_FL_T"] + 1] -= moment_nmm / max(300.0, design.variant.dimensions.height_mm)
        elif d.side == "front-right":
            F_doors[6 * node_idx["N_FR_T"] + 3] -= moment_nmm
            F_doors[6 * node_idx["N_FR_T"] + 1] -= moment_nmm / max(300.0, design.variant.dimensions.height_mm)
        elif d.side == "left-rear":
            F_doors[6 * node_idx["N_RL_T"] + 4] -= moment_nmm
            F_doors[6 * node_idx["N_RL_T"] + 0] -= moment_nmm / max(300.0, design.variant.dimensions.height_mm)
        elif d.side == "back-right":
            F_doors[6 * node_idx["N_RR_T"] + 3] += moment_nmm
            F_doors[6 * node_idx["N_RR_T"] + 1] += moment_nmm / max(300.0, design.variant.dimensions.height_mm)

    # Door handle abuse: open front-left door + 100 N downward workshop lean on handle
    F_abuse = F_doors.copy()
    fl_door = next((d for d in design.doors if d.side == "front-left"), None)
    if fl_door:
        abuse_m = 100.0 * (fl_door.leaf_width_mm - 50.0)
        F_abuse[6 * node_idx["N_FL_T"] + 2] -= 100.0
        F_abuse[6 * node_idx["N_FL_T"] + 3] -= abuse_m
        F_abuse[6 * node_idx["N_FL_T"] + 1] -= abuse_m / max(300.0, design.variant.dimensions.height_mm)

    # Vacuum negative pressure (-400 Pa suction across roof area = ~1,100 N distributed downward)
    dims = design.variant.dimensions
    vac_roof_total_n = 400.0 * (dims.width_mm * dims.depth_mm / 1e6)
    F_vac = F_grav.copy()
    top_nodes = [n.id for n in design.nodes if n.xyz_mm[2] > dims.height_mm * 0.8]
    for nid in top_nodes:
        F_vac[6 * node_idx[nid] + 2] -= vac_roof_total_n / max(1, len(top_nodes))

    lc_live_cons, b1 = _solve_load_case(
        "gravity-roof-live-conservative",
        "Gravity + 200 N Roof Live (Conservative Joints)",
        "Dead load of frame/panels/doors + 200 N live load on front header & roof with lower-bound joint stiffness.",
        design, "conservative", K_cons, node_idx, cache_cons, F_live,
    )
    lc_live_nom, b2 = _solve_load_case(
        "gravity-roof-live-nominal",
        "Gravity + 200 N Roof Live (Nominal Joints)",
        "Same gravity + 200 N roof live load with nominal joint stiffness.",
        design, "nominal", K_nom, node_idx, cache_nom, F_live,
    )
    lc_rack_cons, b3 = _solve_load_case(
        "lateral-racking-conservative",
        "150 N Lateral Racking Push (Conservative Joints)",
        "150 N diagonal push at front-left top corner (simulating accidental bump / CNC gantry inertia) with conservative joint & shear stiffness.",
        design, "conservative", K_cons, node_idx, cache_cons, F_rack,
    )
    lc_rack_nom, b4 = _solve_load_case(
        "lateral-racking-nominal",
        "150 N Lateral Racking Push (Nominal Joints)",
        "Same 150 N diagonal racking push with nominal joint & shear-wall stiffness.",
        design, "nominal", K_nom, node_idx, cache_nom, F_rack,
    )
    lc_doors_cons, b5 = _solve_load_case(
        "doors-open-cantilever-conservative",
        "All Doors Open 90° Cantilever (Conservative Joints)",
        "Gravity + cantilever bending/lean on corner posts with all hinged doors swung open.",
        design, "conservative", K_cons, node_idx, cache_cons, F_doors,
    )
    lc_abuse_cons, b6 = _solve_load_case(
        "door-handle-abuse-100n",
        "Open Door Handle Lean +100 N (Conservative Joints)",
        "Abuse test: 100 N downward force applied to open front-left door handle.",
        design, "conservative", K_cons, node_idx, cache_cons, F_abuse,
    )
    lc_vac_cons, b7 = _solve_load_case(
        "vacuum-suction-400pa",
        "Vacuum -400 Pa Negative Pressure (Clogged Inlet)",
        f"Sustained -400 Pa suction ({vac_roof_total_n:.0f} N downward across roof) if makeup-air inlet partially restricts.",
        design, "conservative", K_cons, node_idx, cache_cons, F_vac,
    )

    # Extra stiff-bound racking solve for uncertainty sensitivity table
    lc_rack_stiff, _ = _solve_load_case(
        "lateral-racking-stiff-internal",
        "", "", design, "nominal", K_stiff, node_idx, cache_stiff, F_rack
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

    panel_flex = _compute_panel_flex(design)
    modal_modes = _modal_analysis(design, K_cons, M_cons, node_idx)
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
