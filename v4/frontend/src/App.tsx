import { For, Show, createMemo, createSignal, onMount } from "solid-js";
import { compareVariantsApi, fetchPresetComparison, fetchVariantsMetadata } from "./api";
import BomPage from "./pages/BomPage";
import EvalsPage from "./pages/EvalsPage";
import PreviewPage from "./pages/PreviewPage";
import type { OptionChoice, VariantEvaluation, VariantSpec } from "./types";

type PageTab = "preview" | "bom" | "evals";

export default function App() {
  const [page, setPage] = createSignal<PageTab>("preview");
  const [evaluations, setEvaluations] = createSignal<VariantEvaluation[]>([]);
  const [recommendedId, setRecommendedId] = createSignal("");
  const [paretoIds, setParetoIds] = createSignal<string[]>([]);
  const [selectedId, setSelectedId] = createSignal("");
  const [options, setOptions] = createSignal<Record<string, OptionChoice[]>>({});
  const [loading, setLoading] = createSignal(true);
  const [evaluatingCustom, setEvaluatingCustom] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);

  onMount(async () => {
    try {
      const [meta, cmp] = await Promise.all([
        fetchVariantsMetadata(),
        fetchPresetComparison(),
      ]);
      setOptions(meta.options);
      setEvaluations(cmp.evaluations);
      setRecommendedId(cmp.recommended_variant_id);
      setParetoIds(cmp.pareto_frontier_ids);
      setSelectedId(cmp.recommended_variant_id || cmp.evaluations[0]?.design.variant.id || "");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  });

  const activeEval = createMemo(
    () =>
      evaluations().find((e) => e.design.variant.id === selectedId()) ??
      evaluations()[0]
  );

  async function handleAddCustomVariant(spec: VariantSpec) {
    try {
      setEvaluatingCustom(true);
      setError(null);
      const currentSpecs = evaluations().map((e) => e.design.variant);
      const filtered = currentSpecs.filter((s) => s.id !== spec.id);
      const cmp = await compareVariantsApi([...filtered, spec]);
      setEvaluations(cmp.evaluations);
      setRecommendedId(cmp.recommended_variant_id);
      setParetoIds(cmp.pareto_frontier_ids);
      setSelectedId(spec.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setEvaluatingCustom(false);
    }
  }

  return (
    <div class="app-shell">
      <header class="topbar">
        <div class="brand">
          <div class="brand-mark">V4</div>
          <div>
            <div class="brand-title">Workbench Physics Studio</div>
            <div class="brand-sub">Shapeoko 5 Pro 4×4 · FEA + MuJoCo + A/B Evals</div>
          </div>
        </div>

        <nav class="nav-tabs" aria-label="Main navigation">
          <button
            class={`nav-tab ${page() === "preview" ? "active" : ""}`}
            onClick={() => setPage("preview")}
          >
            Preview
          </button>
          <button
            class={`nav-tab ${page() === "bom" ? "active" : ""}`}
            onClick={() => setPage("bom")}
          >
            BOM
          </button>
          <button
            class={`nav-tab ${page() === "evals" ? "active" : ""}`}
            onClick={() => setPage("evals")}
          >
            Evals ({evaluations().length})
          </button>
        </nav>

        <div class="topbar-right">
          <Show when={activeEval()}>
            {(ev) => (
              <div class="variant-select-wrap">
                <label for="global-variant-select">Active</label>
                <select
                  id="global-variant-select"
                  value={ev().design.variant.id}
                  onChange={(e) => setSelectedId(e.currentTarget.value)}
                >
                  <For each={evaluations()}>
                    {(item) => (
                      <option value={item.design.variant.id}>
                        {item.design.variant.id === recommendedId() ? "★ " : ""}
                        {item.design.variant.id} (€
                        {item.bom.total_price_eur.nominal.toFixed(0)})
                      </option>
                    )}
                  </For>
                </select>
                <span class={`pill ${ev().scorecard.all_hard_passed ? "pass" : "fail"}`}>
                  {ev().scorecard.hard_invariants_passed}/{ev().scorecard.hard_invariants_total}
                </span>
              </div>
            )}
          </Show>
        </div>
      </header>

      <main class="page-wrap">
        <Show when={error()}>
          {(msg) => <div class="error-banner">{msg()}</div>}
        </Show>

        <Show
          when={!loading() && activeEval()}
          fallback={
            <div class="loading-banner">
              Running 3D Semi-Rigid FEA + MuJoCo dynamics across preset variants…
            </div>
          }
        >
          <Show when={page() === "preview"}>
            <PreviewPage
              evaluations={evaluations()}
              selectedId={selectedId()}
              onSelectVariant={setSelectedId}
              recommendedId={recommendedId()}
            />
          </Show>

          <Show when={page() === "bom" && activeEval()}>
            <BomPage evaluation={activeEval()!} />
          </Show>

          <Show when={page() === "evals"}>
            <EvalsPage
              evaluations={evaluations()}
              recommendedId={recommendedId()}
              paretoIds={paretoIds()}
              selectedId={selectedId()}
              options={options()}
              evaluatingCustom={evaluatingCustom()}
              onSelectForPreview={(id) => {
                setSelectedId(id);
                setPage("preview");
              }}
              onOpenBom={(id) => {
                setSelectedId(id);
                setPage("bom");
              }}
              onAddCustomVariant={handleAddCustomVariant}
            />
          </Show>
        </Show>
      </main>
    </div>
  );
}
