import { For, Show, createEffect, createMemo, createSignal } from "solid-js";
import { fetchAblationsApi } from "../api";
import type { AblationImpact, OptionChoice, VariantEvaluation, VariantSpec } from "../types";

export interface EvalsPageProps {
  evaluations: VariantEvaluation[];
  presetIds: string[];
  recommendedId: string;
  paretoIds: string[];
  selectedId: string;
  options: Record<string, OptionChoice[]>;
  evaluatingCustom: boolean;
  onSelectForPreview: (id: string) => void;
  onOpenBom: (id: string) => void;
  onAddCustomVariant: (spec: VariantSpec) => Promise<void>;
  onDeleteCustomVariant: (id: string) => void;
}

type AxisMode = "price-solidity" | "mount-solidity" | "price-mount";

export default function EvalsPage(props: EvalsPageProps) {
  const baseSpec = () =>
    props.evaluations.find((e) => e.design.variant.id === props.selectedId)?.design.variant ??
    props.evaluations[0].design.variant;

  const [draft, setDraft] = createSignal<VariantSpec>({
    ...baseSpec(),
    id: `custom-${Date.now().toString().slice(-4)}`,
    name: "Custom Variation",
    description: "User-configured variation evaluated with 3D FEA + MuJoCo dynamics.",
  });

  // Objective weighting sliders (Solidity / Mountability / Price)
  const [wSol, setWSol] = createSignal(45);
  const [wMnt, setWMnt] = createSignal(30);
  const [wPrc, setWPrc] = createSignal(25);
  const [axisMode, setAxisMode] = createSignal<AxisMode>("price-solidity");

  const [diffA, setDiffA] = createSignal("v3-baseline");
  const [diffB, setDiffB] = createSignal(props.recommendedId);

  // Single-factor ablation study for selected variant
  const [ablationBaseId, setAblationBaseId] = createSignal(props.selectedId || "v3-baseline");
  const [ablations, setAblations] = createSignal<AblationImpact[]>([]);
  const [loadingAblations, setLoadingAblations] = createSignal(false);

  createEffect(() => {
    const ev = props.evaluations.find((e) => e.design.variant.id === ablationBaseId());
    if (!ev) return;
    let cancelled = false;
    setLoadingAblations(true);
    fetchAblationsApi(ev.design.variant)
      .then((res) => {
        if (!cancelled) setAblations(res);
      })
      .catch(() => {
        if (!cancelled) setAblations([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingAblations(false);
      });
    return () => {
      cancelled = true;
    };
  });

  function weightedScore(ev: VariantEvaluation): number {
    const sum = Math.max(1, wSol() + wMnt() + wPrc());
    const sc = ev.scorecard;
    let s =
      (wSol() / sum) * sc.solidity_score +
      (wMnt() / sum) * sc.mountability_score +
      (wPrc() / sum) * sc.price_score;
    if (sc.hard_invariants_failed > 0) {
      s = Math.max(5, s - sc.hard_invariants_failed * 12);
    }
    return Number(s.toFixed(1));
  }

  const rankedEvals = createMemo(() => {
    return [...props.evaluations].sort((a, b) => {
      if (a.scorecard.all_hard_passed !== b.scorecard.all_hard_passed) {
        return a.scorecard.all_hard_passed ? -1 : 1;
      }
      return weightedScore(b) - weightedScore(a);
    });
  });

  const weightedWinnerId = createMemo(() => rankedEvals()[0]?.design.variant.id ?? props.recommendedId);

  function cloneIntoBuilder(spec: VariantSpec) {
    setDraft({
      ...spec,
      dimensions: { ...spec.dimensions },
      id: `${spec.id}-mod-${Date.now().toString().slice(-3)}`,
      name: `${spec.name.split(" (")[0]} (Custom)`,
    });
  }

  // The plywood design is one complete set of parts: choosing any piece of it loads all of it, and leaving it loads the aluminium set.
  function presetOf(wood: boolean, double = false) {
    const id = wood ? (double ? "plywood-pine-double" : "plywood-pine") : "hybrid-3060-hinged";
    return props.evaluations.find((e) => e.design.variant.id === id)?.design.variant;
  }

  function updateField<K extends keyof VariantSpec>(key: K, value: VariantSpec[K]) {
    setDraft((prev) => {
      const next = { ...prev, [key]: value };
      const wasWood = prev.frame_profile === "pine-4545";
      const pieces: (keyof VariantSpec)[] = ["frame_profile", "joinery", "front_doors", "side_access", "hinge_class", "roof_style", "wall_material", "hose_system"];
      const double = (key === "wall_material" ? value : prev.wall_material) === "wood-6mm-double";
      const wood = presetOf(true, double);
      if (!wood || !pieces.includes(key)) return next;
      const own: (keyof VariantSpec)[] = ["frame_profile", "joinery", "front_doors", "side_access", "hinge_class"];
      const isWood = value === wood[key] && (wasWood || own.includes(key) || (key === "wall_material" && double));
      if (!wasWood && !isWood) return next;
      const set = isWood ? wood : presetOf(false);
      if (!set) return next;
      return { ...set, ...(isWood ? {} : { [key]: value }), id: prev.id, name: prev.name, dimensions: prev.dimensions };
    });
  }

  function updateDim(key: keyof VariantSpec["dimensions"], value: number) {
    setDraft((prev) => ({
      ...prev,
      dimensions: { ...prev.dimensions, [key]: value },
    }));
  }

  async function submitCustom(e: Event) {
    e.preventDefault();
    const spec = draft();
    const cleanId =
      spec.id
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9-_]+/g, "-") || `custom-${Date.now().toString().slice(-4)}`;
    // Edited designs are comparison concepts: the detailed hardware exists for one design only.
    await props.onAddCustomVariant({
      ...spec,
      id: cleanId,
      detail_level: spec.frame_profile === "pine-4545" ? "order" : "concept",
      measurements: {},
    });
    setDraft((prev) => ({
      ...prev,
      id: `custom-${Date.now().toString().slice(-4)}`,
    }));
  }

  // Axis helpers for multi-axis Pareto plot
  const plotSpec = createMemo(() => {
    const mode = axisMode();
    if (mode === "mount-solidity") {
      return {
        xLabel: "Mountability Score (0–100 — Higher is Easier →)",
        yLabel: "Solidity Score (0–100)",
        xMin: 0,
        xMax: 100,
        xFmt: (v: number) => `${v.toFixed(0)}`,
        getX: (e: VariantEvaluation) => e.scorecard.mountability_score,
        getY: (e: VariantEvaluation) => e.scorecard.solidity_score,
      };
    }
    const prices = props.evaluations.map((e) => e.bom.total_price_eur.nominal);
    const minP = Math.floor((Math.min(...prices) - 100) / 100) * 100;
    const maxP = Math.max(minP + 400, Math.ceil((Math.max(...prices) + 100) / 100) * 100);
    if (mode === "price-mount") {
      return {
        xLabel: "Estimated Price (€ Nominal — Lower is Better ←)",
        yLabel: "Mountability Score (0–100)",
        xMin: minP,
        xMax: maxP,
        xFmt: (v: number) => `€${v.toFixed(0)}`,
        getX: (e: VariantEvaluation) => e.bom.total_price_eur.nominal,
        getY: (e: VariantEvaluation) => e.scorecard.mountability_score,
      };
    }
    return {
      xLabel: "Estimated Price (€ Nominal — Lower is Better ←)",
      yLabel: "Solidity Score (0–100)",
      xMin: minP,
      xMax: maxP,
      xFmt: (v: number) => `€${v.toFixed(0)}`,
      getX: (e: VariantEvaluation) => e.bom.total_price_eur.nominal,
      getY: (e: VariantEvaluation) => e.scorecard.solidity_score,
    };
  });

  // Pre-compute non-overlapping SVG label coordinates via simple vertical repulsion
  const plottedPoints = createMemo(() => {
    const sp = plotSpec();
    const raw = props.evaluations.map((ev) => {
      const x = 56 + ((sp.getX(ev) - sp.xMin) / (sp.xMax - sp.xMin)) * 475;
      const y = 245 - (sp.getY(ev) / 100) * 210;
      const r = 6 + (ev.scorecard.mountability_score / 100) * 8;
      return { ev, x, y, r, labelX: x, labelY: y - r - 6 };
    });
    // Sort by Y and push apart any labels closer than 15 px vertically & 120 px horizontally
    const sorted = [...raw].sort((a, b) => a.labelY - b.labelY);
    for (let pass = 0; pass < 10; pass++) {
      for (let i = 0; i < sorted.length; i++) {
        for (let j = i + 1; j < sorted.length; j++) {
          const a = sorted[i];
          const b = sorted[j];
          if (Math.abs(a.labelX - b.labelX) < 120 && Math.abs(a.labelY - b.labelY) < 15) {
            const push = (15 - Math.abs(a.labelY - b.labelY)) * 0.6;
            a.labelY = Math.max(14, a.labelY - push);
            b.labelY = Math.min(238, b.labelY + push);
            if (b.labelY > b.y - b.r - 2 && b.labelY < b.y + b.r + 6) {
              b.labelY = b.y + b.r + 12;
            }
          }
        }
      }
    }
    return sorted;
  });

  const evalA = createMemo(
    () => props.evaluations.find((e) => e.design.variant.id === diffA()) ?? props.evaluations[0]
  );
  const evalB = createMemo(
    () =>
      props.evaluations.find((e) => e.design.variant.id === diffB()) ??
      props.evaluations[1] ??
      props.evaluations[0]
  );

  function scoreColor(val: number): string {
    if (val >= 75) return "#22c55e";
    if (val >= 45) return "#eab308";
    return "#ef4444";
  }

  return (
    <div>
      {/* Top Row: Multi-Axis Pareto Chart + Custom Variant Configurator */}
      <div class="evals-top-grid">
        {/* Pareto Chart + Priority Weights */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Pareto Trade-Off Explorer</h3>
            <div style={{ display: "flex", gap: "4px" }}>
              <button
                class={`btn ${axisMode() === "price-solidity" ? "active" : ""}`}
                onClick={() => setAxisMode("price-solidity")}
              >
                € vs Solidity
              </button>
              <button
                class={`btn ${axisMode() === "mount-solidity" ? "active" : ""}`}
                onClick={() => setAxisMode("mount-solidity")}
              >
                Mount vs Solidity
              </button>
              <button
                class={`btn ${axisMode() === "price-mount" ? "active" : ""}`}
                onClick={() => setAxisMode("price-mount")}
              >
                € vs Mount
              </button>
            </div>
          </div>

          <svg
            viewBox="0 0 560 285"
            style={{ width: "100%", height: "auto", background: "var(--surface-2)", "border-radius": "8px" }}
          >
            {[20, 40, 60, 80, 100].map((s) => {
              const y = 245 - (s / 100) * 210;
              return (
                <>
                  <line x1="56" y1={y} x2="535" y2={y} stroke="#243247" stroke-dasharray="3 3" />
                  <text x="48" y={y + 4} fill="#8fa3bd" font-size="10" text-anchor="end">
                    {s}
                  </text>
                </>
              );
            })}
            <text x="295" y="278" fill="#8fa3bd" font-size="11" text-anchor="middle">
              {plotSpec().xLabel}
            </text>
            <text
              x="16"
              y="142"
              fill="#8fa3bd"
              font-size="11"
              text-anchor="middle"
              transform="rotate(-90 16 142)"
            >
              {plotSpec().yLabel}
            </text>

            {[0, 0.25, 0.5, 0.75, 1].map((t) => {
              const v = plotSpec().xMin + t * (plotSpec().xMax - plotSpec().xMin);
              const x = 56 + t * 475;
              return (
                <text x={x} y="262" fill="#8fa3bd" font-size="10" text-anchor="middle">
                  {plotSpec().xFmt(v)}
                </text>
              );
            })}

            <For each={plottedPoints()}>
              {(pt) => {
                const ev = pt.ev;
                const isWin = ev.design.variant.id === weightedWinnerId();
                const isPareto = props.paretoIds.includes(ev.design.variant.id);
                const pass = ev.scorecard.all_hard_passed;
                const fill = !pass ? "rgba(239,68,68,0.28)" : isWin ? "#22c55e" : "#38bdf8";
                const stroke = !pass ? "#ef4444" : isPareto ? "#facc15" : "#7dd3fc";
                const anchor = pt.labelX > 465 ? "end" : pt.labelX < 110 ? "start" : "middle";
                return (
                  <g
                    style={{ cursor: "pointer" }}
                    onClick={() => props.onSelectForPreview(ev.design.variant.id)}
                  >
                    <Show when={Math.abs(pt.labelY - (pt.y - pt.r - 6)) > 4}>
                      <line
                        x1={pt.x}
                        y1={pt.y - pt.r}
                        x2={pt.labelX}
                        y2={pt.labelY + 2}
                        stroke="rgba(143,163,189,0.45)"
                        stroke-width="1"
                      />
                    </Show>
                    <circle
                      cx={pt.x}
                      cy={pt.y}
                      r={pt.r}
                      fill={fill}
                      stroke={stroke}
                      stroke-width={isWin ? 3 : 2}
                    />
                    <text
                      x={pt.labelX}
                      y={pt.labelY}
                      fill="#e6edf7"
                      font-size="10"
                      font-weight={isWin ? "700" : "500"}
                      text-anchor={anchor}
                    >
                      {ev.design.variant.id}
                    </text>
                  </g>
                );
              }}
            </For>
          </svg>

          {/* Objective Weights */}
          <div style={{ "margin-top": "10px", "border-top": "1px solid var(--border)", "padding-top": "8px" }}>
            <div style={{ display: "flex", "justify-content": "space-between", "font-size": "11px", color: "var(--muted)", "margin-bottom": "4px" }}>
              <span>PRIORITY WEIGHTS (re-ranks matrix live)</span>
              <strong style={{ color: "#4ade80" }}>Winner: {weightedWinnerId()}</strong>
            </div>
            <div class="weights-row">
              <label>
                Solidity ({wSol()})
                <input type="range" min="0" max="100" value={wSol()} onInput={(e) => setWSol(Number(e.currentTarget.value))} />
              </label>
              <label>
                Mountability ({wMnt()})
                <input type="range" min="0" max="100" value={wMnt()} onInput={(e) => setWMnt(Number(e.currentTarget.value))} />
              </label>
              <label>
                Price ({wPrc()})
                <input type="range" min="0" max="100" value={wPrc()} onInput={(e) => setWPrc(Number(e.currentTarget.value))} />
              </label>
            </div>
          </div>
        </div>

        {/* Custom Variant Configurator */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Configure & Evaluate Variation</h3>
            <span class="pill purple">Live FEA + MuJoCo (~80ms)</span>
          </div>

          <form onSubmit={submitCustom}>
            <div class="form-grid">
              <div class="field">
                <label>Variant Name</label>
                <input
                  type="text"
                  value={draft().name}
                  onInput={(e) => updateField("name", e.currentTarget.value)}
                />
              </div>
              <div class="field">
                <label>Clear Height (mm)</label>
                <input
                  type="number"
                  min="700"
                  max="1500"
                  step="20"
                  value={draft().dimensions.height_mm}
                  onInput={(e) => updateDim("height_mm", Number(e.currentTarget.value))}
                />
              </div>
              <div class="field">
                <label>Frame</label>
                <select
                  value={draft().frame_profile}
                  onChange={(e) =>
                    updateField("frame_profile", e.currentTarget.value as VariantSpec["frame_profile"])
                  }
                >
                  <For each={props.options.frame_profile ?? []}>
                    {(o) => <option value={o.value}>{o.label}</option>}
                  </For>
                </select>
              </div>
              <div class="field">
                <label>Corner Joinery</label>
                <select
                  value={draft().joinery}
                  onChange={(e) =>
                    updateField("joinery", e.currentTarget.value as VariantSpec["joinery"])
                  }
                >
                  <For each={props.options.joinery ?? []}>
                    {(o) => <option value={o.value}>{o.label}</option>}
                  </For>
                </select>
              </div>
              <div class="field">
                <label>Front Doors</label>
                <select
                  value={draft().front_doors}
                  onChange={(e) =>
                    updateField("front_doors", e.currentTarget.value as VariantSpec["front_doors"])
                  }
                >
                  <For each={props.options.front_doors ?? []}>
                    {(o) => <option value={o.value}>{o.label}</option>}
                  </For>
                </select>
              </div>
              <div class="field">
                <label>Side / Rear Access</label>
                <select
                  value={draft().side_access}
                  onChange={(e) =>
                    updateField("side_access", e.currentTarget.value as VariantSpec["side_access"])
                  }
                >
                  <For each={props.options.side_access ?? []}>
                    {(o) => <option value={o.value}>{o.label}</option>}
                  </For>
                </select>
              </div>
              <div class="field">
                <label>Roof Style</label>
                <select
                  value={draft().roof_style}
                  onChange={(e) =>
                    updateField("roof_style", e.currentTarget.value as VariantSpec["roof_style"])
                  }
                >
                  <For each={props.options.roof_style ?? []}>
                    {(o) => <option value={o.value}>{o.label}</option>}
                  </For>
                </select>
              </div>
              <div class="field">
                <label>Wall Panel Material</label>
                <select
                  value={draft().wall_material}
                  onChange={(e) =>
                    updateField("wall_material", e.currentTarget.value as VariantSpec["wall_material"])
                  }
                >
                  <For each={props.options.wall_material ?? []}>
                    {(o) => <option value={o.value}>{o.label}</option>}
                  </For>
                </select>
              </div>
              <div class="field">
                <label>Hose Routing</label>
                <select
                  value={draft().hose_system}
                  onChange={(e) =>
                    updateField("hose_system", e.currentTarget.value as VariantSpec["hose_system"])
                  }
                >
                  <For each={props.options.hose_system ?? []}>
                    {(o) => <option value={o.value}>{o.label}</option>}
                  </For>
                </select>
              </div>
              <div class="field">
                <label>Hinges</label>
                <select
                  value={draft().hinge_class}
                  onChange={(e) =>
                    updateField("hinge_class", e.currentTarget.value as VariantSpec["hinge_class"])
                  }
                >
                  <For each={props.options.hinge_class ?? []}>
                    {(o) => <option value={o.value}>{o.label}</option>}
                  </For>
                </select>
              </div>
            </div>

            <div style={{ display: "flex", "justify-content": "space-between", "align-items": "center", "margin-top": "12px", gap: "10px", "flex-wrap": "wrap" }}>
              <label style={{ display: "flex", "align-items": "center", gap: "6px", "font-size": "12px" }}>
                <input
                  type="checkbox"
                  checked={draft().include_shear_walls}
                  onChange={(e) => updateField("include_shear_walls", e.currentTarget.checked)}
                />
                Bolt wall/roof panels as structural shear diaphragms
              </label>

              <button class="btn primary" type="submit" disabled={props.evaluatingCustom}>
                {props.evaluatingCustom ? "Simulating FEA + MuJoCo..." : "+ Simulate & Add to Matrix"}
              </button>
            </div>
          </form>
        </div>
      </div>

      {/* Full A/B Comparison Matrix (Sorted by live weighted score) */}
      <div class="card" style={{ "margin-bottom": "16px" }}>
        <div class="card-header">
          <h3 class="card-title">A/B Comparison Matrix ({props.evaluations.length} Variations)</h3>
          <span style={{ "font-size": "12px", color: "var(--muted)" }}>
            Ranked by hard pass gates first, then weighted score ({wSol()}/{wMnt()}/{wPrc()})
          </span>
        </div>

        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Variant</th>
                <th>Hard Gates</th>
                <th class="num">Solidity</th>
                <th class="num">Mountability</th>
                <th class="num">Price (€)</th>
                <th class="num">Weighted</th>
                <th class="num">Rack (mm)</th>
                <th class="num">Front Sag</th>
                <th class="num">Door Sag</th>
                <th class="num">f1 (Hz)</th>
                <th class="num">Hose Drag</th>
                <th class="num">Roof Bolts</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              <For each={rankedEvals()}>
                {(ev) => {
                  const v = ev.design.variant;
                  const sc = ev.scorecard;
                  const f = ev.fea;
                  const m = ev.mujoco;
                  const isWin = v.id === weightedWinnerId();
                  const isPareto = props.paretoIds.includes(v.id);
                  const isCustom = !props.presetIds.includes(v.id);
                  return (
                    <tr class={v.id === props.selectedId ? "selected-row" : ""}>
                      <td>
                        <div style={{ "font-weight": 600, display: "flex", "align-items": "center", gap: "6px", "flex-wrap": "wrap" }}>
                          <span>{v.id}</span>
                          <Show when={isWin}>
                            <span class="pill pass">Top Ranked</span>
                          </Show>
                          <Show when={isPareto && !isWin}>
                            <span class="pill info">Pareto</span>
                          </Show>
                          <Show when={isCustom}>
                            <span class="pill purple">Custom</span>
                          </Show>
                        </div>
                        <div style={{ "font-size": "11px", color: "var(--muted)" }}>
                          {v.dimensions.height_mm}mm · {v.frame_profile} · {v.side_access} · {v.roof_style}
                        </div>
                      </td>
                      <td>
                        <span class={`pill ${sc.all_hard_passed ? "pass" : "fail"}`}>
                          {sc.hard_invariants_passed}/{sc.hard_invariants_total}
                        </span>
                      </td>
                      <td class="num">
                        <div class="score-bar-inline">
                          <span>{sc.solidity_score}</span>
                          <div class="score-mini-track">
                            <div
                              class="score-mini-fill"
                              style={{ width: `${sc.solidity_score}%`, background: scoreColor(sc.solidity_score) }}
                            />
                          </div>
                        </div>
                      </td>
                      <td class="num">
                        <div class="score-bar-inline">
                          <span>{sc.mountability_score}</span>
                          <div class="score-mini-track">
                            <div
                              class="score-mini-fill"
                              style={{ width: `${sc.mountability_score}%`, background: scoreColor(sc.mountability_score) }}
                            />
                          </div>
                        </div>
                      </td>
                      <td class="num">
                        <strong>€{ev.bom.total_price_eur.nominal.toFixed(0)}</strong>
                        <div style={{ "font-size": "10px", color: "var(--muted)" }}>
                          €{ev.bom.total_price_eur.min.toFixed(0)}–{ev.bom.total_price_eur.max.toFixed(0)}
                        </div>
                      </td>
                      <td class="num">
                        <strong>{weightedScore(ev)}</strong>
                      </td>
                      <td class="num" style={{ color: f.conservative_max_racking_mm > 3.5 ? "#f87171" : "#4ade80" }}>
                        {f.conservative_max_racking_mm.toFixed(2)}
                      </td>
                      <td class="num" style={{ color: f.conservative_front_sag_mm > 2.5 ? "#f87171" : "inherit" }}>
                        {f.conservative_front_sag_mm.toFixed(2)}
                      </td>
                      <td class="num" style={{ color: f.worst_door_sag_mm > 3.5 ? "#f87171" : "inherit" }}>
                        {f.worst_door_sag_mm.toFixed(2)}
                      </td>
                      <td class="num">{f.first_modal_freq_hz.toFixed(1)}</td>
                      <td class="num" style={{ color: m.hose_snag_free ? "#4ade80" : "#f87171" }}>
                        {m.hose_test.peak_carriage_drag_n.toFixed(1)} N
                      </td>
                      <td class="num">{ev.mountability.roof_fastener_count}</td>
                      <td>
                        <div style={{ display: "flex", gap: "4px" }}>
                          <button class="btn" onClick={() => props.onSelectForPreview(v.id)}>
                            3D
                          </button>
                          <button class="btn" onClick={() => props.onOpenBom(v.id)}>
                            BOM
                          </button>
                          <button class="btn" onClick={() => cloneIntoBuilder(v)}>
                            Clone
                          </button>
                          <Show when={isCustom}>
                            <button
                              class="btn"
                              style={{ color: "#f87171" }}
                              onClick={() => props.onDeleteCustomVariant(v.id)}
                            >
                              ×
                            </button>
                          </Show>
                        </div>
                      </td>
                    </tr>
                  );
                }}
              </For>
            </tbody>
          </table>
        </div>
      </div>

      {/* Bottom Row: Single-Factor What-If Sensitivity + Head-to-Head Diff */}
      <div class="evals-top-grid">
        {/* Single-Factor Ablation Study */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Single-Factor Sensitivity (What-If)</h3>
            <select
              value={ablationBaseId()}
              onChange={(e) => setAblationBaseId(e.currentTarget.value)}
            >
              <For each={props.evaluations}>
                {(ev) => (
                  <option
                    value={ev.design.variant.id}
                    selected={ev.design.variant.id === ablationBaseId()}
                  >
                    Base: {ev.design.variant.id}
                  </option>
                )}
              </For>
            </select>
          </div>
          <Show
            when={!loadingAblations()}
            fallback={<div style={{ padding: "20px", color: "var(--muted)" }}>Running ablations…</div>}
          >
            <div class="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Single Change</th>
                    <th class="num">Δ Solidity</th>
                    <th class="num">Δ Mount</th>
                    <th class="num">Δ Price</th>
                    <th class="num">Δ Rack</th>
                    <th class="num">Δ Hard</th>
                  </tr>
                </thead>
                <tbody>
                  <For each={ablations()}>
                    {(ab) => (
                      <tr>
                        <td>{ab.change_label}</td>
                        <td class="num" style={{ color: ab.delta_solidity > 0 ? "#4ade80" : ab.delta_solidity < 0 ? "#f87171" : "var(--muted)" }}>
                          {ab.delta_solidity > 0 ? "+" : ""}
                          {ab.delta_solidity}
                        </td>
                        <td class="num" style={{ color: ab.delta_mountability > 0 ? "#4ade80" : ab.delta_mountability < 0 ? "#f87171" : "var(--muted)" }}>
                          {ab.delta_mountability > 0 ? "+" : ""}
                          {ab.delta_mountability}
                        </td>
                        <td class="num" style={{ color: ab.delta_price_eur < 0 ? "#4ade80" : ab.delta_price_eur > 0 ? "#f87171" : "var(--muted)" }}>
                          {ab.delta_price_eur > 0 ? "+" : ""}€{ab.delta_price_eur}
                        </td>
                        <td class="num" style={{ color: ab.delta_racking_mm < 0 ? "#4ade80" : ab.delta_racking_mm > 0 ? "#f87171" : "var(--muted)" }}>
                          {ab.delta_racking_mm > 0 ? "+" : ""}
                          {ab.delta_racking_mm} mm
                        </td>
                        <td class="num">
                          <span class={`pill ${ab.delta_hard_passed > 0 ? "pass" : ab.delta_hard_passed < 0 ? "fail" : "info"}`}>
                            {ab.delta_hard_passed > 0 ? "+" : ""}
                            {ab.delta_hard_passed}
                          </span>
                        </td>
                      </tr>
                    )}
                  </For>
                </tbody>
              </table>
            </div>
          </Show>
        </div>

        {/* Head-to-Head Invariant Diff */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Head-to-Head Invariant Diff</h3>
            <div style={{ display: "flex", gap: "6px", "align-items": "center", "flex-wrap": "wrap" }}>
              <select value={diffA()} onChange={(e) => setDiffA(e.currentTarget.value)}>
                <For each={props.evaluations}>
                  {(ev) => (
                    <option value={ev.design.variant.id} selected={ev.design.variant.id === diffA()}>
                      A: {ev.design.variant.id}
                    </option>
                  )}
                </For>
              </select>
              <span style={{ color: "var(--muted)" }}>vs</span>
              <select value={diffB()} onChange={(e) => setDiffB(e.currentTarget.value)}>
                <For each={props.evaluations}>
                  {(ev) => (
                    <option value={ev.design.variant.id} selected={ev.design.variant.id === diffB()}>
                      B: {ev.design.variant.id}
                    </option>
                  )}
                </For>
              </select>
            </div>
          </div>

          <div class="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Invariant</th>
                  <th class="num">A</th>
                  <th class="num">B</th>
                  <th class="num">Δ (B−A)</th>
                </tr>
              </thead>
              <tbody>
                <For each={evalA().invariants}>
                  {(invA, idx) => {
                    const invB = () => evalB().invariants[idx()];
                    const delta = () => invB().measured - invA.measured;
                    const improved = () => (invA.comparison === "<=" ? delta() < 0 : delta() > 0);
                    return (
                      <tr>
                        <td>
                          <span class="mono" style={{ color: "var(--muted)", "margin-right": "5px" }}>
                            {invA.id}
                          </span>
                          <span style={{ "font-size": "12px" }}>{invA.title}</span>
                        </td>
                        <td class="num">
                          <span class={`pill ${invA.status}`}>
                            {invA.measured} {invA.unit}
                          </span>
                        </td>
                        <td class="num">
                          <span class={`pill ${invB().status}`}>
                            {invB().measured} {invB().unit}
                          </span>
                        </td>
                        <td
                          class="num"
                          style={{
                            color:
                              Math.abs(delta()) < 1e-6
                                ? "var(--muted)"
                                : improved()
                                  ? "#4ade80"
                                  : "#f87171",
                          }}
                        >
                          {delta() > 0 ? "+" : ""}
                          {delta().toFixed(2)}
                        </td>
                      </tr>
                    );
                  }}
                </For>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
