import { useState } from "react"
import { useParams } from "react-router-dom"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { ScoreBadge } from "@/components/ui/badge"
import { Chevron, Gate, Legend, SectionTitle, useScope } from "@/components/common"
import { WhatIfPanel, type DateChange } from "@/components/WhatIf"
import { ActionSummary, pointsText } from "@/components/ActionWhy"
import { DetailBar, recallList } from "@/components/Navigation"
import { matchesOrder, useOrderProducts } from "@/lib/orderSearch"
import { readyText } from "./OrdersPage"
import { q, useApi } from "@/lib/api"
import { MONTH_NAME, money, pct, shortDate, units } from "@/lib/format"

type Src = { sid: string; kind: string; po_id: string | null; vendor_name: string | null; owner: string; qty: number
  p_by_month_end: number; likely_usable_date: string | null; holds_back: number; confidence: string
  detail: Record<string, number | string>; supplier: { vendor_name: string; orders: number; holds_back: number; share_arriving_in_time: number } | null }
type Part = { rm_code: string; rm_name: string; need: number; order_stock: number; blocks_share: number; short: boolean; sources: Src[] }
type Line = { plan_line_id: string; build_date: string; fg_name: string; planned_qty: number; planned_value: number; remaining: number
  built_in_month: number; exp_value_month: number; score_month: number; main_blocker: string | null; main_blocker_name: string | null; parts: Part[] }
type Action = { key: string; kind: string; action: string; owner: string; gain_pts: number | null; holds_back: number; deadline: string | null; decide_by: string | null; why: string; wait_cost: number | null; confidence?: string }
type OrderResp = { order: { key: string; customer: string; planned_value: number; exp_value_month: number; value_at_risk: number; score_month: number }
  dates: { due_date: string; last_plan_date: string; ready_p50: string | null; ready_p80: string | null; act_p50: string | null; act_p80: string | null } | null
  lines: Line[]; actions: Action[] }

const dd = (n: unknown) => (Number(n) === 1 ? "1 day" : `${Number(n)} days`)

/** One plain sentence: why a source is not in stores yet. */
export function sourceWhy(s: Src): string {
  const d = s.detail ?? {}
  if (s.kind === "awaiting_approval") return `on ${s.po_id}, waiting for approval for ${dd(d.waiting_days)}`
  if (s.kind === "with_supplier") {
    const late = Number(d.days_past_promise ?? 0)
    return `on ${s.po_id} with ${s.vendor_name}${late > 0 ? `, ${dd(late)} past the promised date` : `, due ${shortDate(String(d.promised_date))}`}`
  }
  if (s.kind === "in_qc") return `delivered, waiting for quality check for ${dd(d.waiting_days)}`
  const had = Array.isArray(d.existing_pos) ? (d.existing_pos as string[]) : []
  if (had.length) return `ordered too little on ${had.slice(0, 2).join(", ")}${had.length > 2 ? ` +${had.length - 2}` : ""} (${units(Number(d.missing_qty ?? 0))} more needed, no top-up PO)`
  return `no PO raised (needed ${units(Number(d.missing_qty ?? 0))})`
}

function lineWhy(l: Line): string {
  if (l.remaining <= 0) return "Already built."
  if (l.score_month >= 0.995) return "All parts are in stores."
  const p = l.parts.find((x) => x.rm_code === l.main_blocker)
  if (l.main_blocker === "BOM") return "The product's bill of materials is not approved yet."
  if (!p) return "Some parts are not in stores yet."
  const s = p.sources[0]
  return `Short of ${p.rm_name}: ${s ? sourceWhy(s) : "nothing ordered"}.`
}

