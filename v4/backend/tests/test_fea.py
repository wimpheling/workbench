"""Analytical FEA benchmarks + structural physics regression tests."""

from __future__ import annotations

import math

import numpy as np
from enclosure_v4.compiler import compile_variant
from enclosure_v4.fea import local_beam_stiffness_12x12, run_fea
from enclosure_v4.variants import get_preset_by_id


def test_timoshenko_cantilever_matches_analytical():
    """Exact verification of 12x12 local beam matrix on a cantilever beam."""
    E, G, A, Ix, Iy, J, L, F, kappa = 69000.0, 26000.0, 592.0, 199000.0, 53000.0, 62000.0, 1000.0, 100.0, 0.45
    k = local_beam_stiffness_12x12(E, G, A, Ix, Iy, J, L, shear_kappa=kappa)
    free = list(range(6, 12))
    f_vec = np.array([0.0, 0.0, -F, 0.0, 0.0, 0.0])
    u = np.linalg.solve(k[np.ix_(free, free)], f_vec)
    uz_exact = F * L**3 / (3.0 * E * Ix) + F * L / (kappa * G * A)
    assert math.isclose(-u[2], uz_exact, rel_tol=1e-6)


def test_simply_supported_and_fixed_fixed_midspan_match_analytical():
    """Assemble 2-element beam of total span L and verify FL^3/(48EI) and FL^3/(192EI)."""
    E, G, A, Ix, Iy, J, L_tot, F, kappa = 69000.0, 26000.0, 592.0, 199000.0, 53000.0, 62000.0, 1600.0, 200.0, 0.45
    L_half = L_tot / 2.0
    k_el = local_beam_stiffness_12x12(E, G, A, Ix, Iy, J, L_half, shear_kappa=kappa)

    # 3 nodes (0: left, 1: mid, 2: right) -> 18 DOFs
    K = np.zeros((18, 18))
    K[0:12, 0:12] += k_el
    K[6:18, 6:18] += k_el

    f_glob = np.zeros(18)
    f_glob[8] = -F  # vertical -Z at midpoint node 1

    # 1) Simply supported: pin translations at 0 & 2, lock rx torsion at 0
    fixed_ss = {0, 1, 2, 3, 12, 13, 14}
    free_ss = [i for i in range(18) if i not in fixed_ss]
    u_ss = np.zeros(18)
    u_ss[free_ss] = np.linalg.solve(K[np.ix_(free_ss, free_ss)], f_glob[free_ss])
    exact_ss = F * L_tot**3 / (48.0 * E * Ix) + F * L_tot / (4.0 * kappa * G * A)
    assert math.isclose(-u_ss[8], exact_ss, rel_tol=1e-6)

    # 2) Fixed-fixed: fix all 6 DOFs at 0 & 2
    fixed_ff = set(range(0, 6)) | set(range(12, 18))
    free_ff = [i for i in range(18) if i not in fixed_ff]
    u_ff = np.zeros(18)
    u_ff[free_ff] = np.linalg.solve(K[np.ix_(free_ff, free_ff)], f_glob[free_ff])
    exact_ff = F * L_tot**3 / (192.0 * E * Ix) + F * L_tot / (4.0 * kappa * G * A)
    assert math.isclose(-u_ff[8], exact_ff, rel_tol=1e-6)


def test_semirigid_end_spring_matches_analytical_root_rotation():
    """Cantilever with root rotational spring k_rot: delta = delta_rigid + (F*L/k_rot)*L."""
    E, G, A, Ix, Iy, J, L = 69000.0, 26000.0, 333.0, 29000.0, 29000.0, 16500.0, 900.0
    free = list(range(6, 12))
    f_vec = np.array([0.0, 0.0, -100.0, 0.0, 0.0, 0.0])

    u_rigid = abs(np.linalg.solve(local_beam_stiffness_12x12(E, G, A, Ix, Iy, J, L)[np.ix_(free, free)], f_vec)[2])
    u_semi = abs(np.linalg.solve(local_beam_stiffness_12x12(E, G, A, Ix, Iy, J, L, k_rot_i=3.5e6)[np.ix_(free, free)], f_vec)[2])
    u_soft = abs(np.linalg.solve(local_beam_stiffness_12x12(E, G, A, Ix, Iy, J, L, k_rot_i=1.0e6)[np.ix_(free, free)], f_vec)[2])

    assert u_rigid < u_semi < u_soft
    expected_semi = u_rigid + (100.0 * L / 3.5e6) * L
    assert math.isclose(u_semi, expected_semi, rel_tol=1e-6)


def test_shear_walls_and_gussets_dramatically_reduce_racking():
    fea_v3 = run_fea(compile_variant(get_preset_by_id("v3-baseline")))
    fea_stiff = run_fea(compile_variant(get_preset_by_id("stiff-3030-gusset-swing")))

    assert fea_v3.conservative_max_racking_mm > 10.0
    assert fea_stiff.conservative_max_racking_mm < 1.5
    assert fea_stiff.first_modal_freq_hz > fea_v3.first_modal_freq_hz * 3.0


def test_3030_front_beam_sags_more_than_upright_3060():
    fea_3030 = run_fea(compile_variant(get_preset_by_id("budget-plywood-hybrid")))
    fea_3060 = run_fea(compile_variant(get_preset_by_id("stiff-3030-gusset-swing")))

    assert fea_3030.conservative_front_sag_mm > 3.5
    assert fea_3060.conservative_front_sag_mm < 1.5
    assert fea_3030.conservative_front_sag_mm > fea_3060.conservative_front_sag_mm * 3.0


def test_extended_load_cases_modal_shapes_and_sensitivity():
    fea = run_fea(compile_variant(get_preset_by_id("hybrid-3060-lift-off")))
    lc_ids = {lc.id for lc in fea.load_cases}
    assert "vacuum-suction-400pa" in lc_ids
    assert "door-handle-abuse-100n" in lc_ids
    assert fea.conservative_max_racking_mm >= fea.nominal_max_racking_mm
    assert fea.min_column_buckling_sf > 5.0
    assert len(fea.modal_modes) == 2
    assert fea.modal_modes[0].freq_hz <= fea.modal_modes[1].freq_hz
    assert len(fea.sensitivity) == 3
    # Rotations and top joint loads are populated for Hermite beam rendering
    rack_lc = next(c for c in fea.load_cases if c.id == "lateral-racking-conservative")
    assert "N_FL_T" in rack_lc.node_rotations_rad
    assert len(rack_lc.top_joint_loads) > 0
