import { useEffect, useRef } from "react"

/* Dot touches that share the flow view's style: grey at rest, dark grey (#2b2b2b) as the one accent.
   Rules: the background texture sits behind the cards (never over numbers, tables or the calendar); nothing
   animates on its own (every frame is
   caused by the cursor or a click and stops by itself); all of it is off when the browser asks for reduced motion. */

export const DOT = { ink: "#2b2b2b", grey: "#c9c8c4" }

export function reducedMotion(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
}

// The flow canvas registers where its nodes are, so lists outside it can point at them.
type Anchor = () => DOMRect | null
const anchors = new Map<string, Anchor>()
export function registerAnchor(key: string, fn: Anchor) {
  anchors.set(key, fn)
  return () => { if (anchors.get(key) === fn) anchors.delete(key) }
}

let burstHandler: ((x: number, y: number) => void) | null = null
/** A few dots that spring out, link up and fade (under half a second). Used as a click confirmation. */
export function burstAt(x: number, y: number) { if (!reducedMotion()) burstHandler?.(x, y) }

/** Diamond cluster used by the flow nodes and the logo. */
export const CLUSTER: [number, number][] = []
for (let i = -2; i <= 2; i++) for (let j = -2; j <= 2; j++) if (Math.abs(i) + Math.abs(j) <= 2) CLUSTER.push([i, j])

// ------------------------------------------------------------------ background field
/** A very faint dot texture behind the whole page (after destila.ai). Around the cursor the dots part into a
 *  small lens with a darker rim, and moving the cursor sends soft ripples out through the texture.
 *  Frames are drawn only while the cursor moves or a ripple is fading; reduced motion: plain still texture. */
export function DotField() {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const cv = ref.current!
    const ctx = cv.getContext("2d")!
    const GAP = 15, LENS = 58, RIPPLE_MS = 850
    let W = 0, H = 0, pts: Float32Array = new Float32Array(0), raf = 0
    const still = reducedMotion()
    const m = { x: -9999, y: -9999, tx: -9999, ty: -9999, k: 0, tk: 0 }   // lens centre + strength (eased)
    const ripples: { x: number; y: number; t0: number }[] = []
    let lastRipple = { x: -9999, y: -9999, t: 0 }

    const resize = () => {
      const d = window.devicePixelRatio || 1
      W = window.innerWidth; H = window.innerHeight
      cv.width = W * d; cv.height = H * d; ctx.setTransform(d, 0, 0, d, 0, 0)
      const cols = Math.ceil(W / GAP) + 1, rows = Math.ceil(H / GAP) + 1
      pts = new Float32Array(cols * rows * 2)
      let k = 0
      for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) { pts[k++] = c * GAP + 4; pts[k++] = r * GAP + 4 }
      draw(performance.now())
    }

    const draw = (now: number) => {
      ctx.clearRect(0, 0, W, H)
      for (let i = ripples.length - 1; i >= 0; i--) if (now - ripples[i].t0 > RIPPLE_MS) ripples.splice(i, 1)
      const live = ripples.map((r) => { const t = (now - r.t0) / RIPPLE_MS; return { x: r.x, y: r.y, rad: 14 + 170 * t, amp: 4.5 * (1 - t) * (1 - t) } })
      for (let i = 0; i < pts.length; i += 2) {
        let x = pts[i], y = pts[i + 1], a = 0.13, s = 1.5
        // lens: dots inside the circle are pushed out to its rim; the rim gets a little darker and bigger
        const dx = x - m.x, dy = y - m.y, d = Math.hypot(dx, dy)
        if (m.k > 0.01 && d < LENS * 1.6) {
          const u = d / LENS
          if (u < 1) {
            const push = (LENS - d) * 0.82 * m.k
            x += (dx / (d || 1)) * push; y += (dy / (d || 1)) * push
            a += 0.32 * m.k * u; s += 0.6 * m.k * u
          } else {
            const f = (1.6 - u) / 0.6        // soft halo just outside the rim
            a += 0.18 * m.k * f; s += 0.4 * m.k * f
          }
        }
        // ripples: a ring that travels outward and nudges dots as it passes
        for (const r of live) {
          const rx = x - r.x, ry = y - r.y, rd = Math.hypot(rx, ry), band = (rd - r.rad) / 16
          if (band > -2.5 && band < 2.5) {
            const g = Math.exp(-band * band) * r.amp
            x += (rx / (rd || 1)) * g; y += (ry / (rd || 1)) * g
            a += 0.05 * g; s += 0.08 * g
          }
        }
        ctx.globalAlpha = Math.min(0.6, a)
        ctx.fillStyle = DOT.ink
        ctx.fillRect(x - s / 2, y - s / 2, s, s)
      }
      ctx.globalAlpha = 1
    }

    const frame = (now: number) => {
      m.x += (m.tx - m.x) * 0.22; m.y += (m.ty - m.y) * 0.22; m.k += (m.tk - m.k) * 0.12
      draw(now)
      const settling = Math.abs(m.tx - m.x) > 0.3 || Math.abs(m.ty - m.y) > 0.3 || Math.abs(m.tk - m.k) > 0.01
      raf = settling || ripples.length ? requestAnimationFrame(frame) : 0   // idle once still
    }
    const kick = () => { if (!raf) raf = requestAnimationFrame(frame) }

    resize()
    window.addEventListener("resize", resize)
    if (still) return () => window.removeEventListener("resize", resize)

    const move = (e: PointerEvent) => {
      if (m.k < 0.02) { m.x = e.clientX; m.y = e.clientY }   // lens appears where the cursor enters, no slide-in
      m.tx = e.clientX; m.ty = e.clientY; m.tk = 1
      const now = performance.now()
      if (Math.hypot(e.clientX - lastRipple.x, e.clientY - lastRipple.y) > 70 && now - lastRipple.t > 110) {
        ripples.push({ x: e.clientX, y: e.clientY, t0: now }); if (ripples.length > 6) ripples.shift()
        lastRipple = { x: e.clientX, y: e.clientY, t: now }
      }
      kick()
    }
    const out = (e: PointerEvent) => { if (!e.relatedTarget) { m.tk = 0; kick() } }   // cursor left the window
    window.addEventListener("pointermove", move)
    document.addEventListener("pointerout", out)
    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener("resize", resize); window.removeEventListener("pointermove", move)
      document.removeEventListener("pointerout", out)
    }
  }, [])
  return <canvas ref={ref} aria-hidden="true" className="pointer-events-none fixed inset-0" style={{ width: "100vw", height: "100vh", zIndex: -1 }} />
}

