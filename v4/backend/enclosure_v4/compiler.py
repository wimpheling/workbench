"""Deterministic parametric compiler: VariantSpec -> DesignGraph.

World coordinate convention (mm):
  X: left (0) -> right (W)
  Y: front (0) -> rear (D)
  Z: base clear plane (0) -> top clear plane (H)

Frame extrusion centrelines sit half a profile thickness outside the clear
envelope so clear internal dimensions remain exact across 3030 / 3060 / 4040.
"""

from __future__ import annotations

import hashlib
import math

from .catalog import HINGES, JOINTS, PANELS, PROFILES
from .geometry_checks import audit
from .order_detail import OrderDetail, build_order_detail
from .plywood import compile_plywood, is_plywood
from .schema import (
    BeamMember,
    DesignGraph,
    DoorMechanism,
    GeometryClearanceReport,
    HoseRouteSpec,
    JointConnection,
    Node3D,
    PanelElement,
    RangeValue,
    VariantSpec,
    VisualPart,
)


def _dist(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def _mid(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0, (a[2] + b[2]) / 2.0)


def _profile_selection(variant: VariantSpec) -> tuple[str, str, str, str, float]:
    """Return (post_code, front_header_code, side_header_code, roof_beam_code, nominal_w_mm)."""
    if variant.frame_profile == "4040":
        return ("AST04004004", "AST04004004", "AST04004004", "AST04004004", 40.0)
    if variant.frame_profile == "3060-full":
        roof_code = (
            "AST06006008"
            if variant.roof_style in ("one-piece-single-beam", "two-panel-hinged", "two-panel-bolted")
            else "AST03006006"
        )
        return ("AST03006006", "AST03006006", "AST03006006", roof_code, 30.0)
    if variant.frame_profile == "3060-headers":
        roof_code = (
            "AST06006008"
            if variant.roof_style in ("one-piece-single-beam", "two-panel-hinged", "two-panel-bolted")
            else ("AST03006006" if variant.roof_style == "six-panel-bolted" else "AST03003004")
        )
        return ("AST03003004", "AST03006006", "AST03003004", roof_code, 30.0)
    roof_code = (
        "AST03006006"
        if variant.roof_style in ("one-piece-single-beam", "two-panel-hinged", "two-panel-bolted", "six-panel-bolted")
        else "AST03003004"
    )
    return ("AST03003004", "AST03003004", "AST03003004", roof_code, 30.0)


def _wall_panel_code(variant: VariantSpec) -> str:
    return {
        "wood-6mm": "WOOD-6MM",
        "plywood-9mm": "PLY-9MM",
        "plywood-12mm": "PLY-12MM",
    }[variant.wall_material]


def _front_glazing_code(variant: VariantSpec) -> str:
    return {
        "glass-4mm-inset": "GLASS-4MM",
        "polycarb-5mm-inset": "PC-5MM",
        "polycarb-6mm-mullion": "PC-6MM",
    }[variant.front_doors]


def _hinge_code(variant: VariantSpec) -> str:
    return "CFG3030" if variant.hinge_class == "cfg-3030-pa6" else "HINGE-ZN-HEAVY"


def _joint_hw_for_corner(variant: VariantSpec) -> tuple[str, int]:
    """Return (catalog_id, count_per_corner) for primary frame corner joints."""
    if variant.frame_profile == "4040":
        return ("CBR4040", 2 if variant.joinery != "cbr-brackets" else 1)
    if variant.joinery == "cbr-brackets":
        return ("CBR3030", 1)
    if variant.joinery == "cbr-plus-gussets":
        return ("CJP3030L", 1)
    return ("CJP3030L", 2)


def _scale_range(r: RangeValue, factor: float) -> RangeValue:
    return RangeValue(
        min=r.min * factor,
        nominal=r.nominal * factor,
        max=r.max * factor,
        unit=r.unit,
        provenance=r.provenance,
        note=r.note,
    )


def _physical_part(beam_id: str) -> str:
    """Map an FEA beam segment onto the continuous bar it belongs to."""
    if beam_id.startswith(("rail-", "roof-bar-")):
        return "-".join(beam_id.split("-")[:3])
    return beam_id


def _classify_assembly_step(vp: VisualPart) -> int:
    """Deterministically assign every VisualPart to workshop assembly step 1..7."""
    pid = vp.id
    asm = vp.assembly

    # Step 7: Commissioning reference machine
    if vp.category == "reference" or pid.startswith("ref-"):
        return 7

    # Step 5: Doors, tracks, articulated hinges, handles & latches
    if asm in ("front-left", "front-right", "left-rear", "back-right", "front-stops"):
        return 5

    # Step 4: Rear electrical, E-STOP cradle & Ø50 mm TPU cable grommet
    if asm == "rear-electrical" or pid.startswith("elec-"):
        return 4

    # Step 3: Fixed shear walls & right-wall CNC acoustic intake maze / G4 filter
    if pid.startswith(("wall-", "trim-", "airflow-")) or asm == "walls":
        return 3

    # Step 1: Base perimeter frame rails, bottom corner joinery, EPDM base seal & 20 mm MDF tabletop anchors
    if (
        (pid.startswith("rail-") and pid.endswith("-bot"))
        or pid.startswith(("hw-bot-corner-", "hw-table-anchor-", "hw-table-spreader-", "seal-base-epdm-"))
        or (pid.startswith(("hw-cjp-", "hw-face-", "hw-back-")) and pid.endswith("-b"))
    ):
        return 1

    # Step 2: Vertical posts, top perimeter rails, roof beams/dividers & frame brackets
    if (
        pid.startswith(("post-", "roof-bar-", "roof-centre-"))
        or (pid.startswith("rail-") and pid.endswith("-top"))
        or pid.startswith(("hw-post-", "hw-midpost-", "hw-roofbar-", "hw-top-corner-"))
        or (pid.startswith(("hw-cjp-", "hw-face-", "hw-back-")) and pid.endswith("-t"))
    ):
        return 2

    # Step 6: Overhead swivel/boom/Y-rails, roof panels, roof bolts/clamps & 90° exhaust bulkhead
    if (
        asm == "hose"
        or pid.startswith(("hose-", "roof-panel-", "roof-bolt-", "roof-clamp-"))
        or asm == "roof"
    ):
        return 6

    return 2


def compile_variant(variant: VariantSpec) -> DesignGraph:
    """Compile a declarative VariantSpec into a complete, detailed DesignGraph."""
    if is_plywood(variant):
        from .variants import get_preset_by_id

        donor = get_preset_by_id("hybrid-3060-hinged").model_copy(update={"dimensions": variant.dimensions})
        return compile_plywood(variant, compile_variant(donor))
    dims = variant.dimensions
    W, D, H = dims.width_mm, dims.depth_mm, dims.height_mm
    post_code, front_hdr_code, side_hdr_code, roof_beam_code, p = _profile_selection(variant)
    half = p / 2.0

    # Key frame coordinates (mm)
    x_l = -half
    x_r = W + half
    y_f = -half
    y_b = D + half
    z_bot = -half
    z_top = H + half

    # Midposts for left-rear and back-right openings
    # Leave a left opening narrow enough for one hinged door to swing in the 800 mm aisle.
    hinged_left = variant.side_access == "left-hinged-rear-hatch"
    # The roof beam stays central: moving it moves the hose pivot, and the hose then yanks the machine.
    y_beam = D / 2.0 - half
    y_left_mid = D - 4.0 * half - dims.left_opening_width_mm if hinged_left else y_beam
    x_back_mid = W - dims.back_opening_width_mm - half
    x_front_mid = W / 2.0

    # Roof crossbar Y stations (align single central beam collinearly with left midpost!)
    if variant.roof_style in ("six-panel-bolted", "three-panel-clamped"):
        roof_ys = [D / 3.0, 2.0 * D / 3.0]
    else:
        roof_ys = [y_beam]

    # ------------------------------------------------------------------
    # 1. Structural Nodes
    # ------------------------------------------------------------------
    nodes: dict[str, Node3D] = {}

    def add_node(
        nid: str,
        x: float,
        y: float,
        z: float,
        support: str = "free",
        tag: str = "",
    ) -> str:
        nodes[nid] = Node3D(id=nid, xyz_mm=(x, y, z), support=support, tag=tag)  # type: ignore[arg-type]
        return nid

    # Four corner posts (base sits on continuous tabletop -> table-contact)
    add_node("N_FL_B", x_l, y_f, z_bot, "table-contact", "corner-base")
    add_node("N_FR_B", x_r, y_f, z_bot, "table-contact", "corner-base")
    add_node("N_RL_B", x_l, y_b, z_bot, "table-contact", "corner-base")
    add_node("N_RR_B", x_r, y_b, z_bot, "table-contact", "corner-base")

    add_node("N_FL_T", x_l, y_f, z_top, "free", "corner-top")
    add_node("N_FR_T", x_r, y_f, z_top, "free", "corner-top")
    add_node("N_RL_T", x_l, y_b, z_top, "free", "corner-top")
    add_node("N_RR_T", x_r, y_b, z_top, "free", "corner-top")

    # Front header midpoint (for beam sag measurement & optional mullion)
    add_node("N_FM_T", x_front_mid, y_f, z_top, "free", "front-header-mid")
    add_node("N_FM_B", x_front_mid, y_f, z_bot, "table-contact", "front-base-mid")

    # Left midpost (divides fixed front-left wall from left-rear opening)
    add_node("N_LM_B", x_l, y_left_mid, z_bot, "table-contact", "left-mid-base")
    add_node("N_LM_T", x_l, y_left_mid, z_top, "free", "left-mid-top")

    # Rear midpost (divides fixed back-left wall from back-right opening)
    add_node("N_BM_B", x_back_mid, y_b, z_bot, "table-contact", "back-mid-base")
    add_node("N_BM_T", x_back_mid, y_b, z_top, "free", "back-mid-top")

    # Right midpost (collinear with left midpost & central roof beam!)
    add_node("N_RM_B", x_r, y_beam, z_bot, "table-contact", "right-mid-base")
    add_node("N_RM_T", x_r, y_beam, z_top, "free", "right-mid-top")

    # Roof crossbar nodes along left & right top rails (reuse midpost node if coincident)
    roof_bar_nodes: list[tuple[str, str, str, float]] = []
    for idx, ry in enumerate(roof_ys):
        nl = (
            "N_LM_T"
            if abs(ry - y_left_mid) <= 20.0
            else add_node(f"N_RB{idx}_L", x_l, ry, z_top, "free", "roof-bar-left")
        )
        nm = add_node(f"N_RB{idx}_M", W / 2.0, ry, z_top, "free", "roof-bar-mid")
        nr = (
            "N_RM_T"
            if abs(ry - y_beam) <= 20.0
            else add_node(f"N_RB{idx}_R", x_r, ry, z_top, "free", "roof-bar-right")
        )
        roof_bar_nodes.append((nl, nm, nr, ry))

    # ------------------------------------------------------------------
    # 2. Structural Beams & Joints
    # ------------------------------------------------------------------
    beams: list[BeamMember] = []
    joints: list[JointConnection] = []
    visual_parts: list[VisualPart] = []

    corner_hw_id, corner_hw_mult = _joint_hw_for_corner(variant)

    def add_joint(
        jid: str,
        hw_id: str,
        node_id: str,
        member_ids: list[str],
        mult: float = 1.0,
        onsite_ops: list[str] | None = None,
    ) -> str:
        spec = JOINTS[hw_id]
        joints.append(
            JointConnection(
                id=jid,
                catalog_id=hw_id,
                node_id=node_id,
                member_ids=member_ids,
                kind=spec.kind,  # type: ignore[arg-type]
                rotational_stiffness_nmm_per_rad=_scale_range(
                    spec.rotational_stiffness_nmm_per_rad, mult
                ),
                max_moment_nmm=_scale_range(spec.max_moment_nmm, mult),
                max_shear_n=_scale_range(spec.max_shear_n, mult),
                fastener_count=int(spec.fastener_count * mult),
                onsite_ops=onsite_ops or [],
            )
        )
        return jid

    _EXT_STEP_FILES: dict[str, str] = {
        "AST03003004": "v3/backend/enclosure/assets/AST03003004.step",
        "AST03006006": "v3/backend/enclosure/assets/AST03006006.step",
        "AST06006008": "v3/backend/enclosure/assets/AST03006006.step",
        "AST04004004": "v3/backend/enclosure/assets/AST03003004.step",
    }

    def add_physical_extrusion(
        bar_id: str,
        name: str,
        cat_id: str,
        center_mm: tuple[float, float, float],
        size_mm: tuple[float, float, float],
        assembly: str = "frame",
        color: str = "#9aa6b2",
        explode_dir: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> None:
        prof = PROFILES[cat_id]
        length = max(size_mm)
        visual_parts.append(
            VisualPart(
                id=bar_id,
                name=name,
                category="extrusion",
                assembly=assembly,
                center_mm=center_mm,
                size_mm=size_mm,
                color=color,
                catalog_id=cat_id,
                step_mesh_id=cat_id if cat_id in _EXT_STEP_FILES else None,
                step_source_file=_EXT_STEP_FILES.get(cat_id),
                mass_kg=round((length / 1000.0) * prof.mass_kg_per_m, 2),
                provenance=prof.provenance,
                explode_dir=explode_dir,
            )
        )

    def add_beam(
        bid: str,
        name: str,
        cat_id: str,
        ni: str,
        nj: str,
        assembly: str = "frame",
        roll_deg: float = 0.0,
        ji: str | None = None,
        jj: str | None = None,
        color: str = "#9aa6b2",
        explode_dir: tuple[float, float, float] = (0.0, 0.0, 0.0),
        emit_visual: bool = True,
    ) -> BeamMember:
        prof = PROFILES[cat_id]
        pi = nodes[ni].xyz_mm
        pj = nodes[nj].xyz_mm
        length = _dist(pi, pj)
        bm = BeamMember(
            id=bid,
            name=name,
            catalog_id=cat_id,
            node_i=ni,
            node_j=nj,
            section_width_mm=prof.width_mm,
            section_height_mm=prof.height_mm,
            roll_deg=roll_deg,
            length_mm=length,
            assembly=assembly,
            joint_i_id=ji,
            joint_j_id=jj,
            color=color,
        )
        beams.append(bm)

        if emit_visual:
            dx, dy, dz = pj[0] - pi[0], pj[1] - pi[1], pj[2] - pi[2]
            mid = _mid(pi, pj)
            sw = prof.width_mm
            sh = prof.height_mm
            if abs(dz) >= abs(dx) and abs(dz) >= abs(dy):
                size = (sh, sw, length) if roll_deg == 90.0 else (sw, sh, length)
            elif abs(dx) >= abs(dy):
                size = (length, sw, sh) if roll_deg == 0 else (length, sh, sw)
            else:
                size = (sw, length, sh) if roll_deg == 0 else (sh, length, sw)
            add_physical_extrusion(bid, name, cat_id, mid, size, assembly, color, explode_dir)
        return bm

    # Section dimensions for exact flush-top / clean butt-joint physical cut bars
    post_prof = PROFILES[post_code]
    front_hdr_prof = PROFILES[front_hdr_code]
    side_hdr_prof = PROFILES[side_hdr_code]
    roof_prof = PROFILES[roof_beam_code]

    z_frame_top_outer = z_top + half  # H + p (flat roof bearing plane)
    z_frame_bot_inner = 0.0  # top face of bottom rails (= enclosure clear floor plane)
    front_hdr_z_top = z_frame_top_outer
    front_hdr_h = front_hdr_prof.height_mm
    front_hdr_z_bot = front_hdr_z_top - front_hdr_h
    side_hdr_h = side_hdr_prof.height_mm
    side_hdr_z_bot = z_frame_top_outer - side_hdr_h
    bot_rail_h = post_prof.height_mm
    bot_rail_z_center = z_frame_bot_inner - bot_rail_h / 2.0

    # Corner & intermediate vertical posts (physically butt cleanly between bottom & top rails,
    # with outer faces 100% flush inside the frame envelope [-p, W+p] x [-p, D+p])
    for pid, nb, nt, label, is_front_post in [
        ("post-fl", "N_FL_B", "N_FL_T", "Front-left corner post", True),
        ("post-fr", "N_FR_B", "N_FR_T", "Front-right corner post", True),
        ("post-rl", "N_RL_B", "N_RL_T", "Rear-left corner post", False),
        ("post-rr", "N_RR_B", "N_RR_T", "Rear-right corner post", False),
        ("post-left-mid", "N_LM_B", "N_LM_T", "Left midpost", False),
        ("post-back-mid", "N_BM_B", "N_BM_T", "Back midpost", False),
        ("post-right-mid", "N_RM_B", "N_RM_T", "Right wall stiffener post", False),
    ]:
        jb = add_joint(f"J_{pid}_B", corner_hw_id, nb, [pid], float(corner_hw_mult))
        jt = add_joint(f"J_{pid}_T", corner_hw_id, nt, [pid], float(corner_hw_mult))
        add_beam(pid, label, post_code, nb, nt, "frame", 0.0, jb, jt, "#8b98a6", emit_visual=False)
        px, py, _ = nodes[nb].xyz_mm
        post_z_top = front_hdr_z_bot if is_front_post else side_hdr_z_bot
        post_len = max(100.0, post_z_top - z_frame_bot_inner)
        if pid in ("post-fl", "post-fr"):
            post_xy = (post_prof.width_mm, post_prof.height_mm)
            py_vis = -p + post_prof.height_mm / 2.0
        elif pid in ("post-rl", "post-rr"):
            post_xy = (post_prof.width_mm, post_prof.height_mm)
            py_vis = D + p - post_prof.height_mm / 2.0
        elif pid == "post-back-mid":
            post_xy = (post_prof.height_mm, post_prof.width_mm)
            py_vis = py
        else:
            post_xy = (post_prof.width_mm, post_prof.height_mm)
            py_vis = py
        add_physical_extrusion(
            pid,
            label,
            post_code,
            (px, py_vis, z_frame_bot_inner + post_len / 2.0),
            (post_xy[0], post_xy[1], post_len),
            "frame",
            "#8b98a6",
        )

    # Optional removable front centre mullion (for polycarb-6mm-mullion)
    if variant.front_doors == "polycarb-6mm-mullion":
        jm_b = add_joint("J_mullion_B", "CBR3030", "N_FM_B", ["post-front-mullion"], 1.0)
        jm_t = add_joint("J_mullion_T", "CBR3030", "N_FM_T", ["post-front-mullion"], 1.0)
        add_beam(
            "post-front-mullion",
            "Removable front centre mullion",
            "AST03003004",
            "N_FM_B",
            "N_FM_T",
            "frame",
            0.0,
            jm_b,
            jm_t,
            "#64748b",
            explode_dir=(0.0, -160.0, 0.0),
            emit_visual=False,
        )
        mullion_len = max(100.0, front_hdr_z_bot - z_frame_bot_inner)
        add_physical_extrusion(
            "post-front-mullion",
            "Removable front centre mullion",
            "AST03003004",
            (x_front_mid, y_f, z_frame_bot_inner + mullion_len / 2.0),
            (30.0, 30.0, mullion_len),
            "frame",
            "#64748b",
            explode_dir=(0.0, -160.0, 0.0),
        )

    # Bottom perimeter rails: 4 single full-length continuous bars (FEA split at midpost nodes only)
    for bid, ni, nj, label, j_end_i, j_end_j in [
        ("rail-front-bot-l", "N_FL_B", "N_FM_B", "Front bottom rail FEA (L)", True, False),
        ("rail-front-bot-r", "N_FM_B", "N_FR_B", "Front bottom rail FEA (R)", False, True),
        ("rail-left-bot-f", "N_FL_B", "N_LM_B", "Left bottom rail FEA (front)", True, False),
        ("rail-left-bot-r", "N_LM_B", "N_RL_B", "Left bottom rail FEA (rear)", False, True),
        ("rail-back-bot-l", "N_RL_B", "N_BM_B", "Back bottom rail FEA (left)", True, False),
        ("rail-back-bot-r", "N_BM_B", "N_RR_B", "Back bottom rail FEA (right)", False, True),
        ("rail-right-bot-f", "N_FR_B", "N_RM_B", "Right bottom rail FEA (front)", True, False),
        ("rail-right-bot-r", "N_RM_B", "N_RR_B", "Right bottom rail FEA (rear)", False, True),
    ]:
        hw = "CIB08T" if (variant.id == "v3-baseline" and "rear" in bid) else corner_hw_id
        m_mult = 1.0 if hw == "CIB08T" else float(corner_hw_mult)
        ji = add_joint(f"J_{bid}_I", hw, ni, [bid], m_mult) if j_end_i else None
        jj = add_joint(f"J_{bid}_J", hw, nj, [bid], m_mult) if j_end_j else None
        add_beam(bid, label, post_code, ni, nj, "frame", 0.0, ji, jj, "#94a3b8", emit_visual=False)

    add_physical_extrusion(
        "rail-front-bot",
        "Front bottom rail (full length)",
        post_code,
        (W / 2.0, y_f, bot_rail_z_center),
        (W + 2.0 * p, post_prof.width_mm, bot_rail_h),
        "frame",
        "#94a3b8",
    )
    add_physical_extrusion(
        "rail-back-bot",
        "Back bottom rail (full length)",
        post_code,
        (W / 2.0, y_b, bot_rail_z_center),
        (W + 2.0 * p, post_prof.width_mm, bot_rail_h),
        "frame",
        "#94a3b8",
    )
    add_physical_extrusion(
        "rail-left-bot",
        "Left bottom rail (full length)",
        post_code,
        (x_l, D / 2.0, bot_rail_z_center),
        (post_prof.width_mm, D, bot_rail_h),
        "frame",
        "#94a3b8",
    )
    add_physical_extrusion(
        "rail-right-bot",
        "Right bottom rail (full length)",
        post_code,
        (x_r, D / 2.0, bot_rail_z_center),
        (post_prof.width_mm, D, bot_rail_h),
        "frame",
        "#94a3b8",
    )

    # Top perimeter rails: 4 single full-length continuous bars, flush at roof bearing plane!
    # FEA beams remain subdivided at intermediate nodes (N_FM_T, midposts, roof crossbars)
    # with rigid internal continuity (joint=None) so the solver models 1 continuous bar accurately.
    jf_l = add_joint("J_front_hdr_L", corner_hw_id, "N_FL_T", ["rail-front-top-l"], float(corner_hw_mult))
    jf_r = add_joint("J_front_hdr_R", corner_hw_id, "N_FR_T", ["rail-front-top-r"], float(corner_hw_mult))
    add_beam("rail-front-top-l", "Front top header FEA (L)", front_hdr_code, "N_FL_T", "N_FM_T", "frame", 0.0, jf_l, None, "#60a5fa", emit_visual=False)
    add_beam("rail-front-top-r", "Front top header FEA (R)", front_hdr_code, "N_FM_T", "N_FR_T", "frame", 0.0, None, jf_r, "#60a5fa", emit_visual=False)
    add_physical_extrusion(
        "rail-front-top",
        f"Front top header (full length {W + 2.0 * p:.0f} mm)",
        front_hdr_code,
        (W / 2.0, y_f, front_hdr_z_top - front_hdr_h / 2.0),
        (W + 2.0 * p, front_hdr_prof.width_mm, front_hdr_h),
        "frame",
        "#60a5fa",
    )

    # Left top rail (1 continuous full-length bar butt-jointed between front & back headers)
    left_top_chain: list[tuple[str, float]] = [("N_FL_T", y_f), ("N_LM_T", y_left_mid), ("N_RL_T", y_b)]
    seen_l = {"N_FL_T", "N_LM_T", "N_RL_T"}
    for nl, _nm, _nr, ry in roof_bar_nodes:
        if nl not in seen_l:
            left_top_chain.append((nl, ry))
            seen_l.add(nl)
    left_top_chain.sort(key=lambda t: t[1])
    for i in range(len(left_top_chain) - 1):
        ni, _ = left_top_chain[i]
        nj, _ = left_top_chain[i + 1]
        bid = f"rail-left-top-{i}"
        ji = add_joint(f"J_{bid}_I", corner_hw_id, ni, [bid], float(corner_hw_mult)) if i == 0 else None
        jj = add_joint(f"J_{bid}_J", corner_hw_id, nj, [bid], float(corner_hw_mult)) if i == len(left_top_chain) - 2 else None
        add_beam(bid, f"Left top rail FEA seg {i+1}", side_hdr_code, ni, nj, "frame", 0.0, ji, jj, "#94a3b8", emit_visual=False)
    add_physical_extrusion(
        "rail-left-top",
        f"Left top header (full length {D:.0f} mm)",
        side_hdr_code,
        (x_l, D / 2.0, z_frame_top_outer - side_hdr_h / 2.0),
        (side_hdr_prof.width_mm, D, side_hdr_h),
        "frame",
        "#94a3b8",
    )

    # Right top rail (1 continuous full-length bar butt-jointed between front & back headers)
    right_top_chain: list[tuple[str, float]] = [("N_FR_T", y_f), ("N_RM_T", y_beam), ("N_RR_T", y_b)]
    seen_r = {"N_FR_T", "N_RM_T", "N_RR_T"}
    for _nl, _nm, nr, ry in roof_bar_nodes:
        if nr not in seen_r:
            right_top_chain.append((nr, ry))
            seen_r.add(nr)
    right_top_chain.sort(key=lambda t: t[1])
    for i in range(len(right_top_chain) - 1):
        ni, _ = right_top_chain[i]
        nj, _ = right_top_chain[i + 1]
        bid = f"rail-right-top-{i}"
        ji = add_joint(f"J_{bid}_I", corner_hw_id, ni, [bid], float(corner_hw_mult)) if i == 0 else None
        jj = add_joint(f"J_{bid}_J", corner_hw_id, nj, [bid], float(corner_hw_mult)) if i == len(right_top_chain) - 2 else None
        add_beam(bid, f"Right top rail FEA seg {i+1}", side_hdr_code, ni, nj, "frame", 0.0, ji, jj, "#94a3b8", emit_visual=False)
    add_physical_extrusion(
        "rail-right-top",
        f"Right top rail (full length {D:.0f} mm)",
        side_hdr_code,
        (x_r, D / 2.0, z_frame_top_outer - side_hdr_h / 2.0),
        (side_hdr_prof.width_mm, D, side_hdr_h),
        "frame",
        "#94a3b8",
    )

    # Back top rail (1 continuous full-length bar; includes centre roof node if 4/6-panel roof)
    back_top_chain: list[tuple[str, float]] = [("N_RL_T", x_l), ("N_BM_T", x_back_mid), ("N_RR_T", x_r)]
    n_bm_roof: str | None = None
    if variant.roof_style in ("six-panel-bolted", "four-panel-clamped"):
        if abs(W / 2.0 - x_back_mid) <= 20.0:
            n_bm_roof = "N_BM_T"
        else:
            n_bm_roof = add_node("N_RB_BACK_M", W / 2.0, y_b, z_top, "free", "roof-back-mid")
            back_top_chain.append((n_bm_roof, W / 2.0))
    back_top_chain.sort(key=lambda t: t[1])
    for i in range(len(back_top_chain) - 1):
        ni, _ = back_top_chain[i]
        nj, _ = back_top_chain[i + 1]
        bid = f"rail-back-top-{i}"
        ji = add_joint(f"J_{bid}_I", corner_hw_id, ni, [bid], float(corner_hw_mult)) if i == 0 else None
        jj = add_joint(f"J_{bid}_J", corner_hw_id, nj, [bid], float(corner_hw_mult)) if i == len(back_top_chain) - 2 else None
        add_beam(bid, f"Back top rail FEA seg {i+1}", side_hdr_code, ni, nj, "frame", 0.0, ji, jj, "#94a3b8", emit_visual=False)
    add_physical_extrusion(
        "rail-back-top",
        f"Back top header (full length {W + 2.0 * p:.0f} mm)",
        side_hdr_code,
        (W / 2.0, y_b, z_frame_top_outer - side_hdr_h / 2.0),
        (W + 2.0 * p, side_hdr_prof.width_mm, side_hdr_h),
        "frame",
        "#94a3b8",
    )

    # Roof crossbars (1 continuous full-length bar per crossbar, flush at roof bearing plane!)
    roof_roll = 90.0 if (roof_beam_code == "AST03006006" and variant.roof_style == "six-panel-bolted") else 0.0
    roof_bar_y_w = roof_prof.height_mm if roof_roll == 90.0 else roof_prof.width_mm
    roof_bar_z_h = roof_prof.width_mm if roof_roll == 90.0 else roof_prof.height_mm
    for idx, (nl, nm, nr, ry) in enumerate(roof_bar_nodes):
        jbl = add_joint(f"J_rb{idx}_L", "CBR3030", nl, [f"roof-bar-{idx}-l"], 1.0)
        jbr = add_joint(f"J_rb{idx}_R", "CBR3030", nr, [f"roof-bar-{idx}-r"], 1.0)
        add_beam(f"roof-bar-{idx}-l", f"Roof crossbar {idx+1} FEA (L)", roof_beam_code, nl, nm, "roof", roof_roll, jbl, None, "#7dd3fc", explode_dir=(0.0, 0.0, 110.0), emit_visual=False)
        add_beam(f"roof-bar-{idx}-r", f"Roof crossbar {idx+1} FEA (R)", roof_beam_code, nm, nr, "roof", roof_roll, None, jbr, "#7dd3fc", explode_dir=(0.0, 0.0, 110.0), emit_visual=False)
        add_physical_extrusion(
            f"roof-bar-{idx}",
            f"Roof crossbar {idx+1} (full length {W:.0f} mm)",
            roof_beam_code,
            (W / 2.0, ry, z_frame_top_outer - roof_bar_z_h / 2.0),
            (W, roof_bar_y_w, roof_bar_z_h),
            "roof",
            "#7dd3fc",
            explode_dir=(0.0, 0.0, 110.0),
        )

    # Centre roof longitudinal dividers for 6-panel or 4-panel roof (cleanly cut between crossbars)
    if variant.roof_style in ("six-panel-bolted", "four-panel-clamped") and n_bm_roof is not None:
        centre_chain = [("N_FM_T", y_f)] + [(nm, ry) for (_nl, nm, _nr, ry) in roof_bar_nodes] + [(n_bm_roof, y_b)]
        for i in range(len(centre_chain) - 1):
            ni, yi = centre_chain[i]
            nj, yj = centre_chain[i + 1]
            jc_i = add_joint(f"J_rc{i}_I", "CBR3030", ni, [f"roof-centre-{i}"], 1.0)
            jc_j = add_joint(f"J_rc{i}_J", "CBR3030", nj, [f"roof-centre-{i}"], 1.0)
            add_beam(f"roof-centre-{i}", f"Roof centre support {i+1}", roof_beam_code, ni, nj, "roof", roof_roll, jc_i, jc_j, "#7dd3fc", explode_dir=(0.0, 0.0, 110.0), emit_visual=False)
            y_start = 0.0 if i == 0 else yi + roof_bar_y_w / 2.0
            y_end = D if i == len(centre_chain) - 2 else yj - roof_bar_y_w / 2.0
            seg_len = max(40.0, y_end - y_start)
            add_physical_extrusion(
                f"roof-centre-{i}",
                f"Roof centre divider {i+1} ({seg_len:.0f} mm)",
                roof_beam_code,
                (W / 2.0, (y_start + y_end) / 2.0, z_frame_top_outer - roof_bar_z_h / 2.0),
                (roof_bar_y_w, seg_len, roof_bar_z_h),
                "roof",
                "#7dd3fc",
                explode_dir=(0.0, 0.0, 110.0),
            )

    # Flush-seated 90° structural corner brackets & T-joint gussets at EVERY primary frame joint:
    # Each bracket sits cleanly inside the real 90° T-slot pocket touching BOTH mating extrusions
    # (0.1 mm clearance -> zero floating parts AND zero AABB interpenetration!).
    corner_hw_spec = JOINTS[corner_hw_id]
    gusset_color = "#f59e0b" if corner_hw_id == "CJP3030L" else "#cbd5e1"
    b_leg = 40.0 if corner_hw_id in ("CJP3030L", "CBR4040") else 32.0
    post_y_front_inner = -p + post_prof.height_mm
    post_y_rear_inner = D + p - post_prof.height_mm
    top_pocket_z0 = max(front_hdr_z_bot, side_hdr_z_bot) + 2.0
    top_pocket_z1 = z_frame_top_outer - 2.0
    top_pocket_h = max(18.0, top_pocket_z1 - top_pocket_z0)
    top_pocket_zc = (top_pocket_z0 + top_pocket_z1) / 2.0
    bot_pocket_z0 = -bot_rail_h + 2.0
    bot_pocket_z1 = -2.0
    bot_pocket_h = max(18.0, bot_pocket_z1 - bot_pocket_z0)
    bot_pocket_zc = (bot_pocket_z0 + bot_pocket_z1) / 2.0

    # 1) 4 Top + 4 Bottom horizontal perimeter corner brackets (physically join front/back <-> left/right rails)
    # Offset 2.4 mm on the gusseted inner face when CJP3030L flat 2.0 mm steel L-gussets are bolted flush inside.
    cjp_on_side = corner_hw_id == "CJP3030L" and post_prof.height_mm >= 55.0
    cjp_on_outer_side = corner_hw_id == "CJP3030L" and post_prof.height_mm < 55.0
    cjp_x_off = 2.4 if cjp_on_side else 0.1
    cjp_y_off = 0.1
    side_wall_gap = 2.6 if cjp_on_outer_side else 0.5
    left_door_clear = 3.0 if cjp_on_outer_side else 2.0
    for cname, sx_s, sy_s, h_rot in [
        ("fl", 1, 1, (0.0, 90.0, 0.0)),
        ("fr", -1, 1, (0.0, 90.0, 90.0)),
        ("rl", 1, -1, (0.0, 90.0, -90.0)),
        ("rr", -1, -1, (0.0, 90.0, 180.0)),
    ]:
        hx = (b_leg / 2.0 + cjp_x_off) if sx_s == 1 else (W - b_leg / 2.0 - cjp_x_off)
        hy = (b_leg / 2.0 + cjp_y_off) if sy_s == 1 else (D - b_leg / 2.0 - cjp_y_off)
        visual_parts.append(
            VisualPart(
                id=f"hw-top-corner-{cname}",
                name=f"Top perimeter 90° corner bracket ({cname.upper()}) — joins front/back & side rails",
                category="hardware",
                assembly="joinery",
                center_mm=(hx, hy, top_pocket_zc),
                size_mm=(b_leg, b_leg, top_pocket_h),
                rotation_deg=h_rot,
                color=gusset_color,
                catalog_id=corner_hw_id,
                step_mesh_id="CBR3030",
                step_source_file="v3/backend/enclosure/assets/CBR3030.step",
                mass_kg=corner_hw_spec.mass_kg,
                provenance=corner_hw_spec.provenance,
                explode_dir=(sx_s * -35.0, sy_s * -35.0, 60.0),
            )
        )
        visual_parts.append(
            VisualPart(
                id=f"hw-bot-corner-{cname}",
                name=f"Bottom perimeter 90° corner bracket ({cname.upper()}) — joins bottom rails",
                category="hardware",
                assembly="joinery",
                center_mm=(hx, hy, bot_pocket_zc),
                size_mm=(b_leg, b_leg, bot_pocket_h),
                rotation_deg=h_rot,
                color=gusset_color,
                catalog_id=corner_hw_id,
                step_mesh_id="CBR3030",
                step_source_file="v3/backend/enclosure/assets/CBR3030.step",
                mass_kg=corner_hw_spec.mass_kg,
                provenance=corner_hw_spec.provenance,
                explode_dir=(sx_s * -35.0, sy_s * -35.0, -50.0),
            )
        )
        # Real Wolweiss CJP3030L 88x88x2.0 mm 5-hole steel L-gusset plates bolted FLUSH across the
        # post-to-rail butt seam with ALL 5 M6 bolt holes centered on the actual 30 mm T-slot tracks!
        if cjp_on_side:
            # On 3060-full: inner post face is at X=0 / X=W, inner slot center is at Y=+15 / D-15,
            # rail slot centers are at Z=-15 (bot) / side_hdr_z_bot+15 (top).
            # Plate spans Y in [1, 89] (front) / [D-89, D-1] (rear) and Z in [-29, 59] (bot) / [z_bot-59, z_bot+29] (top).
            gx = 1.1 if sx_s == 1 else (W - 1.1)
            gy = 45.0 if sy_s == 1 else (D - 45.0)
            for vtag, gz, g_rot in (
                ("t", side_hdr_z_bot - 15.0, (180.0, 90.0, 0.0) if sy_s == 1 else (0.0, 90.0, 0.0)),
                ("b", z_frame_bot_inner + 15.0, (180.0, -90.0, 0.0) if sy_s == 1 else (0.0, -90.0, 0.0)),
            ):
                visual_parts.append(
                    VisualPart(
                        id=f"hw-cjp-{cname}-{vtag}",
                        name=f"Wolweiss CJP3030L 5-hole steel L-gusset plate ({cname.upper()}-{vtag.upper()}) — bridges post & side rail",
                        category="hardware",
                        assembly="joinery",
                        center_mm=(gx, gy, gz),
                        size_mm=(2.0, 88.0, 88.0),
                        rotation_deg=g_rot,
                        color="#eab308",
                        catalog_id="CJP3030L",
                        step_mesh_id="CJP3030L",
                        step_source_file="v4/assets/step/CJP3030L.stp",
                        mass_kg=0.095,
                        provenance="verified-spec",
                        explode_dir=(sx_s * 35.0, 0.0, 0.0),
                    )
                )
        elif cjp_on_outer_side:
            # On 3030 posts: mount flush on the OUTER left/right frame face (X=-p-1.1 / X=W+p+1.1) bridging
            # the corner post (Y in [-30,0] / [D,D+30]) & side rail (Y in [0,D]) with ALL 5 bolt holes on the real 30 mm T-slots!
            gx = (-p - 1.1) if sx_s == 1 else (W + p + 1.1)
            gy = 15.0 if sy_s == 1 else (D - 15.0)
            for vtag, gz, g_rot in (
                ("t", side_hdr_z_bot - 15.0, (180.0, 90.0, 0.0) if sy_s == 1 else (0.0, 90.0, 0.0)),
                ("b", z_frame_bot_inner + 15.0, (180.0, -90.0, 0.0) if sy_s == 1 else (0.0, -90.0, 0.0)),
            ):
                visual_parts.append(
                    VisualPart(
                        id=f"hw-cjp-{cname}-{vtag}",
                        name=f"Wolweiss CJP3030L 5-hole steel L-gusset plate ({cname.upper()}-{vtag.upper()}) — outer post & side rail",
                        category="hardware",
                        assembly="joinery",
                        center_mm=(gx, gy, gz),
                        size_mm=(2.0, 88.0, 88.0),
                        rotation_deg=g_rot,
                        color="#eab308",
                        catalog_id="CJP3030L",
                        step_mesh_id="CJP3030L",
                        step_source_file="v4/assets/step/CJP3030L.stp",
                        mass_kg=0.095,
                        provenance="verified-spec",
                        explode_dir=(-sx_s * 35.0, 0.0, 0.0),
                    )
                )

    # 2) 8 Vertical corner-post brackets (join all 4 corner posts flush to top & bottom side rails)
    for cname, sx_s, sy_s in [("fl", 1, 1), ("fr", -1, 1), ("rl", 1, -1), ("rr", -1, -1)]:
        vx = x_l if sx_s == 1 else x_r
        vy = (
            (post_y_front_inner + b_leg / 2.0 + 0.1)
            if sy_s == 1
            else (post_y_rear_inner - b_leg / 2.0 - 0.1)
        )
        for vtag, vz, ez, v_rot in (
            ("t", side_hdr_z_bot - b_leg / 2.0 - 0.1, 45.0, (-90.0, 0.0, 0.0) if sy_s == 1 else (180.0, 0.0, 0.0)),
            ("b", z_frame_bot_inner + b_leg / 2.0 + 0.1, -45.0, (0.0, 0.0, 0.0) if sy_s == 1 else (0.0, 0.0, 180.0)),
        ):
            visual_parts.append(
                VisualPart(
                    id=f"hw-post-{cname}-{vtag}",
                    name=f"Vertical post-to-rail 90° bracket ({cname.upper()}-{vtag.upper()})",
                    category="hardware",
                    assembly="joinery",
                    center_mm=(vx, vy, vz),
                    size_mm=(p - 4.0, b_leg, b_leg),
                    rotation_deg=v_rot,
                    color=gusset_color,
                    catalog_id=corner_hw_id,
                    step_mesh_id="CBR3030",
                    step_source_file="v3/backend/enclosure/assets/CBR3030.step",
                    mass_kg=corner_hw_spec.mass_kg,
                    provenance=corner_hw_spec.provenance,
                    explode_dir=(sx_s * -30.0, sy_s * -30.0, ez),
                )
            )

    # 3) Midpost T-joint brackets (join left/right/back midposts flush to top & bottom rails)
    m_leg = 34.0
    for mname, mx, my, m_sz, rot_t, rot_b in [
        ("left-mid", x_l, y_left_mid - post_prof.height_mm / 2.0 - m_leg / 2.0 - 0.1, (p - 4.0, m_leg, m_leg), (180.0, 0.0, 0.0), (0.0, 0.0, 180.0)),
        ("right-mid", x_r, y_beam - post_prof.height_mm / 2.0 - m_leg / 2.0 - 0.1, (p - 4.0, m_leg, m_leg), (180.0, 0.0, 0.0), (0.0, 0.0, 180.0)),
        ("back-mid", x_back_mid - post_prof.height_mm / 2.0 - m_leg / 2.0 - 0.1, y_b, (m_leg, p - 4.0, m_leg), (180.0, 0.0, -90.0), (0.0, 0.0, 90.0)),
    ]:
        for vtag, vz, m_rot in (
            ("t", side_hdr_z_bot - m_leg / 2.0 - 0.1, rot_t),
            ("b", z_frame_bot_inner + m_leg / 2.0 + 0.1, rot_b),
        ):
            visual_parts.append(
                VisualPart(
                    id=f"hw-midpost-{mname}-{vtag}",
                    name=f"Midpost 90° T-bracket ({mname} {vtag})",
                    category="hardware",
                    assembly="joinery",
                    center_mm=(mx, my, vz),
                    size_mm=m_sz,
                    rotation_deg=m_rot,
                    color=gusset_color,
                    catalog_id=corner_hw_id,
                    step_mesh_id="CBR3030",
                    step_source_file="v3/backend/enclosure/assets/CBR3030.step",
                    mass_kg=corner_hw_spec.mass_kg,
                    provenance=corner_hw_spec.provenance,
                    explode_dir=(0.0, 0.0, 40.0 if vtag == "t" else -40.0),
                )
            )

    # 4) Roof crossbar end brackets (join roof crossbar(s) flush to left & right top rails)
    rb_z_c = z_frame_top_outer - roof_bar_z_h / 2.0
    rb_h = max(18.0, roof_bar_z_h - 4.0)
    for idx, (_nl, _nm, _nr, ry) in enumerate(roof_bar_nodes):
        for rside, rx, rb_rot in (
            ("l", m_leg / 2.0 + 0.1, (0.0, 90.0, 0.0)),
            ("r", W - m_leg / 2.0 - 0.1, (0.0, 90.0, 90.0)),
        ):
            visual_parts.append(
                VisualPart(
                    id=f"hw-roofbar-{idx}-{rside}",
                    name=f"Roof crossbar {idx+1} 90° end bracket ({rside.upper()})",
                    category="hardware",
                    assembly="joinery",
                    center_mm=(rx, ry + roof_bar_y_w / 2.0 + m_leg / 2.0 + 0.1, rb_z_c),
                    size_mm=(m_leg, m_leg, rb_h),
                    rotation_deg=rb_rot,
                    color=gusset_color,
                    catalog_id="CBR3030",
                    step_mesh_id="CBR3030",
                    step_source_file="v3/backend/enclosure/assets/CBR3030.step",
                    mass_kg=JOINTS["CBR3030"].mass_kg,
                    provenance=JOINTS["CBR3030"].provenance,
                    explode_dir=(0.0, 0.0, 90.0),
                )
            )

    # 5) 20 mm MDF tabletop hold-down anchoring kit:
    # - 4 continuous 30×4 mm closed-cell EPDM perimeter seal strips underneath the bottom rails (vibration & dust seal)
    # - 8 Wolweiss CBR3030 interior L-brackets bolted to the bottom rail lower inner T-slot (220 mm from each corner,
    #   leaving 32–45 mm air gap to the Shapeoko footprint and 55 mm edge margin on the 20 mm MDF pane!)
    # - 8 CNC 60×30×4 mm underside load-spreader plates beneath the 20 mm MDF so M6×45 through-bolts clamp MDF in compression
    epdm_z = -bot_rail_h - 2.1
    for sname, sc, ssz in [
        ("front", (W / 2.0, y_f, epdm_z), (W + 2.0 * p, p, 4.0)),
        ("back", (W / 2.0, y_b, epdm_z), (W + 2.0 * p, p, 4.0)),
        ("left", (x_l, D / 2.0, epdm_z), (p, D - 0.2, 4.0)),
        ("right", (x_r, D / 2.0, epdm_z), (p, D - 0.2, 4.0)),
    ]:
        visual_parts.append(
            VisualPart(
                id=f"seal-base-epdm-{sname}",
                name=f"30×4 mm closed-cell EPDM base perimeter gasket ({sname} rail, acoustic & dust seal on 20 mm MDF)",
                category="hardware",
                assembly="joinery",
                center_mm=sc,
                size_mm=ssz,
                color="#1e293b",
                catalog_id="TABLE-ANCHOR-MDF20-KIT",
                mass_kg=0.08,
                provenance="datasheet-estimate",
                explode_dir=(0.0, 0.0, -70.0),
            )
        )

    anchor_z = -bot_rail_h + 15.1
    spreader_z = -bot_rail_h - 26.2  # 4 mm EPDM + 20 mm MDF tabletop + half of 4 mm spreader plate
    for aname, ax, ay, a_sz, a_rot, sp_sz, sp_rot in [
        ("front-l", 220.0, 15.1, (26.0, 30.0, 30.0), (0.0, 0.0, 0.0), (60.0, 30.0, 4.0), (0.0, 0.0, 0.0)),
        ("front-r", W - 220.0, 15.1, (26.0, 30.0, 30.0), (0.0, 0.0, 0.0), (60.0, 30.0, 4.0), (0.0, 0.0, 0.0)),
        ("back-l", 220.0, D - 15.1, (26.0, 30.0, 30.0), (0.0, 0.0, 180.0), (60.0, 30.0, 4.0), (0.0, 0.0, 0.0)),
        ("back-r", W - 220.0, D - 15.1, (26.0, 30.0, 30.0), (0.0, 0.0, 180.0), (60.0, 30.0, 4.0), (0.0, 0.0, 0.0)),
        ("left-f", 15.1, 220.0, (30.0, 26.0, 30.0), (0.0, 0.0, -90.0), (30.0, 60.0, 4.0), (0.0, 0.0, 90.0)),
        ("left-r", 15.1, D - 220.0, (30.0, 26.0, 30.0), (0.0, 0.0, -90.0), (30.0, 60.0, 4.0), (0.0, 0.0, 90.0)),
        ("right-f", W - 15.1, 220.0, (30.0, 26.0, 30.0), (0.0, 0.0, 90.0), (30.0, 60.0, 4.0), (0.0, 0.0, 90.0)),
        ("right-r", W - 15.1, D - 220.0, (30.0, 26.0, 30.0), (0.0, 0.0, 90.0), (30.0, 60.0, 4.0), (0.0, 0.0, 90.0)),
    ]:
        visual_parts.append(
            VisualPart(
                id=f"hw-table-anchor-{aname}",
                name=f"MDF tabletop hold-down L-bracket ({aname}) — Wolweiss CBR3030 + M6×45 through-bolt",
                category="hardware",
                assembly="joinery",
                center_mm=(ax, ay, anchor_z),
                size_mm=a_sz,
                rotation_deg=a_rot,
                color="#94a3b8",
                catalog_id="TABLE-ANCHOR-MDF20-KIT",
                step_mesh_id="CBR3030",
                step_source_file="v3/backend/enclosure/assets/CBR3030.step",
                mass_kg=0.065,
                provenance="verified-spec",
                explode_dir=(0.0, 0.0, -45.0),
            )
        )
        visual_parts.append(
            VisualPart(
                id=f"hw-table-spreader-{aname}",
                name=f"20 mm MDF underside load-spreader plate ({aname}, 60×30×4 mm, M6 through-bolt)",
                category="hardware",
                assembly="joinery",
                center_mm=(ax, ay, spreader_z),
                size_mm=sp_sz,
                rotation_deg=sp_rot,
                color="#64748b",
                catalog_id="TABLE-ANCHOR-MDF20-KIT",
                step_mesh_id="MDF_SPREADER_PLATE",
                step_source_file="v4/assets/custom/cnc/mdf_spreader_plate_60x30x4.step",
                mass_kg=0.055,
                provenance="verified-spec",
                explode_dir=(0.0, 0.0, -110.0),
            )
        )

    # ------------------------------------------------------------------
    # 3. Fixed Wall Panels & Roof Panels (+ Clamps/Bolts visual)
    # ------------------------------------------------------------------
    panels: list[PanelElement] = []
    wall_cat = _wall_panel_code(variant)
    wall_spec = PANELS[wall_cat]
    wt = wall_spec.thickness_mm
    shear = variant.include_shear_walls

    def add_panel(
        pid: str,
        name: str,
        cat_id: str,
        center: tuple[float, float, float],
        size: tuple[float, float, float],
        normal: str,
        assembly: str,
        structural_shear: bool = False,
        corner_nodes: list[str] | None = None,
        cutouts_mm: list[dict[str, float]] | None = None,
        color: str = "#c9a66b",
        opacity: float = 0.92,
        motion_group: str = "static",
        category: str = "panel",
        explode_dir: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> PanelElement:
        spec = PANELS[cat_id]
        vol_m3 = (size[0] * size[1] * size[2]) / 1e9
        mass_kg = round(vol_m3 * spec.density_kg_per_m3, 2)
        pnl = PanelElement(
            id=pid,
            name=name,
            catalog_id=cat_id,
            center_mm=center,
            size_mm=size,
            normal_axis=normal,  # type: ignore[arg-type]
            thickness_mm=spec.thickness_mm,
            assembly=assembly,
            structural_shear=structural_shear,
            corner_node_ids=corner_nodes or [],
            cutouts_mm=cutouts_mm or [],
            color=color,
            opacity=opacity,
            motion_group=motion_group,
        )
        panels.append(pnl)
        visual_parts.append(
            VisualPart(
                id=pid,
                name=name,
                category=category,  # type: ignore[arg-type]
                assembly=assembly,
                center_mm=center,
                size_mm=size,
                color=color,
                opacity=opacity,
                motion_group=motion_group,
                catalog_id=cat_id,
                mass_kg=mass_kg,
                provenance=spec.provenance,
                explode_dir=explode_dir,
            )
        )
        return pnl

    # Right full wall (two bays, 2 mm clean expansion seam at right midpost, flush outside frame)
    wall_z_bot = -bot_rail_h + 1.0
    wall_z_top = z_frame_top_outer - 1.0
    wall_h = wall_z_top - wall_z_bot
    wall_z_c = (wall_z_bot + wall_z_top) / 2.0

    rf_y0, rf_y1 = -p, y_beam - 1.0
    rr_y0, rr_y1 = y_beam + 1.0, D + p
    add_panel(
        "wall-right-front",
        "Right fixed wall (front bay)",
        wall_cat,
        (x_r + half + wt / 2.0 + side_wall_gap, (rf_y0 + rf_y1) / 2.0, wall_z_c),
        (wt, rf_y1 - rf_y0, wall_h),
        "x",
        "walls",
        structural_shear=shear,
        corner_nodes=["N_FR_B", "N_RM_B", "N_RM_T", "N_FR_T"],
        color="#d4b483",
        explode_dir=(240.0, 0.0, 0.0),
    )
    inlet_w, inlet_h = 240.0, 80.0
    inlet_z = 210.0
    rr_len_y = rr_y1 - rr_y0
    rr_yc = (rr_y0 + rr_y1) / 2.0
    # DXF local cutout coords on wall-right-rear (longer axis is wall_h along Z, shorter is rr_len_y along Y)
    inlet_cutout = (
        {"kind": 0.0, "cx": round(inlet_z - wall_z_bot, 1), "cy": round(rr_len_y / 2.0, 1), "w": inlet_h, "h": inlet_w}
        if wall_h >= rr_len_y
        else {"kind": 0.0, "cx": round(rr_len_y / 2.0, 1), "cy": round(inlet_z - wall_z_bot, 1), "w": inlet_w, "h": inlet_h}
    )
    add_panel(
        "wall-right-rear",
        "Right fixed wall (rear bay, 240×80 mm CNC acoustic intake cutout)",
        wall_cat,
        (x_r + half + wt / 2.0 + side_wall_gap, rr_yc, wall_z_c),
        (wt, rr_len_y, wall_h),
        "x",
        "walls",
        structural_shear=shear,
        corner_nodes=["N_RM_B", "N_RR_B", "N_RR_T", "N_RM_T"],
        cutouts_mm=[inlet_cutout],
        color="#d4b483",
        explode_dir=(240.0, 0.0, 0.0),
    )

    # Right-wall CNC-cut 3-turn plywood acoustic maze + 3D-printed TPU 95A flange gasket + inside slide-in G4 filter cassette
    # (72 mm total external projection clears 200-300 mm right gap; filter slides out from INSIDE via back-right door!)
    visual_parts.append(
        VisualPart(
            id="airflow-inlet-tpu-gasket",
            name="3D-printed TPU 95A acoustic intake flange gasket (270×110×4 mm)",
            category="printed",
            assembly="walls",
            center_mm=(x_r + half + side_wall_gap + wt + 2.5, rr_yc, inlet_z),
            size_mm=(4.0, inlet_w + 30.0, inlet_h + 30.0),
            color="#0f172a",
            catalog_id="AIR-INTAKE-LABYRINTH-KIT",
            step_mesh_id="INTAKE_TPU_GASKET",
            step_source_file="v4/assets/custom/printed/intake_tpu_gasket_270x110x4.step",
            mass_kg=0.06,
            provenance="verified-spec",
            explode_dir=(280.0, 0.0, 0.0),
        )
    )
    visual_parts.append(
        VisualPart(
            id="airflow-right-inlet-hood",
            name="CNC-cut 3-turn plywood acoustic intake maze lined with 15 mm foam (72 mm deep)",
            category="airflow",
            assembly="walls",
            center_mm=(x_r + half + side_wall_gap + wt + 39.0, rr_yc, inlet_z),
            size_mm=(68.0, inlet_w + 30.0, 260.0),
            color="#34d399",
            opacity=0.88,
            catalog_id="AIR-INTAKE-LABYRINTH-KIT",
            step_mesh_id="INTAKE_MAZE_BOX",
            step_source_file="v4/assets/custom/cnc/intake_acoustic_maze_270x260x68.step",
            mass_kg=1.15,
            provenance="verified-spec",
            explode_dir=(330.0, 0.0, 0.0),
        )
    )
    visual_parts.append(
        VisualPart(
            id="airflow-inlet-g4-cassette",
            name="Inside-serviceable 3D-printed slide-in G4 filter cassette (reachable via back-right door)",
            category="airflow",
            assembly="walls",
            center_mm=(W - 14.0, rr_yc, inlet_z),
            size_mm=(22.0, inlet_w + 24.0, inlet_h + 24.0),
            color="#10b981",
            opacity=0.92,
            catalog_id="AIR-INTAKE-LABYRINTH-KIT",
            step_mesh_id="INTAKE_G4_CASSETTE",
            step_source_file="v4/assets/custom/printed/intake_g4_filter_cassette.step",
            mass_kg=0.18,
            provenance="verified-spec",
            explode_dir=(-140.0, 0.0, 0.0),
        )
    )

    # Left fixed front bay (stops at left-midpost centreline so opening half of midpost stays bare aluminum for latches/hinges)
    lf_y0, lf_y1 = -p, y_left_mid - 1.0
    add_panel(
        "wall-left-front",
        "Left fixed wall (front half)",
        wall_cat,
        (x_l - half - wt / 2.0 - side_wall_gap, (lf_y0 + lf_y1) / 2.0, wall_z_c),
        (wt, lf_y1 - lf_y0, wall_h),
        "x",
        "walls",
        structural_shear=shear,
        corner_nodes=["N_FL_B", "N_LM_B", "N_LM_T", "N_FL_T"],
        color="#d4b483",
        explode_dir=(-240.0, 0.0, 0.0),
    )

    # Back fixed left bay (stops at back-midpost centreline so opening half of midpost stays bare aluminum for latches/hinges)
    bl_x0, bl_x1 = -p, x_back_mid - 1.0
    bl_len_x = bl_x1 - bl_x0
    cable_x = bl_x0 + bl_len_x * 0.25
    cable_z = 160.0
    cable_cutout = (
        {"kind": 1.0, "cx": round(cable_z - wall_z_bot, 1), "cy": round(bl_len_x * 0.25, 1), "d": 50.0}
        if wall_h >= bl_len_x
        else {"kind": 1.0, "cx": round(bl_len_x * 0.25, 1), "cy": round(cable_z - wall_z_bot, 1), "d": 50.0}
    )
    add_panel(
        "wall-back-left",
        "Back fixed wall (controller, STOP mount & Ø50 mm TPU cable grommet)",
        wall_cat,
        ((bl_x0 + bl_x1) / 2.0, y_b + half + wt / 2.0 + 0.5, wall_z_c),
        (bl_len_x, wt, wall_h),
        "y",
        "walls",
        structural_shear=shear,
        corner_nodes=["N_RL_B", "N_BM_B", "N_BM_T", "N_RL_T"],
        cutouts_mm=[cable_cutout],
        color="#d4b483",
        explode_dir=(0.0, 240.0, 0.0),
    )
    visual_parts.append(
        VisualPart(
            id="elec-cable-grommet",
            name="3D-printed TPU 95A split cable pass-through grommet (Ø50 mm)",
            category="printed",
            assembly="rear-electrical",
            center_mm=(cable_x, D - 10.0, cable_z),
            size_mm=(64.0, 14.0, 64.0),
            color="#0f172a",
            catalog_id="REAR-ELECTRICAL-KIT",
            step_mesh_id="CABLE_GROMMET_TPU",
            step_source_file="v4/assets/custom/printed/cable_grommet_split_50mm.step",
            mass_kg=0.05,
            provenance="verified-spec",
            explode_dir=(0.0, 280.0, 0.0),
        )
    )

    # Rear electrical: Shapeoko 5 Pro controller + printed STOP cradle
    # When back-right uses an exterior sliding door, mount controller & cradle cleanly inside rear-left
    # so the exterior sliding panel clears wall-back-left completely!
    ctrl_y = (
        D - 52.0
        if variant.side_access == "sliding-exterior"
        else y_b + half + wt + 47.0
    )
    visual_parts.append(
        VisualPart(
            id="elec-shapeoko-controller",
            name=(
                "Shapeoko 5 Pro controller box (low interior rear-left mount, clears sliding rail)"
                if variant.side_access == "sliding-exterior"
                else "Shapeoko 5 Pro controller box (171×337×89 mm exterior mount)"
            ),
            category="electrical",
            assembly="rear-electrical",
            center_mm=(x_back_mid * 0.58, ctrl_y, H * 0.35 if variant.side_access == "sliding-exterior" else H * 0.52),
            size_mm=(337.0, 89.0, 171.0),
            color="#334155",
            catalog_id="REAR-ELECTRICAL-KIT",
            mass_kg=2.4,
            provenance="datasheet-estimate",
            explode_dir=(0.0, 320.0, 0.0),
        )
    )
    stop_y = (
        D - 32.0
        if variant.side_access == "sliding-exterior"
        else y_b + half + wt + 27.0
    )
    visual_parts.append(
        VisualPart(
            id="elec-stop-cradle",
            name="3D-printed E-STOP pendant cradle (operator-reachable rear-left)",
            category="printed",
            assembly="rear-electrical",
            center_mm=(130.0, stop_y, H * 0.65),
            size_mm=(128.0, 48.0, 154.0),
            color="#ef4444",
            catalog_id="REAR-ELECTRICAL-KIT",
            step_mesh_id="ESTOP_CRADLE",
            step_source_file="v4/assets/custom/printed/estop_pendant_cradle.step",
            mass_kg=0.28,
            provenance="verified-spec",
            explode_dir=(0.0, 320.0, 0.0),
        )
    )

    # Roof panels according to roof_style
    roof_z = z_top + half + wt / 2.0
    if variant.roof_style == "six-panel-bolted":
        nx, ny = 2, 3
    elif variant.roof_style == "four-panel-clamped":
        nx, ny = 2, 2
    elif variant.roof_style == "three-panel-clamped":
        nx, ny = 1, 3
    elif variant.roof_style in ("two-panel-hinged", "two-panel-bolted"):
        nx, ny = 1, 2
    else:  # one-piece-single-beam: one solid roof panel over a single stout upright 30x60 centre beam
        nx, ny = 1, 1

    pw = (W + 2 * p - (nx - 1) * 2.0) / nx
    pd = (D + 2 * p - (ny - 1) * 2.0) / ny
    for ix in range(nx):
        for iy in range(ny):
            cx = -p + (ix + 0.5) * pw + ix * 2.0
            cy = -p + (iy + 0.5) * pd + iy * 2.0
            add_panel(
                f"roof-panel-{ix}-{iy}",
                f"Roof panel ({ix+1},{iy+1})",
                wall_cat,
                (cx, cy, roof_z),
                (pw, pd, wt),
                "z",
                "roof",
                structural_shear=(shear and ix == 0 and iy == 0),
                corner_nodes=(
                    ["N_FL_T", "N_FR_T", "N_RR_T", "N_RL_T"]
                    if (shear and ix == 0 and iy == 0)
                    else []
                ),
                color="#c29b61",
                opacity=0.82,
                motion_group="roof-panels",
                explode_dir=(0.0, 0.0, 260.0 + iy * 30.0),
            )
            # Visual roof retention hardware: bolts vs quick-release toggle clamps
            if variant.roof_style == "six-panel-bolted":
                # Show representative corner/edge bolt washers on each of the 6 panels
                for bx in (-pw * 0.43, 0.0, pw * 0.43):
                    for by in (-pd * 0.43, pd * 0.43):
                        visual_parts.append(
                            VisualPart(
                                id=f"roof-bolt-{ix}-{iy}-{bx:.0f}-{by:.0f}",
                                name="Roof M6×16 bolt + OBO washer",
                                category="hardware",
                                assembly="roof",
                                center_mm=(cx + bx, cy + by, roof_z + wt / 2.0 + 4.0),
                                size_mm=(22.0, 22.0, 8.0),
                                shape="cylinder",
                                color="#e2e8f0",
                                motion_group="roof-panels",
                                catalog_id="ROOF-BOLT-SET",
                                mass_kg=0.018,
                                provenance="datasheet-estimate",
                                explode_dir=(0.0, 0.0, 320.0),
                            )
                        )
            else:
                # 2–4 quick-release toggle clamps (Elesa+Ganter GN 851-160-T2, 98 mm long) cleanly inside panel edges
                for side_x in (-pw / 2.0 + 54.0, pw / 2.0 - 54.0):
                    visual_parts.append(
                        VisualPart(
                            id=f"roof-clamp-{ix}-{iy}-{side_x:.0f}",
                            name="Elesa+Ganter GN 851-160-T2 quick-release draw toggle clamp",
                            category="hardware",
                            assembly="roof",
                            center_mm=(cx + side_x, cy, roof_z + wt / 2.0 + 15.5),
                            size_mm=(98.0, 26.0, 30.0),
                            rotation_deg=(0.0, 0.0, 0.0 if side_x < 0 else 180.0),
                            color="#f59e0b",
                            motion_group="roof-panels",
                            catalog_id="TOGGLE-CLAMP-KIT",
                            step_mesh_id="GN851",
                            step_source_file="v4/assets/step/GN_851-160-T2.stp",
                            mass_kg=0.116,
                            provenance="verified-spec",
                            explode_dir=(0.0, 0.0, 320.0),
                        )
                    )

    # ------------------------------------------------------------------
    # 4. Doors (Front swinging + Left-rear & Back-right access)
    # ------------------------------------------------------------------
    doors: list[DoorMechanism] = []
    hinge_cat = _hinge_code(variant)
    hinge_spec = HINGES[hinge_cat]
    front_glz_cat = _front_glazing_code(variant)
    front_glz = PANELS[front_glz_cat]

    front_drop = 30.0 if front_hdr_code == "AST03006006" else 0.0
    front_h = H - front_drop - 12.0
    front_leaf_w = (W - (42.0 if variant.front_doors == "polycarb-6mm-mullion" else 14.0)) / 2.0

    door_frame_prof = PROFILES["AST03003004"]
    front_frame_len_m = 2.0 * (front_leaf_w + front_h) / 1000.0
    front_glz_area_m2 = max(0.05, (front_leaf_w - 60.0) * (front_h - 60.0) / 1e6)
    front_leaf_mass = (
        front_frame_len_m * door_frame_prof.mass_kg_per_m
        + front_glz_area_m2 * (front_glz.thickness_mm / 1000.0) * front_glz.density_kg_per_m3
        + 0.65
    )
    hinge_zs = [80.0, front_h / 2.0, front_h - 80.0]
    hinge_color = "#1e293b" if hinge_cat == "CFG3030" else "#94a3b8"

    for side, x_pivot, x_center, sign, order in [
        ("front-left", 0.0, front_leaf_w / 2.0 + 4.0, -1, 2),
        ("front-right", W, W - front_leaf_w / 2.0 - 4.0, 1, 1),
    ]:
        mg = f"{side}-a"
        glz_color = "#7dd3fc" if front_glz.material_kind == "glass" else "#a5f3fc"
        front_door_y = y_f  # flush inside front frame plane [-p, 0]
        add_panel(
            f"{side}-glazing",
            f"{side.replace('-', ' ').title()} glazing ({front_glz.name})",
            front_glz_cat,
            (x_center, front_door_y, front_h / 2.0 + 6.0),
            (front_leaf_w - 60.0, front_glz.thickness_mm, front_h - 60.0),
            "y",
            side,
            color=glz_color,
            opacity=0.38,
            motion_group=mg,
            category="glazing",
            explode_dir=(0.0, -220.0, 0.0),
        )
        for seg, cx, cz, sx, sz in [
            ("stile-hinge", x_pivot + (-sign * 19.0), front_h / 2.0 + 6.0, 30.0, front_h),
            ("stile-meet", x_pivot + (-sign * (front_leaf_w - 11.0)), front_h / 2.0 + 6.0, 30.0, front_h),
            ("rail-top", x_center, front_h - 9.0, front_leaf_w - 60.0, 30.0),
            ("rail-bot", x_center, 21.0, front_leaf_w - 60.0, 30.0),
        ]:
            visual_parts.append(
                VisualPart(
                    id=f"{side}-{seg}",
                    name=f"{side} {seg}",
                    category="extrusion",
                    assembly=side,
                    center_mm=(cx, front_door_y, cz),
                    size_mm=(sx, 30.0, sz),
                    color="#cbd5e1",
                    motion_group=mg,
                    catalog_id="AST03003004",
                    step_mesh_id="AST03003004",
                    step_source_file="v3/backend/enclosure/assets/AST03003004.step",
                    mass_kg=round((max(sx, sz) / 1000.0) * door_frame_prof.mass_kg_per_m, 2),
                    provenance="verified-spec",
                    explode_dir=(0.0, -220.0, 0.0),
                )
            )
        # Articulated 2-leaf surface-mounted front hinges: frame leaf stays bolted to corner post,
        # door leaf swings cleanly in lockstep with the door around the exact hinge pin!
        hinge_prefix = "CFG3030" if hinge_cat == "CFG3030" else "GN237"
        hinge_step = (
            "v3/backend/enclosure/assets/CFG3030.stp"
            if hinge_cat == "CFG3030"
            else "v4/assets/step/237-ZD-30-30-A-SW.step"
        )
        frame_leaf_suffix = "NEG" if side == "front-left" else "POS"
        door_leaf_suffix = "POS" if side == "front-left" else "NEG"
        hinge_pin_y = -p - 6.5
        for hidx, hz in enumerate(hinge_zs):
            visual_parts.append(
                VisualPart(
                    id=f"{side}-hinge-{hidx}-frame",
                    name=f"{hinge_spec.name} ({side} fixed frame leaf)",
                    category="hardware",
                    assembly=side,
                    center_mm=(x_pivot, hinge_pin_y, hz),
                    size_mm=(48.0, 12.0, 48.0),
                    color=hinge_color,
                    catalog_id=hinge_cat,
                    step_mesh_id=f"{hinge_prefix}_{frame_leaf_suffix}",
                    step_source_file=hinge_step,
                    mass_kg=round(hinge_spec.mass_kg * 0.5, 3),
                    provenance=hinge_spec.provenance,
                    explode_dir=(0.0, -140.0, 0.0),
                )
            )
            visual_parts.append(
                VisualPart(
                    id=f"{side}-hinge-{hidx}-door",
                    name=f"{hinge_spec.name} ({side} moving door leaf)",
                    category="hardware",
                    assembly=side,
                    center_mm=(x_pivot, hinge_pin_y, hz),
                    size_mm=(48.0, 12.0, 48.0),
                    color=hinge_color,
                    motion_group=mg,
                    catalog_id=hinge_cat,
                    step_mesh_id=f"{hinge_prefix}_{door_leaf_suffix}",
                    step_source_file=hinge_step,
                    mass_kg=round(hinge_spec.mass_kg * 0.5, 3),
                    provenance=hinge_spec.provenance,
                    explode_dir=(0.0, -220.0, 0.0),
                )
            )
        # Elesa+Ganter GN 4470 magnetic door catch mounted on inner front header near meeting edge
        catch_x = x_pivot + (-sign * (front_leaf_w - 42.0))
        visual_parts.append(
            VisualPart(
                id=f"{side}-mag-catch",
                name=f"Elesa+Ganter GN 4470-50-C2-L3 magnetic catch ({side})",
                category="hardware",
                assembly=side,
                center_mm=(catch_x, 8.0, front_hdr_z_bot - 36.0),
                size_mm=(50.0, 12.0, 68.0),
                color="#cbd5e1",
                catalog_id="MAG-LATCH-KIT",
                step_mesh_id="GN4470",
                step_source_file="v3/backend/enclosure/assets/GN_4470-50-C2-L3-SR.step",
                mass_kg=0.06,
                provenance="verified-spec",
                explode_dir=(0.0, -120.0, 0.0),
            )
        )
        handle_x = x_pivot + (-sign * (front_leaf_w - 26.0))
        visual_parts.append(
            VisualPart(
                id=f"{side}-handle",
                name=f"{side} U-handle",
                category="hardware",
                assembly=side,
                center_mm=(handle_x, -p - 19.0, front_h * 0.5),
                size_mm=(18.0, 36.0, 115.0),
                color="#0f172a",
                motion_group=mg,
                catalog_id="MAG-LATCH-KIT",
                mass_kg=0.09,
                provenance="assumed",
                explode_dir=(0.0, -240.0, 0.0),
            )
        )
        doors.append(
            DoorMechanism(
                id=side,
                name=f"{side.replace('-', ' ').title()} front door",
                side=side,  # type: ignore[arg-type]
                mechanism="swing",
                hinge_pivot_mm=(x_pivot, hinge_pin_y, front_h / 2.0 + 6.0),
                open_angle_deg=100.0,
                swing_sign=sign,  # type: ignore[arg-type]
                leaf_width_mm=front_leaf_w,
                leaf_height_mm=front_h,
                leaf_mass_kg=round(front_leaf_mass, 3),
                hinge_count=3,
                hinge_catalog_id=hinge_cat,
                hinge_z_stations_mm=hinge_zs,
                opening_order=0 if variant.front_doors == "polycarb-6mm-mullion" else order,
                part_ids_primary=[
                    f"{side}-glazing",
                    f"{side}-stile-hinge",
                    f"{side}-stile-meet",
                    f"{side}-rail-top",
                    f"{side}-rail-bot",
                    f"{side}-handle",
                ],
                hardware_parts_count=12,
            )
        )

    # Left-rear & Back-right access openings
    side_glz_cat = "PC-4MM"
    side_glz = PANELS[side_glz_cat]
    left_open_w = D - (y_left_mid + half)
    back_open_w = dims.back_opening_width_mm

    for side, open_w, is_left in [
        ("left-rear", left_open_w, True),
        ("back-right", back_open_w, False),
    ]:
        exp_dir = (-260.0, 0.0, 0.0) if is_left else (0.0, 260.0, 0.0)
        access = variant.side_access
        if hinged_left:
            access = "swing-doors" if is_left else "lift-off-framed"
        if access == "bifold-printed-track":
            leaf_h = side_hdr_z_bot - 66.0
            leaf_a_w = open_w / 2.0 - 20.0
            leaf_b_w = open_w / 2.0 + 20.0
            mass_a = (
                2.0 * (leaf_a_w + leaf_h) / 1000.0 * door_frame_prof.mass_kg_per_m
                + (leaf_a_w - 60.0) * (leaf_h - 60.0) / 1e6 * (side_glz.thickness_mm / 1000.0) * side_glz.density_kg_per_m3
                + 0.9
            )
            mass_b = (
                2.0 * (leaf_b_w + leaf_h) / 1000.0 * door_frame_prof.mass_kg_per_m
                + (leaf_b_w - 60.0) * (leaf_h - 60.0) / 1e6 * (side_glz.thickness_mm / 1000.0) * side_glz.density_kg_per_m3
                + 1.3
            )
            bf_z_c = 6.0 + leaf_h / 2.0
            track_z_c = side_hdr_z_bot - 19.0  # Z in [side_hdr_z_bot-36, side_hdr_z_bot-2]
            if is_left:
                pivot = (-p - left_door_clear, D - 2.0, bf_z_c)
                c_a = (-p - 15.0 - left_door_clear, D - 2.0 - leaf_a_w / 2.0, bf_z_c)
                c_b = (-p - 15.0 - left_door_clear, D - 2.0 - leaf_a_w - leaf_b_w / 2.0, bf_z_c)
                hdr_id = "rail-left-top-1" if len(left_top_chain) > 2 else "rail-left-top-0"
                # Track cleanly between left-midpost & vertical corner bracket at rear-left post
                tr_y0 = y_left_mid + post_prof.height_mm / 2.0 + 2.0
                tr_y1 = post_y_rear_inner - b_leg - 2.0
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-printed-track",
                        name="Left-rear PETG bifold track + steel adapter",
                        category="printed",
                        assembly=side,
                        center_mm=(x_l, (tr_y0 + tr_y1) / 2.0, track_z_c),
                        size_mm=(p, max(80.0, tr_y1 - tr_y0), 32.0),
                        color="#f97316",
                        catalog_id="BIFOLD-TRACK-KIT",
                        mass_kg=2.65,
                        provenance="assumed",
                        explode_dir=(-140.0, 0.0, 40.0),
                    )
                )
                add_joint(
                    f"J_{side}_adapter",
                    "RAIL-ADAPTER-3030",
                    "N_LM_T",
                    [hdr_id],
                    1.0,
                    onsite_ops=["cut-steel-angle-carrier", "drill-tap-M4-adapter", "bevel-keeper-strips"],
                )
            else:
                pivot = (W - 2.0, D + p + 2.0, bf_z_c)
                c_a = (W - 2.0 - leaf_a_w / 2.0, D + p + 17.0, bf_z_c)
                c_b = (W - 2.0 - leaf_a_w - leaf_b_w / 2.0, D + p + 17.0, bf_z_c)
                hdr_id = "rail-back-top-1" if len(back_top_chain) > 2 else "rail-back-top-0"
                tr_x0 = x_back_mid + post_prof.height_mm / 2.0 + 2.0
                tr_x1 = W - 2.0
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-printed-track",
                        name="Back-right PETG bifold track + steel adapter",
                        category="printed",
                        assembly=side,
                        center_mm=((tr_x0 + tr_x1) / 2.0, y_b, track_z_c),
                        size_mm=(max(80.0, tr_x1 - tr_x0), p, 32.0),
                        color="#f97316",
                        catalog_id="BIFOLD-TRACK-KIT",
                        mass_kg=2.65,
                        provenance="assumed",
                        explode_dir=(0.0, 140.0, 40.0),
                    )
                )
                add_joint(
                    f"J_{side}_adapter",
                    "RAIL-ADAPTER-3030",
                    "N_BM_T",
                    [hdr_id],
                    1.0,
                    onsite_ops=["cut-steel-angle-carrier", "drill-tap-M4-adapter", "bevel-keeper-strips"],
                )

            # Build proper 30x30 aluminium perimeter frame + inset PC glazing + hinges + handles + roller carrier
            for leaf_tag, l_center, l_w, l_color, mg_leaf in [
                ("leaf-a", c_a, leaf_a_w, "#67e8f9", f"{side}-a"),
                ("leaf-b", c_b, leaf_b_w, "#38bdf8", f"{side}-b"),
            ]:
                # Inset 4 mm polycarbonate pane
                glz_sz = (4.0, l_w - 60.0, leaf_h - 60.0) if is_left else (l_w - 60.0, 4.0, leaf_h - 60.0)
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-{leaf_tag}",
                        name=f"{side} bifold {leaf_tag} polycarbonate glazing",
                        category="glazing",
                        assembly=side,
                        center_mm=l_center,
                        size_mm=glz_sz,
                        color=l_color,
                        opacity=0.42,
                        motion_group=mg_leaf,
                        catalog_id=side_glz_cat,
                        mass_kg=round(mass_a if leaf_tag == "leaf-a" else mass_b, 2),
                        provenance="datasheet-estimate",
                        explode_dir=exp_dir,
                    )
                )
                # 4 perimeter 30x30 aluminium extrusions
                if is_left:
                    frame_segs = [
                        ("stile-1", (l_center[0], l_center[1] + l_w / 2.0 - 15.0, l_center[2]), (30.0, 30.0, leaf_h)),
                        ("stile-2", (l_center[0], l_center[1] - l_w / 2.0 + 15.0, l_center[2]), (30.0, 30.0, leaf_h)),
                        ("rail-top", (l_center[0], l_center[1], l_center[2] + leaf_h / 2.0 - 15.0), (30.0, l_w - 60.0, 30.0)),
                        ("rail-bot", (l_center[0], l_center[1], l_center[2] - leaf_h / 2.0 + 15.0), (30.0, l_w - 60.0, 30.0)),
                    ]
                    handle_c = (l_center[0] - 34.0, l_center[1], l_center[2])
                    handle_sz = (36.0, 18.0, 108.0)
                else:
                    frame_segs = [
                        ("stile-1", (l_center[0] + l_w / 2.0 - 15.0, l_center[1], l_center[2]), (30.0, 30.0, leaf_h)),
                        ("stile-2", (l_center[0] - l_w / 2.0 + 15.0, l_center[1], l_center[2]), (30.0, 30.0, leaf_h)),
                        ("rail-top", (l_center[0], l_center[1], l_center[2] + leaf_h / 2.0 - 15.0), (l_w - 60.0, 30.0, 30.0)),
                        ("rail-bot", (l_center[0], l_center[1], l_center[2] - leaf_h / 2.0 + 15.0), (l_w - 60.0, 30.0, 30.0)),
                    ]
                    handle_c = (l_center[0], l_center[1] + 34.0, l_center[2])
                    handle_sz = (18.0, 36.0, 108.0)
                for seg_name, seg_c, seg_sz in frame_segs:
                    visual_parts.append(
                        VisualPart(
                            id=f"{side}-{leaf_tag}-{seg_name}",
                            name=f"{side} {leaf_tag} {seg_name}",
                            category="extrusion",
                            assembly=side,
                            center_mm=seg_c,
                            size_mm=seg_sz,
                            color="#cbd5e1",
                            motion_group=mg_leaf,
                            catalog_id="AST03003004",
                            mass_kg=round(max(seg_sz) / 1000.0 * door_frame_prof.mass_kg_per_m, 2),
                            provenance="verified-spec",
                            explode_dir=exp_dir,
                        )
                    )
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-{leaf_tag}-handle",
                        name=f"{side} {leaf_tag} GHD9008B handle",
                        category="hardware",
                        assembly=side,
                        center_mm=handle_c,
                        size_mm=handle_sz,
                        color="#0f172a",
                        motion_group=mg_leaf,
                        catalog_id="MAG-LATCH-KIT",
                        mass_kg=0.05,
                        provenance="datasheet-estimate",
                        explode_dir=exp_dir,
                    )
                )
            # Articulated 2-leaf frame hinges + articulated interleaf hinges + GN 753.1 roller carrier
            bf_hinge_prefix = "CFG3030" if hinge_cat == "CFG3030" else "GN237"
            bf_hinge_step = (
                "v3/backend/enclosure/assets/CFG3030.stp"
                if hinge_cat == "CFG3030"
                else "v4/assets/step/237-ZD-30-30-A-SW.step"
            )
            bf_rot = (0.0, 0.0, -90.0) if is_left else (0.0, 0.0, 180.0)
            for hidx, hz in enumerate([80.0, leaf_h / 2.0, leaf_h - 80.0]):
                fh_c = (c_a[0] - 22.0, pivot[1], hz) if is_left else (pivot[0], c_a[1] + 22.0, hz)
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-frame-hinge-{hidx}-frame",
                        name=f"{hinge_spec.name} ({side} fixed frame leaf)",
                        category="hardware",
                        assembly=side,
                        center_mm=fh_c,
                        size_mm=(12.0, 48.0, 48.0) if is_left else (48.0, 12.0, 48.0),
                        rotation_deg=bf_rot,
                        color=hinge_color,
                        catalog_id=hinge_cat,
                        step_mesh_id=f"{bf_hinge_prefix}_NEG",
                        step_source_file=bf_hinge_step,
                        mass_kg=round(hinge_spec.mass_kg * 0.5, 3),
                        provenance=hinge_spec.provenance,
                        explode_dir=(exp_dir[0] * 0.5, exp_dir[1] * 0.5, 0.0),
                    )
                )
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-frame-hinge-{hidx}-door",
                        name=f"{hinge_spec.name} ({side} moving leaf-a)",
                        category="hardware",
                        assembly=side,
                        center_mm=fh_c,
                        size_mm=(12.0, 48.0, 48.0) if is_left else (48.0, 12.0, 48.0),
                        rotation_deg=bf_rot,
                        color=hinge_color,
                        motion_group=f"{side}-a",
                        catalog_id=hinge_cat,
                        step_mesh_id=f"{bf_hinge_prefix}_POS",
                        step_source_file=bf_hinge_step,
                        mass_kg=round(hinge_spec.mass_kg * 0.5, 3),
                        provenance=hinge_spec.provenance,
                        explode_dir=exp_dir,
                    )
                )
                inter_c = (
                    (c_a[0] - 22.0, pivot[1] - leaf_a_w, hz)
                    if is_left
                    else (pivot[0] - leaf_a_w, c_a[1] + 22.0, hz)
                )
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-inter-hinge-{hidx}-frame",
                        name=f"{hinge_spec.name} ({side} interleaf-a)",
                        category="hardware",
                        assembly=side,
                        center_mm=inter_c,
                        size_mm=(12.0, 48.0, 48.0) if is_left else (48.0, 12.0, 48.0),
                        rotation_deg=bf_rot,
                        color=hinge_color,
                        motion_group=f"{side}-a",
                        catalog_id=hinge_cat,
                        step_mesh_id=f"{bf_hinge_prefix}_NEG",
                        step_source_file=bf_hinge_step,
                        mass_kg=round(hinge_spec.mass_kg * 0.5, 3),
                        provenance=hinge_spec.provenance,
                        explode_dir=exp_dir,
                    )
                )
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-inter-hinge-{hidx}-door",
                        name=f"{hinge_spec.name} ({side} interleaf-b)",
                        category="hardware",
                        assembly=side,
                        center_mm=inter_c,
                        size_mm=(12.0, 48.0, 48.0) if is_left else (48.0, 12.0, 48.0),
                        rotation_deg=bf_rot,
                        color=hinge_color,
                        motion_group=f"{side}-b",
                        catalog_id=hinge_cat,
                        step_mesh_id=f"{bf_hinge_prefix}_POS",
                        step_source_file=bf_hinge_step,
                        mass_kg=round(hinge_spec.mass_kg * 0.5, 3),
                        provenance=hinge_spec.provenance,
                        explode_dir=exp_dir,
                    )
                )
            carrier_z_c = (6.0 + leaf_h + (track_z_c - 16.0)) / 2.0
            carrier_c = (
                (c_b[0] + 15.0, c_b[1] - leaf_b_w / 2.0 + 36.0, carrier_z_c)
                if is_left
                else (c_b[0] - leaf_b_w / 2.0 + 36.0, c_b[1] - 15.0, carrier_z_c)
            )
            visual_parts.append(
                VisualPart(
                    id=f"{side}-roller-carrier",
                    name=f"{side} Elesa+Ganter GN 753.1 roller + carrier",
                    category="hardware",
                    assembly=side,
                    center_mm=carrier_c,
                    size_mm=(45.0, 32.0, 22.0) if is_left else (32.0, 45.0, 22.0),
                    rotation_deg=(0.0, 90.0, 0.0),
                    color="#f59e0b",
                    motion_group=f"{side}-b",
                    catalog_id="BIFOLD-TRACK-KIT",
                    step_mesh_id="GN753",
                    step_source_file="v3/backend/enclosure/assets/GN_753.1-22-B5-ZL-1.stp",
                    mass_kg=0.35,
                    provenance="verified-spec",
                    explode_dir=exp_dir,
                )
            )
            doors.append(
                DoorMechanism(
                    id=side,
                    name=f"{side.replace('-', ' ').title()} bifold door",
                    side=side,  # type: ignore[arg-type]
                    mechanism="bifold-track",
                    hinge_pivot_mm=pivot,
                    open_angle_deg=88.0,
                    swing_sign=-1,
                    leaf_width_mm=leaf_a_w,
                    secondary_width_mm=leaf_b_w,
                    leaf_height_mm=leaf_h,
                    leaf_mass_kg=round(mass_a, 3),
                    secondary_mass_kg=round(mass_b, 3),
                    hinge_count=6,
                    hinge_catalog_id=hinge_cat,
                    hinge_z_stations_mm=[80.0, leaf_h / 2.0, leaf_h - 80.0],
                    part_ids_primary=[f"{side}-leaf-a"],
                    part_ids_secondary=[f"{side}-leaf-b"],
                    guide_header_member_id=hdr_id,
                    guide_rail_eccentricity_mm=23.0,
                    printed_parts_count=9,
                    hardware_parts_count=142,
                )
            )
        elif access == "swing-doors":
            leaf_h = side_hdr_z_bot - 12.0
            leaf_w = open_w - 8.0
            mass_a = (
                2.0 * (leaf_w + leaf_h) / 1000.0 * door_frame_prof.mass_kg_per_m
                + (leaf_w - 60.0) * (leaf_h - 60.0) / 1e6 * (side_glz.thickness_mm / 1000.0) * side_glz.density_kg_per_m3
                + 0.65
            )
            sw_z_c = 6.0 + leaf_h / 2.0
            if is_left:
                pivot = (-p - left_door_clear, y_left_mid + half + 4.0, sw_z_c)
                center = (-p - 15.0 - left_door_clear, y_left_mid + half + 4.0 + leaf_w / 2.0, sw_z_c)
            else:
                pivot = (x_back_mid + half + 4.0, D + p + 2.0, sw_z_c)
                center = (x_back_mid + half + 4.0 + leaf_w / 2.0, D + p + 17.0, sw_z_c)

            # Proper 30x30 aluminium perimeter door frame + inset 4 mm polycarbonate glazing + hinges + U-handle
            glz_sz = (4.0, leaf_w - 60.0, leaf_h - 60.0) if is_left else (leaf_w - 60.0, 4.0, leaf_h - 60.0)
            add_panel(
                f"{side}-swing-leaf",
                f"{side.replace('-', ' ').title()} swing door glazing (PC 4mm)",
                side_glz_cat,
                center,
                glz_sz,
                "x" if is_left else "y",
                side,
                color="#34d399",
                opacity=0.42,
                motion_group=f"{side}-a",
                category="glazing",
                explode_dir=exp_dir,
            )
            if is_left:
                sw_segs = [
                    ("stile-hinge", (center[0], center[1] - leaf_w / 2.0 + 15.0, center[2]), (30.0, 30.0, leaf_h)),
                    ("stile-latch", (center[0], center[1] + leaf_w / 2.0 - 15.0, center[2]), (30.0, 30.0, leaf_h)),
                    ("rail-top", (center[0], center[1], center[2] + leaf_h / 2.0 - 15.0), (30.0, leaf_w - 60.0, 30.0)),
                    ("rail-bot", (center[0], center[1], center[2] - leaf_h / 2.0 + 15.0), (30.0, leaf_w - 60.0, 30.0)),
                ]
                sw_handle_c = (center[0] - 34.0, center[1] + leaf_w / 2.0 - 18.0, center[2])
                sw_handle_sz = (36.0, 18.0, 115.0)
            else:
                sw_segs = [
                    ("stile-hinge", (center[0] - leaf_w / 2.0 + 15.0, center[1], center[2]), (30.0, 30.0, leaf_h)),
                    ("stile-latch", (center[0] + leaf_w / 2.0 - 15.0, center[1], center[2]), (30.0, 30.0, leaf_h)),
                    ("rail-top", (center[0], center[1], center[2] + leaf_h / 2.0 - 15.0), (leaf_w - 60.0, 30.0, 30.0)),
                    ("rail-bot", (center[0], center[1], center[2] - leaf_h / 2.0 + 15.0), (leaf_w - 60.0, 30.0, 30.0)),
                ]
                sw_handle_c = (center[0] + leaf_w / 2.0 - 18.0, center[1] + 34.0, center[2])
                sw_handle_sz = (18.0, 36.0, 115.0)
            for seg_name, seg_c, seg_sz in sw_segs:
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-{seg_name}",
                        name=f"{side} door {seg_name}",
                        category="extrusion",
                        assembly=side,
                        center_mm=seg_c,
                        size_mm=seg_sz,
                        color="#cbd5e1",
                        motion_group=f"{side}-a",
                        catalog_id="AST03003004",
                        step_mesh_id="AST03003004",
                        step_source_file="v3/backend/enclosure/assets/AST03003004.step",
                        mass_kg=round(max(seg_sz) / 1000.0 * door_frame_prof.mass_kg_per_m, 2),
                        provenance="verified-spec",
                        explode_dir=exp_dir,
                    )
                )
            visual_parts.append(
                VisualPart(
                    id=f"{side}-handle",
                    name=f"{side} door U-handle + magnetic catch",
                    category="hardware",
                    assembly=side,
                    center_mm=sw_handle_c,
                    size_mm=sw_handle_sz,
                    color="#0f172a",
                    motion_group=f"{side}-a",
                    catalog_id="MAG-LATCH-KIT",
                    mass_kg=0.14,
                    provenance="assumed",
                    explode_dir=exp_dir,
                )
            )
            sw_hinge_prefix = "CFG3030" if hinge_cat == "CFG3030" else "GN237"
            sw_hinge_step = (
                "v3/backend/enclosure/assets/CFG3030.stp"
                if hinge_cat == "CFG3030"
                else "v4/assets/step/237-ZD-30-30-A-SW.step"
            )
            sw_rot = (0.0, 0.0, -90.0) if is_left else (0.0, 0.0, 180.0)
            for hidx, hz in enumerate([80.0, leaf_h / 2.0, leaf_h - 80.0]):
                sh_c = (center[0] - 22.0, pivot[1], hz) if is_left else (pivot[0], center[1] + 22.0, hz)
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-hinge-{hidx}-frame",
                        name=f"{hinge_spec.name} ({side} fixed frame leaf)",
                        category="hardware",
                        assembly=side,
                        center_mm=sh_c,
                        size_mm=(12.0, 48.0, 48.0) if is_left else (48.0, 12.0, 48.0),
                        rotation_deg=sw_rot,
                        color=hinge_color,
                        catalog_id=hinge_cat,
                        step_mesh_id=f"{sw_hinge_prefix}_POS",
                        step_source_file=sw_hinge_step,
                        mass_kg=round(hinge_spec.mass_kg * 0.5, 3),
                        provenance=hinge_spec.provenance,
                        explode_dir=(exp_dir[0] * 0.5, exp_dir[1] * 0.5, 0.0),
                    )
                )
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-hinge-{hidx}-door",
                        name=f"{hinge_spec.name} ({side} moving door leaf)",
                        category="hardware",
                        assembly=side,
                        center_mm=sh_c,
                        size_mm=(12.0, 48.0, 48.0) if is_left else (48.0, 12.0, 48.0),
                        rotation_deg=sw_rot,
                        color=hinge_color,
                        motion_group=f"{side}-a",
                        catalog_id=hinge_cat,
                        step_mesh_id=f"{sw_hinge_prefix}_NEG",
                        step_source_file=sw_hinge_step,
                        mass_kg=round(hinge_spec.mass_kg * 0.5, 3),
                        provenance=hinge_spec.provenance,
                        explode_dir=exp_dir,
                    )
                )
            sw_pivot_aligned = (center[0] - 22.0, pivot[1], sw_z_c) if is_left else (pivot[0], center[1] + 22.0, sw_z_c)
            doors.append(
                DoorMechanism(
                    id=side,
                    name=f"{side.replace('-', ' ').title()} swing door",
                    side=side,  # type: ignore[arg-type]
                    mechanism="swing",
                    hinge_pivot_mm=sw_pivot_aligned,
                    open_angle_deg=110.0,
                    swing_sign=1,
                    leaf_width_mm=leaf_w,
                    leaf_height_mm=leaf_h,
                    leaf_mass_kg=round(mass_a, 3),
                    hinge_count=3,
                    hinge_catalog_id=hinge_cat,
                    hinge_z_stations_mm=[80.0, leaf_h / 2.0, leaf_h - 80.0],
                    part_ids_primary=[f"{side}-swing-leaf"],
                    hardware_parts_count=14,
                )
            )
        elif access == "lift-off-framed":
            # Zero-drill Lexan captured in 30x30 aluminium perimeter frame + FSP08 rubber;
            # handles bolt to T-slots, rests in bottom drop-in U-channel, held by 4 frame latches.
            panel_h = side_hdr_z_bot - 14.0
            panel_w = open_w - 6.0
            lf_z_c = 10.0 + panel_h / 2.0
            mass_a = (
                2.0 * (panel_w + panel_h) / 1000.0 * door_frame_prof.mass_kg_per_m
                + (panel_w - 60.0) * (panel_h - 60.0) / 1e6 * (side_glz.thickness_mm / 1000.0) * side_glz.density_kg_per_m3
                + 0.75
            )
            if is_left:
                pivot = (-p - left_door_clear, y_left_mid + half + open_w / 2.0, lf_z_c)
                center = (-p - 15.0 - left_door_clear, y_left_mid + half + open_w / 2.0, lf_z_c)
                glz_sz = (4.0, panel_w - 60.0, panel_h - 60.0)
                segs = [
                    ("stile-1", (center[0], center[1] - panel_w / 2.0 + 15.0, center[2]), (30.0, 30.0, panel_h)),
                    ("stile-2", (center[0], center[1] + panel_w / 2.0 - 15.0, center[2]), (30.0, 30.0, panel_h)),
                    ("rail-top", (center[0], center[1], center[2] + panel_h / 2.0 - 15.0), (30.0, panel_w - 60.0, 30.0)),
                    ("rail-bot", (center[0], center[1], center[2] - panel_h / 2.0 + 15.0), (30.0, panel_w - 60.0, 30.0)),
                ]
            else:
                pivot = (x_back_mid + half + open_w / 2.0, D + p + 2.0, lf_z_c)
                center = (x_back_mid + half + open_w / 2.0, D + p + 17.0, lf_z_c)
                glz_sz = (panel_w - 60.0, 4.0, panel_h - 60.0)
                segs = [
                    ("stile-1", (center[0] - panel_w / 2.0 + 15.0, center[1], center[2]), (30.0, 30.0, panel_h)),
                    ("stile-2", (center[0] + panel_w / 2.0 - 15.0, center[1], center[2]), (30.0, 30.0, panel_h)),
                    ("rail-top", (center[0], center[1], center[2] + panel_h / 2.0 - 15.0), (panel_w - 60.0, 30.0, 30.0)),
                    ("rail-bot", (center[0], center[1], center[2] - panel_h / 2.0 + 15.0), (panel_w - 60.0, 30.0, 30.0)),
                ]

            add_panel(
                f"{side}-liftoff-glazing",
                f"{side.replace('-', ' ').title()} framed lift-off glazing (4 mm Lexan in FSP08, zero holes)",
                side_glz_cat,
                center,
                glz_sz,
                "x" if is_left else "y",
                side,
                color="#a78bfa",
                opacity=0.42,
                motion_group=f"{side}-a",
                category="glazing",
                explode_dir=exp_dir,
            )
            for seg_name, seg_c, seg_sz in segs:
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-frame-{seg_name}",
                        name=f"{side} lift-off 30×30 perimeter {seg_name}",
                        category="extrusion",
                        assembly=side,
                        center_mm=seg_c,
                        size_mm=seg_sz,
                        color="#cbd5e1",
                        motion_group=f"{side}-a",
                        catalog_id="AST03003004",
                        step_mesh_id="AST03003004",
                        step_source_file="v3/backend/enclosure/assets/AST03003004.step",
                        mass_kg=round(max(seg_sz) / 1000.0 * door_frame_prof.mass_kg_per_m, 2),
                        provenance="verified-spec",
                        explode_dir=exp_dir,
                    )
                )
            # Two handles bolted cleanly to the outer T-slot face of the aluminium stiles (zero Lexan holes!)
            for gsign in (-1, 1):
                hc = (
                    (center[0] - 33.0, center[1] + gsign * (panel_w / 2.0 - 15.0), lf_z_c)
                    if is_left
                    else (center[0] + gsign * (panel_w / 2.0 - 15.0), center[1] + 33.0, lf_z_c)
                )
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-tslot-handle-{gsign}",
                        name=f"{side} T-slot bolted aluminium-frame handle (zero Lexan holes)",
                        category="hardware",
                        assembly=side,
                        center_mm=hc,
                        size_mm=(34.0, 18.0, 115.0) if is_left else (18.0, 34.0, 115.0),
                        color="#0f172a",
                        motion_group=f"{side}-a",
                        catalog_id="MAG-LATCH-KIT",
                        mass_kg=0.09,
                        provenance="datasheet-estimate",
                        explode_dir=exp_dir,
                    )
                )
            # Frame-mounted bottom resting U-channel ledge seated cleanly below door & outside bottom rail
            ledge_c = (
                (-p - 17.0 - left_door_clear, center[1], -3.0)
                if is_left
                else (center[0], D + p + 18.0, -3.0)
            )
            visual_parts.append(
                VisualPart(
                    id=f"{side}-bottom-ledge",
                    name=f"{side} bottom drop-in resting channel (supports full door weight)",
                    category="hardware",
                    assembly=side,
                    center_mm=ledge_c,
                    size_mm=(34.0, panel_w - 6.0, 22.0) if is_left else (panel_w - 6.0, 34.0, 22.0),
                    color="#64748b",
                    catalog_id="TOGGLE-CLAMP-KIT",
                    mass_kg=0.55,
                    provenance="assumed",
                    explode_dir=(exp_dir[0] * 0.4, exp_dir[1] * 0.4, 0.0),
                )
            )
            for lidx, lz in enumerate((140.0, side_hdr_z_bot - 100.0)):
                for sign_s in (-1, 1):
                    lc = (
                        (center[0] - 25.0, center[1] + sign_s * (panel_w * 0.44), lz)
                        if is_left
                        else (center[0] + sign_s * (panel_w * 0.44), center[1] + 25.0, lz)
                    )
                    visual_parts.append(
                        VisualPart(
                            id=f"{side}-latch-{lidx}-{sign_s}",
                            name="Elesa+Ganter GN 115-SK-22 quarter-turn latch",
                            category="hardware",
                            assembly=side,
                            center_mm=lc,
                            size_mm=(18.0, 32.0, 22.0) if is_left else (32.0, 18.0, 22.0),
                            rotation_deg=(0.0, 0.0, -90.0) if is_left else (0.0, 0.0, 180.0),
                            color="#f59e0b",
                            motion_group=f"{side}-a",
                            catalog_id="TOGGLE-CLAMP-KIT",
                            step_mesh_id="GN115",
                            step_source_file="v4/assets/step/GN_115-SK-22.stp",
                            mass_kg=0.16,
                            provenance="verified-spec",
                            explode_dir=exp_dir,
                        )
                    )
            doors.append(
                DoorMechanism(
                    id=side,
                    name=f"{side.replace('-', ' ').title()} alum-framed lift-off door",
                    side=side,  # type: ignore[arg-type]
                    mechanism="lift-off-framed",
                    hinge_pivot_mm=pivot,
                    open_angle_deg=0.0,
                    swing_sign=1,
                    leaf_width_mm=panel_w,
                    leaf_height_mm=panel_h,
                    leaf_mass_kg=round(mass_a, 3),
                    hinge_count=0,
                    hinge_catalog_id=hinge_cat,
                    part_ids_primary=[f"{side}-liftoff-glazing"],
                    hardware_parts_count=12,
                )
            )
        elif access == "lift-off-vhb":
            # Frameless 4 mm Lexan sheet (~4.6 kg) with zero holes:
            # rests on bottom U-channel, held by frame-mounted turn-buttons, gripped via 3M VHB J-edge pulls.
            panel_h = z_frame_top_outer - 12.0
            panel_w = open_w - 4.0
            vhb_z_c = 10.0 + panel_h / 2.0
            mass_a = (panel_w * panel_h / 1e6) * (side_glz.thickness_mm / 1000.0) * side_glz.density_kg_per_m3 + 0.35
            if is_left:
                pivot = (-p - left_door_clear, y_left_mid + half + open_w / 2.0, vhb_z_c)
                center = (-p - 2.0 - left_door_clear, y_left_mid + half + open_w / 2.0, vhb_z_c)
                size = (4.0, panel_w, panel_h)
            else:
                pivot = (x_back_mid + half + open_w / 2.0, D + p + 2.0, vhb_z_c)
                center = (x_back_mid + half + open_w / 2.0, D + p + 4.0, vhb_z_c)
                size = (panel_w, 4.0, panel_h)

            add_panel(
                f"{side}-vhb-panel",
                f"{side.replace('-', ' ').title()} frameless 4 mm Lexan lift-off (zero holes)",
                side_glz_cat,
                center,
                size,
                "x" if is_left else "y",
                side,
                color="#c084fc",
                opacity=0.45,
                motion_group=f"{side}-a",
                category="glazing",
                explode_dir=exp_dir,
            )
            # Two anodized aluminium J-profile edge-pull strips bonded cleanly onto outer face via 3M VHB
            for gsign in (-1, 1):
                ec = (
                    (center[0] - 13.0, center[1] + gsign * (panel_w / 2.0 - 16.0), vhb_z_c)
                    if is_left
                    else (center[0] + gsign * (panel_w / 2.0 - 16.0), center[1] + 13.0, vhb_z_c)
                )
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-vhb-edge-pull-{gsign}",
                        name=f"{side} anodized J-profile 3M VHB edge-pull strip (zero Lexan holes)",
                        category="hardware",
                        assembly=side,
                        center_mm=ec,
                        size_mm=(20.0, 22.0, 260.0) if is_left else (22.0, 20.0, 260.0),
                        color="#e11d48",
                        motion_group=f"{side}-a",
                        catalog_id="VHB-EDGE-PULL-PAIR",
                        mass_kg=0.08,
                        provenance="assumed",
                        explode_dir=exp_dir,
                    )
                )
            # Bottom drop-in U-channel ledge seated cleanly below Lexan & outside bottom frame rail
            ledge_c = (
                (-p - 9.0 - left_door_clear, center[1], -2.0)
                if is_left
                else (center[0], D + p + 10.0, -2.0)
            )
            visual_parts.append(
                VisualPart(
                    id=f"{side}-bottom-ledge",
                    name=f"{side} bottom drop-in U-channel ledge",
                    category="hardware",
                    assembly=side,
                    center_mm=ledge_c,
                    size_mm=(18.0, panel_w - 8.0, 20.0) if is_left else (panel_w - 8.0, 18.0, 20.0),
                    color="#64748b",
                    catalog_id="TOGGLE-CLAMP-KIT",
                    mass_kg=0.40,
                    provenance="assumed",
                    explode_dir=(exp_dir[0] * 0.4, exp_dir[1] * 0.4, 0.0),
                )
            )
            # 4 Frame-mounted overlapping turn-button clamps (zero Lexan holes!):
            # Post standoff base bolts into bare aluminum T-slot on post-left-mid/post-rl (or post-back-mid/post-rr);
            # rotating cam tongue bridges from that aluminum post 20 mm over the outer face of the Lexan edge!
            for lidx, lz in enumerate((160.0, side_hdr_z_bot - 100.0)):
                for sign_s in (-1, 1):
                    if is_left:
                        seam_y = (y_left_mid + half) if sign_s == -1 else D
                        post_y = (y_left_mid + half - 7.5) if sign_s == -1 else (D + 9.0)
                        base_c = (-p - 3.3, post_y, lz)
                        base_sz = (6.4, 13.0, 18.0)
                        arm_c = (-p - 11.2, seam_y + sign_s * -1.0, lz)
                        arm_sz = (9.0, 32.0, 18.0)
                    else:
                        seam_x = (x_back_mid + half) if sign_s == -1 else W
                        post_x = (x_back_mid + half - 7.5) if sign_s == -1 else (W + 9.0)
                        base_c = (post_x, D + p + 3.3, lz)
                        base_sz = (13.0, 6.4, 18.0)
                        arm_c = (seam_x + sign_s * -1.0, D + p + 11.2, lz)
                        arm_sz = (32.0, 9.0, 18.0)
                    visual_parts.append(
                        VisualPart(
                            id=f"{side}-turnbutton-base-{lidx}-{sign_s}",
                            name="3D-printed PETG turn-button T-slot standoff boss (bolted to aluminum post)",
                            category="printed",
                            assembly=side,
                            center_mm=base_c,
                            size_mm=base_sz,
                            rotation_deg=(0.0, 0.0, 0.0) if is_left else (0.0, 0.0, -90.0),
                            color="#334155",
                            catalog_id="TOGGLE-CLAMP-KIT",
                            step_mesh_id="TURNBUTTON_BOSS",
                            step_source_file="v4/assets/custom/printed/turnbutton_standoff_boss.step",
                            mass_kg=0.035,
                            provenance="verified-spec",
                            explode_dir=(exp_dir[0] * 0.5, exp_dir[1] * 0.5, 0.0),
                        )
                    )
                    visual_parts.append(
                        VisualPart(
                            id=f"{side}-turnbutton-{lidx}-{sign_s}",
                            name="Elesa+Ganter GN 115-SK-22 turn-button cam lever (bridges aluminum post over Lexan edge)",
                            category="hardware",
                            assembly=side,
                            center_mm=arm_c,
                            size_mm=arm_sz,
                            rotation_deg=(0.0, 0.0, -90.0) if is_left else (0.0, 0.0, 180.0),
                            color="#f59e0b",
                            catalog_id="TOGGLE-CLAMP-KIT",
                            step_mesh_id="GN115",
                            step_source_file="v4/assets/step/GN_115-SK-22.stp",
                            mass_kg=0.04,
                            provenance="verified-spec",
                            explode_dir=(exp_dir[0] * 0.5, exp_dir[1] * 0.5, 0.0),
                        )
                    )
            doors.append(
                DoorMechanism(
                    id=side,
                    name=f"{side.replace('-', ' ').title()} 3M VHB edge-pull lift-off",
                    side=side,  # type: ignore[arg-type]
                    mechanism="lift-off-vhb",
                    hinge_pivot_mm=pivot,
                    open_angle_deg=0.0,
                    swing_sign=1,
                    leaf_width_mm=panel_w,
                    leaf_height_mm=panel_h,
                    leaf_mass_kg=round(mass_a, 3),
                    hinge_count=0,
                    hinge_catalog_id=hinge_cat,
                    part_ids_primary=[f"{side}-vhb-panel"],
                    hardware_parts_count=8,
                )
            )
        else:  # sliding-exterior
            # Exterior 1D straight sliding door: 30x30 framed Lexan (zero holes!) riding on
            # top & bottom exterior aluminium tracks cleanly outside the fixed wall plane (5 mm air gap).
            sl_offset = p + side_wall_gap + wt + 20.5  # inner door face sits 5.5 mm outside fixed wall outer face
            leaf_h = side_hdr_z_bot - 36.0
            sl_z_c = 12.0 + leaf_h / 2.0  # Z in [12, side_hdr_z_bot - 24]
            track_top_z = side_hdr_z_bot + 16.0  # Z in [side_hdr_z_bot+5, side_hdr_z_bot+27]
            vwheel_z = side_hdr_z_bot - 10.0  # Z in [side_hdr_z_bot-23, side_hdr_z_bot+3] (bridges door -> track!)
            track_bot_z = -12.0  # Z in [-22, -2], cleanly below door bottom Z=12
            leaf_w = open_w + 16.0
            mass_a = (
                2.0 * (leaf_w + leaf_h) / 1000.0 * door_frame_prof.mass_kg_per_m
                + (leaf_w - 60.0) * (leaf_h - 60.0) / 1e6 * (side_glz.thickness_mm / 1000.0) * side_glz.density_kg_per_m3
                + 1.1
            )
            if is_left:
                pivot = (-sl_offset, y_left_mid + half + open_w / 2.0, sl_z_c)
                center = (-sl_offset, y_left_mid + half + open_w / 2.0, sl_z_c)
                glz_sz = (4.0, leaf_w - 60.0, leaf_h - 60.0)
                sl_segs = [
                    ("stile-1", (center[0], center[1] - leaf_w / 2.0 + 15.0, center[2]), (30.0, 30.0, leaf_h)),
                    ("stile-2", (center[0], center[1] + leaf_w / 2.0 - 15.0, center[2]), (30.0, 30.0, leaf_h)),
                    ("rail-top", (center[0], center[1], center[2] + leaf_h / 2.0 - 15.0), (30.0, leaf_w - 60.0, 30.0)),
                    ("rail-bot", (center[0], center[1], center[2] - leaf_h / 2.0 + 15.0), (30.0, leaf_w - 60.0, 30.0)),
                ]
                handle_c = (center[0] - 32.0, center[1] - leaf_w / 2.0 + 18.0, center[2])
                handle_sz = (32.0, 18.0, 120.0)
                # Full-depth exterior top & bottom sliding rails (Y = 0..D)
                for rtag, rz, rzh in (("top", track_top_z, 22.0), ("bot", track_bot_z, 20.0)):
                    visual_parts.append(
                        VisualPart(
                            id=f"{side}-slide-rail-{rtag}",
                            name=f"{side} exterior 1D sliding track ({rtag})",
                            category="hardware",
                            assembly=side,
                            center_mm=(-sl_offset, D / 2.0, rz),
                            size_mm=(34.0, D + p, rzh),
                            color="#0ea5e9",
                            catalog_id="SLIDING-TRACK-KIT",
                            mass_kg=0.65,
                            provenance="assumed",
                            explode_dir=(-140.0, 0.0, 0.0),
                        )
                    )
                for wsign in (-1, 1):
                    visual_parts.append(
                        VisualPart(
                            id=f"{side}-vwheel-{wsign}",
                            name=f"{side} top roller carriage (GN 753.1 roller profile)",
                            category="hardware",
                            assembly=side,
                            center_mm=(center[0], center[1] + wsign * (leaf_w * 0.36), vwheel_z),
                            size_mm=(34.0, 52.0, 24.0),
                            color="#f59e0b",
                            motion_group=f"{side}-a",
                            catalog_id="SLIDING-TRACK-KIT",
                            step_mesh_id="GN753",
                            step_source_file="v3/backend/enclosure/assets/GN_753.1-22-B5-ZL-1.stp",
                            mass_kg=0.18,
                            provenance="verified-spec",
                            explode_dir=exp_dir,
                        )
                    )
            else:
                pivot = (x_back_mid + half + open_w / 2.0, D + sl_offset, sl_z_c)
                center = (x_back_mid + half + open_w / 2.0, D + sl_offset, sl_z_c)
                glz_sz = (leaf_w - 60.0, 4.0, leaf_h - 60.0)
                sl_segs = [
                    ("stile-1", (center[0] - leaf_w / 2.0 + 15.0, center[1], center[2]), (30.0, 30.0, leaf_h)),
                    ("stile-2", (center[0] + leaf_w / 2.0 - 15.0, center[1], center[2]), (30.0, 30.0, leaf_h)),
                    ("rail-top", (center[0], center[1], center[2] + leaf_h / 2.0 - 15.0), (leaf_w - 60.0, 30.0, 30.0)),
                    ("rail-bot", (center[0], center[1], center[2] - leaf_h / 2.0 + 15.0), (leaf_w - 60.0, 30.0, 30.0)),
                ]
                handle_c = (center[0] - leaf_w / 2.0 + 18.0, center[1] + 32.0, center[2])
                handle_sz = (18.0, 32.0, 120.0)
                # Full-width exterior top & bottom sliding rails (X = 0..W)
                for rtag, rz, rzh in (("top", track_top_z, 22.0), ("bot", track_bot_z, 20.0)):
                    visual_parts.append(
                        VisualPart(
                            id=f"{side}-slide-rail-{rtag}",
                            name=f"{side} exterior 1D sliding track ({rtag})",
                            category="hardware",
                            assembly=side,
                            center_mm=(W / 2.0, D + sl_offset, rz),
                            size_mm=(W + p, 34.0, rzh),
                            color="#0ea5e9",
                            catalog_id="SLIDING-TRACK-KIT",
                            mass_kg=0.65,
                            provenance="assumed",
                            explode_dir=(0.0, 140.0, 0.0),
                        )
                    )
                for wsign in (-1, 1):
                    visual_parts.append(
                        VisualPart(
                            id=f"{side}-vwheel-{wsign}",
                            name=f"{side} top roller carriage (GN 753.1 roller profile)",
                            category="hardware",
                            assembly=side,
                            center_mm=(center[0] + wsign * (leaf_w * 0.36), center[1], vwheel_z),
                            size_mm=(52.0, 34.0, 24.0),
                            rotation_deg=(0.0, 0.0, 90.0),
                            color="#f59e0b",
                            motion_group=f"{side}-a",
                            catalog_id="SLIDING-TRACK-KIT",
                            step_mesh_id="GN753",
                            step_source_file="v3/backend/enclosure/assets/GN_753.1-22-B5-ZL-1.stp",
                            mass_kg=0.18,
                            provenance="verified-spec",
                            explode_dir=exp_dir,
                        )
                    )

            add_panel(
                f"{side}-sliding-glazing",
                f"{side.replace('-', ' ').title()} exterior 1D sliding door glazing (4 mm Lexan in FSP08, zero holes)",
                side_glz_cat,
                center,
                glz_sz,
                "x" if is_left else "y",
                side,
                color="#38bdf8",
                opacity=0.44,
                motion_group=f"{side}-a",
                category="glazing",
                explode_dir=exp_dir,
            )
            for seg_name, seg_c, seg_sz in sl_segs:
                visual_parts.append(
                    VisualPart(
                        id=f"{side}-slide-{seg_name}",
                        name=f"{side} sliding door 30×30 {seg_name}",
                        category="extrusion",
                        assembly=side,
                        center_mm=seg_c,
                        size_mm=seg_sz,
                        color="#cbd5e1",
                        motion_group=f"{side}-a",
                        catalog_id="AST03003004",
                        step_mesh_id="AST03003004",
                        step_source_file="v3/backend/enclosure/assets/AST03003004.step",
                        mass_kg=round(max(seg_sz) / 1000.0 * door_frame_prof.mass_kg_per_m, 2),
                        provenance="verified-spec",
                        explode_dir=exp_dir,
                    )
                )
            visual_parts.append(
                VisualPart(
                    id=f"{side}-slide-handle",
                    name=f"{side} sliding door T-slot pull handle (zero Lexan holes)",
                    category="hardware",
                    assembly=side,
                    center_mm=handle_c,
                    size_mm=handle_sz,
                    color="#0f172a",
                    motion_group=f"{side}-a",
                    catalog_id="SLIDING-TRACK-KIT",
                    mass_kg=0.12,
                    provenance="assumed",
                    explode_dir=exp_dir,
                )
            )
            doors.append(
                DoorMechanism(
                    id=side,
                    name=f"{side.replace('-', ' ').title()} exterior 1D sliding door",
                    side=side,  # type: ignore[arg-type]
                    mechanism="sliding-exterior",
                    hinge_pivot_mm=pivot,
                    open_angle_deg=100.0,  # 0..100% slide travel along wall
                    swing_sign=1,
                    leaf_width_mm=leaf_w,
                    leaf_height_mm=leaf_h,
                    leaf_mass_kg=round(mass_a, 3),
                    hinge_count=0,
                    hinge_catalog_id=hinge_cat,
                    part_ids_primary=[f"{side}-sliding-glazing"],
                    hardware_parts_count=16,
                )
            )

    # ------------------------------------------------------------------
    # 5. Machine, Hose Support Hardware & Hose Route Spec (PR #23)
    # ------------------------------------------------------------------
    detail: OrderDetail | None = None
    obstacle_top_z = dims.machine_obstacle_height_mm
    if variant.detail_level == "order":
        detail = build_order_detail(
            dims, y_beam, y_left_mid, x_back_mid, visual_parts, panels, joints,
            {k: v.xyz_mm for k, v in nodes.items()}, {b.id: _physical_part(b.id) for b in beams},
        )
        visual_parts, panels, joints, doors = detail.parts, detail.panels, detail.joints, detail.doors
        assert detail.machine is not None
        obstacle_top_z = detail.machine.top_z_mm
    else:
        visual_parts.append(
            VisualPart(
                id="ref-shapeoko-machine",
                name="Shapeoko 5 Pro 4×4 provisional machine envelope",
                category="reference",
                assembly="references",
                center_mm=(W / 2.0, D / 2.0, dims.machine_obstacle_height_mm / 2.0),
                size_mm=(dims.machine_width_mm, dims.machine_depth_mm, dims.machine_obstacle_height_mm),
                color="#475569",
                opacity=0.18,
                motion_group="reference",
                provenance="assumed",
            )
        )

    roof_beam_h = PROFILES[roof_beam_code].width_mm if roof_roll == 90.0 else PROFILES[roof_beam_code].height_mm
    roof_underside = z_frame_top_outer - roof_beam_h
    available_headroom = roof_underside - obstacle_top_z

    if variant.hose_system == "straight-placeholder":
        susp_drop = 0.0
        req_loop = 2.0 * dims.hose_min_bend_radius_mm + dims.hose_od_mm + 85.0
        est_len = 2500.0
    elif variant.hose_system == "overhead-boom":
        susp_drop = 55.0
        req_loop = 2.0 * dims.hose_min_bend_radius_mm + dims.hose_od_mm + susp_drop + 25.0
        est_len = 2950.0
    else:  # xy-trolley
        susp_drop = 85.0
        req_loop = 2.0 * dims.hose_min_bend_radius_mm + dims.hose_od_mm + susp_drop + 30.0
        est_len = 3300.0

    # Mount the hose-arm swivel directly onto the underside T-slots of the stout central roof beam
    # (zero roof plywood bending!) while keeping the hose bulkhead hole cleanly beside the beam in the
    # open roof panel bay (passes HOS-03 >= 20 mm edge-to-edge beam clearance).
    has_mid_beam = any(abs(ry - D / 2.0) < 80.0 for ry in roof_ys)
    has_centre_divider = variant.roof_style in ("six-panel-bolted", "four-panel-clamped")
    if has_mid_beam:
        beam_pivot_y = roof_ys[0]
        boom_pivot = (W * 0.50, beam_pivot_y)
        boom_link_len = 430.0
        # Keep >= 48 mm edge-to-edge bulkhead clearance whether central beam is 30 mm or 60 mm wide
        bulkhead_offset_y = roof_bar_y_w / 2.0 + 80.0
        roof_entry = (
            (W * 0.50 - bulkhead_offset_y, beam_pivot_y + bulkhead_offset_y)
            if has_centre_divider
            else (W * 0.50, beam_pivot_y + bulkhead_offset_y)
        )
    else:
        # Two-beam roof (D/3 & 2D/3): bolt swivel directly under rear crossbar roof-bar-1;
        # hose bulkhead sits cleanly in the middle open bay (Y = 0.5*D).
        beam_pivot_y = roof_ys[-1]
        boom_pivot = (W * 0.50, beam_pivot_y)
        boom_link_len = 430.0
        roof_entry = (
            (W * 0.25, D * 0.50)
            if (has_centre_divider or variant.hose_system == "straight-placeholder")
            else (W * 0.50, D * 0.50)
        )

    # Measure exact edge-to-edge clearance from bulkhead outer radius to every roof beam
    bulkhead_rad = (dims.hose_od_mm + 24.0) / 2.0
    min_beam_clr = 9999.0
    for bm in beams:
        if bm.assembly != "roof":
            continue
        p1 = nodes[bm.node_i].xyz_mm
        p2 = nodes[bm.node_j].xyz_mm
        # Distance from roof_entry (2D XY) to beam segment p1->p2
        vx, vy = p2[0] - p1[0], p2[1] - p1[1]
        l2 = vx * vx + vy * vy
        if l2 < 1e-6:
            continue
        t_proj = max(0.0, min(1.0, ((roof_entry[0] - p1[0]) * vx + (roof_entry[1] - p1[1]) * vy) / l2))
        qx, qy = p1[0] + t_proj * vx, p1[1] + t_proj * vy
        dist_center = math.hypot(roof_entry[0] - qx, roof_entry[1] - qy)
        beam_half_w = (bm.section_height_mm if bm.roll_deg == 90.0 else bm.section_width_mm) / 2.0
        min_beam_clr = min(min_beam_clr, dist_center - beam_half_w - bulkhead_rad)

    hose = HoseRouteSpec(
        system=variant.hose_system,
        roof_entry_xy_mm=(round(roof_entry[0], 1), round(roof_entry[1], 1)),
        boom_pivot_xy_mm=(round(boom_pivot[0], 1), round(boom_pivot[1], 1)),
        boom_link_length_mm=boom_link_len,
        roof_underside_z_mm=roof_underside,
        obstacle_top_z_mm=obstacle_top_z,
        available_headroom_mm=round(available_headroom, 1),
        suspension_drop_mm=susp_drop,
        hanging_length_mm=850.0,
        hose_od_mm=dims.hose_od_mm,
        min_bend_radius_mm=dims.hose_min_bend_radius_mm,
        required_loop_height_mm=round(req_loop, 1),
        estimated_total_length_mm=est_len,
        bulkhead_beam_clearance_mm=round(min_beam_clr, 1),
    )

    # Physical 160x160x5 mm aluminum adapter plate (bolted across both parallel T-slots of the 60x60 roof beam)
    # + Häfele/Gedotec 155x155x11 mm steel turntable swivel plate bolted flush beneath it (0.2 mm gap -> 0 collisions)
    if variant.hose_system == "overhead-boom":
        visual_parts.append(
            VisualPart(
                id="hose-boom-adapter-plate",
                name="CNC 160×160×5 mm 6061-T6 aluminium swivel adapter plate (twin-slot 60×60 roof beam)",
                category="hose",
                assembly="hose",
                center_mm=(boom_pivot[0], boom_pivot[1], roof_underside - 2.7),
                size_mm=(160.0, 160.0, 5.0),
                color="#cbd5e1",
                motion_group="hose",
                catalog_id="HOSE-ARM-KIT",
                step_mesh_id="BOOM_ADAPTER_PLATE",
                step_source_file="v4/assets/custom/cnc/boom_adapter_plate_160x160x5.step",
                mass_kg=0.35,
                provenance="verified-spec",
                explode_dir=(0.0, 0.0, 150.0),
            )
        )
        visual_parts.append(
            VisualPart(
                id="hose-boom-swivel-plate",
                name="Häfele/Gedotec 155×155 mm steel swivel bearing plate (150 kg rated, bolted to adapter plate)",
                category="hose",
                assembly="hose",
                center_mm=(boom_pivot[0], boom_pivot[1], roof_underside - 11.0),
                size_mm=(155.0, 155.0, 11.0),
                color="#64748b",
                motion_group="hose",
                catalog_id="HOSE-ARM-KIT",
                mass_kg=0.72,
                provenance="datasheet-estimate",
                explode_dir=(0.0, 0.0, 130.0),
            )
        )

    # Record exact Ø64 mm circular roof hose bulkhead cutout on the matching roof panel for panels.dxf!
    bulkhead_od = dims.hose_od_mm + 24.0
    for pidx, pnl in enumerate(panels):
        if pnl.assembly != "roof":
            continue
        px0 = pnl.center_mm[0] - pnl.size_mm[0] / 2.0
        px1 = pnl.center_mm[0] + pnl.size_mm[0] / 2.0
        py0 = pnl.center_mm[1] - pnl.size_mm[1] / 2.0
        py1 = pnl.center_mm[1] + pnl.size_mm[1] / 2.0
        if px0 <= roof_entry[0] <= px1 and py0 <= roof_entry[1] <= py1:
            local_x = roof_entry[0] - px0
            local_y = roof_entry[1] - py0
            roof_cut = (
                {"kind": 1.0, "cx": round(local_x, 1), "cy": round(local_y, 1), "d": round(bulkhead_od, 1)}
                if pnl.size_mm[0] >= pnl.size_mm[1]
                else {"kind": 1.0, "cx": round(local_y, 1), "cy": round(local_x, 1), "d": round(bulkhead_od, 1)}
            )
            panels[pidx] = pnl.model_copy(update={"cutouts_mm": [*pnl.cutouts_mm, roof_cut]})
            break

    # 3D-printed TPU 95A roof flange gasket + PETG bulkhead collar + 90° swept exterior osVAC exhaust elbow
    visual_parts.append(
        VisualPart(
            id="hose-roof-tpu-gasket",
            name="3D-printed TPU 95A roof exhaust bulkhead seal gasket (Ø84×4 mm)",
            category="printed",
            assembly="hose",
            center_mm=(roof_entry[0], roof_entry[1], roof_z + wt / 2.0 + 2.5),
            size_mm=(bulkhead_od + 20.0, bulkhead_od + 20.0, 4.0),
            shape="cylinder",
            color="#0f172a",
            motion_group="hose",
            catalog_id="HOSE-COLLAR-BASIC",
            step_mesh_id="EXHAUST_TPU_GASKET",
            step_source_file="v4/assets/custom/printed/exhaust_roof_tpu_gasket_84x4.step",
            mass_kg=0.03,
            provenance="verified-spec",
            explode_dir=(0.0, 0.0, 300.0),
        )
    )
    visual_parts.append(
        VisualPart(
            id="hose-roof-bulkhead",
            name="3D-printed PETG 40 mm roof exhaust bulkhead flange (osVAC M32/F32, clear of roof beams)",
            category="printed",
            assembly="hose",
            center_mm=(roof_entry[0], roof_entry[1], roof_z + wt / 2.0 + 28.0),
            size_mm=(bulkhead_od + 20.0, bulkhead_od + 20.0, 46.0),
            shape="cylinder",
            color="#38bdf8",
            motion_group="hose",
            catalog_id="HOSE-COLLAR-BASIC",
            step_mesh_id="EXHAUST_BULKHEAD",
            step_source_file="v4/assets/custom/printed/exhaust_roof_bulkhead_40mm.step",
            mass_kg=0.14,
            provenance="verified-spec",
            explode_dir=(0.0, 0.0, 320.0),
        )
    )
    visual_parts.append(
        VisualPart(
            id="hose-roof-90-elbow",
            name="3D-printed PETG 90° swept exterior exhaust elbow -> Nilfisk AERO 21-21 PC hose",
            category="printed",
            assembly="hose",
            center_mm=(roof_entry[0] - 31.5, roof_entry[1], roof_z + wt / 2.0 + 90.1),
            size_mm=(117.0, 54.0, 78.0),
            color="#0284c7",
            motion_group="hose",
            catalog_id="HOSE-COLLAR-BASIC",
            step_mesh_id="EXHAUST_ELBOW_90",
            step_source_file="v4/assets/custom/printed/exhaust_90deg_elbow_nilfisk.step",
            mass_kg=0.11,
            provenance="verified-spec",
            explode_dir=(0.0, 0.0, 350.0),
        )
    )

    # Stationary overhead rails for XY trolley (the moving hose arm & moving X-bridge animate live with the hose!)
    if variant.hose_system == "xy-trolley":
        for rx_id, rx_pos in (("left", 140.0), ("right", W - 140.0)):
            visual_parts.append(
                VisualPart(
                    id=f"hose-xy-yrail-{rx_id}",
                    name=f"XY hose suspension Y-rail ({rx_id})",
                    category="hose",
                    assembly="hose",
                    center_mm=(rx_pos, D / 2.0, roof_underside - 24.0),
                    size_mm=(20.0, D - 120.0, 20.0),
                    color="#0ea5e9",
                    motion_group="hose",
                    catalog_id="HOSE-XY-TROLLEY-KIT",
                    mass_kg=1.3,
                    provenance="assumed",
                    explode_dir=(0.0, 0.0, 150.0),
                )
            )

    # ------------------------------------------------------------------
    # 6. Geometric Clearances, Workpiece Loading & Airflow Ratio
    # ------------------------------------------------------------------
    front_aperture_w = W - (30.0 if variant.front_doors == "polycarb-6mm-mullion" else 0.0)
    # Note: removable mullion can be lifted out for full 4x4 sheet loading, so effective width is W
    effective_loading_w = W
    loading_margin_w = effective_loading_w - dims.workpiece_width_mm
    loading_margin_h = front_h - dims.workpiece_thickness_mm
    workpiece_ok = loading_margin_w >= 80.0 and loading_margin_h >= 200.0

    # Passive baffled makeup-air inlet (240x80 mm aperture -> 16,632 mm^2 min passage with 6 mm baffles)
    inlet_min_passage = (inlet_w - 12.0) * (inlet_h - 7.0)  # 228 * 73 = 16,644 mm^2
    hose_area = math.pi * (dims.hose_od_mm * 0.85 / 2.0) ** 2  # inner bore area (~85% of OD)
    inlet_ratio = inlet_min_passage / max(1.0, hose_area)

    clearance_notes: list[str] = [
        f"Front loading aperture {effective_loading_w:.0f}×{front_h:.0f} mm vs {dims.workpiece_width_mm:.0f}×{dims.workpiece_thickness_mm:.0f} mm board.",
        f"Right-wall baffled passive inlet provides {inlet_min_passage:.0f} mm² ({inlet_ratio:.1f}× hose bore area) with 72 mm projection inside {dims.right_wall_clearance_mm:.0f} mm wall gap.",
    ]
    if variant.front_doors == "polycarb-6mm-mullion":
        clearance_notes.append("Centre mullion must be unclipped for full 1219 mm sheet loading.")

    # Exact 3D AABB static part-interference audit (excludes translucent reference envelopes)
    phys_parts = [vp for vp in visual_parts if vp.category != "reference"] if detail is None else []
    collision_pairs: list[str] = []
    for i in range(len(phys_parts)):
        a = phys_parts[i]
        ax0, ay0, az0 = (a.center_mm[k] - a.size_mm[k] / 2.0 for k in range(3))
        ax1, ay1, az1 = (a.center_mm[k] + a.size_mm[k] / 2.0 for k in range(3))
        for j in range(i + 1, len(phys_parts)):
            b = phys_parts[j]
            # Two mating leaves of the same articulated hinge share the same physical hinge pin
            if (
                a.id.endswith("-frame")
                and b.id.endswith("-door")
                and a.id[:-6] == b.id[:-5]
            ) or (
                b.id.endswith("-frame")
                and a.id.endswith("-door")
                and b.id[:-6] == a.id[:-5]
            ):
                continue
            bx0, by0, bz0 = (b.center_mm[k] - b.size_mm[k] / 2.0 for k in range(3))
            bx1, by1, bz1 = (b.center_mm[k] + b.size_mm[k] / 2.0 for k in range(3))
            ox = min(ax1, bx1) - max(ax0, bx0)
            oy = min(ay1, by1) - max(ay0, by0)
            oz = min(az1, bz1) - max(az0, bz0)
            if ox > 0.5 and oy > 0.5 and oz > 0.5:
                collision_pairs.append(f"{a.id} <-> {b.id} ({ox:.1f}×{oy:.1f}×{oz:.1f} mm)")

    clearance = GeometryClearanceReport(
        workpiece_loading_ok=workpiece_ok,
        front_aperture_width_mm=round(front_aperture_w, 1),
        front_aperture_height_mm=round(front_h, 1),
        loading_margin_width_mm=round(loading_margin_w, 1),
        loading_margin_height_mm=round(loading_margin_h, 1),
        swept_door_collision_free=(len(collision_pairs) == 0),
        air_inlet_width_mm=inlet_w,
        air_inlet_height_mm=inlet_h,
        air_inlet_min_passage_mm2=round(inlet_min_passage, 1),
        hose_cross_section_mm2=round(hose_area, 1),
        inlet_to_hose_ratio=round(inlet_ratio, 2),
        right_wall_no_service_items=(dims.right_wall_clearance_mm >= 120.0),
        collision_pair_count=len(collision_pairs),
        collision_pairs=collision_pairs[:20],
        notes=clearance_notes,
    )

    # ------------------------------------------------------------------
    # 7. Total Mass & Center of Mass (closed state)
    # ------------------------------------------------------------------
    mass_items: list[tuple[float, tuple[float, float, float]]] = []
    for bm in beams:
        prof = PROFILES[bm.catalog_id]
        m = (bm.length_mm / 1000.0) * prof.mass_kg_per_m
        mass_items.append((m, _mid(nodes[bm.node_i].xyz_mm, nodes[bm.node_j].xyz_mm)))
    for pnl in panels:
        if pnl.assembly in ("front-left", "front-right", "left-rear", "back-right"):
            continue
        spec = PANELS[pnl.catalog_id]
        vol_m3 = (pnl.size_mm[0] * pnl.size_mm[1] * pnl.size_mm[2]) / 1e9
        mass_items.append((vol_m3 * spec.density_kg_per_m3, pnl.center_mm))
    for d in doors:
        mass_items.append((d.leaf_mass_kg + d.secondary_mass_kg, d.hinge_pivot_mm))
    for j in joints:
        j_spec = JOINTS[j.catalog_id]
        mass_items.append((j_spec.mass_kg, nodes[j.node_id].xyz_mm))

    total_mass = sum(m for m, _ in mass_items)
    if total_mass > 0:
        com = (
            round(sum(m * pt[0] for m, pt in mass_items) / total_mass, 1),
            round(sum(m * pt[1] for m, pt in mass_items) / total_mass, 1),
            round(sum(m * pt[2] for m, pt in mass_items) / total_mass, 1),
        )
    else:
        com = (W / 2.0, D / 2.0, H / 2.0)

    rev = hashlib.sha256(variant.model_dump_json(exclude={"measurements"}).encode()).hexdigest()[:12]

    visual_parts = [
        vp.model_copy(update={"assembly_step": _classify_assembly_step(vp)})
        for vp in visual_parts
    ]

    design = DesignGraph(
        revision=rev,
        variant=variant,
        nodes=list(nodes.values()),
        beams=beams,
        panels=panels,
        joints=joints,
        doors=doors,
        visual_parts=visual_parts,
        hose=hose,
        clearance=clearance,
        total_mass_kg=round(total_mass, 2),
        center_of_mass_mm=com,
        connectors=detail.connectors if detail else [],
        fixings=detail.fixings if detail else [],
        glazing=detail.glazing if detail else [],
        mounts=detail.mounts if detail else [],
        machine=detail.machine if detail else None,
    )
    if detail is None:
        return design
    res = audit(design)
    return design.model_copy(update={"clearance": clearance.model_copy(update={
        "collision_pair_count": len(res.static_collisions) + len(res.swept_collisions),
        "collision_pairs": (res.static_collisions + res.swept_collisions)[:20],
        "swept_door_collision_free": not res.swept_collisions,
        "swept_collisions": res.swept_collisions[:20],
        "machine_conflicts": res.machine_conflicts,
        "seating_issues": res.unseated,
        "mounting_issues": res.unmounted,
        "fixing_issues": res.unfixed + res.unsupported,
    })})
