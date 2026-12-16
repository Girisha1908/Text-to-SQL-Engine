import { KeyboardEvent, ReactNode, useRef } from 'react'

export type View = 'ask' | 'glossary' | 'data'

interface Item {
  id: View | 'theme'
  label: string
  icon: ReactNode
}

const stroke = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round', strokeLinejoin: 'round' } as const

const ICONS = {
  ask: (
    <svg viewBox="0 0 24 24" className="h-6 w-6" {...stroke}>
      <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3h11A2.5 2.5 0 0 1 20 5.5v8a2.5 2.5 0 0 1-2.5 2.5H10l-4.5 4v-4A2.5 2.5 0 0 1 4 13.5z" />
      <path d="M9.5 8.2a2.5 2.5 0 1 1 3.3 2.4c-.5.2-.8.6-.8 1.1v.3M12 14h.01" />
    </svg>
  ),
  glossary: (
    <svg viewBox="0 0 24 24" className="h-6 w-6" {...stroke}>
      <path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5z" />
      <path d="M5 19.5A1.5 1.5 0 0 0 6.5 21H19M9 7.5h6M9 11h4" />
    </svg>
  ),
  data: (
    <svg viewBox="0 0 24 24" className="h-6 w-6" {...stroke}>
      <ellipse cx="12" cy="5.5" rx="7" ry="2.5" />
      <path d="M5 5.5v6c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5v-6M5 11.5v6c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5v-6" />
    </svg>
  ),
  sun: (
    <svg viewBox="0 0 24 24" className="h-6 w-6" {...stroke}>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4" />
    </svg>
  ),
  moon: (
    <svg viewBox="0 0 24 24" className="h-6 w-6" {...stroke}>
      <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
    </svg>
  ),
}

/** macOS-style floating dock; a bottom tab bar on small screens. Arrow keys move between items. */
export default function Dock({
  view,
  onView,
  dark,
  onToggleTheme,
}: {
  view: View
  onView: (v: View) => void
  dark: boolean
  onToggleTheme: () => void
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const items: Item[] = [
    { id: 'ask', label: 'Ask', icon: ICONS.ask },
    { id: 'glossary', label: 'Glossary', icon: ICONS.glossary },
    { id: 'data', label: 'Sample data', icon: ICONS.data },
    { id: 'theme', label: dark ? 'Light mode' : 'Dark mode', icon: dark ? ICONS.sun : ICONS.moon },
  ]

  function onKey(e: KeyboardEvent, i: number) {
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: items.length - 1 }[e.key]
    if (next === undefined) return
    e.preventDefault()
    refs.current[(next + items.length) % items.length]?.focus()
  }

  return (
    <nav
      aria-label="Main"
      className="glass fixed inset-x-0 bottom-0 z-40 flex justify-around rounded-none border-x-0 border-b-0 px-2 pb-[max(env(safe-area-inset-bottom),0.5rem)] pt-2 sm:inset-x-auto sm:bottom-5 sm:left-1/2 sm:-translate-x-1/2 sm:justify-center sm:gap-2 sm:rounded-[26px] sm:border sm:p-2"
    >
      {items.map((it, i) => {
        const active = it.id === view
        const isTheme = it.id === 'theme'
        return (
          <div key={it.id} className="group relative flex flex-1 justify-center sm:flex-none">
            {isTheme && <span aria-hidden className="mr-2 hidden w-px self-stretch bg-line/15 sm:block" />}
            <button
              ref={(el) => (refs.current[i] = el)}
              type="button"
              onClick={() => (isTheme ? onToggleTheme() : onView(it.id as View))}
              onKeyDown={(e) => onKey(e, i)}
              aria-current={active ? 'page' : undefined}
              aria-label={it.label}
              className={`dock-item flex min-h-[48px] min-w-[48px] flex-col items-center justify-center gap-0.5 rounded-2xl px-2 text-ink outline-none transition-[transform,background-color] duration-200 ease-out focus-visible:ring-2 focus-visible:ring-accent sm:h-12 sm:w-12 sm:origin-bottom sm:hover:-translate-y-1 sm:hover:scale-[1.18] sm:focus-visible:-translate-y-1 sm:focus-visible:scale-[1.18] ${
                active ? 'text-accent' : 'hover:bg-surface/40'
              }`}
            >
              {it.icon}
              <span className="text-[11px] font-medium sm:hidden">{it.label}</span>
              <span
                aria-hidden
                className={`h-1 w-1 rounded-full ${active ? 'bg-accent' : 'bg-transparent'} hidden sm:block`}
              />
            </button>
            {/* Tooltip label (desktop dock only). */}
            <span
              role="tooltip"
              className="glass pointer-events-none absolute -top-11 left-1/2 hidden -translate-x-1/2 whitespace-nowrap rounded-lg px-2.5 py-1 text-xs font-medium text-ink opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100 sm:block"
            >
              {it.label}
            </span>
          </div>
        )
      })}
    </nav>
  )
}
