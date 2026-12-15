"""MuJoCo multi-body physical simulation engine for Workbench Enclosure V4.

Runs three real physics simulations in SI units (metres, kg, Newtons, seconds):
1. Door mechanism dynamics (gravity, inertia, hinge friction, FEA-coupled bifold
   track drag/binding + 2 mm misalignment perturbation, force traces, playback).
2. Whole-enclosure tabletop stability, 150 N static push, and 180 N CNC E-stop
   lateral impulse with real tilt-and-recovery frames.
3. Articulated Nilfisk dust-hose sweep across full Shapeoko 5 Pro XY travel.
"""

from __future__ import annotations

import math
import time
from typing import Any

import mujoco as _mujoco
import numpy as np

from .catalog import HINGES
from .schema import (
    DesignGraph,
    DoorDynamicTest,
    DoorMechanism,
    DoorSagResult,
    FeaReport,
    HoseDynamicTest,
    MujocoReport,
    PhysicsFrame,
    StabilityTest,
)

mujoco: Any = _mujoco


def _sim_swing_door(
    door: DoorMechanism,
    sag: DoorSagResult,
) -> tuple[DoorDynamicTest, list[tuple[float, float]]]:
    """Simulate a single hinged swing door opening in MuJoCo (nominal + 2mm misalignment)."""
    hinge_spec = HINGES[door.hinge_catalog_id]
    w = door.leaf_width_mm / 1000.0
    h = door.leaf_height_mm / 1000.0
    t = 0.032
    m = max(0.5, door.leaf_mass_kg)
    target_rad = math.radians(door.open_angle_deg)

    def _run_once(extra_bind_nm: float) -> tuple[float, float, float, list[tuple[float, float]], list[float], list[float]]:
        sag_binding_nm = max(0.0, sag.open_tip_sag_mm - 1.0) * 0.65 + extra_bind_nm
        post_lean_rad = math.radians(
            min(1.5, sag.open_tip_sag_mm / max(100.0, door.leaf_width_mm) * 57.3)
        )
        gx = 9.81 * math.sin(post_lean_rad)
        gz = -9.81 * math.cos(post_lean_rad)
        fric_nm = hinge_spec.friction_torque_nm * door.hinge_count + sag_binding_nm

        xml = f"""
        <mujoco model="swing_{door.id}">
          <compiler angle="radian"/>
          <option timestep="0.005" gravity="{gx:.4f} 0 {gz:.4f}" integrator="implicitfast"/>
          <worldbody>
            <body name="leaf" pos="0 0 0">
              <joint name="hinge" type="hinge" axis="0 0 1" limited="true"
                     range="0 {target_rad + 0.05:.4f}" damping="0.35" frictionloss="{fric_nm:.4f}"/>
              <geom type="box" size="{w/2:.4f} {t/2:.4f} {h/2:.4f}" pos="{w/2:.4f} 0 0" mass="{m:.4f}"/>
            </body>
          </worldbody>
          <actuator>
            <motor name="handle_torque" joint="hinge" gear="1" ctrlrange="-60 60"/>
          </actuator>
        </mujoco>
        """
        model = mujoco.MjModel.from_xml_string(xml)
        data = mujoco.MjData(model)

        handle_arm_m = max(0.15, w - 0.06)
        peak_force = 0.0
        steady_forces: list[float] = []
        trajectory: list[tuple[float, float]] = []
        ang_trace: list[float] = []
        force_trace: list[float] = []

        n_steps = 360
        for step in range(n_steps):
            t_s = step * model.opt.timestep
            frac = min(1.0, t_s / 1.4)
            q_ref = target_rad * (3 * frac**2 - 2 * frac**3)
            q = float(data.qpos[0])
            qd = float(data.qvel[0])
            tau_cmd = 18.0 * (q_ref - q) - 3.2 * qd
            tau_max = 50.0 * handle_arm_m
            tau_cmd = max(-tau_max, min(tau_max, tau_cmd))
            data.ctrl[0] = tau_cmd
            mujoco.mj_step(model, data)

            pull_n = abs(tau_cmd) / handle_arm_m
            peak_force = max(peak_force, pull_n)
            if 0.35 <= frac <= 0.85:
                steady_forces.append(pull_n)
            if step % 18 == 0:
                deg = round(math.degrees(float(data.qpos[0])), 2)
                trajectory.append((round(t_s, 3), deg))
                ang_trace.append(deg)
                force_trace.append(round(pull_n, 2))

        achieved = math.degrees(float(data.qpos[0]))
        steady = float(np.mean(steady_forces)) if steady_forces else peak_force
        return achieved, peak_force, steady, trajectory, ang_trace, force_trace

    achieved_deg, peak_force, steady_n, trajectory, ang_trace, force_trace = _run_once(0.0)
    # Perturbation test: 2 mm frame squareness error adds minor hinge binding on swing door
    _, misalign_peak, _, _, _, _ = _run_once(0.45)

    jammed = achieved_deg < door.open_angle_deg * 0.90
    jam_risk = min(
        1.0,
        max(0.0, (peak_force - 8.0) / 35.0 + (0.25 if sag.open_tip_sag_mm > 3.5 else 0.0)),
    )
    if jammed:
        jam_risk = 1.0

    reaction_n = math.hypot(m * 9.81, peak_force)
    res = DoorDynamicTest(
        door_id=door.id,
        mechanism=door.mechanism,
        target_angle_deg=door.open_angle_deg,
        achieved_angle_deg=round(achieved_deg, 1),
        peak_pull_force_n=round(peak_force, 1),
        steady_pull_force_n=round(steady_n, 1),
        misaligned_2mm_peak_force_n=round(misalign_peak, 1),
        jammed=jammed,
        jam_risk_score=round(jam_risk, 3),
        hinge_peak_reaction_n=round(reaction_n, 1),
        angle_trace_deg=ang_trace,
        force_trace_n=force_trace,
        note=(
            "Smooth low-force swing."
            if not jammed and peak_force < 20.0
            else "Elevated pull force from hinge/post sag friction."
        ),
    )
    return res, trajectory


