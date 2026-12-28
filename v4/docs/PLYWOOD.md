# Plywood alternative: `plywood-pine`

A cheaper, lighter option next to the aluminium `hybrid-3060-hinged`, not a replacement.
Same clear interior (1674 x 1749 x 1080 mm), machine position, single hose arm, air
inlet and relief hole. The E-stop and controller stay outside the back wall.

## Construction

- 45x45 mm pine battens; 45x95 mm on edge for the front header and roof beam.
- 6 mm plywood glued and screwed at 150 mm on the fixed walls and roof, with ribs behind.
- Two clear front doors, two narrow clear doors on the left (434 mm each), two lift-off
  plywood panels at the back (about 2 kg each).
- A second 6 mm layer is glued inside the left wall, beside the operator.
- Two turn buttons per door pair keep the doors shut if something hits them.
- Doors close **over** the frame on squeezed foam, so small errors do not matter.
- Footprint 1776 x 1851 mm. The table must be at least that big.

## Results

| | Aluminium | Plywood | Limit |
|---|---:|---:|---:|
| Hard checks passed | 29 of 29 | 34 of 34 | all |
| Lean under a 150 N push | 0.16 mm | 0.09 mm | 3.5 mm |
| Front header sag, 200 N on top | 1.13 mm | 0.97 mm | 2.5 mm |
| Structural safety factor | 2.63 | 1.99 | 1.5 |
| First vibration frequency | 17.6 Hz | 20.6 Hz | 12 Hz |
| Hose drag on the machine | 6.5 N | 4.1 N | 22 N |
| Tightest hose bend | 113 mm | 109 mm | 100 mm |
| Suction with a blocked inlet | 194.5 Pa | 194.5 Pa | 400 Pa |
| Weight (parts list) | 135 kg | 105 kg | |
| Price (range) | EUR 2003 (1421-2789) | EUR 1048 (700-1574) | |

Advisories remain. As on the aluminium design: the front clear sheets bow 13 mm at 400 Pa
(8 mm target; a blocked inlet gives half that pressure), and the roof has many screws.

## What is different in the simulation

The frame, door, hose, stability and airflow solvers are the same code. For wood:

- Pine stiffness is 6000 MPa, the low end of class C18 rather than its mean, with a
  10 MPa design bending strength.
- Sheet screws are 4 mm in wood, with the Eurocode 5 slip formula.
- **Sheet glue is counted**, assuming only 30 % of each strip bonded in the cautious case. The
  design must also pass with no glue at all: 0.28 mm of lean, 14.3 Hz, safety factor 1.95.
  Glue in the corner joints and door frames is still not counted.
- Extra checks: clear-sheet expansion, wood swelling against door gaps, foam against bowed
  doors, bending of door edges and the rear seam batten, screw depth and batten edge distance.
- PyNite, a separate solver, agrees with the bare frame within 0.01 %.

Problems found by the checks and fixed: the front sill bowed 12 mm under suction (now
bolted through the table twice), cover-strip screws came through the door frame (shorter
screws), and the clear sheets had no room to expand (8 mm holes).

## Vibration

Without sheet glue the slowest movement is the whole front swaying left and right at about
14 Hz, because the front is all doors. Glue raises it to 20.6 Hz. Steel or aluminium corner
plates add under 1 Hz: the sheets do the work, not the corners. A 45x95 mm pine beam on edge
is also stiffer than a 30x60 mm aluminium profile (19 against 14 kN m2).

By a thin-plate formula, the large clear front sheets drum at about 8 Hz on this design and
9 Hz on the aluminium one. A pine batten across the middle of each front door would raise that
to about 17 Hz and cut their bow at 400 Pa from 13 to 6 mm. It is not in the design. The table
and the forces from the moving machine are not modelled.

## Thrown pieces

A piece is assumed to leave at the edge speed of a 25 mm bit at 18,000 rpm, 24 m/s.
Larger bits throw harder: energy grows with the square of the diameter.

| Hit by a 100 g offcut (28 J) | Aluminium | Plywood |
|---|---|---|
| Clear doors: stopping energy against impact | 3.0 times | 3.0 times |
| Wall beside the operator | 1.0 times | 1.7 times |
| Other walls | 1.0 times | **0.4 times** |
| Door movement at the free edge | 110 mm, swings open | 12 mm, springs shut |

- These wall figures use pessimistic plywood strength. At likely strength the weakest wall stops
  1.2 times the energy. No published puncture figure for 6 mm plywood was found, so treat
  the right wall and the back as unproven and stay clear of them while cutting.
- Clear sheets use 60 J from a [Makrolon 2800 sheet](https://salesplastics.com/wp-content/uploads/2025/08/Covestro-Makrolon®-2800-Polycarbonate.pdf),
  assumed to be for 3 mm, less 30 % for ageing and holes. Published
  [guard tests](https://www.dguv.de/ifa/;/forschung/projektverzeichnis/bia_6054-2.jsp) found
  8 mm polycarbonate enough for 100 g of steel at up to 115 m/s; this method predicts less.
- The aluminium design has the same weak point: magnets alone hold its doors. It is unchanged.
- This is not a certified machine guard. Ricochets, several hits and larger pieces are not simulated.

## Assumed, not measured

Glue bond, plywood impact strength and turn-button strength (1500 N each).

Joint, hinge, catch and insert strength; screw limit (300 N); batten straightness (2 mm/m);
yearly wood moisture change (6 %); seam leakage; most prices. Shop listings for battens, 9 mm
plywood and polycarbonate were only used to set price ranges. Get quotes.

Not simulated: noise, dust escape, glue ageing, long-term warping, fire and the table itself.
Plywood of 6 mm blocks less sound than 9 mm. Build and load one corner, and measure the real
battens, before buying everything.
