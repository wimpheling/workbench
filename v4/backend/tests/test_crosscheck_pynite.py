"""Rebuild the order-grade frame in PyNite and compare it with the in-house solver.

PyNite is a separate code base with its own element and spring formulation. Joints are
rigid and sheets are left out in both models, so this checks element stiffness, assembly,
orientation, supports and load handling, not the assumed joint stiffness.
"""

from __future__ import annotations

from functools import partial

import numpy as np
import pytest
from enclosure_v4 import fea
from enclosure_v4.catalog import PROFILES
from enclosure_v4.compiler import compile_variant
from enclosure_v4.variants import get_preset_by_id
from Pynite import FEModel3D
from scipy import linalg


@pytest.mark.parametrize("preset", ["hybrid-3060-hinged", "plywood-pine"])
@pytest.mark.parametrize("load", ["down", "sideways", "backwards"])
def test_frame_matches_pynite(load: str, preset: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # PyNite's elements have no shear flexibility, so remove ours: the answers must then coincide.
    monkeypatch.setattr(fea, "local_beam_stiffness_12x12", partial(fea.local_beam_stiffness_12x12, shear_kappa=1e6))
    design = compile_variant(get_preset_by_id(preset)).model_copy(update={"panels": [], "fixings": []})
    fs = fea._assemble_frame_system(design, "rigid")
    force = np.zeros(len(fs.K))
    idx = fs.node_idx
    pushes = {
        "down": [("N_FM_T", 2, -200.0), (fea._roof_mid(design, fs)[0], 2, -120.0)],
        "sideways": [("N_FL_T", 0, 150.0), ("N_RL_T", 0, 60.0)],
        "backwards": [("N_FR_T", 1, 150.0), ("N_LM_T", 0, 40.0)],
    }[load]
    for n, k, v in pushes:
        force[6 * (idx[n] if isinstance(n, str) else n) + k] += v
    u = np.zeros(len(fs.K))
    u[fs.free] = linalg.cho_solve(fs.chol, force[fs.free])

    m = FEModel3D()
    for i, p in enumerate(fs.xyz):
        m.add_node(f"n{i}", *(float(c) for c in p))
    fixed = set(fs.fixed)
    for i in range(len(fs.xyz)):
        m.def_support(f"n{i}", *((6 * i + k) in fixed for k in range(6)))
    for i, s in enumerate(fs.segments):
        pr = PROFILES[s.beam.catalog_id]
        a, b = s.dofs[0] // 6, s.dofs[6] // 6
        m.add_material(f"m{i}", pr.e_mpa, pr.g_mpa, 0.33, 0.0)
        # PyNite principal axes are found from its own rotation, so supply inertia on them.
        m.add_section(f"s{i}", pr.area_mm2, 1.0, 1.0, pr.j_mm4)
        m.add_member(f"b{i}", f"n{a}", f"n{b}", f"m{i}", f"s{i}")
        axes = m.members[f"b{i}"].T()[:3, :3]
        # Local z of our element is the profile width axis; bending about it uses Iy... resolve by projection.
        ours = s.T[:3, :3]
        about = np.array([pr.ix_mm4, pr.iy_mm4])  # about our local y, local z
        iy = float((axes[1] @ ours[1]) ** 2 * about[0] + (axes[1] @ ours[2]) ** 2 * about[1])
        iz = float((axes[2] @ ours[1]) ** 2 * about[0] + (axes[2] @ ours[2]) ** 2 * about[1])
        m.sections[f"s{i}"].Iy, m.sections[f"s{i}"].Iz = iy, iz
    for n, k, v in pushes:
        m.add_node_load(f"n{idx[n] if isinstance(n, str) else n}", ("FX", "FY", "FZ")[k], v)
    m.analyze_linear()

    theirs = np.array([[getattr(m.nodes[f"n{i}"], d)["Combo 1"] for d in ("DX", "DY", "DZ")] for i in range(len(fs.xyz))])
    mine = u[: 6 * len(fs.xyz)].reshape(-1, 6)[:, :3]
    peak = np.abs(theirs).max()
    assert peak > 0.01
    assert np.abs(mine - theirs).max() / peak < 1e-4
