import { useEffect, useState } from "react"

// While the API is still working a result out it answers HTTP 202 {status:"working", message, progress}.
// useApi keeps asking every 1.5 s and the screen shows "Working it out..." - never an error or a blank page.

export type Progress = { state: string; detail: string; done: number | null; total: number | null; error: string | null }
export type ApiState<T> =
  | { status: "loading" }
  | { status: "working"; message: string; progress?: Progress }
  | { status: "error"; message: string }
  | { status: "ok"; data: T }

const cache = new Map<string, unknown>()

export function useApi<T>(url: string | null): ApiState<T> {
  const [state, setState] = useState<ApiState<T>>(() =>
    url && cache.has(url) ? { status: "ok", data: cache.get(url) as T } : { status: "loading" })

  useEffect(() => {
    if (!url) return
    if (cache.has(url)) { setState({ status: "ok", data: cache.get(url) as T }); return }
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    setState({ status: "loading" })
    const ask = async () => {
      try {
        const r = await fetch(url)
        const body = await r.json().catch(() => ({}))
        if (stop) return
        if (r.status === 202) {
          setState({ status: "working", message: body.message ?? "Working it out...", progress: body.progress })
          timer = setTimeout(ask, 1500)
        } else if (r.ok) {
          cache.set(url, body)
          setState({ status: "ok", data: body as T })
        } else {
          setState({ status: "error", message: body.message ?? `Something went wrong (${r.status}).` })
        }
      } catch {
        if (stop) return
        // API not up yet (e.g. containers still starting): treat as working, keep asking
        setState({ status: "working", message: "Working it out..." })
        timer = setTimeout(ask, 2000)
      }
    }
    ask()
    return () => { stop = true; clearTimeout(timer) }
  }, [url])

  return state
}

export function q(path: string, params: Record<string, string | number | undefined | null>): string {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v != null && v !== "") sp.set(k, String(v))
  const s = sp.toString()
  return s ? `${path}?${s}` : path
}

// ---- response types (match backend/app/main.py) -------------------------------------------
export type Headline = {
  as_of: string; month: string; plan_status: "final" | "draft"; final: boolean
  planned_units: number; planned_value: number
  exp_value_month: number; exp_value_date: number; exp_units_month: number
  score_month: number; score_date: number; score_month_units: number
  score_month_p10: number; score_month_p90: number
  value_at_risk_month: number; built_units_so_far_in_month: number; built_value_so_far_in_month: number
  excluded: { so_id: string; fg_code: string; units: number; reason: string }[]
  estimated_price_lines: number; orders_in_plan: number; orders_at_risk: number
  value_at_risk_parts: number; value_at_risk_execution: number; value_not_built: number
}
export type Cause = { cause: string; label: string; value: number }
export type ScoreResp = { as_of: string; month: string; headline: Headline; causes: Cause[];
  backtest_note: { text: string; predicted: number; actual: number } | null }
export type Rollup = { key: string; customer?: string; lines: number; planned_units: number; planned_value: number
  due_date?: string | null; last_plan_date?: string | null; ready_p50?: string | null; ready_p80?: string | null
  act_p50?: string | null; act_p80?: string | null
  exp_value_month: number; exp_value_date: number; built_in_month: number
  score_month: number; score_date: number; value_at_risk: number }
export type ChaseItem = { rank: number; key: string; kind: string; action: string; owner: string; so_id: string | null
  po_id: string | null; supplier: string | null; parts: string | null; gain_pts: number | null; gain_value: number | null
  holds_back: number; p_in_time: number; confidence: string; why: string; what_if: string
  need_date: string | null; decide_by: string | null; deadline: string | null; if_done_today: string | null
  supplier_orders: number | null; wait_cost: number | null }
export type TrendResp = { month: string; still_working_out: string[]
  points: { as_of: string; score_month: number; p10: number; p90: number; score_date: number; final: boolean }[] }