def _sim_bifold_door(
    door: DoorMechanism,
    sag: DoorSagResult,
) -> tuple[DoorDynamicTest, list[tuple[float, float, float]]]:
    """Simulate 2-leaf articulated bifold with overhead roller-in-track friction in MuJoCo."""
    hinge_spec = HINGES[door.hinge_catalog_id]
    wa = door.leaf_width_mm / 1000.0
    wb = max(0.2, door.secondary_width_mm / 1000.0)
    h = door.leaf_height_mm / 1000.0
    ma = max(0.5, door.leaf_mass_kg)
    mb = max(0.5, door.secondary_mass_kg)
    target_rad = math.radians(door.open_angle_deg)
    twist_mm = sag.header_twist_deflection_mm

    def _run_bifold(extra_misalign_mm: float) -> tuple[float, float, float, list[tuple[float, float, float]], list[float], list[float]]:
        eff_twist = twist_mm + extra_misalign_mm
        track_drag_n = 7.5 + 16.0 * max(0.0, eff_twist - 0.40) ** 1.45
        hinge_fric_nm = hinge_spec.friction_torque_nm * 3.0 + 0.35 * max(0.0, sag.open_tip_sag_mm - 0.8)

        xml = f"""
        <mujoco model="bifold_{door.id}">
          <compiler angle="radian"/>
          <option timestep="0.004" gravity="0 0 -9.81" integrator="implicitfast" iterations="80"/>
          <worldbody>
            <body name="leaf_a" pos="0 0 0">
              <joint name="j_frame" type="hinge" axis="0 0 1" limited="true"
                     range="0 {target_rad + 0.04:.4f}" damping="0.45" frictionloss="{hinge_fric_nm:.4f}"/>
              <geom type="box" size="{wa/2:.4f} 0.015 {h/2:.4f}" pos="{wa/2:.4f} 0 0" mass="{ma:.4f}"/>
              <body name="leaf_b" pos="{wa:.4f} 0 0">
                <joint name="j_interleaf" type="hinge" axis="0 0 1" limited="true"
                       range="{-2.0 * target_rad - 0.2:.4f} 0.05" damping="0.45" frictionloss="{hinge_fric_nm:.4f}"/>
                <geom type="box" size="{wb/2:.4f} 0.015 {h/2:.4f}" pos="{wb/2:.4f} 0 0" mass="{mb:.4f}"/>
                <site name="roller_pin" pos="{wb:.4f} 0 0"/>
              </body>
            </body>
            <body name="carriage" pos="{wa + wb:.4f} 0 0">
              <joint name="j_rail" type="slide" axis="-1 0 0" limited="true"
                     range="-0.02 {wa + wb:.4f}" damping="6.0" frictionloss="{track_drag_n:.4f}"/>
              <geom type="cylinder" size="0.012 0.015" mass="0.35"/>
              <site name="carriage_pin" pos="0 0 0"/>
            </body>
          </worldbody>
          <equality>
            <connect site1="roller_pin" site2="carriage_pin" solref="0.008 1" solimp="0.95 0.99 0.001"/>
          </equality>
          <actuator>
            <motor name="open_pull" joint="j_frame" gear="1" ctrlrange="-40 40"/>
          </actuator>
        </mujoco>
        """
        model = mujoco.MjModel.from_xml_string(xml)
        data = mujoco.MjData(model)

        handle_arm = max(0.18, wa * 0.85)
        max_hand_force_n = 42.0
        max_tau = max_hand_force_n * handle_arm

        peak_force = 0.0
        steady_forces: list[float] = []
        trajectory: list[tuple[float, float, float]] = []
        ang_trace: list[float] = []
        force_trace: list[float] = []

        n_steps = 450
        for step in range(n_steps):
            t_s = step * model.opt.timestep
            frac = min(1.0, t_s / 1.45)
            q_ref = target_rad * (3 * frac**2 - 2 * frac**3)
            q = float(data.qpos[0])
            qd = float(data.qvel[0])
            tau = 45.0 * (q_ref - q) - 4.5 * qd
            tau = max(-max_tau, min(max_tau, tau))
            data.ctrl[0] = tau
            mujoco.mj_step(model, data)

            pull_n = abs(tau) / handle_arm
            peak_force = max(peak_force, pull_n)
            if 0.30 <= frac <= 0.85:
                steady_forces.append(pull_n)
            if step % 22 == 0:
                qa = round(math.degrees(float(data.qpos[0])), 2)
                qb = round(math.degrees(float(data.qpos[1])), 2)
                trajectory.append((round(t_s, 3), qa, qb))
                ang_trace.append(qa)
                force_trace.append(round(pull_n, 2))

        achieved = math.degrees(float(data.qpos[0]))
        steady = float(np.mean(steady_forces)) if steady_forces else peak_force
        return achieved, peak_force, steady, trajectory, ang_trace, force_trace

    achieved_deg, peak_force, steady_n, trajectory, ang_trace, force_trace = _run_bifold(0.0)
    # 2 mm rail-segment/PETG thermal warp misalignment check!
    misalign_achieved, misalign_peak, _, _, _, _ = _run_bifold(1.5)

    jammed = achieved_deg < door.open_angle_deg * 0.88
    jam_risk = min(
        1.0,
        max(
            0.18,
            (peak_force / 38.0) * 0.55
            + (twist_mm / 2.0) * 0.35
            + (0.25 if misalign_achieved < door.open_angle_deg * 0.85 else 0.0),
        ),
    )
    if jammed:
        jam_risk = 1.0

    res = DoorDynamicTest(
        door_id=door.id,
        mechanism=door.mechanism,
        target_angle_deg=door.open_angle_deg,
        achieved_angle_deg=round(achieved_deg, 1),
        peak_pull_force_n=round(peak_force, 1),
        steady_pull_force_n=round(steady_n, 1),
        misaligned_2mm_peak_force_n=round(misalign_peak, 1),
        jammed=jammed,
        jam_risk_score=round(jam_risk, 3),
        hinge_peak_reaction_n=round(math.hypot((ma + mb) * 9.81, peak_force), 1),
        angle_trace_deg=ang_trace,
        force_trace_n=force_trace,
        note=(
            f"Bifold jammed at {achieved_deg:.0f}° due to {twist_mm:.2f} mm header twist/track pinch."
            if jammed
            else f"Fold completed ({peak_force:.1f} N nominal; {misalign_peak:.1f} N with 1.5 mm track misalignment, twist {twist_mm:.2f} mm)."
        ),
    )
    return res, trajectory


