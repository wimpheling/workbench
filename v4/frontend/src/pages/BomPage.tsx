import { For, Show, createMemo, createSignal } from "solid-js";
import { downloadExport } from "../api";
import type { VariantEvaluation } from "../types";

export interface BomPageProps {
  evaluation: VariantEvaluation;
}

export default function BomPage(props: BomPageProps) {
  const [search, setSearch] = createSignal("");
  const [categoryFilter, setCategoryFilter] = createSignal("all");
  const [viewMode, setViewMode] = createSignal<"bom" | "cutlist">("bom");
  const [exporting, setExporting] = createSignal<string | null>(null);

  const categories = createMemo(() => {
    const set = new Set(props.evaluation.bom.lines.map((l) => l.category));
    return ["all", ...Array.from(set).sort()];
  });

  const filteredLines = createMemo(() => {
    const q = search().trim().toLowerCase();
    const cat = categoryFilter();
    return props.evaluation.bom.lines.filter((line) => {
      if (cat !== "all" && line.category !== cat) return false;
      if (!q) return true;
      return (
        line.name.toLowerCase().includes(q) ||
        line.catalog_id.toLowerCase().includes(q) ||
        line.supplier.toLowerCase().includes(q) ||
        line.product_code.toLowerCase().includes(q)
      );
    });
  });

  const maxCatCost = createMemo(() =>
    Math.max(1, ...Object.values(props.evaluation.bom.cost_by_category_eur))
  );

  async function handleExport(fmt: "bom.csv" | "cutlist.csv" | "panels.dxf" | "report.json") {
    try {
      setExporting(fmt);
      await downloadExport(fmt, props.evaluation.design.variant);
    } finally {
      setExporting(null);
    }
  }

  function provPillClass(prov: string): string {
    if (prov === "verified-spec") return "pass";
    if (prov === "datasheet-estimate") return "info";
    return "warn";
  }

  return (
    <div>
      {/* Top KPI summary */}
      <div class="kpi-row" style={{ "margin-bottom": "14px" }}>
        <div class="kpi-box">
          <div class="kpi-label">Estimated Total (Nominal)</div>
          <div class="kpi-value">€{props.evaluation.bom.total_price_eur.nominal.toFixed(0)}</div>
          <div class="kpi-sub">
            Range: €{props.evaluation.bom.total_price_eur.min.toFixed(0)} – €
            {props.evaluation.bom.total_price_eur.max.toFixed(0)}
          </div>
        </div>
        <div class="kpi-box">
          <div class="kpi-label">Total Mass</div>
          <div class="kpi-value">{props.evaluation.bom.total_mass_kg.toFixed(1)} kg</div>
          <div class="kpi-sub">{props.evaluation.mountability.unique_sku_count} unique SKUs</div>
        </div>
        <div class="kpi-box">
          <div class="kpi-label">Assembly Effort</div>
          <div class="kpi-value">
            {props.evaluation.mountability.estimated_assembly_hours.nominal} h
          </div>
          <div class="kpi-sub">
            {props.evaluation.mountability.total_fastener_count} fasteners ·{" "}
            {props.evaluation.mountability.onsite_metal_ops_count} metal ops
          </div>
        </div>
        <div class="kpi-box">
          <div class="kpi-label">Roof Panel Service</div>
          <div class="kpi-value">
            {props.evaluation.mountability.roof_panel_removal_seconds} s
          </div>
          <div class="kpi-sub">
            {props.evaluation.mountability.roof_fastener_count} roof fasteners
          </div>
        </div>
        <div class="kpi-box">
          <div class="kpi-label">Sourced Cost Confidence</div>
          <div class="kpi-value">{props.evaluation.bom.verified_cost_share_pct}%</div>
          <div class="kpi-sub">Verified + datasheet-backed €</div>
        </div>
      </div>

      {/* Cost breakdown by category */}
      <div class="card" style={{ "margin-bottom": "14px" }}>
        <div class="card-header">
          <h3 class="card-title">Cost Breakdown by Category (€ Nominal)</h3>
          <div style={{ display: "flex", gap: "6px", "flex-wrap": "wrap" }}>
            <button
              class="btn"
              disabled={exporting() !== null}
              onClick={() => handleExport("bom.csv")}
            >
              Export BOM CSV
            </button>
            <button
              class="btn"
              disabled={exporting() !== null}
              onClick={() => handleExport("cutlist.csv")}
            >
              Export Cut List CSV
            </button>
            <button
              class="btn"
              disabled={exporting() !== null}
              onClick={() => handleExport("panels.dxf")}
            >
              Export 1:1 Panels DXF
            </button>
            <button
              class="btn"
              disabled={exporting() !== null}
              onClick={() => handleExport("report.json")}
            >
              Full JSON Report
            </button>
          </div>
        </div>
        <div class="cat-bars">
          <For each={Object.entries(props.evaluation.bom.cost_by_category_eur)}>
            {([cat, eur]) => (
              <div class="cat-bar-item">
                <div style={{ display: "flex", "justify-content": "space-between", "font-size": "12px" }}>
                  <span style={{ "text-transform": "capitalize" }}>{cat}</span>
                  <strong class="mono">€{eur.toFixed(0)}</strong>
                </div>
                <div class="bar-track">
                  <div
                    class="bar-fill"
                    style={{ width: `${Math.max(4, (eur / maxCatCost()) * 100)}%` }}
                  />
                </div>
              </div>
            )}
          </For>
        </div>
      </div>

      {/* Mounting notes */}
      <Show when={props.evaluation.mountability.notes.length > 0}>
        <div class="card" style={{ "margin-bottom": "14px" }}>
          <div class="card-header">
            <h3 class="card-title">Mounting & Fabrication Notes</h3>
            <span class="pill info">
              Mountability Score: {props.evaluation.mountability.score_0_to_100}/100
            </span>
          </div>
          <ul style={{ margin: 0, "padding-left": "18px", color: "var(--muted)", "line-height": 1.6 }}>
            <For each={props.evaluation.mountability.notes}>{(n) => <li>{n}</li>}</For>
            <Show when={props.evaluation.mountability.onsite_ops_list.length > 0}>
              <li>
                On-site prep / special operations:{" "}
                <span class="mono">
                  {props.evaluation.mountability.onsite_ops_list.join(", ")}
                </span>
              </li>
            </Show>
          </ul>
        </div>
      </Show>

      {/* Filter & View Switch */}
      <div class="toolbar">
        <div style={{ display: "flex", gap: "8px", "flex-wrap": "wrap" }}>
          <button
            class={`btn ${viewMode() === "bom" ? "primary" : ""}`}
            onClick={() => setViewMode("bom")}
          >
            Supplier BOM ({props.evaluation.bom.lines.length})
          </button>
          <button
            class={`btn ${viewMode() === "cutlist" ? "primary" : ""}`}
            onClick={() => setViewMode("cutlist")}
          >
            Cut List ({props.evaluation.design.beams.length} bars ·{" "}
            {props.evaluation.design.panels.length} panels)
          </button>
        </div>

        <Show when={viewMode() === "bom"}>
          <div style={{ display: "flex", gap: "8px", "flex-wrap": "wrap" }}>
            <input
              type="text"
              placeholder="Search SKU, supplier, part..."
              value={search()}
              onInput={(e) => setSearch(e.currentTarget.value)}
            />
            <select
              value={categoryFilter()}
              onChange={(e) => setCategoryFilter(e.currentTarget.value)}
            >
              <For each={categories()}>
                {(c) => (
                  <option value={c}>
                    {c === "all" ? "All categories" : c.toUpperCase()}
                  </option>
                )}
              </For>
            </select>
          </div>
        </Show>
      </div>

      {/* BOM Table */}
      <Show when={viewMode() === "bom"}>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Item & Code</th>
                <th>Category</th>
                <th>Supplier</th>
                <th class="num">Qty</th>
                <th class="num">Size / Mass</th>
                <th class="num">Min €</th>
                <th class="num">Nominal €</th>
                <th class="num">Max €</th>
                <th>Provenance</th>
              </tr>
            </thead>
            <tbody>
              <For each={filteredLines()}>
                {(line) => (
                  <tr>
                    <td>
                      <div style={{ "font-weight": 600 }}>{line.name}</div>
                      <div class="mono" style={{ "font-size": "11px", color: "var(--muted)" }}>
                        {line.product_code}
                        {line.notes ? ` · ${line.notes}` : ""}
                      </div>
                    </td>
                    <td style={{ "text-transform": "capitalize" }}>{line.category}</td>
                    <td style={{ color: "var(--muted)" }}>{line.supplier}</td>
                    <td class="num">
                      {line.quantity} {line.unit}
                    </td>
                    <td class="num">
                      {line.total_length_m > 0
                        ? `${line.total_length_m} m`
                        : line.total_area_m2 > 0
                          ? `${line.total_area_m2} m²`
                          : "—"}
                      <div style={{ "font-size": "11px", color: "var(--muted)" }}>
                        {line.mass_kg} kg
                      </div>
                    </td>
                    <td class="num" style={{ color: "var(--muted)" }}>
                      €{line.total_price_eur.min.toFixed(0)}
                    </td>
                    <td class="num">
                      <strong>€{line.total_price_eur.nominal.toFixed(0)}</strong>
                    </td>
                    <td class="num" style={{ color: "var(--muted)" }}>
                      €{line.total_price_eur.max.toFixed(0)}
                    </td>
                    <td>
                      <span class={`pill ${provPillClass(line.provenance)}`}>
                        {line.provenance}
                      </span>
                    </td>
                  </tr>
                )}
              </For>
            </tbody>
          </table>
        </div>
      </Show>

      {/* Cut List Table */}
      <Show when={viewMode() === "cutlist"}>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Part ID</th>
                <th>Name</th>
                <th>Profile / Material</th>
                <th>Assembly</th>
                <th class="num">Cut Dimensions (mm)</th>
              </tr>
            </thead>
            <tbody>
              <For each={props.evaluation.design.beams}>
                {(bm) => (
                  <tr>
                    <td class="mono">{bm.id}</td>
                    <td>{bm.name}</td>
                    <td class="mono">{bm.catalog_id}</td>
                    <td>{bm.assembly}</td>
                    <td class="num">
                      <strong>{bm.length_mm.toFixed(1)}</strong> × {bm.section_width_mm} ×{" "}
                      {bm.section_height_mm}
                    </td>
                  </tr>
                )}
              </For>
              <For each={props.evaluation.design.panels}>
                {(pnl) => {
                  const sorted = [...pnl.size_mm].sort((a, b) => a - b);
                  return (
                    <tr>
                      <td class="mono">{pnl.id}</td>
                      <td>{pnl.name}</td>
                      <td class="mono">{pnl.catalog_id}</td>
                      <td>{pnl.assembly}</td>
                      <td class="num">
                        <strong>
                          {sorted[2].toFixed(1)} × {sorted[1].toFixed(1)}
                        </strong>{" "}
                        × {sorted[0].toFixed(1)}
                      </td>
                    </tr>
                  );
                }}
              </For>
            </tbody>
          </table>
        </div>
      </Show>
    </div>
  );
}
