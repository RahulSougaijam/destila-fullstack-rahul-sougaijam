import { useState } from "react"
import { Link } from "react-router-dom"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { Gate, SectionTitle, useScope } from "@/components/common"
import { WhatIfPanel } from "@/components/WhatIf"
import { Deadline } from "./MonthPage"
import { q, useApi, type ChaseItem, type ChaseResp, type ScoreResp } from "@/lib/api"
import { MONTH_NAME, money, pct } from "@/lib/format"

const KIND_WORD: Record<string, string> = {
  with_supplier: "Chase supplier", awaiting_approval: "Approve PO", no_po: "Raise PO", in_qc: "Quality check", bom: "Approve BOM",
}

/** The chase list: what to do, who, by when, how many points it adds, how sure. Tick items to see them together. */
export function ChasePage() {
  const { month, asOf, qs } = useScope()
  const [owner, setOwner] = useState<string | null>(null)
  const [basket, setBasket] = useState<string[]>([])
  const [view, setView] = useState<"ranked" | "person">("ranked")
  const all = useApi<ChaseResp>(q("/api/chase", { month, as_of: asOf, limit: 500 }))
  const score = useApi<ScoreResp>(q("/api/score", { month, as_of: asOf }))
  const nOrders = score.status === "ok" ? score.data.headline.orders_in_plan : 0
  const toggle = (k: string) => setBasket((b) => (b.includes(k) ? b.filter((x) => x !== k) : [...b, k]))

  return (
    <div className="flex flex-col gap-6">
      <Gate s={all}>{(c) => {
        if (!c.items.length) return <Card><CardContent className="pt-5 text-[18px]">Nothing left to chase for {MONTH_NAME[month]}: the month is over.</CardContent></Card>
        const items = owner ? c.items.filter((i) => i.owner === owner) : c.items
        return (
          <>
            <Card>
              <CardContent className="flex flex-wrap items-center gap-2 pt-5">
                <div className="mr-4 flex overflow-hidden rounded-md border border-hair">
                  {(["ranked", "person"] as const).map((v) => (
                    <button key={v} data-burst onClick={() => setView(v)}
                      className={`px-3 py-1.5 text-[16px] ${view === v ? "bg-ink text-white" : "bg-card hover:bg-neutral-soft"}`}>
                      {v === "ranked" ? "Ranked list" : "By person"}
                    </button>
                  ))}
                </div>
                <span className="mr-2 text-[16px]">Whose list:</span>
                <button onClick={() => setOwner(null)} data-burst className={`rounded-md border px-3 py-1.5 text-[16px] ${!owner ? "border-ink bg-ink text-white" : "border-hair bg-card"}`}>
                  Everyone · {c.total.actions}
                </button>
                {c.owners.map((o) => (
                  <button key={o.owner} onClick={() => setOwner(o.owner)} data-burst
                    className={`rounded-md border px-3 py-1.5 text-[16px] ${owner === o.owner ? "border-ink bg-ink text-white" : "border-hair bg-card hover:bg-neutral-soft"}`}>
                    {o.owner} · {o.actions}
                  </button>
                ))}
              </CardContent>
            </Card>

            {view === "person" && <ByPerson items={items} owners={owner ? c.owners.filter((o) => o.owner === owner) : c.owners} month={MONTH_NAME[month]} />}

            {view === "ranked" && basket.length > 0 && (
              <div className="sticky top-[64px] z-[5]">
                <WhatIfPanel actions={basket} />
                <button className="mt-1 text-[15px] underline" onClick={() => setBasket([])}>Clear ticked actions</button>
              </div>
            )}

            {view === "ranked" && <Card>
              <CardHeader>
                <SectionTitle right={<span className="text-[14px] text-muted">Tick actions to see what they do together</span>}>
                  {owner ? `${owner}'s actions` : "All actions"} · ranked by points they add to {MONTH_NAME[month]}
                </SectionTitle>
              </CardHeader>
              <CardContent className="pt-0">
                <div className="grid grid-cols-[28px_1fr_110px_100px] gap-3 pb-2 text-[14px] text-muted">
                  <span /><span>What to do · who · by when</span><span className="text-right">Adds</span><span className="text-right">Holds back</span>
                </div>
                {items.map((i) => {
                  const spof = i.supplier_orders != null && nOrders > 0 && i.supplier_orders >= 0.25 * nOrders
                  return (
                    <label key={i.key} data-burst data-dot-from={i.so_id ? `so:${i.so_id}` : undefined} data-dot-to={i.so_id ? `so:${i.so_id}` : undefined} className="grid cursor-pointer grid-cols-[28px_1fr_110px_100px] items-start gap-3 border-t border-hair py-3 hover:bg-neutral-soft">
                      <input type="checkbox" className="mt-1.5 h-4 w-4" checked={basket.includes(i.key)} onChange={() => toggle(i.key)} disabled={i.kind === "bom"} />
                      <div>
                        <div className="flex flex-wrap items-center gap-2 text-[17px]">
                          <span className="text-[14px] text-muted">#{i.rank} · {KIND_WORD[i.kind]}</span>
                          {spof && <Badge className="bg-neutral-soft text-ink">Supplier holds up {i.supplier_orders} of {nOrders} orders</Badge>}
                        </div>
                        <div className="text-[17px]">{i.action}</div>
                        <div className="text-[15px] text-muted">
                          <b className="font-semibold text-ink">{i.owner}</b> · {i.why}
                          {i.so_id && <> · <Link className="underline" to={`/orders/${i.so_id}?${qs}`} onClick={(e) => e.stopPropagation()}>{i.so_id}</Link></>}
                        </div>
                        {i.deadline && <Deadline item={i} />}
                        <div className="text-[14px] text-muted">How sure: {i.confidence} · chance it is in time now: {pct(i.p_in_time)}</div>
                      </div>
                      <div className="text-right text-[19px] font-semibold tabular">{i.gain_pts != null ? `+${i.gain_pts.toFixed(1)} pts` : "–"}
                        <div className="text-[13px] font-normal text-muted">{i.gain_pts != null ? i.what_if : "approving a BOM alone adds no parts"}</div></div>
                      <div className="text-right text-[16px] tabular">{money("action", i.holds_back)}</div>
                    </label>
                  )
                })}
                <p className="mt-3 text-[13px] text-muted">
                  Points are worked out exactly for the 40 actions holding back the most; the rest are listed by value held back.
                  "Holds back" = plan value this action is blamed for; "adds" = how much the month's score rises if only this is done.
                </p>
              </CardContent>
            </Card>}
          </>
        )
      }}</Gate>
    </div>
  )
}

