"""MuJoCo multi-body physics tests: doors, stability, and hose routing."""

from __future__ import annotations

from enclosure_v4.compiler import compile_variant
from enclosure_v4.fea import run_fea
from enclosure_v4.mujoco_sim import run_mujoco_suite
from enclosure_v4.variants import get_preset_by_id


def test_mujoco_runs_real_engine_and_produces_playback_frames():
    design = compile_variant(get_preset_by_id("stiff-3030-gusset-swing"))
    fea = run_fea(design)
    mj = run_mujoco_suite(design, fea)

    assert mj.engine.startswith("MuJoCo ")
    assert len(mj.door_tests) == 4
    assert not mj.any_door_jammed
    assert len(mj.door_playback_frames) == 20
    assert len(mj.hose_test.frames) >= 15
    assert mj.stable
    assert mj.hose_snag_free
    # Front doors should swing close to 100 deg
    fl = next(d for d in mj.door_tests if d.door_id == "front-left")
    assert fl.achieved_angle_deg >= 92.0


def test_mujoco_catches_900mm_hose_headroom_failure():
    """PR #23 regression: 900 mm height must fail hose headroom/snag check vs 1080 mm."""
    d_900 = compile_variant(get_preset_by_id("compact-900-warning"))
    mj_900 = run_mujoco_suite(d_900, run_fea(d_900))

    d_1080 = compile_variant(get_preset_by_id("stiff-3030-gusset-swing"))
    mj_1080 = run_mujoco_suite(d_1080, run_fea(d_1080))

    assert mj_900.hose_test.headroom_margin_mm < 0.0
    assert mj_900.hose_test.snagged_or_kinked
    assert mj_1080.hose_test.headroom_margin_mm > 100.0
    assert not mj_1080.hose_test.snagged_or_kinked


def test_v3_straight_hose_fails_sweep():
    d_v3 = compile_variant(get_preset_by_id("v3-baseline"))
    mj_v3 = run_mujoco_suite(d_v3, run_fea(d_v3))
    assert not mj_v3.hose_snag_free
    assert mj_v3.hose_test.peak_carriage_drag_n > 20.0
