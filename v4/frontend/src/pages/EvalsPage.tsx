import { For, Show, createMemo, createSignal } from "solid-js";
import type { OptionChoice, VariantEvaluation, VariantSpec } from "../types";

export interface EvalsPageProps {
  evaluations: VariantEvaluation[];
  recommendedId: string;
  paretoIds: string[];
  selectedId: string;
  options: Record<string, OptionChoice[]>;
  evaluatingCustom: boolean;
  onSelectForPreview: (id: string) => void;
  onOpenBom: (id: string) => void;
  onAddCustomVariant: (spec: VariantSpec) => Promise<void>;
}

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

  const [diffA, setDiffA] = createSignal("v3-baseline");
  const [diffB, setDiffB] = createSignal(props.recommendedId);

  function cloneIntoBuilder(spec: VariantSpec) {
    setDraft({
      ...spec,
      dimensions: { ...spec.dimensions },
      id: `${spec.id}-mod-${Date.now().toString().slice(-3)}`,
      name: `${spec.name.split(" (")[0]} (Custom)`,
    });
  }

  function updateField<K extends keyof VariantSpec>(key: K, value: VariantSpec[K]) {
    setDraft((prev) => ({ ...prev, [key]: value }));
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
    await props.onAddCustomVariant({ ...spec, id: cleanId });
    setDraft((prev) => ({
      ...prev,
      id: `custom-${Date.now().toString().slice(-4)}`,
    }));
  }

  // Pareto plot coordinate scaling (X = Nominal Price EUR, Y = Solidity 0-100)
  const plotBounds = createMemo(() => {
    const prices = props.evaluations.map((e) => e.bom.total_price_eur.nominal);
    const minP = Math.floor((Math.min(...prices) - 100) / 100) * 100;
    const maxP = Math.ceil((Math.max(...prices) + 100) / 100) * 100;
    return { minP, maxP: Math.max(minP + 400, maxP) };
  });

  const evalA = createMemo(
    () => props.evaluations.find((e) => e.design.variant.id === diffA()) ?? props.evaluations[0]
  );
  const evalB = createMemo(
    () => props.evaluations.find((e) => e.design.variant.id === diffB()) ?? props.evaluations[1] ?? props.evaluations[0]
  );

  function scoreColor(val: number): string {
    if (val >= 75) return "#22c55e";
    if (val >= 45) return "#eab308";
    return "#ef4444";
  }

  return (
    <div>
      {/* Top Row: Pareto Trade-Off Chart + Variant Configurator */}
      <div class="evals-top-grid">
        {/* Pareto Chart */}
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Pareto Trade-Off: Solidity vs Price (dot size = Mountability)</h3>
            <span class="pill info">Click any point to inspect in Preview</span>
          </div>
          <svg
            viewBox="0 0 560 300"
            style={{ width: "100%", height: "auto", background: "var(--surface-2)", "border-radius": "8px" }}
          >
            {/* Gridlines */}
            {[20, 40, 60, 80, 100].map((s) => {
              const y = 260 - (s / 100) * 220;
              return (
                <>
                  <line x1="56" y1={y} x2="535" y2={y} stroke="#243247" stroke-dasharray="3 3" />
                  <text x="48" y={y + 4} fill="#8fa3bd" font-size="10" text-anchor="end">
                    {s}
                  </text>
                </>
              );
            })}
            {/* Axes labels */}
            <text x="295" y="292" fill="#8fa3bd" font-size="11" text-anchor="middle">
              Estimated Price (€ Nominal — Lower is Better ←)
            </text>
            <text
              x="16"
              y="150"
              fill="#8fa3bd"
              font-size="11"
              text-anchor="middle"
              transform="rotate(-90 16 150)"
            >
              Solidity Score (0–100)
            </text>

            {/* X ticks */}
            {[0, 0.25, 0.5, 0.75, 1].map((t) => {
              const p = plotBounds().minP + t * (plotBounds().maxP - plotBounds().minP);
              const x = 56 + t * 475;
              return (
                <text x={x} y="276" fill="#8fa3bd" font-size="10" text-anchor="middle">
                  €{p.toFixed(0)}
                </text>
              );
            })}

            {/* Data points */}
            <For each={props.evaluations}>
              {(ev) => {
                const { minP, maxP } = plotBounds();
                const x = 56 + ((ev.bom.total_price_eur.nominal - minP) / (maxP - minP)) * 475;
                const y = 260 - (ev.scorecard.solidity_score / 100) * 220;
                const r = 6 + (ev.scorecard.mountability_score / 100) * 9;
                const isRec = ev.design.variant.id === props.recommendedId;
                const isPareto = props.paretoIds.includes(ev.design.variant.id);
                const pass = ev.scorecard.all_hard_passed;
                const fill = !pass ? "rgba(239,68,68,0.28)" : isRec ? "#22c55e" : "#38bdf8";
                const stroke = !pass ? "#ef4444" : isPareto ? "#facc15" : "#7dd3fc";
                return (
                  <g
                    style={{ cursor: "pointer" }}
                    onClick={() => props.onSelectForPreview(ev.design.variant.id)}
                  >
                    <circle
                      cx={x}
                      cy={y}
                      r={r}
                      fill={fill}
                      stroke={stroke}
                      stroke-width={isRec ? 3 : 2}
                    />
                    <text
                      x={x}
                      y={y - r - 5}
                      fill="#e6edf7"
                      font-size="10"
                      font-weight={isRec ? "700" : "500"}
                      text-anchor="middle"
                    >
                      {ev.design.variant.id}
                    </text>
                  </g>
                );
              }}
            </For>
          </svg>
          <div style={{ display: "flex", gap: "14px", "margin-top": "8px", "font-size": "11px", color: "var(--muted)", "flex-wrap": "wrap" }}>
            <span>● Green = Recommended (All Hard Pass)</span>
            <span>● Blue = All Hard Pass</span>
            <span>○ Red = Fails Hard Invariant(s)</span>
            <span>◯ Gold Ring = Pareto Optimal</span>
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
                <label>Height (mm)</label>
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
                <label>Frame Extrusion</label>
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

      {/* Full A/B Comparison Matrix */}
      <div class="card" style={{ "margin-bottom": "16px" }}>
        <div class="card-header">
          <h3 class="card-title">A/B Comparison Matrix ({props.evaluations.length} Variations)</h3>
          <span style={{ "font-size": "12px", color: "var(--muted)" }}>
            All FEA drift/sag figures shown under conservative (lower-bound) joint stiffness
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
                <th class="num">Overall</th>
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
              <For each={props.evaluations}>
                {(ev) => {
                  const v = ev.design.variant;
                  const sc = ev.scorecard;
                  const f = ev.fea;
                  const m = ev.mujoco;
                  const isRec = v.id === props.recommendedId;
                  const isPareto = props.paretoIds.includes(v.id);
                  return (
                    <tr class={v.id === props.selectedId ? "selected-row" : ""}>
                      <td>
                        <div style={{ "font-weight": 600, display: "flex", "align-items": "center", gap: "6px", "flex-wrap": "wrap" }}>
                          <span>{v.id}</span>
                          <Show when={isRec}>
                            <span class="pill pass">Recommended</span>
                          </Show>
                          <Show when={isPareto && !isRec}>
                            <span class="pill info">Pareto</span>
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
                        <strong>{sc.overall_score}</strong>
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

      {/* Head-to-Head Invariant Diff */}
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Head-to-Head A/B Invariant Diff</h3>
          <div style={{ display: "flex", gap: "8px", "align-items": "center", "flex-wrap": "wrap" }}>
            <select value={diffA()} onChange={(e) => setDiffA(e.currentTarget.value)}>
              <For each={props.evaluations}>
                {(ev) => <option value={ev.design.variant.id}>A: {ev.design.variant.id}</option>}
              </For>
            </select>
            <span style={{ color: "var(--muted)" }}>vs</span>
            <select value={diffB()} onChange={(e) => setDiffB(e.currentTarget.value)}>
              <For each={props.evaluations}>
                {(ev) => <option value={ev.design.variant.id}>B: {ev.design.variant.id}</option>}
              </For>
            </select>
          </div>
        </div>

        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Invariant</th>
                <th>Limit</th>
                <th class="num">A: {evalA().design.variant.id}</th>
                <th class="num">B: {evalB().design.variant.id}</th>
                <th class="num">Delta (B − A)</th>
              </tr>
            </thead>
            <tbody>
              <For each={evalA().invariants}>
                {(invA, idx) => {
                  const invB = () => evalB().invariants[idx()];
                  const delta = () => invB().measured - invA.measured;
                  const improved = () =>
                    invA.comparison === "<=" ? delta() < 0 : delta() > 0;
                  return (
                    <tr>
                      <td>
                        <span class="mono" style={{ color: "var(--muted)", "margin-right": "6px" }}>
                          {invA.id}
                        </span>
                        {invA.title}
                      </td>
                      <td class="mono">
                        {invA.comparison} {invA.limit} {invA.unit}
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
                        {delta().toFixed(2)} {invA.unit}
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
  );
}
