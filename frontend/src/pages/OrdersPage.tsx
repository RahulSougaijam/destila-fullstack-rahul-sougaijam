import { useState, type ReactNode } from "react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { ScoreBadge } from "@/components/ui/badge"
import { Chevron, Gate, Legend, SectionTitle, useScope } from "@/components/common"
import { useRememberList } from "@/components/Navigation"
import { matchesOrder, useOrderProducts } from "@/lib/orderSearch"
import { OrderTimeline, TimelineAxis, daysLate, timelineDomain } from "@/components/Charts"
import { WhyButton } from "@/components/ActionWhy"
import { q, useApi, type Rollup, type ScoreResp } from "@/lib/api"
import { MONTH_NAME, dayLabel, money, pct, shortDate } from "@/lib/format"

/** When the order could be ready, in plain words (likely = 50% of simulated futures, safe = 80%). */
export function readyText(r: Pick<Rollup, "ready_p50" | "ready_p80" | "act_p50" | "act_p80">): { main: string; sub?: string } {
  if (r.ready_p50) return { main: `Likely ${shortDate(r.ready_p50)}`, sub: r.ready_p80 ? `safe ${shortDate(r.ready_p80)}` : "safe date later than the data shows" }
  if (r.act_p50) return { main: "Needs a PO raised or approved first", sub: `if done today: likely ${shortDate(r.act_p50)}${r.act_p80 ? `, safe ${shortDate(r.act_p80)}` : ""}` }
  return { main: "No ready date yet", sub: "some parts have nothing on order that covers them, even if every PO is approved today" }
}

/** Every order of the month in one plain list (all 30 for December), filterable by customer or day. */
/** One short plain line per order: "Ready about 22 Dec · 9 days late". */
export function readyLine(r: Pick<Rollup, "ready_p50" | "ready_p80" | "act_p50" | "act_p80" | "due_date">): { text: string; late: number | null } {
  const late = daysLate(r)
  const tail = late != null ? ` · ${late} day${late === 1 ? "" : "s"} late` : r.due_date && (r.ready_p50 ?? r.act_p50) ? " · on time" : ""
  if (r.ready_p50) return { text: `Ready about ${shortDate(r.ready_p50)}${tail}`, late }
  if (r.act_p50) return { text: `Ready about ${shortDate(r.act_p50)} once POs are raised${tail}`, late }
  return { text: "No ready date yet", late: null }
}

/** The plain line, and behind "Why" the timeline and the dates that make it up. */
function ReadyCell({ r, dom }: { r: Rollup; dom: [number, number] }) {
  const [open, setOpen] = useState(false)
  const line = readyLine(r)
  const rt = readyText(r)
  return (
    <div>
      <div className="flex flex-wrap items-baseline gap-x-2 text-[16px]">
        <span className={line.late != null ? "font-medium text-risk" : "font-medium"}>{line.text}</span>
        <WhyButton open={open} onClick={() => setOpen(!open)} />
      </div>
      {open && (
        <div className="mt-1.5 rounded-md bg-neutral-soft px-3 py-2 text-[15px] text-muted">
          <TimelineAxis domain={dom} />
          <OrderTimeline r={r} domain={dom} />
          <div className="mt-1 flex flex-wrap items-center gap-x-3 text-[14px]">
            <span className="flex items-center gap-1"><span className="inline-block h-3 w-[2px] bg-ink" />customer due</span>
            <span className="flex items-center gap-1"><span className="inline-block h-3 w-[2px] bg-[#8a8a8a]" />last planned build</span>
            <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 rounded-sm bg-ink" />likely → safe</span>
            <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 rounded-sm border border-ink" />only if POs raised/approved today</span>
          </div>
          <div className="mt-1">{rt.main}{rt.sub ? ` · ${rt.sub}` : ""}</div>
          <div>Customer due {shortDate(r.due_date)} · last planned build {shortDate(r.last_plan_date)}</div>
        </div>
      )}
    </div>
  )
}

