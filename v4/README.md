# Workbench V4 — Invariant-First Physics & Variant A/B Studio

`v4/` is a ground-up, invariant-first structural simulation, dynamic physics,
and A/B variant studio for the Shapeoko 5 Pro 4×4 enclosure.

Unlike `v3/` (which verifies nominal OpenCascade CAD clearances on one
imperative design), `v4/` compiles a declarative typed schema (`v4/schema/`)
into two real physical solvers, cost & mountability scoring, and fabrication
exports in **~0.08 s per variant**:

1. **3D Semi-Rigid Frame + Shear Diaphragm + Plate FEA** (`enclosure_v4/fea.py`):
   - Exact 12-DOF Timoshenko beam-column stiffness with static-condensed
     semi-rigid rotational joint springs (**conservative lower-bound** vs
     **nominal** vs **stiff** uncertainty sweeps).
   - 7 load cases: Gravity + 200 N Roof Live (cons/nom), 150 N Lateral Racking
     (cons/nom), All Doors Open 90° Cantilever, +100 N Open Door Handle Abuse,
     and **-400 Pa Vacuum Negative Pressure** (clogged air-inlet suction).
   - Structural plywood wall & roof shear diaphragms, Kirchhoff rectangular
     plate bending, column Euler buckling safety factor, recovered per-joint
     moment/shear loads, nodal rotations for **Hermite cubic beam curves**,
     and generalized-eigenvalue **3D modal vibration modes** ($K\phi = \omega^2 M\phi$).
2. **MuJoCo Multi-Body Dynamics** (`enclosure_v4/mujoco_sim.py`):
   - Door swing & articulated bifold opening torque, force-vs-angle traces,
     and **2 mm misalignment/warp jam testing**.
   - Tabletop tip-over stability with all doors open + **180 N CNC E-stop
     lateral impulse** tilt-and-recovery replay.
   - Articulated 6-segment Nilfisk dust-hose sweep across full 4×4 CNC XY
     travel (incorporating PR #23 headroom & bend-radius findings).
3. **18 Explicit Invariants, Ablations & A/B Benchmarking** (`enclosure_v4/scoring.py`):
   - 13 hard gates + 5 advisory checks spanning structure, dynamics, geometry,
     4×4 workpiece loading, right-wall passive baffled airflow (`>= 2× hose bore`),
     hose headroom/drag, and mounting complexity.
   - Portugal/EU `[min, nominal, max]` EUR BOM estimates with explicit
     provenance (`verified-spec`, `datasheet-estimate`, `assumed`), supplier
     grouping, generated workshop assembly steps, and single-factor what-if
     ablations.
4. **Fabrication & Quotation Pack Exports** (`enclosure_v4/exports.py`):
   - `Quotation Pack (.zip)` bundling `bom.csv`, `cutlist.csv`, `panels.dxf`
     (1:1 mm), `assembly.step` (pure-Python ISO-10303-21 STEP AP214 verified
     valid in OpenCascade), `fabrication-guide.md`, and `physics-report.json`.
5. **SolidJS + Three.js Web Application** (`v4/frontend/`):
   - **Preview**: interactive 3D viewport with click-to-inspect part picking,
     exploded view slider, variant selector, door / MuJoCo hose / 180 N E-stop
     animations, Hermite-curved FEA deflected-shape & stress heatmap overlay,
     Mode 1 vibration animation, uncertainty bounds, and filterable invariants.
   - **BOM**: category & supplier views, cut lists, dynamic step-by-step
     assembly guide, provenance badges, and one-click exports.
   - **Evals**: multi-axis Pareto explorer, live Solidity/Mountability/Price
     priority weights, single-factor what-if sensitivity table, persistent
     custom variant configurator, and head-to-head invariant diff.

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
`npm run dev` in `v4/frontend/` (`http://127.0.0.1:5174` with `/api` proxy).

## CLI

```sh
cd v4
uv run python -m enclosure_v4.cli benchmark
uv run python -m enclosure_v4.cli export-schemas --out schema
uv run python -m enclosure_v4.cli export --variant hybrid-3060-lift-off --out artifacts
```

## Validation & Physical Limits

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

**Remaining physical limitations:** Corner-bracket rotational stiffnesses
($K_\theta$), hinge couple stiffnesses, actual Shapeoko 5 Pro Z-home obstacle
height, and Nilfisk hose bend stiffness remain modeled with explicit
conservative uncertainty ranges until confirmed physically on real hardware.
Do not order custom tempered glass or final hose fittings without confirming
real machine dimensions first.
