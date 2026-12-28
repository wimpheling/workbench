"""What happens when the cutter throws something at a wall or a door.

A thrown piece cannot leave faster than the cutting edge that hits it, so its speed is set by
the largest bit and the router speed. Two questions follow: does the sheet stop it, and does
the door stay shut? The first compares impact energy with puncture energy. The second steps
the piece, the flexing sheet and the hinged door through the hit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .catalog import PANELS
from .mujoco_sim import MAGNET_N
from .schema import DesignGraph, DoorMechanism, InvariantResult, PanelElement

BIT_MM = 25.0
RPM = 18000.0
EDGE_SPEED = math.pi * BIT_MM / 1000 * RPM / 60  # m/s

# Polycarbonate puncture: 60 J with a 20 mm dart (ISO 6603-2, Makrolon 2800, taken as 3 mm thick).
# 0.7 allows for ageing, scratches and screw holes.
PC_PUNCTURE_J, PC_TEST_MM, DART_MM, PC_AGE = 60.0, 3.0, 20.0, 0.7
# Plywood: no published figure found. Work to push out a plug, with through-thickness shear strength low/likely (MPa)
# and force falling to zero over the thickness (low) or held across it (likely).
PLY_SHEAR = {"low": (7.0, 0.5), "likely": (10.0, 1.0)}

CATCH_N, CATCH_REACH = MAGNET_N, 0.003  # the gap where the magnet lets go is assumed
LATCH_K = 2.0e5  # N/m, turn button, block and door edge together, assumed
LATCH_LIMIT_N = 1500.0  # per latch: 30x5 mm steel bar, glued and screwed block. Two per door. Assumed
CONTACT_K = 1.0e6  # N/m, local crushing


@dataclass(frozen=True)
class Threat:
    name: str
    mass_kg: float
    contact_mm: float  # width of the face or corner that hits

    @property
    def energy_j(self) -> float:
        return 0.5 * self.mass_kg * EDGE_SPEED**2


THREATS = [
    Threat("broken 6 mm bit, 10 g", 0.010, 6.0),
    Threat("steel nut or clamp part, 30 g", 0.030, 13.0),
    Threat("wood offcut, 100 g", 0.100, 30.0),
]
OFFCUT = THREATS[-1]


def stop_energy_j(kind: str, thickness_mm: float, contact_mm: float, case: str = "low") -> float:
    """Energy needed to punch a piece this wide through a sheet."""
    if kind == "polycarbonate":
        return PC_PUNCTURE_J * PC_AGE * thickness_mm / PC_TEST_MM * contact_mm / DART_MM
    tau, shape = PLY_SHEAR[case]
    return shape * math.pi * contact_mm * thickness_mm**2 * tau / 1000


def sheet_margin(design: DesignGraph, pnl: PanelElement, case: str = "low") -> tuple[float, Threat]:
    """Worst ratio of stopping energy to impact energy. A sheet glued behind this one adds its thickness."""
    spec = PANELS[pnl.catalog_id]
    # The upper and lower liners sit side by side, not on top of each other.
    t = pnl.thickness_mm + max((p.thickness_mm for p in design.panels if p.id.startswith(f"liner-{pnl.id}-")), default=0.0)
    rows = [(stop_energy_j(spec.material_kind, t, th.contact_mm, case) / th.energy_j, th) for th in THREATS]
    return min(rows, key=lambda r: r[0])


@dataclass(frozen=True)
class DoorHit:
    door_id: str
    opens_mm: float  # furthest movement of the free edge
    latch_n: float
    sheet_flex_mm: float


def hit_door(door: DoorMechanism, pane: PanelElement, threat: Threat, latched: bool, seconds: float = 0.15, dt: float = 1e-5) -> DoorHit:
    """One piece hitting the middle of a closed door. States: piece, sheet centre, door angle, and their speeds."""
    spec = PANELS[pane.catalog_id]
    t, a, b = sorted(pane.size_mm)
    if pane.free_span_mm:
        a, b = sorted(pane.free_span_mm)
    t, a, b, width = t / 1000, a / 1000, b / 1000, door.leaf_width_mm / 1000
    e = spec.e_mpa * 1e6
    al, be = math.pi / a, math.pi / b
    k1 = e * t**3 / (12 * (1 - spec.poisson**2)) * (al**2 + be**2) ** 2 * a * b / 4
    k3 = e * t * (al**4 + be**4) / 16 * a * b / 4
    m_sheet = spec.density_kg_per_m3 * t * a * b / 4
    inertia = door.leaf_mass_kg * width**2 / 3
    arm = width / 2

    damp = 2 * 0.03 * math.sqrt(k1 * m_sheet)
    x = w = th = vw = vth = 0.0  # piece, sheet centre (both from the wall line) and door angle
    vx = EDGE_SPEED
    top_edge = top_latch = top_flex = gain = 0.0
    # Semi-implicit Euler. The step is about a twentieth of the fastest contact period.
    for _ in range(round(seconds / dt)):
        flex, vflex = w - th * arm, vw - vth * arm
        contact = CONTACT_K * max(0.0, x - w)
        sheet = k1 * flex + k3 * flex**3 + damp * vflex
        edge = th * width
        if edge <= 0:
            hold = LATCH_K * edge  # the frame stops it closing further
        elif latched:
            hold = LATCH_K * edge
            top_latch = max(top_latch, hold)
        else:
            hold = CATCH_N * max(0.0, 1 - edge / CATCH_REACH)
        vx -= contact / threat.mass_kg * dt
        vw += (contact - sheet) / m_sheet * dt
        vth += (sheet * arm - hold * width) / inertia * dt
        x, w, th = x + vx * dt, w + vw * dt, th + vth * dt
        top_edge, top_flex = max(top_edge, th * width), max(top_flex, w - th * arm)
        flex = w - th * arm
        stored = (threat.mass_kg * vx**2 + m_sheet * vw**2 + inertia * vth**2 + k1 * flex**2 + k3 * flex**4 / 2 + CONTACT_K * max(0.0, x - w) ** 2) / 2
        if latched or th < 0:
            stored += LATCH_K * (th * width) ** 2 / 2
        gain = max(gain, stored / threat.energy_j)
    if gain > 1.05:
        raise RuntimeError(f"{door.id}: impact run gained energy ({gain:.2f} times the hit)")
    return DoorHit(door.id, top_edge * 1000, top_latch, top_flex * 1000)


def latched_doors(design: DesignGraph) -> set[str]:
    """Doors with a turn button, plus partners pinned behind a latched door's cover strip."""
    own = {d.id for d in design.doors if any(p.id.startswith(f"latch-{d.id}-") for p in design.visual_parts)}
    pinned = {d.id for d in design.doors if d.opening_order == 2 and d.mechanism == "swing"
              and any(o.id in own and o.opening_order == 1 and o.id.split("-")[0] == d.id.split("-")[0] for o in design.doors)}
    return own | pinned


