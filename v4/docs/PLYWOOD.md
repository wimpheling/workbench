# Plywood alternative: `plywood-pine`

A cheaper, lighter option next to the aluminium `hybrid-3060-hinged`, not a replacement.
Same clear interior (1674 x 1749 x 1080 mm), machine position, single hose arm, air
inlet and relief hole. The E-stop and controller stay outside the back wall.

## Construction

- 45x45 mm pine battens; 45x95 mm on edge for the front header and roof beam.
- 6 mm plywood glued and screwed at 150 mm on the fixed walls and roof, with ribs behind.
- Two clear front doors, two narrow clear doors on the left (434 mm each), two lift-off
  plywood panels at the back (about 2 kg each).
- Doors close **over** the frame on squeezed foam, so small errors do not matter.
- Footprint 1776 x 1851 mm. The table must be at least that big.

## Results

| | Aluminium | Plywood | Limit |
|---|---:|---:|---:|
| Hard checks passed | 29 of 29 | 32 of 32 | all |
| Lean under a 150 N push | 0.16 mm | 0.28 mm | 3.5 mm |
| Front header sag, 200 N on top | 1.13 mm | 0.97 mm | 2.5 mm |
| Structural safety factor | 2.63 | 1.88 | 1.5 |
| First vibration frequency | 17.6 Hz | 14.6 Hz | 12 Hz |
| Hose drag on the machine | 6.5 N | 4.1 N | 22 N |
| Tightest hose bend | 113 mm | 109 mm | 100 mm |
| Suction with a blocked inlet | 194.5 Pa | 194.5 Pa | 400 Pa |
| Weight (parts list) | 135 kg | 101 kg | |
| Price (range) | EUR 2003 (1421-2789) | EUR 979 (653-1471) | |

Two advisories remain, as on the aluminium design: the front clear sheets bow 13 mm at 400 Pa
(8 mm target; a blocked inlet gives half that pressure), and the roof has many screws.

## What is different in the simulation

The frame, door, hose, stability and airflow solvers are the same code. For wood:

- Pine stiffness is 6000 MPa, the low end of class C18 rather than its mean, with a
  10 MPa design bending strength.
- Sheet screws are 4 mm in wood, with the Eurocode 5 slip formula. **Glue is not counted.**
- Extra checks: clear-sheet expansion, wood swelling against door gaps, foam against bowed
  doors, bending of door edges and the rear seam batten, screw depth and batten edge distance.
- PyNite, a separate solver, agrees with the bare frame within 0.01 %.

Problems found by the checks and fixed: the front sill bowed 12 mm under suction (now
bolted through the table twice), cover-strip screws came through the door frame (shorter
screws), and the clear sheets had no room to expand (8 mm holes).

## Assumed, not measured

Joint, hinge, catch and insert strength; screw limit (300 N); batten straightness (2 mm/m);
yearly wood moisture change (6 %); seam leakage; most prices. Shop listings for battens, 9 mm
plywood and polycarbonate were only used to set price ranges. Get quotes.

Not simulated: noise, dust escape, glue creep, long-term warping, fire and the table itself.
Plywood of 6 mm blocks less sound than 9 mm. Build and load one corner, and measure the real
battens, before buying everything.
