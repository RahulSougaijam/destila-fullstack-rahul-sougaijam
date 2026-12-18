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
export function DetailBar({ backLabel, backTo, restoreY, current, ids, hrefFor, noun, jump, listName }: {
  backLabel: string; backTo: string; restoreY: number; current: string
  ids: string[] | null; hrefFor: (id: string) => string; noun: string
  /** what the jump box can open: every item, with words to match and a short description */
  jump?: JumpOption[]
  /** what the position counts in, e.g. "December list" → "Order 2 of 30 in the December list" */
  listName?: string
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
        <div className="flex flex-wrap items-center gap-3 tabular">
          {jump && <FindBox options={jump} noun={noun} onPick={(id) => nav(hrefFor(id), { replace: true })} />}
          {step(prev, <>‹ {prev}</>, "Previous")}
          <PositionBox at={at} total={ids.length} noun={noun} listName={listName} onGo={(i) => nav(hrefFor(ids[i]), { replace: true })} />
          {step(next, <>{next} ›</>, "Next")}
        </div>
      )}
    </nav>
  )
}

export type JumpOption = { id: string; label: string; sub?: string; words: string }

const boxLook = "rounded-md border border-[#bdbcb8] bg-white text-[16px] shadow-[inset_0_1px_2px_rgba(0,0,0,0.06)] hover:border-ink focus:outline-none focus:ring-2 focus:ring-ink"

/** "[ 2 ] of 9": type a position in the current list and press Enter to open it; out-of-range numbers are ignored. */
function PositionBox({ at, total, noun, listName, onGo }: { at: number; total: number; noun: string; listName?: string; onGo: (index: number) => void }) {
  const [text, setText] = useState(String(at + 1))
  useEffect(() => setText(String(at + 1)), [at])
  const reset = () => setText(String(at + 1))
  return (
    <span className="flex items-center gap-1.5 text-muted">
      {noun[0].toUpperCase() + noun.slice(1)}
      <input type="text" inputMode="numeric" value={text} aria-label={`Position in the list (1 to ${total}): type a number and press Enter`}
        title={`Go to ${noun} number… (1 to ${total})`}
        onFocus={(e) => e.target.select()} onBlur={reset}
        onChange={(e) => setText(e.target.value.replace(/[^0-9]/g, ""))}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            const n = Number(text)
            if (n >= 1 && n <= total && n !== at + 1) onGo(n - 1)
            else reset()
            ;(e.target as HTMLInputElement).blur()
          } else if (e.key === "Escape") { e.stopPropagation(); reset(); (e.target as HTMLInputElement).blur() }
        }}
        className={`${boxLook} w-[3.2em] cursor-text px-1 py-1 text-center text-ink tabular`} />
      of {total}{listName ? ` in the ${listName}` : ""}
    </span>
  )
}

/** "find order…": search by order number or customer, matches listed as you type; click one or use arrows + Enter. */
function FindBox({ options, noun, onPick }: { options: JumpOption[]; noun: string; onPick: (id: string) => void }) {
  const [text, setText] = useState("")
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const words = text.toLowerCase().split(/\s+/).filter(Boolean)
  const matches = words.length ? options.filter((o) => words.every((w) => o.words.toLowerCase().includes(w))).slice(0, 8) : []
  const pick = (id: string) => { setText(""); setOpen(false); (document.activeElement as HTMLElement | null)?.blur(); onPick(id) }
  return (
    <div className="relative">
      <svg aria-hidden="true" viewBox="0 0 16 16" className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted">
        <circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
        <path d="M10.4 10.4 14 14" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
      <input type="search" value={text} placeholder={`find ${noun}…`}
        aria-label={`Find an ${noun} by number or customer`}
        onFocus={() => { setOpen(true); setHi(0) }} onBlur={() => setOpen(false)}
        onChange={(e) => { setText(e.target.value); setHi(0); setOpen(true) }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setHi((h) => Math.min(h + 1, matches.length - 1)) }
          else if (e.key === "ArrowUp") { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)) }
          else if (e.key === "Enter" && matches[hi]) { e.preventDefault(); pick(matches[hi].id) }
          else if (e.key === "Escape") { e.stopPropagation(); setText(""); (e.target as HTMLInputElement).blur() }
        }}
        className={`${boxLook} w-[200px] cursor-text py-1 pl-8 pr-3 placeholder:text-muted`} />
      {open && words.length > 0 && (
        <ul role="listbox" className="absolute left-0 top-full z-30 mt-1 max-h-[340px] w-[320px] overflow-auto rounded-md border border-hair bg-card py-1 shadow-lg">
          {matches.length === 0 && <li className="px-3 py-2 text-[15px] text-muted">No {noun} matches "{text}"</li>}
          {matches.map((o, i) => (
            <li key={o.id} role="option" aria-selected={i === hi}
              onMouseDown={(e) => { e.preventDefault(); pick(o.id) }} onMouseEnter={() => setHi(i)}
              className={`cursor-pointer px-3 py-1.5 text-[15px] ${i === hi ? "bg-neutral-soft" : ""}`}>
              <b className="font-semibold">{o.label}</b>{o.sub && <span className="text-muted"> · {o.sub}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
