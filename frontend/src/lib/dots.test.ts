import { afterEach, describe, expect, it, vi } from "vitest"
import { burstAt, CLUSTER, reducedMotion } from "@/components/Dots"

describe("dot touches", () => {
  afterEach(() => vi.unstubAllGlobals())

  it("follows the browser's reduced-motion setting", () => {
    vi.stubGlobal("window", { matchMedia: (q: string) => ({ matches: q.includes("reduce") }) })
    expect(reducedMotion()).toBe(true)
    vi.stubGlobal("window", { matchMedia: () => ({ matches: false }) })
    expect(reducedMotion()).toBe(false)
  })

  it("does nothing when reduced motion is on", () => {
    vi.stubGlobal("window", { matchMedia: () => ({ matches: true }) })
    expect(() => burstAt(10, 10)).not.toThrow()
  })

  it("burst cluster keeps the flow's 13-dot shape", () => {
    expect(CLUSTER).toHaveLength(13)
  })
})
