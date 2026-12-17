// The only place numbers are turned into text, so the same number reads the same on every screen.
//
// Money rule (by KIND of number, never by size):
//   crore -> totals: month, day, customer, cause            e.g. "₹8.85 cr"
//   lakh  -> single items: order, plan line, PO, chase item  e.g. "₹68 L", "₹6.6 L"
// Percent rule: whole numbers everywhere ("38%"). Changes are shown in points ("down 0.6 points").

export function crore(rupees: number | null | undefined): string {
  if (rupees == null || Number.isNaN(rupees)) return "–"
  return `₹${(rupees / 1e7).toFixed(2)} cr`
}

export function lakh(rupees: number | null | undefined): string {
  if (rupees == null || Number.isNaN(rupees)) return "–"
  const l = rupees / 1e5
  return `₹${Math.abs(l) < 10 ? l.toFixed(1) : Math.round(l).toLocaleString("en-IN")} L`
}

/** Money by KIND of number (the one rule): totals in crore, single items in lakh.
 *  total: month, day, customer, cause, supplier     item: order, plan line, PO, chase item, part */
export type MoneyKind = "month" | "day" | "customer" | "cause" | "supplier" | "order" | "line" | "po" | "action" | "part"
export const TOTAL_KINDS: MoneyKind[] = ["month", "day", "customer", "cause", "supplier"]
export function money(kind: MoneyKind, rupees: number | null | undefined): string {
  return TOTAL_KINDS.includes(kind) ? crore(rupees) : lakh(rupees)
}

/** One decimal, only where a change between two numbers must be visible (e.g. since yesterday). */
export function pct1(share: number | null | undefined): string {
  if (share == null || Number.isNaN(share)) return "–"
  return `${(share * 100).toFixed(1)}%`
}

export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "–"
  const d = new Date(String(iso).slice(0, 10) + "T00:00:00")
  return `${d.getDate()} ${d.toLocaleDateString("en-GB", { month: "short" })}`
}

export function pct(share: number | null | undefined): string {
  if (share == null || Number.isNaN(share)) return "–"
  return `${Math.round(share * 100)}%`
}

export function points(change: number): string {
  const p = Math.abs(change * 100)
  if (p < 0.05) return "no change"
  return `${change > 0 ? "up" : "down"} ${p.toFixed(1)} points`
}

export function units(n: number | null | undefined): string {
  if (n == null || Number.isNaN(n)) return "–"
  return Math.round(n).toLocaleString("en-IN")
}

// ---- one colour meaning for every screen -------------------------------------------------
export type Band = "risk" | "warn" | "ok"

export const BAND_CUTS = { risk: 0.3, warn: 0.5 } as const

export function band(share: number | null | undefined): Band {
  if (share == null || share < BAND_CUTS.risk) return "risk"
  if (share < BAND_CUTS.warn) return "warn"
  return "ok"
}

export const BAND_TEXT: Record<Band, string> = {
  risk: "Under 30% will get built",
  warn: "30–50% will get built",
  ok: "50% or more will get built",
}

// Tailwind classes per band (text / soft background / solid fill)
export const BAND_CLASS: Record<Band, { text: string; soft: string; fill: string }> = {
  risk: { text: "text-risk", soft: "bg-risk-soft", fill: "bg-risk-fill" },
  warn: { text: "text-warn", soft: "bg-warn-soft", fill: "bg-warn-fill" },
  ok: { text: "text-ok", soft: "bg-ok-soft", fill: "bg-ok-fill" },
}

export const MONTH_NAME: Record<string, string> = {
  "2026-10": "October", "2026-11": "November", "2026-12": "December", "2027-01": "January",
}

export function dayLabel(iso: string): string {
  const d = new Date(iso + "T00:00:00")
  return d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" })
}
