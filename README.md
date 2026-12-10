# Footnote

Footnote is a web app for reading what public companies report to the U.S. Securities and
Exchange Commission (SEC). Type a ticker such as `AAPL`, pick one of the company's recent annual
(10-K) or quarterly (10-Q) reports, and read it one section at a time: Business, Risk Factors,
Management's Discussion and Analysis, and so on.

The longer-term goal is to answer plain-English questions about a filing and cite the exact
passages each answer came from. The project is built in phases:

| Phase | What it adds | Status |
| --- | --- | --- |
| 1 | Search by ticker, download and store filings, read them by section | Done |
| 2 | Ask a question about a filing and see the source passages highlighted; compare Risk Factors between years or companies | Planned |
| 3 | Accounts, a watchlist, question history, and an evaluation set that scores answer quality | Planned |

Phase 1 already stores an embedding (a vector that captures meaning) for every passage, so
phase 2 can search by meaning without processing the filings again.

## How it fits together

```mermaid
flowchart LR
    reader(["Reader's browser"])

    subgraph app ["Footnote"]
        web["web<br/>React + TypeScript (Vite)"]
        api["api<br/>FastAPI"]
        db[("db<br/>PostgreSQL + pgvector")]
    end

    sec["SEC EDGAR<br/>sec.gov"]
    embed["Embedding provider<br/>Voyage, OpenAI or a built-in fake"]

    reader -->|loads the page| web
    reader -->|JSON over HTTP| api
    api -->|companies, filings,<br/>sections, passages| db
    api -->|throttled requests,<br/>each filing fetched once| sec
    api -->|passages in,<br/>vectors out| embed
```

The browser loads the web app, which then talks to the API directly. The API is the only part
that talks to the database, the SEC and the embedding provider.

### What happens when a filing is opened for the first time

```mermaid
flowchart LR
    html["Filing HTML<br/>from EDGAR"] --> paragraphs["Paragraphs<br/>html_text.py"]
    paragraphs --> sections["Sections<br/>sections.py"]
    sections --> passages["Passages<br/>passages.py"]
    passages --> vectors["Embeddings<br/>ai.py"]
    vectors --> stored[("PostgreSQL")]
```

1. The web app calls `POST /filings/{id}/ingest`. The API answers immediately and does the work
   in the background.
2. The API downloads the filing from EDGAR and saves the raw HTML in the database straight away,
   so the SEC is never asked for the same filing twice, even if a later step fails.
3. The HTML is reduced to the text a reader would see, split into the sections the form
   prescribes ("Item 1A. Risk Factors"), and each section is cut into passages of about 1,500
   characters.
4. Every passage is turned into a 1,024-number embedding and stored next to its text.
5. Meanwhile the web app asks `GET /filings/{id}` every two seconds and shows the filing when
   its status becomes `ready`.

A filing moves through these statuses: `listed` → `ingesting` → `ready`, or `failed` with a
reason and a button to try again.

## Run it on your machine

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and nothing else.

1. Copy the settings template to a file named `.env`:

   ```powershell
   Copy-Item env.example .env
   ```

2. Open `.env` and set `SEC_CONTACT_EMAIL` to your own email address. The SEC requires every
   automated visitor to identify itself this way, and the app refuses to call the SEC without it.
   `.env` is ignored by git, so it never leaves your machine.

3. Start everything:

   ```powershell
   docker compose up --build
   ```

4. Open <http://localhost:5173>.

| Service | Address | What it is |
| --- | --- | --- |
| `web` | <http://localhost:5173> | The React app, reloading as you edit |
| `api` | <http://localhost:8000> | The FastAPI server. Interactive docs are at <http://localhost:8000/docs> |
| `db` | `localhost:5432` | PostgreSQL 16 with the pgvector extension |

Database migrations run each time the `api` container starts. After adding a migration, run
`docker compose restart api`.

### Embeddings

Out of the box `EMBEDDING_PROVIDER=fake`, which needs no account and costs nothing. Its vectors
carry no meaning, which is fine for phase 1 because nothing searches them yet. To store real
embeddings, set these in `.env` and restart the API:

```
EMBEDDING_PROVIDER=voyage        # or openai
EMBEDDING_API_KEY=your-key-here
```

Every setting is described in [env.example](env.example).

## Tests and checks

With the containers running:

```powershell
docker compose exec api pytest
```

