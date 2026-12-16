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
    ("ISO608", ROOT / "v4/assets/step/ISO_608_Ball_Bearing.step", (0.0, 0.0, 0.0), 0.5, 0.35),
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


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict[str, object]] = {}

    for mesh_id, step_path, pre_rot, tol, ang in PARTS:
        sh = cq.importers.importStep(str(step_path))
        verts_raw, tris = sh.val().tessellate(tol, ang)
        verts_eng = [_rot_xyz((float(v.x), float(v.y), float(v.z)), pre_rot) for v in verts_raw]

        xs = [v[0] for v in verts_eng]
        ys = [v[1] for v in verts_eng]
        zs = [v[2] for v in verts_eng]
        cx = (min(xs) + max(xs)) / 2.0
        cy = (min(ys) + max(ys)) / 2.0
        cz = (min(zs) + max(zs)) / 2.0
        sx = max(xs) - min(xs)
        sy = max(ys) - min(ys)
        sz = max(zs) - min(zs)

        # Center at (0,0,0) and store in Three.js metres: (x_eng/1000, z_eng/1000, -y_eng/1000)
        pos_floats: list[float] = []
        for vx, vy, vz in verts_eng:
            pos_floats.append((vx - cx) / 1000.0)
            pos_floats.append((vz - cz) / 1000.0)
            pos_floats.append(-(vy - cy) / 1000.0)

        idx_ints: list[int] = []
        for a, b, c in tris:
            idx_ints.extend((int(a), int(b), int(c)))

        # Binary format: uint32 n_verts, uint32 n_indices, float32[n_verts*3] positions, uint32[n_indices] indices
        out_bin = OUT_DIR / f"{mesh_id}.bin"
        with out_bin.open("wb") as f:
            f.write(struct.pack("<II", len(verts_eng), len(idx_ints)))
            f.write(struct.pack(f"<{len(pos_floats)}f", *pos_floats))
            f.write(struct.pack(f"<{len(idx_ints)}I", *idx_ints))

        rel_src = str(step_path.relative_to(ROOT))
        manifest[mesh_id] = {
            "file": f"{mesh_id}.bin",
            "source_step": rel_src,
            "size_mm": [round(sx, 2), round(sy, 2), round(sz, 2)],
            "vertices": len(verts_eng),
            "triangles": len(tris),
            "bytes": out_bin.stat().st_size,
        }
        print(
            f"{mesh_id:10s}: size=({sx:5.1f}×{sy:5.1f}×{sz:5.1f})mm  "
            f"tris={len(tris):5d}  bin={out_bin.stat().st_size/1024:5.1f} KB  ({rel_src})"
        )

    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    total_kb = sum(int(m["bytes"]) for m in manifest.values()) / 1024.0  # type: ignore[arg-type]
    print(f"Wrote {len(manifest)} vendor STEP meshes ({total_kb:.1f} KB total) to {OUT_DIR}")


if __name__ == "__main__":
    main()
