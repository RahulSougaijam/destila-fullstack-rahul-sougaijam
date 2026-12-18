import { useState } from "react"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { Gate, SectionTitle, useScope } from "@/components/common"
import { WhatIfBar, WhatIfPanel } from "@/components/WhatIf"
import { ActionWhy, WhyButton, decideText, pointsText } from "@/components/ActionWhy"
import { q, useApi, type BestSetResp, type ChaseItem, type ChaseResp, type ScoreResp } from "@/lib/api"
import { MONTH_NAME, money, pct } from "@/lib/format"


/** The chase list: what to do, who, by when, how many points it adds, how sure. Tick items to see them together. */
export function ChasePage() {
  const { month, asOf } = useScope()
  const [owner, setOwner] = useState<string | null>(null)
  const [basket, setBasket] = useState<string[]>([])
  const [view, setView] = useState<"ranked" | "person">("ranked")
  const all = useApi<ChaseResp>(q("/api/chase", { month, as_of: asOf, limit: 500 }))
  const score = useApi<ScoreResp>(q("/api/score", { month, as_of: asOf }))
  const nOrders = score.status === "ok" ? score.data.headline.orders_in_plan : 0
  const toggle = (k: string) => setBasket((b) => (b.includes(k) ? b.filter((x) => x !== k) : [...b, k]))

  return (
    // room at the bottom (only) while the docked bar shows, so it never covers the last rows; nothing above moves
    <div className={`flex flex-col gap-6 ${view === "ranked" && basket.length > 0 ? "pb-24" : ""}`}>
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

            <WhatIfBar actions={view === "ranked" ? basket : []} monthName={MONTH_NAME[month] ?? month} onClear={() => setBasket([])}
              noPoints={basket.filter((k) => c.items.find((i) => i.key === k)?.gain_pts == null).length} />

            {view === "ranked" && !owner && <BestSet monthName={MONTH_NAME[month] ?? month} onTick={(keys) => setBasket(keys)}
              ranked={[...c.items].sort((a, b) => a.rank - b.rank).map((i) => i.key)} />}

            {view === "ranked" && <Card>
              <CardHeader>
                <SectionTitle right={<span className="text-[14px] text-muted">Tick actions to see what they do together</span>}>
                  {owner ? `${owner}'s actions` : "All actions"} · ranked by points they add to {MONTH_NAME[month]}
                </SectionTitle>
              </CardHeader>
              <CardContent className="pt-0">
                <div className="grid grid-cols-[28px_1fr_170px_110px] gap-3 pb-2 text-[14px] text-muted">
                  <span /><span>What to do · who</span><span>Decide by</span><span className="text-right">Adds</span>
                </div>
                {items.map((i) => (
                  <ChaseRow key={i.key} i={i} ticked={basket.includes(i.key)} onTick={() => toggle(i.key)}
                    nOrders={nOrders} asOf={asOf} />
                ))}
                <p className="mt-3 text-[14px] text-muted">
                  Points are worked out exactly for the 40 actions holding back the most; the rest are listed by value held back.
                  "Adds" = how much the month's score rises if only this is done. "Why" shows the reasoning, how sure we are and the value it holds back.
                </p>
              </CardContent>
            </Card>}
          </>
        )
      }}</Gate>
    </div>
  )
}

/** One chase action: what, who, decide by, points. Everything else (the reasoning) sits behind "Why". */
function ChaseRow({ i, ticked, onTick, nOrders, asOf }: { i: ChaseItem; ticked: boolean; onTick: () => void; nOrders: number; asOf: string }) {
  const [open, setOpen] = useState(false)
  const d = decideText(i, asOf)
  return (
    <div data-dot-from={i.so_id ? `so:${i.so_id}` : undefined} data-dot-to={i.so_id ? `so:${i.so_id}` : undefined}
      className="grid grid-cols-[28px_1fr_170px_110px] items-start gap-3 border-t border-hair py-3 hover:bg-neutral-soft">
      <input type="checkbox" data-burst aria-label={`Tick: ${i.action}`} className="mt-1.5 h-4 w-4 cursor-pointer" checked={ticked} onChange={onTick} disabled={i.kind === "bom"} />
      <div>
        <div className="text-[17px]">{i.action}</div>
        <div className="flex flex-wrap items-baseline gap-x-2 text-[15px]">
          <b className="font-semibold">{i.owner}</b><span className="text-muted">·</span>
          <WhyButton open={open} onClick={() => setOpen(!open)} />
        </div>
        {open && <ActionWhy i={i} nOrders={nOrders} />}
      </div>
      <div className={`text-[16px] ${d.late ? "font-semibold text-risk" : ""}`}>{d.text || "–"}</div>
      <div className={`text-right tabular ${i.gain_pts != null && i.gain_pts >= 0.05 ? "text-[19px] font-semibold" : "text-[16px] text-muted"}`}>{pointsText(i)}</div>
    </div>
  )
}

