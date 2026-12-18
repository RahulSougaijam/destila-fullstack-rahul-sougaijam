import { BAND_CLASS, band, pct, shortDate } from "@/lib/format"

/* Small, plain charts. Neutral greys; a band colour only ever marks a score and always has its number. */

const DAY = 86400000
const t = (iso: string) => new Date(iso + "T00:00:00").getTime()

/** How unsure the number is: today's value on a 0-100% scale, the likely range around it, and
 *  (for months still running) how far off last month's forecast landed. */
export function RangeBar({ value, p10, p90, gapPts, gapLabel }: {
  value: number; p10: number; p90: number; gapPts?: number | null; gapLabel?: string
}) {
  const x = (v: number) => `${Math.max(0, Math.min(100, v * 100))}%`
  const b = BAND_CLASS[band(value)]
  const gap = gapPts != null && gapPts > 0.5 ? gapPts / 100 : null
  return (
    <div className="mt-4 select-none" aria-label={`Likely between ${pct(p10)} and ${pct(p90)}; best guess ${pct(value)}`}>
      <div className="relative h-[46px]">
        {/* scale */}
        <div className="absolute inset-x-0 top-[22px] h-px bg-hair" />
        {[0, 0.25, 0.5, 0.75, 1].map((v) => (
          <div key={v} className="absolute top-[18px] h-[9px] w-px bg-hair" style={{ left: x(v) }} />
        ))}
        {/* likely range */}
        <div className="absolute top-[16px] h-[13px] rounded-sm bg-neutral-soft" style={{ left: x(p10), width: `${(p90 - p10) * 100}%` }} />
        {/* last month's miss, drawn from today's value */}
        {gap && (
          <div className="absolute top-[22px] h-0 border-t-2 border-dotted border-muted/60"
            style={{ left: x(value), width: `${Math.min(gap, 1 - value) * 100}%` }} />
        )}
        {/* best guess */}
        <div className={`absolute top-[14px] h-[17px] w-[4px] -translate-x-1/2 rounded-sm ${b.fill}`} style={{ left: x(value) }} />
        <div className={`absolute top-0 -translate-x-1/2 text-[14px] font-semibold tabular ${b.text}`} style={{ left: x(value) }}>{pct(value)}</div>
        <div className="absolute top-[31px] -translate-x-full pr-1 text-[14px] text-muted tabular" style={{ left: x(p10) }}>{pct(p10)}</div>
        <div className="absolute top-[31px] pl-1 text-[14px] text-muted tabular" style={{ left: x(p90) }}>{pct(p90)}</div>
      </div>
      <div className="mt-1 flex justify-between text-[14px] text-faint"><span>0%</span><span>50%</span><span>100%</span></div>
      {gap && gapLabel && <div className="mt-1 text-[14px] text-muted">Dotted line: {gapLabel}</div>}
    </div>
  )
}

export type TrendPoint = { as_of: string; score_month: number; p10: number; p90: number; final: boolean }

/** The forecast for one month on each date it was worked out (weekly, plus yesterday and today). */
export function Trend({ points, height = 84 }: { points: TrendPoint[]; height?: number }) {
  if (points.length < 2) return null
  const W = 320, H = height, padX = 42, padY = 14
  const x0 = t(points[0].as_of), x1 = t(points[points.length - 1].as_of)
  const lo = Math.max(0, Math.min(...points.map((p) => p.p10)) - 0.05)
  const hi = Math.min(1, Math.max(...points.map((p) => p.p90)) + 0.05)
  const X = (iso: string) => padX + ((t(iso) - x0) / Math.max(DAY, x1 - x0)) * (W - 2 * padX)
  const Y = (v: number) => padY + (1 - (v - lo) / (hi - lo)) * (H - 2 * padY)
  const area = points.map((p) => `${X(p.as_of)},${Y(p.p90)}`).join(" ") + " " +
    [...points].reverse().map((p) => `${X(p.as_of)},${Y(p.p10)}`).join(" ")
  const first = points[0], last = points[points.length - 1]
  return (
    <svg viewBox={`0 0 ${W} ${H + 19}`} className="w-full" role="img"
      aria-label={`Forecast went from ${pct(first.score_month)} on ${shortDate(first.as_of)} to ${pct(last.score_month)} on ${shortDate(last.as_of)}`}>
      <polygon points={area} fill="#ecebe7" />
      <polyline points={points.map((p) => `${X(p.as_of)},${Y(p.score_month)}`).join(" ")} fill="none" stroke="#2b2b2b" strokeWidth="1.6" />
      {points.map((p) => <circle key={p.as_of} cx={X(p.as_of)} cy={Y(p.score_month)} r={p.final ? 3.6 : 2.4} fill="#2b2b2b" />)}
      <text x={X(first.as_of) - 6} y={Y(first.score_month) + 4} textAnchor="end" fontSize="15" fill="#3d3d3d">{pct(first.score_month)}</text>
      <text x={X(last.as_of) + 6} y={Y(last.score_month) + 4} fontSize="15" fontWeight="600" fill="#1a1a1a">{pct(last.score_month)}</text>
      <text x={X(first.as_of)} y={H + 16} textAnchor="start" fontSize="15" fill="#3d3d3d">{shortDate(first.as_of)}</text>
      <text x={X(last.as_of)} y={H + 16} textAnchor="end" fontSize="15" fill="#3d3d3d">{last.final ? "built" : shortDate(last.as_of)}</text>
    </svg>
  )
}

