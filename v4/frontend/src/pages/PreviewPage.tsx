import { For, Show, createEffect, createMemo, createSignal, onCleanup } from "solid-js";
import Viewport3D from "../components/Viewport3D";
import type { VariantEvaluation } from "../types";

export interface PreviewPageProps {
  evaluations: VariantEvaluation[];
  selectedId: string;
  onSelectVariant: (id: string) => void;
  recommendedId: string;
}

export default function PreviewPage(props: PreviewPageProps) {
  const activeEval = createMemo(
    () =>
      props.evaluations.find((e) => e.design.variant.id === props.selectedId) ??
      props.evaluations[0]
  );

  // Viewport layer & camera state
  const [showRoof, setShowRoof] = createSignal(true);
  const [showWalls, setShowWalls] = createSignal(true);
  const [showMachine, setShowMachine] = createSignal(true);
  const [showHose, setShowHose] = createSignal(true);
  const [cameraPreset, setCameraPreset] = createSignal<{ id: string; seq: number }>({
    id: "iso",
    seq: 0,
  });

  // FEA physical test state
  const [showFeaOverlay, setShowFeaOverlay] = createSignal(false);
  const [selectedLoadCaseId, setSelectedLoadCaseId] = createSignal(
    "lateral-racking-conservative"
  );
  const [feaScale, setFeaScale] = createSignal(45);

  // Door & MuJoCo animation state
  const [doorAngles, setDoorAngles] = createSignal<Record<string, number>>({});
  const [doorSecondaryAngles, setDoorSecondaryAngles] = createSignal<Record<string, number>>({});
  const [playingDoors, setPlayingDoors] = createSignal(false);
  const [playingHose, setPlayingHose] = createSignal(false);
  const [hoseFrameIdx, setHoseFrameIdx] = createSignal(0);

  let doorTimer: number | undefined;
  let hoseTimer: number | undefined;

  function stopAnimations() {
    if (doorTimer) window.clearInterval(doorTimer);
    if (hoseTimer) window.clearInterval(hoseTimer);
    doorTimer = undefined;
    hoseTimer = undefined;
    setPlayingDoors(false);
    setPlayingHose(false);
  }

  onCleanup(stopAnimations);

  // Reset playback when variant changes
  createEffect(() => {
    void activeEval().design.revision;
    stopAnimations();
    setDoorAngles({});
    setDoorSecondaryAngles({});
    setHoseFrameIdx(0);
  });

  const activeLoadCase = createMemo(() => {
    const cases = activeEval().fea.load_cases;
    return cases.find((c) => c.id === selectedLoadCaseId()) ?? cases[0];
  });

  const currentHoseFrame = createMemo(() => {
    const frames = activeEval().mujoco.hose_test.frames;
    if (!frames.length) return undefined;
    return frames[hoseFrameIdx() % frames.length];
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
    doorTimer = window.setInterval(() => {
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
    hoseTimer = window.setInterval(() => {
      setHoseFrameIdx((prev) => (prev + 1) % frames.length);
    }, 110);
  }

  function setSingleDoor(doorId: string, deg: number) {
    stopAnimations();
    setDoorAngles((prev) => ({ ...prev, [doorId]: deg }));
    setDoorSecondaryAngles((prev) => ({ ...prev, [doorId]: -1.9 * deg }));
  }

  function triggerFeaTest(loadCaseId: string) {
    setSelectedLoadCaseId(loadCaseId);
    setShowFeaOverlay(true);
    if (loadCaseId === "doors-open-cantilever-conservative") {
      const opened: Record<string, number> = {};
      for (const d of activeEval().design.doors) {
        opened[d.id] = d.mechanism === "lift-off" ? 0 : d.open_angle_deg;
      }
      setDoorAngles(opened);
    }
  }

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
          showMachine={showMachine()}
          showFeaOverlay={showFeaOverlay()}
          activeLoadCase={activeLoadCase()}
          feaScale={feaScale()}
          hoseFrame={currentHoseFrame()}
          showHose={showHose()}
          cameraPreset={cameraPreset()}
        />

        <div class="viewport-hud-top">
          <div class="hud-group">
            {(["iso", "front", "left", "top"] as const).map((cam) => (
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
              onClick={() => setShowFeaOverlay((v) => !v)}
            >
              FEA Deflection
            </button>
          </div>
        </div>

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
            when={showFeaOverlay()}
            fallback={
              <span style={{ color: "var(--muted)" }}>
                Drag to orbit · Scroll to zoom · Toggle FEA or run MuJoCo tests on right →
              </span>
            }
          >
            <div class="legend-gradient">
              <span>FEA Utilization ({feaScale()}× disp)</span>
              <span>0%</span>
              <span class="legend-bar" />
              <span>40%+</span>
            </div>
          </Show>
        </div>
      </div>

      {/* Right: Variant Selector + Animations + Physical Tests */}
      <div class="panel-stack">
        {/* Variant Selector & Quick Scorecard */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Variant</h3>
            <span
              class={`pill ${activeEval().scorecard.all_hard_passed ? "pass" : "fail"}`}
            >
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
                <option value={ev.design.variant.id}>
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

        {/* Animations: Doors + MuJoCo Hose Sweep */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Animations & Motion</h3>
            <div style={{ display: "flex", gap: "6px" }}>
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
                {playingHose() ? "Stop Hose" : "Play Hose Sweep"}
              </button>
            </div>
          </div>

          <For each={activeEval().design.doors}>
            {(d) => {
              const maxSlider = d.mechanism === "lift-off" ? 100 : d.open_angle_deg;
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
                    {d.mechanism === "lift-off" ? `${val()}%` : `${val()}°`}
                  </span>
                </div>
              );
            }}
          </For>
        </div>

        {/* Physical Tests: Structural FEA + MuJoCo Dynamics */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Physical Tests (FEA + MuJoCo)</h3>
            <span class="pill info">
              {activeEval().fea.solve_time_ms.toFixed(0)}ms FEA ·{" "}
              {activeEval().mujoco.solve_time_ms.toFixed(0)}ms MJ
            </span>
          </div>

          <div style={{ display: "flex", gap: "6px", "flex-wrap": "wrap", "margin-bottom": "10px" }}>
            <button
              class={`btn ${showFeaOverlay() && selectedLoadCaseId() === "lateral-racking-conservative" ? "active" : ""}`}
              onClick={() => triggerFeaTest("lateral-racking-conservative")}
            >
              150N Racking
            </button>
            <button
              class={`btn ${showFeaOverlay() && selectedLoadCaseId() === "gravity-roof-live-conservative" ? "active" : ""}`}
              onClick={() => triggerFeaTest("gravity-roof-live-conservative")}
            >
              200N Roof Live
            </button>
            <button
              class={`btn ${showFeaOverlay() && selectedLoadCaseId() === "doors-open-cantilever-conservative" ? "active" : ""}`}
              onClick={() => triggerFeaTest("doors-open-cantilever-conservative")}
            >
              Doors Open Sag
            </button>
            <button
              class={`btn ${playingHose() ? "active" : ""}`}
              onClick={toggleHoseAnimation}
            >
              MuJoCo Hose Sweep
            </button>
          </div>

          <Show when={showFeaOverlay()}>
            <div class="slider-row" style={{ "margin-bottom": "10px" }}>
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
            <p style={{ margin: "0 0 10px", "font-size": "12px", color: "var(--muted)" }}>
              <strong>{activeLoadCase().name}:</strong> max disp{" "}
              <span class="mono">{activeLoadCase().max_displacement_mm} mm</span> at{" "}
              <span class="mono">{activeLoadCase().max_displacement_node}</span>, peak stress{" "}
              <span class="mono">{activeLoadCase().max_beam_stress_mpa} MPa</span>.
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

          <div style={{ "font-size": "12px", color: "var(--muted)" }}>
            <strong>Stability ({activeEval().mujoco.engine}):</strong> Tip-over push force{" "}
            <span class="mono">
              {activeEval().mujoco.stability_test.tip_over_push_force_n.toFixed(0)} N
            </span>{" "}
            · Tilt @ 150 N:{" "}
            <span class="mono">
              {activeEval().mujoco.stability_test.max_tilt_under_150n_deg.toFixed(2)}°
            </span>
          </div>
        </div>

        {/* Invariants Checklist */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Engineering Invariants</h3>
            <span class="pill warn">{activeEval().scorecard.warnings_count} Advisory</span>
          </div>
          <div class="inv-list">
            <For each={activeEval().invariants}>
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