/** Work queue: each person's top actions, and what doing them together (today) would add. */
function ByPerson({ items, owners, month }: { items: ChaseItem[]; owners: { owner: string; actions: number; holds_back: number }[]; month: string }) {
  const { asOf } = useScope()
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
                  <span className="text-muted"> · {o.actions} actions · holding back {money("supplier", o.holds_back)} of {month}'s plan</span></div>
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
                        <span>{i.action}{decideText(i, asOf).text && <span className={`block text-[15px] ${decideText(i, asOf).late ? "font-semibold text-risk" : "text-muted"}`}>{i.owner} · {decideText(i, asOf).text}</span>}</span>
                        <span className="text-right font-semibold tabular">{pointsText(i)}</span>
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

/** "Best 5 together": picked one at a time, each a real re-run with the ones before it (the API does it). */
function BestSet({ monthName, onTick, ranked }: { monthName: string; onTick: (keys: string[]) => void; ranked: string[] }) {
  const { month, asOf } = useScope()
  const [asked, setAsked] = useState(false)
  const r = useApi<BestSetResp>(asked ? q("/api/best-set", { month, as_of: asOf, n: 5 }) : null)
  return (
    <Card>
      <CardHeader>
        <SectionTitle right={!asked ? (
          <button data-burst onClick={() => setAsked(true)} className="rounded-md border border-ink bg-ink px-3 py-1.5 text-[16px] text-white hover:opacity-90">
            Pick the best 5 together
          </button>) : (
          <button onClick={() => setAsked(false)} className="rounded-md border border-hair bg-card px-3 py-1 text-[15px] hover:bg-neutral-soft">
            Hide
          </button>)}>
          Fewest actions, biggest gain for {monthName}
        </SectionTitle>
      </CardHeader>
      <CardContent className="pt-0">
        {!asked ? (
          <p className="text-[16px] text-muted">Picks 5 actions one at a time, each the one that adds most on top of those already picked, re-running the month every time. Overlaps are counted once.</p>
        ) : (
          <Gate s={r}>{(b) => !b.actions.length ? <p className="text-[16px] text-muted">No action adds a real gain to {monthName} on its own.</p> : (
            <>
              <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
                <span className="text-[30px] font-semibold tabular">{pct(b.base)} → {pct(b.after)}</span>
                <span className="text-[18px]">if these {b.actions.length} are done <b className="font-semibold">(+{b.gain_pts.toFixed(1)} points together</b>
                  {(() => {
                    // same actions as the top of the ranked list (any order): nothing to gain from picking them together
                    const top = new Set(ranked.slice(0, b.actions.length))
                    if (b.actions.every((x) => top.has(x.key))) return "; their gains simply add up, so the top 5 of the list is already the best set"
                    return b.alone_sum_pts.toFixed(1) !== b.gain_pts.toFixed(1) ? `; ${b.alone_sum_pts.toFixed(1)} if their single gains were simply added` : ""
                  })()})</span>
              </div>
              <ol className="mt-3 flex flex-col gap-1.5 text-[16px]">
                {b.actions.map((x, i) => (
                  <li key={x.key} className="grid grid-cols-[24px_1fr_auto] gap-2">
                    <span className="text-muted tabular">{i + 1}.</span>
                    <span>{x.action} <span className="text-muted">· {x.owner}</span></span>
                    <span className="tabular font-semibold">+{x.adds_pts.toFixed(1)} pts</span>
                  </li>))}
              </ol>
              <div className="mt-3 flex items-center gap-3">
                <button data-burst onClick={() => onTick(b.actions.map((x) => x.key))}
                  className="rounded-md border border-hair bg-card px-3 py-1.5 text-[16px] hover:bg-neutral-soft">Tick these {b.actions.length} in the list</button>
                <span className="text-[14px] text-muted">Chosen from the {b.candidates} actions whose points were worked out exactly.</span>
              </div>
            </>
          )}</Gate>
        )}
      </CardContent>
    </Card>
  )
}
