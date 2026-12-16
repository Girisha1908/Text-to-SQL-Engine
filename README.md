# Ask Your Data: a Text-to-SQL engine that asks before it guesses

**Plain-English questions over PostgreSQL. When a question can mean more than one thing, it asks first, then
answers with read-only SQL.**

[![Live demo](https://img.shields.io/badge/live%20demo-ask--your--data--sigma.vercel.app-0F766E)](https://ask-your-data-sigma.vercel.app/)
[![CI](https://github.com/Girisha1908/Text-to-SQL-Engine/actions/workflows/ci.yml/badge.svg)](https://github.com/Girisha1908/Text-to-SQL-Engine/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-336791)
![React](https://img.shields.io/badge/React-TypeScript-61DAFB)
![Cost](https://img.shields.io/badge/cost-%E2%82%B90-brightgreen)

**▶ Live demo: <https://ask-your-data-sigma.vercel.app/>.** Try *"Show me last month's best customer."*

---

## Contents

- [Why this exists](#why-this-exists)
- [Key features](#key-features)
- [Results](#results)
- [Architecture](#architecture)
- [How a question is answered](#how-a-question-is-answered)
- [The semantic catalog: self-serve on a new database](#the-semantic-catalog-self-serve-on-a-new-database)
- [Safety model](#safety-model)
- [Datasets](#datasets)
- [API reference](#api-reference)
- [Getting started](#getting-started)
- [Testing and evaluation](#testing-and-evaluation)
- [MCP server](#mcp-server)
- [Deployment and CI/CD](#deployment-and-cicd)
- [Configuration](#configuration)
- [Project structure](#project-structure)
- [Limitations and roadmap](#limitations-and-roadmap)

---

## Why this exists

Text-to-SQL is easy when the question is precise: *"How many customers signed up last month?"* It goes wrong
when the question is incomplete, as most business questions are:

> *"Show me last month's best customer."*

| What "best" might mean | Answer on the demo data |
|---|---|
| Spent the most | **C-WHALE**: R$ 18,295 in one order |
| Placed the most orders | **C-MANY**: 14 orders |
| Came back most often | **C-FREQ**: orders on 10 different days |

There are three reasonable readings and three different customers. Most text-to-SQL systems quietly pick one
reading and return it with full confidence, so two out of three people get the wrong answer and have no way
to tell.

A good analyst would ask *"Do you mean highest spend or most orders?"* before writing the query. This
project does the same, and it measures how much asking first improves accuracy.

## Key features

| | |
|---|---|
| **Clarification engine** | Spots questions whose meaning changes the result, and asks one question with plain-language options before any SQL runs |
| **Governed semantic layer** | Business terms, approved formulas and readings come from a reviewed glossary, so the LLM never makes up a definition |
| **AI-drafted glossary** | `draft → approve → ask`: an LLM reads the schema and sample rows and drafts the glossary. A person reviews the YAML, and only approved terms reach the engine |
| **Semantic retrieval (pgvector)** | Only the 8 terms closest in meaning to each question go into the prompt, so synonyms like "bookings", "logos" and "run-rate" still match |
| **Read-only by design** | SQL guard, `READ ONLY` transaction, statement timeout, row cap, fixed `search_path` |
| **Measured, not claimed** | Labelled eval sets with hand-written gold SQL, run in CI. LLM calls are recorded and replayed, so CI needs no API key |
| **Works offline at ₹0** | A rule-based planner answers the shop dataset with no LLM. Gemini's free tier powers the catalog dataset |
| **MCP server** | Lets Claude and other MCP clients query the data through the same engine |
| **Polished UI** | React, with liquid-glass panels, a macOS-style dock, light and dark themes, keyboard navigation, reduced motion and a mobile tab bar |

## Results

### Shop dataset: asking vs guessing

30 labelled questions (16 clear, 14 ambiguous), each with hand-written gold SQL. A run counts as correct
when its result matches the gold result.

| | Without clarification | With clarification |
|---|---|---|
| **All questions** | 21/30 (70%) | **30/30 (100%)** |
| Ambiguous questions | 5/14 (36%) | **14/14 (100%)** |
| Clear questions | 16/16 | 16/16 |
| Clear questions wrongly asked about | n/a | **0/16** |

These numbers come from the offline generator, so both arms share the same SQL planner. They isolate the
effect of asking vs guessing, not how well the system understands language.

### GTM dataset: AI-drafted glossary, full vs top-8 retrieval

20 B2B SaaS questions (9 clear, 7 using words that aren't in the glossary, 4 ambiguous), run with Gemini
2.5 Flash.

| | Full glossary in prompt | pgvector top-8 |
|---|---|---|
| **All questions** | 16/20 | **17/20** |
| Words not in the glossary ("bookings", "logos", "geo", "AE", …) | 6/7 | 6/7 |
| Ambiguous questions: asked, then answered correctly | 4/4 | 4/4 |
| Clear questions wrongly asked about | 0/16 | 0/16 |
| Avg. prompt size | ~1,880 tokens | **~1,080 tokens (−43%)** |

Retrieval cut the prompt by 43% with no loss in accuracy. The remaining misses are glossary gaps: the draft
has no "pipeline" metric, and its ARR formula counts canceled subscriptions. Catching those is what the
human review step is for. The draft took 14.5 s for 25 terms.

Per-question reports are in [docs/eval-results.md](docs/eval-results.md).

## Architecture

```mermaid
flowchart LR
    subgraph Client
        UI["React UI<br/>Ask · Glossary · Sample data"]
        MCP["MCP client<br/>(Claude, IDEs)"]
    end

    subgraph Vercel["Vercel (one project, one domain)"]
        STATIC["Static site<br/>Vite build"]
        API["FastAPI function<br/>/api/ask · /api/glossary · /api/health"]
    end

    subgraph Engines
        SHOP["Clarification engine<br/>regex glossary + offline planner"]
        CAT["Catalog engine<br/>pgvector retrieval + Gemini"]
        GUARD["SQL guard"]
        EXEC["Read-only executor"]
    end

    subgraph Neon["Neon PostgreSQL"]
        ASK[("ask_demo<br/>shop data")]
        GTM[("gtm<br/>SaaS data")]
        BT[("catalog.business_terms<br/>approved terms + vector(768)")]
    end

    GEM["Gemini API<br/>generate + embed"]

    UI --> STATIC
    UI -- "/api/*" --> API
    MCP --> SHOP
    API -- "dataset=shop" --> SHOP
    API -- "dataset=gtm" --> CAT
    CAT -- "top-8 terms" --> BT
    CAT <--> GEM
    SHOP --> GUARD
    CAT --> GUARD
    GUARD --> EXEC
    EXEC --> ASK
    EXEC --> GTM
```

| Component | Location | Responsibility |
|---|---|---|
| API | `backend/app/api/ask.py` | Validates requests and routes them by `dataset` to the matching engine |
| Clarification engine | `backend/app/ask/engine.py` | Detects ambiguity, asks, applies governed defaults, then generates and runs SQL |
| Offline planner | `backend/app/ask/planner.py` | Turns the parsed question and period into SQL templates, with no network |
| Catalog engine | `backend/app/catalog/engine.py` | Retrieves terms, makes one LLM call that asks, refuses or writes SQL, and caches answers |
| Catalog pipeline | `backend/app/catalog/` | `introspect → draft → review (YAML) → approve → store + embed → search` |
| LLM client | `backend/app/ask/llm.py` | Gemini JSON generation and batched embeddings, with backoff on 429/500/503 |
| SQL guard | `backend/app/ask/sql_guard.py` | Allows exactly one `SELECT`/`WITH` statement and nothing else |
| Executor | `backend/app/ask/executor.py` | Runs the SQL read-only, with a timeout and row cap, then rolls back |
| Frontend | `frontend/src/` | `App.tsx`, `components/Dock.tsx`, `pages/Ask.tsx · Glossary.tsx · SampleData.tsx` |

## How a question is answered

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant A as API
    participant E as Catalog engine
    participant V as pgvector
    participant G as Gemini
    participant X as Guard + executor

    U->>A: POST /api/ask {question, dataset: "gtm"}
    A->>E: ask(question)
    E->>G: embed(question)
    E->>V: 8 nearest approved terms
    E->>G: prompt = schema + 8 terms + rules
    alt question uses an ambiguous term
        G-->>E: clarify ["win rate"]
        E-->>U: needs_clarification (options from the catalog)
        U->>A: same question + chosen reading
        A->>E: ask(question, choice)
        E->>G: prompt with the chosen formula
    end
    G-->>E: sql + assumptions
    E->>X: guard, then run READ ONLY
    X-->>U: answered: rows, assumptions, SQL
```

Some design choices worth noting:

- **Clarification options always come from the catalog.** The LLM can only name which catalog term is
  ambiguous. It can't invent readings, and any term name it makes up is dropped.
- **Defaults are applied and shown, not asked about.** Terms with one approved meaning (for example "revenue
  excludes canceled orders") are applied silently and listed under *How I read your question*.
- **One round, one question.** Clear questions go straight to SQL; over-asking is measured, and it's 0 on
  both eval sets.

## The semantic catalog: self-serve on a new database

The `gtm` dataset has terse, warehouse-style columns (`amt`, `stg`, `mrr_cents`) and no hand-written
glossary. Three commands make it answerable in business language:

```bash
cd backend
python -m app.catalog.draft   --schema gtm          # 1. AI drafts catalog/gtm.draft.yaml
python -m app.catalog.approve --schema gtm --all    # 2. approve (or set status: approved per entry), sync + embed
curl -X POST localhost:8001/api/ask -H "Content-Type: application/json" \
     -d '{"question": "What were total bookings last quarter?", "dataset": "gtm"}'   # 3. ask
```

```mermaid
flowchart LR
    S[("Database schema<br/>+ 20 sample rows/table")] -->|read-only| D["draft<br/>Gemini → Pydantic terms"]
    D --> Y["catalog/gtm.draft.yaml<br/>status: draft"]
    Y -->|human review| R["status: approved / rejected<br/>edits preserved on re-draft"]
    R --> P["approve<br/>upsert business_terms"]
    P --> M["embed changed terms only<br/>gemini-embedding-001 · 768d · batched"]
    M --> Q[("catalog.business_terms<br/>vector(768)")]
    Q -->|cosine top-8| E["Catalog engine"]
```

- **Draft:** reads `information_schema`, foreign keys and sample rows, then asks Gemini for terms as
  validated Pydantic objects: name, synonyms, description, table/column, `sql_expression`, and
  `is_ambiguous` with at least two readings. Invalid JSON gets one repair retry, and terms that reference
  columns which don't exist are dropped.
- **Review:** the YAML is the review surface. Running `draft` again upserts new terms but never overwrites
  approved, rejected or hand-edited entries; edits are detected by content hash.
- **Approve:** loads only approved entries into `catalog.business_terms` and removes ones no longer approved.
  A term is re-embedded only when its content hash changes, so a second run makes zero embedding calls.
- **Ask:** the question is embedded once and cached, the 8 nearest terms go into the prompt, and the same
  retrieved terms decide which clarifications can be offered.

## Safety model

All analytics access is read-only, enforced in layers:

| Layer | Control |
|---|---|
| **SQL guard** | Exactly one `SELECT` or `WITH` statement. No comments, semicolons, or write, DDL or admin keywords |
| **Transaction** | `SET TRANSACTION READ ONLY`, always rolled back. This is the real control; the guard exists to give clear errors |
| **Limits** | 5 s `statement_timeout`, a 200-row cap, and a fixed `search_path` per dataset |
| **Parameterisation** | Catalog reads and writes use bound parameters, including vectors (`CAST(:q AS vector)`) |
| **Separation** | Catalog writes go only to the `catalog` schema. Analytics schemas are never written by the app |
| **Secrets** | API keys live only in environment variables (Vercel, GitHub, local `.env`), never in the repo |
| **Free-tier safety** | Exponential backoff on 429/500/503 (1, 2, 4, 8 s), batched embeddings, and an LRU answer cache |

## Datasets

Both datasets are generated deterministically, so evaluation results can be reproduced.

### `ask_demo`: e-commerce shop (offline)

403 customers, 1,032 orders, 32 products. September 2026 is "last month". Three customers are planted
(C-WHALE, C-MANY, C-FREQ) so that "best customer" really does have three different answers.

```mermaid
erDiagram
    customers ||--o{ orders : places
    orders ||--|{ order_items : contains
    products ||--o{ order_items : "sold as"
    orders ||--|{ payments : "paid by"
    customers {
        varchar customer_id PK
        varchar customer_state
        timestamptz created_at
    }
    orders {
        varchar order_id PK
        varchar customer_id FK
        timestamptz order_date
        varchar order_status
        numeric order_value
    }
    order_items {
        varchar order_id FK
        varchar product_id FK
        int quantity
        numeric unit_price
    }
    products {
        varchar product_id PK
        varchar category
        numeric price
    }
    payments {
        varchar order_id FK
        varchar payment_type
        numeric payment_value
    }
```

Its glossary is hand-reviewed and has seven ambiguous terms: `best_customer`, `best_product`,
`best_category`, `new_customers`, `recent`, `large_order` and `active_customers`. Each has two or three
readings.

### `gtm`: B2B SaaS go-to-market and product (catalog + Gemini)

263 accounts, 592 contacts, 233 opportunities, 263 subscriptions and 10,589 product events, from November
2025 to October 2026. The column names are cryptic on purpose, and there is no hand-written glossary.

```mermaid
erDiagram
    acct ||--o{ cntc : has
    acct ||--o{ opp : "sells to"
    acct ||--|| sub : subscribes
    acct ||--o{ evt : generates
    cntc ||--o{ evt : performs
    acct {
        varchar acct_id PK
        varchar nm
        varchar seg
        varchar rgn
    }
    cntc {
        varchar cntc_id PK
        varchar acct_id FK
        varchar ttl
        bool is_champ
    }
    opp {
        varchar opp_id PK
        varchar acct_id FK
        varchar stg
        numeric amt
        date close_dt
        varchar own_rep
        varchar src_cd
    }
    sub {
        varchar sub_id PK
        varchar acct_id FK
        varchar plan_cd
        int seat_qty
        int mrr_cents
        date start_dt
        date cancel_dt
        varchar stat
    }
    evt {
        bigint evt_id PK
        varchar acct_id FK
        varchar evt_nm
        varchar feat_cd
        timestamptz evt_ts
    }
```

The drafted glossary has 25 terms, including two ambiguous ones: **win rate** (won ÷ all closed, or won ÷
all created) and **churn rate** (canceled ÷ total, or canceled ÷ ever active).

## API reference

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/ask` | Ask a question, optionally with clarification choices |
| `GET` | `/api/glossary?dataset=shop\|gtm` | Terms the engine knows (approved terms only, for `gtm`) |
| `GET` | `/api/health` | Liveness check, plus which engine is active and whether a Gemini key is set (never the key itself). Never touches the database |

**Request**

```json
{
  "question": "Show me last month's best customer.",
  "dataset": "shop",
  "clarifications": [{ "term": "best_customer", "option_id": "orders" }],
  "mode": "engine"
}
```

Only `question` is required. `dataset` defaults to `shop`; `gtm` needs `GEMINI_API_KEY`. `mode: "direct"`
turns clarification off and is used as the eval baseline.

**Response: needs clarification**

```json
{
  "status": "needs_clarification",
  "clarifications": [{
    "term": "best_customer",
    "prompt": "What does 'best customer' mean here?",
    "options": [
      { "id": "revenue",   "label": "Highest spend",        "definition": "..." },
      { "id": "orders",    "label": "Most orders",          "definition": "..." },
      { "id": "frequency", "label": "Came back most often", "definition": "..." }
    ]
  }]
}
```

**Response: answered**

```json
{
  "status": "answered",
  "sql": "SELECT o.customer_id, COUNT(*) AS orders FROM orders o WHERE ... LIMIT 1",
  "columns": ["customer_id", "orders"],
  "rows": [["C-MANY", 14]],
  "assumptions": [
    "best_customer: Most orders — Customer who placed the most non-canceled orders (your choice)",
    "Period: previous calendar month (2026-09-01 to 2026-09-30)",
    "Canceled orders are excluded."
  ]
}
```

`status` is one of `needs_clarification`, `answered`, `unsupported`, `rejected` or `error`.

## Getting started

**Prerequisites:** Python 3.12+, Node 20+, Docker.

```bash
git clone https://github.com/Girisha1908/Text-to-SQL-Engine.git
cd Text-to-SQL-Engine
docker compose up -d                       # PostgreSQL 16 + pgvector on localhost:5433
cp .env.example .env                       # add GEMINI_API_KEY for the gtm dataset

python -m venv .venv
.venv\Scripts\activate                     # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt

python scripts/seed_ask_demo.py            # shop data
python scripts/seed_gtm_demo.py            # GTM data
(cd backend && python -m app.catalog.approve --schema gtm)   # load + embed the approved catalog

uvicorn app.main:app --app-dir backend --port 8001
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev                                # http://localhost:5173 (proxies /api to :8001)
```

## Testing and evaluation

```bash
ruff check .                                  # lint
pytest                                        # unit tests: mocked LLM, no database needed
python scripts/eval_ask.py                    # shop: with vs without clarification
python scripts/eval_gtm.py                    # gtm: full vs top-8, replayed from eval/gtm_cassette.json
python scripts/eval_gtm.py --record           # call Gemini live and re-record (needs GEMINI_API_KEY)
```

Set `ASK_TEST_DATABASE_URL` to also run the Postgres integration tests; they reseed that database.

**Method**

- **Gold SQL:** every question has a hand-written gold query. Ambiguous questions also record the meaning a
  real user would pick, and a simulated user gives that answer when the engine asks.
- **Execution match:** the run is correct when the row count matches and every gold column's values appear
  in the result, ignoring row order, with numbers rounded to 2 decimals.
- **Discrimination check:** every ambiguous case's other readings must return a different result, so no case
  is ambiguous only on paper.
- **Record/replay:** Gemini prompts and embeddings are keyed by a SHA-256 hash in a cassette file. Replay
  gives identical numbers with no key and no network, which is how CI runs it.

## MCP server

[`backend/mcp_server.py`](backend/mcp_server.py) exposes the shop engine over MCP (stdio):

| Kind | Name | Purpose |
|---|---|---|
| Tool | `ask_database(question, clarifications)` | The Text-to-SQL engine, including its clarification step |
| Tool | `describe_schema()` | Tables and columns |
| Resource | `glossary://terms` | The ambiguous terms the engine knows |

```bash
claude mcp add ask-your-data -- C:\path\to\.venv\Scripts\python.exe C:\path\to\backend\mcp_server.py
```

Then ask Claude *"Show me last month's best customer."* It relays the clarification question to you before
answering.

## Deployment and CI/CD

```mermaid
flowchart LR
    PR["Pull request"] --> CI["GitHub Actions<br/>ruff · pytest + pgvector · evals (replay) · frontend build"]
    CI -->|green| M["merge to main"]
    PR --> PV["Vercel preview"]
    M --> PROD["Vercel production<br/>static site + FastAPI function"]
    PROD --> N[("Neon Postgres<br/>+ pgvector")]
```

One Vercel project serves both halves ([`vercel.json`](vercel.json)): `/api/*` goes to the FastAPI function in
`backend/`, and everything else to the Vite build in `frontend/`. Vercel's Git integration deploys `main` and
builds a preview for every pull request. Mark the CI checks as required in branch protection so only green
commits reach production.

**One-time database setup (Neon):**

The shop seed installs pgvector into the `public` schema (and moves it there if an earlier run put it
somewhere else), so no manual SQL is needed:

```bash
DATABASE_URL=<neon url> python scripts/seed_ask_demo.py
DATABASE_URL=<neon url> python scripts/seed_gtm_demo.py
cd backend && DATABASE_URL=<neon url> python -m app.catalog.approve --schema gtm
```

`/api/health` never touches the database, so an uptime monitor can poll it without keeping Neon awake.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | local Docker | PostgreSQL connection string (`postgresql://` is converted to the psycopg driver automatically; use the pooled one on Neon) |
| `ASK_AS_OF_DATE` | today | The data's "today". The demo uses `2026-10-13`, so "last month" means September 2026 |
| `ASK_LLM_PROVIDER` | `offline` | `offline` or `gemini`, for the shop dataset's SQL generator |
| `GEMINI_API_KEY` | none | Required for the `gtm` dataset, drafting and live eval recording |
| `ASK_EMBED_MODEL` | `gemini-embedding-001` | Embedding model (768 dimensions) |
| `ASK_MAX_ROWS` | `200` | Row cap per query |
| `ASK_STATEMENT_TIMEOUT_MS` | `5000` | Per-query timeout |
| `ASK_TEST_DATABASE_URL` | none | Turns on the Postgres integration tests |

## Project structure

```text
Text-to-SQL-Engine/
├── backend/
│   ├── app/
│   │   ├── main.py               FastAPI app, /api prefix
│   │   ├── api/ask.py            /ask, /glossary routes; routes by dataset
│   │   ├── ask/                  shop engine and shared infrastructure
│   │   │   ├── engine.py         detect → clarify → generate → guard → execute
│   │   │   ├── glossary.py       hand-reviewed ambiguous terms + governed defaults
│   │   │   ├── planner.py        offline SQL generator
│   │   │   ├── periods.py        "last month" → date range
│   │   │   ├── llm.py            Gemini client: JSON output, embeddings, backoff
│   │   │   ├── replay.py         record/replay cassette for evals
│   │   │   ├── sql_guard.py      single read-only statement check
│   │   │   ├── executor.py       read-only transaction, timeout, row cap
│   │   │   ├── schemas.py        Pydantic API + LLM models
│   │   │   └── config.py         settings from environment
│   │   └── catalog/              AI-drafted semantic catalog
│   │       ├── introspect.py     read-only schema + sample rows
│   │       ├── draft.py          CLI: draft glossary YAML
│   │       ├── approve.py        CLI: approve, sync, embed
│   │       ├── store.py          YAML merge rules + business_terms sync
│   │       ├── search.py         pgvector nearest-term search
│   │       ├── engine.py         retrieval → clarify / SQL → guard → execute
│   │       └── models.py         term, reading and entry models
│   ├── mcp_server.py             MCP server
│   └── tests/                    test_ask.py, test_catalog.py, test_mcp_server.py
├── frontend/src/                 App.tsx, components/Dock.tsx, pages/{Ask,Glossary,SampleData}.tsx
├── catalog/gtm.draft.yaml        drafted glossary: the human review surface
├── sql/                          schema.sql, gtm_schema.sql, catalog.sql
├── scripts/                      seed_ask_demo.py, seed_gtm_demo.py, eval_ask.py, eval_gtm.py
├── eval/                         cases.json, gtm_cases.json, gtm_cassette.json
├── docs/                         DESIGN.md, eval-results.md
├── .github/workflows/ci.yml      lint, tests, evals, frontend build
├── docker-compose.yml            pgvector/pgvector:pg16
└── vercel.json                   static site + API services
```

## Limitations and roadmap

- **Review quality bounds accuracy.** The GTM numbers above use `approve --all`, which skips the review that
  would have caught the ARR and pipeline gaps.
- **Offline planner coverage:** counts, revenue, AOV, rankings, and breakdowns by month, category, state and
  payment method. Anything else returns `unsupported` unless an LLM is configured.
- **One clarification round per question**, and choices aren't remembered across questions.
- **Single-tenant demo**, with fixed demo schemas.

**Next:** remember each user's preferred definitions, add a dedicated read-only database role for
multi-user deployments, and publish LLM-mode results for the shop dataset.

## Documentation

- [Evaluation results](docs/eval-results.md): per-question outcomes for both datasets
- [Design system](docs/DESIGN.md): tokens, liquid-glass components, dock, accessibility

## License

MIT © Anamala Girisha
