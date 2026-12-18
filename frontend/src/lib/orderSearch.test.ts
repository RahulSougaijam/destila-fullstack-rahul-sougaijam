import { describe, expect, it } from "vitest"
import { matchesOrder } from "./orderSearch"

const o = { key: "SO-168", customer: "Kitchenworks Distributors" }
const products = ["Chimney 90cm AC Black", "CH-90-AB"]

describe("matchesOrder", () => {
  it("matches order number, customer or product, ignoring case", () => {
    expect(matchesOrder(o, "168")).toBe(true)
    expect(matchesOrder(o, "so-168")).toBe(true)
    expect(matchesOrder(o, "KITCHEN")).toBe(true)
    expect(matchesOrder(o, "chimney", products)).toBe(true)
    expect(matchesOrder(o, "ch-90-ab", products)).toBe(true)
  })
  it("needs every word to match, and an empty search matches all", () => {
    expect(matchesOrder(o, "kitchen 90cm", products)).toBe(true)
    expect(matchesOrder(o, "kitchen aster", products)).toBe(false)
    expect(matchesOrder(o, "   ")).toBe(true)
  })
  it("does not match products it was not given", () => {
    expect(matchesOrder(o, "chimney")).toBe(false)
  })
})