def door_hits(design: DesignGraph) -> list[DoorHit]:
    held = latched_doors(design)
    panes = {p.id: p for p in design.panels}
    return [hit_door(d, panes[f"{d.id}-glazing"], OFFCUT, d.id in held) for d in design.doors if d.mechanism == "swing" and f"{d.id}-glazing" in panes]


def impact_invariants(design: DesignGraph) -> list[InvariantResult]:
    out: list[InvariantResult] = []

    def check(cid: str, title: str, val: float, lim: float, unit: str, cmp: str, msg: str) -> None:
        ok = val <= lim if cmp == "<=" else val >= lim
        out.append(InvariantResult(id=cid, category="structure", severity="advisory", status="pass" if ok else "warn", title=title, measured=round(val, 2),
                                   limit=lim, unit=unit, comparison=cmp, provenance="assumed", message=msg))  # type: ignore[arg-type]

    speed = f"{EDGE_SPEED:.0f} m/s, the edge speed of a {BIT_MM:.0f} mm bit at {RPM:.0f} rpm"
    panes = [p for p in design.panels if p.id.endswith("-glazing")]
    beside = [p for p in design.panels if p.id == "wall-left-front"]
    rest = [p for p in design.panels if p.id.startswith(("wall-", "hatch-")) and p not in beside]
    for cid, title, group in (("HAZ-01", "Clear doors stop a thrown piece", panes), ("HAZ-02", "Wall beside the operator stops a thrown piece", beside),
                              ("HAZ-03", "Other walls and rear panels stop a thrown piece", rest)):
        (m, th), p = min(((sheet_margin(design, p), p) for p in group), key=lambda r: r[0][0])
        likely = sheet_margin(design, p, "likely")[0]
        extra = "" if group is panes else f" ({likely:.1f} times at likely plywood strength)"
        check(cid, title, m, 1.0, "x energy", ">=", f"{p.id} stops {m:.1f} times the energy of the worst case, a {th.name} at {speed}{extra}.")
    hits = door_hits(design)
    worst = max(hits, key=lambda h: h.opens_mm)
    force = max(h.latch_n for h in hits) / 2
    check("HAZ-04", "Doors stay shut when hit", worst.opens_mm, 15.0, "mm", "<=",
          f"A 100 g offcut moves the free edge of {worst.door_id} by {worst.opens_mm:.0f} mm" + ("; it springs back shut." if force else "; only a magnet holds it."))
    if force:
        check("HAZ-05", "Door latches survive the hit", force, LATCH_LIMIT_N, "N", "<=", f"Peak {force:.0f} N on each of the two latches.")
    return out


__all__ = ["OFFCUT", "THREATS", "door_hits", "hit_door", "impact_invariants", "latched_doors", "sheet_margin", "stop_energy_j"]
