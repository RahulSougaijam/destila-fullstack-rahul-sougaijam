import { Link, useSearchParams } from "react-router-dom"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { ScoreBadge } from "@/components/ui/badge"
import { Gate, Legend, SectionTitle, useScope } from "@/components/common"
import { OrderTimeline, TimelineAxis, daysLate, timelineDomain } from "@/components/Charts"
import { q, useApi, type Rollup, type ScoreResp } from "@/lib/api"
import { MONTH_NAME, dayLabel, money, pct, shortDate } from "@/lib/format"

/** When the order could be ready, in plain words (likely = 50% of simulated futures, safe = 80%). */
export function readyText(r: Pick<Rollup, "ready_p50" | "ready_p80" | "act_p50" | "act_p80">): { main: string; sub?: string } {
  if (r.ready_p50) return { main: `Likely ${shortDate(r.ready_p50)}`, sub: r.ready_p80 ? `safe ${shortDate(r.ready_p80)}` : "safe date later than the data shows" }
  if (r.act_p50) return { main: "Needs a PO raised or approved first", sub: `if done today: likely ${shortDate(r.act_p50)}${r.act_p80 ? `, safe ${shortDate(r.act_p80)}` : ""}` }
  return { main: "Later than the data can show", sub: "even if every PO is raised and approved today" }
}

/** Every order of the month in one plain list (all 30 for December), filterable by customer or day. */
export function OrdersPage() {
  const { month, asOf, qs } = useScope()
  const [sp, setSp] = useSearchParams()
  const customer = sp.get("customer")
  const day = sp.get("day")
  const score = useApi<ScoreResp>(q("/api/score", { month, as_of: asOf }))
  const customers = useApi<{ customers: Rollup[] }>(q("/api/customers", { month, as_of: asOf }))
  const orders = useApi<{ orders: Rollup[] }>(q("/api/orders", { month, as_of: asOf, customer, day }))
  const final = score.status === "ok" && score.data.headline.final
  const setF = (k: string, v: string | null) => {
    const n = new URLSearchParams(sp)
    v == null ? n.delete(k) : n.set(k, v)
    setSp(n)
  }

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader><SectionTitle>Customers · {MONTH_NAME[month]}</SectionTitle></CardHeader>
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
          <SectionTitle right={day ? <button className="text-[15px] underline" onClick={() => setF("day", null)}>Show all days</button> : undefined}>
            {customer ?? "All"} orders{day ? ` with builds on ${dayLabel(day)}` : ""} · click an order to see why
          </SectionTitle>
        </CardHeader>
        <CardContent className="pt-0">
          <Gate s={orders}>{(o) => {
            const dom = timelineDomain(o.orders, `${month}-01`)
            const tot = o.orders.reduce((a, r) => ({ p: a.p + r.planned_value, e: a.e + r.exp_value_month, v: a.v + r.value_at_risk }), { p: 0, e: 0, v: 0 })
            return (
              <>
                <table className="w-full border-collapse text-[16px]">
                  <thead>
                    <tr className="text-left text-[14px] text-muted">
                      <th className="py-2 font-medium">Order</th><th className="font-medium">Customer</th>
                      <th className="text-right font-medium">{final ? "Was built" : "Will get built"}</th>
                      <th className="text-right font-medium">Planned</th>
                      <th className="text-right font-medium">{final ? "Not built" : "At risk"}</th>
                      {!final && (
                        <th className="pl-6 font-medium">
                          When it can be ready to build
                          <div className="flex flex-wrap items-center gap-x-3 text-[12px] font-normal text-muted">
                            <span className="flex items-center gap-1"><span className="inline-block h-3 w-[2px] bg-ink" />customer due</span>
                            <span className="flex items-center gap-1"><span className="inline-block h-3 w-[2px] bg-[#9a9995]" />last planned build</span>
                            <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 rounded-sm bg-ink" />likely → safe</span>
                            <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 rounded-sm border border-ink" />only if POs approved today</span>
                          </div>
                          <TimelineAxis domain={dom} />
                        </th>
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {o.orders.map((r) => {
                      const rt = readyText(r)
                      return (
                        <tr key={r.key} className="border-t border-hair hover:bg-neutral-soft">
                          <td className="py-2.5 font-medium"><Link className="underline decoration-hair" to={`/orders/${r.key}?${qs}`}>{r.key}</Link></td>
                          <td>{r.customer}</td>
                          <td className="text-right"><ScoreBadge share={r.score_month} /></td>
                          <td className="text-right tabular">{money("order", r.planned_value)}</td>
                          <td className="text-right tabular">{money("order", r.value_at_risk)}</td>
                          {!final && (
                            <td className="py-1.5 pl-6 text-[14px]">
                              <OrderTimeline r={r} domain={dom} />
                              <span className="font-medium">{rt.main}</span>
                              {daysLate(r) != null && <span className="text-risk"> · {daysLate(r)} days after due ({shortDate(r.due_date)})</span>}
                              {rt.sub && <div className="text-[12px] text-muted">{rt.sub}</div>}
                            </td>
                          )}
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
                    </tr>
                  </tfoot>
                </table>
                <Legend className="mt-3" past={final} />
                {!final && <p className="mt-1 text-[13px] text-muted">Ready dates: likely = half of the simulated futures, safe = 8 in 10. They assume no limit on line capacity and are cautious (the last back-test was cautious).</p>}
              </>
            )
          }}</Gate>
        </CardContent>
      </Card>
    </div>
  )
}
