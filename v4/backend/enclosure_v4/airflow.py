"""Vacuum / inlet / leakage network: what suction the enclosure really sees.

The concept checks used a fixed 400 Pa. Here the vacuum's own curve is balanced
against hose losses, the filter and maze, and seam leakage, for clean, loaded
and fully blocked inlets. Loss coefficients are handbook values and the leakage
gaps are assumptions, so results are bounds, not measurements.
"""

from __future__ import annotations

import math

from scipy.optimize import brentq

from .schema import AirflowCase, AirflowReport, DesignGraph

RHO = 1.2
CP = 1005.0
VAC_PMAX = 21000.0  # Pa, AERO 21-21 class listing
VAC_QMAX = 3600.0 / 60000.0  # m3/s, AERO 21-21 class listing
HOSE_BORE = 0.032
HOSE_LENGTH = 6.5  # m, vacuum to dust boot
HOSE_F = 0.035  # corrugated
HOSE_K = 4.0  # boot, two swept elbows, bulkhead
MAZE_K = 6.5  # three turns plus entry and exit
FILTER_PA_PER_MPS = 40.0  # clean G4 mat
FILTER_AREA = 0.240 * 0.080
HEAT_W = 710.0  # trim router input power, all ending up as heat
CD = 0.61
RELIEF_ID = "wall-right-front"  # sheet carrying the unfiltered relief hole


def _vacuum_flow(p_encl: float) -> float:
    """Flow drawn when the enclosure sits `p_encl` below room pressure."""
    area = math.pi * HOSE_BORE**2 / 4
    k = (HOSE_F * HOSE_LENGTH / HOSE_BORE + HOSE_K) * RHO / 2 / area**2

    def net(q: float) -> float:
        return VAC_PMAX * (1 - q / VAC_QMAX) - p_encl - k * q * q

    return brentq(net, 0.0, VAC_QMAX) if net(0.0) > 0 else 0.0  # type: ignore[return-value]


def seam_length_m(design: DesignGraph) -> float:
    """Perimeter of every sheet and door that can leak."""
    total = 0.0
    for p in design.panels:
        if p.id.startswith(("wall-", "roof-panel-")):
            a, b = sorted(p.size_mm)[1:]
            total += 2 * (a + b) / 1000
    return total + sum(2 * (d.leaf_width_mm + d.leaf_height_mm) / 1000 for d in design.doors)


def relief_area_m2(design: DesignGraph) -> float:
    if design.variant.detail_level != "order":
        return 0.0
    panel = next(p for p in design.panels if p.id == RELIEF_ID)
    return sum(math.pi * c["d"] ** 2 / 4 for c in panel.cutouts_mm if c["kind"] == 1) / 1e6


def _case(design: DesignGraph, cid: str, name: str, filter_mult: float | None, gap_mm: float) -> AirflowCase:
    a_leak = seam_length_m(design) * gap_mm / 1000.0
    a_relief = relief_area_m2(design)
    a_maze = design.clearance.air_inlet_min_passage_mm2 / 1e6

    def inflow(p: float) -> tuple[float, float]:
        leak = CD * (a_leak + a_relief) * math.sqrt(2 * p / RHO)
        if filter_mult is None:
            return leak, 0.0
        # p = b q + c q^2 through filter then maze
        b = FILTER_PA_PER_MPS * filter_mult / FILTER_AREA
        c = MAZE_K * RHO / 2 / a_maze**2
        return leak, (-b + math.sqrt(b * b + 4 * c * p)) / (2 * c)

    p = float(brentq(lambda x: sum(inflow(x)) - _vacuum_flow(x), 1e-6, VAC_PMAX))  # type: ignore[arg-type]
    leak, inlet = inflow(p)
    q = leak + inlet
    return AirflowCase(
        id=cid, name=name, suction_pa=round(p, 1), flow_m3h=round(q * 3600, 1),
        inlet_share_pct=round(100 * inlet / q, 1), air_rise_k=round(HEAT_W / (RHO * CP * q), 1),
        seam_gap_mm=gap_mm,
    )


def run_airflow(design: DesignGraph) -> AirflowReport:
    cases = [
        _case(design, "clean", "Clean filter, typical seams", 1.0, 0.10),
        _case(design, "loaded", "Filter at 4x clean resistance, tight seams", 4.0, 0.05),
        # With a relief hole the fault pressure needs no help from leaky seams.
        _case(design, "blocked", "Inlet fully blocked, relief hole only", None, 0.0)
        if relief_area_m2(design) > 0
        else _case(design, "blocked", "Inlet fully blocked, tight seams", None, 0.05),
    ]
    return AirflowReport(
        cases=cases, operating_pa=cases[1].suction_pa, fault_pa=cases[2].suction_pa,
        note="Vacuum figures from AERO 21-21 class listings; filter, hose and seam values assumed.",
    )
