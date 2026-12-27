"""Generate real parametric CadQuery CAD models (.step, .stl, 2D CNC .dxf) and
WebGL binary meshes (.bin) for every self-machined (CNC) and 3D-printed (PETG/TPU)
part in Workbench Enclosure V4.

Run with v3's CadQuery/OCP environment:
    cd /home/a/projects/workbench-v4/v3 && uv run python ../v4/scripts/generate_custom_parts.py
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import cadquery as cq
import ezdxf

ROOT = Path(__file__).resolve().parents[2]
CUSTOM_DIR = ROOT / "v4" / "assets" / "custom"
CNC_DIR = CUSTOM_DIR / "cnc"
PRINTED_DIR = CUSTOM_DIR / "printed"
MESH_DIR = ROOT / "v4" / "frontend" / "public" / "meshes"
MANIFEST_PATH = MESH_DIR / "manifest.json"


def _write_bin(
    out_bin: Path,
    solid: cq.Shape,
    tol: float = 0.5,
    ang: float = 0.35,
) -> tuple[list[float], int, int, int]:
    verts_raw, tris = solid.tessellate(tol, ang)
    verts_eng = [(float(v.x), float(v.y), float(v.z)) for v in verts_raw]
    xs = [v[0] for v in verts_eng]
    ys = [v[1] for v in verts_eng]
    zs = [v[2] for v in verts_eng]
    cx = (min(xs) + max(xs)) / 2.0
    cy = (min(ys) + max(ys)) / 2.0
    cz = (min(zs) + max(zs)) / 2.0
    sx = max(xs) - min(xs)
    sy = max(ys) - min(ys)
    sz = max(zs) - min(zs)

    pos_floats: list[float] = []
    for vx, vy, vz in verts_eng:
        pos_floats.append((vx - cx) / 1000.0)
        pos_floats.append((vz - cz) / 1000.0)
        pos_floats.append(-(vy - cy) / 1000.0)

    idx_ints: list[int] = []
    for a, b, c in tris:
        idx_ints.extend((int(a), int(b), int(c)))

    with out_bin.open("wb") as f:
        f.write(struct.pack("<II", len(verts_eng), len(idx_ints)))
        f.write(struct.pack(f"<{len(pos_floats)}f", *pos_floats))
        f.write(struct.pack(f"<{len(idx_ints)}I", *idx_ints))

    return (
        [round(sx, 2), round(sy, 2), round(sz, 2)],
        len(verts_eng),
        len(tris),
        out_bin.stat().st_size,
    )


# ---------------------------------------------------------------------------
# 1. CNC-machined parts
# ---------------------------------------------------------------------------


def build_boom_adapter_plate() -> cq.Workplane:
    """160x160x5 mm 6061-T6 aluminium swivel adapter plate.
    - 4x M6 countersunk holes at (+-45, +-15) mm -> twin parallel T-slots of 60x60 roof beam
    - 4x M6 through-holes at (+-60, +-60) mm -> Hafele/Gedotec 155x155 mm turntable swivel
    - Central D38 mm lightening / alignment bore
    """
    wp = (
        cq.Workplane("XY")
        .box(160.0, 160.0, 5.0)
        .edges("|Z")
        .fillet(8.0)
        .faces(">Z")
        .workplane()
        .hole(38.0)
        .pushPoints([(-45.0, -15.0), (45.0, -15.0), (-45.0, 15.0), (45.0, 15.0)])
        .cskHole(6.6, 12.6, 90.0)
        .faces(">Z")
        .workplane()
        .pushPoints([(-60.0, -60.0), (60.0, -60.0), (-60.0, 60.0), (60.0, 60.0)])
        .hole(6.5)
    )
    return wp


def export_boom_adapter_dxf(path: Path) -> None:
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    msp = doc.modelspace()
    doc.layers.add("OUTLINE", color=1)
    doc.layers.add("DRILL_M6_CSK_BEAM", color=5)
    doc.layers.add("DRILL_M6_SWIVEL", color=3)
    doc.layers.add("LABELS", color=7)

    # Rounded outer contour 160x160 R8 centered at (80, 80)
    r = 8.0
    pts = [
        (r, 0),
        (160 - r, 0),
        (160, r),
        (160, 160 - r),
        (160 - r, 160),
        (r, 160),
        (0, 160 - r),
        (0, r),
        (r, 0),
    ]
    msp.add_lwpolyline(pts, dxfattribs={"layer": "OUTLINE"})
    msp.add_circle((80.0, 80.0), 19.0, dxfattribs={"layer": "OUTLINE"})
    for dx, dy in [(-45.0, -15.0), (45.0, -15.0), (-45.0, 15.0), (45.0, 15.0)]:
        msp.add_circle((80.0 + dx, 80.0 + dy), 3.3, dxfattribs={"layer": "DRILL_M6_CSK_BEAM"})
        msp.add_circle((80.0 + dx, 80.0 + dy), 6.3, dxfattribs={"layer": "DRILL_M6_CSK_BEAM"})
    for dx, dy in [(-60.0, -60.0), (60.0, -60.0), (-60.0, 60.0), (60.0, 60.0)]:
        msp.add_circle((80.0 + dx, 80.0 + dy), 3.25, dxfattribs={"layer": "DRILL_M6_SWIVEL"})
    msp.add_text(
        "BOOM ADAPTER 160x160x5mm ALU 6061-T6 | 4x M6 CSK (90x30) + 4x M6 (120x120)",
        dxfattribs={"layer": "LABELS", "height": 4.0, "insert": (4.0, -10.0)},
    )
    doc.saveas(str(path))


def build_intake_maze_box() -> cq.Workplane:
    """CNC-cut 3-turn birch plywood acoustic intake labyrinth (68 x 270 x 260 mm).
    Engineering axes:
      X: 68 mm depth (back mounting flange at X=-34 -> front cover at X=+34)
      Y: 270 mm width
      Z: 260 mm height (upper 240x80 wall aperture on -X face; open bottom intake slot on -Z face)
    Built from 9 mm back plate + 50 mm baffled labyrinth cavity + 9 mm front cover.
    """
    depth, width, height = 68.0, 270.0, 260.0
    wall_t = 9.0
    # Outer solid shell
    shell = cq.Workplane("YZ").box(width, height, depth)
    # Hollow interior cavity leaving 9 mm walls all around EXCEPT open bottom air intake slot (240x44 mm)
    cavity = (
        cq.Workplane("YZ")
        .transformed(offset=(0.0, -8.0, 0.0))
        .box(width - 2.0 * wall_t, height - wall_t, depth - 2.0 * wall_t)
    )
    box = shell.cut(cavity)
    # Cut upper 240x80 mm outlet aperture through back mounting plate (-X face, at Z=+65 mm)
    outlet_cut = (
        cq.Workplane("YZ")
        .transformed(offset=(0.0, 65.0, -depth / 2.0))
        .box(240.0, 80.0, 24.0)
    )
    box = box.cut(outlet_cut)
    # Add two staggered internal acoustic baffle shelves (force 3-turn S-path for noise attenuation)
    baffle1 = (
        cq.Workplane("YZ")
        .transformed(offset=(-26.0, 12.0, 0.0))
        .box(width - 70.0, 9.0, depth - 2.0 * wall_t)
    )
    baffle2 = (
        cq.Workplane("YZ")
        .transformed(offset=(26.0, -56.0, 0.0))
        .box(width - 70.0, 9.0, depth - 2.0 * wall_t)
    )
    box = box.union(baffle1).union(baffle2)
    # 6x M5 perimeter mounting holes through back flange (Y=+-123, Z=-105/0/+105)
    bolt_pts = [
        (-123.0, -105.0),
        (123.0, -105.0),
        (-123.0, 0.0),
        (123.0, 0.0),
        (-123.0, 105.0),
        (123.0, 105.0),
    ]
    box = (
        box.faces(">X")
        .workplane()
        .pushPoints(bolt_pts)
        .hole(5.5, depth=depth)
    )
    return box


def export_intake_maze_dxf(path: Path) -> None:
    """Flat 1:1 mm CNC nesting of all 9 mm / 12 mm birch plywood layers for the 3-turn maze."""
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    msp = doc.modelspace()
    doc.layers.add("CUT_OUTLINE", color=1)
    doc.layers.add("CUT_POCKET", color=5)
    doc.layers.add("DRILL_M5", color=3)
    doc.layers.add("LABELS", color=7)

    def rect(x0: float, y0: float, w: float, h: float, layer: str = "CUT_OUTLINE") -> None:
        msp.add_lwpolyline(
            [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h), (x0, y0)],
            dxfattribs={"layer": layer},
        )

    w, h = 270.0, 260.0
    gap = 30.0
    bolt_offsets = [(12.0, 25.0), (w - 12.0, 25.0), (12.0, 130.0), (w - 12.0, 130.0), (12.0, 235.0), (w - 12.0, 235.0)]

    # Sheet 1: Back mounting plate (9 mm ply) with 240x80 upper aperture
    rect(0, 0, w, h)
    rect(15.0, 155.0, 240.0, 80.0, "CUT_POCKET")
    for bx, by in bolt_offsets:
        msp.add_circle((bx, by), 2.75, dxfattribs={"layer": "DRILL_M5"})
    msp.add_text("1. BACK PLATE (9mm ply, qty 1)", dxfattribs={"layer": "LABELS", "height": 8.0, "insert": (5, -14)})

    # Sheet 2: Front cover plate (9 mm ply)
    x1 = w + gap
    rect(x1, 0, w, h)
    for bx, by in bolt_offsets:
        msp.add_circle((x1 + bx, by), 2.75, dxfattribs={"layer": "DRILL_M5"})
    msp.add_text("2. FRONT COVER (9mm ply, qty 1)", dxfattribs={"layer": "LABELS", "height": 8.0, "insert": (x1 + 5, -14)})

    # Sheet 3: Core labyrinth spacer frame (cut 4x from 12 mm ply = 48 mm stack, glue + line with 15 mm foam)
    x2 = 2.0 * (w + gap)
    rect(x2, 0, w, h)
    # Open-bottom U-frame inner cutout + 2 staggered baffle ribs left standing
    rect(x2 + 9.0, 0.0, w - 18.0, h - 9.0, "CUT_POCKET")
    # Show the two internal baffle strips separately right beside
    x3 = 3.0 * (w + gap)
    for idx in range(2):
        by = idx * 70.0
        rect(x3, by, 200.0, 50.0)
        msp.add_text(
            f"BAFFLE {idx+1} (9mm ply, 200x50)",
            dxfattribs={"layer": "LABELS", "height": 7.0, "insert": (x3 + 4, by + 20)},
        )
    msp.add_text(
        "3. LABYRINTH CORE FRAME (12mm ply x4 stacked = 48mm)",
        dxfattribs={"layer": "LABELS", "height": 8.0, "insert": (x2 + 5, -14)},
    )
    doc.saveas(str(path))


def build_mdf_spreader_plate() -> cq.Workplane:
    """Optional CNC 60x30x4 mm steel/aluminium underside load-spreader plate for 20 mm MDF tabletop."""
    return (
        cq.Workplane("XY")
        .box(60.0, 30.0, 4.0)
        .edges("|Z")
        .fillet(4.0)
        .faces(">Z")
        .workplane()
        .hole(6.6)
    )


def export_mdf_spreader_dxf(path: Path) -> None:
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    msp = doc.modelspace()
    doc.layers.add("OUTLINE", color=1)
    doc.layers.add("DRILL_M6", color=3)
    doc.layers.add("LABELS", color=7)
    for i in range(8):
        ox = (i % 4) * 72.0
        oy = (i // 4) * 42.0
        msp.add_lwpolyline(
            [(ox, oy), (ox + 60, oy), (ox + 60, oy + 30), (ox, oy + 30), (ox, oy)],
            dxfattribs={"layer": "OUTLINE"},
        )
        msp.add_circle((ox + 30.0, oy + 15.0), 3.3, dxfattribs={"layer": "DRILL_M6"})
    msp.add_text(
        "8x MDF UNDERSIDE SPREADER PLATES 60x30x4mm (M6 thru-bolt for 20mm MDF)",
        dxfattribs={"layer": "LABELS", "height": 4.5, "insert": (0, -10)},
    )
    doc.saveas(str(path))


# ---------------------------------------------------------------------------
# 2. 3D-printed parts (PETG & TPU 95A)
# ---------------------------------------------------------------------------


def build_boom_elbow_clevis() -> cq.Workplane:
    """42x42x30 mm PETG/aluminium dual SKF 608-2RS bearing elbow housing for 20x20x2 mm boom tube."""
    body = cq.Workplane("XY").box(42.0, 42.0, 30.0).edges("|Z").fillet(5.0)
    # Central M8 shaft bore
    body = body.faces(">Z").workplane().hole(11.0)
    # Top & bottom SKF 608-2RS press-fit pockets (D22.15 x 7.5 mm deep)
    body = body.faces(">Z").workplane().hole(22.15, depth=7.5)
    body = body.faces("<Z").workplane().hole(22.15, depth=7.5)
    # Horizontal 20.2x20.2 mm square tube socket on +X face (16 mm deep)
    socket = (
        cq.Workplane("YZ")
        .transformed(offset=(0.0, 0.0, 21.0))
        .box(20.2, 20.2, 18.0)
    )
    body = body.cut(socket)
    # Cross-clamp M5 bolt hole through +X socket
    body = body.faces(">Y").workplane().center(13.0, 0.0).hole(5.3)
    return body


def build_intake_tpu_gasket() -> cq.Workplane:
    """4 x 270 x 110 mm TPU 95A flange gasket (240x80 aperture, 6x M5 holes, 0.8 mm seal bead)."""
    base = cq.Workplane("YZ").box(270.0, 110.0, 3.2).edges("|X").fillet(5.0)
    # Raised 0.8 mm compression lip around opening
    lip_outer = cq.Workplane("YZ").transformed(offset=(0.0, 0.0, 2.0)).box(252.0, 92.0, 0.8)
    gasket = base.union(lip_outer)
    # Cut 240x80 central aperture
    cutout = cq.Workplane("YZ").box(240.0, 80.0, 12.0)
    gasket = gasket.cut(cutout)
    # 6x M5 mounting holes
    gasket = (
        gasket.faces(">X")
        .workplane()
        .pushPoints([(-123.0, -44.0), (0.0, -44.0), (123.0, -44.0), (-123.0, 44.0), (0.0, 44.0), (123.0, 44.0)])
        .hole(5.5)
    )
    return gasket


def build_intake_g4_cassette() -> cq.Workplane:
    """22 x 264 x 104 mm PETG inside-serviceable slide-in G4 filter cassette."""
    outer = cq.Workplane("YZ").box(264.0, 104.0, 22.0).edges("|X").fillet(3.0)
    # Hollow filter pocket (leaves 12 mm perimeter rim & 3 mm back retaining bars)
    pocket = cq.Workplane("YZ").transformed(offset=(0.0, 0.0, 2.0)).box(242.0, 82.0, 20.0)
    cassette = outer.cut(pocket)
    # Cut airflow windows through back wall leaving 3 crisp retaining ribs
    for yc in (-76.0, 0.0, 76.0):
        win = cq.Workplane("YZ").transformed(offset=(yc, 0.0, -10.0)).box(64.0, 74.0, 12.0)
        cassette = cassette.cut(win)
    # Slide-out finger pull tab on top (+Z) edge
    tab = cq.Workplane("YZ").transformed(offset=(0.0, 50.0, -5.0)).box(48.0, 6.0, 12.0)
    cassette = cassette.union(tab)
    return cassette


def build_exhaust_tpu_gasket() -> cq.Workplane:
    """D84 x 4 mm TPU 95A roof bulkhead gasket (D64 bore + 4x M5 holes on D74 BCD)."""
    base = cq.Workplane("XY").circle(42.0).extrude(3.2)
    lip = cq.Workplane("XY").workplane(offset=3.2).circle(36.0).extrude(0.8)
    g = base.union(lip).faces(">Z").workplane().hole(64.0)
    pts = [(37.0 * math.cos(math.radians(a)), 37.0 * math.sin(math.radians(a))) for a in (45, 135, 225, 315)]
    g = g.faces(">Z").workplane().pushPoints(pts).hole(5.5)
    return g


def build_exhaust_bulkhead() -> cq.Workplane:
    """PETG 40 mm roof exhaust bulkhead flange (D84 flange, D63.5 through-roof collar, D40 hose spigot)."""
    flange = cq.Workplane("XY").circle(42.0).extrude(6.0)
    collar = cq.Workplane("XY").workplane(offset=6.0).circle(31.75).extrude(20.0)
    spigot = cq.Workplane("XY").workplane(offset=26.0).circle(22.0).extrude(20.0)
    part = flange.union(collar).union(spigot)
    # Smooth D38 mm internal bore
    part = part.faces(">Z").workplane().hole(38.0)
    pts = [(37.0 * math.cos(math.radians(a)), 37.0 * math.sin(math.radians(a))) for a in (45, 135, 225, 315)]
    part = part.faces("<Z").workplane().pushPoints(pts).hole(5.5, depth=10.0)
    return part


def build_exhaust_90_elbow() -> cq.Workplane:
    """PETG 90-degree swept exterior exhaust elbow (vertical -Z inlet -> horizontal -X Nilfisk outlet)."""
    r_bend = 42.0
    # Path in XZ plane: vertical up from (0,0) -> (0,12), 90-deg arc turning toward -X -> (-42, 54), straight out to (-90, 54)
    path = (
        cq.Workplane("XZ")
        .moveTo(0.0, 0.0)
        .lineTo(0.0, 12.0)
        .radiusArc((-r_bend, 12.0 + r_bend), -r_bend)
        .lineTo(-r_bend - 48.0, 12.0 + r_bend)
    )
    outer = cq.Workplane("XY").circle(24.0).sweep(path)
    inner = cq.Workplane("XY").circle(19.0).sweep(path)
    elbow = outer.cut(inner)
    # Add locking collar at bottom inlet
    collar = cq.Workplane("XY").circle(27.0).extrude(10.0).cut(cq.Workplane("XY").circle(19.0).extrude(12.0))
    return elbow.union(collar)


def build_cable_grommet_tpu() -> cq.Workplane:
    """D64 x 14 mm TPU 95A split cable pass-through grommet for D50 mm rear wall hole (axis along Y)."""
    flange = cq.Workplane("XZ").circle(32.0).extrude(4.0)
    barrel = cq.Workplane("XZ").workplane(offset=4.0).circle(24.75).extrude(10.0)
    grom = flange.union(barrel)
    # D28 mm inner cable bore
    grom = grom.faces(">Y").workplane().hole(28.0)
    # Split radial slit so cables drop in without unplugging connectors
    slit = cq.Workplane("XZ").transformed(offset=(0.0, -18.0, 7.0)).box(3.0, 36.0, 20.0)
    grom = grom.cut(slit)
    return grom


def build_estop_cradle() -> cq.Workplane:
    """128 x 48 x 154 mm PETG Shapeoko 5 Pro E-STOP pendant wall/frame cradle."""
    back = cq.Workplane("XZ").box(128.0, 154.0, 6.0).edges("|Y").fillet(6.0)
    # U-shaped retaining pocket projecting along +Y
    pocket_outer = (
        cq.Workplane("XZ")
        .transformed(offset=(0.0, -14.0, 24.0))
        .box(106.0, 118.0, 42.0)
        .edges("|Y")
        .fillet(5.0)
    )
    pocket_inner = (
        cq.Workplane("XZ")
        .transformed(offset=(0.0, 4.0, 26.0))
        .box(92.0, 116.0, 36.0)
    )
    front_slot = (
        cq.Workplane("XZ")
        .transformed(offset=(0.0, -14.0, 45.0))
        .box(56.0, 120.0, 16.0)
    )
    cradle = back.union(pocket_outer).cut(pocket_inner).cut(front_slot)
    # 4x M5 mounting holes in backplate ears
    cradle = (
        cradle.faces("<Y")
        .workplane()
        .pushPoints([(-56.0, -64.0), (56.0, -64.0), (-56.0, 64.0), (56.0, 64.0)])
        .hole(5.5, depth=12.0)
    )
    return cradle


def build_turnbutton_boss() -> cq.Workplane:
    """6.4 x 13 x 18 mm PETG T-slot alignment standoff boss for GN 115 turn-button clamp."""
    body = cq.Workplane("YZ").box(13.0, 18.0, 4.4).edges("|X").fillet(1.5)
    # 7.8 mm wide anti-rotation T-slot key rib projecting 2.0 mm into slot-8 track
    key = cq.Workplane("YZ").transformed(offset=(0.0, 0.0, 3.2)).box(7.8, 16.0, 2.0)
    boss = body.union(key)
    boss = boss.faces(">X").workplane().hole(5.3)
    return boss


def main() -> None:
    CNC_DIR.mkdir(parents=True, exist_ok=True)
    PRINTED_DIR.mkdir(parents=True, exist_ok=True)
    MESH_DIR.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, dict[str, object]] = (
        json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    )

    # (mesh_id, kind, builder, out_dir, file_stem, export_stl, dxf_fn, tol, ang)
    specs = [
        ("BOOM_ADAPTER_PLATE", "cnc", build_boom_adapter_plate, CNC_DIR, "boom_adapter_plate_160x160x5", False, export_boom_adapter_dxf, 0.4, 0.3),
        ("INTAKE_MAZE_BOX", "cnc", build_intake_maze_box, CNC_DIR, "intake_acoustic_maze_270x260x68", False, export_intake_maze_dxf, 0.6, 0.35),
        ("MDF_SPREADER_PLATE", "cnc", build_mdf_spreader_plate, CNC_DIR, "mdf_spreader_plate_60x30x4", False, export_mdf_spreader_dxf, 0.4, 0.3),
        ("BOOM_ELBOW_CLEVIS", "printed", build_boom_elbow_clevis, PRINTED_DIR, "boom_elbow_clevis_608", True, None, 0.4, 0.3),
        ("INTAKE_TPU_GASKET", "printed", build_intake_tpu_gasket, PRINTED_DIR, "intake_tpu_gasket_270x110x4", True, None, 0.5, 0.35),
        ("INTAKE_G4_CASSETTE", "printed", build_intake_g4_cassette, PRINTED_DIR, "intake_g4_filter_cassette", True, None, 0.5, 0.35),
        ("EXHAUST_TPU_GASKET", "printed", build_exhaust_tpu_gasket, PRINTED_DIR, "exhaust_roof_tpu_gasket_84x4", True, None, 0.4, 0.3),
        ("EXHAUST_BULKHEAD", "printed", build_exhaust_bulkhead, PRINTED_DIR, "exhaust_roof_bulkhead_40mm", True, None, 0.4, 0.3),
        ("EXHAUST_ELBOW_90", "printed", build_exhaust_90_elbow, PRINTED_DIR, "exhaust_90deg_elbow_nilfisk", True, None, 0.6, 0.35),
        ("CABLE_GROMMET_TPU", "printed", build_cable_grommet_tpu, PRINTED_DIR, "cable_grommet_split_50mm", True, None, 0.4, 0.3),
        ("ESTOP_CRADLE", "printed", build_estop_cradle, PRINTED_DIR, "estop_pendant_cradle", True, None, 0.6, 0.35),
        ("TURNBUTTON_BOSS", "printed", build_turnbutton_boss, PRINTED_DIR, "turnbutton_standoff_boss", True, None, 0.3, 0.25),
    ]

    for mesh_id, kind, builder, out_dir, stem, do_stl, dxf_fn, tol, ang in specs:
        wp = builder()
        step_path = out_dir / f"{stem}.step"
        cq.exporters.export(wp, str(step_path), exportType="STEP")
        extras = [step_path.name]
        if do_stl:
            stl_path = out_dir / f"{stem}.stl"
            cq.exporters.export(wp, str(stl_path), exportType="STL", tolerance=0.05, angularTolerance=0.1)
            extras.append(stl_path.name)
        if dxf_fn is not None:
            dxf_path = out_dir / f"{stem}.dxf"
            dxf_fn(dxf_path)
            extras.append(dxf_path.name)

        out_bin = MESH_DIR / f"{mesh_id}.bin"
        size_mm, nverts, ntris, nbytes = _write_bin(out_bin, wp.val(), tol=tol, ang=ang)
        rel_step = str(step_path.relative_to(ROOT))
        manifest[mesh_id] = {
            "file": f"{mesh_id}.bin",
            "source_step": rel_step,
            "kind": kind,
            "size_mm": size_mm,
            "vertices": nverts,
            "triangles": ntris,
            "bytes": nbytes,
        }
        print(
            f"{mesh_id:20s} [{kind:7s}]: ({size_mm[0]:6.1f}x{size_mm[1]:5.1f}x{size_mm[2]:5.1f})mm "
            f"tris={ntris:5d} bin={nbytes/1024:5.1f} KB -> {', '.join(extras)}"
        )

    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nUpdated {MANIFEST_PATH} ({len(manifest)} total meshes)")


if __name__ == "__main__":
    main()