export function OrdersPage() {
  const { month, asOf, qs } = useScope()
  const [sp, setSp] = useSearchParams()
  const nav = useNavigate()
  useRememberList("orders")                    // order pages go back here, same filters and scroll, and step through this list
  const customer = sp.get("customer")
  const day = sp.get("day")
  const search = sp.get("q") ?? ""
  const byProduct = sp.get("view") === "product"
  const products = useOrderProducts(month, asOf)
  const score = useApi<ScoreResp>(q("/api/score", { month, as_of: asOf }))
  const customers = useApi<{ customers: Rollup[] }>(q("/api/customers", { month, as_of: asOf }))
  const orders = useApi<{ orders: Rollup[] }>(q("/api/orders", { month, as_of: asOf, customer, day }))
  const prods = useApi<{ products: (Rollup & { name: string; orders: number })[] }>(byProduct ? q("/api/products", { month, as_of: asOf, customer, day }) : null)
  const prodMatch = (p: { key: string; name: string }) => search.trim().toLowerCase().split(/\s+/).filter(Boolean)
    .every((w) => `${p.key} ${p.name}`.toLowerCase().includes(w))
  const final = score.status === "ok" && score.data.headline.final
  const shownCount = orders.status === "ok" ? orders.data.orders.filter((r) => matchesOrder(r, search, products[r.key])).length : null
  const setF = (k: string, v: string | null) => {
    const n = new URLSearchParams(sp)
    v == null ? n.delete(k) : n.set(k, v)
    setSp(n)
  }

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <SectionTitle>Customers · ₹ {final ? "not built" : "at risk"} in {MONTH_NAME[month]}'s plan</SectionTitle>
        </CardHeader>
        <CardContent className="pt-0">
          <Gate s={customers}>{(c) => (
            <div className="flex flex-wrap gap-2">
              <button onClick={() => setF("customer", null)} data-burst
                className={`rounded-md border px-3 py-2 text-[16px] ${!customer ? "border-ink bg-ink text-white" : "border-hair bg-card hover:bg-neutral-soft"}`}>
                All customers
              </button>
              {c.customers.map((x) => (
                <button key={x.key} onClick={() => setF("customer", x.key)} data-burst
                  className={`flex items-center gap-2 rounded-md border px-3 py-2 text-[16px] ${customer === x.key ? "border-ink" : "border-hair"} bg-card hover:bg-neutral-soft`}>
                  {x.key} <span className="text-[14px] text-muted tabular">{money("customer", x.value_at_risk)} {final ? "not built" : "at risk"}</span> <ScoreBadge share={x.score_month} />
                </button>
              ))}
            </div>
          )}</Gate>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <SectionTitle right={
            <span className="flex flex-wrap items-center gap-3">
              <span className="flex overflow-hidden rounded-md border border-hair" role="group" aria-label="Show the list by order or by product">
                {([["order", "By order"], ["product", "By product"]] as const).map(([v, label]) => (
                  <button key={v} aria-pressed={(v === "product") === byProduct} onClick={() => setF("view", v === "product" ? "product" : null)}
                    className={`px-3 py-1.5 text-[15px] ${(v === "product") === byProduct ? "bg-ink text-white" : "bg-card hover:bg-neutral-soft"}`}>{label}</button>
                ))}
              </span>
              {day && <button className="text-[15px] underline" onClick={() => setF("day", null)}>Show all days</button>}
              <input type="search" value={search} aria-label="Search orders by order number, customer or product"
                placeholder={byProduct ? "Search product" : "Search order, customer or product"}
                onChange={(e) => { const n = new URLSearchParams(sp); e.target.value ? n.set("q", e.target.value) : n.delete("q"); setSp(n, { replace: true }) }}
                className="w-[300px] rounded-md border border-hair bg-card px-3 py-1.5 text-[16px] placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-ink" />
            </span>
          }>
            {byProduct
              ? <>{customer ? `${customer}'s` : "All"} products · {prods.status === "ok" ? prods.data.products.filter(prodMatch).length : "…"} in {MONTH_NAME[month]}</>
              : <>{customer ?? "All"} orders · {shownCount ?? "…"} in {MONTH_NAME[month]}</>}
            {day ? ` with builds on ${dayLabel(day)}` : ""}{search ? ` matching "${search}"` : ""} · most at risk first
          </SectionTitle>
        </CardHeader>
        <CardContent className="pt-0">
          {byProduct ? <Gate s={prods}>{(d) => <ProductTable rows={d.products.filter(prodMatch)} final={final} monthName={MONTH_NAME[month]}
            empty={search ? <>No products match "{search}". <button className="underline" onClick={() => setF("q", null)}>Clear the search</button></> : <>No products in this view.</>} />}</Gate> :
          <Gate s={orders}>{(all) => {
            const o = { ...all, orders: all.orders.filter((r) => matchesOrder(r, search, products[r.key])) }
            if (!o.orders.length) return <p className="py-2 text-[17px]">No orders match "{search}". <button className="underline" onClick={() => setF("q", null)}>Clear the search</button></p>
            const dom = timelineDomain(o.orders, `${month}-01`)
            const tot = o.orders.reduce((a, r) => ({ p: a.p + r.planned_value, e: a.e + r.exp_value_month, v: a.v + r.value_at_risk }), { p: 0, e: 0, v: 0 })
            return (
              <>
                <table className="w-full border-collapse text-[16px]">
                  <thead>
                    <tr className="text-left text-[14px] text-muted">
                      <th className="py-2 font-medium">Order</th><th className="font-medium">Customer</th>
                      <th className="text-right font-medium">{final ? "Was built" : "Will get built"}</th>
                      <th className="text-right font-medium">Planned in {MONTH_NAME[month]}</th>
                      <th className="text-right font-medium">{final ? "Not built" : "At risk"} in {MONTH_NAME[month]}</th>
                      {!final && <th className="pl-6 font-medium">When it can be ready</th>}
                      <th aria-hidden="true" />
                    </tr>
                  </thead>
                  <tbody>
                    {o.orders.map((r) => {
                      return (
                        <tr key={r.key} className="cursor-pointer border-t border-hair hover:bg-neutral-soft" title={`Open ${r.key}`}
                          onClick={(e) => { if (!(e.target as Element).closest("button, a")) nav(`/orders/${r.key}?${qs}`) }}>
                          <td className="py-2.5 font-medium"><Link className="underline decoration-hair" to={`/orders/${r.key}?${qs}`}>{r.key}</Link></td>
                          <td>{r.customer}</td>
                          <td className="text-right"><ScoreBadge share={r.score_month} /></td>
                          <td className="text-right tabular">{money("order", r.planned_value)}</td>
                          <td className="text-right tabular">{money("order", r.value_at_risk)}</td>
                          {!final && (
                            <td className="py-1.5 pl-6">
                              <ReadyCell r={r} dom={dom} />
                            </td>
                          )}
                          <td className="w-5 pl-2 text-right"><Chevron /></td>
                        </tr>
                      )
                    })}
                  </tbody>
                  <tfoot>
                    <tr className="border-t-2 border-ink/40 text-[16px] font-semibold">
                      <td className="py-2.5">{o.orders.length} orders</td><td />
                      <td className="text-right">{pct(tot.p ? tot.e / tot.p : 0)}</td>
                      <td className="text-right tabular">{money("month", tot.p)}</td>
                      <td className="text-right tabular">{money("month", tot.v)}</td>
                      {!final && <td />}
                      <td />
                    </tr>
                  </tfoot>
                </table>
                <Legend className="mt-3" past={final} />
                {!final && <p className="mt-1 text-[14px] text-muted">"Ready about" = likely, half of the simulated futures; "Why" shows the safe date (8 in 10) and the timeline. They assume no limit on line capacity and are cautious (the last back-test was cautious).</p>}
              </>
            )
          }}</Gate>}
        </CardContent>
      </Card>
    </div>
  )
}