```powershell
docker compose exec web npm test
```

The backend tests use a real PostgreSQL database (`footnote_test`, created automatically) and a
fake SEC, so they never touch the network. The same checks run in GitHub Actions on every push
([ci.yml](.github/workflows/ci.yml)):

| Part | Checks |
| --- | --- |
| Backend | `ruff check`, `ruff format --check`, `mypy` (strict), `pytest` |
| Frontend | `oxlint`, `tsc`, `vitest`, production build |
| Container | The production API image builds |

## The API

| Request | What it does |
| --- | --- |
| `GET /health` | Reports whether the API and its database are up |
| `GET /companies/{ticker}` | Resolves a ticker to a company and lists its recent 10-K and 10-Q filings |
| `POST /filings/{id}/ingest` | Starts downloading and processing a filing; returns at once |
| `GET /filings/{id}` | A filing's details, status and list of sections |
| `GET /filings/{id}/sections/{section_id}` | The passages of one section, in reading order |

## The database

| Table | One row is | Notable columns |
| --- | --- | --- |
| `companies` | A company | `cik` (the SEC's company number), `tickers`, `filings_synced_at` |
| `filings` | One 10-K or 10-Q | `accession_number` (the SEC's filing id), `status`, `raw_html` |
| `sections` | One part of a filing | `item` ("Item 1A"), `title`, `position` |
| `passages` | A few paragraphs of a section | `text`, `embedding vector(1024)`, `embedding_model` |

The schema is created by the Alembic migrations in
[backend/alembic/versions](backend/alembic/versions).

## Where things are

```
backend/
  app/
    main.py            the FastAPI app: routes, CORS, error handling
    config.py          settings, read from environment variables
    models.py          the four database tables
    companies.py       ticker -> company -> list of filings
    ai.py              the one interface to embedding providers
    sec/               the EDGAR client and its request throttle
    ingest/            HTML -> paragraphs -> sections -> passages -> database
    routes/            one file per group of endpoints
  alembic/versions/    database migrations
  tests/               pytest tests, with a fake SEC
frontend/
  src/
    api.ts             every call to the backend
    format.ts          dates and labels as shown on the page
    pages/             the home, company, filing and not-found pages
    components/        the search box, the reader, the page frame
docker-compose.yml     the three local services
env.example            every setting, explained
```

## Decisions worth knowing about

- **The SEC's rules are built in.** Every request carries a User-Agent with a contact email read
  from `SEC_CONTACT_EMAIL`, requests are spaced out by a throttle (5 per second by default; the
  SEC allows 10), and each filing's HTML is cached in the database.
- **Company data is refreshed at most once a day.** A second search for the same ticker is
  answered from the database. If the SEC is down, the stored copy is served instead of an error.
- **Ingest runs in the background and the page polls.** Processing a filing takes longer than a
  web request should, so the API replies at once and the page checks back. One `UPDATE`
  statement claims a filing, so two visitors cannot start the same ingest twice.
- **One vector size for every provider.** The `embedding` column is `vector(1024)`, and each
  provider is asked for vectors of that size, so switching provider is a settings change. The
  model that produced each vector is stored beside it, because vectors from different models
  cannot be compared.
- **Providers sit behind one small interface.** The rest of the code only knows
  `Embedder.embed(texts)`. Keys come from environment variables and are never in the code.
- **A daily cap on new filings** (`MAX_INGESTS_PER_DAY`) keeps a public deployment from being
  used to hammer the SEC or run up an embedding bill.
- **Tests use the real database.** pgvector columns and PostgreSQL-specific upserts are part of
  what is being tested, so the tests run against PostgreSQL rather than a stand-in.

## Known limitations

- Amended filings (10-K/A, 10-Q/A) are not listed.
- For companies that file very often, the SEC's "recent filings" list goes back only about a
  year, so fewer reports are shown.
- Some filings, mostly from large banks, point to a separate annual report instead of following
  the standard item layout. These are shown as a single "Full document" section.
- Tables are flattened into rows of text (`Net sales | $1,100 | $1,000`); columns are not lined
  up.
- A paragraph that a page break splits in two in the original stays split.
- Ingest runs inside the API process. If the server restarts mid-ingest, the filing is marked
  `failed` and can be retried.

Filings come straight from SEC EDGAR. Nothing in this app is investment advice.
