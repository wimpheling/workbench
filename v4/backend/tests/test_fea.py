"""Analytical FEA benchmarks + structural physics regression tests."""

from __future__ import annotations

import math

import numpy as np
from enclosure_v4.compiler import compile_variant
from enclosure_v4.fea import local_beam_stiffness_12x12, run_fea
from enclosure_v4.variants import get_preset_by_id


def test_timoshenko_cantilever_matches_analytical():
    """Exact verification of 12x12 local beam matrix on a cantilever beam."""
    E = 69000.0
    G = 26000.0
    A = 592.0
    Ix = 199000.0
    Iy = 53000.0
    J = 62000.0
    L = 1000.0
    F = 100.0
    kappa = 0.45

    k = local_beam_stiffness_12x12(E, G, A, Ix, Iy, J, L, shear_kappa=kappa)
    # Fix node i (DOFs 0..5), apply Fz = -100 N at node j (DOF 8)
    free = list(range(6, 12))
    f_vec = np.zeros(6)
    f_vec[2] = -F  # uz_j
    u = np.linalg.solve(k[np.ix_(free, free)], f_vec)
    uz_fea = -u[2]

    # Exact Timoshenko cantilever formula: FL^3/(3EI) + FL/(kappa*G*A)
    uz_exact = F * L**3 / (3.0 * E * Ix) + F * L / (kappa * G * A)
    assert math.isclose(uz_fea, uz_exact, rel_tol=1e-6)


def test_semirigid_end_spring_reduces_stiffness_monotonically():
    """Rigid > semi-rigid > near-pin bending stiffness on a clamped beam."""
    E, G, A, Ix, Iy, J, L = 69000.0, 26000.0, 333.0, 29000.0, 29000.0, 16500.0, 900.0
    free = list(range(6, 12))
    f_vec = np.array([0.0, 0.0, -100.0, 0.0, 0.0, 0.0])

    u_rigid = abs(np.linalg.solve(local_beam_stiffness_12x12(E, G, A, Ix, Iy, J, L)[np.ix_(free, free)], f_vec)[2])
    u_semi = abs(np.linalg.solve(local_beam_stiffness_12x12(E, G, A, Ix, Iy, J, L, k_rot_i=3.5e6)[np.ix_(free, free)], f_vec)[2])
    u_soft = abs(np.linalg.solve(local_beam_stiffness_12x12(E, G, A, Ix, Iy, J, L, k_rot_i=1.0e6)[np.ix_(free, free)], f_vec)[2])

    assert u_rigid < u_semi < u_soft
    # Analytical check for cantilever with root spring k_rot: delta = delta_rigid + (F*L / k_rot) * L
    expected_semi = u_rigid + (100.0 * L / 3.5e6) * L
    assert math.isclose(u_semi, expected_semi, rel_tol=1e-6)


def test_shear_walls_and_gussets_dramatically_reduce_racking():
    """Adding gussets + structural plywood shear walls must cut racking drift by >10x vs v3 baseline."""
    fea_v3 = run_fea(compile_variant(get_preset_by_id("v3-baseline")))
    fea_stiff = run_fea(compile_variant(get_preset_by_id("stiff-3030-gusset-swing")))

    assert fea_v3.conservative_max_racking_mm > 10.0
    assert fea_stiff.conservative_max_racking_mm < 1.5
    assert fea_stiff.first_modal_freq_hz > fea_v3.first_modal_freq_hz * 3.0


def test_3030_front_beam_sags_more_than_upright_3060():
    """Upright 30x60 front header must cut sag by >3x compared to 30x30."""
    fea_3030 = run_fea(compile_variant(get_preset_by_id("budget-plywood-hybrid")))
    fea_3060 = run_fea(compile_variant(get_preset_by_id("stiff-3030-gusset-swing")))

    assert fea_3030.conservative_front_sag_mm > 3.5
    assert fea_3060.conservative_front_sag_mm < 1.5
    assert fea_3030.conservative_front_sag_mm > fea_3060.conservative_front_sag_mm * 3.0


def test_conservative_joints_are_always_more_flexible_than_nominal():
    fea = run_fea(compile_variant(get_preset_by_id("stiff-3030-gusset-swing")))
    assert fea.conservative_max_racking_mm >= fea.nominal_max_racking_mm
    assert fea.conservative_front_sag_mm >= fea.nominal_front_sag_mm
