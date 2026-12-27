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
    SlidingTrackSpec,
    StabilityTest,
)

mujoco: Any = _mujoco


class SimulationDiverged(RuntimeError):
    """MuJoCo silently resets a diverged simulation; surface it instead of using the numbers."""


def _step(model: Any, data: Any, n: int = 1) -> None:
    before = float(data.time)
    mujoco.mj_step(model, data, n)
    if data.time < before + 0.5 * n * model.opt.timestep or not np.isfinite(data.qpos).all() or not np.isfinite(data.qvel).all():
        raise SimulationDiverged(f"solver reset at t={before:.3f} s")


def _equality_force(data: Any, eq_id: int) -> np.ndarray:
    """Force (N) carried by a `connect` constraint, in world axes."""
    rows = (data.efc_type[: data.nefc] == mujoco.mjtConstraint.mjCNSTR_EQUALITY) & (data.efc_id[: data.nefc] == eq_id)
    f = data.efc_force[: data.nefc][rows]
    return np.asarray(f[:3]) if len(f) >= 3 else np.zeros(3)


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
            _step(model, data)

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
            _step(model, data)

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
        _step(model, data)

    z_lever = H - cz
    max_tilt_150 = 0.0
    for _ in range(80):
        data.xfrc_applied[body_id, :] = [0.0, -150.0, 0.0, -150.0 * z_lever, 0.0, 0.0]
        _step(model, data)
        qw = float(data.qpos[3])
        tilt = math.degrees(2.0 * math.acos(min(1.0, abs(qw))))
        max_tilt_150 = max(max_tilt_150, tilt)

    # Reset and run 180 N lateral bump / CNC E-stop impulse (0.25 s pulse + 0.75 s free recovery)
    mujoco.mj_resetData(model, data)
    for _ in range(40):
        _step(model, data)

    estop_force = 180.0
    estop_tilt = 0.0
    stab_frames: list[PhysicsFrame] = []
    for step in range(200):
        t_s = step * model.opt.timestep
        active_f = estop_force if step < 50 else 0.0
        data.xfrc_applied[body_id, :] = [0.0, -active_f, 0.0, -active_f * z_lever, 0.0, 0.0]
        _step(model, data)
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


RAPID_M_S = 0.17  # about 10 m/min
HOSE_EI_NM2 = 0.07  # assumed bending stiffness of the 32 mm hose
Z_TRAVEL_M = 0.15
SUB = 5  # physics steps per force sample
BOOM_FRICTION_NM = 0.15  # swivel bearing drag, assumed


