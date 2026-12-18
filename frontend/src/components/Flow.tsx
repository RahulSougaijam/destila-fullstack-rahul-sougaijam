import { useEffect, useMemo, useRef } from "react"
import type { FlowResp } from "@/lib/api"
import { band, pct } from "@/lib/format"
import { burstAt, registerAnchor, reducedMotion } from "./Dots"

// Suppliers -> late parts -> our plant -> customers, drawn as dotted paths (after destila.ai's flow).
// Path thickness = value held back on that path. Colours keep ONE meaning: rust/amber/green only ever
// show a score band (customer dots, with their % written next to them). Selection is shown in dark
// grey (darker, bigger, pulsing dots + bold name), never in a band colour, so it can't be misread. Dots part around the
// cursor; a gentle pulse runs along the selected path; hovering a node previews what it affects in faint dark dots.
// Reduced motion: drawn still. Click a supplier, the plant or a customer.

export type FlowSel = { kind: "supplier" | "customer" | "plant"; name: string }

const C = { risk: "#c2603a", warn: "#d29a2c", ok: "#5f9a62", grey: "#c9c8c4", ink: "#1a1a1a", muted: "#555555", sel: "#2b2b2b" }

type Node = { kind: FlowSel["kind"] | "part"; name: string; label: string; sub?: string; x: number; y: number; color: string }

