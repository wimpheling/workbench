import { For, Show, createEffect, createMemo, createSignal, onCleanup, onMount } from "solid-js";
import { compareVariantsApi, evaluateVariantApi, fetchVariantsMetadata } from "./api";
import AssemblyPage from "./pages/AssemblyPage";
import BomPage from "./pages/BomPage";
import EvalsPage from "./pages/EvalsPage";
import PreviewPage from "./pages/PreviewPage";
import type { OptionChoice, VariantEvaluation, VariantSpec } from "./types";

type PageTab = "preview" | "assembly" | "bom" | "evals";
const MEASURE_STORAGE_KEY = "workbench_v4_measurements";
const CUSTOM_STORAGE_KEY = "workbench_v4_custom_variants";

function readInitialTab(): PageTab {
  const hash = window.location.hash.replace("#", "").toLowerCase();
  if (hash === "assembly" || hash === "bom" || hash === "evals" || hash === "preview") {
    return hash;
  }
  return "preview";
}

function withSavedMeasurements(spec: VariantSpec): VariantSpec {
  if (spec.detail_level !== "order") return spec;
  try {
    const saved = JSON.parse(window.localStorage.getItem(MEASURE_STORAGE_KEY) ?? "{}");
    return saved && typeof saved === "object" ? { ...spec, measurements: saved } : spec;
  } catch {
    return spec;
  }
}

function loadSavedCustomVariants(): VariantSpec[] {
  try {
    const raw = window.localStorage.getItem(CUSTOM_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as VariantSpec[]) : [];
  } catch {
    return [];
  }
}

export default function App() {
  const [page, setPage] = createSignal<PageTab>(readInitialTab());
  const [evaluations, setEvaluations] = createSignal<VariantEvaluation[]>([]);
  const [presetIds, setPresetIds] = createSignal<string[]>([]);
  const [recommendedId, setRecommendedId] = createSignal("");
  const [paretoIds, setParetoIds] = createSignal<string[]>([]);
  const [selectedId, setSelectedId] = createSignal("");
  const [options, setOptions] = createSignal<Record<string, OptionChoice[]>>({});
  const [loading, setLoading] = createSignal(true);
  const [evaluatingCustom, setEvaluatingCustom] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);

  createEffect(() => {
    window.location.hash = page();
  });

  onMount(() => {
    const onHashChange = () => {
      const next = readInitialTab();
      if (next !== page()) setPage(next);
    };
    window.addEventListener("hashchange", onHashChange);
    onCleanup(() => window.removeEventListener("hashchange", onHashChange));
  });

  onMount(async () => {
    try {
      const meta = await fetchVariantsMetadata();
      setOptions(meta.options);
      setPresetIds(meta.presets.map((p) => p.id));

      const savedCustom = loadSavedCustomVariants().filter(
        (c) => !meta.presets.some((p) => p.id === c.id)
      );
      const cmp = await compareVariantsApi([
        ...meta.presets.map(withSavedMeasurements),
        ...savedCustom,
      ]);
      setEvaluations(cmp.evaluations);
      setRecommendedId(cmp.recommended_variant_id);
      setParetoIds(cmp.pareto_frontier_ids);
      // Open on the aluminium design; the plywood one is an alternative to pick, whichever scores higher.
      const main = cmp.evaluations.find((e) => e.design.variant.id === "hybrid-3060-hinged");
      setSelectedId(main?.design.variant.id || cmp.recommended_variant_id || cmp.evaluations[0]?.design.variant.id || "");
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

  function persistCustoms(allSpecs: VariantSpec[]) {
    const presets = new Set(presetIds());
    const customs = allSpecs.filter((s) => !presets.has(s.id));
    try {
      window.localStorage.setItem(CUSTOM_STORAGE_KEY, JSON.stringify(customs));
    } catch {
      // ignore storage quota errors
    }
  }

  async function handleMeasure(values: Record<string, number>) {
    const current = activeEval();
    if (!current) return;
    try {
      setEvaluatingCustom(true);
      setError(null);
      const next = await evaluateVariantApi({ ...current.design.variant, measurements: values });
      window.localStorage.setItem(MEASURE_STORAGE_KEY, JSON.stringify(values));
      setEvaluations(
        evaluations().map((e) => (e.design.variant.id === next.design.variant.id ? next : e))
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setEvaluatingCustom(false);
    }
  }

  async function handleAddCustomVariant(spec: VariantSpec) {
    try {
      setEvaluatingCustom(true);
      setError(null);
      const currentSpecs = evaluations().map((e) => e.design.variant);
      const nextSpecs = [...currentSpecs.filter((s) => s.id !== spec.id), spec];
      const cmp = await compareVariantsApi(nextSpecs);
      persistCustoms(nextSpecs);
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

  async function handleDeleteCustomVariant(id: string) {
    const currentSpecs = evaluations().map((e) => e.design.variant);
    const nextSpecs = currentSpecs.filter((s) => s.id !== id);
    if (!nextSpecs.length) return;
    const cmp = await compareVariantsApi(nextSpecs);
    persistCustoms(nextSpecs);
    setEvaluations(cmp.evaluations);
    setRecommendedId(cmp.recommended_variant_id);
    setParetoIds(cmp.pareto_frontier_ids);
    if (selectedId() === id) {
      setSelectedId(cmp.recommended_variant_id);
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
            class={`nav-tab ${page() === "assembly" ? "active" : ""}`}
            onClick={() => setPage("assembly")}
          >
            Assembly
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
                      <option
                        value={item.design.variant.id}
                        selected={item.design.variant.id === ev().design.variant.id}
                      >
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
              Loading designs… The first load after a design change runs the simulations and takes about 30 seconds.
            </div>
          }
        >
          <Show when={page() === "preview"}>
            <PreviewPage
              evaluations={evaluations()}
              selectedId={selectedId()}
              onSelectVariant={setSelectedId}
              recommendedId={recommendedId()}
              busy={evaluatingCustom()}
              onMeasure={handleMeasure}
            />
          </Show>

          <Show when={page() === "assembly" && activeEval()}>
            <AssemblyPage evaluation={activeEval()!} />
          </Show>

          <Show when={page() === "bom" && activeEval()}>
            <BomPage
              evaluation={activeEval()!}
              onOpenAssembly={() => setPage("assembly")}
            />
          </Show>

          <Show when={page() === "evals"}>
            <EvalsPage
              evaluations={evaluations()}
              presetIds={presetIds()}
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
              onDeleteCustomVariant={handleDeleteCustomVariant}
            />
          </Show>
        </Show>
      </main>
    </div>
  );
}
