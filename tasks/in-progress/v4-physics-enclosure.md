# V4 physics-verified enclosure and variant A/B workbench

## Description

Build `v4/` as a clean, invariant-first engineering and simulation workbench for
the Shapeoko 5 Pro 4×4 enclosure. Unlike `v3/` (which validates nominal CAD
geometry and clearances but lacks structural stiffness, dynamic mechanism
simulation, cost estimation, and variant comparison), `v4/` compiles a
declarative typed design schema into:

1. **3D semi-rigid structural FEA** (Timoshenko beam-column frame, semi-rigid
   corner/bracket rotational springs, wall/roof shear diaphragms, Kirchhoff
   plate bending including -400 Pa vacuum suction, door cantilever sag & +100 N
   handle abuse, column Euler buckling, 3D modal eigenvectors, and
   conservative-vs-nominal uncertainty sweeps).
2. **MuJoCo multi-body physical simulation** (gravity, hinge/roller friction,
   door sag/binding & 2 mm misalignment perturbation, tabletop tip-over & 180 N
   CNC E-stop impulse stability, and 6-segment articulated Nilfisk dust-hose
   sweep across CNC XYZ travel incorporating PR #23 findings).
3. **Price, mountability, ablations, and A/B variant benchmarking** across
   concrete structural and ergonomic alternatives (frame section, joinery,
   front doors, side/rear access mechanisms, roof retention, height, hose).
4. **Fabrication & Quotation Pack Exports** (`BOM CSV`, `Cut List CSV`, `1:1 mm
   DXF`, OpenCascade-verified `ISO-10303-21 STEP AP214` B-rep assembly,
   `fabrication-guide.md`, `physics-report.json`, and bundled `pack.zip`).
5. **A dedicated SolidJS + Three.js web application** with three primary views:
   **Preview** (interactive 3D, part picking, variant selector, exploded view,
   door/hose/E-stop animations, Hermite-curved FEA overlay, Mode 1 vibration
   animation), **BOM** (category & supplier views, cut list, assembly guide,
   provenance badges, quotation pack downloads), and **Evals** (multi-axis
   Pareto explorer, live objective priority weights, single-factor what-if
   ablations, custom variant builder with persistence, and invariant diff).

## Discussion

- Built in dedicated worktree `/home/a/projects/workbench-v4` on branch
  `feat/v4-physics-enclosure` and submitted in
  [PR #24](https://github.com/wimpheling/workbench/pull/24).
- Preserves `v3/` and all supplier STEP/PDF assets in
  `v3/backend/enclosure/assets/` as reference; `v4/` lives cleanly alongside it.
- Incorporates PR #23 hose routing headroom limits and PR #20 cross-enclosure
  validation obligations directly into the 18 invariants (13 hard, 5 advisory).
- Pure-Python ISO-10303-21 STEP AP214 export verified by re-importing into
  `v3`'s OpenCascade kernel: **80/80 valid closed B-rep solids** with exact mm
  bounding box (`-50..1785 × -69..1778.5 × -45..1157.5 mm`).
- Final validation results (v4.1):
  - Backend: `uv run pytest` — **14/14 passed** in 3.2 s (including exact
    analytical Timoshenko cantilever, simply-supported, fixed-fixed, and
    semi-rigid spring benchmarks, MuJoCo door/bifold/hose/E-stop tests,
    ablation checks, DXF/STEP/ZIP independent parsing, and FastAPI endpoints);
    `uv run ruff check backend` — 0 errors; `uv run pyright` — 0 errors.
  - Frontend: `npm test` — 1/1 passed; `npm run check` — 0 TS errors;
    `npm run build` — clean production bundle.
  - Live Browser (Playwright Chromium): full E2E across Preview (WebGL canvas,
    150 N racking Hermite FEA overlay, Mode 1 vibration, 180 N E-stop, MuJoCo
    hose sweep), BOM (Supplier grouping, Cut List, Assembly Guide), and Evals
    (Pareto chart, single-factor ablations, custom variation simulation) with
    **0 page/console errors**, and all 4 desktop screenshots visually audited.

- Order-grade follow-up (v4.2): an audit found the sliding design could not be
  built as drawn (panes with no slot engagement, floating tracks, an unfixed
  roof, uncounted fasteners, controller in the machine's path). The chosen
  design is now modelled in real hardware and gated. Sources, assumptions and
  every design change are in `v4/docs/ORDER_EVIDENCE.md`. The earlier v4.1
  results above predate these changes.
- The hose simulation exposed a real fault in the two-arm boom, so all presets
  now use one arm. `stiff-3030-gusset-swing` and `budget-plywood-hybrid` fail
  the hose check because their roof layout puts the pivot off-centre.

- Owner review (v4.3): sliding doors rejected as costly and unfit, and the E-stop
  and controller had to go back to V3's place outside the back wall. The
  order-grade design is now `hybrid-3060-hinged`; the sliding variant is a
  concept comparison. An attachment check now fails any part held by nothing.

## Implementation plan

- [x] Set up dedicated `v4` branch, worktree, and task tracking
- [x] Build declarative design schema, component catalog, and parametric variant generator
  - [x] Define Pydantic v2 models and export JSON Schemas (`v4/schema/`)
  - [x] Encode supplier-backed & approximated component catalog with structural, cost, mounting, and uncertainty metadata
  - [x] Implement detailed parametric compiler (beams, shear panels, corner gussets/brackets, hinges, handles, roof clamps/bolts, baffled right air inlet, rear controller & STOP cradle, overhead boom/XY rails, clearance/airflow report)
  - [x] Encode `v3` baseline plus 6 architectural variants for A/B comparison
- [x] Build 3D semi-rigid structural FEA engine
  - [x] Implement 3D Timoshenko frame + semi-rigid joint spring + shear diaphragm + Kirchhoff plate bending + column Euler buckling + 3D modal eigensolver
  - [x] Validate solver against closed-form analytical benchmarks (cantilever, simply-supported, fixed-fixed, semi-rigid root spring)
  - [x] Simulate gravity + 200 N live load, 150 N lateral racking, open-door cantilever, +100 N door handle abuse, -400 Pa vacuum suction, and conservative-vs-nominal uncertainty sweeps
- [x] Build MuJoCo dynamic and hose simulation engine
  - [x] Compile variant schema to MJCF with realistic masses, inertias, joints, friction, and contact geometry
  - [x] Implement door swing/bifold force & 2 mm misalignment jam test, 180 N CNC E-stop stability test, and full-travel XYZ hose sweep
  - [x] Export animation trajectories for frontend 3D playback
- [x] Build invariant checker, pricing, mountability, ablations, and A/B evaluation engine
  - [x] Implement 18 explicit invariants (13 hard, 5 advisory) covering structure, dynamics, geometry, airflow, hose, and mounting
  - [x] Implement min/nominal/max € cost model, supplier grouping, dynamic assembly steps, and single-factor what-if ablations
  - [x] Build batch A/B variant evaluator and Pareto frontier ranking
- [x] Build FastAPI backend and fabrication exports
  - [x] Expose `/api/variants`, `/api/evaluate`, `/api/evals/presets`, `/api/evals/compare`, `/api/evals/ablations`, `/api/export/*`
  - [x] Support BOM CSV, Cut List CSV, 1:1 mm DXF, OpenCascade-verified ISO STEP AP214, Fabrication Guide Markdown, JSON report, and bundled Quotation Pack ZIP
- [x] Build SolidJS + Three.js web application (`Preview`, `BOM`, `Evals`)
  - [x] Preview page: variant selector, interactive 3D CAD with click picking, exploded view, door/hose/E-stop animations, Hermite-curved FEA overlay, Mode 1 vibration animation, uncertainty bounds & invariants
  - [x] BOM page: supplier & category grouping, cut list, step-by-step assembly guide, provenance badges, Quotation Pack ZIP & STEP/DXF/CSV downloads
  - [x] Evals page: multi-axis Pareto explorer, live objective priority weights, single-factor what-if ablations, persistent custom variant builder, and head-to-head invariant diff
- [x] Validate end-to-end and push PR #24
  - [x] Run backend pytest suite + pyright + ruff + OpenCascade STEP re-import verification
  - [x] Run frontend unit tests, TypeScript check, production build, and live Playwright browser E2E + visual screenshot audit
  - [x] Commit, push branch, and update PR #24 targeting `main`

- [x] Make the chosen sliding-door design order-grade
  - [x] Model seated connectors, fixings, glazing, door stops, tracks and machine envelope
  - [x] Add swept-door, seating, fixing, airflow, large-deflection and 3D sliding-door checks
  - [x] Cross-check with PyNite and supplier STEP solids; fail on solver resets
  - [x] Count the BOM from the model; export screw holes and a fixing schedule
  - [x] Add the measurement and order gate to the API and app
- [x] Replace sliding doors with a hinged left door and rear hatch (`hybrid-3060-hinged`)
  - [x] Return E-stop, controller and cable entry to the outside of the back wall
  - [x] Add the attachment check and declared accessory mounts
- [ ] Enter the 13 real measurements and test one bracket corner before ordering

## Open questions / blockers

- [ ] Physical measurements of actual Shapeoko 5 Pro Z-home obstacle height, Nilfisk cuff OD/bend radius, and corner-bracket rotational stiffness remain unmeasured; modeled with explicit conservative uncertainty ranges until confirmed physically on real hardware.
