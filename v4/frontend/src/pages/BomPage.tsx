import { For, Show, createMemo, createSignal } from "solid-js";
import { downloadExport, type ExportFormat } from "../api";
import type { BomLineItem, VariantEvaluation } from "../types";

export interface BomPageProps {
  evaluation: VariantEvaluation;
  onOpenAssembly?: () => void;
}

export default function BomPage(props: BomPageProps) {
  const [search, setSearch] = createSignal("");
  const [categoryFilter, setCategoryFilter] = createSignal("all");
  const [groupBySupplier, setGroupBySupplier] = createSignal(false);
  const [viewMode, setViewMode] = createSignal<"bom" | "cutlist" | "assembly">("bom");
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

  const groupedBySupplier = createMemo(() => {
    const map = new Map<string, BomLineItem[]>();
    for (const line of filteredLines()) {
      const list = map.get(line.supplier) ?? [];
      list.push(line);
      map.set(line.supplier, list);
    }
    return Array.from(map.entries()).sort(
      (a, b) =>
        b[1].reduce((s, x) => s + x.total_price_eur.nominal, 0) -
        a[1].reduce((s, x) => s + x.total_price_eur.nominal, 0)
    );
  });

  const maxCatCost = createMemo(() =>
    Math.max(1, ...Object.values(props.evaluation.bom.cost_by_category_eur))
  );

  async function handleExport(fmt: ExportFormat) {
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
          <div class="kpi-label">Sourced Cost Share</div>
          <div class="kpi-value">{props.evaluation.bom.verified_cost_share_pct}%</div>
          <div class="kpi-sub">Verified + datasheet-backed €</div>
        </div>
      </div>

      {/* Cost breakdown + Export Actions */}
      <div class="card" style={{ "margin-bottom": "14px" }}>
        <div class="card-header">
          <h3 class="card-title">Cost Breakdown & Fabrication Exports</h3>
          <div style={{ display: "flex", gap: "6px", "flex-wrap": "wrap" }}>
            <button
              class="btn primary"
              disabled={exporting() !== null}
              onClick={() => handleExport("pack.zip")}
            >
              {exporting() === "pack.zip" ? "Building ZIP..." : "Download Quotation Pack (.zip)"}
            </button>
            <button
              class="btn"
              disabled={exporting() !== null}
              onClick={() => handleExport("assembly.step")}
            >
              3D STEP (.step)
            </button>
            <button
              class="btn"
              disabled={exporting() !== null}
              onClick={() => handleExport("panels.dxf")}
            >
              1:1 DXF (.dxf)
            </button>
            <button
              class="btn"
              disabled={exporting() !== null}
              onClick={() => handleExport("bom.csv")}
            >
              BOM (.csv)
            </button>
            <button
              class="btn"
              disabled={exporting() !== null}
              onClick={() => handleExport("cutlist.csv")}
            >
              Cut List (.csv)
            </button>
            <button
              class="btn"
              disabled={exporting() !== null}
              onClick={() => handleExport("guide.md")}
            >
              Dossier (.md)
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
                <span class="mono">{props.evaluation.mountability.onsite_ops_list.join(", ")}</span>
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
          <button
            class={`btn ${viewMode() === "assembly" ? "primary" : ""}`}
            onClick={() => setViewMode("assembly")}
          >
            Assembly Guide ({props.evaluation.bom.assembly_steps.length} steps)
          </button>
        </div>

        <Show when={viewMode() === "bom"}>
          <div style={{ display: "flex", gap: "8px", "flex-wrap": "wrap", "align-items": "center" }}>
            <button
              class={`btn ${groupBySupplier() ? "active" : ""}`}
              onClick={() => setGroupBySupplier((v) => !v)}
            >
              {groupBySupplier() ? "Grouped by Supplier" : "Group by Supplier"}
            </button>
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

      {/* BOM Table (Flat or Grouped by Supplier) */}
      <Show when={viewMode() === "bom"}>
        <Show
          when={groupBySupplier()}
          fallback={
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
          }
        >
          <div style={{ display: "flex", "flex-direction": "column", gap: "12px" }}>
            <For each={groupedBySupplier()}>
              {([supplier, items]) => {
                const subNom = items.reduce((s, x) => s + x.total_price_eur.nominal, 0);
                const subMin = items.reduce((s, x) => s + x.total_price_eur.min, 0);
                const subMax = items.reduce((s, x) => s + x.total_price_eur.max, 0);
                return (
                  <div class="card">
                    <div class="card-header">
                      <h3 class="card-title">{supplier}</h3>
                      <span class="pill info">
                        €{subNom.toFixed(0)} (€{subMin.toFixed(0)}–€{subMax.toFixed(0)}) ·{" "}
                        {items.length} line(s)
                      </span>
                    </div>
                    <div class="table-scroll">
                      <table>
                        <thead>
                          <tr>
                            <th>Item</th>
                            <th>Code</th>
                            <th class="num">Qty</th>
                            <th class="num">Nominal €</th>
                            <th>Provenance</th>
                          </tr>
                        </thead>
                        <tbody>
                          <For each={items}>
                            {(line) => (
                              <tr>
                                <td>{line.name}</td>
                                <td class="mono">{line.product_code}</td>
                                <td class="num">
                                  {line.quantity} {line.unit}
                                </td>
                                <td class="num">
                                  <strong>€{line.total_price_eur.nominal.toFixed(0)}</strong>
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
                  </div>
                );
              }}
            </For>
          </div>
        </Show>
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

      {/* Dynamic Assembly Guide */}
      <Show when={viewMode() === "assembly"}>
        <Show when={props.onOpenAssembly}>
          <div
            class="card"
            style={{
              "margin-bottom": "12px",
              display: "flex",
              "justify-content": "space-between",
              "align-items": "center",
              gap: "12px",
              "flex-wrap": "wrap",
            }}
          >
            <div>
              <strong>Interactive 3D Visual Assembly Studio</strong>
              <div style={{ "font-size": "12px", color: "var(--muted)", "margin-top": "2px" }}>
                Step through all 7 build stages in 3D with drop-in part insertion, interactive
                workshop checklists, and clickable STEP part lists.
              </div>
            </div>
            <button class="btn primary" onClick={() => props.onOpenAssembly?.()}>
              Open Interactive 3D Visual Assembly →
            </button>
          </div>
        </Show>
        <div class="assembly-grid">
          <For each={props.evaluation.bom.assembly_steps}>
            {(step) => (
              <div class="card">
                <div class="card-header">
                  <h3 class="card-title">
                    Step {step.step_number}: {step.title}
                  </h3>
                  <span class="pill info">
                    ~{step.estimated_minutes} min · {step.people_required}p
                  </span>
                </div>
                <p style={{ margin: "0 0 8px", color: "var(--text)", "line-height": 1.5 }}>
                  {step.details}
                </p>
                <div style={{ "font-size": "11px", color: "var(--muted)" }}>
                  Tools: <span class="mono">{step.tools.join(" · ")}</span>
                </div>
              </div>
            )}
          </For>
        </div>
      </Show>
    </div>
  );
}
