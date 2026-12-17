import { describe, expect, it } from "vitest"
import { band, crore, lakh, pct, points } from "./format"

describe("money: crore for totals, lakh for single items", () => {
  it("formats crore with 2 decimals", () => {
    expect(crore(88_500_000)).toBe("₹8.85 cr")
    expect(crore(234_900_000)).toBe("₹23.49 cr")
  })
  it("formats lakh: 1 decimal under 10 L, whole numbers above", () => {
    expect(lakh(660_000)).toBe("₹6.6 L")
    expect(lakh(6_800_000)).toBe("₹68 L")
    expect(lakh(21_700_000)).toBe("₹217 L")
  })
  it("shows a dash for missing values instead of NaN", () => {
    expect(crore(undefined)).toBe("–")
    expect(lakh(Number.NaN)).toBe("–")
  })
})

describe("percent and changes", () => {
  it("rounds to whole percent everywhere", () => {
    expect(pct(0.3769)).toBe("38%")
    expect(pct(0.383)).toBe("38%")
  })
  it("states changes in points so a 0.6 drop is visible even when both round to 38%", () => {
    expect(points(0.377 - 0.383)).toBe("down 0.6 points")
    expect(points(0)).toBe("no change")
  })
})

describe("one colour meaning everywhere", () => {
  it("uses the same cut-offs: under 30% risk, 30-50% warn, 50%+ ok", () => {
    expect(band(0.29)).toBe("risk")
    expect(band(0.3)).toBe("warn")
    expect(band(0.4999)).toBe("warn")
    expect(band(0.5)).toBe("ok")
    expect(band(null)).toBe("risk")
  })
})

import { TOTAL_KINDS, money, pct1, shortDate } from "./format"

describe("money rule by kind: crore for totals, lakh for single items", () => {
  it("customers, suppliers, days, causes and the month are totals (crore)", () => {
    for (const k of ["month", "day", "customer", "cause", "supplier"] as const) expect(money(k, 18_100_000)).toBe("₹1.81 cr")
    expect(TOTAL_KINDS).toHaveLength(5)
  })
  it("orders, lines, POs, parts and chase items are single items (lakh)", () => {
    for (const k of ["order", "line", "po", "action", "part"] as const) expect(money(k, 18_100_000)).toBe("₹181 L")
  })
  it("one decimal where a change must show, e.g. 38.3% -> 37.7%", () => {
    expect(pct1(0.383)).toBe("38.3%")
    expect(pct1(0.377)).toBe("37.7%")
  })
  it("short dates", () => expect(shortDate("2026-12-19")).toBe("19 Dec"))
})
