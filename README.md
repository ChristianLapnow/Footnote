# Footnote

Footnote is a web app for reading what public companies report to the U.S. Securities and
Exchange Commission (SEC). Type a ticker such as `AAPL`, pick one of the company's recent annual
(10-K) or quarterly (10-Q) reports, and read it one section at a time: Business, Risk Factors,
Management's Discussion and Analysis, and so on.

**Live demo:** <https://footnotewebf89b77f0.z14.web.core.windows.net>. Ten Chicago-area companies
are preloaded, for example `MCD`, `UAL` and `ABT`. The server sleeps while nobody is using it, so
the first search can take up to a minute; the database is stopped between demos to save money, and
the site cannot answer while it is.

The longer-term goal is to answer plain-English questions about a filing and cite the exact
passages each answer came from. The project is built in phases:

| Phase | What it adds | Status |
| --- | --- | --- |
| 1 | Search by ticker, download and store filings, read them by section | Done |
| 2 | Ask a question about a filing and see the source passages highlighted; compare Risk Factors between years or companies | Started: a question finds its passages. Written answers and the comparison are not built yet |
| 3 | Accounts, a watchlist, question history, and an evaluation set that scores answer quality | Planned |

Phase 1 stores an embedding (a vector that captures meaning) for every passage, so phase 2
searches by meaning without processing the filings again. The first part of phase 2 is in place:
type a question above a filing's text, and the five passages closest to it in meaning are listed
and marked in the text. That shows where to look. Nothing writes an answer yet.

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
    embed["Embedding provider<br/>OpenAI, Voyage or a built-in fake"]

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

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and an
[OpenAI API key](https://platform.openai.com/api-keys). To try the app without a key, see
[Embeddings](#embeddings) below.

1. Copy the settings template to a file named `.env`:

   ```powershell
   Copy-Item env.example .env
   ```

2. Open `.env` and set two values:

   - `SEC_CONTACT_EMAIL`: your own email address. The SEC requires every automated visitor to
     identify itself this way, and the app refuses to call the SEC without it.
   - `OPENAI_API_KEY`: your OpenAI key, used to embed the passages of each filing.

   `.env` is ignored by git, so neither value is ever committed.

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

Passages are embedded by OpenAI unless `EMBEDDING_PROVIDER` in `.env` says otherwise:

| `EMBEDDING_PROVIDER` | Key it needs | Notes |
| --- | --- | --- |
| `openai` (the default) | `OPENAI_API_KEY` | Uses `text-embedding-3-small` |
| `voyage` | `VOYAGE_API_KEY` | Uses `voyage-4-lite` |
| `fake` | none | No account and no cost. Its vectors carry no meaning, which is enough for reading filings. A question still gets five passages back, but they are picked at random |

If the chosen provider's key is missing, opening a filing fails with a message that names the
variable to set. After changing `.env`, run `docker compose up -d` so the API picks the change
up. Passages that are already stored keep the vectors they were given, and a filing cannot be
searched until [reprocess.py](backend/app/reprocess.py) has embedded it again with the new model.

Every setting is described in [env.example](env.example).

### Demo data

To have filings ready to read without waiting, preload ten well-known companies from the
Chicago area (McDonald's, United Airlines, Abbott, AbbVie, Mondelez, Motorola Solutions, CME
Group, ADM, Ulta Beauty and Hyatt):

```powershell
docker compose exec api python -m app.seed
```

[seed.py](backend/app/seed.py) is a scripted visitor. It calls the same API as the web app to
look up each ticker and to have the company's newest 10-K and newest 10-Q processed, one filing
at a time, and it prints a line per filing. Running it again skips whatever is already ready.
To preload other companies instead, name them: `python -m app.seed AAPL MSFT`.

After a change to how filings are split up, filings that were already processed still hold the old
text. [reprocess.py](backend/app/reprocess.py) splits and embeds them again from the saved copy of
each filing, without asking the SEC for anything and without using up the daily limit:

```bash
docker compose exec api python -m app.reprocess
```

The twenty filings count towards the daily cap of 25 (`MAX_INGESTS_PER_DAY`).

Nineteen of the twenty are split into the items the form prescribes. McDonald's annual report
is the exception, for the reason given under [Known limitations](#known-limitations).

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
| Container | The production API image builds. On `main` it is then published for deployment |

## Deploying to Azure

One script, [scripts/deploy-azure.ps1](scripts/deploy-azure.ps1), creates everything and deploys
the code. Each part runs on the cheapest Azure service that fits:

| Part | Where it runs | Why this one |
| --- | --- | --- |
| Web app | Storage account, static website | A few megabytes of files served over HTTPS for cents a month, in any region |
| API | Container Apps, consumption plan | Billed per second while it handles requests, and scales to zero when idle. No fixed fee, and the monthly free grant covers about 100 hours of this app running |
| Database | PostgreSQL flexible server, Burstable B1ms, 32 GB | The smallest size there is, and it supports pgvector. $0.017 an hour, about $12 a month, where no free allowance covers it |
| API image | GitHub Container Registry | Free for public images. Azure's own registry has a daily charge |

Prices are Azure's list prices for East US 2 in December 2026. New Azure accounts get 750 hours a
month of the B1ms database free for their first year.

Azure Static Web Apps is free and was the first choice for the web app. It exists in only five
regions, though, and an Azure for Students subscription may deploy to only about five regions of
its own, which usually do not overlap. A storage account works in every region.

### Steps

1. Sign in to Azure:

   ```powershell
   az login
   ```

2. Merge to `main`. The `Publish API image` job in CI pushes the API's container image to
   `ghcr.io/<your GitHub name>/footnote-api`, tagged with the commit id.

3. The first time only, make that package public so Azure can download it without a password:
   on GitHub, open your profile, then Packages, `footnote-api`, Package settings, Change
   visibility.

4. Run the script with your own contact email for the SEC:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\deploy-azure.ps1 -SecContactEmail you@example.com
   ```

   A first deployment asks for your OpenAI API key (your typing is hidden) and stores it as a
   secret of the Container App. The script prints the address of the web app and of the API when
   it finishes. The first run takes around ten minutes, most of it Azure creating the database
   server.

5. Preload the [demo data](#demo-data), so that visitors find filings ready to read. The script
   ends by printing this command with the API's real address:

   ```powershell
   docker compose exec api python -m app.seed --api-url https://footnote-api.example.azurecontainerapps.io
   ```

   It runs on your machine and talks to the live API, so it needs no database password. It uses
   20 of the 25 filings the live site processes in a day.

To deploy a newer version, merge it to `main`, wait for CI and run the same command. What already
exists is kept; only the API's image and the web app's files are replaced.

### What the script does

1. Reads which regions the subscription allows and uses the first, unless `-Location` names one.
2. Checks that the image is published and public, before creating anything.
3. Creates a resource group, `footnote-rg`, that holds everything else.
4. Creates the storage account and switches on static website hosting, which gives the web app
   its address.
5. Creates the PostgreSQL server with a random password, allows the pgvector extension on it and
   creates the `footnote` database.
6. Creates the Container App from the image, with at most one replica. The database address and
   the embedding key are stored as secrets, and only the web app's address is allowed to call
   the API from a browser.
7. Waits for `GET /health` to answer. The container applies the database migrations as it starts.
8. Builds the web app with the API's address and uploads it to the storage account.

| Option | What it is for |
| --- | --- |
| `-Location` | Use a region other than the first one the subscription allows |
| `-DatabaseLocation` | Put only the database elsewhere, when Azure refuses to create one in the main region. The server's name ends with its region, so a failed attempt in one region does not block the next |
| `-EmbeddingProvider` | `voyage` or `fake` instead of OpenAI, or `openai` again to replace the key. Left out, a later run keeps the current setting |

### Keeping the cost down

The database is the only part that costs money while nobody is using the app. Stop it between
demos. The script ends by printing this command with your server's real name, and Azure starts a
stopped server again after seven days:

```powershell
az postgres flexible-server stop --resource-group footnote-rg --name footnote-db-12345678-northcentralus
```

To delete everything the script created:

```powershell
az group delete --name footnote-rg
```

### What the cheap options cost in other ways

- The first request after a quiet spell waits several seconds while the API's container starts.
- For an address that exists only inside the React app, such as `/company/AAPL`, the storage
  account sends the app along with a "404 Not Found" status. Browsers show the page as normal,
  but a search engine would not index it.
- The database accepts connections from any Azure service, not only from this app. It is
  protected by a long random password and encryption in transit. Private networking would close
  that gap and costs more.
- Logs are not kept. `az containerapp logs show --name footnote-api --resource-group footnote-rg`
  shows them live.

## The API

| Request | What it does |
| --- | --- |
| `GET /health` | Reports whether the API and its database are up |
| `GET /companies/{ticker}` | Resolves a ticker to a company and lists its recent 10-K and 10-Q filings |
| `POST /filings/{id}/ingest` | Starts downloading and processing a filing; returns at once |
| `GET /filings/{id}` | A filing's details, status and list of sections |
| `GET /filings/{id}/sections/{section_id}` | The passages of one section, in reading order |
| `GET /filings/{id}/search?q=...` | The passages of one filing closest in meaning to a question, closest first. `limit` sets how many (5 unless given, 20 at most) |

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
    seed.py            preloads the demo companies through the API
    reprocess.py       splits stored filings again after the splitting code changes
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
    components/        the search box, the reader, the question box, the page frame
scripts/
  deploy-azure.ps1     creates the Azure resources and deploys to them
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
  `Embedder.embed(texts)`. Each provider's key comes from its own environment variable
  (`OPENAI_API_KEY`, `VOYAGE_API_KEY`), is never in the code, and is only ever sent to that
  provider.
- **A search measures every passage of the one filing.** The index over all vectors finds the
  nearest few dozen passages across every filing, and most of those belong to other filings. A
  filing has a few hundred passages, so the question is compared with each of them instead,
  which is exact and takes milliseconds.
- **A question is embedded as a question.** Voyage embeds a question differently from the
  passages it is matched against, so the embedder has a separate call for it. OpenAI treats both
  alike. A question is at most 500 characters, which also bounds what a search can cost.
- **A daily cap on new filings** (`MAX_INGESTS_PER_DAY`) keeps a public deployment from being
  used to hammer the SEC or run up an embedding bill.
- **Demo data goes in through the API, not into the database.** The seed script is an ordinary
  client, so seeded filings are processed exactly like a visitor's. The live database could not
  be reached from a laptop anyway: it accepts connections only from inside Azure, and its
  password exists only as an Azure secret.
- **Tests use the real database.** pgvector columns and PostgreSQL-specific upserts are part of
  what is being tested, so the tests run against PostgreSQL rather than a stand-in.

## Known limitations

- Amended filings (10-K/A, 10-Q/A) are not listed.
- For companies that file very often, the SEC's "recent filings" list goes back only about a
  year, so fewer reports are shown.
- Some filings do not use the standard "Item 1A" headings, and are shown as a single "Full
  document" section. McDonald's annual report is one: it has its own headings in its own order,
  with an index of the items at the back. Some large banks point to a separate annual report
  instead.
- A few companies print their financial statements after the signatures instead of under Item 8
  (Hyatt does). Those pages are shown under "Closing pages".
- Financial tables are flattened to text. The next section says what that limits.
- A paragraph that a page break splits in two in the original stays split.
- A line printed at the top of every page, such as the company's name, stays in the text.
- Ingest runs inside the API process. If the server restarts mid-ingest, the filing is marked
  `failed` and can be retried.

### Financial tables are flattened to text

Phase 1 does not store a table as a table. Each row becomes one line of text, and the lines are
then treated like any other paragraphs: packed into passages of about 1,500 characters and
embedded. A table like this one in a filing:

| | 2024 | 2023 |
| --- | --- | --- |
| Revenue | $1,100 | $1,000 |
| Cost of sales | (700) | (650) |
| Gain on sale of a business | | $40 |
| Net income | $120 | $95 |

is stored as these five lines:

```
2024 2023
Revenue | $1,100 | $1,000
Cost of sales | (700) | (650)
Gain on sale of a business $40
Net income | $120 | $95
```

Cells are joined with ` | ` when a row has three or more of them, and empty cells are dropped.
Every number in the filing stays readable and can be found as text. What is lost:

- **Which column a number belongs to.** The line for the gain no longer says that the $40 is
  from 2023. Any row with a blank cell has this problem, and so do headings that span several
  columns, such as "Three months ended" above two years.
- **The link between a number and its heading.** A long table, such as a balance sheet, fills
  several passages. Only the first has the row with the years and the note "in millions", so a
  later passage holds numbers without saying what they measure.
- **The layout.** The reader page shows rows of text rather than a grid. Columns are not lined
  up, and the indentation that showed which lines add up to a subtotal is gone.
- **Numbers as data.** They are stored as text, so nothing can be added up, compared across
  years or charted. The machine-readable labels (XBRL) that filings attach to each number are
  discarded with the rest of the markup.
- **Search by meaning.** The embedding of a row of numbers captures little of what the row is
  about, so table passages are harder to find than prose.

For phase 2 this means questions answered by prose ("what are the main risks?") should work
better than questions answered by one cell of a table ("what was net income in 2023?"). A figure
quoted from a table needs checking against the cited passage, and an answer may have to say
that the passages do not settle which year a number belongs to.

Fixing it means storing each table with its rows, columns and headings intact, or taking the
figures from the SEC's structured XBRL data instead of from the page. Neither is part of
phase 1.

Filings come straight from SEC EDGAR. Nothing in this app is investment advice.
