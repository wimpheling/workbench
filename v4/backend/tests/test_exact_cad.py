"""Supplier STEP solids: every bracket touches both bars and cuts into neither (needs the `cad` extra)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from enclosure_v4.compiler import compile_variant
from enclosure_v4.variants import get_preset_by_id

pytest.importorskip("cadquery", reason="run with: uv run --extra cad pytest")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))


def test_connectors_seat_on_real_solids() -> None:
    from verify_exact_cad import verify

    design = compile_variant(get_preset_by_id("hybrid-3060-sliding"))
    assert verify(design)["failures"] == []
    # And it must notice a bracket that is 1 mm off.
    off = [p.model_copy(update={"center_mm": (p.center_mm[0], p.center_mm[1], p.center_mm[2] + 1.0)}) if p.id == "hw-post-fl-b" else p
           for p in design.visual_parts]
    one = [c for c in design.connectors if c.id == "hw-post-fl-b"]
    assert verify(design.model_copy(update={"visual_parts": off, "connectors": one}))["failures"]
