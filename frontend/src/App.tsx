import { useEffect, useState } from 'react'
import Dock, { View } from './components/Dock'
import Ask from './pages/Ask'
import Glossary from './pages/Glossary'
import SampleData from './pages/SampleData'
import type { Dataset } from './services/askApi'

const REPO = 'https://github.com/Girisha1908/Text-to-SQL-Engine'

function initialDark(): boolean {
  const saved = localStorage.getItem('theme')
  if (saved) return saved === 'dark'
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false
}

export default function App() {
  const [view, setView] = useState<View>('ask')
  const [dataset, setDataset] = useState<Dataset>(() => (localStorage.getItem('dataset') as Dataset) || 'shop')
  const [dark, setDark] = useState(initialDark)

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    localStorage.setItem('theme', dark ? 'dark' : 'light')
  }, [dark])

  useEffect(() => localStorage.setItem('dataset', dataset), [dataset])

  return (
    <div className="min-h-[100dvh] font-['Geist',ui-sans-serif,system-ui,sans-serif] text-ink antialiased">
      <div aria-hidden className="aurora" />
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-accent focus:px-3 focus:py-2 focus:text-on-accent"
      >
        Skip to content
      </a>
      <header className="mx-auto flex max-w-[960px] items-center justify-between px-4 pt-5 sm:px-6">
        <span className="glass flex items-center gap-2 rounded-full py-1.5 pl-1.5 pr-4 text-sm font-semibold tracking-tight text-ink">
          <span aria-hidden className="grid h-7 w-7 place-items-center rounded-full bg-accent text-on-accent">
            ?
          </span>
          Ask Your Data
        </span>
        <nav aria-label="Project" className="glass flex items-center rounded-full p-1 text-sm">
          <a
            href={`${REPO}/blob/main/docs/eval-results.md`}
            className="rounded-full px-3 py-1.5 text-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            Evaluation
          </a>
          <a
            href={REPO}
            className="rounded-full px-3 py-1.5 text-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            GitHub
          </a>
        </nav>
      </header>

      <div id="content" className="mx-auto max-w-[880px] px-4 pb-36 pt-10 sm:px-6 sm:pt-14">
        {view === 'ask' && <Ask dataset={dataset} />}
        {view === 'glossary' && <Glossary dataset={dataset} />}
        {view === 'data' && (
          <SampleData
            current={dataset}
            onUse={(d) => {
              setDataset(d)
              setView('ask')
            }}
          />
        )}
      </div>

      <Dock view={view} onView={setView} dark={dark} onToggleTheme={() => setDark((d) => !d)} />
    </div>
  )
}
