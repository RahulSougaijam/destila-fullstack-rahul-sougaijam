import { useEffect } from "react"
import { useLayoutEffect, useState } from "react"
import { Link, useLocation, useNavigate, useNavigationType } from "react-router-dom"

/* Page-to-page movement that feels like a normal website:
   - opening a new page starts at its top (React Router keeps the old scroll position otherwise);
   - Back returns to where you were on the previous page;
   - a detail page (an order) has a sticky bar: back to its list, and previous / next through that list. */

const positions = new Map<string, number>()      // scroll position per history entry
let current: { pathname: string; search: string; key: string } | null = null

export function ScrollManager() {
  const loc = useLocation()
  const type = useNavigationType()
  useEffect(() => {
    if ("scrollRestoration" in history) history.scrollRestoration = "manual"
    const save = () => { if (current) positions.set(current.key, window.scrollY) }
    window.addEventListener("scroll", save, { passive: true })
    return () => window.removeEventListener("scroll", save)
  }, [])
  useEffect(() => {
    const samePage = current?.pathname === loc.pathname
    current = { pathname: loc.pathname, search: loc.search, key: loc.key }
    if (type === "POP") {
      // going back: wait for the page's data to draw, then return to where it was
      const y = positions.get(loc.key) ?? 0
      let tries = 0
      const go = () => {
        if (document.documentElement.scrollHeight - window.innerHeight >= y || tries++ > 40) window.scrollTo(0, y)
        else setTimeout(go, 50)
      }
      go()
    } else if (typeof (loc.state as { restoreY?: number } | null)?.restoreY === "number") {
      // back to a list from its detail bar: return to where the list was scrolled
      const y = (loc.state as { restoreY: number }).restoreY
      let tries = 0
      const go = () => {
        if (document.documentElement.scrollHeight - window.innerHeight >= y || tries++ > 60) window.scrollTo(0, y)
        else setTimeout(go, 50)
      }
      go()
    } else if (!samePage) {
      window.scrollTo(0, 0)       // a new page starts at its top; filters on the same page keep their place
    }
  }, [loc.key, loc.pathname, loc.search, type])
  return null
}

/* ---------------------------------------------------------------- list memory
   A list page (the Orders list) remembers its address (filters included) and scroll position,
   so its detail pages can go back to exactly that view and step through it in the same order. */
export type ListMemory = { path: string; search: string; y: number }
const memKey = (list: string) => `planthru:list:${list}`
export function rememberList(list: string, path: string, search: string) {
  // only while the list itself is showing: once a detail page has replaced it, the browser's own scroll events must not overwrite it
  const save = () => {
    if (window.location.pathname === path && window.location.search === search)
      sessionStorage.setItem(memKey(list), JSON.stringify({ path, search, y: window.scrollY }))
  }
  save()
  return save
}
export function recallList(list: string): ListMemory | null {
  try { return JSON.parse(sessionStorage.getItem(memKey(list)) ?? "null") } catch { return null }
}
/** Keep the list's address and scroll remembered while it is on screen. */
export function useRememberList(list: string) {
  const loc = useLocation()
  useEffect(() => {
    const save = rememberList(list, loc.pathname, loc.search)
    window.addEventListener("scroll", save, { passive: true })
    return () => { save(); window.removeEventListener("scroll", save) }
  }, [list, loc.pathname, loc.search])
}

/** Height of the sticky site header, so a detail bar can stick just under it. */
function useHeaderHeight() {
  const [h, setH] = useState(0)
  useLayoutEffect(() => {
    const el = document.querySelector("header")
    if (!el) return
    const ro = new ResizeObserver(() => setH(el.getBoundingClientRect().height))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return h
}

/** Sticky bar on a detail page.
 *  Left: "← December orders" (back to the list, same filters and scroll) / SO-157.
 *  Right: "‹ SO-171   12 of 30   SO-160 ›" through the list's own order (a step is left out at either end). Esc goes back to the list. */
export function DetailBar({ backLabel, backTo, restoreY, current, ids, hrefFor, noun }: {
  backLabel: string; backTo: string; restoreY: number; current: string
  ids: string[] | null; hrefFor: (id: string) => string; noun: string
}) {
  const nav = useNavigate()
  const top = useHeaderHeight()
  const at = ids ? ids.indexOf(current) : -1
  const prev = at > 0 ? ids![at - 1] : null
  const next = at >= 0 && at < ids!.length - 1 ? ids![at + 1] : null
  const back = () => nav(backTo, { state: { restoreY } })
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (e.key === "Escape" && !["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)) back()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  })
  const pill = "rounded-md border border-hair bg-card px-3 py-1 font-medium transition-colors hover:border-ink hover:bg-neutral-soft"
  const step = (id: string | null, label: React.ReactNode, title: string) => id
    ? <Link to={hrefFor(id)} replace title={`${title} ${noun}`} data-burst className={pill}>{label}</Link>
    : null
  return (
    <nav aria-label="Order navigation" style={{ top }}
      className="sticky z-[9] -mx-6 flex flex-wrap items-center justify-between gap-x-6 gap-y-1 border-b border-hair bg-canvas/95 px-6 py-2.5 text-[16px] backdrop-blur">
      <div className="flex min-w-0 items-center gap-2">
        <button type="button" onClick={back} data-burst title="Back to the list (Esc)"
          className="rounded-md border border-hair bg-card px-3 py-1 font-semibold transition-colors hover:border-ink hover:bg-neutral-soft">← {backLabel}</button>
        <span className="text-muted">/ {current}</span>
      </div>
      {ids && at >= 0 && (
        <div className="flex items-center gap-3 tabular">
          {step(prev, <>‹ {prev}</>, "Previous")}
          <span className="text-muted">{at + 1} of {ids.length}</span>
          {step(next, <>{next} ›</>, "Next")}
        </div>
      )}
    </nav>
  )
}
