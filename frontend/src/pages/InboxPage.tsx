import { useEffect, useMemo, useRef, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { Gate, SectionTitle, Chevron } from "@/components/common"
import { q, useApi } from "@/lib/api"
import { money, shortDate, units } from "@/lib/format"

/* Value Chain Inbox (bonus). 518 open problems from the inbox export, made easy for the CEO and a buyer.
   Money is counted once per build; per owner / stage / supplier it is "builds touched" (they overlap). */

type Sev = { critical: number; warning: number; watch: number }
type Part = { row_id: number; rm_code: string; rm_name: string; qty_needed: number; qty_usable: number; stage: string; owner: string
  days_in_stage: number; root_cause: string; severity: string; vendor: string | null; po_id: string | null }
type Build = Sev & { key: string; fg_code: string; fg_name: string; build_date: string; planned_qty: number; plan_dates?: number; value: number | null; rows: number; parts: Part[] }
type Order = Sev & { key: string; so_id: string; customer: string; due_date: string; so_value: number; value: number; rows: number
  no_value_builds: number; children: Build[] }
type Top = Sev & { key: string; value: number; rows: number; orders: number; children: Order[] }
type Facet = Sev & { key: string; rows: number; value: number; builds: number }
type Supplier = Sev & { vendor: string; rows: number; value: number; longest_wait: number; pos: string[]; owners: string[] }
type Forecast = { month: string; by: string; chance: number; decide_by: string | null }
type InboxResp = {
  as_of: string
  all: { rows: number; builds: number; orders: number; value: number; value_if_rows_added: number; no_value_builds: number; no_value_rows: number }
  shown: Sev & { rows: number; builds: number; orders: number; value: number }
  stages: Facet[]; owners: Facet[]; customers: Facet[]; customers_all: Facet[]; owners_all: Facet[]
  options: Record<string, string[]>; call_first: Supplier[]; tree: Top[]; forecast: Record<string, Forecast>
}

const FILTERS: { key: string; label: string; all: string }[] = [
  { key: "customer", label: "Customer", all: "All customers" },
  { key: "owner", label: "Owner", all: "Everyone" },
  { key: "stage", label: "Stage", all: "All stages" },
  { key: "severity", label: "Severity", all: "Any severity" },
  { key: "vendor", label: "Supplier", all: "All suppliers" },
  { key: "root_cause", label: "Cause", all: "Any cause" },
]
const SEV_CLASS: Record<string, string> = {
  Critical: "bg-risk-soft text-risk", Warning: "bg-warn-soft text-warn", Watch: "bg-neutral-soft text-muted",
}

function SevBadge({ s }: { s: string }) {
  return <span className={`inline-block rounded px-1.5 py-0.5 text-[14px] font-medium ${SEV_CLASS[s]}`}>{s}</span>
}

function SevCounts({ x }: { x: Sev; compact?: boolean }) {
  return (
    <span className="inline-flex gap-1.5 text-[14px] tabular">
      {x.critical > 0 && <span className="rounded bg-risk-soft px-1.5 text-risk">{x.critical} Critical</span>}
      {x.warning > 0 && <span className="rounded bg-warn-soft px-1.5 text-warn">{x.warning} Warning</span>}
      {x.watch > 0 && <span className="rounded bg-neutral-soft px-1.5 text-muted">{x.watch} Watch</span>}
    </span>
  )
}

export function InboxPage() {
  const [sp, setSp] = useSearchParams()
  const f = Object.fromEntries(FILTERS.map((x) => [x.key, sp.get(x.key)]).concat([["q", sp.get("q")], ["group", sp.get("group") ?? "customer"]]))
  const fresh = useApi<InboxResp>(q("/api/inbox", f))
  // keep the last results on screen while a new filter loads: the page keeps its height, so it doesn't jump to the top
  const [last, setLast] = useState<InboxResp | null>(null)
  useEffect(() => { if (fresh.status === "ok") setLast(fresh.data) }, [fresh])
  const data = fresh.status === "ok" || !last ? fresh : { status: "ok" as const, data: last }
  const refreshing = fresh.status !== "ok" && !!last
  const [open, setOpen] = useState<Set<string>>(new Set())
  const set = (k: string, v: string | null) => {
    const n = new URLSearchParams(sp)
    if (v) n.set(k, v); else n.delete(k)
    setSp(n, { replace: k === "q" })
  }
  const anyFilter = FILTERS.some((x) => f[x.key]) || !!f.q

  return (
    <div className={`flex flex-col gap-6 transition-opacity duration-150 ${refreshing ? "opacity-60" : ""}`} aria-busy={refreshing}>
      <Gate s={data}>{(d) => (
        <>
          <CeoView d={d} set={set} f={f} />
          <Strips d={d} set={set} f={f} />
          <Card>
            <CardContent className="flex flex-wrap items-end gap-3 pt-5">
              {FILTERS.map((x) => (
                <label key={x.key} className="flex flex-col text-[14px] text-muted">
                  {x.label}
                  <select value={f[x.key] ?? ""} onChange={(e) => set(x.key, e.target.value || null)} data-burst
                    className={`mt-0.5 rounded-md border bg-card px-2 py-1.5 text-[15px] text-ink ${f[x.key] ? "border-ink" : "border-hair"}`}>
                    <option value="">{x.all}</option>
                    {d.options[x.key].map((o) => <option key={o} value={o}>{o}</option>)}
                  </select>
                </label>
              ))}
              <label className="flex min-w-[220px] flex-1 flex-col text-[14px] text-muted">
                Search
                <input value={f.q ?? ""} onChange={(e) => set("q", e.target.value || null)} placeholder="Order, product, part, supplier or PO"
                  className="mt-0.5 rounded-md border border-hair bg-card px-2 py-1.5 text-[15px] text-ink" />
              </label>
              {anyFilter && (
                <button onClick={() => setSp(new URLSearchParams(f.group !== "customer" ? { group: f.group! } : {}))} data-burst
                  className="rounded-md border border-hair px-3 py-1.5 text-[15px] hover:bg-neutral-soft">Clear all</button>
              )}
            </CardContent>
          </Card>
          {f.owner && <MyList d={d} owner={f.owner} />}
          <Tree d={d} group={f.group ?? "customer"} set={set} open={open} setOpen={setOpen} />
        </>
      )}</Gate>
    </div>
  )
}

// ------------------------------------------------------------------ CEO view
function CeoView({ d, set, f }: { d: InboxResp; set: (k: string, v: string | null) => void; f: Record<string, string | null> }) {
  const max = Math.max(...d.customers_all.map((c) => c.value), 1)
  const ownersBy = d.owners_all                              // whole inbox, whatever is filtered below
  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1.25fr_1fr]">
      <Card>
        <CardContent className="pt-5">
          <div className="label">Value Chain Inbox · open problems as of 15 Dec · not our forecast</div>
          <div className="mt-2 text-[42px] font-semibold leading-tight tabular">{money("month", d.all.value)}
            <span className="text-[20px] font-normal text-muted"> at risk across builds 15 Dec – 30 Jan</span></div>
          <div className="text-[17px]">From the inbox file: counts {units(d.all.rows)} open problems on {d.all.builds} product builds across {d.all.orders} orders, not our forecast</div>
          <p className="mt-2 text-[14px] text-muted">
            Counted once per build: the file repeats a build's value on every part row (adding rows would say {money("month", d.all.value_if_rows_added)}).
            {d.all.no_value_builds > 0 && ` ${d.all.no_value_builds} build (${d.all.no_value_rows} rows) has no value given and is not in the total.`}
            {" "}Not the same as the plan score's ₹ at risk (one month's plan, our forecast): different builds, dates and method, so a customer's ₹ here is larger than on the Orders page.
          </p>
          <div className="label mt-4 mb-1">Which customers · inbox ₹ at risk, builds 15 Dec – 30 Jan · click to filter</div>
          {d.customers_all.map((c) => (
            <button key={c.key} onClick={() => set("customer", f.customer === c.key ? null : c.key)} data-burst
              className={`grid w-full grid-cols-[215px_1fr_80px_16px] items-center gap-3 rounded py-1 text-left text-[15px] hover:bg-neutral-soft ${f.customer === c.key ? "font-semibold" : ""}`}>
              <span className="truncate">{c.key}</span>
              <span className="h-3 rounded-sm bg-ink/70" style={{ width: `${Math.max(2, (c.value / max) * 100)}%` }} />
              <span className="text-right tabular">{money("customer", c.value)}</span>
              <Chevron open={f.customer === c.key} />
            </button>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardContent className="pt-5">
          <div className="label mb-1">Which owner has the most · click for their list</div>
          {ownersBy.map((o) => (
            <button key={o.key} data-burst aria-pressed={f.owner === o.key}
              onClick={() => { const on = f.owner !== o.key; jumpToList = on; set("owner", on ? o.key : null) }}
              className={`grid w-full grid-cols-[1fr_auto_auto] items-center gap-2 border-b border-hair py-2 text-left hover:bg-neutral-soft ${f.owner === o.key ? "font-semibold" : ""}`}>
              <span className="text-[16px]">{o.key} <span className="text-[14px] font-normal text-muted">· {o.rows} problems · builds touched {money("supplier", o.value)}</span></span>
              <SevCounts x={o} compact />
              <span className="whitespace-nowrap text-[14px] font-normal text-muted underline">{f.owner === o.key ? "Clear ✕" : "See list"}</span>
            </button>
          ))}
          <p className="mt-2 text-[14px] text-muted">Problems add up to {d.all.rows}. ₹ per owner overlaps: one build can wait on several owners.</p>
          <p className="mt-1 text-[14px] text-muted">Severity = days to the build date: Critical 7 or less, Warning 8–21, Watch 22 or more.</p>
        </CardContent>
      </Card>
    </div>
  )
}

// ------------------------------------------------------------------ stage strip
function Strips({ d, set, f }: { d: InboxResp; set: (k: string, v: string | null) => void; f: Record<string, string | null> }) {
  return (
    <Card>
      <CardHeader><SectionTitle right={<span className="text-[14px] text-muted">click a stage to filter</span>}>Where it is stuck · stages in order</SectionTitle></CardHeader>
      <CardContent className="grid grid-cols-2 gap-2 pt-0 md:grid-cols-4 lg:grid-cols-7">
        {d.stages.map((s, i) => (
          <button key={s.key} onClick={() => set("stage", f.stage === s.key ? null : s.key)} data-burst
            className={`flex flex-col rounded-lg border px-3 py-2 text-left hover:bg-neutral-soft ${f.stage === s.key ? "border-ink" : "border-hair"} ${s.rows === 0 ? "opacity-50" : ""}`}>
            <span className="text-[14px] text-muted">{i + 1}. {s.key}</span>
            <span className="text-[26px] font-semibold leading-tight tabular">{s.rows}</span>
            <span className="text-[14px] text-muted">{s.critical > 0 ? <span className="text-risk">{s.critical} Critical · </span> : null}{s.builds} builds</span>
          </button>
        ))}
      </CardContent>
    </Card>
  )
}

// ------------------------------------------------------------------ buyer: my list + call first
/** Set when an owner is clicked, so their list scrolls into view once (not on page load or other filter changes). */
let jumpToList = false

function MyList({ d, owner }: { d: InboxResp; owner: string }) {
  const top = d.call_first.slice(0, 5)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!jumpToList || !ref.current) return
    jumpToList = false
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches
    ref.current.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" })
  }, [owner])
  return (
    <Card ref={ref} className="scroll-mt-28 border-ink/30">
      <CardHeader><SectionTitle>{owner}'s list · {plural(d.shown.rows, "problem")}{d.shown.critical ? `, ${d.shown.critical} Critical` : ""}</SectionTitle></CardHeader>
      <CardContent className="pt-0">
        {top.length === 0 ? <p className="text-[16px] text-muted">None of these waits on a supplier (approvals, POs to raise or parts lists).</p> : (
          <>
            <div className="label mb-1">Call first</div>
            {top.map((s, i) => (
              <div key={s.vendor} className="grid grid-cols-[28px_1fr_auto] items-start gap-3 border-t border-hair py-2.5">
                <span className="text-[20px] font-semibold text-muted">{i + 1}</span>
                <div>
                  <div className="text-[17px] font-semibold">{s.vendor}</div>
                  <div className="text-[14px] text-muted">
                    Quote {s.pos.slice(0, 4).join(", ")}{s.pos.length > 4 ? ` and ${s.pos.length - 4} more` : ""} · waiting up to {s.longest_wait} days · builds touched {money("supplier", s.value)}
                  </div>
                </div>
                <SevCounts x={s} />
              </div>
            ))}
            <p className="mt-2 text-[14px] text-muted">Ranked by Critical problems, then value of builds touched, then the longest wait.</p>
          </>
        )}
      </CardContent>
    </Card>
  )
}

