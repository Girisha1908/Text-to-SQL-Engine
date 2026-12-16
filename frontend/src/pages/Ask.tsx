import { FormEvent, useEffect, useState } from 'react'
import {
  ApiError,
  ask,
  AskResponse,
  Clarification,
  Dataset,
  generatorLabel,
  getHealth,
  Health,
  ResolvedTerm,
} from '../services/askApi'
import { DATASETS } from './SampleData'

export const MONO = "font-['Geist_Mono',ui-monospace,monospace]"
export const EYEBROW = 'text-[11px] font-medium uppercase tracking-[0.08em] text-muted'
export const PANEL = 'glass rounded-[28px]'

type Tag = 'your choice' | 'assumed' | 'default'

export const human = (s: string) => {
  const t = s.replace(/_/g, ' ')
  return t.charAt(0).toUpperCase() + t.slice(1)
}

const isNum = (v: unknown): v is number => typeof v === 'number'

function fmt(v: unknown): string {
  if (isNum(v)) return v.toLocaleString('en-US', { maximumFractionDigits: 2 })
  if (v === null || v === undefined) return '—'
  return String(v)
}

/** Backend assumptions end in "(your choice)" / "(assumed)"; glossary ones start with "term: Label — definition". */
function parseAssumption(a: string): { text: string; detail?: string; tag: Tag } {
  const tag: Tag = a.endsWith('(your choice)') ? 'your choice' : a.endsWith('(assumed)') ? 'assumed' : 'default'
  const body = a.replace(/\s*\((your choice|assumed)\)$/, '')
  const m = body.match(/^([a-z_ ]+): (.+?) — (.+)$/)
  if (m) return { text: `${human(m[1])} = ${m[2].toLowerCase()}`, detail: m[3], tag }
  const plain = body.match(/^([a-z_ ]+): (.+)$/)
  if (plain) return { text: `${human(plain[1])} = ${plain[2]}`, tag }
  return { text: body, tag }
}

const TAG_STYLE: Record<Tag, string> = {
  'your choice': 'bg-wash/70 text-accent-strong ring-accent/30 dark:bg-wash/60',
  assumed: 'bg-amber-100 text-amber-900 ring-amber-300 dark:bg-amber-400/15 dark:text-amber-200 dark:ring-amber-300/30',
  default: 'bg-line/[0.06] text-muted ring-line/10',
}

// ---------------------------------------------------------------------------

function Switch({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="glass flex cursor-pointer items-center justify-between gap-4 rounded-2xl px-4 py-3">
      <span>
        <span className="block text-sm font-medium text-ink">Ask me when a question is ambiguous</span>
        <span className="block text-xs text-muted">Turn off to see what a guess-first system answers.</span>
      </span>
      <input type="checkbox" className="peer sr-only" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span
        aria-hidden
        className="relative h-7 w-12 shrink-0 rounded-full bg-line/20 transition-colors peer-checked:bg-accent peer-focus-visible:ring-2 peer-focus-visible:ring-accent peer-focus-visible:ring-offset-2 after:absolute after:left-1 after:top-1 after:h-5 after:w-5 after:rounded-full after:bg-white after:shadow after:transition-transform peer-checked:after:translate-x-5"
      />
    </label>
  )
}

