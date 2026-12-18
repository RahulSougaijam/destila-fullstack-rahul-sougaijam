import { useState } from "react"
import { Link } from "react-router-dom"
import { q, useApi, type ChaseResp, type ScoreResp } from "@/lib/api"
import { BAND_CLASS, MONTH_NAME, band, money, pct } from "@/lib/format"
import { buildSummary, when } from "@/lib/summary"
import { Button } from "./ui/button"
import { Chevron, useScope } from "./common"

/** The three answers, on top of every screen: how much will get built, why, what to chase first.
 *  Same API calls as the month view and chase list, so the numbers are identical everywhere. */
export function AnswerBar() {
  const { month, asOf, qs } = useScope()
  const s = useApi<ScoreResp>(q("/api/score", { month, as_of: asOf }))
  const c = useApi<ChaseResp>(q("/api/chase", { month, as_of: asOf, limit: 3 }))
  const [copied, setCopied] = useState(false)
  const name = MONTH_NAME[month] ?? month

  if (s.status !== "ok") return <div className="flex h-[76px] items-center rounded-xl border border-hair bg-card px-5 text-[17px] text-muted">{s.status === "working" ? "Working it out..." : ""}</div>
  const h = s.data.headline
  const top = [...s.data.causes].filter((x) => x.value > 0).sort((a, b) => b.value - a.value)[0]
  const items = c.status === "ok" ? c.data.items : []
  const first = items[0]
  const bc = BAND_CLASS[band(h.score_month)]

  const copy = async () => {
    const text = buildSummary(s.data, items, asOf)
    try { await navigator.clipboard.writeText(text) } catch {
      const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select()
      document.execCommand("copy"); t.remove()
    }
    setCopied(true); setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="grid grid-cols-1 items-center gap-x-8 gap-y-3 rounded-xl border border-hair bg-card px-5 py-3 md:grid-cols-[auto_1fr_1.5fr_auto]">
      <div>
      <div className="label">Plan readiness score</div>
      <div className="flex items-baseline gap-3">
        <span className={`text-[40px] font-semibold leading-none tabular ${bc.text}`}>{pct(h.score_month)}</span>
        <span className="text-[15px] leading-tight text-muted">
          of {name}'s plan<br />{h.final ? "was built" : "will get built"}
        </span>
      </div>
      </div>
      <div>
        <div className="label">{h.final ? "Not built in the month" : "Held back most by"}</div>
        <div className="text-[17px]">{h.final
          ? <><b className="font-semibold">{money("month", h.value_at_risk_month)}</b> of {name}'s {money("month", h.planned_value)} plan</>
          : top ? <>{top.label} · <b className="font-semibold">{money("cause", top.value)}</b> <span className="text-muted">of the {money("month", h.value_at_risk_month)} at risk</span></> : "Nothing"}</div>
      </div>
      <div>
        <div className="label">{h.final ? "Month is over" : "Chase first (overall #1)"}</div>
        <div className="text-[17px]">
          {h.final ? "Nothing left to chase for this month"
            : first ? (
              // opens the order it is for (its actions and what-if); an action with no order opens the chase list
              <Link to={first.so_id ? `/orders/${first.so_id}?${qs}` : `/chase?${qs}`} data-burst
                title={first.so_id ? `Open ${first.so_id}: its actions and what-if` : "Open the chase list"}
                className="group -mx-1.5 block rounded-md px-1.5 py-0.5 hover:bg-neutral-soft">
                <span className="underline decoration-hair underline-offset-[3px] group-hover:decoration-current">{first.action.replace(/ \(.*\)$/, "")}</span>
                {" "}· <span className="text-muted">{first.owner}, {when(first, asOf)}</span>
                {first.gain_pts != null && <b className="font-semibold"> · +{first.gain_pts.toFixed(1)} points</b>}
                {" "}<Chevron />
              </Link>)
            : "–"}
        </div>
      </div>
      <Button size="sm" onClick={copy} title="Copies a 3-line plain-text update: score, biggest cause, top 3 actions">
        {copied ? "Copied" : "Copy update"}
      </Button>
    </div>
  )
}
