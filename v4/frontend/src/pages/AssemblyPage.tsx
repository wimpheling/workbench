import { For, Show, createEffect, createMemo, createSignal, onCleanup, onMount } from "solid-js";
import Viewport3D from "../components/Viewport3D";
import type { AssemblyStep, VariantEvaluation, VisualPart } from "../types";

export interface AssemblyPageProps {
  evaluation: VariantEvaluation;
}

interface StepMeta {
  stepNumber: number;
  shortTitle: string;
}

const STEP_META: StepMeta[] = [
  { stepNumber: 1, shortTitle: "Base Frame" },
  { stepNumber: 2, shortTitle: "Posts & Top Frame" },
  { stepNumber: 3, shortTitle: "Walls & Intake" },
  { stepNumber: 4, shortTitle: "Rear Electrical" },
  { stepNumber: 5, shortTitle: "Doors & Hardware" },
  { stepNumber: 6, shortTitle: "Roof & Hose Arm" },
  { stepNumber: 7, shortTitle: "Commissioning" },
];

const CHECKS_STORAGE_KEY = "workbench_v4_assembly_checks";

interface CheckItem {
  id: string;
  label: string;
}

interface GroupedPartRow {
  key: string;
  name: string;
  catalogId: string;
  category: string;
  sizeLabel: string;
  cutLengthMm: number | null;
  qty: number;
  hasStepCad: boolean;
  stepFile: string | null;
  partIds: string[];
  samplePart: VisualPart;
}

