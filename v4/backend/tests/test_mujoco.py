"""MuJoCo multi-body physics tests: doors, E-stop stability, and hose routing."""

from __future__ import annotations

from enclosure_v4.compiler import compile_variant
from enclosure_v4.fea import run_fea
from enclosure_v4.mujoco_sim import run_mujoco_suite
from enclosure_v4.variants import get_preset_by_id


def test_mujoco_runs_real_engine_and_produces_traces_and_frames():
    design = compile_variant(get_preset_by_id("stiff-3030-gusset-swing"))
    fea = run_fea(design)
    mj = run_mujoco_suite(design, fea)

    assert mj.engine.startswith("MuJoCo ")
    assert len(mj.door_tests) == 4
    assert not mj.any_door_jammed
    assert len(mj.door_playback_frames) == 20
    assert len(mj.hose_test.frames) >= 15
    assert len(mj.stability_test.stability_frames) == 20
    assert mj.stable
    assert mj.hose_test.solver_stable
    # Hose tip must stay tightly locked to the moving dust-boot collar (< 15 mm) at every frame
    boot_z = design.hose.obstacle_top_z_mm + 30.0
    for fr in mj.hose_test.frames:
        gx, gy = fr.gantry_xy_mm
        tx, ty, tz = fr.hose_points_mm[-1]
        # The boot plunges 150 mm with Z on the later legs of the sweep.
        dz = max(0.0, tz - boot_z, boot_z - 150.0 - tz)
        err = ((tx - gx) ** 2 + (ty - gy) ** 2 + dz**2) ** 0.5
        assert err < 15.0, f"Hose tip lagged {err:.1f} mm behind dust boot at t={fr.t_s}s"

    fl = next(d for d in mj.door_tests if d.door_id == "front-left")
    assert fl.achieved_angle_deg >= 92.0
    assert len(fl.angle_trace_deg) >= 15
    assert len(fl.force_trace_n) == len(fl.angle_trace_deg)
    assert fl.misaligned_2mm_peak_force_n >= fl.peak_pull_force_n


def test_bifold_is_more_sensitive_to_misalignment_than_swing():
    d_bi = compile_variant(get_preset_by_id("v3-baseline"))
    mj_bi = run_mujoco_suite(d_bi, run_fea(d_bi))
    lr_bi = next(d for d in mj_bi.door_tests if d.door_id == "left-rear")

    d_sw = compile_variant(get_preset_by_id("stiff-3030-gusset-swing"))
    mj_sw = run_mujoco_suite(d_sw, run_fea(d_sw))
    lr_sw = next(d for d in mj_sw.door_tests if d.door_id == "left-rear")

    assert lr_bi.misaligned_2mm_peak_force_n > lr_sw.misaligned_2mm_peak_force_n


def test_mujoco_catches_900mm_hose_headroom_failure():
    """PR #23 regression: 900 mm height must fail hose headroom/snag check vs 1080 mm."""
    d_900 = compile_variant(get_preset_by_id("compact-900-warning"))
    mj_900 = run_mujoco_suite(d_900, run_fea(d_900))

    d_1080 = compile_variant(get_preset_by_id("hybrid-3060-sliding"))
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
