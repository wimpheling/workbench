import type { MeasurementItem } from "./types";

export function limitText(m: Pick<MeasurementItem, "accept_min" | "accept_max" | "unit">): string {
  const parts = [
    m.accept_min != null ? `at least ${m.accept_min}` : "",
    m.accept_max != null ? `at most ${m.accept_max}` : "",
  ].filter(Boolean);
  return parts.length ? `${parts.join(", ")} ${m.unit}` : "any value";
}

export function parseMeasurements(draft: Record<string, string>): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [id, raw] of Object.entries(draft)) {
    const v = Number(raw.trim().replace(",", "."));
    if (raw.trim() !== "" && Number.isFinite(v)) out[id] = v;
  }
  return out;
}