function loadAllChecks(): Record<string, Record<string, boolean>> {
  try {
    const raw = window.localStorage.getItem(CHECKS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object"
      ? (parsed as Record<string, Record<string, boolean>>)
      : {};
  } catch {
    return {};
  }
}

function saveAllChecks(map: Record<string, Record<string, boolean>>) {
  try {
    window.localStorage.setItem(CHECKS_STORAGE_KEY, JSON.stringify(map));
  } catch {
    // ignore storage errors
  }
}

// The order-grade design uses different hardware from the comparison concepts.
const ORDER_CHECKS: Record<number, string[]> = {
  1: [
    "Drop every slot nut the bottom rails need before closing the corners",
    "Match bottom-frame diagonals within 1.5 mm",
    "Put a 4 mm rigid pad under each table hold-down, then through-bolt it",
  ],
  4: [
    "Bolt the E-stop holder outside the back wall, rear-left, and test the reach from where you work",
    "Bolt the controller board on 10 mm spacers, then strap the case to it without drilling the case",
    "Fit the split grommet in the 50 mm cable hole beside the middle post",
  ],
  5: [
    "Set 2.4 mm blocks on all four pane edges and tape both faces before closing each door frame",
    "Hang the front and left doors on M8 countersunk screws with 6 mm gaps",
    "Fit the front and left stop strips so the doors cannot be sucked inward",
    "Rest the rear hatch on its ledge and close it with six star knobs",
  ],
  6: [
    "Fit one 430 mm hose arm only, with 850 mm of hose hanging from its tip",
    "Fit every roof screw: the roof braces the frame",
    "Confirm the 60 mm relief hole is open and unfiltered",
  ],
};

const PLYWOOD_CHECKS: Record<number, string[]> = {
  1: [
    "Measure several battens: this design needs 45 mm, give or take 0.5 mm",
    "Mask the glue strips, then varnish everything else twice: glue does not hold on varnish",
    "Match bottom-frame diagonals within 2 mm",
    "Bolt the front sill straight down through the table in two places",
  ],
  2: [
    "Stand the front header and roof beam on edge, 95 mm tall",
    "Glue, long screws and a steel angle at every main joint",
    "Check the diagonals of every face before the glue sets",
  ],
  3: [
    "Glue the sheets on bare wood and fit every wall screw: the sheets stop the frame leaning",
    "Glue the second layer inside the left wall, beside where you stand",
    "Confirm the 60 mm relief hole is open and unfiltered",
  ],
  4: [
    "Fix the E-stop holder and controller outside the back wall, with wide washers inside",
    "Test the E-stop reach from where you work",
  ],
  5: [
    "Glue the door frames on a flat surface and check they are not twisted",
    "Drill the clear sheets 8 mm so they can expand",
    "Hang the doors with a 3 mm gap: the front right and the near left ones open first",
    "Fit two turn buttons per door pair and check they cover the door edge by 25 mm",
    "Check the foam touches all the way round each door and rear panel",
  ],
  6: [
    "Fit one 430 mm hose arm only, with 850 mm of hose hanging from its tip",
    "Glue the roof and fit every screw: it braces the frame",
  ],
};

const DOUBLE_WALL_CHECKS: Record<number, string[]> = {
  3: [
    "Glue the second layer inside every fixed wall, over the whole face, and clamp it until dry",
    "Check the filter window and the 70 mm relief opening line up with the outer sheet",
  ],
  4: ["Drill through both layers and use bolts 6 mm longer"],
  5: ["Glue the second layer inside both rear panels and check they still lift off freely"],
};

function getWorkshopChecksForStep(step: number, ev: VariantEvaluation): CheckItem[] {
  const v = ev.design.variant;
  const wood = v.frame_profile === "pine-4545";
  const double = v.wall_material === "wood-6mm-double";
  const fixed = wood
    ? [...(PLYWOOD_CHECKS[step] ?? []), ...(double ? DOUBLE_WALL_CHECKS[step] ?? [] : [])]
    : ORDER_CHECKS[step];
  if (v.detail_level === "order" && fixed?.length) {
    return fixed.map((label, i) => ({ id: `${wood ? "w" : "o"}${step}-${i}`, label }));
  }
  switch (step) {
    case 1:
      return [
        { id: "s1-flat", label: "Confirm continuous supporting tabletop is flat and level" },
        {
          id: "s1-diag",
          label: `Dry-fit ${v.frame_profile} bottom perimeter rails and verify diagonals within ±1.5 mm`,
        },
        {
          id: "s1-gasket",
          label: v.include_base_gasket
            ? "Seat continuous EPDM base gasket cleanly beneath all 4 bottom rails"
            : "Verify clean bearing contact along full bottom perimeter frame",
        },
        {
          id: "s1-torque",
          label: `Torque bottom corner brackets (${v.joinery}) evenly without twisting rails`,
        },
      ];
    case 2:
      return [
        { id: "s2-plumb", label: "Erect all 7 vertical posts square and plumb on X and Y faces" },
        {
          id: "s2-header",
          label: `Verify upright orientation of front top header (${v.frame_profile}) before final torque`,
        },
        {
          id: "s2-roofbeam",
          label: "Bolt central roof beam & crossbars flush with the top roof bearing plane",
        },
        {
          id: "s2-brackets",
          label: "Torque upper corner brackets, midpost T-brackets & CJP3030L steel gussets",
        },
      ];
    case 3:
      return [
        {
          id: "s3-cutouts",
          label: "CNC/jigsaw 240×80 mm intake aperture (wall-right-rear) & Ø50 mm cable hole (wall-back-left) from panels.dxf",
        },
        {
          id: "s3-maze",
          label: "Mount TPU 95A intake flange gasket + 3-turn plywood acoustic maze lined with 15 mm foam",
        },
        {
          id: "s3-filter",
          label: "Fit inside-serviceable G4 filter cassette and verify unobstructed slide-out access",
        },
        {
          id: "s3-shear",
          label: v.include_shear_walls
            ? "Torque perimeter M6 wall screws into T-slot nuts to engage structural shear diaphragm"
            : "Seat fixed wall panels evenly against 2 mm EPDM perimeter gasket",
        },
      ];
    case 4:
      return [
        {
          id: "s4-ctrl",
          label: "Transfer Shapeoko 5 Pro controller hole pattern to wall-back-left with 12 mm plywood backing pads",
        },
        { id: "s4-grommet", label: "Seat Ø50 mm split TPU 95A cable grommet snugly into rear cable cutout" },
        {
          id: "s4-estop",
          label: "Mount 3D-printed E-STOP cradle within natural left-hand operator reach & verify cord slack",
        },
      ];
    case 5:
      return [
        {
          id: "s5-frames",
          label: `Assemble door frames with CJP3030L corner plates & FSP08 glazing rubber (${v.front_doors})`,
        },
        {
          id: "s5-mount",
          label:
            v.side_access === "sliding-exterior"
              ? "Bolt exterior top/bottom sliding tracks to outer T-slots & hang framed sliding doors (zero Lexan holes)"
              : v.side_access === "lift-off-framed" || v.side_access === "lift-off-vhb"
                ? "Fit bottom drop-in U-channels & verify clean lift-off clearance on left-rear and back-right"
                : `Hang front & side/rear doors on ${v.hinge_class} hinges using 2 mm reveal shims`,
        },
        {
          id: "s5-travel",
          label: "Cycle every door through full opening travel and confirm zero binding or hinge sag",
        },
        {
          id: "s5-latches",
          label: "Check magnetic catches / GN 115 quarter-turn latches engage cleanly with uniform gasket compression",
        },
      ];
    case 6:
      return [
        {
          id: "s6-boom",
          label:
            v.hose_system === "overhead-boom"
              ? "Bolt 160×160×5 mm aluminium adapter plate across both T-slots of central roof beam + steel turntable swivel"
              : v.hose_system === "xy-trolley"
                ? "Align parallel overhead XY trolley Y-rails and check low-friction bridge travel"
                : "Verify overhead dust-hose routing clearance above router carriage",
        },
        {
          id: "s6-bulkhead",
          label: "Cut Ø64 mm roof exhaust aperture from panels.dxf, seat TPU 95A gasket, PETG bulkhead & 90° swept elbow",
        },
        {
          id: "s6-roof",
          label: `Seat roof deck (${v.roof_style}) on perimeter seal and secure GN 851 toggle clamps / roof bolts`,
        },
        {
          id: "s6-clear",
          label: `Confirm ≥${ev.design.hose.bulkhead_beam_clearance_mm ?? 20} mm clearance between bulkhead collar and metal roof beams`,
        },
      ];
    case 7:
    default:
      return [
        {
          id: "s7-machine",
          label: "Position Shapeoko 5 Pro 4×4 centered in clear envelope; verify gantry clears walls & door hardware",
        },
        {
          id: "s7-dryrun",
          label: "Jog full 4×4 XY corners at Z-home with vacuum OFF; confirm zero hose kink, snag, or roof rub",
        },
        {
          id: "s7-vacuum",
          label: "Run Nilfisk AERO 21-21 PC ON and verify steady inward makeup airflow at right-wall acoustic inlet",
        },
        {
          id: "s7-safety",
          label: "Test E-STOP reach, rapid jog deceleration stability, and smooth door latching during vacuum operation",
        },
      ];
  }
}

function formatPartDimensions(part: VisualPart): { sizeLabel: string; cutLengthMm: number | null } {
  const sorted = [...part.size_mm].sort((a, b) => b - a);
  const longest = Math.round(sorted[0]);
  const mid = Math.round(sorted[1]);
  const min = Math.round(sorted[2]);
  if (part.category === "extrusion" || part.category === "timber") {
    return {
      sizeLabel: `${longest} mm cut (${mid}×${min})`,
      cutLengthMm: longest,
    };
  }
  if (part.shape === "cylinder") {
    return {
      sizeLabel: `Ø${Math.round(part.size_mm[0])} × ${Math.round(part.size_mm[2])} mm`,
      cutLengthMm: null,
    };
  }
  return {
    sizeLabel: `${longest} × ${mid} × ${min} mm`,
    cutLengthMm: null,
  };
}

function groupPartsForStep(parts: VisualPart[], step: number): GroupedPartRow[] {
  const stepParts = parts.filter((p) => (p.assembly_step ?? 1) === step);
  const map = new Map<string, GroupedPartRow>();

  for (const p of stepParts) {
    const { sizeLabel, cutLengthMm } = formatPartDimensions(p);
    // Normalize corner/index suffixes like "(FL)" or "(FR-B)" slightly only if identical name,
    // keeping explicit grouping by (name, catalog_id, sizeLabel) as specified.
    const catId = p.catalog_id ?? "—";
    const key = `${p.name}||${catId}||${sizeLabel}`;
    const existing = map.get(key);
    if (existing) {
      existing.qty += 1;
      existing.partIds.push(p.id);
    } else {
      map.set(key, {
        key,
        name: p.name,
        catalogId: catId,
        category: p.category,
        sizeLabel,
        cutLengthMm,
        qty: 1,
        hasStepCad: Boolean(p.step_source_file),
        stepFile: p.step_source_file ? p.step_source_file.split("/").pop() ?? null : null,
        partIds: [p.id],
        samplePart: p,
      });
    }
  }

  return Array.from(map.values()).sort((a, b) => {
    const order: Record<string, number> = {
      extrusion: 0,
      timber: 0,
      panel: 1,
      glazing: 2,
      hose: 3,
      airflow: 4,
      electrical: 5,
      printed: 6,
      hardware: 7,
      reference: 8,
    };
    const oa = order[a.category] ?? 9;
    const ob = order[b.category] ?? 9;
    if (oa !== ob) return oa - ob;
    return b.qty - a.qty || a.name.localeCompare(b.name);
  });
}

export default function AssemblyPage(props: AssemblyPageProps) {
  const [currentStep, setCurrentStep] = createSignal(1);
  const [stepDropIn, setStepDropIn] = createSignal(0);
  const [animatingDropIn, setAnimatingDropIn] = createSignal(false);
  const [dimPreviousSteps, setDimPreviousSteps] = createSignal(true);
  const [autoCamera, setAutoCamera] = createSignal(true);
  const [showRoof, setShowRoof] = createSignal(true);
  const [cameraPreset, setCameraPreset] = createSignal<{ id: string; seq: number }>({
    id: "step-1",
    seq: 1,
  });

  // Selection & table row highlight
  const [selectedPart, setSelectedPart] = createSignal<VisualPart | null>(null);
  const [highlightedGroupKey, setHighlightedGroupKey] = createSignal<string | null>(null);

  // Step 5 doors open test & Step 6/7 hose sweep animation
  const [doorsOpenTest, setDoorsOpenTest] = createSignal(false);
  const [doorAngles, setDoorAngles] = createSignal<Record<string, number>>({});
  const [doorSecondaryAngles, setDoorSecondaryAngles] = createSignal<Record<string, number>>({});
  const [playingHose, setPlayingHose] = createSignal(false);
  const [hoseFrameIdx, setHoseFrameIdx] = createSignal(0);

  // Persisted workshop checks per variant
  const [allChecks, setAllChecks] = createSignal<Record<string, Record<string, boolean>>>(
    loadAllChecks()
  );

  let dropRafId = 0;
  let doorAnimRafId = 0;
  let hoseTimer: number | undefined;

  function stopDropAnimation() {
    if (dropRafId) cancelAnimationFrame(dropRafId);
    dropRafId = 0;
    setAnimatingDropIn(false);
  }

  function stopDoorAnimation() {
    if (doorAnimRafId) cancelAnimationFrame(doorAnimRafId);
    doorAnimRafId = 0;
  }

  function stopHoseAnimation() {
    if (hoseTimer) window.clearInterval(hoseTimer);
    hoseTimer = undefined;
    setPlayingHose(false);
  }

  onCleanup(() => {
    stopDropAnimation();
    stopDoorAnimation();
    stopHoseAnimation();
  });

  // Reset transient state when switching variants
  createEffect(() => {
    void props.evaluation.design.revision;
    stopDropAnimation();
    stopDoorAnimation();
    stopHoseAnimation();
    setSelectedPart(null);
    setHighlightedGroupKey(null);
    setDoorsOpenTest(false);
    setDoorAngles({});
    setDoorSecondaryAngles({});
    setHoseFrameIdx(0);
    setShowRoof(true);
  });

  // Auto-focus camera & reset step-specific state when changing steps
  createEffect(() => {
    const step = currentStep();
    stopDropAnimation();
    setStepDropIn(0);
    setSelectedPart(null);
    setHighlightedGroupKey(null);

    if (step !== 5 && doorsOpenTest()) {
      stopDoorAnimation();
      setDoorsOpenTest(false);
      setDoorAngles({});
      setDoorSecondaryAngles({});
    }
    if (step < 6 && playingHose()) {
      stopHoseAnimation();
    }
    if (step < 6) {
      setShowRoof(true);
    }
    if (autoCamera()) {
      setCameraPreset({ id: `step-${step}`, seq: Date.now() });
    }
  });

  // Keyboard ArrowLeft / ArrowRight navigation
  onMount(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
      if (tag === "input" || tag === "select" || tag === "textarea") return;
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        setCurrentStep((s) => Math.max(1, s - 1));
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        setCurrentStep((s) => Math.min(7, s + 1));
      }
    };
    window.addEventListener("keydown", onKeyDown);
    onCleanup(() => window.removeEventListener("keydown", onKeyDown));
  });

  const variantId = createMemo(() => props.evaluation.design.variant.id);

  const variantChecks = createMemo(() => allChecks()[variantId()] ?? {});

  function toggleCheck(checkId: string) {
    const vid = variantId();
    setAllChecks((prev) => {
      const current = { ...(prev[vid] ?? {}) };
      current[checkId] = !current[checkId];
      const next = { ...prev, [vid]: current };
      saveAllChecks(next);
      return next;
    });
  }

  function toggleAllChecksForCurrentStep() {
    const vid = variantId();
    const items = currentChecks();
    const checks = variantChecks();
    const allDone = items.every((c) => Boolean(checks[c.id]));
    setAllChecks((prev) => {
      const current = { ...(prev[vid] ?? {}) };
      for (const item of items) {
        current[item.id] = !allDone;
      }
      const next = { ...prev, [vid]: current };
      saveAllChecks(next);
      return next;
    });
  }

  function isStepComplete(stepNum: number): boolean {
    const items = getWorkshopChecksForStep(stepNum, props.evaluation);
    const checks = variantChecks();
    return items.length > 0 && items.every((c) => Boolean(checks[c.id]));
  }

  const totalChecklistStats = createMemo(() => {
    const checks = variantChecks();
    let done = 0;
    let total = 0;
    let stepsDone = 0;
    for (let s = 1; s <= 7; s++) {
      const items = getWorkshopChecksForStep(s, props.evaluation);
      total += items.length;
      const stepDoneCount = items.filter((c) => Boolean(checks[c.id])).length;
      done += stepDoneCount;
      if (items.length > 0 && stepDoneCount === items.length) stepsDone += 1;
    }
    return { done, total, stepsDone };
  });

  const activeAssemblyStep = createMemo<AssemblyStep>(() => {
    const s = currentStep();
    const found = props.evaluation.bom.assembly_steps.find((st) => st.step_number === s);
    if (found) return found;
    return {
      step_number: s,
      title: STEP_META[s - 1]?.shortTitle ?? `Step ${s}`,
      estimated_minutes: 30,
      people_required: 1,
      tools: ["5 mm hex key"],
      details: "Follow assembly sequence and confirm alignment before final torque.",
    };
  });

  const currentChecks = createMemo(() => getWorkshopChecksForStep(currentStep(), props.evaluation));

  const groupedParts = createMemo(() =>
    groupPartsForStep(props.evaluation.design.visual_parts, currentStep())
  );

  const stepPartCounts = createMemo(() => {
    const s = currentStep();
    const parts = props.evaluation.design.visual_parts;
    const inStep = parts.filter((p) => (p.assembly_step ?? 1) === s).length;
    const cumulative = parts.filter((p) =>
      p.category === "reference" ? s === 7 : (p.assembly_step ?? 1) <= s
    ).length;
    return { inStep, cumulative };
  });

  const highlightedPartIds = createMemo(() => {
    const key = highlightedGroupKey();
    if (!key) return [];
    const row = groupedParts().find((r) => r.key === key);
    return row ? row.partIds : [];
  });

  const currentHoseFrame = createMemo(() => {
    const frames = props.evaluation.mujoco.hose_test.frames;
    if (!frames.length) return undefined;
    return frames[hoseFrameIdx() % frames.length];
  });

  function toggleDropInAnimation() {
    if (animatingDropIn()) {
      stopDropAnimation();
      return;
    }
    setAnimatingDropIn(true);
    const startTime = performance.now();
    const dropDurationMs = 1500;
    const pauseSeatedMs = 750;
    const riseDurationMs = 550;
    const cycleMs = dropDurationMs + pauseSeatedMs + riseDurationMs;

    const tick = (now: number) => {
      const elapsed = (now - startTime) % cycleMs;
      if (elapsed < dropDurationMs) {
        // Smooth drop-in from 100% exploded -> 0% seated
        const t = elapsed / dropDurationMs;
        const ease = 1 - Math.pow(1 - t, 3);
        setStepDropIn(1 - ease);
      } else if (elapsed < dropDurationMs + pauseSeatedMs) {
        setStepDropIn(0);
      } else {
        const t = (elapsed - dropDurationMs - pauseSeatedMs) / riseDurationMs;
        const ease = t * t * (3 - 2 * t);
        setStepDropIn(ease);
      }
      dropRafId = requestAnimationFrame(tick);
    };
    setStepDropIn(1);
    dropRafId = requestAnimationFrame(tick);
  }

  function toggleTestOpenDoors() {
    stopDoorAnimation();
    const targetOpen = !doorsOpenTest();
    setDoorsOpenTest(targetOpen);
    const doors = props.evaluation.design.doors;
    const startAngles = { ...doorAngles() };
    const startTime = performance.now();
    const durationMs = 520;

    const tick = (now: number) => {
      const t = Math.min(1, (now - startTime) / durationMs);
      const ease = 1 - Math.pow(1 - t, 3);
      const nextPrimary: Record<string, number> = {};
      const nextSecondary: Record<string, number> = {};
      for (const d of doors) {
        const isPct =
          d.mechanism === "lift-off-framed" ||
          d.mechanism === "lift-off-vhb" ||
                d.mechanism === "lift-off-hatch" ||
          d.mechanism === "sliding-exterior";
        const maxVal = isPct ? 100 : d.open_angle_deg;
        const from = startAngles[d.id] ?? 0;
        const to = targetOpen ? maxVal : 0;
        const val = from + (to - from) * ease;
        nextPrimary[d.id] = val;
        nextSecondary[d.id] = -1.9 * val;
      }
      setDoorAngles(nextPrimary);
      setDoorSecondaryAngles(nextSecondary);
      if (t < 1) {
        doorAnimRafId = requestAnimationFrame(tick);
      } else {
        doorAnimRafId = 0;
      }
    };
    doorAnimRafId = requestAnimationFrame(tick);
  }

  function toggleHoseSweep() {
    if (playingHose()) {
      stopHoseAnimation();
      return;
    }
    const frames = props.evaluation.mujoco.hose_test.frames;
    if (!frames.length) return;
    setPlayingHose(true);
    hoseTimer = window.setInterval(() => {
      setHoseFrameIdx((prev) => (prev + 1) % frames.length);
    }, 105);
  }

  function handleSelectRow(row: GroupedPartRow) {
    if (highlightedGroupKey() === row.key) {
      setHighlightedGroupKey(null);
      setSelectedPart(null);
    } else {
      setHighlightedGroupKey(row.key);
      setSelectedPart(row.samplePart);
    }
  }

  function handlePickPart(part: VisualPart | null) {
    setSelectedPart(part);
    if (!part) {
      setHighlightedGroupKey(null);
      return;
    }
    const match = groupedParts().find((r) => r.partIds.includes(part.id));
    setHighlightedGroupKey(match ? match.key : null);
  }

  const totalBuildMinutes = createMemo(() =>
    props.evaluation.bom.assembly_steps.reduce((acc, s) => acc + s.estimated_minutes, 0)
  );

  return (
    <div class="assembly-studio">
      {/* Top Step Timeline Bar */}
      <div class="assembly-timeline-card no-print">
        <div class="assembly-timeline-top">
          <div class="assembly-timeline-title">
            <span class="pill info">Interactive 3D Assembly Studio</span>
            <strong>{props.evaluation.design.variant.name}</strong>
            <span class="mono" style={{ "font-size": "11px", color: "var(--muted)" }}>
              ~{(totalBuildMinutes() / 60).toFixed(1)} h est. · {totalChecklistStats().done}/
              {totalChecklistStats().total} checks done
            </span>
          </div>
          <div style={{ display: "flex", gap: "6px", "align-items": "center" }}>
            <button
              class="btn"
              disabled={currentStep() <= 1}
              onClick={() => setCurrentStep((s) => Math.max(1, s - 1))}
            >
              ← Prev
            </button>
            <button
              class="btn primary"
              disabled={currentStep() >= 7}
              onClick={() => setCurrentStep((s) => Math.min(7, s + 1))}
            >
              Next →
            </button>
          </div>
        </div>

        {/* Step Pills */}
        <div class="step-pills-row" role="tablist" aria-label="Assembly steps">
          <For each={STEP_META}>
            {(meta) => {
              const complete = () => isStepComplete(meta.stepNumber);
              const active = () => currentStep() === meta.stepNumber;
              const passed = () => meta.stepNumber < currentStep();
              return (
                <button
                  role="tab"
                  aria-selected={active()}
                  class={`step-pill ${active() ? "active" : ""} ${complete() ? "complete" : ""} ${passed() ? "passed" : ""}`}
                  onClick={() => setCurrentStep(meta.stepNumber)}
                >
                  <span class="step-pill-num">
                    {complete() ? "✓" : meta.stepNumber}
                  </span>
                  <span class="step-pill-label">{meta.shortTitle}</span>
                </button>
              );
            }}
          </For>
        </div>

        {/* Progress Bar */}
        <div class="assembly-progress-track">
          <div
            class="assembly-progress-fill"
            style={{ width: `${(currentStep() / 7) * 100}%` }}
          />
        </div>
      </div>

      {/* Main Two-Column Studio Workspace */}
      <div class="assembly-workspace no-print">
        {/* Left: Main 3D Stage */}
        <div class="viewport-card assembly-viewport-card">
          <Viewport3D
            evaluation={props.evaluation}
            doorAnglesDeg={doorAngles()}
            doorSecondaryAnglesDeg={doorSecondaryAngles()}
            showRoof={showRoof()}
            showWalls={true}
            showHardware={true}
            showMachine={currentStep() === 7}
            showFeaOverlay={false}
            feaScale={45}
            modalPhase={0}
            explodeFactor={0}
            stabilityTiltDeg={0}
            hoseFrame={currentHoseFrame()}
            showHose={currentStep() >= 6}
            cameraPreset={cameraPreset()}
            selectedPartId={selectedPart()?.id ?? null}
            highlightedPartIds={highlightedPartIds()}
            onSelectPart={handlePickPart}
            assemblyStep={currentStep()}
            stepDropIn={stepDropIn()}
            dimPreviousSteps={dimPreviousSteps()}
          />

          {/* Top Floating HUD */}
          <div class="viewport-hud-top">
            <div class="hud-group">
              <button
                class={`btn ${autoCamera() ? "active" : ""}`}
                onClick={() => setAutoCamera((v) => !v)}
                title="Automatically glide camera to each step's best angle"
              >
                Auto-Cam
              </button>
              <button
                class="btn"
                onClick={() =>
                  setCameraPreset({ id: `step-${currentStep()}`, seq: Date.now() })
                }
                title="Re-focus camera on current assembly step"
              >
                Focus Step {currentStep()}
              </button>
              {(["iso", "front", "left", "back", "top"] as const).map((cam) => (
                <button
                  class="btn"
                  onClick={() => setCameraPreset({ id: cam, seq: Date.now() })}
                >
                  {cam.toUpperCase()}
                </button>
              ))}
            </div>

            <div class="hud-group">
              <button
                class={`btn ${dimPreviousSteps() ? "active" : ""}`}
                onClick={() => setDimPreviousSteps((v) => !v)}
              >
                Dim Previous Steps
              </button>

              <Show when={currentStep() === 5}>
                <button
                  class={`btn ${doorsOpenTest() ? "primary" : ""}`}
                  onClick={toggleTestOpenDoors}
                >
                  {doorsOpenTest() ? "Close Doors" : "Test Open Doors"}
                </button>
              </Show>

              <Show when={currentStep() >= 6}>
                <button
                  class={`btn ${playingHose() ? "primary" : ""}`}
                  onClick={toggleHoseSweep}
                >
                  {playingHose() ? "Stop Hose Sweep" : "Play Hose Sweep"}
                </button>
                <button
                  class={`btn ${showRoof() ? "active" : ""}`}
                  onClick={() => setShowRoof((v) => !v)}
                  title="Toggle roof panels to inspect underside swivel & hose arm"
                >
                  {showRoof() ? "Roof Shown" : "Roof Hidden"}
                </button>
              </Show>
            </div>
          </div>

          {/* Floating Part Inspector */}
          <Show when={selectedPart()}>
            {(part) => {
              const dimInfo = () => formatPartDimensions(part());
              return (
                <div class="part-inspector">
                  <div
                    style={{
                      display: "flex",
                      "justify-content": "space-between",
                      gap: "8px",
                      "align-items": "center",
                    }}
                  >
                    <strong>{part().name}</strong>
                    <button
                      class="btn"
                      style={{ padding: "2px 7px" }}
                      onClick={() => {
                        setSelectedPart(null);
                        setHighlightedGroupKey(null);
                      }}
                    >
                      ×
                    </button>
                  </div>
                  <div
                    class="mono"
                    style={{ "font-size": "11px", color: "var(--muted)", "margin-top": "4px" }}
                  >
                    {part().id} · SKU {part().catalog_id ?? "—"} · {dimInfo().sizeLabel} ·{" "}
                    {part().mass_kg} kg
                  </div>
                  <div
                    style={{
                      display: "flex",
                      gap: "6px",
                      "margin-top": "6px",
                      "align-items": "center",
                      "flex-wrap": "wrap",
                    }}
                  >
                    <span class="pill info">Step {part().assembly_step ?? 1}</span>
                    <span
                      class={`pill ${part().provenance === "verified-spec" ? "pass" : part().provenance === "datasheet-estimate" ? "info" : "warn"}`}
                    >
                      {part().provenance}
                    </span>
                    <Show when={part().step_source_file}>
                      <span class="pill pass" title={part().step_source_file ?? ""}>
                        STEP CAD: {part().step_source_file?.split("/").pop()}
                      </span>
                    </Show>
                  </div>
                </div>
              );
            }}
          </Show>

          {/* Bottom Floating Drop-In Animation HUD */}
          <div class="viewport-hud-bottom assembly-dropin-hud">
            <div style={{ display: "flex", "align-items": "center", gap: "10px", flex: "1 1 320px" }}>
              <button
                class={`btn ${animatingDropIn() ? "primary" : ""}`}
                onClick={toggleDropInAnimation}
              >
                {animatingDropIn() ? "Pause Drop-In" : "▶ Animate Step"}
              </button>

              <div class="dropin-slider-wrap">
                <span class="dropin-label">0% seated</span>
                <input
                  type="range"
                  aria-label="Step insertion drop-in slider"
                  min="0"
                  max="100"
                  value={Math.round(stepDropIn() * 100)}
                  onInput={(e) => {
                    stopDropAnimation();
                    setStepDropIn(Number(e.currentTarget.value) / 100);
                  }}
                />
                <span class="dropin-label">100% exploded</span>
                <span class="mono dropin-pct">{Math.round(stepDropIn() * 100)}%</span>
              </div>
            </div>

            <div style={{ display: "flex", "align-items": "center", gap: "8px" }}>
              <span class="pill info">
                +{stepPartCounts().inStep} part{stepPartCounts().inStep === 1 ? "" : "s"} in Step{" "}
                {currentStep()}
              </span>
              <span class="mono" style={{ "font-size": "11px", color: "var(--muted)" }}>
                {stepPartCounts().cumulative} shown · ← / → keys
              </span>
            </div>
          </div>
        </div>

        {/* Right: Workshop Step Card */}
        <div class="panel-stack assembly-right-rail">
          {/* Step Overview & Instructions */}
          <div class="card">
            <div class="card-header" style={{ "align-items": "flex-start" }}>
              <div>
                <div style={{ display: "flex", gap: "6px", "align-items": "center", "margin-bottom": "6px", "flex-wrap": "wrap" }}>
                  <span class="pill info">Step {currentStep()} of 7</span>
                  <span class="pill purple">~{activeAssemblyStep().estimated_minutes} min</span>
                  <span class="pill warn">
                    {activeAssemblyStep().people_required}{" "}
                    {activeAssemblyStep().people_required === 1 ? "person" : "people"}
                  </span>
                </div>
                <h2 class="assembly-step-heading">{activeAssemblyStep().title}</h2>
              </div>
              <button
                class="btn"
                onClick={() => window.print()}
                title="Print clean workshop assembly guide"
              >
                Print Guide
              </button>
            </div>

            <p class="assembly-step-details">{activeAssemblyStep().details}</p>

            {/* Tool Chips */}
            <div style={{ "margin-top": "10px" }}>
              <div class="assembly-sublabel">Tools Required</div>
              <div class="tool-chips">
                <For each={activeAssemblyStep().tools}>
                  {(tool) => <span class="tool-chip">{tool}</span>}
                </For>
              </div>
            </div>
          </div>

          {/* Interactive Workshop Checklist */}
          <div class="card">
            <div class="card-header">
              <h3 class="card-title">
                Workshop Checklist (
                {currentChecks().filter((c) => Boolean(variantChecks()[c.id])).length}/
                {currentChecks().length})
              </h3>
              <button
                class="btn"
                style={{ padding: "3px 9px", "font-size": "11px" }}
                onClick={toggleAllChecksForCurrentStep}
              >
                {isStepComplete(currentStep()) ? "Uncheck All" : "Check All"}
              </button>
            </div>

            <div class="checklist-items">
              <For each={currentChecks()}>
                {(item) => {
                  const checked = () => Boolean(variantChecks()[item.id]);
                  return (
                    <label class={`checklist-row ${checked() ? "checked" : ""}`}>
                      <input
                        type="checkbox"
                        checked={checked()}
                        onChange={() => toggleCheck(item.id)}
                      />
                      <span>{item.label}</span>
                    </label>
                  );
                }}
              </For>
            </div>
          </div>

          {/* Parts Needed in Step N */}
          <div class="card">
            <div class="card-header">
              <h3 class="card-title">
                Parts Needed in Step {currentStep()} ({groupedParts().length} groups ·{" "}
                {stepPartCounts().inStep} pcs)
              </h3>
              <Show when={highlightedGroupKey()}>
                <button
                  class="btn"
                  style={{ padding: "2px 8px", "font-size": "11px" }}
                  onClick={() => {
                    setHighlightedGroupKey(null);
                    setSelectedPart(null);
                  }}
                >
                  Clear Highlight
                </button>
              </Show>
            </div>

            <Show
              when={groupedParts().length > 0}
              fallback={
                <p style={{ margin: 0, "font-size": "12px", color: "var(--muted)" }}>
                  No new physical components in this commissioning step.
                </p>
              }
            >
              <div class="table-scroll assembly-parts-table-wrap">
                <table class="assembly-parts-table">
                  <thead>
                    <tr>
                      <th class="num">Qty</th>
                      <th>Part / Cut Size</th>
                      <th>SKU</th>
                      <th>CAD</th>
                    </tr>
                  </thead>
                  <tbody>
                    <For each={groupedParts()}>
                      {(row) => {
                        const isSelected = () => highlightedGroupKey() === row.key;
                        return (
                          <tr
                            class={`clickable-row ${isSelected() ? "selected-row" : ""}`}
                            onClick={() => handleSelectRow(row)}
                          >
                            <td class="num">
                              <strong>{row.qty}×</strong>
                            </td>
                            <td>
                              <div class="assembly-part-name">{row.name}</div>
                              <div class="mono assembly-part-size">{row.sizeLabel}</div>
                            </td>
                            <td class="mono" style={{ "font-size": "11px", color: "var(--muted)" }}>
                              {row.catalogId}
                            </td>
                            <td>
                              <Show
                                when={row.hasStepCad}
                                fallback={
                                  <span class="mono" style={{ "font-size": "10px", color: "var(--muted)" }}>
                                    —
                                  </span>
                                }
                              >
                                <span class="pill pass" title={row.stepFile ?? "Vendor STEP CAD"}>
                                  STEP
                                </span>
                              </Show>
                            </td>
                          </tr>
                        );
                      }}
                    </For>
                  </tbody>
                </table>
              </div>
            </Show>

            <Show when={currentStep() === 7}>
              <div class="assembly-note-box">
                Live overhead hose arm & Nilfisk dust hose sweep are active in 3D — click{" "}
                <strong>Play Hose Sweep</strong> above to verify full 4×4 XY dry-run travel.
              </div>
            </Show>
          </div>
        </div>
      </div>

      {/* Print-Only Complete 7-Step Workshop Guide */}
      <div class="print-only-guide">
        <h1>Workbench Enclosure V4 — Workshop Assembly Guide</h1>
        <p class="print-meta">
          Variant: <strong>{props.evaluation.design.variant.name}</strong> (
          {props.evaluation.design.variant.id}) · Clear Envelope:{" "}
          {props.evaluation.design.variant.dimensions.width_mm} ×{" "}
          {props.evaluation.design.variant.dimensions.depth_mm} ×{" "}
          {props.evaluation.design.variant.dimensions.height_mm} mm · Mass:{" "}
          {props.evaluation.design.total_mass_kg} kg · Est. Build:{" "}
          {(totalBuildMinutes() / 60).toFixed(1)} h
        </p>

        <For each={props.evaluation.bom.assembly_steps}>
          {(step) => {
            const parts = groupPartsForStep(
              props.evaluation.design.visual_parts,
              step.step_number
            );
            const checks = getWorkshopChecksForStep(step.step_number, props.evaluation);
            return (
              <section class="print-step-block">
                <h2>
                  Step {step.step_number}: {step.title} (~{step.estimated_minutes} min ·{" "}
                  {step.people_required}p)
                </h2>
                <p>
                  <strong>Tools:</strong> {step.tools.join(", ")}
                </p>
                <p>{step.details}</p>

                <ul class="print-checklist">
                  <For each={checks}>
                    {(c) => (
                      <li>
                        [{variantChecks()[c.id] ? "x" : " "}] {c.label}
                      </li>
                    )}
                  </For>
                </ul>

                <Show when={parts.length > 0}>
                  <table class="print-parts-table">
                    <thead>
                      <tr>
                        <th>Qty</th>
                        <th>Part</th>
                        <th>Cut / Size</th>
                        <th>SKU</th>
                      </tr>
                    </thead>
                    <tbody>
                      <For each={parts}>
                        {(r) => (
                          <tr>
                            <td>{r.qty}×</td>
                            <td>{r.name}</td>
                            <td>{r.sizeLabel}</td>
                            <td>{r.catalogId}</td>
                          </tr>
                        )}
                      </For>
                    </tbody>
                  </table>
                </Show>
              </section>
            );
          }}
        </For>
      </div>
    </div>
  );
}