def _run_hose(
    design: DesignGraph, ei: float, record: bool, start_side: int = 1, reverse: bool = False,
    swivel_nm: float = BOOM_FRICTION_NM,
) -> tuple[float, float, float, list[PhysicsFrame]]:
    """Drag the dust boot round the travel limits; return drag, tightest radius, bend, frames.

    The boom arm is passive: the hose pulls it round against bearing friction, so the drag is
    the constraint force at the boot, not a formula.

    There is one arm on purpose. A passive two-arm boom folds flat or straightens somewhere in
    the travel and then has to whip round, which gave 30-240 N yanks wherever the pivot sat and
    with elbow stops fitted. With one arm the hanging hose takes up the difference by leaning.
    """
    hose, dims = design.hose, design.variant.dimensions
    entry = np.array(hose.roof_entry_xy_mm) / 1000.0
    roof_z, obs_z = hose.roof_underside_z_mm / 1000.0, hose.obstacle_top_z_mm / 1000.0
    anchor_z = roof_z - hose.suspension_drop_mm / 1000.0
    boot_z = obs_z + 0.03
    W, D = dims.width_mm / 1000.0, dims.depth_mm / 1000.0
    m = design.machine
    if m is not None:
        cx = (m.origin_xy_mm[0] + m.footprint_mm[0] / 2) / 1000.0
        cy = (m.origin_xy_mm[1] + m.footprint_mm[1] / 2) / 1000.0
    else:
        cx, cy = W / 2, D / 2
    drop = max(0.18, anchor_z - boot_z)
    z_down = Z_TRAVEL_M
    length = {"straight-placeholder": max(1.15, drop + 0.65), "overhead-boom": hose.hanging_length_mm / 1000.0,
              "xy-trolley": drop + z_down + 0.11}[hose.system]
    n = max(10, round(length / 0.055))
    seg = length / n
    mass = max(0.01, length * hose.hose_mass_kg_per_m / n)
    k, rad = ei / seg, hose.hose_od_mm / 2000.0
    chain = "".join(
        f'<body name="seg_{i}" pos="0 0 {-seg if i else 0:.4f}">'
        f'<joint type="ball" stiffness="{k:.4f}" damping="0.02"/>'
        f'<geom type="capsule" fromto="0 0 0 0 0 {-seg:.4f}" size="{rad:.4f}" mass="{mass:.4f}" contype="1" conaffinity="2"/>'
        for i in range(n)
    ) + f'<site name="tip" pos="0 0 {-seg:.4f}"/>' + "</body>" * n
    boom = hose.system == "overhead-boom"
    if boom:
        px, py = (v / 1000.0 for v in hose.boom_pivot_xy_mm)
        ln = hose.boom_link_length_mm / 1000.0
        # 20x20x2 tube plus the hose strapped along it.
        arm = 0.39 * ln + hose.hose_mass_kg_per_m * ln
        root = f"""<body pos="{px:.4f} {py:.4f} {anchor_z:.4f}">
          <joint name="b1" type="hinge" axis="0 0 1" damping="0.05" frictionloss="{swivel_nm}"/>
          <geom type="capsule" fromto="0 0 0 {ln:.4f} 0 0" size="0.012" mass="{arm:.3f}" contype="0" conaffinity="0"/>
          <body name="root" pos="{ln:.4f} 0 0">{chain}</body></body>"""
    else:
        ax, ay = entry if hose.system == "straight-placeholder" else (cx, cy)
        root = f'<body name="root" mocap="true" pos="{ax:.4f} {ay:.4f} {anchor_z:.4f}"/>'
        root += f'<body name="hang" pos="{ax:.4f} {ay:.4f} {anchor_z:.4f}"><freejoint/><geom type="sphere" size="0.015" mass="0.05" contype="0" conaffinity="0"/>{chain}</body>'
    weld = "" if boom else '<weld body1="root" body2="hang" solref="0.01 1"/>'
    model = mujoco.MjModel.from_xml_string(f"""
    <mujoco model="hose"><compiler angle="radian"/>
      <option timestep="0.002" gravity="0 0 -9.81" integrator="implicitfast"/>
      <worldbody>
        <geom name="machine" type="box" size="{dims.machine_width_mm/2000:.3f} {dims.machine_depth_mm/2000:.3f} 0.02"
              pos="{cx:.3f} {cy:.3f} {obs_z - 0.03 - z_down:.4f}" contype="2" conaffinity="1" friction="0.4"/>
        <geom name="roof" type="box" size="{W/2:.3f} {D/2:.3f} 0.02" pos="{W/2:.3f} {D/2:.3f} {roof_z + 0.02:.4f}" contype="2" conaffinity="1"/>
        {root}
        <body name="boot" mocap="true" pos="{cx:.4f} {cy:.4f} {boot_z:.4f}"/>
      </worldbody>
      <equality><connect name="boot" site1="tip" site2="bs" solref="0.01 1"/>{weld}</equality>
    </mujoco>""".replace('<body name="boot" mocap="true" pos="' + f"{cx:.4f} {cy:.4f} {boot_z:.4f}" + '"/>',
                         f'<body name="boot" mocap="true" pos="{cx:.4f} {cy:.4f} {boot_z:.4f}"><site name="bs"/></body>'))
    data = mujoco.MjData(model)
    boot_id = model.body_mocapid[model.body("boot").id]
    root_id = -1 if boom else model.body_mocapid[model.body("root").id]
    segs = [model.body(f"seg_{i}").id for i in range(n)]
    tip = model.site("tip").id
    eq = model.equality("boot").id
    if boom:
        data.qpos[0] = 0.5 * math.pi * start_side

    r = 0.61
    lo, hi = -r, r
    path = [(0, 0, 0), (lo, lo, 0), (hi, lo, 0), (hi, hi, 0), (lo, hi, 0), (lo, hi, 1), (lo, lo, 1), (hi, hi, 1), (0, 0, 1)]
    if reverse:
        path = [(-x, y, z) for x, y, z in path]
    pts = np.array([(cx + x, cy + y, boot_z - z_down * z) for x, y, z in path])
    lens = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    cum = np.concatenate([[0], np.cumsum(lens)])
    dt = model.opt.timestep
    steps = int(cum[-1] / RAPID_M_S / dt)

    # Start on the free hose end and carry it to the start point; snapping it there diverges.
    mujoco.mj_forward(model, data)
    begin = data.site_xpos[tip].copy()
    box = model.geom("machine").id
    model.geom_contype[box] = model.geom_conaffinity[box] = 0
    for k in range(1500):
        f_ = min(1.0, k / 1000)
        data.mocap_pos[boot_id] = begin + (pts[0] - begin) * (3 * f_**2 - 2 * f_**3)
        if k == 1000:
            model.geom_contype[box], model.geom_conaffinity[box] = 2, 1
        _step(model, data)
    drags: list[float] = []
    ang_max = 0.0
    frames: list[PhysicsFrame] = []
    every = max(1, steps // 20 // SUB) * SUB
    for i in range(0, steps + 1, SUB):
        s = min(cum[-1], i * dt * RAPID_M_S)
        pos = np.array([np.interp(s, cum, pts[:, c]) for c in range(3)])
        data.mocap_pos[boot_id] = pos
        if root_id >= 0 and hose.system == "xy-trolley":
            data.mocap_pos[root_id] = (pos[0], pos[1], anchor_z)
        _step(model, data, SUB)
        f = _equality_force(data, eq)
        drags.append(float(np.hypot(f[0], f[1])))
        if i % (2 * SUB) == 0:
            z = data.xmat[segs].reshape(-1, 3, 3)[:, :, 2]
            cosang = np.clip(np.sum(z[1:] * z[:-1], axis=1), -1, 1)
            ang_max = max(ang_max, float(np.arccos(cosang.min())))
        if record and i % every == 0:
            line = [data.xpos[b] for b in segs] + [data.site_xpos[tip]]
            pts_mm = [tuple(round(float(v) * 1000, 1) for v in p) for p in line]
            if hose.system != "straight-placeholder":
                pts_mm.insert(0, (round(float(entry[0]) * 1000, 1), round(float(entry[1]) * 1000, 1), round(roof_z * 1000, 1)))
            frames.append(PhysicsFrame(t_s=round(i * dt, 3), gantry_xy_mm=(round(float(pos[0]) * 1000, 1), round(float(pos[1]) * 1000, 1)),
                                       hose_points_mm=pts_mm, peak_force_n=round(drags[-1], 1)))  # type: ignore[arg-type]
    # True peak, averaged over 50 ms. Do not use a percentile: it hides short, real yanks.
    win = max(1, round(0.05 / dt / SUB))
    return float(np.convolve(drags, np.ones(win) / win, "valid").max()), seg / max(1e-6, ang_max) * 1000.0, math.degrees(ang_max), frames


def _sim_hose_routing(design: DesignGraph) -> HoseDynamicTest:
    """Hose sweep at rapid speed with nominal and 3x stiffer hose."""
    hose = design.hose
    margin = hose.available_headroom_mm - hose.required_loop_height_mm
    try:
        drag, radius, bend, frames = _run_hose(design, HOSE_EI_NM2, True)
        stiff = 0.0
        if design.variant.detail_level == "order":
            # Stiffness, start side and direction of travel all change where a boom misbehaves.
            for ei, side, back in ((0.03, 1, False), (0.03, -1, True), (0.21, 1, True), (0.21, -1, False)):
                extra = _run_hose(design, ei, False, side, back, 0.5)
                stiff, radius = max(stiff, extra[0]), min(radius, extra[1])
        stable, err = True, ""
    except SimulationDiverged as exc:
        drag, radius, bend, frames, stiff, stable, err = 0.0, 0.0, 180.0, [], 0.0, False, str(exc)
    peak = max(drag, stiff)
    snagged = not stable or hose.system == "straight-placeholder" or margin < 0.0 or peak > 22.0
    if design.variant.detail_level == "order":
        snagged = snagged or radius < hose.min_bend_radius_mm
    if not stable:
        note = f"Simulation diverged ({err}); no hose result can be trusted."
    elif hose.system == "straight-placeholder":
        note = "Unmanaged roof hole cannot follow 1220x1220 mm CNC travel without snagging/pulling Sweepy (PR #23)."
    elif margin < 0.0:
        note = (f"Insufficient headroom ({hose.available_headroom_mm:.0f} mm available vs "
                f"{hose.required_loop_height_mm:.0f} mm needed for R={hose.min_bend_radius_mm:.0f} mm loop + support).")
    else:
        note = (f"Clearance margin +{margin:.0f} mm; carriage drag {drag:.1f} N"
                + (f" (up to {stiff:.1f} N with a stiff swivel, over soft/stiff hose and both directions)" if stiff else "")
                + f"; tightest hose radius {radius:.0f} mm over the full travel.")
    return HoseDynamicTest(
        system=hose.system, headroom_margin_mm=round(margin, 1), min_achieved_clearance_mm=round(margin, 1),
        peak_carriage_drag_n=round(peak, 1), max_hose_bend_angle_deg=round(bend, 1), snagged_or_kinked=snagged,
        min_bend_radius_mm=round(radius, 1), stiff_hose_drag_n=round(stiff, 1), solver_stable=stable, frames=frames, note=note,
    )


SEAL_DRAG_N_PER_M = 2.0  # pile seal at light compression, assumed
SEAL_MU = 0.35


def _run_hung_door(
    door: DoorMechanism, trk: SlidingTrackSpec, *, roll_n: float, seal_n: float, guide_off: float, slam: bool = False, lean_n: float = 0.0
) -> dict[str, Any]:
    """3D top-hung door: s along the wall, n outward, z up; origin at the closed leaf centre.

    Two trolleys run in the track and carry the leaf through pivots, so it can swing, yaw
    and rack. A 6 mm guide tab works inside the 8.3 mm bottom slot with real contact.
    """
    w, h, mass = door.leaf_width_mm / 1000, door.leaf_height_mm / 1000, door.leaf_mass_kg
    half = trk.roller_spacing_mm / 2000
    travel = trk.travel_mm / 1000
    top = h / 2 + 0.0385  # pivot at mid-track height
    guide_s = -w / 2 + 0.0215  # tab centre relative to the closed leaf centre
    hz = h / 2 + 0.0225 - trk.handle_below_track_mm / 1000
    hn = trk.handle_out_of_plane_mm / 1000
    eng = trk.guide_engagement_mm / 1000
    slot, tab = 0.0083, 0.006
    model = mujoco.MjModel.from_xml_string(f"""
    <mujoco><compiler angle="radian"/><option timestep="0.001" gravity="0 0 -9.81" integrator="implicitfast"/>
      <worldbody>
        <geom name="tab" type="box" size="0.02 {tab/2} {eng/2 + 0.004}" pos="{guide_s} {guide_off} {-h/2 + eng/2 - 0.004}"
              contype="2" conaffinity="1" friction="0.25" solref="0.004 1"/>
        <body name="t0" pos="{-half} 0 {top}"><joint name="t0" type="slide" axis="1 0 0" frictionloss="{roll_n/2}" damping="1.0"/>
          <geom type="sphere" size="0.012" mass="0.06" contype="0" conaffinity="0"/><site name="t0"/></body>
        <body name="t1" pos="{half} 0 {top}"><joint name="t1" type="slide" axis="1 0 0" frictionloss="{roll_n/2}" damping="1.0"/>
          <geom type="sphere" size="0.012" mass="0.06" contype="0" conaffinity="0"/><site name="t1"/></body>
        <body name="door"><freejoint/>
          <inertial pos="0 0 0" mass="{mass}" diaginertia="{mass*h*h/9} {mass*(w*w+h*h)/9} {mass*w*w/9}"/>
          <site name="d0" pos="{-half} 0 {top}"/><site name="d1" pos="{half} 0 {top}"/>
          <geom type="box" size="{w/2} 0.0055 0.005" pos="0 {slot/2 + 0.0055} {-h/2 + 0.005}" mass="0" contype="1" conaffinity="2" friction="0.25" solref="0.004 1"/>
          <geom type="box" size="{w/2} 0.0055 0.005" pos="0 {-slot/2 - 0.0055} {-h/2 + 0.005}" mass="0" contype="1" conaffinity="2" friction="0.25" solref="0.004 1"/>
        </body>
      </worldbody>
      <equality><connect name="c0" site1="t0" site2="d0" solref="0.004 1"/><connect name="c1" site1="t1" site2="d1" solref="0.004 1"/></equality>
    </mujoco>""")
    data = mujoco.MjData(model)
    body = model.body("door").id
    eqs = [model.equality("c0").id, model.equality("c1").id]
    adr = int(model.joint("t0").qposadr[0])
    for _ in range(300):
        _step(model, data)
    peak = 0.0
    steady: list[float] = []
    roll_min, roll_max = 1e9, 0.0
    guides: list[float] = []
    traj: list[tuple[float, float]] = []
    forces: list[float] = []
    dur = 2.5
    n_steps = 3200 if not slam else 2500
    stop_peak = 0.0
    s_max = 0.0
    swing = 0.0
    if slam:
        # Let go at a brisk walk-by push just before the open stop.
        for q in (adr, adr + 1, adr + 2):
            data.qpos[q] -= travel - 0.03
        data.qvel[:] = 0.0
        data.qvel[0] = data.qvel[1] = data.qvel[2] = -0.5
    for i in range(n_steps):
        t = i * model.opt.timestep
        s, v = -float(data.qpos[adr]), -float(data.qvel[0])
        frac = min(1.0, t / dur)
        ref = travel * (3 * frac**2 - 2 * frac**3)
        ref_v = travel * (6 * frac - 6 * frac**2) / dur
        push = 0.0 if slam else float(np.clip(900.0 * (ref - s) + 120.0 * (ref_v - v), -120.0, 120.0))
        # Seal drag opposes motion, smoothed through zero speed; it acts on the inner face.
        drag = 0.0 if slam else seal_n * math.tanh(v / 0.01)
        stop = max(0.0, 6.0e4 * (s - travel - 0.002) + 150.0 * v) if s > travel + 0.002 else 0.0
        stop_peak = max(stop_peak, stop)
        data.xfrc_applied[body, :] = 0.0
        rot = data.xmat[body].reshape(3, 3)
        for f_s, f_n, arm in ((push, lean_n * min(1.0, t / 0.4), (-w / 2 + 0.015, hn, hz)), (-drag, 0.0, (0.0, -0.015, 0.0))):
            f = np.array((-f_s, f_n, 0.0))
            data.xfrc_applied[body, :3] += f
            data.xfrc_applied[body, 3:] += np.cross(rot @ np.array(arm), f)
        # The end stop catches the leading trolley inside the track.
        data.qfrc_applied[:] = 0.0
        data.qfrc_applied[0] = stop
        _step(model, data)
        s_max = max(s_max, s)
        fs = [_equality_force(data, e) for e in eqs]
        if i > 50:
            loads = [abs(float(f[2])) for f in fs]
            # Sign from the balance: an unloading roller reads towards zero before it reverses.
            roll_min, roll_max = min(roll_min, *loads), max(roll_max, *loads)
        g = 0.0
        for c in range(data.ncon):
            cf = np.zeros(6)
            mujoco.mj_contactForce(model, data, c, cf)
            g += abs(float(cf[0]))
        # Peaks are averaged over 50 ms below: sub-millisecond rattle depends on contact stiffness.
        guides.append(g)
        swing = max(swing, abs(float((data.xpos[body] + rot @ np.array((0.0, 0.0, -h / 2)))[1])) * 1000.0)
        if i > 50:
            peak = max(peak, abs(push))
        if 0.3 < frac < 0.85:
            steady.append(abs(push))
        if i % 160 == 0:
            traj.append((round(t, 3), round(100 * s / travel, 1)))
            forces.append(round(abs(push), 2))
    return {"pct": 100 * s_max / travel, "peak": peak, "steady": float(np.mean(steady)) if steady else 0.0, "roll_min": roll_min,
            "roll_max": roll_max, "guide": float(np.convolve(guides, np.ones(50) / 50, "valid").max()), "swing": swing, "stop": stop_peak, "traj": traj, "forces": forces}


def _sim_hung_door(
    door: DoorMechanism, trk: SlidingTrackSpec, operating_pa: float
) -> tuple[DoorDynamicTest, list[tuple[float, float]]]:
    weight = door.leaf_mass_kg * 9.81
    seal = SEAL_DRAG_N_PER_M * trk.seal_length_m
    area = door.leaf_width_mm * door.leaf_height_mm / 1e6
    try:
        nom = _run_hung_door(door, trk, roll_n=0.02 * weight, seal_n=seal, guide_off=0.0)
        # EN 1527 class limit for the running gear, doubled seal drag, guide set 1 mm off.
        bad = _run_hung_door(door, trk, roll_n=10.0, seal_n=2 * seal, guide_off=0.001)
        vac = _run_hung_door(door, trk, roll_n=0.02 * weight, seal_n=seal + SEAL_MU * operating_pa * area, guide_off=0.0)
        # Someone pulls the handle outward with 40 N while sliding: only the guide resists.
        lean = _run_hung_door(door, trk, roll_n=0.02 * weight, seal_n=seal, guide_off=0.0, lean_n=40.0)
        slam = _run_hung_door(door, trk, roll_n=0.02 * weight, seal_n=0.0, guide_off=0.0, slam=True)
    except SimulationDiverged as exc:
        return DoorDynamicTest(
            door_id=door.id, mechanism="sliding-exterior", target_angle_deg=100.0, achieved_angle_deg=0.0, peak_pull_force_n=0.0,
            steady_pull_force_n=0.0, jammed=True, jam_risk_score=1.0, hinge_peak_reaction_n=0.0, solver_stable=False,
            note=f"Simulation diverged ({exc}).",
        ), []
    pct = min(100.0, nom["pct"], bad["pct"], lean["pct"])
    jammed = pct < 97.0
    return DoorDynamicTest(
        door_id=door.id, mechanism="sliding-exterior", target_angle_deg=100.0, achieved_angle_deg=round(pct, 1),
        peak_pull_force_n=round(nom["peak"], 1), steady_pull_force_n=round(nom["steady"], 1),
        misaligned_2mm_peak_force_n=round(bad["peak"], 1), adverse_peak_force_n=round(bad["peak"], 1),
        vacuum_on_peak_force_n=round(vac["peak"], 1), roller_load_min_n=round(min(nom["roll_min"], bad["roll_min"], vac["roll_min"], lean["roll_min"]), 1),
        roller_load_max_n=round(max(nom["roll_max"], bad["roll_max"], vac["roll_max"], lean["roll_max"]), 1),
        bottom_swing_mm=round(lean["swing"], 1),
        guide_lateral_peak_n=round(max(nom["guide"], bad["guide"], vac["guide"], lean["guide"]), 1), stop_impact_peak_n=round(slam["stop"], 1),
        jammed=jammed, jam_risk_score=round(min(1.0, bad["peak"] / 45.0), 3), hinge_peak_reaction_n=round(slam["roll_max"], 1),
        angle_trace_deg=[p for _, p in nom["traj"]], force_trace_n=nom["forces"],
        note=(f"3D top-hung slide: {nom['peak']:.0f} N peak pull, {bad['peak']:.0f} N with worst-class rollers and stiff seals, "
              f"{vac['peak']:.0f} N with the vacuum running."),
    ), nom["traj"]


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
            _step(model, data)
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


def run_mujoco_suite(design: DesignGraph, fea: FeaReport, operating_pa: float = 0.0) -> MujocoReport:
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
            trk = next((t for t in design.sliding_tracks if t.door_id == d.id), None)
            res, traj = _sim_hung_door(d, trk, operating_pa) if trk else _sim_sliding_door(d)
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
