import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { post, type WhatIfResp } from "@/lib/api"
import { money, pct } from "@/lib/format"
import { ScoreBadge } from "./ui/badge"
import { Working, useScope } from "./common"

/** Before -> after for the month and every order an action (or a basket of actions) touches.
 *  Several actions are worked out TOGETHER in one simulation, because their gains overlap. */
export type DateChange = { usable_on: string; po_id?: string; sid?: string; so_id?: string; rm_code?: string; label: string }

/** Ask the API for a what-if (debounced; keeps asking while it is being worked out). */
function useWhatIf(actions: string[], changes: DateChange[]) {
  const { month, asOf } = useScope()
  const [res, setRes] = useState<WhatIfResp | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const key = actions.join("|") + "#" + changes.map((c) => `${c.po_id ?? c.sid ?? `${c.so_id}/${c.rm_code}`}@${c.usable_on}`).join("|")
  const any = actions.length + changes.length > 0

  useEffect(() => {
    if (!any) { setRes(null); return }
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const ask = async () => {
      setBusy(true)
      const r = await post<WhatIfResp>("/api/what-if", {
        as_of: asOf, month, actions,
        changes: changes.map(({ label: _l, ...c }) => c),
      })
      if (stop) return
      if (r.ok) { setRes(r.data); setErr(null); setBusy(false) }
      else if (r.working) timer = setTimeout(ask, 1500)
      else { setErr(r.message); setBusy(false) }
    }
    const t = setTimeout(ask, 250)          // small pause so ticking several boxes quickly sends one request
    return () => { stop = true; clearTimeout(t); clearTimeout(timer) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, month, asOf])

  return { res, err, busy, any }
}

export function WhatIfPanel({ actions = [], changes = [] }: { actions?: string[]; changes?: DateChange[] }) {
  const { qs } = useScope()
  const { res, err, busy, any } = useWhatIf(actions, changes)
  if (!any) return null
  if (err) return <div className="rounded-md bg-risk-soft px-4 py-3 text-[16px] text-risk">{err}</div>
  if (!res) return <Working message="Working out the what-if..." />
  const sum = res.individual_gains_sum_pts
  return (
    <div className={`rounded-xl border border-hair bg-card px-5 py-4 ${busy ? "opacity-60" : ""}`}>
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
        <span className="text-[18px]">{changes.length ? `If ${changes.map((c) => c.label).join(" and ")}` : actions.length === 1 ? "If this is done" : `If these ${actions.length} are done`}:</span>
        <span className="text-[34px] font-semibold tabular">{pct(res.base.score_month)} → {pct(res.what_if.score_month)}</span>
        <span className="text-[18px]">of the month will get built <b className="font-semibold">(+{res.change_pts_month.toFixed(1)} points, +{money("month", res.what_if.exp_value_month - res.base.exp_value_month)})</b></span>
      </div>
      <div className="mt-1 text-[16px] text-muted">On the day planned: {pct(res.base.score_date)} → {pct(res.what_if.score_date)}</div>
      {actions.length > 1 && sum != null && (
        <div className="mt-1 text-[15px] text-muted">
          {Math.abs(sum - res.change_pts_month) < 0.05
            ? "Worked out together, not added up. These ones help different lines, so here the total happens to equal the sum."
            : `Worked out together, not added up: gains overlap when actions help the same lines (adding them one by one would say +${sum.toFixed(1)} points).`}
        </div>
      )}
      {res.orders.length > 0 && (
        <div className="mt-3">
          <div className="label mb-1">Orders it moves</div>
          <div className="flex flex-wrap gap-2">
            {res.orders.slice(0, 12).map((o) => (
              <Link key={o.so_id} to={`/orders/${o.so_id}?${qs}`} className="flex items-center gap-2 rounded-md border border-hair px-2.5 py-1.5 text-[15px] hover:bg-neutral-soft">
                {o.so_id} <ScoreBadge share={o.before} /> → <ScoreBadge share={o.after} />
                <span className="text-muted">+{money("order", o.change_value)}</span>
              </Link>
            ))}
            {res.orders.length > 12 && <span className="py-1.5 text-[15px] text-muted">and {res.orders.length - 12} more</span>}
          </div>
        </div>
      )}
    </div>
  )
}

/** Result of the ticked actions, docked to the bottom of the screen. It floats over the page, so ticking a box
 *  never moves the list; it slides up with the first tick and away when cleared. */
export function WhatIfBar({ actions, monthName, noPoints, onClear }: { actions: string[]; monthName: string; noPoints: number; onClear: () => void }) {
  const { res, err, busy, any } = useWhatIf(actions, [])
  const sum = res?.individual_gains_sum_pts
  const overlap = actions.length > 1 && sum != null && res != null && Math.abs(sum - res.change_pts_month) >= 0.05
  return (
    <div role="region" aria-label="Ticked actions" aria-hidden={!any}
      className={`fixed inset-x-0 bottom-0 z-20 border-t border-hair bg-card/95 shadow-[0_-4px_16px_rgba(0,0,0,0.08)] backdrop-blur transition-transform duration-200 ${any ? "translate-y-0" : "translate-y-full"}`}>
      <div className="mx-auto flex max-w-[1200px] flex-wrap items-center gap-x-6 gap-y-1 px-6 py-3 text-[16px]">
        <span className="font-semibold">{actions.length} ticked</span>
        {err ? <span className="text-risk">{err}</span>
          : !res ? <span className="text-muted">Working out what they do together…</span>
            : (
              <span className={`flex flex-wrap items-baseline gap-x-4 gap-y-1 ${busy ? "opacity-60" : ""}`}>
                <span>{monthName} <b className="text-[22px] font-semibold tabular">{pct(res.base.score_month)} → {pct(res.what_if.score_month)}</b> will get built</span>
                <b className="font-semibold">+{res.change_pts_month.toFixed(1)} pts, +{money("month", res.what_if.exp_value_month - res.base.exp_value_month)}</b>
                <span className="text-muted">on the day planned {pct(res.base.score_date)} → {pct(res.what_if.score_date)}</span>
              </span>
            )}
        <button type="button" onClick={onClear} tabIndex={any ? 0 : -1}
          className="ml-auto rounded-md border border-hair bg-card px-3 py-1 font-medium hover:border-ink hover:bg-neutral-soft">Clear</button>
        {(noPoints > 0 || overlap) && (
          <div className="w-full text-[14px] text-muted">
            {noPoints > 0 && `${noPoints === actions.length ? (noPoints === 1 ? "This one has" : "These have") : `${noPoints} of them ${noPoints === 1 ? "has" : "have"}`} no points worked out (only the 40 actions holding back the most are), so they may add little or nothing here. `}
            {overlap && `Worked out together, not added up: one by one they would say +${sum!.toFixed(1)} points.`}
          </div>
        )}
      </div>
    </div>
  )
}
