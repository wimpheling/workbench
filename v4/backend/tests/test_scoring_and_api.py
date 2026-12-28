"""Scoring, ablations, A/B comparison, exports (CSV/DXF/STEP/ZIP), and FastAPI tests."""

from __future__ import annotations

import io
import zipfile

import ezdxf
from enclosure_v4.exports import (
    export_assembly_step,
    export_bom_csv,
    export_cutlist_csv,
    export_fabrication_guide_md,
    export_panels_dxf,
    export_quotation_pack_zip,
)
from enclosure_v4.scoring import compare_variants, compute_ablation_impacts, evaluate_variant
from enclosure_v4.service import app
from enclosure_v4.variants import get_preset_by_id, get_preset_variants
from fastapi.testclient import TestClient


def test_ab_comparison_ranks_sound_variants_above_v3_baseline():
    summary = compare_variants(get_preset_variants())
    by_id = {e.design.variant.id: e for e in summary.evaluations}

    v3 = by_id["v3-baseline"]
    rec = by_id[summary.recommended_variant_id]

    assert not v3.scorecard.all_hard_passed
    assert rec.scorecard.all_hard_passed
    assert rec.order is not None and rec.order.digital_pass
    assert rec.scorecard.overall_score > v3.scorecard.overall_score + 30.0
    assert rec.mountability.score_0_to_100 > v3.mountability.score_0_to_100
    # The plywood design may win on price, but the bolted aluminium one must stay far quicker to build than v3.
    assert by_id["hybrid-3060-hinged"].mountability.score_0_to_100 > v3.mountability.score_0_to_100 + 40.0
    assert rec.design.clearance.workpiece_loading_ok
    assert rec.design.clearance.inlet_to_hose_ratio >= 2.0
    assert len(rec.bom.assembly_steps) >= 6
    assert len(summary.pareto_frontier_ids) >= 1
    # Every preset must keep its roof hose bulkhead cleanly clear of all roof metal beams,
    # and every top/bottom perimeter rail & roof crossbar must be ONE continuous full-length bar!
    for ev in summary.evaluations:
        assert ev.design.hose.bulkhead_beam_clearance_mm >= 20.0, (
            f"{ev.design.variant.id} hose bulkhead collides with roof beam!"
        )
        vp_by_id = {vp.id: vp for vp in ev.design.visual_parts}
        dims = ev.design.variant.dimensions
        for rail_id, min_len in (
            ("rail-front-top", dims.width_mm),
            ("rail-back-top", dims.width_mm),
            ("rail-left-top", dims.depth_mm),
            ("rail-right-top", dims.depth_mm),
            ("rail-front-bot", dims.width_mm),
            ("rail-back-bot", dims.width_mm),
            ("rail-left-bot", dims.depth_mm),
            ("rail-right-bot", dims.depth_mm),
            ("roof-bar-0", dims.width_mm),
        ):
            assert rail_id in vp_by_id, f"{ev.design.variant.id} missing continuous bar {rail_id}"
            assert max(vp_by_id[rail_id].size_mm) >= min_len - 1e-6, (
                f"{ev.design.variant.id} {rail_id} was segmented instead of full length!"
            )
        # Ensure no segmented top/bottom FEA rail pieces leaked into visual_parts
        for vp in ev.design.visual_parts:
            assert not vp.id.startswith(("rail-left-top-", "rail-right-top-", "rail-back-top-", "rail-front-top-")), (
                f"Segmented rail {vp.id} leaked into visual_parts!"
            )
        # Ensure ZERO 3D physical AABB collisions (>0.5 mm overlap) across all parts in every preset!
        assert ev.design.clearance.collision_pair_count == 0, (
            f"{ev.design.variant.id} has collisions: {ev.design.clearance.collision_pairs}"
        )
        # Ensure every visual part has a valid assembly_step in 1..7 and steps 1..6 each have >= 1 physical part
        step_counts: dict[int, int] = {s: 0 for s in range(1, 8)}
        for vp in ev.design.visual_parts:
            assert 1 <= vp.assembly_step <= 7, (
                f"{ev.design.variant.id} part {vp.id} has invalid assembly_step={vp.assembly_step}"
            )
            if vp.category != "reference":
                step_counts[vp.assembly_step] += 1
        for step_num in range(1, 7):
            assert step_counts[step_num] >= 1, (
                f"{ev.design.variant.id} has 0 physical parts in assembly step {step_num}"
            )