function ClarificationPanel({
  items,
  picked,
  onPick,
  onSubmit,
  busy,
}: {
  items: Clarification[]
  picked: Record<string, ResolvedTerm>
  onPick: (r: ResolvedTerm) => void
  onSubmit: () => void
  busy: boolean
}) {
  const ready = items.every((c) => picked[c.term])
  return (
    <section className={`${PANEL} ask-rise overflow-hidden`}>
      <div className="border-b border-line/10 bg-wash/50 px-6 py-4">
        <p className="font-medium text-accent-strong">Before I answer — this question can mean more than one thing.</p>
      </div>
      <div className="space-y-6 p-6">
        {items.map((c) => (
          <div key={c.term}>
            <p id={`q-${c.term}`} className="font-medium text-ink">
              {c.prompt}
            </p>
            <div role="radiogroup" aria-labelledby={`q-${c.term}`} className="mt-3 grid gap-3 md:grid-cols-3">
              {c.options.map((o, i) => {
                const on = picked[c.term]?.option_id === o.id
                return (
                  <button
                    key={o.id}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    onClick={() => onPick({ term: c.term, option_id: o.id })}
                    style={{ animationDelay: `${i * 40}ms` }}
                    className={`ask-rise relative min-h-[44px] rounded-2xl border p-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                      on ? 'border-2 border-accent bg-wash/60' : 'border-line/10 bg-surface/50 hover:border-accent/50'
                    }`}
                  >
                    {on && (
                      <span className="absolute right-3 top-3 grid h-5 w-5 place-items-center rounded-full bg-accent text-on-accent">
                        <svg viewBox="0 0 16 16" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2.5">
                          <path d="M3.5 8.5l3 3 6-7" />
                        </svg>
                      </span>
                    )}
                    <span className="block pr-6 font-semibold text-ink">{o.label}</span>
                    <span className="mt-1 block text-sm leading-snug text-muted">{o.definition}</span>
                  </button>
                )
              })}
            </div>
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-4">
          <button
            type="button"
            disabled={!ready || busy}
            onClick={onSubmit}
            className="min-h-[44px] rounded-xl bg-accent px-5 font-medium text-on-accent transition hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 active:translate-y-px disabled:cursor-not-allowed disabled:opacity-40"
          >
            {busy ? 'Answering…' : 'Answer with this meaning'}
          </button>
          <span className="text-sm text-muted">No query has run yet.</span>
        </div>
      </div>
    </section>
  )
}

function Headline({ res }: { res: AskResponse }) {
  const [row] = res.rows
  if (res.rows.length === 1 && res.columns.length === 1) {
    return (
      <p className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl">
        <span className={MONO}>{fmt(row[0])}</span> <span className="text-muted">{human(res.columns[0]).toLowerCase()}</span>
      </p>
    )
  }
  if (res.rows.length === 1 && res.columns.length >= 2 && !isNum(row[0])) {
    return (
      <p className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl">
        <span className="text-accent">{fmt(row[0])}</span>
        <span className="text-muted"> — </span>
        {human(res.columns[1]).toLowerCase()} <span className={MONO}>{fmt(row[1])}</span>
      </p>
    )
  }
  return (
    <p className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl">
      {res.row_count} {res.row_count === 1 ? 'row' : 'rows'}
    </p>
  )
}

function AnswerPanel({ res }: { res: AskResponse }) {
  const assumptions = res.assumptions.map(parseAssumption)
  const guessed = assumptions.filter((a) => a.tag === 'assumed')
  return (
    <section className={`${PANEL} ask-rise p-6 sm:p-8`}>
      <div className={`flex flex-wrap items-center justify-between gap-2 ${EYEBROW}`}>
        <span className="flex items-center gap-2">
          <span className="h-1.5 w-1.5 rounded-full bg-accent" />
          Read-only query · {generatorLabel(res.generator)}
        </span>
        <span>
          {res.row_count} {res.row_count === 1 ? 'row' : 'rows'}
        </span>
      </div>

      {guessed.map((g) => (
        <p
          key={g.text}
          className="mt-4 inline-flex rounded-lg bg-amber-100 px-3 py-1.5 text-sm text-amber-900 dark:bg-amber-400/15 dark:text-amber-200"
        >
          Guessed: {g.text.toLowerCase()} — not asked.
        </p>
      ))}

      <div className="mt-4">
        {res.rows.length === 0 ? <p className="text-muted">No data matched this question for the period.</p> : <Headline res={res} />}
      </div>

      {res.rows.length > 0 && (
        <div className="mt-6 max-h-[420px] overflow-auto rounded-2xl border border-line/10 bg-surface/50">
          <table className="min-w-full text-sm">
            <thead className="sticky top-0 bg-surface/95">
              <tr>
                {res.columns.map((c, i) => (
                  <th key={c} scope="col" className={`px-4 py-3 ${EYEBROW} ${isNum(res.rows[0][i]) ? 'text-right' : 'text-left'}`}>
                    {human(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {res.rows.map((r, i) => (
                <tr key={i} className="ask-rise border-t border-line/[0.07]" style={{ animationDelay: `${Math.min(i, 10) * 30}ms` }}>
                  {r.map((v, j) => (
                    <td
                      key={j}
                      className={`px-4 py-3 text-ink ${isNum(v) ? `${MONO} text-right tabular-nums` : ''} ${
                        typeof v === 'string' && !v.includes(' ') ? MONO : ''
                      }`}
                    >
                      {fmt(v)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {res.truncated && <p className="mt-2 text-xs text-muted">Showing the first {res.row_count} rows.</p>}

      {assumptions.length > 0 && (
        <div className="mt-8">
          <h3 className={EYEBROW}>How I read your question</h3>
          <ul className="mt-3 space-y-2.5">
            {assumptions.map((a) => (
              <li key={a.text} className="flex flex-wrap items-start gap-x-3 gap-y-1 text-sm">
                <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-muted" />
                <span className="text-ink">
                  {a.text}
                  {a.detail && <span className="block text-muted">{a.detail}</span>}
                </span>
                <span className={`rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${TAG_STYLE[a.tag]}`}>{a.tag}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <details className="group mt-8 border-t border-line/10 pt-4">
        <summary className="cursor-pointer list-none rounded text-sm font-medium text-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
          <span className="mr-1 inline-block transition-transform group-open:rotate-90">›</span> View technical details
        </summary>
        <div className="relative mt-3">
          <pre className={`${MONO} overflow-x-auto whitespace-pre-wrap rounded-xl bg-zinc-900/90 p-4 pr-16 text-xs leading-relaxed text-zinc-100`}>
            {res.sql}
          </pre>
          <button
            type="button"
            onClick={() => void navigator.clipboard?.writeText(res.sql ?? '')}
            className="absolute right-2 top-2 rounded-md bg-zinc-700 px-2 py-1 text-xs text-zinc-100 hover:bg-zinc-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            Copy
          </button>
        </div>
        <p className="mt-2 text-xs text-muted">Generated by: {generatorLabel(res.generator)}</p>
      </details>
    </section>
  )
}

function Skeleton() {
  return (
    <div aria-label="Loading" className={`${PANEL} animate-pulse p-8 motion-reduce:animate-none`}>
      <div className="h-3 w-32 rounded bg-line/10" />
      <div className="mt-5 h-7 w-2/3 rounded bg-line/10" />
      <div className="mt-6 space-y-3">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="h-9 rounded bg-line/[0.06]" />
        ))}
      </div>
    </div>
  )
}

function EmptyState({ blurb }: { blurb: string }) {
  return (
    <section className={`${PANEL} grid gap-6 p-6 sm:p-8 md:grid-cols-[1fr_auto] md:items-center`}>
      <p className="max-w-[46ch] text-muted">{blurb}</p>
      <ol className="flex items-center gap-2 text-sm" aria-label="How it works">
        {['Question', 'Clarify', 'Answer'].map((s, i) => (
          <li key={s} className="flex items-center gap-2">
            {i > 0 && <span className="text-muted">→</span>}
            <span
              className={`rounded-lg border px-3 py-1.5 ${
                s === 'Clarify' ? 'border-accent bg-wash/60 text-accent-strong' : 'border-line/10 bg-surface/50 text-ink'
              }`}
            >
              {s}
            </span>
          </li>
        ))}
      </ol>
    </section>
  )
}

// ---------------------------------------------------------------------------

/** Tells the visitor which engine answers this dataset and whether the server has a Gemini key. */
function EngineStatus({ dataset, health }: { dataset: Dataset; health: Health | null }) {
  if (!health) return null
  let ok = true
  let text: string
  if (dataset === 'shop') {
    text =
      health.shop_generator === 'gemini'
        ? 'Engine: Gemini · API key set'
        : 'Engine: Offline planner · rule-based, no API key needed'
  } else if (health.gtm_ready) {
    text = 'Engine: Gemini + approved glossary · API key set'
  } else {
    ok = false
    text = 'Gemini API key is not set on the server, so questions on this dataset will fail. Switch to the shop dataset.'
  }
  return (
    <p
      role="status"
      className={`mt-4 inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-xs font-medium ${
        ok
          ? 'glass text-ink'
          : 'bg-amber-100 text-amber-900 dark:bg-amber-400/15 dark:text-amber-200'
      }`}
    >
      <span aria-hidden className={`h-2 w-2 rounded-full ${ok ? 'bg-emerald-500' : 'bg-amber-500'}`} />
      {text}
    </p>
  )
}

export default function Ask({ dataset }: { dataset: Dataset }) {
  const [health, setHealth] = useState<Health | null>(null)
  useEffect(() => {
    getHealth()
      .then(setHealth)
      .catch(() => setHealth(null))
  }, [])
  const info = DATASETS[dataset]
  const [question, setQuestion] = useState('')
  const [clarify, setClarify] = useState(true)
  const [res, setRes] = useState<AskResponse | null>(null)
  const [picked, setPicked] = useState<Record<string, ResolvedTerm>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // A new dataset starts a fresh conversation.
  useEffect(() => {
    setRes(null)
    setError(null)
    setPicked({})
  }, [dataset])

  async function run(q: string, clarifications: ResolvedTerm[] = []) {
    setBusy(true)
    setError(null)
    try {
      const r = await ask(q, clarify ? 'engine' : 'direct', clarifications, dataset)
      setRes(r)
    } catch (e) {
      setRes(null)
      setError(e instanceof ApiError ? e.message : 'Could not reach the API. Is the backend running?')
    } finally {
      setBusy(false)
    }
  }

  function submit(e?: FormEvent, q = question) {
    e?.preventDefault()
    if (q.trim().length < 3) return
    setQuestion(q)
    setPicked({})
    void run(q.trim())
  }

  const failed = res && ['unsupported', 'rejected', 'error'].includes(res.status)

  return (
    <main className="min-w-0">
      <p className={EYEBROW}>Dataset · {info.name}</p>
      <h1 className="mt-2 text-[clamp(1.9rem,4vw,2.75rem)] font-semibold tracking-[-0.03em] text-ink">Ask your data</h1>
      <p className="mt-2 max-w-[62ch] text-muted">{info.tagline}</p>
      <EngineStatus dataset={dataset} health={health} />

      <form onSubmit={submit} className="mt-8">
        <label htmlFor="q" className={EYEBROW}>
          Your question
        </label>
        <div className="glass mt-2 flex items-center gap-2 rounded-[22px] p-2 pl-4 focus-within:ring-2 focus-within:ring-accent/60">
          <svg viewBox="0 0 20 20" className="h-5 w-5 shrink-0 text-muted" fill="none" stroke="currentColor" strokeWidth="1.8">
            <circle cx="9" cy="9" r="6" />
            <path d="M13.5 13.5L17 17" />
          </svg>
          <input
            id="q"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            maxLength={500}
            placeholder={`e.g. ${info.examples[0]}`}
            className="h-11 min-w-0 flex-1 bg-transparent text-base text-ink placeholder:text-muted/80 focus:outline-none"
          />
          <button
            type="submit"
            disabled={busy || question.trim().length < 3}
            className="flex min-h-[44px] items-center gap-2 rounded-2xl bg-accent px-5 font-medium text-on-accent transition hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 active:translate-y-px disabled:cursor-not-allowed disabled:opacity-40"
          >
            {busy ? 'Asking…' : 'Ask'}
            <span aria-hidden>→</span>
          </button>
        </div>
      </form>

      <div className="mt-3 flex flex-wrap gap-2">
        {info.examples.map((ex) => (
          <button
            key={ex}
            type="button"
            onClick={() => submit(undefined, ex)}
            className="glass min-h-[32px] rounded-full px-3 py-1 text-xs text-ink transition-colors hover:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {ex}
          </button>
        ))}
      </div>

      <div className="mt-5">
        <Switch checked={clarify} onChange={setClarify} />
      </div>

      <div className="mt-10 space-y-4" aria-live="polite">
        {error && <p className="rounded-2xl bg-red-50 p-4 text-sm text-red-800 dark:bg-red-500/15 dark:text-red-200">{error}</p>}
        {busy && res?.status !== 'needs_clarification' && <Skeleton />}
        {!busy && !res && !error && <EmptyState blurb={info.blurb} />}
        {res?.status === 'needs_clarification' && (
          <ClarificationPanel
            items={res.clarifications}
            picked={picked}
            onPick={(r) => setPicked((p) => ({ ...p, [r.term]: r }))}
            onSubmit={() => void run(res.question, Object.values(picked))}
            busy={busy}
          />
        )}
        {!busy && res?.status === 'answered' && <AnswerPanel res={res} />}
        {!busy && res && failed && (
          <p className="rounded-2xl bg-red-50 p-4 text-sm text-red-800 dark:bg-red-500/15 dark:text-red-200">
            {res.status === 'unsupported' && dataset === 'shop'
              ? "I can't answer this question shape yet. Try rephrasing, or ask about customers, orders, products or payments."
              : res.detail}
          </p>
        )}
      </div>
    </main>
  )
}
