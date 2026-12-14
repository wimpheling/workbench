import type {
  ComparisonSummary,
  VariantEvaluation,
  VariantSpec,
  VariantsMetadata,
} from "./types";

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`HTTP ${res.status}: ${txt}`);
  }
  return (await res.json()) as T;
}

export async function fetchVariantsMetadata(): Promise<VariantsMetadata> {
  return jsonFetch<VariantsMetadata>("/api/variants");
}

export async function fetchPresetComparison(): Promise<ComparisonSummary> {
  return jsonFetch<ComparisonSummary>("/api/evals/presets");
}

export async function evaluateVariantApi(spec: VariantSpec): Promise<VariantEvaluation> {
  return jsonFetch<VariantEvaluation>("/api/evaluate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(spec),
  });
}

export async function compareVariantsApi(variants: VariantSpec[]): Promise<ComparisonSummary> {
  return jsonFetch<ComparisonSummary>("/api/evals/compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ variants }),
  });
}

export async function downloadExport(
  fmt: "bom.csv" | "cutlist.csv" | "panels.dxf" | "report.json",
  spec: VariantSpec
): Promise<void> {
  const res = await fetch(`/api/export/${fmt}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(spec),
  });
  if (!res.ok) throw new Error(`Export failed (${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${spec.id}-${fmt}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
