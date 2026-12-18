import { useEffect, useState, type ReactNode } from "react"
import { useSearchParams } from "react-router-dom"
import { BAND_CLASS, BAND_TEXT, type Band } from "@/lib/format"
import type { ApiState } from "@/lib/api"

/** Tiny legend: shown next to anything coloured, so nobody has to guess. */
/** "›" at the end of a clickable row; turns down when the row is open. */
export function Chevron({ open = false }: { open?: boolean }) {
  return <span aria-hidden="true" className={`chev ${open ? "chev-open" : ""}`}>›</span>
}

export function Legend({ className = "", past = false }: { className?: string; past?: boolean }) {
  return (
    <div className={`flex flex-wrap gap-x-4 gap-y-1 text-[14px] text-muted ${className}`}>
      {(["risk", "warn", "ok"] as Band[]).map((b) => (
        <span key={b} className="inline-flex items-center gap-1.5">
          <span className={`inline-block h-3 w-3 rounded-sm ${BAND_CLASS[b].fill}`} />
          {past ? BAND_TEXT[b].replace("will get built", "was built") : BAND_TEXT[b]}
        </span>
      ))}
    </div>
  )
}

/** What every screen shows while the API is still working a result out (with seconds elapsed). */
export function Working({ message, detail }: { message?: string; detail?: string }) {
  const [t0] = useState(() => Date.now())
  const [, tick] = useState(0)
  useEffect(() => { const id = setInterval(() => tick((x) => x + 1), 1000); return () => clearInterval(id) }, [])
  const secs = Math.floor((Date.now() - t0) / 1000)
  return (
    <div className="flex items-center gap-3 rounded-xl border border-hair bg-card px-5 py-6" role="status">
      <span className="h-3 w-3 animate-pulse rounded-full bg-faint" />
      <div>
        <div className="text-[18px] font-medium">{message ?? "Working it out..."} {secs >= 2 && <span className="text-[15px] font-normal text-muted">{secs}s</span>}</div>
        {detail && <div className="text-[15px] text-muted">{detail}</div>}
      </div>
    </div>
  )
}

/** Turn API progress into one honest line: startup progress, or exactly which date is being worked out. */
export function progressText(p?: { state: string; detail: string; done: number | null; total: number | null }) {
  if (!p) return undefined
  if (p.state === "computing" || p.state === "ready") return p.detail
  return `${p.detail}${p.total ? ` · ${p.done} of ${p.total} ready` : ""}`
}

/** Renders loading / working / error states the same way on every screen. */
export function Gate<T>({ s, children }: { s: ApiState<T>; children: (d: T) => ReactNode }) {
  if (s.status === "ok") return <>{children(s.data)}</>
  if (s.status === "error")
    return <div className="rounded-xl border border-risk-soft bg-risk-soft px-5 py-4 text-[16px] text-risk">{s.message}</div>
  if (s.status === "working")
    return <Working message={s.message} detail={progressText(s.progress)} />
  return <Working message="Loading..." />
}

/** as_of and month live in the URL, so every link and screen share them. */
export function useScope() {
  const [sp, setSp] = useSearchParams()
  const month = sp.get("month") ?? "2026-12"
  const asOf = sp.get("as_of") ?? "2026-12-15"
  const set = (k: Record<string, string | null>) => {
    const n = new URLSearchParams(sp)
    for (const [key, v] of Object.entries(k)) v == null ? n.delete(key) : n.set(key, v)
    setSp(n)
  }
  return { month, asOf, set, qs: `month=${month}&as_of=${asOf}` }
}

export function SectionTitle({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-3 flex items-baseline justify-between gap-4">
      <h2 className="label">{children}</h2>
      {right}
    </div>
  )
}
