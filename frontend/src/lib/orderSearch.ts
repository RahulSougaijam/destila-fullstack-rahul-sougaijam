import { useMemo } from "react"
import { q, useApi } from "./api"

/** Search orders by order number, customer or product. Every word typed must match somewhere
 *  ("168", "kitchen", "chimney 90", "SO-15 aster"); case does not matter. */
export function matchesOrder(o: { key: string; customer?: string | null }, query: string, products: string[] = []): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return true
  const hay = `${o.key} ${o.customer ?? ""} ${products.join(" ")}`.toLowerCase()
  return words.every((w) => hay.includes(w))
}

/** Product names and codes per order for the month (from the plan lines), for searching by product. */
export function useOrderProducts(month: string, asOf: string): Record<string, string[]> {
  const lines = useApi<{ lines: { so_id: string; fg_code: string; fg_name: string }[] }>(q("/api/lines", { month, as_of: asOf }))
  return useMemo(() => {
    const out: Record<string, string[]> = {}
    if (lines.status !== "ok") return out
    for (const l of lines.data.lines) {
      const p = (out[l.so_id] ??= [])
      if (!p.includes(l.fg_name)) p.push(l.fg_name, l.fg_code)
    }
    return out
  }, [lines])
}
