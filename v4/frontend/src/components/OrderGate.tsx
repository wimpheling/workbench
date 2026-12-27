import { For, Show, createEffect, createSignal } from "solid-js";
import { limitText, parseMeasurements } from "../measurements";
import type { VariantEvaluation } from "../types";

export interface OrderGateProps {
  evaluation: VariantEvaluation;
  busy: boolean;
  onMeasure: (values: Record<string, number>) => void;
}

export default function OrderGate(props: OrderGateProps) {
  const [draft, setDraft] = createSignal<Record<string, string>>({});
  createEffect(() => {
    const saved = props.evaluation.design.variant.measurements ?? {};
    setDraft(Object.fromEntries(Object.entries(saved).map(([k, v]) => [k, String(v)])));
  });

  const verdict = (): [string, string] => {
    const order = props.evaluation.order;
    if (order?.ready_to_order) return ["pass", "Ready"];
    if (!order?.digital_pass || order.measurements.some((m) => m.status === "fail")) return ["fail", "No"];
    return ["unknown", "Measure first"];
  };

  return (
    <Show when={props.evaluation.order}>
      {(order) => (
        <div class="card" data-testid="order-gate">
          <div class="card-header">
            <h3 class="card-title">Can I order this?</h3>
            <span class={`pill ${verdict()[0]}`}>{verdict()[1]}</span>
          </div>
          <p class="inv-msg">{order().summary}</p>
          <For each={order().failed_checks}>{(f) => <div class="inv-row fail">{f}</div>}</For>
          <Show when={order().measurements.length > 0}>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                props.onMeasure(parseMeasurements(draft()));
              }}
            >
              <div class="inv-list">
                <For each={order().measurements}>
                  {(m) => (
                    <label class={`inv-row ${m.status}`}>
                      <div>
                        <div class="inv-title">{m.title}</div>
                        <div class="inv-msg">{m.how}</div>
                        <div class="inv-msg">
                          Design assumes {m.design_value} {m.unit}; must be {limitText(m)}.
                        </div>
                      </div>
                      <input
                        class="measure-input mono"
                        inputmode="decimal"
                        aria-label={`${m.title} (${m.unit})`}
                        placeholder={m.unit}
                        value={draft()[m.id] ?? ""}
                        onInput={(e) => setDraft({ ...draft(), [m.id]: e.currentTarget.value })}
                      />
                    </label>
                  )}
                </For>
              </div>
              <button class="btn primary" type="submit" disabled={props.busy} style={{ "margin-top": "8px" }}>
                {props.busy ? "Checking…" : "Check measurements"}
              </button>
            </form>
            <details style={{ "margin-top": "8px" }}>
              <summary class="inv-title">What simulation cannot prove</summary>
              <ul class="inv-msg">
                <For each={order().physical_only}>{(t) => <li>{t}</li>}</For>
              </ul>
            </details>
          </Show>
        </div>
      )}
    </Show>
  );
}