export function OrderPage() {
  const { soId = "" } = useParams()
  const { month, asOf, qs } = useScope()
  const d = useApi<OrderResp>(q(`/api/orders/${soId}`, { month, as_of: asOf }))
  // the Orders list as it was last shown (its filters and scroll), if it is for this month and date
  const mem = recallList("orders")
  const memSp = new URLSearchParams(mem?.search ?? "")
  const sameScope = !!mem && memSp.get("month") === month && memSp.get("as_of") === asOf
  const customer = sameScope ? memSp.get("customer") : null
  const day = sameScope ? memSp.get("day") : null
  const search = sameScope ? memSp.get("q") ?? "" : ""
  const products = useOrderProducts(month, asOf)
  const all = useApi<{ orders: { key: string; customer: string }[] }>(q("/api/orders", { month, as_of: asOf }))
  const listed = useApi<{ orders: { key: string; customer: string }[] }>(q("/api/orders", { month, as_of: asOf, customer, day }))
  // the list as shown there: its customer / day filters and its search
  const listedIds = listed.status === "ok" ? listed.data.orders.filter((o) => matchesOrder(o, search, products[o.key])).map((o) => o.key) : null
  const inList = !!listedIds?.includes(soId)
  // an order outside that list (opened from elsewhere) steps through the whole month instead
  const ids = inList ? listedIds : all.status === "ok" ? all.data.orders.map((o) => o.key) : null
  const jump = all.status === "ok" ? all.data.orders.map((o) => ({ id: o.key, label: o.key, sub: o.customer, words: `${o.key} ${o.customer}` })) : undefined
  const backTo = sameScope && inList ? `/orders${mem!.search}` : `/orders?${qs}`
  const restoreY = sameScope && inList ? mem!.y : 0
  const [open, setOpen] = useState<string | null>(null)
  const [act, setAct] = useState<string | null>(null)
  return (
    <div className="flex flex-col gap-6">
      <DetailBar backLabel={`${MONTH_NAME[month] ?? month} orders`} backTo={backTo} restoreY={restoreY} current={soId}
        ids={ids} hrefFor={(id) => `/orders/${id}?${qs}`} noun="order" jump={jump} listName={`${MONTH_NAME[month] ?? month} list`} />
      <Gate s={d}>{(o) => {
        const top = o.lines.filter((l) => l.remaining > 0 && l.score_month < 0.995).sort((a, b) => b.planned_value - b.exp_value_month - (a.planned_value - a.exp_value_month))[0]
        const rt = o.dates ? readyText(o.dates) : null
        return (
          <>
            <Card>
              <CardContent className="grid grid-cols-1 gap-6 pt-5 lg:grid-cols-[1.4fr_1fr]">
                <div>
                  <div className="label">{soId} · {o.order.customer}</div>
                  <div className="mt-2 flex flex-wrap items-end gap-x-5 gap-y-1">
                    <ScoreBadge share={o.order.score_month} className="px-3 py-1 text-[30px]" />
                    <span className="pb-1 text-[18px]">will get built in {MONTH_NAME[month]} · <b className="font-semibold">{money("order", o.order.value_at_risk)}</b> at risk of its {money("order", o.order.planned_value)} {MONTH_NAME[month]} plan</span>
                  </div>
                  <p className="mt-3 text-[18px]"><b className="font-semibold">Why:</b> {top ? lineWhy(top) : "Nothing is held back."}</p>
                </div>
                <div className="text-[16px]">
                  {o.dates && (
                    <>
                      <div>Customer due date: <b className="font-semibold">{shortDate(o.dates.due_date)}</b> · last planned build {shortDate(o.dates.last_plan_date)}</div>
                      {rt && <div className="mt-1">Ready to build everything: <b className="font-semibold">{rt.main}</b>{rt.sub && <div className="text-[15px] text-muted">{rt.sub}</div>}</div>}
                      {(o.dates.ready_p50 || o.dates.act_p50) && <div className="mt-1 text-[14px] text-muted">Likely = half of simulated futures, safe = 8 in 10. Cautious; no line capacity limit.</div>}
                    </>
                  )}
                </div>
              </CardContent>
            </Card>

            {o.actions.length > 0 && (
              <Card>
                <CardHeader><SectionTitle>What to do for {soId} · ranked by points for the month</SectionTitle></CardHeader>
                <CardContent className="pt-0">
                  {o.actions.slice(0, 6).map((a) => (
                    <div key={a.key} className="grid grid-cols-[1fr_auto_auto] items-start gap-4 border-t border-hair py-2.5">
                      <ActionSummary i={a} />
                      <div className={`text-right tabular ${a.gain_pts != null && a.gain_pts >= 0.05 ? "text-[18px] font-semibold" : "text-[16px] text-muted"}`}>{pointsText(a)}</div>
                      {a.kind !== "bom" ? <button className="rounded-md border border-hair px-3 py-1.5 text-[15px] hover:bg-neutral-soft" onClick={() => setAct(act === a.key ? null : a.key)}>{act === a.key ? "Close" : "What if"}</button> : <span />}
                    </div>
                  ))}
                  {act && <div className="mt-3"><WhatIfPanel actions={[act]} /></div>}
                </CardContent>
              </Card>
            )}

            <Card>
              <CardHeader><SectionTitle>Lines · click one to see its parts, POs and suppliers</SectionTitle></CardHeader>
              <CardContent className="pt-0">
                {o.lines.map((l) => (
                  <div key={l.plan_line_id} className="border-t border-hair">
                    <button onClick={() => setOpen(open === l.plan_line_id ? null : l.plan_line_id)}
                      aria-expanded={open === l.plan_line_id}
                      className="grid w-full grid-cols-[90px_1fr_90px_90px_70px_16px] items-center gap-3 py-2.5 text-left text-[16px] hover:bg-neutral-soft">
                      <span>{shortDate(l.build_date)}</span>
                      <span>{l.fg_name}<div className="text-[15px] text-muted">{lineWhy(l)}</div></span>
                      <span className="text-right tabular">{units(l.planned_qty)} units</span>
                      <span className="text-right tabular">{money("line", l.planned_value)}<div className="text-[14px] text-muted">planned</div></span>
                      <span className="text-right"><ScoreBadge share={l.score_month} /></span>
                      <Chevron open={open === l.plan_line_id} />
                    </button>
                    {open === l.plan_line_id && <Parts line={l} soId={soId} />}
                  </div>
                ))}
                <Legend className="mt-3" />
              </CardContent>
            </Card>
          </>
        )
      }}</Gate>
    </div>
  )
}