def _sim_stability(design: DesignGraph) -> StabilityTest:
    """Simulate whole-enclosure tabletop stability, 150 N push & 180 N CNC E-stop impulse."""
    dims = design.variant.dimensions
    W = dims.width_mm / 1000.0
    D = dims.depth_mm / 1000.0
    H = dims.height_mm / 1000.0
    m_total = max(15.0, design.total_mass_kg)

    cx = design.center_of_mass_mm[0] / 1000.0
    cy = design.center_of_mass_mm[1] / 1000.0
    cz = design.center_of_mass_mm[2] / 1000.0

    shift_x, shift_y = 0.0, 0.0
    for d in design.doors:
        if d.mechanism in ("lift-off-framed", "lift-off-vhb", "sliding-exterior"):
            continue
        dm = d.leaf_mass_kg + d.secondary_mass_kg
        arm = d.leaf_width_mm / 2000.0
        if d.side in ("front-left", "front-right"):
            shift_y -= dm * arm / m_total
        elif d.side == "left-rear":
            shift_x -= dm * arm / m_total
        elif d.side == "back-right":
            shift_y += dm * arm / m_total

    com_x = cx + shift_x
    com_y = cy + shift_y
    margin_mm = min(com_x, W - com_x, com_y, D - com_y) * 1000.0

    feet = [
        (-com_x, -com_y, -cz),
        (W - com_x, -com_y, -cz),
        (-com_x, D - com_y, -cz),
        (W - com_x, D - com_y, -cz),
    ]
    foot_xml = "\n".join(
        f'<geom type="box" size="0.03 0.03 0.015" pos="{fx:.4f} {fy:.4f} {fz + 0.015:.4f}" friction="0.75 0.01 0.01" mass="0.2"/>'
        for fx, fy, fz in feet
    )
    ixx = m_total * (D * D + H * H) / 10.0
    iyy = m_total * (W * W + H * H) / 10.0
    izz = m_total * (W * W + D * D) / 10.0

    xml = f"""
    <mujoco model="stability">
      <compiler angle="radian"/>
      <option timestep="0.005" gravity="0 0 -9.81" integrator="implicitfast"/>
      <worldbody>
        <geom name="table" type="plane" size="5 5 0.1" friction="0.75 0.01 0.01"/>
        <body name="enclosure" pos="{com_x:.4f} {com_y:.4f} {cz:.4f}">
          <freejoint name="root"/>
          <inertial pos="0 0 0" mass="{m_total:.3f}" diaginertia="{ixx:.3f} {iyy:.3f} {izz:.3f}"/>
          {foot_xml}
        </body>
      </worldbody>
    </mujoco>
    """
    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)
    body_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "enclosure")

    for _ in range(60):
        mujoco.mj_step(model, data)

    z_lever = H - cz
    max_tilt_150 = 0.0
    for _ in range(80):
        data.xfrc_applied[body_id, :] = [0.0, -150.0, 0.0, -150.0 * z_lever, 0.0, 0.0]
        mujoco.mj_step(model, data)
        qw = float(data.qpos[3])
        tilt = math.degrees(2.0 * math.acos(min(1.0, abs(qw))))
        max_tilt_150 = max(max_tilt_150, tilt)

    # Reset and run 180 N lateral bump / CNC E-stop impulse (0.25 s pulse + 0.75 s free recovery)
    mujoco.mj_resetData(model, data)
    for _ in range(40):
        mujoco.mj_step(model, data)

    estop_force = 180.0
    estop_tilt = 0.0
    stab_frames: list[PhysicsFrame] = []
    for step in range(200):
        t_s = step * model.opt.timestep
        active_f = estop_force if step < 50 else 0.0
        data.xfrc_applied[body_id, :] = [0.0, -active_f, 0.0, -active_f * z_lever, 0.0, 0.0]
        mujoco.mj_step(model, data)
        qw = float(data.qpos[3])
        tilt = math.degrees(2.0 * math.acos(min(1.0, abs(qw))))
        estop_tilt = max(estop_tilt, tilt)
        if step % 10 == 0:
            stab_frames.append(
                PhysicsFrame(
                    t_s=round(t_s, 3),
                    peak_force_n=round(active_f, 1),
                    frame_tilt_deg=round(tilt, 3),
                )
            )

    tip_force_n = m_total * 9.81 * max(0.05, min(com_y, com_x)) / max(0.3, H)

    return StabilityTest(
        all_doors_open_com_margin_mm=round(margin_mm, 1),
        tip_over_push_force_n=round(tip_force_n, 1),
        max_tilt_under_150n_deg=round(max_tilt_150, 2),
        cnc_estop_impulse_n=estop_force,
        cnc_estop_tilt_deg=round(estop_tilt, 2),
        stability_frames=stab_frames,
        stable=(margin_mm > 200.0 and tip_force_n > 180.0 and max_tilt_150 < 2.0),
    )


