import { describe, expect, it } from "vitest"
import { buildSummary, when } from "./summary"
import type { ChaseItem, ScoreResp } from "./api"

const s = {
  as_of: "2026-12-15", month: "2026-12", backtest_note: null,
  causes: [{ cause: "supplier", label: "Waiting on supplier", value: 80_300_000 }, { cause: "no_po", label: "No PO raised", value: 33_400_000 }],
  headline: { month: "2026-12", final: false, score_month: 0.377, score_month_p10: 0.32, score_month_p90: 0.43,
    exp_value_month: 88_500_000, planned_value: 234_900_000 },
} as unknown as ScoreResp
const item = (o: Partial<ChaseItem>) => ({ kind: "awaiting_approval", owner: "Manish Gupta", decide_by: "2026-11-03",
  need_date: "2026-12-16", action: "Approve PO-4785 (1,365 BLDC motor 1350 m3/h; supplier Pearl River Motor Works)", ...o }) as ChaseItem

describe("copy summary", () => {
  it("is exactly 3 lines with the same numbers as the screen", () => {
    const t = buildSummary(s, [item({}), item({ action: "Chase X for 10 Y on PO-1", kind: "with_supplier", owner: "Rohan Mehta" })], "2026-12-15")
    const lines = t.split("\n")
    expect(lines).toHaveLength(3)
    expect(lines[0]).toBe("December plan: 38% will get built (likely 32%–43%), ₹8.85 cr of ₹23.49 cr.")
    expect(lines[1]).toBe("Biggest hold-up: waiting on supplier, ₹8.03 cr.")
    expect(lines[2]).toBe("Do first: 1) Approve PO-4785 (Manish Gupta, overdue since 3 Nov) 2) Chase X for 10 Y on PO-1 (Rohan Mehta, needed by 16 Dec)")
  })
  it("deadlines read as by / overdue / needed by", () => {
    expect(when({ kind: "no_po", decide_by: "2026-12-24", need_date: "2027-01-20" }, "2026-12-15")).toBe("by 24 Dec")
    expect(when({ kind: "no_po", decide_by: "2026-11-06", need_date: "2027-01-20" }, "2026-12-15")).toBe("overdue since 6 Nov")
  })
})
