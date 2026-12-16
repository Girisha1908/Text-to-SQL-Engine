import type { Dataset } from '../services/askApi'

export const DATASETS: Record<
  Dataset,
  { name: string; tagline: string; blurb: string; tables: [string, string][]; examples: string[]; how: string }
> = {
  shop: {
    name: 'Online store',
    tagline: 'Plain-English questions about a small store. Ambiguous questions get a quick clarifying choice before any query runs.',
    blurb: "Ask about customers, orders, products and payments. If a question can mean more than one thing, you'll choose before any query runs.",
    how: 'Hand-reviewed glossary · offline SQL planner',
    tables: [
      ['customers', 'city, state, sign-up date'],
      ['orders', 'date, status, value'],
      ['order_items', 'quantity, price, discount'],
      ['products', 'name, category, brand, price'],
      ['payments', 'method, installments, amount'],
    ],
    examples: [
      "Show me last month's best customer.",
      'How many new customers signed up last month?',
      'What was our best-selling product last month?',
      'How many active customers do we have?',
    ],
  },
  gtm: {
    name: 'B2B SaaS (GTM & product)',
    tagline: 'Questions in sales, revenue and product language, answered from a glossary the AI drafted and a person approved.',
    blurb: 'Ask about pipeline, bookings, ARR, trials and feature usage. Cryptic columns like amt, stg and mrr_cents are explained by the approved glossary.',
    how: 'AI-drafted, approved glossary · pgvector search · Gemini',
    tables: [
      ['acct', 'accounts: segment, region, created'],
      ['cntc', 'contacts: title, champion'],
      ['opp', 'deals: stage, amount, close date, owner'],
      ['sub', 'subscriptions: plan, seats, MRR, trial and cancel dates'],
      ['evt', 'product events: signup, activation, feature used'],
    ],
    examples: ["What's our win rate?", 'ARR by plan', 'What were total bookings last quarter?', 'Which features get used the most?'],
  },
}

export default function SampleData({ current, onUse }: { current: Dataset; onUse: (d: Dataset) => void }) {
  return (
    <main>
      <h1 className="text-[clamp(1.9rem,4vw,2.75rem)] font-semibold tracking-[-0.03em] text-ink">Sample data</h1>
      <p className="mt-2 max-w-[62ch] text-muted">Two demo databases. Pick one, then ask it anything.</p>
      <div className="mt-8 grid gap-4 md:grid-cols-2">
        {(Object.keys(DATASETS) as Dataset[]).map((id) => {
          const d = DATASETS[id]
          const active = id === current
          return (
            <section key={id} className={`glass ask-rise flex flex-col rounded-[28px] p-6 ${active ? 'ring-2 ring-accent' : ''}`}>
              <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-muted">{d.how}</p>
              <h2 className="mt-2 text-xl font-semibold text-ink">{d.name}</h2>
              <ul className="mt-4 flex-1 space-y-2">
                {d.tables.map(([t, desc]) => (
                  <li key={t} className="flex gap-3 text-sm">
                    <span className="font-['Geist_Mono',ui-monospace,monospace] text-accent">{t}</span>
                    <span className="text-muted">{desc}</span>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                onClick={() => onUse(id)}
                className="mt-6 min-h-[44px] rounded-2xl bg-accent px-5 font-medium text-on-accent transition hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
              >
                {active ? 'Ask this dataset' : 'Use this dataset'}
              </button>
            </section>
          )
        })}
      </div>
    </main>
  )
}