// ------------------------------------------------------------------ overlay: bursts + hover links
type Burst = { x: number; y: number; t0: number; a: number }
type Link = { from: DOMRect; to: DOMRect[]; t0: number }

/** One transparent layer over the page. Bursts on [data-burst] clicks; faint dotted lines from a hovered
 *  [data-dot-from="key|key"] to every visible [data-dot-to] holding one of those keys (or a registered flow node). */
export function DotLayer() {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    if (reducedMotion()) return
    const cv = ref.current!
    const ctx = cv.getContext("2d")!
    let W = 0, H = 0, raf = 0
    const bursts: Burst[] = []
    let link: Link | null = null
    let hoverEl: Element | null = null
    const resize = () => {
      const d = window.devicePixelRatio || 1
      W = window.innerWidth; H = window.innerHeight
      cv.width = W * d; cv.height = H * d; ctx.setTransform(d, 0, 0, d, 0, 0)
      clearLink()
    }

    const BURST_MS = 420, LINK_IN_MS = 160
    const dotsAlong = (x0: number, y0: number, x1: number, y1: number, cx0: number, cy0: number, cx1: number, cy1: number, r: number) => {
      const steps = Math.max(6, Math.floor(Math.hypot(x1 - x0, y1 - y0) / 7))
      for (let k = 0; k <= steps; k++) {
        const t = k / steps, u = 1 - t
        const px = u * u * u * x0 + 3 * u * u * t * cx0 + 3 * u * t * t * cx1 + t * t * t * x1
        const py = u * u * u * y0 + 3 * u * u * t * cy0 + 3 * u * t * t * cy1 + t * t * t * y1
        ctx.beginPath(); ctx.arc(px, py, r, 0, 7); ctx.fill()
      }
    }

    const drawLink = (l: Link, alpha: number) => {
      ctx.fillStyle = DOT.ink
      const f = l.from
      for (const t of l.to) {
        ctx.globalAlpha = 0.32 * alpha
        const stacked = Math.abs(f.left - t.left) < 40 && Math.abs(f.width - t.width) < 80
        if (stacked) {
          // rows in the same list: arc out through the left margin so nothing is drawn over the content
          const x = Math.min(f.left, t.left) - 6, y0 = f.top + f.height / 2, y1 = t.top + t.height / 2
          const bulge = Math.min(46, 14 + Math.abs(y1 - y0) / 12)
          dotsAlong(x, y0, x, y1, x - bulge, y0, x - bulge, y1, 1.3)
          ctx.globalAlpha = 0.6 * alpha
          ctx.beginPath(); ctx.arc(x, y1, 2.2, 0, 7); ctx.fill()
        } else {
          // from the item's top edge to the node it affects
          const x0 = f.left + Math.min(f.width / 2, 80), y0 = f.top
          const x1 = t.left + t.width / 2, y1 = t.bottom + 2
          const my = (y0 + y1) / 2
          dotsAlong(x0, y0, x1, y1, x0, my, x1, my, 1.3)
          ctx.globalAlpha = 0.6 * alpha
          ctx.beginPath(); ctx.arc(x1, y1, 2.4, 0, 7); ctx.fill()
        }
      }
      ctx.globalAlpha = 1
    }

    const frame = (now: number) => {
      ctx.clearRect(0, 0, W, H)
      for (let i = bursts.length - 1; i >= 0; i--) {
        const b = bursts[i], t = (now - b.t0) / BURST_MS
        if (t >= 1) { bursts.splice(i, 1); continue }
        const e = 1 - (1 - t) * (1 - t) * (1 - t), r = 6 + 12 * e, alpha = 1 - t
        const pts = Array.from({ length: 6 }, (_, k) => {
          const ang = b.a + (k / 6) * Math.PI * 2
          return [b.x + Math.cos(ang) * r, b.y + Math.sin(ang) * r] as const
        })
        ctx.fillStyle = DOT.ink
        ctx.globalAlpha = 0.35 * alpha * Math.min(1, t * 3)            // the link-up appears a beat after the spring
        pts.forEach(([x, y], k) => {
          const [nx, ny] = pts[(k + 1) % 6]
          for (let s = 1; s < 4; s++) { ctx.beginPath(); ctx.arc(x + ((nx - x) * s) / 4, y + ((ny - y) * s) / 4, 0.9, 0, 7); ctx.fill() }
        })
        ctx.globalAlpha = 0.85 * alpha
        pts.forEach(([x, y]) => { ctx.beginPath(); ctx.arc(x, y, 1.9, 0, 7); ctx.fill() })
        ctx.globalAlpha = 1
      }
      let more = bursts.length > 0
      if (link) {
        const a = Math.min(1, (now - link.t0) / LINK_IN_MS)
        drawLink(link, a)
        if (a < 1) more = true
      }
      raf = more ? requestAnimationFrame(frame) : 0          // idle when nothing is fading
    }
    const kick = () => { if (!raf) raf = requestAnimationFrame(frame) }
    burstHandler = (x, y) => { bursts.push({ x, y, t0: performance.now(), a: Math.random() * Math.PI }); kick() }

    const clearLink = () => { link = null; hoverEl = null; kick() }
    // visible and not hidden under the sticky header
    const inView = (r: DOMRect) => {
      const top = document.querySelector("header")?.getBoundingClientRect().bottom ?? 0
      return r.width > 0 && r.top >= top && r.bottom <= window.innerHeight
    }
    const showLink = (el: Element) => {
      const keys = (el.getAttribute("data-dot-from") ?? "").split("|").filter(Boolean)   // names contain spaces, so "|" separates keys
      const to: DOMRect[] = []
      for (const k of keys) {
        document.querySelectorAll("[data-dot-to]").forEach((t) => {
          if (!(t.getAttribute("data-dot-to") ?? "").split("|").includes(k)) return
          if (t === el || el.contains(t) || t.contains(el)) return
          const r = t.getBoundingClientRect()
          if (inView(r)) to.push(r)
        })
        const a = anchors.get(k)?.()
        if (a && inView(a)) to.push(a)
      }
      link = to.length ? { from: el.getBoundingClientRect(), to: to.slice(0, 6), t0: performance.now() } : null
      kick()
    }

    let last = 0
    const click = (e: MouseEvent) => {
      const el = (e.target as Element | null)?.closest?.("[data-burst]")
      if (!el) return
      if (performance.now() - last < 120) return      // a label click also clicks its checkbox: one burst, not two
      last = performance.now()
      let x = e.clientX, y = e.clientY
      if (!x && !y) { const r = el.getBoundingClientRect(); x = r.left + r.width / 2; y = r.top + r.height / 2 }  // keyboard
      burstAt(x, y)
    }
    const over = (e: PointerEvent) => {
      const el = (e.target as Element | null)?.closest?.("[data-dot-from]") ?? null
      if (el === hoverEl) return
      hoverEl = el
      if (el) showLink(el); else { link = null; kick() }
    }
    resize()
    window.addEventListener("resize", resize)
    window.addEventListener("scroll", clearLink, true)
    document.addEventListener("click", click, true)
    document.addEventListener("pointerover", over)
    return () => {
      cancelAnimationFrame(raf); burstHandler = null
      window.removeEventListener("resize", resize); window.removeEventListener("scroll", clearLink, true)
      document.removeEventListener("click", click, true); document.removeEventListener("pointerover", over)
    }
  }, [])
  return <canvas ref={ref} aria-hidden="true" className="pointer-events-none fixed inset-0 z-50" style={{ width: "100vw", height: "100vh" }} />
}
