import { useCallback, useMemo, useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { Badge, ScoreBadge } from "@/components/ui/badge"
import { Flow, type FlowSel } from "@/components/Flow"
import { Chevron, Gate, Legend, SectionTitle, useScope } from "@/components/common"
import { RangeBar, Trend } from "@/components/Charts"
import { ActionSummary, Deadline, pointsText } from "@/components/ActionWhy"
import { q, useApi, type ChaseItem, type ChaseResp, type FlowResp, type ForecastResp, type Rollup, type ScoreResp, type SinceResp, type TrendResp, type WatchOutsResp } from "@/lib/api"
import { BAND_CLASS, MONTH_NAME, band, dayLabel, money, pct, pct1, points, shortDate, units } from "@/lib/format"

export function MonthPage() {
  const { month, asOf } = useScope()
  const score = useApi<ScoreResp>(q("/api/score", { month, as_of: asOf }))
  const flowSel = useFlowSel()
  return (
    <Gate s={score}>
      {(s) => (
        <div className="flex flex-col gap-6">
          <ScoreBlock s={s} />
          {s.headline.plan_status === "draft" && !s.headline.final && <StartNow />}
          {/* waterfall and calendar side by side (stacked on narrow screens), then the flow chart full width */}
          <div className={`grid grid-cols-1 gap-6 ${s.headline.final ? "" : "lg:grid-cols-2"}`}>
            {!s.headline.final && <Causes s={s} />}
            <Calendar final={s.headline.final} />
          </div>
          {!s.headline.final && <FlowSection sel={flowSel.sel} onSelect={flowSel.onSelect} />}
          {!s.headline.final && <FlowAnswersCard sel={flowSel.sel} onSelect={flowSel.onSelect} />}
        </div>
      )}
    </Gate>
  )
}

// ------------------------------------------------------------------ money, range, since yesterday / forecast check
function ScoreBlock({ s }: { s: ScoreResp }) {
  const { month, asOf } = useScope()
  const h = s.headline
  const name = MONTH_NAME[month] ?? month
  const canYesterday = !h.final && asOf > "2026-10-05"
  const since = useApi<SinceResp>(canYesterday ? q("/api/since-yesterday", { month, as_of: asOf }) : null)
  const forecast = useApi<ForecastResp>(h.final ? q("/api/forecast-check", { month, as_of: asOf }) : null)
  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1.6fr_1fr]">
      <Card>
        <CardContent className="pt-5">
          <div className="label">{name} plan{h.plan_status === "draft" ? " (draft)" : ""} · {h.final ? "was built in the month" : "will get built this month"}</div>
          {asOf < `${month}-01` && (
            <div className="mt-2 rounded-md border border-hair px-3 py-2 text-[16px]">
              {name} hasn't started on {shortDate(asOf)}. This uses {name}'s plan as it stands now, which may still change.
            </div>
          )}
          <div className="mt-2 text-[44px] font-semibold leading-tight tabular">
            {money("month", h.final ? h.built_value_so_far_in_month : h.exp_value_month)}
            <span className="text-[22px] font-normal text-muted"> of {money("month", h.planned_value)}</span>
          </div>
          <div className="mt-2 flex flex-wrap gap-x-8 gap-y-1 text-[18px]">
            {!h.final && <span><b className="font-semibold">{money("month", h.value_at_risk_month)}</b> at risk in {name}</span>}
            {h.final && <span><b className="font-semibold">{money("month", h.value_at_risk_month)}</b> not built in {name}</span>}
          </div>
          <div className="mt-3 flex flex-wrap gap-x-8 gap-y-1 text-[17px]">
            <span>{pct(h.score_date)} {h.final ? "was" : "will get"} built on the day planned</span>
            <span className="text-muted">{units(h.planned_units)} units · {h.orders_in_plan} orders</span>
          </div>
          {!h.final && (
            <RangeBar value={h.score_month} p10={h.score_month_p10} p90={h.score_month_p90}
              gapPts={s.backtest_note ? (s.backtest_note.actual - s.backtest_note.predicted) * 100 : null}
              gapLabel={s.backtest_note ? `November's forecast ended up ${((s.backtest_note.actual - s.backtest_note.predicted) * 100).toFixed(1)} points too low; this is the same gap from today's number.` : undefined} />
          )}
          {!h.final && <WatchOuts name={name} atRisk={h.value_at_risk_month} slip={h.value_at_risk_execution} />}
          {h.excluded.length > 0 && (
            <p className="mt-1 text-[15px] text-muted">
              Left out of the score: {h.excluded.map((x) => `${x.so_id} (${x.reason.toLowerCase()}, ${x.units} units)`).join(", ")}
            </p>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardContent className="pt-5">
          {h.final ? (
            <>
              <div className="label">How did our forecast do?</div>
              <Gate s={forecast}>{(f) => <ForecastBody f={f} />}</Gate>
              <TrendBlock month={month} asOf={asOf} title="Forecast on each date, then what was built" />
            </>
          ) : (
            <>
              <div className="label">Since yesterday</div>
              {!canYesterday ? <p className="mt-2 text-[17px] text-muted">No earlier day to compare with.</p>
                : <Gate s={since}>{(y) => <SinceBody y={y} />}</Gate>}
              <TrendBlock month={month} asOf={asOf} title="Forecast on each date worked out" />
            </>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

/** What the month average can hide: lines under the score, from the same run. */
function WatchOuts({ name, atRisk, slip }: { name: string; atRisk: number; slip: number }) {
  const { month, asOf } = useScope()
  const w = useApi<WatchOutsResp>(q("/api/watch-outs", { month, as_of: asOf }))
  const [showAll, setShowAll] = useState(false)
  if (w.status !== "ok") return null
  const { critical_orders: crit, biggest_customer: big, approver: ap } = w.data
  const more = (w.data.critical_orders_total ?? crit.length) - crit.length
  const rows: ReactNode[] = []
  if (crit.length) rows.push(
    <li key="crit" className="text-risk">
      <b className="font-semibold">Will almost surely not be built in {name}:</b>{" "}
      {crit.map((o, i) => (
        <span key={o.so_id}>{i > 0 && ", "}
          <Link to={`/orders/${o.so_id}?month=${month}&as_of=${asOf}`} className="underline">{o.so_id}</Link>
          {" "}({o.customer}, {money("month", o.value_at_risk)} at risk, {pct(o.score)})</span>))}
      {more > 0 && ` and ${more} more`}
    </li>)
  if (big && big.share_of_plan >= 0.2) rows.push(
    <li key="big">
      <b className="font-semibold">Biggest customer:</b> {big.customer} is {pct(big.share_of_plan)} of {name}'s plan value;{" "}
      {big.score < 0.5 ? "only " : ""}{pct(big.score)} of its own orders will get built ({money("month", big.value_at_risk)} at risk).
    </li>)
  if (ap && ap.is_top_owner && ap.actions >= ap.total_actions / 2) rows.push(
    <li key="ap">
      <b className="font-semibold">One approver:</b> {ap.owner} owns {ap.actions} of {ap.total_actions} chase actions;{" "}
      {money("month", ap.value)} waits on {ap.pos_waiting} PO approvals{ap.over_60_days > 0 ? `, ${ap.over_60_days} of them over 60 days (longest ${Math.round(ap.longest_days)} days)` : ""}.
    </li>)
  const slow = w.data.slowing.filter((x) => x.holds_back >= 1e6)      // ₹10 L+ held back this month
  if (slow.length) rows.push(
    <li key="slow">
      <b className="font-semibold">Getting slower:</b>{" "}
      {slow.slice(0, 3).map((x, i) => (
        <span key={x.vendor_id}>{i > 0 && "; "}{x.supplier} delivered {pct(x.older_share)} → {pct(x.recent_share)} of PO lines within {x.horizon_days} days
          {" "}({money("month", x.holds_back)} held back)</span>))}.
      <span className="text-muted"> Recent = approved in the last 2 months. The forecast uses all their history, so it may be too hopeful for them.</span>
    </li>)
  const ev = w.data.evidence
  if (ev) rows.push(
    <li key="ev" className="text-muted">
      <b className="font-semibold text-ink">How sure:</b> of the {money("month", ev.total)} held back by parts
      {" "}({money("month", atRisk)} minus {money("month", slip)} production slip),{" "}
      {pct(ev.high ?? 0)} is timed from each supplier's or buyer's own history, {pct(ev.low ?? 0)} from similar suppliers,{" "}
      {pct(ev.stale ?? 0)} from how very old POs went, and {pct(ev.none ?? 0)} is counted as not arriving (waiting longer than anything on record).
    </li>)
  if (!rows.length) return null
  const SHOW = 3                                  // the 3 most important (rows are in that order); the rest on request
  const hidden = rows.length - SHOW
  return (
    <ul className="mt-3 flex flex-col gap-1.5 border-t border-hair pt-3 text-[16px] leading-snug">
      {showAll || hidden <= 0 ? rows : rows.slice(0, SHOW)}
      {hidden > 0 && (
        <li><button onClick={() => setShowAll((v) => !v)} className="text-[15px] text-muted underline hover:text-ink">
          {showAll ? "less" : `more (${hidden})`}</button></li>
      )}
    </ul>
  )
}

function ForecastBody({ f }: { f: ForecastResp }) {
  const off = f.points_off
  return (
    <div className="mt-2 flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-1">
        <div><div className="text-[36px] font-semibold leading-none tabular">{pct(f.predicted)}</div>
          <div className="text-[14px] text-muted">forecast on {shortDate(f.forecast_as_of)}</div></div>
        <div className="pb-4 text-[22px] text-muted">→</div>
        <div><div className="text-[36px] font-semibold leading-none tabular">{pct(f.actual)}</div>
          <div className="text-[14px] text-muted">actually built</div></div>
      </div>
      <div className="text-[17px]">
        {Math.abs(off) < 0.5 ? "On the mark." : `${Math.abs(off).toFixed(1)} points ${off > 0 ? "cautious" : "optimistic"}.`}{" "}
        <span className="text-muted">We said likely between {pct(f.p10)} and {pct(f.p90)}: {f.inside_range ? "inside" : "outside"} that range.</span>
      </div>
      <div className="text-[15px] text-muted">On the day planned: {pct(f.predicted_date)} forecast, {pct(f.actual_date)} built.</div>
      {f.note && <div className="text-[14px] text-muted">{f.note}</div>}
      <Link to="/trust" className="text-[15px] underline">How we test the forecast</Link>
    </div>
  )
}

function SinceBody({ y }: { y: SinceResp }) {
  const built = y.built_units_so_far.now - y.built_units_so_far.yesterday
  const ch = y.score_month.now - y.score_month.yesterday
  const mv = y.biggest_moves[0]
  return (
    <div className="mt-2 flex flex-col gap-2 text-[17px]">
      {(built > 0 || y.built_units_so_far.now > 0) && <div><b className="font-semibold">{units(built)}</b> more units built</div>}
      <div>Forecast {pct1(y.score_month.yesterday)} → {pct1(y.score_month.now)} <span className="text-muted">({points(ch)})</span></div>
      {ch < 0 && built > 0 && <div className="text-[15px] text-muted">Built units went up, but one day less is left for missing parts to arrive.</div>}
      {mv && (
        <div className="text-[15px] text-muted">
          Biggest change: {mv.so_id} {mv.fg_name}, {money("line", Math.abs(mv.change_value))} {mv.change_value < 0 ? "less" : "more"} expected
        </div>
      )}
    </div>
  )
}

function TrendBlock({ month, asOf, title }: { month: string; asOf: string; title: string }) {
  const tr = useApi<TrendResp>(q("/api/trend", { month, as_of: asOf }))      // only dates up to the as-of date
  if (tr.status !== "ok" || tr.data.points.length < 2) return null
  return (
    <div className="mt-4 border-t border-hair pt-3">
      <div className="label mb-1">{title}</div>
      <Trend points={tr.data.points} />
      {tr.data.still_working_out.length > 0 && <div className="text-[14px] text-muted">More weekly dates are still being worked out.</div>}
      <SamePointLastMonth month={month} asOf={asOf} />
    </div>
  )
}

const PREV_MONTH: Record<string, string> = { "2026-11": "2026-10", "2026-12": "2026-11", "2027-01": "2026-12" }

/** "At the same point in November: 33% on 15 Nov; it ended 50% built." Only dates known on the as-of date. */
function SamePointLastMonth({ month, asOf }: { month: string; asOf: string }) {
  const prev = PREV_MONTH[month]
  const day = Number(asOf.slice(8, 10))
  const inMonth = asOf >= `${month}-01`
  // same day of the previous month (clamped to its length); only meaningful once this month has started
  const last = prev ? new Date(Number(prev.slice(0, 4)), Number(prev.slice(5, 7)), 0).getDate() : 0
  const same = prev ? `${prev}-${String(Math.min(day, last)).padStart(2, "0")}` : null
  const tr = useApi<TrendResp>(prev && inMonth && same ? q("/api/trend", { month: prev, as_of: same }) : null)
  const fc = useApi<ForecastResp>(prev && inMonth ? q("/api/forecast-check", { month: prev, as_of: asOf }) : null)
  if (!prev || !inMonth || tr.status !== "ok" || !tr.data.points.length) return null
  const p = tr.data.points[tr.data.points.length - 1]
  const pname = MONTH_NAME[prev] ?? prev
  const ended = fc.status === "ok" && fc.data.actual != null ? `; it ended ${pct(fc.data.actual)} built` : ""
  return (
    <div className="mt-1 text-[15px] text-muted">
      Same point in {pname}: the forecast was {pct(p.score_month)} on {shortDate(p.as_of)}{ended}.
    </div>
  )
}

// ------------------------------------------------------------------ January: start now
function StartNow() {
  const { month, asOf, qs } = useScope()
  const pos = useApi<ChaseResp>(q("/api/chase", { month, as_of: asOf, kinds: "awaiting_approval,no_po", limit: 8 }))
  const boms = useApi<ChaseResp>(q("/api/chase", { month, as_of: asOf, kinds: "bom", limit: 10 }))
  return (
    <Card className="border-ink/20">
      <CardHeader>
        <SectionTitle right={<Link to={`/chase?${qs}`} className="text-[15px] underline">Full chase list, incl. supplier chases</Link>}>
          Start now for {MONTH_NAME[month]}: approve or raise POs, approve BOMs
        </SectionTitle>
      </CardHeader>
      <CardContent className="grid grid-cols-1 gap-6 pt-0 lg:grid-cols-[1.6fr_1fr]">
        <Gate s={pos}>{(p) => (
          <div>
            <div className="mb-1 text-[18px]">
              <b className="font-semibold">{p.total.actions}</b> POs to approve or raise · holding back <b className="font-semibold">{money("month", p.total.holds_back)}</b> of {MONTH_NAME[month]}'s plan
            </div>
            <div className="mb-2 text-[14px] text-muted">Ranked by points gained. Supplier chases are not in this list, so the overall #1 in the top bar can differ.</div>
            <ActionList items={p.items} />
          </div>
        )}</Gate>
        <Gate s={boms}>{(b) => (
          <div>
            <div className="mb-2 text-[18px]"><b className="font-semibold">{b.items.length}</b> new products waiting for BOM approval</div>
            {b.items.map((i) => (
              <div key={i.key} className="border-t border-hair py-2.5">
                <div className="text-[16px]">{i.action.replace("Approve the bill of materials for ", "Approve the BOM for ")}</div>
                <div className="text-[15px] text-muted">{i.owner} (NPD) · {money("action", i.holds_back)} of {MONTH_NAME[month]}'s plan can't be bought or built until then</div>
                {i.deadline && <Deadline item={i} />}
              </div>
            ))}
          </div>
        )}</Gate>
      </CardContent>
    </Card>
  )
}

function ActionList({ items }: { items: ChaseItem[] }) {
  return (
    <div>
      {items.map((i) => (
        <div key={i.key} className="grid grid-cols-[1fr_auto] gap-4 border-t border-hair py-2.5">
          <ActionSummary i={i} />
          <div className={`text-right tabular ${i.gain_pts != null && i.gain_pts >= 0.05 ? "text-[18px] font-semibold" : "text-[16px] text-muted"}`}>{pointsText(i)}</div>
        </div>
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ flow + its three answers
/** Which supplier or customer the flow chart is showing; shared by the chart and its answers below. */
function useFlowSel() {
  const { month, asOf } = useScope()
  const scope = `${month}|${asOf}`
  // the pick belongs to one month and as-of date: another month or date starts from the resting state
  const [pick, setPick] = useState<{ scope: string; sel: FlowSel } | null>(null)
  const sel = pick && pick.scope === scope ? pick.sel : null
  // click the same node again, or the plant, to return to the resting state
  const onSelect = useCallback((s: FlowSel) => setPick((cur) => {
    const was = cur && cur.scope === scope ? cur.sel : null
    return s.kind === "plant" || (was?.kind === s.kind && was.name === s.name) ? null : { scope, sel: s }
  }), [scope])
  return { sel, onSelect }
}

/** The pick, if that supplier or customer is in this chart; otherwise null (the resting state). */
function inChart(sel: FlowSel | null, f: FlowResp): FlowSel | null {
  if (!sel) return null
  if (sel.kind === "supplier") return f.suppliers.some((x) => x.name === sel.name) ? sel : null
  if (sel.kind === "customer") return f.customers.some((x) => x.name === sel.name) ? sel : null
  return null
}

/** The answers for what the flow chart is showing (how much it holds back, which orders, what to do). */
function FlowAnswersCard({ sel, onSelect }: { sel: FlowSel | null; onSelect: (s: FlowSel) => void }) {
  const { month, asOf } = useScope()
  const flow = useApi<FlowResp>(q("/api/flow", { month, as_of: asOf }))
  const chase = useApi<ChaseResp>(q("/api/chase", { month, as_of: asOf, limit: 500 }))
  if (flow.status !== "ok" || !flow.data.suppliers.length) return null
  const f = flow.data
  const current = inChart(sel, f) ?? { kind: "supplier" as const, name: f.suppliers[0].name }
  return (
    <Card className="bg-card/50">
      <CardContent className="pt-5">
        <FlowAnswers f={f} sel={current} chase={chase.status === "ok" ? chase.data.items : []} onSelect={onSelect} />
      </CardContent>
    </Card>
  )
}

function FlowSection({ sel, onSelect }: { sel: FlowSel | null; onSelect: (s: FlowSel) => void }) {
  const { month, asOf } = useScope()
  const flow = useApi<FlowResp>(q("/api/flow", { month, as_of: asOf }))
  return (
    <Card className="bg-card/50">
      <CardHeader>
        <SectionTitle right={<span className="text-[14px] text-muted">Click a supplier, the plant or a customer</span>}>
          Where the plan is held back
        </SectionTitle>
      </CardHeader>
      <CardContent className="pt-0">
        <Gate s={flow}>{(f) => {
          if (!f.suppliers.length) return <p className="text-[17px]">Nothing is held back by parts this month.</p>
          const shown = inChart(sel, f)
          const current = shown ?? { kind: "supplier" as const, name: f.suppliers[0].name }
          const kindWord = { supplier: "supplier", part: "part", customer: "customer" }[current.kind as "supplier" | "part" | "customer"]
          return (
            <>
              <div className="mb-2 text-[16px]">
                <b className="font-semibold">Showing:</b> {current.name}{" "}
                <span className="text-muted">({shown ? kindWord ?? "picked" : "holds back the most"}) · click a supplier, part or customer to change</span>
              </div>
              <Flow data={f} sel={shown} onSelect={onSelect} monthLabel={MONTH_NAME[month] ?? month} />
              <div className="mt-1 flex flex-wrap items-center justify-between gap-2">
                <span className="text-[14px] text-muted">Click a supplier, part or customer to light its path; click it again or the plan to clear. Colour = each customer's share that will get built. "Holds back N of {f.orders_in_plan} orders" counts orders it holds back by more than ₹10,000.</span>
                <Legend />
              </div>
              {f.single_points.length > 0 && (
                <div className="mt-2 rounded-md bg-neutral-soft px-3 py-2 text-[16px]">
                  <b className="font-semibold">Single points of failure:</b>{" "}
                  {[...f.single_points].sort((a, b) => b.orders - a.orders).slice(0, 5)
                    .map((x) => `${x.supplier} holds back more than ₹10,000 on ${x.orders} of ${f.orders_in_plan} orders (${money("supplier", x.holds_back)} in all)`).join(" · ")}
                  {f.single_points.length > 5 && <span className="text-muted"> · and {f.single_points.length - 5} more suppliers on a quarter or more of orders (see Chase list)</span>}
                </div>
              )}
            </>
          )
        }}</Gate>
      </CardContent>
    </Card>
  )
}

function FlowAnswers({ f, sel, chase, onSelect }: { f: FlowResp; sel: FlowSel; chase: ChaseItem[]; onSelect: (s: FlowSel) => void }) {
  const { qs, month } = useScope()
  const total = f.customers.reduce((x, c) => x + c.value_at_risk, 0)    // = the month's ₹ at risk (customers add up)
  const ans = useMemo(() => {
    if (sel.kind === "customer") {
      const c = f.customers.find((x) => x.name === sel.name)!
      const ids = new Set(c.orders.map((o) => o.so_id))
      return {
        h: c.name, big: `${pct(c.score_month)} will get built`, sub: `${money("customer", c.value_at_risk)} at risk of their ${money("customer", c.planned_value)} in ${MONTH_NAME[month]}`,
        ordersTitle: `All ${c.orders.length} orders`, orders: c.orders, customers: null as null | [string, number][],
        first: chase.find((i) => i.so_id && ids.has(i.so_id)),
      }
    }
    if (sel.kind === "supplier") {
      const s = f.suppliers.find((x) => x.name === sel.name)!
      const cs = Object.entries(s.customers).sort((a, b) => b[1] - a[1])
      return {
        h: `${s.name} holds back`, big: money("supplier", s.value),
        sub: `of the ${money("month", total)} at risk in ${MONTH_NAME[month]} · ` + (s.group ? `${s.parts} late parts across these suppliers` : `mainly ${s.main_part}${s.parts > 1 ? ` · ${s.parts} late parts` : ""}${s.orders ? ` · held back by more than ₹10,000 on ${s.orders} of ${f.orders_in_plan} orders` : ""}`),
        ordersTitle: "Customers waiting on it · ₹ it holds back", orders: null, customers: cs,
        first: s.group ? undefined : chase.find((i) => i.supplier === s.name),
      }
    }
    return {
      h: "Held back by parts (supplier, approval, no PO)", big: money("month", f.held_back_by_suppliers), sub: `of the ${money("month", total)} at risk in ${MONTH_NAME[month]}, across ${f.orders_in_plan} orders`,
      ordersTitle: "Customers · ₹ at risk", orders: null, customers: f.customers.map((c) => [c.name, c.value_at_risk] as [string, number]),
      first: chase[0],
    }
  }, [f, sel, chase, month, total])

  return (
    <div className="mt-4 grid grid-cols-1 gap-6 border-t border-hair pt-4 md:grid-cols-3">
      <div>
        <div className="label">How much</div>
        <div className="mt-1 text-[15px] text-muted">{ans.h}</div>
        <div className="text-[30px] font-semibold leading-tight">{ans.big}</div>
        <div className="text-[15px] text-muted">{ans.sub}</div>
      </div>
      <div>
        <div className="label">{ans.ordersTitle}</div>
        <div className="mt-1 flex flex-col">
          {ans.orders?.map((o) => (
            <Link key={o.so_id} to={`/orders/${o.so_id}?${qs}`} className="flex items-center justify-between gap-3 border-b border-hair py-1.5 text-[16px] hover:bg-neutral-soft">
              <span className="underline decoration-hair">{o.so_id}</span>
              <span className="flex items-center gap-3"><span className="text-[14px] text-muted tabular">{money("order", o.value_at_risk)} at risk in {MONTH_NAME[month]}</span><ScoreBadge share={o.score_month} /><Chevron /></span>
            </Link>
          ))}
          {ans.customers?.filter(([, v]) => v >= 5e4).map(([name, v]) => {
            const c = f.customers.find((x) => x.name === name)
            return (
              <button key={name} onClick={() => onSelect({ kind: "customer", name })} data-burst data-dot-from={`flow:customer:${name}`}
                className="flex items-center justify-between gap-3 border-b border-hair py-1.5 text-left text-[16px] hover:bg-neutral-soft">
                <span>{name}</span>
                <span className="flex items-center gap-3"><span className="text-[14px] text-muted tabular">{money("customer", v)}</span>{c && <ScoreBadge share={c.score_month} />}<Chevron /></span>
              </button>
            )
          })}
        </div>
      </div>
      <div>
        <div className="label">Chase first</div>
        {ans.first ? (
          <div className="mt-1" data-dot-from={ans.first.supplier ? `flow:supplier:${ans.first.supplier}` : undefined}>
            <div className="text-[17px]">{ans.first.action}</div>
            <div className="text-[15px] text-muted">{ans.first.owner} · {ans.first.why}</div>
            {ans.first.deadline && <Deadline item={ans.first} />}
            {ans.first.gain_pts != null && <div className="mt-1 text-[20px] font-semibold">+{ans.first.gain_pts.toFixed(1)} points for the month</div>}
          </div>
        ) : <div className="mt-1 text-[16px] text-muted">No single action stands out. See the orders.</div>}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ what holds it back (waterfall)
/** Plan ₹ at the top, each cause taken off in turn, what will get built at the bottom.
 *  The causes add up exactly to the value at risk, so the steps meet. Rust = parts, grey = not about parts. */
function Causes({ s }: { s: ScoreResp }) {
  const h = s.headline
  const name = MONTH_NAME[h.month] ?? h.month
  const causes = s.causes.filter((c) => c.value >= 5e4).sort((a, b) => b.value - a.value)
  const total = h.value_at_risk_month
  const plan = h.planned_value || 1
  const parts = (cause: string) => !(cause === "execution" || cause === "other" || cause === "not_built")
  type Step = { key: string; label: string; from: number; to: number; kind: "total" | "parts" | "other"; value: number }
  const steps: Step[] = [{ key: "plan", label: `${name} plan`, from: 0, to: plan, kind: "total", value: plan }]
  let left = plan
  for (const c of causes) {
    steps.push({ key: c.cause, label: c.label, from: left - c.value, to: left, kind: parts(c.cause) ? "parts" : "other", value: c.value })
    left -= c.value
  }
  steps.push({ key: "built", label: "Will get built", from: 0, to: h.exp_value_month, kind: "total", value: h.exp_value_month })
  const color = { total: "#3d3d3d", parts: "#c2603a", other: "#b9b8b4" }
  return (
    <Card>
      <CardHeader>
        <SectionTitle right={<span className="text-[17px] font-semibold">{money("month", total)} at risk in {name}</span>}>What holds it back</SectionTitle>
      </CardHeader>
      <CardContent className="pt-0">
        <div className="flex flex-col gap-1.5">
          {steps.map((st) => (
            <div key={st.key} className="grid grid-cols-[170px_1fr_76px] items-center gap-3">
              <div className={`text-[16px] leading-tight ${st.kind === "total" ? "font-semibold" : ""}`}>{st.label}</div>
              <div className="relative h-7">
                <div className="absolute inset-y-0 rounded-[3px]"
                  style={{ left: `${(st.from / plan) * 100}%`, width: `max(2px, ${((st.to - st.from) / plan) * 100}%)`, background: color[st.kind] }} />
              </div>
              <div className={`text-right text-[16px] tabular ${st.kind === "total" ? "font-semibold" : ""}`}>
                {st.kind === "total" ? "" : "−"}{money("cause", st.value)}
              </div>
            </div>
          ))}
        </div>
        <p className="mt-3 text-[14px] text-muted">
          {name}'s plan {money("month", plan)}, minus each cause, leaves {money("month", h.exp_value_month)} that will get built. The causes add up to the {money("month", total)} at risk. Rust = held back by parts, grey = not about parts.
        </p>
      </CardContent>
    </Card>
  )
}

// ------------------------------------------------------------------ calendar of days
function Calendar({ final }: { final: boolean }) {
  const { month, asOf, qs } = useScope()
  const days = useApi<{ days: Rollup[] }>(q("/api/days", { month, as_of: asOf }))
  return (
    <Card>
      <CardHeader><SectionTitle right={<span className="text-[14px] text-muted">Click a day to see its orders</span>}>Each day · share that {final ? "was" : "will get"} built</SectionTitle></CardHeader>
      <CardContent className="pt-0">
        <Gate s={days}>{(d) => {
          const by = new Map(d.days.map((x) => [String(x.key).slice(0, 10), x]))
          const first = new Date(month + "-01T00:00:00")
          const lead = (first.getDay() + 6) % 7
          const n = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate()
          const cells: (number | null)[] = [...Array(lead).fill(null), ...Array.from({ length: n }, (_, i) => i + 1)]
          while (cells.length % 7) cells.push(null)
          const iso = (day: number) => `${month}-${String(day).padStart(2, "0")}`
          // share of each calendar week's plan value that will get built (shows a back-loaded month)
          const week = (row: number) => {
            const ds = cells.slice(row * 7, row * 7 + 7).filter((x): x is number => x != null).map((x) => by.get(iso(x))).filter(Boolean) as Rollup[]
            const pv = ds.reduce((a, x) => a + x.planned_value, 0)
            return pv > 0 ? ds.reduce((a, x) => a + x.exp_value_month, 0) / pv : null
          }
          const cell = (day: number | null, i: number) => {
                  if (day == null) return <div key={`e${i}`} />
                  const iso = `${month}-${String(day).padStart(2, "0")}`
                  const r = by.get(iso)
                  if (!r) return <div key={iso} className="min-h-[54px] rounded-md px-2 py-1 text-[14px] text-faint">{day}</div>
                  const past = !final && iso < asOf
                  const b = BAND_CLASS[band(r.score_month)]
                  return (
                    <Link key={iso} to={`/orders?${qs}&day=${iso}`} title={`${dayLabel(iso)}: ${pct(r.score_month)} of ${money("day", r.planned_value)}`}
                      className={`min-h-[54px] rounded-md px-2 py-1 hover:outline hover:outline-2 hover:outline-ink ${past ? "bg-neutral-soft text-muted" : `${b.soft} ${b.text}`}`}>
                      <div className="text-[14px]">{day}</div>
                      <div className="text-[18px] font-semibold leading-tight tabular">{pct(r.score_month)}</div>
                    </Link>
                  )
          }
          return (
            <>
              <div className="grid grid-cols-[repeat(7,minmax(0,1fr))_64px] gap-1.5">
                {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun", "Week"].map((w) => <div key={w} className={`text-[14px] text-muted ${w === "Week" ? "font-semibold" : ""}`}>{w}</div>)}
                {cells.flatMap((day, i) => {
                  const wk = i % 7 === 6 ? (() => { const v = week(Math.floor(i / 7)); return (
                    <div key={`w${i}`} className={`min-h-[54px] rounded-md border-2 px-2 py-1 ${v == null ? "border-transparent" : `border-hair ${BAND_CLASS[band(v)].text}`}`}>
                      <div className="text-[14px] text-muted">week</div>
                      <div className="text-[18px] font-semibold leading-tight tabular">{v == null ? "" : pct(v)}</div>
                    </div>) })() : null
                  return [cell(day, i), wk].filter(Boolean)
                })}
              </div>
              <Legend className="mt-3" past={final} />
              {!final && <p className="mt-1 text-[14px] text-muted">Grey = days already past (partly built). Blank = no build planned. Click a day for its orders.</p>}
            </>
          )
        }}</Gate>
      </CardContent>
    </Card>
  )
}

export { Badge }
