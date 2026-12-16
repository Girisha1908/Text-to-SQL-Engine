import { useEffect, useState } from 'react'
import { ApiError, Dataset, getGlossary, GlossaryTerm } from '../services/askApi'
import { EYEBROW, human, PANEL } from './Ask'
import { DATASETS } from './SampleData'

/** Read-only view of the approved terms the engine uses for the current dataset. */
export default function Glossary({ dataset }: { dataset: Dataset }) {
  const [terms, setTerms] = useState<GlossaryTerm[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState('')

  useEffect(() => {
    setTerms(null)
    setError(null)
    getGlossary(dataset)
      .then(setTerms)
      .catch((e) => setError(e instanceof ApiError ? e.message : 'Could not load the glossary.'))
  }, [dataset])

  const f = filter.trim().toLowerCase()
  const shown = (terms ?? []).filter(
    (t) => !f || [t.name, t.description, ...t.synonyms].some((s) => s.toLowerCase().includes(f)),
  )

  return (
    <main>
      <p className={EYEBROW}>Dataset · {DATASETS[dataset].name}</p>
      <h1 className="mt-2 text-[clamp(1.9rem,4vw,2.75rem)] font-semibold tracking-[-0.03em] text-ink">Glossary</h1>
      <p className="mt-2 max-w-[62ch] text-muted">
        {dataset === 'gtm'
          ? 'Drafted by AI from the schema and sample rows, then approved by a person. The engine uses nothing else.'
          : 'The ambiguous terms this dataset asks about before answering.'}
      </p>

      <label htmlFor="gf" className="sr-only">
        Filter terms
      </label>
      <input
        id="gf"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        placeholder="Filter terms…"
        className="glass mt-6 h-11 w-full max-w-sm rounded-2xl px-4 text-ink placeholder:text-muted/80 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      />

      <div className="mt-6 space-y-3" aria-live="polite">
        {error && <p className="rounded-2xl bg-red-50 p-4 text-sm text-red-800 dark:bg-red-500/15 dark:text-red-200">{error}</p>}
        {!terms && !error && <p className="text-muted">Loading…</p>}
        {terms && shown.length === 0 && <p className="text-muted">No terms match.</p>}
        {shown.map((t, i) => (
          <article key={t.name} className={`${PANEL} ask-rise p-5`} style={{ animationDelay: `${Math.min(i, 12) * 25}ms` }}>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-semibold text-ink">{human(t.name)}</h2>
              {t.is_ambiguous && (
                <span className="rounded-md bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900 dark:bg-amber-400/15 dark:text-amber-200">
                  asks which meaning
                </span>
              )}
            </div>
            <p className="mt-1 text-sm text-muted">{t.description}</p>
            {t.synonyms.length > 0 && (
              <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Synonyms">
                {t.synonyms.map((s) => (
                  <li key={s} className="rounded-full bg-line/[0.06] px-2.5 py-0.5 text-xs text-ink">
                    {s}
                  </li>
                ))}
              </ul>
            )}
            {t.readings.length > 0 && (
              <ul className="mt-3 grid gap-2 sm:grid-cols-2">
                {t.readings.map((r) => (
                  <li key={r.id} className="rounded-xl border border-line/10 bg-surface/40 p-3 text-sm">
                    <span className="font-medium text-ink">{r.label}</span>
                    <span className="block text-muted">{r.definition}</span>
                  </li>
                ))}
              </ul>
            )}
          </article>
        ))}
      </div>
    </main>
  )
}