/** Work queue: each person's top actions, and what doing them together (today) would add. */
function ByPerson({ items, owners, month }: { items: ChaseItem[]; owners: { owner: string; actions: number; holds_back: number }[]; month: string }) {
  const [open, setOpen] = useState<string | null>(null)
  return (
    <div className="flex flex-col gap-4">
      {owners.map((o) => {
        const mine = items.filter((i) => i.owner === o.owner)
        const top = mine.filter((i) => i.gain_pts != null).slice(0, 5)
        const keys = top.map((i) => i.key)
        const cost = top.reduce((a, i) => a + (i.wait_cost ?? 0), 0)
        return (
          <Card key={o.owner}>
            <CardContent className="pt-5">
              <div className="flex flex-wrap items-baseline justify-between gap-3">
                <div className="text-[20px]"><b className="font-semibold">{o.owner}</b>
                  <span className="text-muted"> · {o.actions} actions · holding back {money("supplier", o.holds_back)}</span></div>
                {top.length > 0 && (
                  <button data-burst onClick={() => setOpen(open === o.owner ? null : o.owner)}
                    className="rounded-md border border-hair px-3 py-1.5 text-[15px] hover:bg-neutral-soft">
                    {open === o.owner ? "Close" : `What if the top ${top.length} are done today`}
                  </button>
                )}
              </div>
              {top.length > 0 ? (
                <>
                  <div className="mt-1 text-[15px] text-muted">
                    Start with these {top.length}{cost >= 5e4 ? <> · each day they wait costs about <b className="font-semibold text-ink">{money("action", cost)}</b> of {month} (their single costs added up)</> : null}
                  </div>
                  <ol className="mt-2">
                    {top.map((i) => (
                      <li key={i.key} className="grid grid-cols-[1fr_auto] gap-4 border-t border-hair py-2 text-[16px]">
                        <span>{i.action}{i.deadline && <span className="block text-[14px] text-muted">{i.deadline}</span>}</span>
                        <span className="text-right font-semibold tabular">+{i.gain_pts!.toFixed(1)} pts</span>
                      </li>
                    ))}
                  </ol>
                  {open === o.owner && <div className="mt-3"><WhatIfPanel actions={keys} /></div>}
                </>
              ) : <div className="mt-1 text-[15px] text-muted">None of their actions is in the top 40 worked out exactly; see the ranked list.</div>}
            </CardContent>
          </Card>
        )
      })}
    </div>
  )
}
