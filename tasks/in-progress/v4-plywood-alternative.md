# V4 plywood alternative

## Description

Add a complete pine-and-plywood enclosure to V4 as a cheaper, lighter alternative to the
aluminium `hybrid-3060-hinged` design, with the same full physical simulation. It must not
replace the aluminium design.

## Discussion

- Priorities from the owner: dust, price, noise; hobby use, safely, in a 20 m2 shop.
- Access is needed from the front, the operator side and the back because of the machine's size.
- The E-stop and controller stay outside the back wall.
- The design is compiled in its own module and reuses the hose, inlet, electrics and machine
  placement of the aluminium design. Wood and aluminium choices cannot be mixed.
- The plywood design scores highest overall because of its price. The app still opens on the
  aluminium design.
- The price came out at EUR 979, above the EUR 560-830 guessed in discussion. Whole sheets,
  brackets, hinges, screws and varnish account for the difference.
- Follow-up: the sheet glue is now counted, with a check that screws alone are enough. Aluminium
  corner plates were tried and add almost nothing once the sheets are glued.
- Follow-up: thrown pieces are simulated. This led to turn buttons on the doors and a second
  layer on the wall beside the operator.
- Follow-up: each front door has a middle rail, which stops the clear sheets bowing and drumming.
  The price is now EUR 1055.
- Follow-up: `plywood-pine-double` is a separate variant with a second layer on every wall and rear
  panel (EUR 1117, 119 kg). Building it showed that suction was counted on both layers; it is now
  counted once, which also corrects the single-layer design's screws-only safety factor to 1.85.
- Results, assumptions and limits are in `v4/docs/PLYWOOD.md`.

## Implementation plan

- [x] Model the plywood design
  - [x] Frame, sheets, doors, rear panels, brackets, screws, hinges and seals
  - [x] Wood materials, screw stiffness and wood-specific checks
  - [x] Shopping list from whole battens and sheets, cut list, DXF and build steps
- [x] Simulate it with the same frame, door, hose, stability and airflow solvers
  - [x] Fix the design faults the checks found
  - [x] Cross-check the bare frame in PyNite
- [x] Add it to the app without changing the aluminium design
- [x] Count sheet glue, simulate thrown pieces and fix what that found
- [x] Add the double-wall variant without changing the single-layer one
- [x] Run backend, frontend and browser checks
- [ ] Enter the 14 real measurements and test one glued corner before buying

## Open questions / blockers

- [ ] Real batten size, table size and machine measurements are still unknown.
- [ ] Impact strength of the 6 mm plywood is unproven, in one layer or two.
- [ ] The aluminium design needs positive door latches if it is chosen.
- [ ] Prices are estimates until quoted.