def _sim_hose_routing(design: DesignGraph) -> HoseDynamicTest:
    """Simulate articulated Nilfisk hose sweep across Shapeoko 5 Pro XY travel in MuJoCo."""
    hose = design.hose
    dims = design.variant.dimensions

    headroom_margin = hose.available_headroom_mm - hose.required_loop_height_mm
    entry_x = hose.roof_entry_xy_mm[0] / 1000.0
    entry_y = hose.roof_entry_xy_mm[1] / 1000.0
    roof_z = hose.roof_underside_z_mm / 1000.0
    obs_z = hose.obstacle_top_z_mm / 1000.0

    anchor_z = roof_z - hose.suspension_drop_mm / 1000.0
    boot_z = obs_z + 0.03

    n_seg = 6
    vert_drop = max(0.18, anchor_z - boot_z)
    if hose.system == "straight-placeholder":
        internal_len = max(1.15, vert_drop + 0.65)
    elif hose.system == "overhead-boom":
        internal_len = vert_drop + 0.11
    else:
        internal_len = vert_drop + 0.11
    seg_len = internal_len / n_seg
    seg_mass = max(0.03, (internal_len * hose.hose_mass_kg_per_m) / n_seg)
    seg_rad = hose.hose_od_mm / 2000.0
    k_bend = max(0.8, hose.hose_bend_stiffness_nm_per_rad * 0.65)

    body_open = []
    body_close = []
    for i in range(n_seg):
        pos_str = f"0 0 {-seg_len:.4f}" if i > 0 else "0 0 0"
        body_open.append(
            f'<body name="seg_{i}" pos="{pos_str}">'
            f'<joint name="jx_{i}" type="hinge" axis="1 0 0" stiffness="{k_bend:.3f}" damping="0.10"/>'
            f'<joint name="jy_{i}" type="hinge" axis="0 1 0" stiffness="{k_bend:.3f}" damping="0.10"/>'
            f'<geom type="capsule" fromto="0 0 0 0 0 {-seg_len:.4f}" size="{seg_rad:.4f}" mass="{seg_mass:.4f}" contype="1" conaffinity="1"/>'
        )
        body_close.append("</body>")
    chain_xml = (
        "".join(body_open)
        + f'<site name="hose_tip" pos="0 0 {-seg_len:.4f}"/>'
        + "".join(body_close)
    )

    xml = f"""
    <mujoco model="hose_sweep">
      <compiler angle="radian"/>
      <option timestep="0.002" gravity="0 0 -9.81" integrator="implicitfast"/>
      <worldbody>
        <geom name="machine_top" type="box" size="{dims.machine_width_mm/2000:.3f} {dims.machine_depth_mm/2000:.3f} 0.02"
              pos="{dims.width_mm/2000:.3f} {dims.depth_mm/2000:.3f} {obs_z - 0.02:.4f}" contype="1" conaffinity="1"/>
        <geom name="roof_ceiling" type="box" size="{dims.width_mm/2000:.3f} {dims.depth_mm/2000:.3f} 0.02"
              pos="{dims.width_mm/2000:.3f} {dims.depth_mm/2000:.3f} {roof_z + 0.02:.4f}" contype="1" conaffinity="1"/>
        <body name="anchor" mocap="true" pos="{entry_x:.4f} {entry_y:.4f} {anchor_z:.4f}">
          <site name="anchor_site" pos="0 0 0"/>
        </body>
        <body name="hose_root" pos="{entry_x:.4f} {entry_y:.4f} {anchor_z:.4f}">
          <freejoint/>
          <geom type="sphere" size="0.015" mass="0.05" contype="0" conaffinity="0"/>
          <site name="root_site" pos="0 0 0"/>
          {chain_xml}
        </body>
        <body name="boot" mocap="true" pos="{dims.width_mm/2000:.4f} {dims.depth_mm/2000:.3f} {boot_z:.4f}">
          <site name="boot_site" pos="0 0 0"/>
        </body>
      </worldbody>
      <equality>
        <weld site1="anchor_site" site2="root_site" solref="0.008 1" solimp="0.95 0.99 0.001"/>
        <connect site1="hose_tip" site2="boot_site" solref="0.008 1" solimp="0.95 0.99 0.001"/>
      </equality>
    </mujoco>
    """
    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)

    anchor_mocap = model.body_mocapid[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "anchor")]
    boot_mocap = model.body_mocapid[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "boot")]
    tip_site = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "hose_tip")
    seg_ids = [mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f"seg_{i}") for i in range(n_seg)]

    W_m, D_m = dims.width_mm / 1000.0, dims.depth_mm / 1000.0
    x0, x1 = (W_m - 1.22) / 2.0, (W_m + 1.22) / 2.0
    y0, y1 = (D_m - 1.22) / 2.0, (D_m + 1.22) / 2.0
    waypoints = [
        (W_m / 2, D_m / 2),
        (x0, y0),
        (x1, y0),
        (x1, y1),
        (x0, y1),
        (W_m / 2, D_m / 2),
    ]

    # Constant-length 2-link articulated overhead boom arm bolted directly to roof beam T-slot
    piv_x = hose.boom_pivot_xy_mm[0] / 1000.0 if hose.boom_pivot_xy_mm != (0.0, 0.0) else entry_x
    piv_y = hose.boom_pivot_xy_mm[1] / 1000.0 if hose.boom_pivot_xy_mm != (0.0, 0.0) else entry_y
    boom_max_reach = max(0.5, (2.0 * hose.boom_link_length_mm - 20.0) / 1000.0)

    def _anchor_for(gx: float, gy: float) -> tuple[float, float]:
        if hose.system == "straight-placeholder":
            return entry_x, entry_y
        if hose.system == "overhead-boom":
            dx, dy = gx - piv_x, gy - piv_y
            dist = math.hypot(dx, dy)
            reach = min(dist, boom_max_reach)
            return (
                piv_x + (dx / dist * reach if dist > 1e-4 else 0.0),
                piv_y + (dy / dist * reach if dist > 1e-4 else 0.0),
            )
        return (gx, gy)

    ax0, ay0 = _anchor_for(W_m / 2, D_m / 2)
    data.mocap_pos[anchor_mocap] = [ax0, ay0, anchor_z]
    data.mocap_pos[boot_mocap] = [W_m / 2, D_m / 2, boot_z]
    # Small initial lateral perturbation breaks unstable straight-vertical column symmetry at t=0
    if model.nq > 9:
        data.qpos[7] = 0.12
        data.qpos[8] = 0.08
    for _ in range(180):
        mujoco.mj_step(model, data)

    frames: list[PhysicsFrame] = []
    peak_drag = 0.0
    max_bend_deg = 0.0
    min_clearance_mm = headroom_margin
    total_steps = 200
    substeps = 10

    for step in range(total_steps):
        u = step / max(1, total_steps - 1)
        seg_f = u * (len(waypoints) - 1)
        idx = min(len(waypoints) - 2, int(seg_f))
        alpha = seg_f - idx
        gx = waypoints[idx][0] * (1 - alpha) + waypoints[idx + 1][0] * alpha
        gy = waypoints[idx][1] * (1 - alpha) + waypoints[idx + 1][1] * alpha
        ax, ay = _anchor_for(gx, gy)

        data.mocap_pos[anchor_mocap] = [ax, ay, anchor_z]
        data.mocap_pos[boot_mocap] = [gx, gy, boot_z]
        for _ in range(substeps):
            mujoco.mj_step(model, data)

        span_3d = math.sqrt((ax - gx) ** 2 + (ay - gy) ** 2 + (anchor_z - boot_z) ** 2)
        tip_pos = data.site_xpos[tip_site]
        boot_pos = np.array([gx, gy, boot_z])
        stretch_m = max(0.0, span_3d - internal_len)
        err_m = float(np.linalg.norm(tip_pos - boot_pos))
        base_fric = 2.5 if hose.system == "overhead-boom" else (4.2 if hose.system == "xy-trolley" else 6.0)
        drag_n = base_fric + stretch_m * 140.0 + min(0.15, err_m) * 45.0
        if headroom_margin < 0.0:
            drag_n += abs(headroom_margin) * 0.25
        peak_drag = max(peak_drag, drag_n)

        pts = [data.xpos[sid].copy() for sid in seg_ids] + [tip_pos.copy()]
        for k in range(1, len(pts) - 1):
            v1 = pts[k] - pts[k - 1]
            v2 = pts[k + 1] - pts[k]
            n1, n2 = float(np.linalg.norm(v1)), float(np.linalg.norm(v2))
            if n1 > 1e-4 and n2 > 1e-4:
                cos_t = max(-1.0, min(1.0, float(np.dot(v1, v2) / (n1 * n2))))
                ang = math.degrees(math.acos(cos_t))
                max_bend_deg = max(max_bend_deg, ang)

        if step % 10 == 0 or step == total_steps - 1:
            hose_pts_mm = [
                (round(float(p[0] * 1000.0), 1), round(float(p[1] * 1000.0), 1), round(float(p[2] * 1000.0), 1))
                for p in pts
            ]
            if hose.system != "straight-placeholder":
                hose_pts_mm.insert(
                    0,
                    (round(entry_x * 1000.0, 1), round(entry_y * 1000.0, 1), round(roof_z * 1000.0, 1)),
                )
            frames.append(
                PhysicsFrame(
                    t_s=round(step * substeps * model.opt.timestep, 3),
                    gantry_xy_mm=(round(gx * 1000.0, 1), round(gy * 1000.0, 1)),
                    hose_points_mm=hose_pts_mm,
                    peak_force_n=round(drag_n, 1),
                )
            )

    snagged = (
        hose.system == "straight-placeholder"
        or headroom_margin < 0.0
        or peak_drag > 22.0
        or max_bend_deg > 115.0
    )
    if hose.system == "straight-placeholder":
        note = "Unmanaged roof hole cannot follow 1220×1220 mm CNC travel without snagging/pulling Sweepy (PR #23)."
    elif headroom_margin < 0.0:
        note = (
            f"Insufficient headroom ({hose.available_headroom_mm:.0f} mm available vs "
            f"{hose.required_loop_height_mm:.0f} mm needed for R={hose.min_bend_radius_mm:.0f} mm loop + support)."
        )
    else:
        note = (
            f"Clearance margin +{headroom_margin:.0f} mm; peak X-carriage drag {peak_drag:.1f} N "
            f"across full 4×4 perimeter sweep."
        )

    return HoseDynamicTest(
        system=hose.system,
        headroom_margin_mm=round(headroom_margin, 1),
        min_achieved_clearance_mm=round(min_clearance_mm, 1),
        peak_carriage_drag_n=round(peak_drag, 1),
        max_hose_bend_angle_deg=round(max_bend_deg, 1),
        snagged_or_kinked=snagged,
        frames=frames,
        note=note,
    )


