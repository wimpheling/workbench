import { For, Show, createEffect, createMemo, createSignal, onCleanup } from "solid-js";
import Viewport3D from "../components/Viewport3D";
import OrderGate from "../components/OrderGate";
import type { VariantEvaluation, VisualPart } from "../types";

export interface PreviewPageProps {
  evaluations: VariantEvaluation[];
  selectedId: string;
  onSelectVariant: (id: string) => void;
  recommendedId: string;
  busy: boolean;
  onMeasure: (values: Record<string, number>) => void;
}

export default function PreviewPage(props: PreviewPageProps) {
  const activeEval = createMemo(
    () =>
      props.evaluations.find((e) => e.design.variant.id === props.selectedId) ??
      props.evaluations[0]
  );

  // Viewport layer, explode & picking state
  const [showRoof, setShowRoof] = createSignal(true);
  const [showWalls, setShowWalls] = createSignal(true);
  const [showHardware, setShowHardware] = createSignal(true);
  const [showMachine, setShowMachine] = createSignal(true);
  const [showHose, setShowHose] = createSignal(true);
  const [explodeFactor, setExplodeFactor] = createSignal(0);
  const [selectedPart, setSelectedPart] = createSignal<VisualPart | null>(null);
  const [cameraPreset, setCameraPreset] = createSignal<{ id: string; seq: number }>({
    id: "iso",
    seq: 0,
  });

  // FEA & Modal state
  const [showFeaOverlay, setShowFeaOverlay] = createSignal(false);
  const [selectedLoadCaseId, setSelectedLoadCaseId] = createSignal("lateral-racking-conservative");
  const [feaScale, setFeaScale] = createSignal(45);
  const [playingModal, setPlayingModal] = createSignal(false);
  const [modalPhase, setModalPhase] = createSignal(0);

  // Door, Hose & Stability animation state
  const [doorAngles, setDoorAngles] = createSignal<Record<string, number>>({});
  const [doorSecondaryAngles, setDoorSecondaryAngles] = createSignal<Record<string, number>>({});
  const [playingDoors, setPlayingDoors] = createSignal(false);
  const [playingHose, setPlayingHose] = createSignal(false);
  const [playingStability, setPlayingStability] = createSignal(false);
  const [hoseFrameIdx, setHoseFrameIdx] = createSignal(0);
  const [stabilityTiltDeg, setStabilityTiltDeg] = createSignal(0);
  const [invFilter, setInvFilter] = createSignal<"all" | "fail" | "hard">("all");

  let animTimer: number | undefined;

  function stopAnimations() {
    if (animTimer) window.clearInterval(animTimer);
    animTimer = undefined;
    setPlayingDoors(false);
    setPlayingHose(false);
    setPlayingModal(false);
    setPlayingStability(false);
    setStabilityTiltDeg(0);
  }

  onCleanup(stopAnimations);

  createEffect(() => {
    void activeEval().design.revision;
    stopAnimations();
    setDoorAngles({});
    setDoorSecondaryAngles({});
    setHoseFrameIdx(0);
    setSelectedPart(null);
  });

  const activeLoadCase = createMemo(() => {
    const cases = activeEval().fea.load_cases;
    return cases.find((c) => c.id === selectedLoadCaseId()) ?? cases[0];
  });

  const activeModalMode = createMemo(() => {
    if (!playingModal()) return null;
    return activeEval().fea.modal_modes[0] ?? null;
  });

  const currentHoseFrame = createMemo(() => {
    const frames = activeEval().mujoco.hose_test.frames;
    if (!frames.length) return undefined;
    return frames[hoseFrameIdx() % frames.length];
  });

  const filteredInvariants = createMemo(() => {
    const list = activeEval().invariants;
    if (invFilter() === "fail") return list.filter((i) => i.status !== "pass");
    if (invFilter() === "hard") return list.filter((i) => i.severity === "hard");
    return list;
  });

  function toggleDoorAnimation() {
    if (playingDoors()) {
      stopAnimations();
      return;
    }
    stopAnimations();
    const frames = activeEval().mujoco.door_playback_frames;
    if (!frames.length) return;
    setPlayingDoors(true);
    let idx = 0;
    let dir = 1;
    animTimer = window.setInterval(() => {
      const f = frames[idx];
      setDoorAngles({ ...f.door_angles_deg });
      setDoorSecondaryAngles({ ...f.door_secondary_angles_deg });
      idx += dir;
      if (idx >= frames.length - 1) dir = -1;
      else if (idx <= 0) dir = 1;
    }, 85);
  }

  function toggleHoseAnimation() {
    if (playingHose()) {
      stopAnimations();
      return;
    }
    stopAnimations();
    setShowHose(true);
    const frames = activeEval().mujoco.hose_test.frames;
    if (!frames.length) return;
    setPlayingHose(true);
    animTimer = window.setInterval(() => {
      setHoseFrameIdx((prev) => (prev + 1) % frames.length);
    }, 105);
  }

  function toggleModalAnimation() {
    if (playingModal()) {
      stopAnimations();
      return;
    }
    stopAnimations();
    setPlayingModal(true);
    animTimer = window.setInterval(() => {
      setModalPhase((p) => (p + 0.28) % (Math.PI * 2));
    }, 45);
  }

  function toggleStabilityAnimation() {
    if (playingStability()) {
      stopAnimations();
      return;
    }
    stopAnimations();
    const frames = activeEval().mujoco.stability_test.stability_frames;
    if (!frames.length) return;
    setPlayingStability(true);
    let idx = 0;
    animTimer = window.setInterval(() => {
      setStabilityTiltDeg(frames[idx].frame_tilt_deg);
      idx = (idx + 1) % frames.length;
    }, 85);
  }

  function setSingleDoor(doorId: string, deg: number) {
    stopAnimations();
    setDoorAngles((prev) => ({ ...prev, [doorId]: deg }));
    setDoorSecondaryAngles((prev) => ({ ...prev, [doorId]: -1.9 * deg }));
  }

  function triggerFeaTest(loadCaseId: string) {
    stopAnimations();
    setSelectedLoadCaseId(loadCaseId);
    setShowFeaOverlay(true);
    if (
      loadCaseId === "doors-open-cantilever-conservative" ||
      loadCaseId === "door-handle-abuse-100n"
    ) {
      const opened: Record<string, number> = {};
      for (const d of activeEval().design.doors) {
        opened[d.id] = d.mechanism === "swing" || d.mechanism === "bifold-track" ? d.open_angle_deg : 0;
      }
      setDoorAngles(opened);
    }
  }

  const selectedBeamUtil = createMemo(() => {
    const p = selectedPart();
    if (!p) return null;
    const u = activeLoadCase().beam_utilizations[p.id];
    return typeof u === "number" ? u : null;
  });

  return (
    <div class="preview-grid">
      {/* Left: Interactive 3D Viewport */}
      <div class="viewport-card">
        <Viewport3D
          evaluation={activeEval()}
          doorAnglesDeg={doorAngles()}
          doorSecondaryAnglesDeg={doorSecondaryAngles()}
          showRoof={showRoof()}
          showWalls={showWalls()}
          showHardware={showHardware()}
          showMachine={showMachine()}
          showFeaOverlay={showFeaOverlay()}
          activeLoadCase={activeLoadCase()}
          feaScale={feaScale()}
          activeModalMode={activeModalMode()}
          modalPhase={modalPhase()}
          explodeFactor={explodeFactor()}
          stabilityTiltDeg={stabilityTiltDeg()}
          hoseFrame={currentHoseFrame()}
          showHose={showHose()}
          cameraPreset={cameraPreset()}
          selectedPartId={selectedPart()?.id ?? null}
          onSelectPart={setSelectedPart}
        />

        <div class="viewport-hud-top">
          <div class="hud-group">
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
              class={`btn ${showRoof() ? "active" : ""}`}
              onClick={() => setShowRoof((v) => !v)}
            >
              Roof
            </button>
            <button
              class={`btn ${showWalls() ? "active" : ""}`}
              onClick={() => setShowWalls((v) => !v)}
            >
              Walls
            </button>
            <button
              class={`btn ${showHardware() ? "active" : ""}`}
              onClick={() => setShowHardware((v) => !v)}
            >
              Hardware
            </button>
            <button
              class={`btn ${showMachine() ? "active" : ""}`}
              onClick={() => setShowMachine((v) => !v)}
            >
              CNC Box
            </button>
            <button
              class={`btn ${showHose() ? "active" : ""}`}
              onClick={() => setShowHose((v) => !v)}
            >
              Hose
            </button>
            <button
              class={`btn ${showFeaOverlay() ? "active" : ""}`}
              onClick={() => {
                setPlayingModal(false);
                setShowFeaOverlay((v) => !v);
              }}
            >
              FEA Overlay
            </button>
          </div>
        </div>

        {/* Selected 3D Part Inspector Popup */}
        <Show when={selectedPart()}>
          {(part) => (
            <div class="part-inspector">
              <div style={{ display: "flex", "justify-content": "space-between", gap: "8px", "align-items": "center" }}>
                <strong>{part().name}</strong>
                <button class="btn" style={{ padding: "2px 7px" }} onClick={() => setSelectedPart(null)}>
                  ×
                </button>
              </div>
              <div class="mono" style={{ "font-size": "11px", color: "var(--muted)", "margin-top": "4px" }}>
                {part().id} · SKU {part().catalog_id ?? "—"} · {part().size_mm.map((v) => v.toFixed(0)).join("×")} mm · {part().mass_kg} kg
              </div>
              <div style={{ display: "flex", gap: "6px", "margin-top": "6px", "align-items": "center", "flex-wrap": "wrap" }}>
                <span class={`pill ${part().provenance === "verified-spec" ? "pass" : part().provenance === "datasheet-estimate" ? "info" : "warn"}`}>
                  {part().provenance}
                </span>
                <Show when={part().step_source_file}>
                  <span class="pill pass" title={part().step_source_file ?? ""}>
                    STEP CAD: {part().step_source_file?.split("/").pop()}
                  </span>
                </Show>
                <Show when={selectedBeamUtil() !== null}>
                  <span class="pill info">
                    FEA Util: {((selectedBeamUtil() ?? 0) * 100).toFixed(1)}%
                  </span>
                </Show>
              </div>
            </div>
          )}
        </Show>

        <div class="viewport-hud-bottom">
          <div>
            <strong>{activeEval().design.variant.name}</strong>
            <span style={{ color: "var(--muted)", "margin-left": "8px" }}>
              {activeEval().design.variant.dimensions.width_mm}×
              {activeEval().design.variant.dimensions.depth_mm}×
              {activeEval().design.variant.dimensions.height_mm} mm ·{" "}
              {activeEval().design.total_mass_kg} kg
            </span>
          </div>
          <Show
            when={playingModal()}
            fallback={
              <Show
                when={showFeaOverlay()}
                fallback={
                  <span style={{ color: "var(--muted)" }}>
                    Click any 3D part to inspect · Drag to orbit · Scroll to zoom
                  </span>
                }
              >
                <div class="legend-gradient">
                  <span>Hermite FEA ({feaScale()}× disp)</span>
                  <span>0%</span>
                  <span class="legend-bar" />
                  <span>40%+</span>
                </div>
              </Show>
            }
          >
            <span class="pill purple">
              Mode 1 Vibration: {activeEval().fea.first_modal_freq_hz} Hz (
              {activeEval().fea.modal_modes[0]?.dominant_axis ?? "X"} sway)
            </span>
          </Show>
        </div>
      </div>

      {/* Right Control Rail */}
      <div class="panel-stack">
        <OrderGate evaluation={activeEval()} busy={props.busy} onMeasure={props.onMeasure} />

        {/* Variant Selector & Scorecard */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Variant Selector</h3>
            <span class={`pill ${activeEval().scorecard.all_hard_passed ? "pass" : "fail"}`}>
              {activeEval().scorecard.hard_invariants_passed}/
              {activeEval().scorecard.hard_invariants_total} Hard Pass
            </span>
          </div>

          <select
            style={{ width: "100%", "margin-bottom": "8px" }}
            aria-label="Preview variant selector"
            value={activeEval().design.variant.id}
            onChange={(e) => props.onSelectVariant(e.currentTarget.value)}
          >
            <For each={props.evaluations}>
              {(ev) => (
                <option
                  value={ev.design.variant.id}
                  selected={ev.design.variant.id === activeEval().design.variant.id}
                >
                  {ev.design.variant.id === props.recommendedId ? "★ " : ""}
                  {ev.design.variant.name} — €{ev.bom.total_price_eur.nominal.toFixed(0)} (
                  {ev.scorecard.hard_invariants_passed}/{ev.scorecard.hard_invariants_total})
                </option>
              )}
            </For>
          </select>

          <p style={{ margin: "0 0 10px", "font-size": "12px", color: "var(--muted)" }}>
            {activeEval().design.variant.description}
          </p>

          <div class="kpi-row">
            <div class="kpi-box">
              <div class="kpi-label">Solidity</div>
              <div class="kpi-value">{activeEval().scorecard.solidity_score}</div>
              <div class="kpi-sub">SF {activeEval().fea.structural_safety_factor}×</div>
            </div>
            <div class="kpi-box">
              <div class="kpi-label">Mountability</div>
              <div class="kpi-value">{activeEval().scorecard.mountability_score}</div>
              <div class="kpi-sub">
                ~{activeEval().mountability.estimated_assembly_hours.nominal}h build
              </div>
            </div>
            <div class="kpi-box">
              <div class="kpi-label">Est. Price</div>
              <div class="kpi-value">
                €{activeEval().bom.total_price_eur.nominal.toFixed(0)}
              </div>
              <div class="kpi-sub">
                €{activeEval().bom.total_price_eur.min.toFixed(0)}–€
                {activeEval().bom.total_price_eur.max.toFixed(0)}
              </div>
            </div>
          </div>
        </div>

        {/* Animations & Exploded View */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Animations & Explode</h3>
            <div style={{ display: "flex", gap: "5px", "flex-wrap": "wrap" }}>
              <button
                class={`btn ${playingDoors() ? "primary" : ""}`}
                onClick={toggleDoorAnimation}
              >
                {playingDoors() ? "Stop Doors" : "Play Doors"}
              </button>
              <button
                class={`btn ${playingHose() ? "primary" : ""}`}
                onClick={toggleHoseAnimation}
              >
                {playingHose() ? "Stop Hose" : "Play Hose"}
              </button>
              <button
                class={`btn ${playingStability() ? "primary" : ""}`}
                onClick={toggleStabilityAnimation}
              >
                {playingStability() ? "Stop Bump" : "180N E-Stop"}
              </button>
            </div>
          </div>

          <div class="slider-row">
            <span>Explode View</span>
            <input
              type="range"
              min="0"
              max="100"
              value={Math.round(explodeFactor() * 100)}
              onInput={(e) => setExplodeFactor(Number(e.currentTarget.value) / 100)}
            />
            <span class="mono" style={{ "text-align": "right" }}>
              {Math.round(explodeFactor() * 100)}%
            </span>
          </div>

          <For each={activeEval().design.doors}>
            {(d) => {
              const isPct =
                d.mechanism === "lift-off-framed" ||
                d.mechanism === "lift-off-vhb" ||
                d.mechanism === "lift-off-hatch" ||
                d.mechanism === "sliding-exterior";
              const maxSlider = isPct ? 100 : d.open_angle_deg;
              const val = () => Math.round(doorAngles()[d.id] ?? 0);
              return (
                <div class="slider-row">
                  <span>
                    {d.side}{" "}
                    <span style={{ color: "var(--muted)", "font-size": "10px" }}>
                      ({d.mechanism})
                    </span>
                  </span>
                  <input
                    type="range"
                    min="0"
                    max={maxSlider}
                    value={val()}
                    onInput={(e) => setSingleDoor(d.id, Number(e.currentTarget.value))}
                  />
                  <span class="mono" style={{ "text-align": "right" }}>
                    {isPct ? `${val()}%` : `${val()}°`}
                  </span>
                </div>
              );
            }}
          </For>
        </div>

        {/* Physical Tests: Structural FEA + Modal + MuJoCo */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Physical Tests (FEA + MuJoCo)</h3>
            <span class="pill info">
              {activeEval().fea.solve_time_ms.toFixed(0)}ms FEA ·{" "}
              {activeEval().mujoco.solve_time_ms.toFixed(0)}ms MJ
            </span>
          </div>

          <div style={{ display: "flex", gap: "5px", "flex-wrap": "wrap", "margin-bottom": "8px" }}>
            <button
              class={`btn ${showFeaOverlay() && !playingModal() && selectedLoadCaseId() === "lateral-racking-conservative" ? "active" : ""}`}
              onClick={() => triggerFeaTest("lateral-racking-conservative")}
            >
              150N Racking
            </button>
            <button
              class={`btn ${showFeaOverlay() && !playingModal() && selectedLoadCaseId() === "gravity-roof-live-conservative" ? "active" : ""}`}
              onClick={() => triggerFeaTest("gravity-roof-live-conservative")}
            >
              200N Roof Live
            </button>
            <button
              class={`btn ${showFeaOverlay() && !playingModal() && selectedLoadCaseId() === "doors-open-cantilever-conservative" ? "active" : ""}`}
              onClick={() => triggerFeaTest("doors-open-cantilever-conservative")}
            >
              Doors Open
            </button>
            <button
              class={`btn ${showFeaOverlay() && !playingModal() && selectedLoadCaseId() === "door-handle-abuse-100n" ? "active" : ""}`}
              onClick={() => triggerFeaTest("door-handle-abuse-100n")}
            >
              Handle +100N
            </button>
            <button
              class={`btn ${showFeaOverlay() && !playingModal() && selectedLoadCaseId() === "vacuum-suction-400pa" ? "active" : ""}`}
              onClick={() => triggerFeaTest("vacuum-suction-400pa")}
            >
              Vacuum -400Pa
            </button>
            <button
              class={`btn ${playingModal() ? "primary" : ""}`}
              onClick={toggleModalAnimation}
            >
              {playingModal() ? "Stop Mode 1" : `Mode 1 (${activeEval().fea.first_modal_freq_hz}Hz)`}
            </button>
          </div>

          <Show when={showFeaOverlay() && !playingModal()}>
            <div class="slider-row" style={{ "margin-bottom": "8px" }}>
              <span>Disp. Scale</span>
              <input
                type="range"
                min="5"
                max="150"
                value={feaScale()}
                onInput={(e) => setFeaScale(Number(e.currentTarget.value))}
              />
              <span class="mono">{feaScale()}×</span>
            </div>
            <p style={{ margin: "0 0 8px", "font-size": "12px", color: "var(--muted)" }}>
              <strong>{activeLoadCase().name}:</strong> max{" "}
              <span class="mono">{activeLoadCase().max_displacement_mm} mm</span> at{" "}
              <span class="mono">{activeLoadCase().max_displacement_node}</span> · stress{" "}
              <span class="mono">{activeLoadCase().max_beam_stress_mpa} MPa</span> · peak joint{" "}
              <span class="mono">{activeLoadCase().worst_joint_id}</span> (
              {(activeLoadCase().max_joint_utilization * 100).toFixed(0)}%)
            </p>
          </Show>

          <div class="kpi-row" style={{ "margin-bottom": "10px" }}>
            <div class="kpi-box">
              <div class="kpi-label">Racking (Cons.)</div>
              <div class="kpi-value">
                {activeEval().fea.conservative_max_racking_mm.toFixed(2)} mm
              </div>
              <div class="kpi-sub">
                Nom: {activeEval().fea.nominal_max_racking_mm.toFixed(2)} mm
              </div>
            </div>
            <div class="kpi-box">
              <div class="kpi-label">Front Beam Sag</div>
              <div class="kpi-value">
                {activeEval().fea.conservative_front_sag_mm.toFixed(2)} mm
              </div>
              <div class="kpi-sub">1st mode: {activeEval().fea.first_modal_freq_hz} Hz</div>
            </div>
            <div class="kpi-box">
              <div class="kpi-label">Door Tip Sag</div>
              <div class="kpi-value">{activeEval().fea.worst_door_sag_mm.toFixed(2)} mm</div>
              <div class="kpi-sub">
                Hinge: {(activeEval().fea.worst_hinge_utilization * 100).toFixed(0)}%
              </div>
            </div>
            <div class="kpi-box">
              <div class="kpi-label">MuJoCo Hose</div>
              <div class="kpi-value">
                {activeEval().mujoco.hose_test.peak_carriage_drag_n.toFixed(1)} N
              </div>
              <div class="kpi-sub">
                Margin: {activeEval().mujoco.hose_test.headroom_margin_mm >= 0 ? "+" : ""}
                {activeEval().mujoco.hose_test.headroom_margin_mm} mm
              </div>
            </div>
          </div>

          {/* Uncertainty Sensitivity */}
          <div style={{ "font-size": "11px", color: "var(--muted)", "border-top": "1px solid var(--border)", "padding-top": "8px" }}>
            <div style={{ "font-weight": 700, color: "#cbd5e1", "margin-bottom": "4px" }}>
              Uncertainty Bounds (Unmeasured Specs)
            </div>
            <For each={activeEval().fea.sensitivity}>
              {(s) => (
                <div style={{ display: "flex", "justify-content": "space-between", gap: "6px", "margin-bottom": "3px" }}>
                  <span>{s.metric}</span>
                  <span class="mono">
                    {s.low_value} / {s.nominal_value} / {s.high_value} {s.unit}
                    {s.changes_pass_fail ? " ⚠" : ""}
                  </span>
                </div>
              )}
            </For>
          </div>
        </div>

        {/* Invariants Checklist */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Invariants ({activeEval().invariants.length})</h3>
            <div style={{ display: "flex", gap: "4px" }}>
              {(["all", "fail", "hard"] as const).map((f) => (
                <button
                  class={`btn ${invFilter() === f ? "active" : ""}`}
                  style={{ padding: "3px 8px", "font-size": "11px" }}
                  onClick={() => setInvFilter(f)}
                >
                  {f === "all" ? "All" : f === "fail" ? "Issues" : "Hard"}
                </button>
              ))}
            </div>
          </div>
          <div class="inv-list">
            <For each={filteredInvariants()}>
              {(inv) => (
                <div class={`inv-row ${inv.status}`}>
                  <div>
                    <div class="inv-title">
                      <span class="mono" style={{ color: "var(--muted)", "margin-right": "6px" }}>
                        {inv.id}
                      </span>
                      {inv.title}
                    </div>
                    <div class="inv-msg">{inv.message}</div>
                  </div>
                  <div class="inv-num">
                    <div>
                      <strong>
                        {inv.measured} {inv.unit}
                      </strong>
                    </div>
                    <div style={{ color: "var(--muted)" }}>
                      {inv.comparison} {inv.limit}
                    </div>
                  </div>
                </div>
              )}
            </For>
          </div>
        </div>
      </div>
    </div>
  );
}