export function Flow({ data, sel, onSelect, monthLabel }: {
  data: FlowResp; sel: FlowSel; onSelect: (s: FlowSel) => void; monthLabel: string
}) {
  const ref = useRef<HTMLCanvasElement>(null)
  const mouse = useRef({ x: -999, y: -999 })
  const hover = useRef<FlowSel | null>(null)   // node under the cursor: its paths get a faint dark preview
  const selRef = useRef(sel)
  selRef.current = sel
  const redrawRef = useRef<() => void>(() => {})
  useEffect(() => redrawRef.current(), [sel])   // still mode only redraws on change

  const rows = Math.max(data.suppliers.length, data.customers.length, 1)
  const height = Math.max(320, rows * 80 + 70)   // room for a two-line name plus its note

  const custMax = useMemo(() => Math.max(1, ...data.customers.map((c) => c.value_at_risk)), [data])
  const supMax = useMemo(() => Math.max(1, ...data.suppliers.map((s) => s.value)), [data])
  const spof = useMemo(() => new Map(data.single_points.map((x) => [x.supplier, x.orders])), [data])

  useEffect(() => {
    const cv = ref.current
    if (!cv) return
    const ctx = cv.getContext("2d")!
    const still = reducedMotion()          // reduced motion: no swell, no pulse, redraw only when something changes
    let W = 0, raf = 0
    const resize = () => {
      const r = cv.getBoundingClientRect(), d = window.devicePixelRatio || 1
      W = r.width
      cv.width = W * d; cv.height = height * d
      ctx.setTransform(d, 0, 0, d, 0, 0)
    }
    resize()
    const onResize = () => { resize(); redraw() }
    window.addEventListener("resize", onResize)

    const layout = (): Node[] => {
      const x = [24, W * 0.34, W * 0.6, W - 24]
      const ySup = (i: number) => 34 + i * ((height - 96) / Math.max(1, data.suppliers.length - 1 || 1))
      const yCus = (i: number) => 34 + i * ((height - 96) / Math.max(1, data.customers.length - 1 || 1))
      const n: Node[] = []
      data.suppliers.forEach((s, i) => {
        n.push({ kind: "supplier", name: s.name, label: s.name, x: x[0], y: ySup(i), color: C.ink })
        n.push({ kind: "part", name: s.name, label: s.main_part ?? `${s.parts} parts`, x: x[1], y: ySup(i), color: C.ink })
      })
      n.push({ kind: "plant", name: "plant", label: `${monthLabel} plan`, x: x[2], y: height / 2 - 8, color: C.ink })
      data.customers.forEach((c, i) => {
        const b = band(c.score_month)
        n.push({ kind: "customer", name: c.name, label: c.name, sub: `${pct(c.score_month)} will get built`, x: x[3], y: yCus(i), color: C[b] })
      })
      return n
    }

    const hot = (supplier: string | null, customer: string | null, s: FlowSel | null = selRef.current) => {
      if (!s) return false
      if (s.kind === "plant") return true
      if (s.kind === "supplier") {
        if (customer == null) return supplier === s.name
        return (data.suppliers.find((x) => x.name === s.name)?.customers[customer] ?? 0) > 0
      }
      if (customer != null) return customer === s.name
      return (data.suppliers.find((x) => x.name === supplier)?.customers[s.name] ?? 0) > 0
    }

    // Lens: dots under the cursor are pushed out to a ring (bigger at the rim), like destila.ai's flow.
    const LENS = 25
    const lens = (x: number, y: number): [number, number, number] => {
      if (still) return [x, y, 1]
      const dx = x - mouse.current.x, dy = y - mouse.current.y, d = Math.hypot(dx, dy)
      if (d >= LENS * 1.5) return [x, y, 1]
      if (d >= LENS) return [x, y, 1 + 0.35 * (1.5 - d / LENS) / 0.5]
      const push = (LENS - d) * 0.7
      return [x + (dx / (d || 1)) * push, y + (dy / (d || 1)) * push, 1 + 0.6 * (d / LENS)]
    }

    const path = (a: Node, b: Node, w: number, on: boolean, ph: number, pre = false) => {
      const steps = Math.max(10, Math.floor(Math.hypot(b.x - a.x, b.y - a.y) / 7))
      for (let k = 0; k <= steps; k++) {
        const t = k / steps, u = 1 - t, cx = (a.x + b.x) / 2
        const px = u * u * u * a.x + 3 * u * u * t * cx + 3 * u * t * t * cx + t * t * t * b.x
        const py = u * u * u * a.y + 3 * u * u * t * a.y + 3 * u * t * t * b.y + t * t * t * b.y
        for (let r = 0; r < w; r++) {
          const [lx, ly, g] = lens(px, py + (r - (w - 1) / 2) * 4.2)
          let s = (on ? 2 : 1.4) * g
          if (on && !still) s *= 1 + 0.3 * Math.max(0, Math.sin(t * 14 - ph))
          ctx.globalAlpha = on ? 0.9 : pre ? 0.45 : 0.6
          ctx.fillStyle = on || pre ? C.sel : C.grey
          ctx.beginPath(); ctx.arc(lx, ly, s, 0, 7); ctx.fill()
        }
      }
      ctx.globalAlpha = 1
    }

    const cluster = (n: Node, size: number, on: boolean, color: string) => {
      // one solid dot per node (was a 13-dot diamond); same size/colour/hover inputs, still bends with the lens
      const [lx, ly, g] = lens(n.x, n.y)
      ctx.fillStyle = on ? C.sel : color
      ctx.beginPath(); ctx.arc(lx, ly, size * 3 * g, 0, 7); ctx.fill()
    }

    const text = (t: string, x: number, y: number, align: CanvasTextAlign, color: string, weight = 400, size = 14) => {
      ctx.font = `${weight} ${size}px Inter, "Segoe UI", sans-serif`
      ctx.textAlign = align
      // light halo so labels stay readable where they cross the dotted paths (projector-safe)
      ctx.lineJoin = "round"; ctx.lineWidth = 5; ctx.strokeStyle = "rgba(255,255,255,0.92)"; ctx.strokeText(t, x, y)
      ctx.fillStyle = color; ctx.fillText(t, x, y)
    }
    // Long names break onto a second line at a word boundary instead of running into the paths.
    // Returns how far down the next line (e.g. the "% will get built" note) should move.
    const LABEL_MAX = 150, LINE = 17
    const label = (t: string, x: number, y: number, align: CanvasTextAlign, color: string, weight = 400, size = 14) => {
      ctx.font = `${weight} ${size}px Inter, "Segoe UI", sans-serif`
      const out: string[] = []
      for (const word of t.split(" ")) {
        const cur = out[out.length - 1]
        if (cur !== undefined && ctx.measureText(`${cur} ${word}`).width <= LABEL_MAX) out[out.length - 1] = `${cur} ${word}`
        else out.push(word)
      }
      out.forEach((ln, i) => text(ln, x, y + i * LINE, align, color, weight, size))
      return (out.length - 1) * LINE
    }

    // 1-5 rows of dots, by the square root of value held back, so Rs 8 cr and Rs 1 cr no longer look alike
    const width = (v: number, max: number) => Math.max(1, Math.min(3, Math.round(1 + 2 * Math.sqrt(Math.max(0, v) / max))))

    const draw = (ts: number) => {
      ctx.clearRect(0, 0, W, height)
      const ph = ts / 120
      const N = layout()
      const plant = N.find((n) => n.kind === "plant")!
      data.suppliers.forEach((s) => {
        const a = N.find((n) => n.kind === "supplier" && n.name === s.name)!
        const p = N.find((n) => n.kind === "part" && n.name === s.name)!
        const on = hot(s.name, null)
        const pre = !on && hot(s.name, null, hover.current)
        const w = width(s.value, supMax)
        path(a, p, w, on, ph, pre); path(p, plant, w, on, ph, pre)
      })
      data.customers.forEach((c) => {
        const b = N.find((n) => n.kind === "customer" && n.name === c.name)!
        const on = hot(null, c.name)
        path(plant, b, width(c.value_at_risk, custMax), on, ph, !on && hot(null, c.name, hover.current))
      })
      const s = selRef.current
      N.forEach((n) => {
        const on = n.kind === "plant" ? s.kind === "plant"
          : n.kind === "customer" ? hot(null, n.name) && s.kind !== "plant"
          : hot(n.name, null) && s.kind !== "plant"
        if (n.kind === "supplier") {
          cluster(n, on ? 2.3 : 1.9, false, C.ink)
          const dy = label(n.label, n.x - 6, n.y + 24, "left", C.ink, on ? 700 : 400)
          const sp = spof.get(n.name)
          if (sp) text(`Holds up ${sp} of ${data.orders_in_plan} orders`, n.x - 6, n.y + 41 + dy, "left", C.ink, 600, 13)
        }
        if (n.kind === "part") { cluster(n, on ? 1.9 : 1.5, false, C.muted); label(n.label, n.x, n.y + 22, "center", on ? C.ink : C.muted, on ? 600 : 400) }
        if (n.kind === "plant") { cluster(n, on ? 3.2 : 2.8, false, C.ink); text(n.label, n.x, n.y + 30, "center", C.ink, 600) }
        if (n.kind === "customer") {
          cluster(n, on ? 2.4 : 1.9, false, n.color)
          const dy = label(n.label, n.x + 6, n.y + 24, "right", C.ink, on ? 700 : 400)
          text(n.sub ?? "", n.x + 6, n.y + 41 + dy, "right", C.muted, 400, 13)
        }
      })
      raf = still ? 0 : requestAnimationFrame(draw)
    }
    const redraw = () => { if (!raf) raf = requestAnimationFrame(draw) }
    redrawRef.current = redraw
    raf = requestAnimationFrame(draw)
    // let lists outside the canvas point at a node (faint dotted line on hover)
    const unreg = [...data.suppliers.map((x) => ["supplier", x.name]), ...data.customers.map((x) => ["customer", x.name])].map(([k, name]) =>
      registerAnchor(`flow:${k}:${name}`, () => {
        const n = layout().find((m) => m.kind === k && m.name === name)
        if (!n) return null
        const r = cv.getBoundingClientRect()
        return new DOMRect(r.left + n.x - 14, r.top + n.y - 14, 28, 28)
      }))

    const pick = (e: MouseEvent) => {
      const r = cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top
      let best: Node | null = null, bd = 34
      for (const n of layout()) { const d = Math.hypot(n.x - x, n.y - y); if (d < bd) { bd = d; best = n } }
      return best
    }
    const move = (e: MouseEvent) => {
      const r = cv.getBoundingClientRect()
      mouse.current = { x: e.clientX - r.left, y: e.clientY - r.top }
      const n = pick(e)
      cv.style.cursor = n ? "pointer" : "default"
      const h = n && n.kind !== "plant" ? { kind: n.kind === "part" ? "supplier" as const : (n.kind as FlowSel["kind"]), name: n.name } : null
      if (h?.name !== hover.current?.name || h?.kind !== hover.current?.kind) { hover.current = h; redraw() }
    }
    const leave = () => { mouse.current = { x: -999, y: -999 }; hover.current = null; redraw() }
    const click = (e: MouseEvent) => {
      const n = pick(e)
      if (!n) return
      burstAt(e.clientX, e.clientY)
      onSelect({ kind: n.kind === "part" ? "supplier" : (n.kind as FlowSel["kind"]), name: n.name })
    }
    cv.addEventListener("mousemove", move); cv.addEventListener("mouseleave", leave); cv.addEventListener("click", click)
    return () => {
      cancelAnimationFrame(raf); window.removeEventListener("resize", onResize); unreg.forEach((u) => u())
      cv.removeEventListener("mousemove", move); cv.removeEventListener("mouseleave", leave); cv.removeEventListener("click", click)
    }
  }, [data, height, custMax, supMax, onSelect, monthLabel, spof])

  return (
    <div>
      <div className="mb-1 grid grid-cols-4 label">
        <span>Suppliers</span><span className="text-center">Late parts</span>
        <span className="text-center">Our plant</span><span className="text-right">Customers</span>
      </div>
      <canvas ref={ref} style={{ width: "100%", height }} aria-label="Flow from suppliers through late parts to our plant and customers. Use the lists below for the same information." />
    </div>
  )
}