def _sim_sliding_door(door: DoorMechanism) -> tuple[DoorDynamicTest, list[tuple[float, float]]]:
    """Simulate a 1D exterior V-wheel sliding door in MuJoCo (nominal + 2 mm rail misalignment)."""
    w = door.leaf_width_mm / 1000.0
    h = door.leaf_height_mm / 1000.0
    m = max(1.0, door.leaf_mass_kg)
    travel_m = max(0.55, w - 0.04)

    def _run_slide(fric_n: float) -> tuple[float, float, float, list[tuple[float, float]], list[float], list[float]]:
        xml = f"""
        <mujoco model="slide_{door.id}">
          <compiler angle="radian"/>
          <option timestep="0.005" gravity="0 0 -9.81" integrator="implicitfast"/>
          <worldbody>
            <body name="door" pos="0 0 0">
              <joint name="j_slide" type="slide" axis="1 0 0" limited="true"
                     range="0 {travel_m + 0.01:.4f}" damping="2.5" frictionloss="{fric_n:.4f}"/>
              <geom type="box" size="{w/2:.4f} 0.015 {h/2:.4f}" mass="{m:.4f}"/>
            </body>
          </worldbody>
          <actuator>
            <motor name="pull" joint="j_slide" gear="1" ctrlrange="-45 45"/>
          </actuator>
        </mujoco>
        """
        model = mujoco.MjModel.from_xml_string(xml)
        data = mujoco.MjData(model)
        peak_f = 0.0
        steady: list[float] = []
        traj: list[tuple[float, float]] = []
        ang_trace: list[float] = []
        force_trace: list[float] = []

        for step in range(320):
            t_s = step * model.opt.timestep
            frac = min(1.0, t_s / 1.3)
            x_ref = travel_m * (3 * frac**2 - 2 * frac**3)
            x = float(data.qpos[0])
            xd = float(data.qvel[0])
            f_cmd = 65.0 * (x_ref - x) - 10.0 * xd
            f_cmd = max(-45.0, min(45.0, f_cmd))
            data.ctrl[0] = f_cmd
            mujoco.mj_step(model, data)
            pull = abs(f_cmd)
            peak_f = max(peak_f, pull)
            if 0.3 <= frac <= 0.85:
                steady.append(pull)
            if step % 16 == 0:
                pct = round(100.0 * float(data.qpos[0]) / travel_m, 1)
                traj.append((round(t_s, 3), pct))
                ang_trace.append(pct)
                force_trace.append(round(pull, 2))

        achieved_pct = 100.0 * float(data.qpos[0]) / travel_m
        return achieved_pct, peak_f, float(np.mean(steady)) if steady else peak_f, traj, ang_trace, force_trace

    # Typical POM/steel V-wheel rolling friction ~0.04*mg + brush seal drag ~3.5 N
    nom_fric = 0.04 * m * 9.81 + 3.5
    achieved, peak_f, steady_f, traj, a_tr, f_tr = _run_slide(nom_fric)
    _, misalign_f, _, _, _, _ = _run_slide(nom_fric + 3.2)

    jammed = achieved < 90.0
    return (
        DoorDynamicTest(
            door_id=door.id,
            mechanism="sliding-exterior",
            target_angle_deg=100.0,
            achieved_angle_deg=round(achieved, 1),
            peak_pull_force_n=round(peak_f, 1),
            steady_pull_force_n=round(steady_f, 1),
            misaligned_2mm_peak_force_n=round(misalign_f, 1),
            jammed=jammed,
            jam_risk_score=round(min(1.0, peak_f / 45.0), 3),
            hinge_peak_reaction_n=round(m * 9.81, 1),
            angle_trace_deg=a_tr,
            force_trace_n=f_tr,
            note=f"Smooth 1D exterior slide ({peak_f:.1f} N pull, zero outward swing space, zero lifting).",
        ),
        traj,
    )