def test_ablation_study_identifies_shear_walls_as_top_racking_fix():
    impacts = compute_ablation_impacts(get_preset_by_id("v3-baseline"))
    shear_imp = next(i for i in impacts if i.field == "include_shear_walls")
    assert shear_imp.delta_racking_mm < -10.0
    assert shear_imp.delta_solidity > 15.0


def test_exports_parse_independently_including_step_and_zip():
    ev = evaluate_variant(get_preset_by_id("hybrid-3060-hinged"))

    bom_csv = export_bom_csv(ev)
    assert "AST03006006" in bom_csv
    assert "TOTAL" in bom_csv

    cut_csv = export_cutlist_csv(ev)
    assert "extrusion" in cut_csv
    assert "panel" in cut_csv

    dxf_bytes = export_panels_dxf(ev)
    doc = ezdxf.read(io.StringIO(dxf_bytes.decode("utf-8")))
    cut_outlines = [e for e in doc.modelspace().query("LWPOLYLINE") if e.dxf.layer == "CUT_OUTLINE"]
    cutout_rects = [e for e in doc.modelspace().query("LWPOLYLINE") if e.dxf.layer == "CUTOUTS"]
    cutout_circles = [e for e in doc.modelspace().query("CIRCLE") if e.dxf.layer == "CUTOUTS"]
    assert len(cut_outlines) == len(ev.design.panels)
    assert len(cutout_rects) >= 1  # 240x80 mm intake maze aperture on wall-right-rear
    assert len(cutout_circles) >= 2  # Ø64 mm roof hose exhaust bulkhead + Ø50 mm rear cable grommet

    step_bytes = export_assembly_step(ev)
    step_txt = step_bytes.decode("utf-8")
    assert step_txt.startswith("ISO-10303-21;")
    assert step_txt.strip().endswith("END-ISO-10303-21;")
    phys_count = sum(1 for p in ev.design.visual_parts if p.category != "reference")
    assert step_txt.count("MANIFOLD_SOLID_BREP") == phys_count

    guide_md = export_fabrication_guide_md(ev)
    assert "MEASURE BEFORE ORDERING" in guide_md
    assert "Workshop Assembly Sequence" in guide_md

    zip_bytes = export_quotation_pack_zip(ev)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = [n.split("/", 1)[1] for n in zf.namelist()]
        for expected in (
            "bom.csv",
            "cutlist.csv",
            "panels.dxf",
            "assembly.step",
            "fabrication-guide.md",
            "physics-report.json",
        ):
            assert expected in names
            assert zf.getinfo(f"{ev.design.variant.id}-{ev.design.revision}/{expected}").file_size > 100


def test_fastapi_endpoints_and_validation():
    client = TestClient(app)

    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["version"] == "4.5.0"

    r_vars = client.get("/api/variants")
    assert r_vars.status_code == 200
    presets = r_vars.json()["presets"]
    assert len(presets) >= 6

    r_eval = client.get("/api/evaluate/hybrid-3060-sliding")
    assert r_eval.status_code == 200
    assert r_eval.json()["scorecard"]["all_hard_passed"] is True

    for vid in ("hybrid-3060-liftoff-framed", "hybrid-3060-liftoff-vhb", "hybrid-3060-sliding", "hybrid-3060-hinged", "plywood-pine", "plywood-pine-double"):
        rv = client.get(f"/api/evaluate/{vid}")
        assert rv.status_code == 200
        assert rv.json()["scorecard"]["all_hard_passed"] is True

    r_abl = client.post("/api/evals/ablations", json=presets[0])
    assert r_abl.status_code == 200
    assert len(r_abl.json()) >= 5

    r_cmp = client.get("/api/evals/presets")
    assert r_cmp.status_code == 200
    assert r_cmp.json()["recommended_variant_id"] in {p["id"] for p in presets}

    r_step = client.post("/api/export/assembly.step", json=presets[1])
    assert r_step.status_code == 200
    assert b"MANIFOLD_SOLID_BREP" in r_step.content

    r_zip = client.post("/api/export/pack.zip", json=presets[1])
    assert r_zip.status_code == 200
    assert r_zip.content[:2] == b"PK"

    # Reject out-of-bounds dimensions with HTTP 422
    bad = dict(presets[0])
    bad["dimensions"] = dict(bad["dimensions"], height_mm=50.0)
    assert client.post("/api/evaluate", json=bad).status_code == 422