export type TimelineRow = { due_date?: string | null; last_plan_date?: string | null; ready_p50?: string | null
  ready_p80?: string | null; act_p50?: string | null; act_p80?: string | null }

/** Shared date scale for the order timelines on one page. */
export function timelineDomain(rows: TimelineRow[], monthStart: string): [number, number] {
  const ds = rows.flatMap((r) => [r.due_date, r.last_plan_date, r.ready_p50, r.ready_p80, r.act_p50, r.act_p80]).filter(Boolean) as string[]
  const lo = t(monthStart) - 7 * DAY        // older due dates sit on the left edge, so the month stays readable
  const hi = Math.min(Math.max(...ds.map(t), t(monthStart) + 31 * DAY), t(monthStart) + 75 * DAY)   // later dates run off the right edge
  return [lo, hi]
}

/** One order: customer due date (black tick), last planned build (grey tick), and when it can be
 *  ready to build: likely -> safe (bar). Hollow bar = only if its POs are raised/approved today. */
export function OrderTimeline({ r, domain }: { r: TimelineRow; domain: [number, number] }) {
  const [lo, hi] = domain, W = 260, H = 26
  const X = (iso: string) => Math.max(2, Math.min(W - 2, ((t(iso) - lo) / (hi - lo)) * W))
  const asIs = !!r.ready_p50
  const a = r.ready_p50 ?? r.act_p50, z = r.ready_p80 ?? r.act_p80
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="block" aria-hidden="true">
      <line x1="0" x2={W} y1={H / 2} y2={H / 2} stroke="#e4e3df" />
      {a && (
        <rect x={X(a)} y={H / 2 - 4} width={Math.max(3, (z ? X(z) : W) - X(a))} height="8" rx="2"
          fill={asIs ? "#2b2b2b" : "none"} stroke="#2b2b2b" strokeWidth="1.2" strokeDasharray={z ? undefined : "3 2"} />
      )}
      {!a && <text x={W - 2} y={H / 2 + 4} textAnchor="end" fontSize="14" fill="#3d3d3d">later →</text>}
      {r.last_plan_date && <line x1={X(r.last_plan_date)} x2={X(r.last_plan_date)} y1="4" y2={H - 4} stroke="#8a8a8a" strokeWidth="2" />}
      {r.due_date && <line x1={X(r.due_date)} x2={X(r.due_date)} y1="1" y2={H - 1} stroke="#1a1a1a" strokeWidth="2" />}
    </svg>
  )
}

/** Month marks above the timeline column, on the same scale. */
export function TimelineAxis({ domain }: { domain: [number, number] }) {
  const [lo, hi] = domain, W = 260
  const marks: number[] = []
  const d = new Date(lo); d.setDate(1); d.setMonth(d.getMonth() + (d.getTime() < lo ? 1 : 0))
  for (let m = new Date(d); m.getTime() <= hi; m.setMonth(m.getMonth() + 1)) if (m.getTime() >= lo) marks.push(m.getTime())
  return (
    <svg viewBox={`0 0 ${W} 20`} width={W} height={20} className="block" aria-hidden="true">
      {marks.map((m) => {
        const x = ((m - lo) / (hi - lo)) * W
        return <g key={m}><line x1={x} x2={x} y1="14" y2="20" stroke="#8a8a8a" />
          <text x={x + 3} y="13" fontSize="14" fill="#3d3d3d">1 {new Date(m).toLocaleString("en-GB", { month: "short" })}</text></g>
      })}
    </svg>
  )
}

/** Days the likely ready date falls after the customer's due date (null if no date or not late). */
export function daysLate(r: TimelineRow): number | null {
  const a = r.ready_p50 ?? r.act_p50
  if (!a || !r.due_date) return null
  const d = Math.round((t(a) - t(r.due_date)) / DAY)
  return d > 0 ? d : null
}