export type DidItWorkResp = { status: "too_early"; from: string; as_of: string; message: string } | DidItWorkChecked
export type DidItWorkChecked = { status: "checked"; as_of: string; from: string; to: string; final: boolean; actions: number; done: number; value_done: number; value_total: number
  orders_acted_on: { orders: number; avg_change_pts: number | null }; orders_not_acted_on: { orders: number; avg_change_pts: number | null }
  items: { key: string; kind: string; action: string; owner: string; so_id: string | null; gain_pts: number | null; holds_back: number
    done_on: string | null; what_happened: string; order_before: number | null; order_after: number | null; back_on_track: boolean | null }[] }
export type ChaseResp = { items: ChaseItem[]; owners: { owner: string; actions: number; holds_back: number }[];
  total: { actions: number; holds_back: number } }
export type FlowResp = {
  suppliers: { name: string; value: number; main_part: string | null; parts: number; customers: Record<string, number>; group?: boolean; orders?: number }[]
  single_points: { supplier: string; orders: number; holds_back: number }[]; orders_in_plan: number
  customers: { name: string; score_month: number; planned_value: number; value_at_risk: number
    orders: { so_id: string; score_month: number; value_at_risk: number; planned_value: number }[] }[]
  held_back_by_suppliers: number
}
export type SinceResp = { as_of: string; yesterday: string
  score_month: { now: number; yesterday: number }; score_date: { now: number; yesterday: number }
  built_units_so_far: { now: number; yesterday: number }
  biggest_moves: { so_id: string; customer: string; fg_name: string; build_date: string; change_value: number }[] }
export type MonthsResp = { today: string; default_month: string; months: { month: string; label: string }[] }

export type Progress2 = Progress
export type WhatIfResp = { base: { score_month: number; score_date: number; exp_value_month: number }
  what_if: { score_month: number; score_date: number; exp_value_month: number }
  change_pts_month: number; change_pts_date: number; individual_gains_sum_pts: number | null
  orders: { so_id: string; before: number; after: number; change_value: number }[] }
export type ForecastResp = { month: string; forecast_as_of: string; note: string | null; predicted: number; p10: number; p90: number
  predicted_date: number; actual: number; actual_date: number; points_off: number; inside_range: boolean
  planned_value: number; built_value: number }
export type BacktestResp = { results: unknown[]; in_use: string; runs: { run_name: string; as_of: string; month: string; mode: string
  measure: string; lines: number; predicted: number; actual: number; calibration_error: number; p10: number | null; p90: number | null }[] }
export type Flag = { code: string; source_table: string; ref: string; message: string; handling: string; as_of: string | null }
export type DataGroup = { code: string; count: number; affects_score: boolean | null; what: string; what_we_did: string }
export type FlagsResp = { flags: Flag[]; summary: { total: number; affect_score: number; no_effect: number; not_sure: number; groups: DataGroup[] } }

/** POST helper with the same "working it out" handling. */
export async function post<T>(url: string, body: unknown): Promise<{ ok: true; data: T } | { ok: false; working: boolean; message: string }> {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
  const j = await r.json().catch(() => ({}))
  if (r.status === 202) return { ok: false, working: true, message: j.message ?? "Working it out..." }
  if (!r.ok) return { ok: false, working: false, message: j.message ?? `Something went wrong (${r.status}).` }
  return { ok: true, data: j as T }
}

export type WatchOutsResp = { final: boolean
  critical_orders: { so_id: string; customer: string; score: number; value_at_risk: number; planned_value: number }[]
  critical_orders_total?: number
  biggest_customer: { customer: string; share_of_plan: number; value_at_risk: number; score: number; also_biggest_risk: boolean } | null
  approver: { owner: string; pos_waiting: number; value: number; over_60_days: number; longest_days: number
    actions: number; total_actions: number; is_top_owner: boolean } | null
  slowing: { vendor_id: string; supplier: string; horizon_days: number; recent_share: number; older_share: number
    recent_lines: number; older_lines: number; holds_back: number }[]
  evidence: { total: number; high?: number; low?: number; stale?: number; none?: number } | null }

export type BestSetResp = { as_of: string; month: string; base: number; after: number; gain_pts: number; alone_sum_pts: number
  candidates: number; actions: { key: string; action: string; owner: string; so_id: string | null; adds_pts: number; alone_pts: number; total_pts: number }[] }