/** By product: each product, how many orders use it, its value and the share that will get built (most at risk first). */
function ProductTable({ rows, final, monthName, empty }: {
  rows: (Rollup & { name: string; orders: number })[]; final: boolean; monthName: string; empty: ReactNode }) {
  if (!rows.length) return <p className="py-2 text-[17px]">{empty}</p>
  const sorted = [...rows].sort((a, b) => b.value_at_risk - a.value_at_risk)
  const tot = sorted.reduce((a, r) => ({ p: a.p + r.planned_value, e: a.e + r.exp_value_month, v: a.v + r.value_at_risk }), { p: 0, e: 0, v: 0 })
  return (
    <>
      <table className="w-full border-collapse text-[16px]">
        <thead>
          <tr className="text-left text-[14px] text-muted">
            <th className="py-2 font-medium">Product</th>
            <th className="text-right font-medium">Orders using it</th>
            <th className="text-right font-medium">{final ? "Was built" : "Will get built"}</th>
            <th className="text-right font-medium">Planned in {monthName}</th>
            <th className="text-right font-medium">{final ? "Not built" : "At risk"} in {monthName}</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => (
            <tr key={r.key} className="border-t border-hair">
              <td className="py-2.5"><span className="font-medium">{r.name}</span> <span className="text-[14px] text-muted">{r.key}</span></td>
              <td className="text-right tabular">{r.orders}</td>
              <td className="text-right"><ScoreBadge share={r.score_month} /></td>
              <td className="text-right tabular">{money("order", r.planned_value)}</td>
              <td className="text-right tabular">{money("order", r.value_at_risk)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t-2 border-ink/40 text-[16px] font-semibold">
            <td className="py-2.5">{sorted.length} products</td><td />
            <td className="text-right">{pct(tot.p ? tot.e / tot.p : 0)}</td>
            <td className="text-right tabular">{money("month", tot.p)}</td>
            <td className="text-right tabular">{money("month", tot.v)}</td>
          </tr>
        </tfoot>
      </table>
      <Legend className="mt-3" past={final} />
    </>
  )
}
