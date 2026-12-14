# V4 physics-verified enclosure and variant A/B workbench

## Description

Build `v4/` as a clean, invariant-first engineering and simulation workbench for
the Shapeoko 5 Pro 4×4 enclosure. Unlike `v3/` (which validates nominal CAD
geometry and clearances but lacks structural stiffness, dynamic mechanism
simulation, cost estimation, and variant comparison), `v4/` compiles a
declarative typed design schema into:

1. **3D semi-rigid structural FEA** (Timoshenko beam-column frame, semi-rigid
   corner/bracket rotational springs, wall/roof shear diaphragms, panel bending,
   modal resonance, and conservative-vs-nominal uncertainty sweeps).
2. **MuJoCo multi-body physical simulation** (gravity, hinge/roller friction,
   door sag/binding/jam detection, tip-over stability, and articulated Nilfisk
   dust-hose routing across CNC XYZ travel incorporating PR #23 findings).
3. **Price, mountability, and A/B variant benchmarking** across concrete
   structural and ergonomic alternatives (frame section, joinery, front doors,
   side/rear access mechanisms, roof retention, enclosure height, hose routing).
4. **A dedicated SolidJS + Three.js web application** with three primary views:
   **Preview** (interactive 3D + variant selector + animations + live physical
   test playback & deflected-shape stress overlay), **BOM** (cut list, supplier
   breakdown, min/nominal/max € cost, mounting ops, provenance badges, and
   exports), and **Evals** (variant configurator and side-by-side comparison).

## Discussion

- Started from up-to-date `main` (`d1cc8c9`) in dedicated worktree
  `/home/a/projects/workbench-v4` on branch `feat/v4-physics-enclosure`.
- Preserves `v3/` and all supplier STEP/PDF assets in
  `v3/backend/enclosure/assets/` as reference; `v4/` lives cleanly alongside it.
- Incorporates the PR #23 hose routing study (headroom & loop radius limits for
  Makita + Sweepy V2 + Nilfisk AERO 21-21 PC) and PR #20 validation obligations
  directly into the invariant definitions.
- Approximated/unsourced parts carry explicit `[min, nominal, max]` uncertainty
  and provenance tags (`verified-spec`, `datasheet-estimate`, `assumed`) so the
  FEA and cost models expose sensitivity rather than hiding assumptions.
- Key physics findings from the 7-variant benchmark (all 7 evaluated in ~0.51 s):
  - `v3-baseline` passes only 6/11 hard invariants: racks 19.78 mm under 150 N
    conservative push (no shear walls or roof bracing), 5.70 mm front glass
    door tip sag on PA6 hinges, 2.0 Hz lowest mode, 28.9 N unmanaged hose drag,
    Mountability 5.0/100 (84 roof bolts + 300+ bifold parts), €1,731 nominal.
  - `hybrid-3060-lift-off` (Recommended #1, Overall 74.5): passes 11/11 hard
    invariants (0.28 mm racking, 1.05 mm front sag, 0.10 mm door sag, 11.4 Hz
    f1, 9.2 N hose drag), Mountability 79.3/100, €1,560 nominal.
  - `stiff-3030-gusset-swing` (#2, Overall 71.3): passes 11/11 hard invariants
    (0.29 mm racking, 1.04 mm front sag, 0.12 mm door sag), Mountability
    72.3/100, €1,594 nominal.
  - `budget-plywood-hybrid` proves pure 30×30 front headers fail STR-02
    (4.34 mm sag > 2.5 mm limit), confirming upright 30×60 front beam is needed.
  - `compact-900-warning` proves 900 mm height fails HOS-01 & HOS-02, confirming
    PR #23's headroom conclusion.
  - `v3-fixed-bifold-tall` passes 11/11 hard invariants (Solidity 89.5) but
    costs €2,521 nominal and scores 13.2/100 on Mountability.
- Validation completed:
  - Backend: `uv run pytest` (11/11 passed in 1.49 s, including exact
    Timoshenko cantilever & semi-rigid spring analytical benchmarks),
    `uv run ruff check backend` (0 errors), `uv run pyright` (0 errors).
  - Frontend: `npm test` (1/1 passed), `npm run check` (0 TS errors),
    `npm run build` (clean Vite bundle), and live headless Chromium Playwright
    smoke test exercising Preview (3D WebGL canvas, 150 N racking FEA overlay,
    MuJoCo hose sweep), BOM (table + Cut List), and Evals (matrix + live custom
    variant simulation) with 0 page errors.

## Implementation plan

- [x] Set up dedicated `v4` branch, worktree, and task tracking
- [x] Build declarative design schema, component catalog, and parametric variant generator
  - [x] Define Pydantic v2 models and export JSON Schema (`v4/schema/`)
  - [x] Encode supplier-backed & approximated component catalog with structural, cost, mounting, and uncertainty metadata
  - [x] Implement parametric assembly compiler generating nodes, beams, panels, joints, doors, fasteners, and hose geometry
  - [x] Encode `v3` baseline plus 6 architectural variants for A/B comparison
- [x] Build 3D semi-rigid structural FEA engine
  - [x] Implement 3D Timoshenko frame + semi-rigid joint spring + shear diaphragm + panel bending + modal eigensolver
  - [x] Validate solver against closed-form analytical benchmarks (cantilever, semi-rigid end spring)
  - [x] Simulate gravity, roof live load, door-open cantilever sag, lateral racking, bifold rail twist, and loose-joint sensitivity sweeps
- [x] Build MuJoCo dynamic and hose simulation engine
  - [x] Compile variant schema to MJCF with realistic masses, inertias, joints, friction, and contact geometry
  - [x] Implement door swing/bifold force & jam test, tip-over stability test, and XYZ hose sweep simulation
  - [x] Export animation trajectories for frontend 3D playback
- [x] Build invariant checker, pricing, mountability, and A/B evaluation engine
  - [x] Implement explicit pass/fail/warn invariants with worst-case uncertainty bounds
  - [x] Implement min/nominal/max € cost model and mountability/serviceability scorer
  - [x] Build batch A/B variant evaluator and Pareto trade-off ranking
- [x] Build FastAPI backend and CAD/BOM exports
  - [x] Expose `/api/variants`, `/api/evaluate`, `/api/evals/presets`, `/api/evals/compare`, `/api/export/*`
  - [x] Support BOM CSV, cut-list CSV, 1:1 mm DXF, and JSON report exports
- [x] Build SolidJS + Three.js web application (`Preview`, `BOM`, `Evals`)
  - [x] Preview page: variant selector, interactive 3D CAD, door/hose animations, FEA deflected-shape/stress heatmap, MuJoCo physics playback
  - [x] BOM page: searchable/grouped parts, cut lists, cost range breakdown, mounting complexity, provenance badges, downloads
  - [x] Evals page: custom variant builder, side-by-side comparison matrix, Pareto scatter chart, head-to-head invariant diff
- [ ] Validate end-to-end and open pull request
  - [x] Run backend pytest suite + pyright/ruff checks
  - [x] Run frontend unit tests, TypeScript check, production build, and live browser acceptance
  - [ ] Commit, push branch, and open PR targeting `main`

## Open questions / blockers

- [ ] Physical measurements of actual Shapeoko 5 Pro Z-home obstacle height, Nilfisk cuff OD, and corner-bracket rotational stiffness remain unmeasured; modeled with explicit conservative uncertainty ranges until confirmed physically.
