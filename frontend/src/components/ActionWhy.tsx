import { useState } from "react"
import { Link } from "react-router-dom"
import { Badge } from "@/components/ui/badge"
import { useScope } from "@/components/common"
import type { ChaseItem } from "@/lib/api"

/** What every action list has; the chase list adds the rest (order page actions carry less). */
export type ActionLike = Pick<ChaseItem, "key" | "kind" | "action" | "owner" | "why" | "deadline" | "decide_by" | "gain_pts" | "holds_back"> & Partial<ChaseItem>
import { MONTH_NAME, money, pct, shortDate } from "@/lib/format"

/* Every action is shown as four facts: what to do, who, decide by, points. The reasoning behind it
   (how long it has waited, how sure we are, what waiting costs, what the points assume, value held back)
   sits behind a small "Why" so a list reads at a glance on a projector. */

export const KIND_WORD: Record<string, string> = {
  with_supplier: "Chase supplier", awaiting_approval: "Approve PO", no_po: "Raise PO", in_qc: "Quality check", bom: "Approve BOM",
}

/** "Decide by" in one short phrase: the decide-by date, or when the part is needed if there is none. */
export function decideText(i: { decide_by: string | null; need_date?: string | null }, asOf: string): { text: string; late: boolean } {
  if (i.decide_by) return i.decide_by < asOf ? { text: `Overdue since ${shortDate(i.decide_by)}`, late: true } : { text: `Decide by ${shortDate(i.decide_by)}`, late: false }
  if (i.need_date) return { text: `Needed by ${shortDate(i.need_date)}`, late: i.need_date < asOf }
  return { text: "", late: false }
}

/** Action text, then "owner · decide by · Why"; the Why opens the reasoning underneath. */
export function ActionSummary({ i, nOrders, size = 16 }: { i: ActionLike; nOrders?: number; size?: number }) {
  const { asOf } = useScope()
  const [open, setOpen] = useState(false)
  const d = decideText(i, asOf)
  return (
    <div>
      <div style={{ fontSize: size }}>{i.action}</div>
      <div className="flex flex-wrap items-baseline gap-x-2 text-[15px]">
        <b className="font-semibold">{i.owner}</b>
        {d.text && <><span className="text-muted">·</span><span className={d.late ? "font-semibold text-risk" : ""}>{d.text}</span></>}
        <span className="text-muted">·</span>
        <WhyButton open={open} onClick={() => setOpen(!open)} />
      </div>
      {open && <ActionWhy i={i} nOrders={nOrders} />}
    </div>
  )
}

/** Points in plain words: "+0.8 pts", "small gain" (under 0.05), or why there is no number (never a bare "–"). */
export function pointsText(i: Pick<ActionLike, "gain_pts" | "kind">): string {
  if (i.gain_pts == null) return i.kind === "bom" ? "no points alone" : "not worked out"
  if (i.gain_pts < 0.05) return "small gain"
  return `+${i.gain_pts.toFixed(1)} pts`
}

export function WhyButton({ open, onClick }: { open: boolean; onClick: () => void }) {
  return (
    <button type="button" aria-expanded={open} onClick={(e) => { e.preventDefault(); e.stopPropagation(); onClick() }}
      className="text-[14px] text-muted underline decoration-hair underline-offset-2 hover:text-ink">
      {open ? "Hide why" : "Why"}
    </button>
  )
}

/** The reasoning behind one action. */
export function ActionWhy({ i, nOrders }: { i: ActionLike; nOrders?: number }) {
  const { qs } = useScope()
  const spof = i.supplier_orders != null && !!nOrders && i.supplier_orders >= 0.25 * nOrders
  return (
    <div className="mt-2 flex flex-col gap-0.5 rounded-md bg-neutral-soft px-3 py-2 text-[15px] text-muted">
      <div>{KIND_WORD[i.kind] ?? i.kind} · {i.why}{i.so_id && <> · <Link className="underline" to={`/orders/${i.so_id}?${qs}`}>{i.so_id}</Link></>}</div>
      {spof && <div><Badge className="bg-card text-ink">Supplier holds back more than ₹10,000 on {i.supplier_orders} of {nOrders} orders</Badge></div>}
      {i.deadline && <Deadline item={i} />}
      {i.confidence && <div>How sure: {i.confidence}{i.p_in_time != null && <> · chance it is in time now: {pct(i.p_in_time)}</>}</div>}
      <div>{i.gain_pts == null ? "Approving a BOM alone adds no parts, so no points are shown" : i.what_if ? `Points assume: ${i.what_if}` : "Points: the month's rise if only this is done"} · holds back {money("action", i.holds_back)}</div>
    </div>
  )
}

/** The deadline sentence and what a day of waiting costs. */
export function Deadline({ item }: { item: Pick<ChaseItem, "deadline" | "decide_by"> & { wait_cost?: number | null } }) {
  const { asOf, month } = useScope()
  const overdue = item.decide_by != null && item.decide_by < asOf
  return (
    <>
      <div className={`text-[15px] ${overdue ? "text-muted" : "font-medium"}`}>{item.deadline}</div>
      <WaitCost cost={item.wait_cost} month={MONTH_NAME[month] ?? month} />
    </>
  )
}

/** "What waiting costs": the month's expected value lost if this is done tomorrow instead of today. */
export function WaitCost({ cost, month }: { cost?: number | null; month: string }) {
  if (cost == null) return null
  if (cost < 5e4) return <div className="text-[14px] text-muted">Waiting a day costs little yet</div>
  return <div className="text-[15px] font-semibold">Each day it waits costs about {money("action", cost)} of {month}</div>
}

