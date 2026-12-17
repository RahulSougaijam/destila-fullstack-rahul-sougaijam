import { describe, expect, it } from "vitest"
import { daysLate, timelineDomain } from "@/components/Charts"

describe("order timeline", () => {
  it("counts days late from the likely date, or from 'if approved today' when that is all there is", () => {
    expect(daysLate({ due_date: "2026-12-21", ready_p50: "2026-12-31" })).toBe(10)
    expect(daysLate({ due_date: "2026-12-21", act_p50: "2027-02-11" })).toBe(52)
    expect(daysLate({ due_date: "2026-12-21", ready_p50: "2026-12-20" })).toBeNull()
    expect(daysLate({ due_date: "2026-12-21" })).toBeNull()
  })
  it("starts a week before the month and never runs past 75 days, however old or late the dates", () => {
    const [lo, hi] = timelineDomain([{ due_date: "2026-08-29", act_p80: "2027-06-01" }], "2026-12-01")
    expect(lo).toBe(new Date("2026-12-01T00:00:00").getTime() - 7 * 86400000)   // local dates, like the page
    expect((hi - new Date("2026-12-01T00:00:00").getTime()) / 86400000).toBe(75)
  })
})