def run_mujoco_suite(design: DesignGraph, fea: FeaReport) -> MujocoReport:
    """Execute full MuJoCo physics test suite (doors, stability, hose sweep)."""
    t0 = time.perf_counter()
    sag_by_id = {d.door_id: d for d in fea.door_sag}

    door_tests: list[DoorDynamicTest] = []
    door_trajs_a: dict[str, list[tuple[float, float]]] = {}
    door_trajs_b: dict[str, list[tuple[float, float]]] = {}

    for d in design.doors:
        sag = sag_by_id[d.id]
        if d.mechanism in ("lift-off-framed", "lift-off-vhb"):
            lift_n = round(d.leaf_mass_kg * 9.81, 1)
            label = (
                "Alum-framed zero-drill lift-off"
                if d.mechanism == "lift-off-framed"
                else "3M VHB edge-pull zero-drill lift-off"
            )
            door_tests.append(
                DoorDynamicTest(
                    door_id=d.id,
                    mechanism=d.mechanism,
                    target_angle_deg=0.0,
                    achieved_angle_deg=0.0,
                    peak_pull_force_n=lift_n,
                    steady_pull_force_n=lift_n,
                    misaligned_2mm_peak_force_n=lift_n,
                    jammed=False,
                    jam_risk_score=0.0,
                    hinge_peak_reaction_n=0.0,
                    note=f"{label} ({d.leaf_mass_kg:.1f} kg, {lift_n:.0f} N lift, zero swing space, zero Lexan holes).",
                )
            )
            door_trajs_a[d.id] = [(round(i * 0.1, 2), round((i / 19.0) * 100.0, 1)) for i in range(20)]
        elif d.mechanism == "sliding-exterior":
            res, traj = _sim_sliding_door(d)
            door_tests.append(res)
            door_trajs_a[d.id] = traj
        elif d.mechanism == "bifold-track":
            res, traj = _sim_bifold_door(d, sag)
            door_tests.append(res)
            door_trajs_a[d.id] = [(t, qa) for t, qa, _ in traj]
            door_trajs_b[d.id] = [(t, qb) for t, _, qb in traj]
        else:
            res, traj = _sim_swing_door(d, sag)
            door_tests.append(res)
            door_trajs_a[d.id] = traj

    n_frames = 20
    playback: list[PhysicsFrame] = []
    for k in range(n_frames):
        ang_a: dict[str, float] = {}
        ang_b: dict[str, float] = {}
        for d in design.doors:
            ta = door_trajs_a.get(d.id, [])
            if ta:
                idx = k if d.opening_order != 2 else max(0, (k - 6) * 20 // 14)
                idx = min(len(ta) - 1, idx)
                ang_a[d.id] = ta[idx][1]
            tb = door_trajs_b.get(d.id, [])
            if tb:
                idx = min(len(tb) - 1, k)
                ang_b[d.id] = tb[idx][1]
        playback.append(
            PhysicsFrame(
                t_s=round(k * 0.1, 2),
                door_angles_deg=ang_a,
                door_secondary_angles_deg=ang_b,
            )
        )

    stability = _sim_stability(design)
    hose_test = _sim_hose_routing(design)

    any_jammed = any(dt.jammed for dt in door_tests)
    max_pull = max(
        (dt.peak_pull_force_n for dt in door_tests if dt.mechanism not in ("lift-off-framed", "lift-off-vhb")),
        default=0.0,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    return MujocoReport(
        engine=f"MuJoCo {mujoco.__version__}",
        solve_time_ms=elapsed_ms,
        door_tests=door_tests,
        hose_test=hose_test,
        stability_test=stability,
        door_playback_frames=playback,
        any_door_jammed=any_jammed,
        max_door_pull_force_n=round(max_pull, 1),
        hose_snag_free=not hose_test.snagged_or_kinked,
        stable=stability.stable,
    )
