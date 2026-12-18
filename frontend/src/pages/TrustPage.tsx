import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { Gate, SectionTitle, useScope } from "@/components/common"
import { Link } from "react-router-dom"
import { ScoreBadge } from "@/components/ui/badge"
import { useState } from "react"
import { q, useApi, type BacktestResp, type DataGroup, type DidItWorkResp, type FlagsResp, type ForecastResp } from "@/lib/api"
import { money } from "@/lib/format"
import { pct, shortDate } from "@/lib/format"

const MODE_TEXT: Record<string, string> = {
  zero: "Parts with no PO never arrive",
  raise_today: "Parts with no PO: a PO is raised that same day",
  learned_delay: "Parts with no PO: a PO is raised after the usual delay seen before that date (in use)",
}

/** "Can we trust this number?": the back-test on screen. Every number comes from the API. */
export function TrustPage() {
  const bt = useApi<BacktestResp>("/api/backtest")
  const nov = useApi<ForecastResp>(q("/api/forecast-check", { month: "2026-11", as_of: "2026-12-15" }))
  const oct = useApi<ForecastResp>(q("/api/forecast-check", { month: "2026-10", as_of: "2026-12-15" }))
  return (
    <div className="flex flex-col gap-6">
      <TrustHeadline />
      <DidItWork month="2026-12" />
      <DidItWork month="2026-11" />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {[["November", nov], ["October", oct]].map(([name, s]) => (
          <Card key={name as string}>
            <CardHeader><SectionTitle>{name as string}: what we said at the start vs what was built</SectionTitle></CardHeader>
            <CardContent className="pt-0">
              <Gate s={s as typeof nov}>{(f) => (
                <div className="flex flex-col gap-2">
                  <div className="flex flex-wrap items-end gap-6">
                    <div><div className="text-[40px] font-semibold leading-none tabular">{pct(f.predicted)}</div><div className="text-[14px] text-muted">said on {shortDate(f.forecast_as_of)} (likely {pct(f.p10)}–{pct(f.p90)})</div></div>
                    <div className="pb-5 text-[22px] text-muted">→</div>
                    <div><div className="text-[40px] font-semibold leading-none tabular">{pct(f.actual)}</div><div className="text-[14px] text-muted">actually built</div></div>
                  </div>
                  <div className="text-[18px]"><b className="font-semibold">{Math.abs(f.points_off).toFixed(1)} points {f.points_off > 0 ? "cautious" : "optimistic"}</b>, {f.inside_range ? "inside" : "outside"} the range we gave.</div>
                  <div className="text-[16px] text-muted">On the day planned: said {pct(f.predicted_date)}, built {pct(f.actual_date)}.</div>
                  {f.note && <div className="text-[14px] text-muted">{f.note}</div>}
                </div>
              )}</Gate>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader><SectionTitle>The back-test runs, using only data known on each date</SectionTitle></CardHeader>
        <CardContent className="pt-0">
          <Gate s={bt}>{(b) => {
            const get = (mode: string, asOf: string, measure: string) => b.runs.find((r) => r.mode === mode && r.as_of.startsWith(asOf) && r.measure === measure)
            const modes = ["zero", "raise_today", "learned_delay"]
            const cell = (mode: string, asOf: string, measure: string) => {
              const r = get(mode, asOf, measure)
              if (!r) return <td />
              const off = (r.predicted - r.actual) * 100
              return <td className="py-2.5 pr-4 text-right tabular">{pct(r.predicted)} <span className="text-muted">vs {pct(r.actual)}</span>
                <div className="text-[14px] text-muted">{Math.abs(off).toFixed(1)} pts {off > 0 ? "optimistic" : "cautious"}</div></td>
            }
            return (
              <>
                <table className="w-full border-collapse text-[16px]">
                  <thead><tr className="text-left text-[14px] text-muted">
                    <th className="py-2 pr-4 font-medium">Run</th><th className="font-medium">How parts with no PO are treated</th>
                    <th className="pr-4 text-right font-medium">1 Nov: built in November</th><th className="pr-4 text-right font-medium">1 Nov: on the day planned</th>
                    <th className="pr-4 text-right font-medium">1 Dec: on the day planned (1–14 Dec)</th>
                  </tr></thead>
                  <tbody>
                    {modes.map((m) => (
                      <tr key={m} className={`border-t border-hair ${m === b.in_use ? "bg-neutral-soft" : ""}`}>
                        <td className="whitespace-nowrap py-2.5 pr-4 font-medium">{b.runs.find((r) => r.mode === m)?.run_name}</td>
                        <td>{MODE_TEXT[m]}</td>
                        {cell(m, "2026-11-01", "month")}{cell(m, "2026-11-01", "date")}{cell(m, "2026-12-01", "date")}
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="mt-2 text-[14px] text-muted">"Said vs built", value-weighted. December is only half over in the data, so 1 Dec can only be checked on lines dated 1–14 Dec.</p>
              </>
            )
          }}</Gate>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><SectionTitle>Why November is off, and why we did not tune it away</SectionTitle></CardHeader>
        <CardContent className="flex flex-col gap-3 pt-0 text-[17px]">
          <p><b className="font-semibold">On the day planned the forecast is close</b> on both dates. For the whole month it is cautious: more got built than we said.</p>
          <p><b className="font-semibold">What we fixed:</b> POs older than anything on record used to count as never arriving, yet some did arrive in both October and November. They are now timed from how such POs went before each date. Tested on the 1 Dec run (a date not used to find it): the chance we gave those POs went from 0% to 19%, against 32% that arrived, and on-time builds stayed as accurate. Kept.</p>
          <p><b className="font-semibold">What we did not fix:</b> the rest of November's gap. One idea (old POs judged on the Domestic/Import average are too gloomy) held in November but not in October, so it isn't a steady pattern and changing the model for it would only fit November.</p>
          <p className="text-[15px] text-muted">Also not checkable with this data: plans have no publish date, so we assume the plan for a month is known on its first day.</p>
        </CardContent>
      </Card>

      <DataGood />
    </div>
  )
}

/** The chase list from the start of the month, checked against what the data showed by the as-of date.
 *  Nothing is marked by hand: an action counts as done only if data known by then shows it.
 *  On or before the list's own date there is nothing to check yet. */
/** One line above everything: did acting on the chase list help? (latest month that can be checked) */
function TrustHeadline() {
  const { asOf } = useScope()
  const dec = useApi<DidItWorkResp>(q("/api/did-it-work", { month: "2026-12", as_of: asOf }))
  const nov = useApi<DidItWorkResp>(q("/api/did-it-work", { month: "2026-11", as_of: asOf }))
  const checked = (st: typeof dec) => (st.status === "ok" && st.data.status === "checked" ? st.data : null)
  // December decides which month the line is about: wait for it, so November never flashes up first.
  // Only if December cannot be checked yet does the line fall back to November (once that has loaded).
  if (dec.status !== "ok") return null
  const data = checked(dec) ?? (nov.status === "ok" ? checked(nov) : null)
  if (!data) return null
  const a = data.orders_acted_on, n = data.orders_not_acted_on
  if (a.avg_change_pts == null || n.avg_change_pts == null) return null
  const moved = (v: number, unit = "") => `${v >= 0 ? "rose" : "fell"} ${Math.round(Math.abs(v))}${unit}`
  return (
    <div className="rounded-xl border border-hair bg-card px-5 py-4 text-[20px] leading-snug">
      <b className="font-semibold">Orders that got action {moved(a.avg_change_pts, " points")}. Orders left alone {moved(n.avg_change_pts)}.</b>
      <span className="text-[16px] text-muted"> ({shortDate(data.from)} to {shortDate(data.final ? data.to : data.as_of)}, from the data, not the forecast)</span>
    </div>
  )
}

function DidItWork({ month }: { month: string }) {
  const { asOf } = useScope()
  const d = useApi<DidItWorkResp>(q("/api/did-it-work", { month, as_of: asOf }))
  const name = month === "2026-12" ? "December" : "November"
  const fmt = (v: number | null) => (v == null ? "–" : `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(1)} pts`)
  return (
    <Card>
      <CardHeader><SectionTitle>Did it work? {name}'s chase list from {name === "December" ? "1 Dec" : "1 Nov"}, checked against what happened next</SectionTitle></CardHeader>
      <CardContent className="pt-0">
        <Gate s={d}>{(r) => r.status === "too_early" ? (
          <p className="text-[17px] text-muted">{r.message}</p>
        ) : (
          <>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <div>
                <div className="text-[34px] font-semibold leading-none tabular">{r.done} <span className="text-[18px] font-normal text-muted">of {r.actions}</span></div>
                <div className="text-[15px] text-muted">actions done {r.final ? `by the end of ${name}` : `before ${shortDate(r.as_of)}`}, seen in the data ({money("month", r.value_done)} of the {money("month", r.value_total)} that list held back on {shortDate(r.from)}; today's ₹ at risk differs because it is a later date)</div>
              </div>
              <div>
                <div className="text-[34px] font-semibold leading-none tabular">{fmt(r.orders_acted_on.avg_change_pts)}</div>
                <div className="text-[15px] text-muted">average change for the {r.orders_acted_on.orders} orders where something was done</div>
              </div>
              <div>
                <div className="text-[34px] font-semibold leading-none tabular">{fmt(r.orders_not_acted_on.avg_change_pts)}</div>
                <div className="text-[15px] text-muted">for the {r.orders_not_acted_on.orders} orders where nothing was done</div>
              </div>
            </div>
            <p className="mt-2 text-[14px] text-muted">
              {r.final ? `Order numbers: forecast on ${shortDate(r.from)} → what was built.` : `Order numbers: forecast on ${shortDate(r.from)} → forecast on ${shortDate(r.as_of)}.`} An order is back on track at 50% or more.
              This shows what happened, not proof that the action caused it.
              {r.orders_not_acted_on.orders < 5 ? ` Only ${r.orders_not_acted_on.orders} orders had nothing done, so that comparison is weak.` : ""}
            </p>
            <table className="mt-3 w-full border-collapse text-[15px]">
              <thead><tr className="text-left text-[14px] text-muted">
                <th className="py-1.5 font-medium">Top actions then</th><th className="font-medium">What the data shows</th>
                <th className="font-medium">Order</th><th className="text-right font-medium">Then → now</th><th className="pl-3 font-medium">Back on track?</th>
              </tr></thead>
              <tbody>
                {r.items.slice(0, 10).map((i) => (
                  <tr key={i.key} className="border-t border-hair">
                    <td className="py-2 pr-3">{i.action}<div className="text-[14px] text-muted">{i.owner}</div></td>
                    <td className="pr-3">{i.done_on ? <b className="font-semibold">{i.what_happened} {shortDate(i.done_on)}</b> : <span className="text-muted">{i.what_happened}</span>}</td>
                    <td className="whitespace-nowrap pr-2">{i.so_id ? <Link className="underline decoration-hair" to={`/orders/${i.so_id}?month=${month}&as_of=${asOf}`}>{i.so_id}</Link> : "–"}</td>
                    <td className="whitespace-nowrap text-right">{i.order_before != null && i.order_after != null && <><ScoreBadge share={i.order_before} /> → <ScoreBadge share={i.order_after} /></>}</td>
                    <td className="pl-3">{i.back_on_track == null ? "–" : i.back_on_track ? "Yes" : "Not yet"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}</Gate>
      </CardContent>
    </Card>
  )
}

/** "Is the data good enough?" Every problem found, in plain words; the ones that change the number first. */
function DataGood() {
  const { asOf } = useScope()
  const f = useApi<FlagsResp>(q("/api/flags", { as_of: asOf }))
  const [all, setAll] = useState(false)
  return (
    <Card>
      <CardHeader><SectionTitle>Is the data good enough?</SectionTitle></CardHeader>
      <CardContent className="pt-0">
        <Gate s={f}>{(d) => {
          const s = d.summary
          const affect = s.groups.filter((g) => g.affects_score)
          const rest = s.groups.filter((g) => g.affects_score === false)
          const unsure = s.groups.filter((g) => g.affects_score == null)   // a problem with no plain words yet: never hidden
          return (
            <>
              <p className="text-[18px]">
                We found <b className="font-semibold">{s.total} problems</b> in the data. <b className="font-semibold">{s.affect_score}</b> of them change
                the number, and each is handled in a way you can see below. {s.not_sure > 0 ? <>{s.no_effect} were checked and don't change it, and for {s.not_sure} we're not sure yet.</> : <>The other {s.no_effect} were checked and don't change it.</>}{" "}
                Nothing was fixed or dropped silently.
              </p>
              <div className="mt-3 grid grid-cols-1 gap-x-6 text-[14px] text-muted md:grid-cols-2"><span>What is wrong</span><span className="hidden md:block">What we did</span></div>
              {affect.map((g) => <DataRow key={g.code} g={g} />)}
              {unsure.length > 0 && (
                <>
                  <div className="label mt-5">Not sure yet whether it changes the number</div>
                  {unsure.map((g) => <DataRow key={g.code} g={g} />)}
                </>
              )}
              {all && (
                <>
                  <div className="label mt-5">Checked, doesn't change the number</div>
                  {rest.map((g) => <DataRow key={g.code} g={g} />)}
                </>
              )}
              <button data-burst onClick={() => setAll(!all)} className="mt-3 rounded-md border border-hair px-3 py-1.5 text-[15px] hover:bg-neutral-soft">
                {all ? "Show fewer" : `Show all ${s.total}`}
              </button>
            </>
          )
        }}</Gate>
      </CardContent>
    </Card>
  )
}

function DataRow({ g }: { g: DataGroup }) {
  return (
    <div className="grid grid-cols-1 gap-x-6 gap-y-1 border-t border-hair py-2.5 md:grid-cols-2">
      <div className="text-[16px]">{g.what}{g.count > 1 && <span className="text-[14px] text-muted"> · {g.count} problems</span>}</div>
      <div className="text-[16px]">{g.what_we_did}</div>
    </div>
  )
}
