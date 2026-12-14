"""Scoring, A/B comparison, exports, and FastAPI endpoint tests."""

from __future__ import annotations

import io

import ezdxf
from enclosure_v4.exports import export_bom_csv, export_cutlist_csv, export_panels_dxf
from enclosure_v4.scoring import compare_variants, evaluate_variant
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
    assert rec.scorecard.overall_score > v3.scorecard.overall_score + 30.0
    assert rec.mountability.score_0_to_100 > v3.mountability.score_0_to_100 + 40.0
    assert len(summary.pareto_frontier_ids) >= 1


def test_exports_parse_independently():
    ev = evaluate_variant(get_preset_by_id("stiff-3030-gusset-swing"))

    bom_csv = export_bom_csv(ev)
    assert "AST03003004" in bom_csv
    assert "TOTAL" in bom_csv

    cut_csv = export_cutlist_csv(ev)
    assert "extrusion" in cut_csv
    assert "panel" in cut_csv

    dxf_bytes = export_panels_dxf(ev)
    doc = ezdxf.read(io.StringIO(dxf_bytes.decode("utf-8")))
    polylines = list(doc.modelspace().query("LWPOLYLINE"))
    assert len(polylines) == len(ev.design.panels)


def test_fastapi_endpoints():
    client = TestClient(app)

    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["version"] == "4.0.0"

    r_vars = client.get("/api/variants")
    assert r_vars.status_code == 200
    presets = r_vars.json()["presets"]
    assert len(presets) >= 6

    r_eval = client.get("/api/evaluate/hybrid-3060-lift-off")
    assert r_eval.status_code == 200
    body = r_eval.json()
    assert body["scorecard"]["all_hard_passed"] is True

    r_cmp = client.get("/api/evals/presets")
    assert r_cmp.status_code == 200
    assert r_cmp.json()["recommended_variant_id"] in {p["id"] for p in presets}

    r_dxf = client.post("/api/export/panels.dxf", json=presets[1])
    assert r_dxf.status_code == 200
    assert b"CUT_OUTLINE" in r_dxf.content