/** "What if this is in stores on [date]?" - before/after for the month and the orders it touches. */
function DateWhatIf({ base, label }: { base: Omit<DateChange, "usable_on" | "label">; label: string }) {
  const { asOf } = useScope()
  const next = new Date(asOf + "T00:00:00"); next.setDate(next.getDate() + 1)       // default: tomorrow (local date)
  const [day, setDay] = useState(`${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, "0")}-${String(next.getDate()).padStart(2, "0")}`)
  const [go, setGo] = useState<DateChange | null>(null)
  return (
    <div className="mt-1">
      <div className="flex flex-wrap items-center gap-2 text-[15px]">
        <span>What if {label} is in stores (checked, ready to use) on</span>
        <input type="date" value={day} min={asOf} onChange={(e) => e.target.value && setDay(e.target.value)}
          className="rounded-md border border-hair bg-card px-2 py-0.5" />
        <button data-burst onClick={() => setGo({ ...base, usable_on: day, label: `${label} is in stores on ${shortDate(day)}` })}
          className="rounded-md border border-ink bg-ink px-3 py-1 text-white">Show</button>
      </div>
      {go && <div className="mt-2"><WhatIfPanel changes={[go]} /></div>}
    </div>
  )
}

function Parts({ line, soId }: { line: Line; soId: string }) {
  const { month } = useScope()
  const [ask, setAsk] = useState<string | null>(null)
  const short = line.parts.filter((p) => p.short)
  const ok = line.parts.length - short.length
  return (
    <div className="mb-3 ml-[90px] rounded-md border border-hair bg-canvas px-4 py-2">
      {short.length === 0 && <div className="py-1 text-[16px] text-ok">All {line.parts.length} parts are in stores for this line.</div>}
      {short.map((p) => (
        <div key={p.rm_code} className="border-b border-hair py-2 last:border-0">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div className="text-[16px]"><b className="font-semibold">{p.rm_name}</b> · need {units(p.need)}, in stores {units(p.order_stock)}
              {p.blocks_share > 0 && <span className="text-muted"> · the limiting part in {pct(p.blocks_share)} of futures</span>}</div>
            <button className="text-[14px] underline" onClick={() => setAsk(ask === `part:${p.rm_code}` ? null : `part:${p.rm_code}`)}>What if it arrives on a date…</button>
          </div>
          {ask === `part:${p.rm_code}` && <DateWhatIf base={{ so_id: soId, rm_code: p.rm_code }} label={`all the ${p.rm_name} still due for ${soId}`} />}
          {p.sources.length === 0 && <div className="text-[15px] text-muted">Nothing ordered.</div>}
          {p.sources.filter((s, i, a) => a.findIndex((x) => x.sid.replace(":balance", "") === s.sid.replace(":balance", "")) === i).map((s) => (
            <div key={s.sid} className="mt-1 grid grid-cols-[1fr_auto] gap-4 text-[15px]">
              <div>
                {sourceWhy(s)[0].toUpperCase() + sourceWhy(s).slice(1)} · owner <b className="font-semibold">{s.owner}</b>
                {s.supplier && <div className="text-muted">Supplier {s.supplier.vendor_name}: holds back {money("supplier", s.supplier.holds_back)} of {MONTH_NAME[month]}'s plan, more than ₹10,000 on {s.supplier.orders} {s.supplier.orders === 1 ? "order" : "orders"} · {pct(s.supplier.share_arriving_in_time)} of what is due arrives this month</div>}
              </div>
              <div className="text-right"><div>{pct(s.p_by_month_end)} chance by month end</div>
                <div className="text-muted">{s.likely_usable_date ? `likely in stores ${shortDate(s.likely_usable_date)}` : "not likely this month"}</div>
                {s.po_id && <button className="text-[14px] underline" onClick={() => setAsk(ask === `po:${s.sid}` ? null : `po:${s.sid}`)}>What if {s.po_id} moves…</button>}</div>
              {ask === `po:${s.sid}` && s.po_id && <div className="col-span-2"><DateWhatIf base={{ po_id: s.po_id }} label={`all of ${s.po_id}`} /></div>}
            </div>
          ))}
        </div>
      ))}
      {ok > 0 && short.length > 0 && <div className="py-1 text-[15px] text-muted">The other {ok} parts are in stores.</div>}
    </div>
  )
}
