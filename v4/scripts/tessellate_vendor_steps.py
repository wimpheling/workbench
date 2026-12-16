"""Tessellate official vendor STEP files via OpenCascade (CadQuery) into compact
binary Float32 meshes for direct 1:1 WebGL rendering inside the V4 3D preview.

Run with v3's CadQuery/OCP environment:
    cd /home/a/projects/workbench-v4/v3 && uv run python ../v4/scripts/tessellate_vendor_steps.py
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import cadquery as cq

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "v4" / "frontend" / "public" / "meshes"

# Each entry: (mesh_id, step_path, pre_rotate_xyz_deg, tess_tol_mm, ang_tol_rad)
# Pre-rotations normalize vendor STEP axes into V4 engineering coords (X right, Y rear, Z up):
#   - CBR3030: width along X, 90-deg heel at (-Y, -Z), legs extending +Y and +Z
#   - CJP3030L: flat L-plate in XY plane, heel at (-X, -Y), legs extending +X and +Y
#   - CFG3030 / GN237: hinge leaves span X, thickness along Y, hinge pin vertical along Z
#   - GN851: clamp length along X, width along Y, height along Z
#   - GN115: latch body along X/Y, shaft axis along Z
#   - ISO608: bearing bore axis vertical along Z
PARTS = [
    ("CBR3030", ROOT / "v3/backend/enclosure/assets/CBR3030.step", (-90.0, 0.0, 0.0), 0.5, 0.35),
    ("CJP3030L", ROOT / "v4/assets/step/CJP3030L.stp", (0.0, 0.0, 180.0), 0.5, 0.35),
    ("CFG3030", ROOT / "v3/backend/enclosure/assets/CFG3030.stp", (0.0, 0.0, 0.0), 0.9, 0.5),
    ("GN237", ROOT / "v4/assets/step/237-ZD-30-30-A-SW.step", (0.0, 0.0, 0.0), 0.7, 0.45),
    ("GN851", ROOT / "v4/assets/step/GN_851-160-T2.stp", (0.0, 0.0, 0.0), 1.4, 0.55),
    ("GN115", ROOT / "v4/assets/step/GN_115-SK-22.stp", (0.0, 0.0, 0.0), 1.0, 0.5),
    ("GN753", ROOT / "v3/backend/enclosure/assets/GN_753.1-22-B5-ZL-1.stp", (0.0, 0.0, 0.0), 0.5, 0.35),
    ("GN4470", ROOT / "v3/backend/enclosure/assets/GN_4470-50-C2-L3-SR.step", (0.0, 0.0, 0.0), 0.8, 0.45),
    ("ISO608", ROOT / "v4/assets/step/ISO_608_Ball_Bearing.step", (0.0, 0.0, 0.0), 0.5, 0.35),
]

# Split 2-leaf hinges so one leaf stays bolted to the frame while the other articulates cleanly around X=0 (the hinge pin!)
# (prefix, step_path, neg_solid_indices, pos_solid_indices, tol, ang)
SPLIT_HINGES = [
    ("GN237", ROOT / "v4/assets/step/237-ZD-30-30-A-SW.step", [1], [0], 0.7, 0.45),
    ("CFG3030", ROOT / "v3/backend/enclosure/assets/CFG3030.stp", [2, 1], [0], 0.9, 0.5),
]


# Extrusion profiles: normalized to unit length (1.0 m along X), narrow width along Y, tall height along Z.
# (mesh_id, step_path, pre_rot_deg, cross_scale_yz, duplicate_shift_z_mm, tol, ang)
EXTRUSIONS = [
    ("AST03003004", ROOT / "v3/backend/enclosure/assets/AST03003004.step", (90.0, 90.0, 0.0), 1.0, 0.0, 0.5, 0.35),
    ("AST03006006", ROOT / "v3/backend/enclosure/assets/AST03006006.step", (90.0, 90.0, 0.0), 1.0, 0.0, 0.5, 0.35),
    ("AST06006008", ROOT / "v3/backend/enclosure/assets/AST03006006.step", (90.0, 90.0, 0.0), 1.0, 30.0, 0.6, 0.4),
    ("AST04004004", ROOT / "v3/backend/enclosure/assets/AST03003004.step", (90.0, 90.0, 0.0), 40.0 / 30.0, 0.0, 0.5, 0.35),
]


def _rot_xyz(pt: tuple[float, float, float], deg: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = pt
    rx, ry, rz = (math.radians(a) for a in deg)
    if rx:
        c, s = math.cos(rx), math.sin(rx)
        y, z = c * y - s * z, s * y + c * z
    if ry:
        c, s = math.cos(ry), math.sin(ry)
        x, z = c * x + s * z, -s * x + c * z
    if rz:
        c, s = math.cos(rz), math.sin(rz)
        x, y = c * x - s * y, s * x + c * y
    return (x, y, z)


def _write_mesh(
    out_bin: Path,
    verts_eng: list[tuple[float, float, float]],
    tris: list[tuple[int, int, int]],
    unit_x: bool = False,
    center_override: tuple[float, float, float] | None = None,
) -> tuple[list[float], int]:
    xs = [v[0] for v in verts_eng]
    ys = [v[1] for v in verts_eng]
    zs = [v[2] for v in verts_eng]
    cx = center_override[0] if center_override is not None else (min(xs) + max(xs)) / 2.0
    cy = center_override[1] if center_override is not None else (min(ys) + max(ys)) / 2.0
    cz = center_override[2] if center_override is not None else (min(zs) + max(zs)) / 2.0
    sx = max(xs) - min(xs)
    sy = max(ys) - min(ys)
    sz = max(zs) - min(zs)

    pos_floats: list[float] = []
    for vx, vy, vz in verts_eng:
        x_m = ((vx - cx) / sx) if (unit_x and sx > 1e-6) else ((vx - cx) / 1000.0)
        pos_floats.append(x_m)
        pos_floats.append((vz - cz) / 1000.0)
        pos_floats.append(-(vy - cy) / 1000.0)

    idx_ints: list[int] = []
    for a, b, c in tris:
        idx_ints.extend((int(a), int(b), int(c)))

    with out_bin.open("wb") as f:
        f.write(struct.pack("<II", len(verts_eng), len(idx_ints)))
        f.write(struct.pack(f"<{len(pos_floats)}f", *pos_floats))
        f.write(struct.pack(f"<{len(idx_ints)}I", *idx_ints))

    return [round(1000.0 if unit_x else sx, 2), round(sy, 2), round(sz, 2)], out_bin.stat().st_size


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict[str, object]] = {}

    for mesh_id, step_path, pre_rot, tol, ang in PARTS:
        sh = cq.importers.importStep(str(step_path))
        verts_raw, tris = sh.val().tessellate(tol, ang)
        verts_eng = [_rot_xyz((float(v.x), float(v.y), float(v.z)), pre_rot) for v in verts_raw]
        out_bin = OUT_DIR / f"{mesh_id}.bin"
        size_mm, nbytes = _write_mesh(out_bin, verts_eng, tris, unit_x=False)
        rel_src = str(step_path.relative_to(ROOT))
        manifest[mesh_id] = {
            "file": f"{mesh_id}.bin",
            "source_step": rel_src,
            "kind": "hardware",
            "size_mm": size_mm,
            "vertices": len(verts_eng),
            "triangles": len(tris),
            "bytes": nbytes,
        }
        print(
            f"{mesh_id:12s}: size=({size_mm[0]:6.1f}×{size_mm[1]:5.1f}×{size_mm[2]:5.1f})mm  "
            f"tris={len(tris):5d}  bin={nbytes/1024:5.1f} KB  ({rel_src})"
        )

    for mesh_id, step_path, pre_rot, cross_scale, dup_z, tol, ang in EXTRUSIONS:
        sh = cq.importers.importStep(str(step_path))
        solid = sh.val()
        if dup_z > 0.0:
            # Build exact 8-slot 60x60 profile by uniting two parallel 30x60 slot-8 profiles
            s1 = solid.translate(cq.Vector(0, 0, -dup_z / 2.0))
            s2 = solid.translate(cq.Vector(0, 0, dup_z / 2.0))
            solid = s1.fuse(s2)
        verts_raw, tris = solid.tessellate(tol, ang)
        verts_eng = []
        for v in verts_raw:
            rx, ry, rz = _rot_xyz((float(v.x), float(v.y), float(v.z)), pre_rot)
            verts_eng.append((rx, ry * cross_scale, rz * cross_scale))
        out_bin = OUT_DIR / f"{mesh_id}.bin"
        size_mm, nbytes = _write_mesh(out_bin, verts_eng, tris, unit_x=True)
        rel_src = str(step_path.relative_to(ROOT))
        manifest[mesh_id] = {
            "file": f"{mesh_id}.bin",
            "source_step": rel_src,
            "kind": "extrusion",
            "size_mm": size_mm,
            "vertices": len(verts_eng),
            "triangles": len(tris),
            "bytes": nbytes,
        }
        print(
            f"{mesh_id:12s}: size=({size_mm[0]:6.1f}×{size_mm[1]:5.1f}×{size_mm[2]:5.1f})mm  "
            f"tris={len(tris):5d}  bin={nbytes/1024:5.1f} KB  ({rel_src})"
        )

    for prefix, step_path, neg_idxs, pos_idxs, tol, ang in SPLIT_HINGES:
        sh = cq.importers.importStep(str(step_path))
        bb = sh.val().BoundingBox()
        # Pin axis is X=0; share assembly (0, cy, cz) origin across both leaves!
        shared_origin = (0.0, (bb.ymin + bb.ymax) / 2.0, (bb.zmin + bb.zmax) / 2.0)
        solids = sh.solids().vals()
        rel_src = str(step_path.relative_to(ROOT))
        for suffix, idxs in (("NEG", neg_idxs), ("POS", pos_idxs)):
            mesh_id = f"{prefix}_{suffix}"
            verts_all: list[tuple[float, float, float]] = []
            tris_all: list[tuple[int, int, int]] = []
            for s_idx in idxs:
                v_raw, t_raw = solids[s_idx].tessellate(tol, ang)
                off = len(verts_all)
                verts_all.extend((float(v.x), float(v.y), float(v.z)) for v in v_raw)
                tris_all.extend((int(a) + off, int(b) + off, int(c) + off) for a, b, c in t_raw)
            out_bin = OUT_DIR / f"{mesh_id}.bin"
            size_mm, nbytes = _write_mesh(out_bin, verts_all, tris_all, unit_x=False, center_override=shared_origin)
            manifest[mesh_id] = {
                "file": f"{mesh_id}.bin",
                "source_step": rel_src,
                "kind": "hinge-leaf",
                "size_mm": size_mm,
                "vertices": len(verts_all),
                "triangles": len(tris_all),
                "bytes": nbytes,
            }
            print(
                f"{mesh_id:12s}: size=({size_mm[0]:6.1f}×{size_mm[1]:5.1f}×{size_mm[2]:5.1f})mm  "
                f"tris={len(tris_all):5d}  bin={nbytes/1024:5.1f} KB  ({rel_src})"
            )

    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    total_kb = sum(int(m["bytes"]) for m in manifest.values()) / 1024.0  # type: ignore[arg-type]
    print(f"Wrote {len(manifest)} vendor STEP meshes ({total_kb:.1f} KB total) to {OUT_DIR}")


if __name__ == "__main__":
    main()