// ------------------------------------------------------------------ expandable tree
function Tree({ d, group, set, open, setOpen }: {
  d: InboxResp; group: string; set: (k: string, v: string | null) => void; open: Set<string>; setOpen: (s: Set<string>) => void
}) {
  const allKeys = useMemo(() => {
    const ks: string[] = []
    d.tree.forEach((t) => { ks.push(`t:${t.key}`); t.children.forEach((o) => { ks.push(`o:${t.key}:${o.key}`); o.children.forEach((b) => ks.push(`b:${t.key}:${b.key}`)) }) })
    return ks
  }, [d])
  const small = d.shown.rows <= 25
  const isOpen = (k: string) => small || open.has(k)
  const toggle = (k: string) => { const n = new Set(open); if (n.has(k)) n.delete(k); else n.add(k); setOpen(n) }
  const groups = [["customer", "Customer"], ["owner", "Owner"], ["supplier", "Supplier"], ["stage", "Stage"]]
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SectionTitle>{plural(d.shown.rows, "problem")} · {plural(d.shown.orders, "order")} · {money("month", d.shown.value)} at risk in the inbox (15 Dec – 30 Jan)</SectionTitle>
          <div className="flex flex-wrap items-center gap-2 text-[14px]">
            <span className="text-muted">Group by</span>
            <div className="flex overflow-hidden rounded-md border border-hair">
              {groups.map(([k, l]) => (
                <button key={k} onClick={() => set("group", k === "customer" ? null : k)} data-burst
                  className={`px-2.5 py-1 ${group === k ? "bg-ink text-white" : "bg-card hover:bg-neutral-soft"}`}>{l}</button>
              ))}
            </div>
            <button onClick={() => setOpen(new Set(allKeys))} className="rounded-md border border-hair px-2.5 py-1 hover:bg-neutral-soft">Expand all</button>
            <button onClick={() => setOpen(new Set())} className="rounded-md border border-hair px-2.5 py-1 hover:bg-neutral-soft">Collapse all</button>
          </div>
        </div>
      </CardHeader>
      <CardContent className="pt-0">
        {d.tree.length === 0 && <p className="py-4 text-[16px] text-muted">Nothing matches these filters. Clear a filter or the search.</p>}
        {d.tree.map((t) => (
          <div key={t.key} className="border-t border-hair">
            <Row k={`t:${t.key}`} open={isOpen(`t:${t.key}`)} toggle={toggle} level={0}
              left={<><b className="font-semibold">{t.key}</b> <span className="text-muted">· {plural(t.orders, "order")} · {plural(t.rows, "problem")}</span></>}
              right={<><SevCounts x={t} compact /><span className="w-[90px] text-right font-semibold tabular">{money(group === "customer" ? "customer" : "supplier", t.value)}</span></>} />
            {isOpen(`t:${t.key}`) && t.children.map((o) => (
              <div key={o.key}>
                <Row k={`o:${t.key}:${o.key}`} open={isOpen(`o:${t.key}:${o.key}`)} toggle={toggle} level={1}
                  left={<><Link to={`/orders/${o.so_id}?month=${monthOf(o.children[0]?.build_date)}&as_of=2026-12-15`} className="font-medium underline decoration-hair" onClick={(e) => e.stopPropagation()}>{o.so_id}</Link>
                    {group !== "customer" && <span> · {o.customer}</span>}
                    <span className="text-muted"> · due {shortDate(o.due_date)} · order value {money("order", o.so_value)}</span></>}
                  right={<><SevCounts x={o} compact /><span className="w-[90px] text-right tabular">{money("order", o.value)}</span></>} />
                {isOpen(`o:${t.key}:${o.key}`) && o.children.map((b) => (
                  <div key={b.key}>
                    <Row k={`b:${t.key}:${b.key}`} open={isOpen(`b:${t.key}:${b.key}`)} toggle={toggle} level={2}
                      left={<>{b.fg_name} <span className="text-muted">· {(b.plan_dates ?? 1) > 1
                        ? <>from {shortDate(b.build_date)} · {units(b.planned_qty)} units still to build</>
                        : <>build {shortDate(b.build_date)} · {units(b.planned_qty)} units</>} · {plural(b.rows, "part")} short</span></>}
                      right={<><SevCounts x={b} compact /><span className="w-[90px] text-right tabular">{b.value == null ? <span className="text-[14px] text-muted">value not given</span> : money("line", b.value)}</span></>} />
                    {isOpen(`b:${t.key}:${b.key}`) && <Parts parts={b.parts} so={o.so_id} month={monthOf(b.build_date)} fc={d.forecast} />}
                  </div>
                ))}
              </div>
            ))}
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

const monthOf = (d?: string) => (d ? d.slice(0, 7) : "2026-12")
const plural = (n: number, word: string) => `${n.toLocaleString("en-IN")} ${word}${n === 1 ? "" : "s"}`

function Row({ k, open, toggle, level, left, right }: { k: string; open: boolean; toggle: (k: string) => void; level: number; left: React.ReactNode; right: React.ReactNode }) {
  return (
    <div role="button" tabIndex={0} onClick={() => toggle(k)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && toggle(k)}
      className="flex cursor-pointer flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2 text-[15px] hover:bg-neutral-soft"
      style={{ paddingLeft: level * 22 }}>
      <span><span className="inline-block w-5"><Chevron open={open} /></span>{left}</span>
      <span className="flex items-center gap-3">{right}</span>
    </div>
  )
}

function Parts({ parts, so, month, fc }: { parts: Part[]; so: string; month: string; fc: Record<string, Forecast> }) {
  return (
    <div className="mb-2 ml-[66px] rounded-md border border-hair bg-canvas">
      <div className="grid grid-cols-[1.4fr_90px_1.3fr_1fr_auto] gap-3 px-3 py-1.5 text-[14px] text-muted">
        <span>Part</span><span className="text-right">Usable / needed</span><span>Stuck at</span><span>Owner · days</span><span>Severity</span>
      </div>
      {parts.map((p) => {
        const f = fc[`${month}|${so}|${p.rm_code}`]
        return (
          <div key={p.row_id} className="grid grid-cols-[1.4fr_90px_1.3fr_1fr_auto] items-start gap-3 border-t border-hair px-3 py-2 text-[14px]">
            <span>{p.rm_name}
              {(p.vendor || p.po_id) && <span className="block text-[14px] text-muted">{p.vendor ?? ""}{p.po_id ? ` · ${p.po_id}` : ""}</span>}
              {f && (
                <Link to={`/orders/${so}?month=${month}&as_of=2026-12-15`} className="mt-0.5 inline-block rounded border border-hair bg-card px-1.5 text-[14px] text-ink hover:bg-neutral-soft">
                  Our forecast: {Math.round(f.chance * 100)}% chance in stores by {shortDate(f.by)}
                  {f.decide_by && (f.decide_by < "2026-12-15" ? ` · was due ${shortDate(f.decide_by)}` : ` · decide by ${shortDate(f.decide_by)}`)}
                </Link>
              )}
            </span>
            <span className="text-right tabular">{units(p.qty_usable)} / {units(p.qty_needed)}</span>
            <span>{p.stage}<span className="block text-[14px] text-muted">{p.root_cause}</span></span>
            <span>{p.owner}<span className="block text-[14px] text-muted">{p.days_in_stage} days in this stage</span></span>
            <SevBadge s={p.severity} />
          </div>
        )
      })}
    </div>
  )
}
