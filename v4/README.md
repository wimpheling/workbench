# Workbench V4 — Invariant-First Physics & Variant A/B Studio

`v4/` is a ground-up, invariant-first structural simulation and variant A/B
benchmarking workbench for the Shapeoko 5 Pro 4×4 enclosure.

Unlike `v3/` (which verifies static/kinematic OpenCascade CAD clearances on one
imperative design), `v4/` compiles a declarative typed schema (`v4/schema/`)
into two real physical solvers plus cost & mountability scoring in **< 0.1 s per
variant**:

1. **3D Semi-Rigid Frame + Shear Diaphragm + Plate FEA** (`enclosure_v4/fea.py`):
   - Exact 12-DOF Timoshenko beam-column stiffness with static-condensed
     semi-rigid rotational joint springs (`conservative` lower-bound vs
     `nominal` joint stiffness sweeps).
   - Structural plywood shear-wall & roof diaphragm bracing (with conservative
     fastener-slip reduction).
   - Kirchhoff rectangular plate bending for roof & glazing panels.
   - Door cantilever tip sag, hinge radial/axial utilization, and bifold header
     torsion/adapter roll.
   - Generalized eigenvalue modal analysis ($K\phi = \omega^2 M\phi$) for lowest
     natural frequencies.
2. **MuJoCo Multi-Body Dynamics** (`enclosure_v4/mujoco_sim.py`):
   - Door opening/closing torque & FEA-coupled track/hinge binding jam test.
   - Whole-enclosure tabletop tip-over stability with all doors wide open.
   - Articulated 6-segment Nilfisk dust-hose sweep across full 4×4 CNC XY
     travel (incorporating PR #23 headroom & bend-radius findings).
3. **Price, Mountability & A/B Evals** (`enclosure_v4/scoring.py`):
   - Portugal/EU `[min, nominal, max]` EUR BOM estimates with explicit
     provenance (`verified-spec`, `datasheet-estimate`, `assumed`).
   - Fastener counts, on-site metalwork ops, assembly hours, and roof panel
     removal time.
   - 15 explicit engineering invariants (11 hard, 4 advisory) and Pareto
     frontier ranking across **Solidity × Mountability × Price**.
4. **SolidJS + Three.js Web Application** (`v4/frontend/`):
   - **Preview**: interactive 3D viewport, variant selector, door & MuJoCo hose
     animations, exaggerated FEA deflected-shape & stress heatmap overlay, and
     live invariant checklist.
   - **BOM**: searchable supplier BOM, cut lists, cost range breakdown,
     provenance badges, and one-click `BOM CSV`, `Cut List CSV`, `1:1 Panels DXF`,
     and `JSON Report` exports.
   - **Evals**: live variant configurator, side-by-side comparison matrix,
     Pareto trade-off scatter plot, and head-to-head invariant diff.

## Quickstart

```sh
cd v4
uv sync
cd frontend
npm install
npm run build
cd ..
uv run uvicorn enclosure_v4.service:app --host 127.0.0.1 --port 8004
```

Open **http://127.0.0.1:8004**.

For hot-reload frontend development, run the backend on port `8004` and
`npm run dev` in `v4/frontend/` (serves `http://127.0.0.1:5174` with `/api` proxy).

## CLI

```sh
cd v4
uv run python -m enclosure_v4.cli benchmark
uv run python -m enclosure_v4.cli export-schemas --out schema
uv run python -m enclosure_v4.cli export --variant hybrid-3060-lift-off --out artifacts
```

## Validation & Engineering Honesty

```sh
cd v4
uv run pytest
uv run ruff check backend
uv run pyright
cd frontend
npm test
npm run check
npm run build
```

**Remaining physical limitations:** Joint rotational stiffnesses ($K_\theta$),
hinge couple stiffnesses, actual Shapeoko 5 Pro Z-home obstacle height, and
Nilfisk hose bend stiffness remain modeled with conservative engineering bounds
until measured on physical hardware. Do not order custom tempered glass or
final hose fittings without confirming real machine dimensions first.
