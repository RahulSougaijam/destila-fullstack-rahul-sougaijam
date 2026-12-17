import type { ChaseItem, ScoreResp } from "./api"
import { MONTH_NAME, money, pct, shortDate } from "./format"

/** When to act, in a few words, for the summary line. */
export function when(i: Pick<ChaseItem, "kind" | "decide_by" | "need_date">, asOf: string): string {
  if (i.kind === "with_supplier") return i.need_date ? `needed by ${shortDate(i.need_date)}` : ""
  if (!i.decide_by) return "as soon as possible"
  return i.decide_by >= asOf ? `by ${shortDate(i.decide_by)}` : `overdue since ${shortDate(i.decide_by)}`
}

/** The 3-line plain-text update (WhatsApp / email). Built only from the same API data the screens show. */
export function buildSummary(s: ScoreResp, top: ChaseItem[], asOf: string): string {
  const h = s.headline
  const name = MONTH_NAME[h.month] ?? h.month
  const verb = h.final ? "was built" : "will get built"
  const l1 = h.final
    ? `${name} plan: ${pct(h.score_month)} ${verb} (${money("month", h.built_value_so_far_in_month)} of ${money("month", h.planned_value)}).`
    : `${name} plan: ${pct(h.score_month)} ${verb} (likely ${pct(h.score_month_p10)}–${pct(h.score_month_p90)}), ${money("month", h.exp_value_month)} of ${money("month", h.planned_value)}.`
  const cause = [...s.causes].filter((c) => c.value > 0).sort((a, b) => b.value - a.value)[0]
  const l2 = h.final ? `Not built: ${money("month", h.value_at_risk_month)}.`
    : cause ? `Biggest hold-up: ${cause.label.toLowerCase()}, ${money("cause", cause.value)}.` : "Nothing is holding it back."
  const l3 = top.length
    ? `Do first: ${top.slice(0, 3).map((i, n) => `${n + 1}) ${i.action.replace(/ \(.*\)$/, "")} (${i.owner}, ${when(i, asOf)})`).join(" ")}`
    : "Nothing left to chase."
  return `${l1}\n${l2}\n${l3}`
}
