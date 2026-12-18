import type { MouseEvent } from "react"
import { NavLink, Route, Routes, useLocation } from "react-router-dom"
import { AnswerBar } from "@/components/AnswerBar"
import { ScrollManager } from "@/components/Navigation"
import { useScope } from "@/components/common"
import { DotField, DotLayer } from "@/components/Dots"
import { MONTH_NAME } from "@/lib/format"
import { ChasePage } from "@/pages/ChasePage"
import { InboxPage } from "@/pages/InboxPage"
import { MonthPage } from "@/pages/MonthPage"
import { OrderPage } from "@/pages/OrderPage"
import { OrdersPage } from "@/pages/OrdersPage"
import { TrustPage } from "@/pages/TrustPage"

const MONTHS = ["2026-10", "2026-11", "2026-12", "2027-01"]

function Header() {
  const { month, asOf, set, qs } = useScope()
  const loc = useLocation()
  const link = (to: string, label: string) => (
    <NavLink to={`${to}?${qs}`} end={to === "/"} data-burst
      className={({ isActive }) => `rounded-md px-3 py-1.5 text-[16px] ${isActive ? "bg-ink text-white" : "text-muted hover:bg-neutral-soft"}`}>
      {label}
    </NavLink>
  )
  return (
    <header className="sticky top-0 z-10 border-b border-hair bg-canvas/95 backdrop-blur">
      <div className="mx-auto flex max-w-[1200px] flex-wrap items-center gap-x-6 gap-y-2 px-6 py-3">
        <div className="flex items-center">
          <div className="leading-tight">
            <div onMouseEnter={replaySweep} className="wordmark inline-block text-[22px] font-semibold leading-tight tracking-wide">PLANTHRU</div>
            <div className="text-[14px] text-muted">how much of the plan will get built, and what to chase first</div>
          </div>
        </div>
        <nav className="flex flex-wrap gap-1">
          {link("/", "Month")}{link("/orders", "Orders")}{link("/chase", "Chase list")}
          {link("/trust", "Can we trust this?")}{link("/inbox", "Inbox")}
        </nav>
        {loc.pathname === "/inbox" ? (
          <div className="ml-auto text-[15px] text-muted">Inbox export · open problems as of 15 Dec</div>
        ) : (
        <div className="ml-auto flex flex-wrap items-center gap-2" aria-label="Month">
          {MONTHS.map((m) => (
            <button key={m} onClick={() => set({ month: m })} data-burst
              className={`rounded-md border px-3 py-1.5 text-[15px] ${m === month ? "border-ink bg-ink text-white" : "border-hair bg-card hover:bg-neutral-soft"}`}>
              {MONTH_NAME[m]}{m === "2027-01" ? " (draft)" : ""}
            </button>
          ))}
          <label className="ml-2 flex items-center gap-2 text-[15px] text-muted">
            As of
            <input type="date" value={asOf} min="2026-10-05" max="2026-12-15" key={loc.pathname}
              onChange={(e) => e.target.value && set({ as_of: e.target.value })}
              className="rounded-md border border-hair bg-card px-2 py-1 text-ink" />
          </label>
        </div>
        )}
      </div>
    </header>
  )
}

/** Restart the wordmark's colour sweep (only on pointer enter, so leaving does not replay it). */
function replaySweep(e: MouseEvent<HTMLElement>) {
  const el = e.currentTarget
  el.style.animation = "none"
  void el.offsetWidth                     // let the browser drop the finished animation
  el.style.animation = ""
}

export default function App() {
  const onInbox = useLocation().pathname === "/inbox"     // the inbox has its own scope; the plan score is not shown beside it
  return (
    <div className="min-h-full">
      <ScrollManager />
      <DotField />
      <Header />
      <main className="mx-auto flex max-w-[1200px] flex-col gap-6 px-6 py-6">
        {!onInbox && <AnswerBar />}
        <Routes>
          <Route path="/" element={<MonthPage />} />
          <Route path="/orders" element={<OrdersPage />} />
          <Route path="/orders/:soId" element={<OrderPage />} />
          <Route path="/chase" element={<ChasePage />} />
          <Route path="/trust" element={<TrustPage />} />
          <Route path="/inbox" element={<InboxPage />} />
        </Routes>
      </main>
      <footer className="mx-auto max-w-[1200px] px-6 pb-6 pt-2 text-[14px] text-muted">PLANTHRU · built by Rahul Sougaijam</footer>
      <DotLayer />
    </div>
  )
}
