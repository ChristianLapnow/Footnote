# Footnote

Footnote is a web app for reading what public companies report to the U.S. Securities and
Exchange Commission (SEC). Type a ticker such as `AAPL`, pick one of the company's recent annual
(10-K) or quarterly (10-Q) reports, and read it one section at a time: Business, Risk Factors,
Management's Discussion and Analysis, and so on.

**Live demo:** <https://footnotewebf89b77f0.z14.web.core.windows.net>. Ten Chicago-area companies
are preloaded, for example `MCD`, `UAL` and `ABT`. The server sleeps while nobody is using it, so
the first search can take up to a minute; the database is stopped between demos to save money, and
the site cannot answer while it is. **The live demo has phase 1 only:** search and reading. Asking
questions, both comparisons, accounts and the watchlist are in this repository but have not been
deployed yet, so for now they run on your own machine.

The goal is to answer plain-English questions about a filing and cite the exact passages each
answer came from. The project is built in phases:

| Phase | What it adds | Status |
| --- | --- | --- |
| 1 | Search by ticker, download and store filings, read them by section | Done |
| 2 | Ask a question about a filing and see the source passages highlighted; compare Risk Factors between years or companies | Done: a question gets a written answer that cites its passages, and Risk Factors can be compared between two years of one company or between two companies. A 42-question evaluation scores the search and the answers |
| 3 | Accounts, a watchlist and question history | Done: accounts, the watchlist and the question history |

Phase 1 stores an embedding (a vector that captures meaning) for every passage, so phase 2
searches by meaning without processing the filings again. The first part of phase 2 is in place:
type a question above a filing's text and a language model writes a short answer from the six
passages closest to the question. The model is told to put a numbered citation such as [1] after
every statement; clicking one opens the section and marks the passage it points to. An answer
without a single valid citation is never shown. When the model finds no answer in those passages,
the page says that the filing does not appear to answer the question.

Answering runs on free models on your own machine, through [Ollama](https://ollama.com). On a
public site it is meant to stay turned off, so that questions cannot run up a bill. The page then
shows "Asking questions is available in the local demo." in place of the question box.

The second part of phase 2 compares the Risk Factors of two annual reports of one company. On a
company's page, "Compare Risk Factors between years" lets you pick two years. The page lists the
risks that were added, dropped or reworded, biggest change first, with the two wordings side by
side and a link from each to its place in the filing. This is done in code, with no language
model, so it costs nothing, gives the same result every time and will work on the live demo too
once this version is deployed.

The third part compares the Risk Factors of two companies. From a company's page you name another
company and pick an annual report of each. The page lists the risks both describe, side by side,
and then the risks only one of them describes. This is done in code as well, with no language
model.

Phase 3 starts with accounts: a username and a password, no email address. Reading, asking and
comparing work without one, and will keep working without one. An account adds a watchlist: press
"Watch" on a company's page, and the home page lists the companies you watch with the newest report
of each. It also adds a history: a question asked while signed in is saved with its answer and its
sources, until it is deleted. Only the newest 100 are kept.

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
    embed["Embedding provider<br/>Ollama, OpenAI, Voyage or a built-in fake"]
    answer["Answering model<br/>Ollama, or a built-in fake"]

    reader -->|loads the page| web
    reader -->|JSON over HTTP| api
    api -->|companies, filings, sections,<br/>passages, accounts| db
    api -->|throttled requests,<br/>each filing fetched once| sec
    api -->|passages in,<br/>vectors out| embed
    api -->|question and six passages in,<br/>answer out| answer
```

The browser loads the web app, which then talks to the API directly. The API is the only part
that talks to the database, the SEC and the models. Comparing Risk Factors, between two years of
one company or between two companies, uses neither model: the API reads the stored text and
compares it in code.

### What happens when a question is asked

```mermaid
flowchart LR
    question["Question"] --> vector["Embedded<br/>ai.py"]
    vector --> closest["Six closest passages<br/>of this filing<br/>retrieval.py"]
    closest --> model["Model writes an answer<br/>from those passages only<br/>answering.py"]
    model --> check["Every citation checked<br/>in code"]
    check --> page["Answer with<br/>clickable citations"]
```

1. The web app calls `POST /filings/{id}/ask`. The question is counted against the daily limit
   and stored. For a signed-in reader it is only counted here: the words are saved with the answer.
2. The question is embedded by the same model that embedded the filing's passages, and the six
   passages of that filing closest to it are fetched.
3. The model is given the question and those six passages, numbered, and told to answer from them
   alone, to cite a passage number for every claim, and to say so when they do not hold the answer.
4. Code, not the model, then checks the answer: a citation to a source that was not given
   to the model is removed, and an answer left with no valid citation is replaced by "This filing does not
   appear to answer that question."
   One valid citation in the whole answer is enough to pass. Code does not check that every
   sentence has one, or that the passage supports the sentence.
5. The page shows the answer. Each [n] links to its passage in the filing's text. Under the
   answer, each source is previewed by the few lines of the passage that share the most words
   with the question and the answer ([excerpts.py](backend/app/excerpts.py)), not by its first
   lines.

One addition to step 3: when at least half of the six passages come from Risk Factors, the model
is also given the list of every risk's heading in that section, as a seventh source (a heading over
300 characters is cut, and shorter still if the list would pass 10,000 characters, so that every
risk is in it). The list is only added when the section has at least five risks. A question
such as "What are the main risks to the business?" cannot be answered from six passages out of
eighty, but each risk opens with a one-sentence heading, and all the headings together are short.

### What happens when two years are compared

```mermaid
flowchart LR
    two["Risk Factors<br/>of two annual reports"] --> risks["Split into risks<br/>at their headings"]
    risks --> match["Matched by<br/>shared wording"]
    match --> diff["Word-by-word<br/>difference"]
    diff --> rank["Biggest change<br/>first"]
```

Apart from one step that is done when a filing is stored, all of it is in
[compare.py](backend/app/compare.py), and none of it uses a model.

1. **Lines.** The section's passages are put back together into paragraphs. A line that a page
   repeats at its top or bottom is dropped.
2. **Risks.** A risk is a heading and the paragraphs under it. The stored text has no bold or
   italics left, so a heading is recognised by its wording: a short line of one or two sentences
   that stands above body text and does not open like a continuation ("In addition", "See").
   Some companies, Chevron for one, print the heading in bold at the start of the risk's first
   paragraph, with no line break after it. While a filing is stored, such a heading is given a
   line of its own ([sections.py](backend/app/ingest/sections.py)), in Risk Factors only, so it is
   then found like any other. On Chevron's annual report for 2025 the app found 3 risks before
   this was added and finds all 16 now. On Microsoft's newest annual report it went from 18 risks
   to 36. The report itself has 26: none of them were among the 18, and 23 are among the 36. The
   other 13 are sub-headings and paragraphs taken for a risk. [Known limitations](#known-limitations)
   has the count for four reports.

   The title of a group of risks, such as "Risks Related to Our Business", is not a risk and is
   left out. A title is a line of at most 100 characters that does not end like a sentence. It
   opens with "risk" or "risks", or ends with "risk", "risks" or "risk factors", or has "risk" or
   "risks" anywhere and is capitalised like a title. A line that ends with a comma or a semicolon
   is never one. The exact rule for capitals is under [Known limitations](#known-limitations).

   If fewer than two headings are found in either report, both are compared paragraph by
   paragraph.
3. **Matching.** Capitals, punctuation and figures are set aside, and each risk becomes its set
   of three-word runs. Two risks are the same risk when enough of those runs are shared, wherever
   the risk stands in the section. So a risk that moved, or had a few words edited, is matched to
   its earlier version and is not reported as new.
4. **Difference.** Each matched pair is compared word by word. The share of words added or
   removed says how much it changed.
5. **Order.** Added, dropped and changed risks come first, biggest change first. A risk with
   under 5% of its wording changed, and at most 40 words, is a "minor edit" and is listed apart.
   A risk where only figures or years changed counts as unchanged.

On United Airlines' reports for 2023 and 2025 this finds 1 risk added (share repurchases), 22
changed, 5 minor edits and 2 unchanged, in under a fifth of a second. The biggest change is the
risk about regional carriers, which lost a long paragraph on the pilot shortage.

### What happens when two companies are compared

```mermaid
flowchart LR
    reports["Risk Factors<br/>of two companies"] --> risks["Split into risks<br/>at their headings"]
    risks --> words["Scored by the<br/>words they share"]
    words --> pairs["Paired up,<br/>best score first"]
    pairs --> groups["Risks of both, and<br/>risks of only one"]
```

Two years of one company share whole sentences. Two companies do not; what they share is
vocabulary. So the matching is different, and it has a file of its own,
[compare_companies.py](backend/app/compare_companies.py). It uses no model either.

1. **Risks.** Each section is split into risks by the same code as above. The two comparisons
   differ on purpose in one thing. When a section has no headings to go by, the year comparison
   falls back to paragraphs for both years. Here only the company that lacks headings is compared
   by its paragraphs, and the page says so: one company writing without headings is no reason to
   cut up the other's risks. None of the companies loaded so far needs this, so only tests have
   shown it to work.
2. **Words.** Figures are dropped, and so are words of grammar and words every company uses about
   any risk, such as "material" and "operations". Words of one or two letters go too, except
   `AI`, `EU`, `UK` and `IP`. Plurals are turned into singulars.
3. **Scores.** Every risk of one company is scored against every risk of the other. A word counts
   for more the fewer risks in the two reports use it, and for somewhat more when a risk repeats
   it (the usual tf-idf weight). The score is the cosine of the two sets of weights: 0 for no
   word in common, 1 for the same words, each used equally often in both risks.
4. **Pairs.** Pairs that score at least 0.15 are taken from the best score down, each risk once. A
   risk left over is then added to the risk it is most like, if that pair also reaches 0.15,
   because one company may spend three risks on what another says in one.
5. **Groups.** The page shows the risks both describe, strongest match first, with up to six of
   the words each match rests on. Then come the risks only the first company describes, and then
   those only the second describes, in the order of the report. Each risk can be opened to
   read its text and links to its place in the filing.

On the newest annual reports of Chevron and Caterpillar this finds 7 matches, 9 risks only in
Chevron's and 23 only in Caterpillar's. The largest pair tried, Hyatt with 62 risks and Nike with
42, is compared in 0.058 seconds, and the whole request takes under 0.1 seconds, both measured on
a desktop PC.

The threshold of 0.15 was chosen by reading the matches in four pairs of reports: Abbott and
AbbVie, Mondelez and ADM, Microsoft and Nike, Chevron and Caterpillar. The matches were read and
judged by an AI model, not by a person, from the two headings, the shared words and, where those
did not settle it, the opening of the texts. No person has marked them by hand, so the counts of
wrong matches below are a model's judgement that nobody has checked:

- The four pairs make 65 matches. They were read twice, and both readings find one plainly wrong
  (Microsoft's data centers with Nike's factories). More share only part of their subject.
- At 0.12 there would be 103 matches. 40 of them are new pairs, about half of them wrong by the
  same kind of reading, and 2 of the 65 are gone. The price of 0.15 is that the correct ones among
  them are missed: Mondelez and ADM both fear not finding skilled workers, but that pair scores
  0.125, so the match is not made. A risk missed this way that matches nothing else is shown as
  described by one company only.
- Three other pairs played no part in the choice: Apple and Disney, United and Hyatt, Verizon and
  CME. They were read once, also by an AI model, which judged 4 of 46 matches wrong. So expect
  more mistakes on companies the threshold was not chosen on. That count was made before `AI` was
  added to the words that count. The three pairs have 45 matches now and were not read again.
- The figure to set beside 4 of 46 is 2 of 66, not 1 of 65. That is what the second reading found
  wrong in the first four pairs before `AI` counted. Adding it removed one of those two matches.

### What happens when a reader signs in

```mermaid
flowchart LR
    form["Username and<br/>password"] --> limit["Attempt counted,<br/>or refused<br/>attempts.py"]
    limit --> check["Password checked<br/>against its hash<br/>passwords.py"]
    check --> token["Random token made,<br/>its hash stored<br/>sessions.py"]
    token --> tab["Token kept by<br/>this browser tab<br/>account.ts"]
```

1. **Count.** Before the password is looked at, the attempt is written down. From one network
   address, ten wrong passwords for one name or fifty for any names are allowed in 15 minutes. After
   that the answer is "Too many wrong passwords", also for the right one. Somebody else's wrong
   passwords, from another address, never lock a reader out, and whoever is signed in stays signed in.
2. **Check.** The stored value is an Argon2id hash: it is slow to compute on purpose and cannot be
   turned back into the password. An unknown name gets the same answer as a wrong password, after the
   same amount of work, so signing in does not tell who has an account.
3. **Token.** The API answers with 32 random bytes as text. The database keeps only a hash of it, so
   somebody who read the table could not sign in with what is there. It is valid for 24 hours, and
   using the site does not make that longer.
4. **Use.** The page keeps the token in the tab's `sessionStorage` and sends it in an
   `Authorization` header, with requests about the account, the watchlist or the history, and with a
   question, so that the answer can be saved. Reading, searching and comparing are sent without it. When a page is loaded, it asks the API once whether the sign-in still counts, and
   forgets it if not.

Signing out deletes the stored hash. Changing the password ends every other sign-in of the account.
Deleting the account asks for the password and removes the username, the password's hash, the
watchlist, the saved questions and answers, every sign-in and the attempts counted for that name.
Questions asked while signed out are not linked to an account, so deleting one does not remove them.

### What happens when a reader watches a company

1. **Read.** For a signed-in reader, a company's page asks the API for the watchlist and then shows
   "Watch" or "Stop watching". Signed out, it shows a link to sign in that comes back to the page.
2. **Add.** The API locks the reader's own row in `users`, counts the companies on the list, and adds
   one if there are fewer than 50. The lock makes two requests of one reader take turns, so they
   cannot both take the last place. The table's key is the reader and the company together, so the
   database itself refuses to hold the same company twice.
3. **Show.** The home page lists the companies by name, each with the newest report Footnote has
   stored. That is one question to its own database. Neither the list nor the button asks the SEC for
   anything.

Every request finds the reader through the token, never through something the page sends along. So
there is no way to name somebody else's list.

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
   prescribes ("Item 1A. Risk Factors"), and each section is cut into passages of at most 1,500
   characters.
4. Every passage is turned into a 1,024-number embedding and stored next to its text.
5. Meanwhile the web app asks `GET /filings/{id}` every two seconds and shows the filing when
   its status becomes `ready`.

A filing moves through these statuses: `listed` → `ingesting` → `ready`, or `failed` with a
reason and a button to try again.

## Run it on your machine

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and
[Ollama](https://ollama.com/download), which runs the two models on your own machine. No account
with any service is needed, and nothing has to be paid. A graphics card with 8 GB of memory answers
a question in seconds; without one it still works, slowly.

Install Ollama, then download the models once (6.4 GB together):

```powershell
ollama pull bge-m3
```

```powershell
ollama pull qwen3:8b
```

1. Copy the settings template to a file named `.env`:

   ```powershell
   Copy-Item env.example .env
   ```

2. Open `.env` and set `SEC_CONTACT_EMAIL` to your own email address. The SEC requires every
   automated visitor to identify itself this way, and the app refuses to call the SEC without it.
   `.env` is ignored by git, so it is never committed.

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

### The models

Two models are used: one turns text into vectors (embeddings), the other writes answers. With
Docker Compose both come from Ollama unless `.env` says otherwise. The API runs in a container
and Ollama on your machine, so the API reaches it at `http://host.docker.internal:11434`
(`OLLAMA_URL`).

| `EMBEDDING_PROVIDER` | Key it needs | Notes |
| --- | --- | --- |
| `ollama` (the default with Docker Compose) | none | Uses `bge-m3`, which makes vectors of exactly the 1,024 numbers the database column holds. Free |
| `openai` (the default anywhere else) | `OPENAI_API_KEY` | Uses `text-embedding-3-small` |
| `voyage` | `VOYAGE_API_KEY` | Uses `voyage-4-lite` |
| `fake` | none | No account and no cost. Its vectors carry no meaning, which is enough for reading filings. A question still gets passages back, but they are picked at random |

If the chosen provider's key is missing, opening a filing fails with a message that names the
variable to set. After changing `.env`, run `docker compose up -d` so the API picks the change
up. Passages that are already stored keep the vectors they were given, and a filing cannot be
searched until [reprocess.py](backend/app/reprocess.py) has embedded it again with the new model.

| `ANSWER_PROVIDER` | Notes |
| --- | --- |
| `ollama` (the default with Docker Compose) | Uses `qwen3:8b`, a 5.2 GB model that fits a graphics card with 8 GB of memory. `ANSWER_MODEL` names another |
| `fake` | A canned answer quoting the first passage found. Enough to try the page without Ollama |
| `off` (the default anywhere else) | No question is answered or searched for, so no question is ever sent to an embedding provider either. The page says asking is available in the local demo. A deployment made with `deploy-azure.ps1` runs with this, because the script sets no other |

At most 100 questions are answered in any 24 hours (`MAX_QUESTIONS_PER_DAY`), counted across all
visitors.

Every setting is described in [env.example](env.example).

### Accounts on your machine

Docker Compose turns accounts on, so "Sign in" stands at the top right. Four settings are about them:

| Setting | What it does |
| --- | --- |
| `ACCOUNTS_ENABLED` | Whether readers can sign up and sign in. `true` with Docker Compose, `false` where nothing sets it |
| `IP_HASH_KEY` | The secret under which usernames and network addresses are hashed when attempts are counted. Docker Compose fills in one that is only good enough for your own machine. Without a key accounts do not work |
| `MAX_SIGNUPS_PER_DAY` | The most new accounts in any 24 hours, for the whole site. 20 unless set |
| `BEHIND_PROXY` | `true` on a server behind a proxy, such as Azure. The visitor's address is then read from the last entry of the `X-Forwarded-For` header, the one the proxy wrote itself |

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

The latest such change gives a bold risk heading at the start of a paragraph a line of its own. A
filing stored before it keeps its old Risk Factors text until this command is run.

The twenty filings count towards the daily cap of 25 (`MAX_INGESTS_PER_DAY`).

Nineteen of the twenty are split into the items the form prescribes. McDonald's annual report
is the exception, for the reason given under [Known limitations](#known-limitations).

### How good are the search and the answers?

[evaluate.py](backend/app/evaluate.py) puts the 42 questions in
[eval_questions.json](backend/app/eval_questions.json) to the newest annual reports of eight demo
companies. Eighteen questions are specific ("How could bad weather damage the business?"), nine
ask for a number, seven are broad ("What are the main risks to the business?") and eight cannot
be answered from a filing at all ("What will the share price be next year?"). Load the demo data
first, then:

```powershell
docker compose exec api python -m app.evaluate --local
```

Without `--local` only the search is scored. With it every question is also answered, by the
app's own answering code inside this process, so a run takes about eleven minutes and does not
use up the day's questions. (`--ask` asks through the site instead, and does.)

**Saving a run.** Add `--json` to keep every question's result in a file:

```powershell
docker compose exec api python -m app.evaluate --local --json /tmp/run.json --commit (git rev-parse HEAD)
```

- The file is written again after every question, so a run that is cut short keeps what it
  had. Such a file is marked as unfinished, and `--compare old.json new.json` refuses it.
- The file records what produced the run: the commit, whether files differed from it
  (`--uncommitted-changes yes` or `no`), the two models, the address of the API it searched
  through, the questions file and a hash of it. A questions file inside `backend/` is recorded
  by its path from there, and any other by its name only.
  There is no git inside the container, so the commit has to be passed in as above. Left out,
  it is recorded as unknown; the script never guesses it.
- It also records whether the list of risk headings was on or off and, for each answer, whether
  there was a list to give and whether it was given. Only `--local` can know these.
- A question the model server or the API fails on is an error, not a wrong answer. It is
  listed under "Could not be asked" and left out of every answer score, in the printed report
  and in the saved file alike. The search is still scored for it if the search worked. Rerun
  to get an answer for it. If no question gets an answer at all, the command exits with an
  error.
- `/tmp/run.json` is inside the container and goes when the container is recreated. To keep a
  run, copy it out: `docker compose cp api:/tmp/run.json $HOME\footnote-run.json`.
- `--compare` warns when the two runs did not use the same questions file, and says when one
  had the list of risk headings on and the other had it off.

A question passes only if it passes every check that applies to it:

- **Right part.** An answerable question is answered, and cites the part of the filing where
  the answer is.
- **Facts.** The answer states each expected fact, in any of the wordings listed for it.
- **Grounding.** A passage the answer cites contains that fact.
- **Coverage.** For a broad question, the answer mentions at least half of the themes a good
  answer should mention.
- **Refusal.** A question no filing can answer is turned down.

The result, with `bge-m3` for embeddings and `qwen3:8b` for answers, both running on a laptop.
"Before" was run on 24 December 2026 and "after" on 25 December 2026. "Before" is the answering
code without the list of risk headings; "after" is the code with it. Both used the same 42
questions, the same scoring and the same models, and neither had a question fail on a model
server error.

| Kind of question | Before (`4ebe6fc`) | After (`1af2db8`) |
| --- | --- | --- |
| Specific (18) | 15 | 15 |
| A number (9) | 8 | 8 |
| Broad (7) | 2 | 4 |
| Cannot be answered from a filing (8) | 8 | 8 |
| **All (42)** | **33 (79%)** | **35 (83%)** |

"Before" was run on the code of commit `7b6015b` with the one function that commit added
(the list of risk headings) switched off, which is the answering code of `4ebe6fc`; nothing
else under `backend/app` differs between the two. "After" is that function as it stands in
`1af2db8`, which includes a later fix: the first version of the list could drop the last few
risks of a long section, and the final one shortens headings instead. The files of these two runs
do not record their commit; it was noted by hand when each was started. They were made before runs
were kept in this repository, so they are not in `evaluation-results/`, and the two tables cannot be
checked against them.

| Measure | Before | After |
| --- | --- | --- |
| Right part of the filing found first | 29 of 34 (85%) | 29 of 34 (85%) |
| Right part among the first five passages (an answer is written from six) | 34 of 34 (100%) | 34 of 34 (100%) |
| Answers citing the right part | 32 of 34 (94%) | 32 of 34 (94%) |
| Answers stating every expected fact | 13 of 15 (87%) | 13 of 15 (87%) |
| Of those, every fact in a cited passage | 13 of 13 | 13 of 13 |
| Broad questions: expected themes covered, on average | 33% | 43% |
| Unanswerable questions turned down | 8 of 8 | 8 of 8 |

What changed, and how much it shows:

- Two questions went from wrong to right, both "What are the main risks to the business?": on
  United (2 of 7 themes before, 5 of 7 after, now naming fuel prices, labour and aircraft
  suppliers) and on AbbVie (3 of 7 before, 5 of 7 after). No question went from right to wrong.
- **Two questions out of 42 is too few to prove a general improvement.** What the numbers do
  support is narrower: the change helped on both questions of the kind it was built for in
  this set, and did not change the result of the other 40 (two of them now cite one more Risk
  Factors passage).
- **Broad questions are still weak: 4 of 7 pass, and an answer covers 43% of the expected
  themes on average.** The three that fail are about other sections, which the list of risk
  headings does not touch.

The seven questions that still fail:

| Company | Question | What went wrong |
| --- | --- | --- |
| CME | On which stock exchange can I buy the shares? | Cites Item 7, not Item 5 |
| Abbott | How much would a big swing in foreign currencies change results? | Cites Items 1A and 8, not Item 7A or 7 |
| CME | How many contracts trade on an average day? | The one accepted wording, "28.1" (million), is not in the answer |
| Mondelez | Which firm audits the company, and since when? | Names the firm, not the year |
| Abbott | What were the main reasons results changed this year? | 3 of 7 themes |
| ADM | What were the main reasons results changed this year? | 1 of 7 themes |
| Ulta | What is the company's plan for growing the business? | 0 of 7 themes |

Two other ways of helping broad questions were tried and dropped: giving the model ten passages
instead of six did not help, and choosing more varied passages made questions about numbers
worse. Both were measured with an earlier, looser version of the scoring and their output was
not kept, so no scores are given for them here.

**The same 42 questions again, on another computer.** On 28 December 2026 the questions were run
twice more, with the same two models, on a desktop PC with an NVIDIA RTX 3070. One run is on
`4945cd1`, the code before the fix for bold risk headings and before the comparison of two
companies. The other is on `3639350`, the code with both. The table above, made on a laptop, is
kept as it was published. No question failed with a model error in either new run.

| Kind of question | Before the fix (`4945cd1`) | Made after the fix (`3639350`) |
| --- | --- | --- |
| Specific (18) | 14 | 14 |
| A number (9) | 8 | 8 |
| Broad (7) | 4 | 4 |
| Cannot be answered from a filing (8) | 8 | 8 |
| **All (42)** | **34 (81%)** | **34 (81%)** |

- **The score is one lower than the 35 published above.** The seven questions listed there fail
  here too. The eighth is about Motorola Solutions: "What are the company's main lines of
  business, and what does each one sell?" The answer cites Items 8 and 7, not Item 1, where the
  business is described.
- **One of the eight is a right answer that is scored as wrong.** Asked how many contracts CME
  trades on an average day, both new runs answer "28,129 thousand", which is the right figure,
  and cite the passage that gives it. The only wording the evaluation accepts is "28.1" (million), so
  it counts as a miss and the score stays 34. The question and the scoring were left as they are.
- The two new runs agree word for word in all 42 answers. So the fix and the comparison of two
  companies changed nothing for these questions. That was to be expected: in the reports of these
  eight companies the fix changes no stored text and no risk heading.
- Why the laptop and the desktop differ was not investigated. The numbers show only where the
  difference is. The search did as well as before: it found the right part first for 29 of 34
  questions, and among the first five passages for all 34. But 31 of 34 answers cite the right
  part, against 32 on the laptop.

Both saved runs are in `evaluation-results/42-questions/`.

**A test on companies the list of risk headings has not seen.** The result is given after the
plan and its limits. The list was developed on the 42 questions above, so they cannot show whether it helps elsewhere.
This test asks "What are the main risks to the business?" about the newest annual report of six
other companies: Microsoft, Chevron, Caterpillar, Verizon, Nike and Disney. The questions are in
`backend/app/eval_questions_unseen.json`, apart from the 42, whose scores they do not touch.
What is written here was fixed before any model answered them:

- Two runs on the same commit, one with `--without-risk-headings` and one without it. Nothing
  else differs.
- The main measure is the share of expected themes an answer covers, averaged over the six
  questions, off against on. How many of the six pass is secondary: six is too few for passes
  to say much.
- All six are reported, with the result whatever it is. The main measure is the average over
  all six. Some answers get no list either way: when the app cannot tell a filing's risks
  apart, or when fewer than half the passages found for the question are from Risk Factors.
  Their two runs get the same input. The saved runs say for each answer whether there was a
  list, and the average over only the companies that did get one is reported as well, worked
  out by hand from the saved per-question figures.
- Chevron is known in advance to be such a filing: its risk headings run straight on into the
  text, the app finds 3 where it needs at least 5, and so Chevron gets no list. It stays in the
  test, because leaving it out would hide a real limit of the feature.
- "Got the list" means the saved "on" run says `risk_headings_given: true` for that question.
  The group is fixed by that record, not chosen afterwards.
- The themes, the prompt and the code do not change once an answer has been seen. If any
  question fails with a model error, all six are run again with the same setting, both files
  are kept, and the report says so.
- How to read the result: each question has seven themes, so one theme more or less moves the
  six-company average by about 2.4 points. A small change means very little. And if both runs
  score near the top, the test could not tell them apart, which is not the same as the list
  making no difference.
- The filings are not reloaded or reprocessed between the two runs. They are these annual
  reports, by SEC accession number:

  | Company | Filed | Fiscal year end | Accession number |
  |---|---|---|---|
  | Microsoft | 2026-07-29 | 2026-06-30 | 0001193125-26-323660 |
  | Chevron | 2026-02-24 | 2025-12-31 | 0000093410-26-000078 |
  | Caterpillar | 2026-02-13 | 2025-12-31 | 0000018230-26-000008 |
  | Verizon | 2026-02-17 | 2025-12-31 | 0000732712-26-000007 |
  | Nike | 2026-07-15 | 2026-05-31 | 0000320187-26-000088 |
  | Disney | 2026-11-17 | 2026-10-03 | 0001744489-26-000066 |

The commands, from the folder with `docker-compose.yml`. The six companies are not among the
demo companies, so they are loaded first:

```powershell
docker compose exec api python -m app.seed MSFT CVX CAT VZ NKE DIS
docker compose exec api python -m app.evaluate --local --questions app/eval_questions_unseen.json --without-risk-headings --json /tmp/unseen-off.json --commit (git rev-parse HEAD)
docker compose exec api python -m app.evaluate --local --questions app/eval_questions_unseen.json --json /tmp/unseen-on.json --commit (git rev-parse HEAD)
docker compose exec api python -m app.evaluate --compare /tmp/unseen-off.json /tmp/unseen-on.json
```

Its limits, known in advance:

- Six questions, about six large, well-known companies that were picked by hand, not at
  random, one each from software, oil and gas, machinery, telecoms, clothing and media.
- The expected themes were drafted by an AI model reading each Risk Factors section, then
  checked against the filing's own risk headings and approved by a person. No analyst wrote
  them.
- The themes were chosen from what each filing stresses, and its headings are where it says
  that. An answer that repeats headings may therefore match the themes more easily than a
  good answer in its own words would.
- One sentence can count for two themes. The clearest case is Microsoft: "competition law"
  counts for regulation, and also for competition, because "compet" finds it.

The result, from two runs on commit `f11a08c` with bge-m3 and qwen3:8b. No question failed with
a model error. Expected themes covered, of seven:

| Company | List off | List on | Got the list | Themes gained with the list |
|---|---|---|---|---|
| Microsoft | 3 | 3 | yes | none |
| Chevron | 4 | 4 | no | none |
| Caterpillar | 2 | 3 | yes | supply chain |
| Verizon | 3 | 3 | yes | none |
| Nike | 0 | 3 | yes | competition; manufacturers and supply chain; technology and privacy |
| Disney | 4 | 7 | yes | streaming; competition; renewing contracts |

With the list, answers covered 23 of 42 expected themes, against 16 without it (55% and 38% on
average). Over the five companies that got the list it is 19 of 35 against 12 (54% and 34%).
Three of those five gained themes, two stayed the same, and none lost any. Six of the seven
gained themes came from Nike and Disney. The same two of six questions passed both times,
Chevron's and Disney's. This is only six questions: too small to prove a general improvement.
And the test cannot tell a better answer from one that repeats the filing's headings:

- All three of Disney's gains, and Caterpillar's one, are in sentences that cite the list of
  headings as their source. Disney's answer ends with a run of ten short risks, all cited to it.
- Two of Nike's three gains (manufacturers and supply chain; technology and privacy) are in
  parts of the answer that cite ordinary passages. The third (competition) cites source [5].
  A saved citation records only a passage's id, and the list of headings is saved under the id
  of the section's first passage, so the file cannot rule out that [5] was the list. Either
  way, the list was in front of the model and the answer changed.
- Nike's answer without the list scored 0 of 7. It named store leases, digital platforms,
  "global trade and business abroad", compliance and new investments. The trade remark may have
  meant the tariffs theme, whose wordings ("tariff", "trade polic" and others) do not find it.
  The themes were not changed and nothing was rescored.
- Chevron got no list, as expected, and its two answers covered the same four themes.

One departure from the plan. The first run without the list printed its scores but saved no
file, because the command gave a path the program could not write to. That was a mistake in the
command, not a model error. The run was repeated with the same setting and nothing else
changed. Both gave the same score for every company; the first run's answers were not kept, so
whether the words matched is not known. The saved runs were made with `--uncommitted-changes no`
added to the commands above, which is why they record that no file differed from the commit. The
two saved runs and the first run's printout are in `evaluation-results/unseen-companies/` (in the
printout, the name of a local folder is replaced, and the first line, naming the commit, was
added by hand).

**The same test, made after the fix.** What is said above about Chevron, that the app finds 3
risks and gives it no list, was true of commit `f11a08c`. Bold risk headings have since been given
a line of their own, and the app now finds 16. So the test was run again on 28 December 2026, on
commit `3639350`, on the desktop PC. The questions, the themes, the scoring and the two models are
the same, and the commands are the ones above with `--uncommitted-changes no`. No question failed
with a model error. Expected themes covered, of seven:

| Company | List off | List on | Got the list | Themes gained with the list |
|---|---|---|---|---|
| Microsoft | 3 | 3 | yes | none |
| Chevron | 4 | 4 | yes | none |
| Caterpillar | 2 | 5 | yes | cyclical demand; supply chain; environmental and climate regulation |
| Verizon | 3 | 3 | yes | none |
| Nike | 1 | 3 | yes | competition; technology and privacy |
| Disney | 4 | 6 | yes | competition; renewing contracts |

With the list, answers covered 24 of 42 expected themes, against 17 without it (57% and 40% on
average). Three companies gained themes, three stayed the same, and none lost any. Three of the six
questions passed with the list (Chevron, Caterpillar and Disney) and two without it (Chevron and
Disney).

- All six companies now get the list, Chevron included. In this run it did not change Chevron's
  score: the answers with and without it cover the same four themes. In Microsoft's report
  the app now finds 36 risks, not 18, and the score stayed at 3 of 7 with the list and without it.
- The totals are one theme higher than the published ones, both with the list and without it. With
  the list, Caterpillar covered two themes more than in the published run (5, not 3) and Disney
  one fewer (6, not 7: streaming is missing). Without the list, Nike covered one theme where it
  had covered none.
- These differences prove nothing about the fix, because three things changed at once: the code,
  the stored text of Chevron and Microsoft, and the computer.
- The limits given above still hold. Six questions are too few to prove a general improvement, and
  the test cannot tell a better answer from one that repeats the filing's headings. Both of
  Disney's gains, and Caterpillar's on supply chain and on regulation, are in sentences that cite
  the list. Caterpillar's third gain (cyclical demand) and Nike's on technology and privacy cite
  ordinary passages. For Nike's gain on competition the file cannot rule out that its source was
  the list.

Both saved runs are in `evaluation-results/unseen-companies-after-the-fix/`.

What this evaluation cannot tell you:

- Whether the list of risk headings helps in general. It was developed and measured on the 42
  questions, where only two ask for the main risks, United's and AbbVie's, and those are the two
  that flipped. Outside them it has been tried on six companies, once each, as described above.
  The run made after the fix tried it once more, on the same six.
- It matches wordings. An answer can say the right thing in words that are not listed and fail,
  or use a listed word without really covering the theme. Nobody has marked the answers by hand.
- The expected facts are the figures of the reports for fiscal year 2025. The script picks each
  company's newest processed annual report, so once a newer report is loaded those questions
  will fail until the expected facts are updated.
- How much a total moves from one run to the next was not measured. The model runs at
  temperature 0 and the 40 questions that did not flip gave the same result in both runs, but
  one run each is all there is. Since then, two runs on one computer gave the same 42 answers word
  for word, and their score differed in one question from the run on another computer.
- The two runs above were made before the script counted errors apart (see "Saving a run"
  above). Then, a question the model server failed on was printed as a wrong answer and saved
  as failed, while the saved summary numbers left it out. Neither run had such an error, so
  its numbers are the same either way. This is about the two published runs, `4ebe6fc` and
  `1af2db8`; the later runs count errors apart, and had none.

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

Accounts stay off on Azure. The script does not turn them on, because public sign-up should be a
decision of its own. To turn them on, first deploy a version that has them. Then store a random
secret, which this command makes in the running container on your machine:

```powershell
az containerapp secret set --name footnote-api --resource-group footnote-rg --secrets "ip-hash-key=$(docker compose exec -T api python -c 'import secrets; print(secrets.token_hex(32))')"
```

And turn accounts on with it. The script has set `BEHIND_PROXY` already.

```powershell
az containerapp update --name footnote-api --resource-group footnote-rg --set-env-vars ACCOUNTS_ENABLED=true IP_HASH_KEY=secretref:ip-hash-key
```

These two commands have not been tried on the live site.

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
| `GET /health` | Reports whether the API and its database are up, and whether `accounts` are switched `on` or `off`. Switched on without `IP_HASH_KEY`, they still answer 503 |
| `GET /companies` | Lists the companies that have a filing ready to read, for the home page to suggest |
| `GET /companies/{ticker}` | Resolves a ticker to a company and lists its recent 10-K and 10-Q filings |
| `POST /filings/{id}/ingest` | Starts downloading and processing a filing; returns at once |
| `GET /filings/{id}` | A filing's details, status and list of sections |
| `GET /filings/{id}/sections/{section_id}` | The passages of one section, in reading order |
| `POST /filings/{id}/ask` | Body `{"question": "..."}`. Returns `answered`, the `answer` with [n] markers, and one `citation` per marker with the passage's id, section, text and the `excerpt` to preview. A citation of the list of risk headings carries the list as its text and the id of the section's first passage. 429 when the day's questions are used up, 503 where asking is turned off |
| `GET /compare/risk-factors?older={id}&newer={id}` | Compares the Risk Factors of two annual reports of one company. Returns the risks as `added`, `removed`, `changed`, `minor` or `unchanged`, biggest change first, each with both texts, the word-by-word changes and the share of wording that changed. The two ids may come in either order. 404 for an unknown filing, 400 for the same report twice or for reports that are not two annual reports of one company, 409 when a report is not processed yet or has no Risk Factors section |
| `GET /compare/risk-factors/companies?first={id}&second={id}` | Compares the Risk Factors of annual reports of two companies. Returns `shared` (pairs of risks, strongest match first, each with both texts, a `score` and the `shared_words`), `only_first` and `only_second`, a `summary` with the three counts, and for each company whether headings were found. The report given as `first` is answered as `first`. 404 for an unknown filing, 400 for the same report twice, for a report that is not an annual report or for two reports of one company, 409 when a report is not processed yet or has no Risk Factors section |
| `GET /filings/{id}/search?q=...` | The passages of one filing closest in meaning to a question, closest first. `limit` sets how many (5 unless given, 20 at most). 503 where asking is turned off |
| `POST /account` | Body `{"username": "...", "password": "..."}`. Makes an account and signs in to it. Returns the `username`, the `token` and `expires_at`. 400 with the reason when the name or the password is refused, 409 when the name is taken, 429 when the day's new accounts are used up |
| `POST /session` | The same body and the same answer, for an account that exists. 401 for a wrong name or password, 429 after too many wrong ones |
| `DELETE /session` | Signs out. Needs the token, like the six below |
| `GET /account` | The `username` and `created_at` |
| `POST /account/password` | Body `{"password": "...", "new_password": "..."}`. Changes the password and ends every other sign-in. 400 with the reason when the new password is refused, 403 when the current one is wrong, 429 after too many wrong ones |
| `POST /account/delete` | Body `{"password": "..."}`. Deletes the account. 403 when the password is wrong, 429 after too many wrong ones |
| `GET /watchlist` | The companies the reader watches, by name, each with its `cik`, `tickers`, `added_at` and `latest_filing`, the newest report stored, or null when there is none |
| `PUT /watchlist/{cik}` | Watches a company. Doing it twice changes nothing. 404 when Footnote does not know the company, 409 when 50 are watched already |
| `DELETE /watchlist/{cik}` | Stops watching it. Doing it twice, or for a company that was never watched, is fine too |

The token goes in a header: `Authorization: Bearer <token>`. Without a valid one, a request that needs
it gets 401. The account and watchlist requests answer 503 where accounts are turned off, and the
four that take a password also when too many passwords are being checked at once. If an account changes while a
request is checking its password, that request is refused: with 401 or 403, as if the password were
wrong, or with 409, which asks to try again, if the stored hash was made with older settings.

An account request with a missing field gets 400. Every answer about an account or a watchlist carries
`Cache-Control: no-store`, refusals too, which tells browsers not to keep a copy. The few
answers that come without it say nothing about a reader, such as an error the code did not expect or
the answer to an address that does not exist.

A request that says it is larger than 64 KB is refused with 413 before anything is done, whatever it
asks for. One that does not say its size is refused once more than that has been read. For a request
that needs no body, such as the one to process a filing, the server reads none, so it is not refused.

## The database

| Table | One row is | Notable columns |
| --- | --- | --- |
| `companies` | A company | `cik` (the SEC's company number), `tickers`, `filings_synced_at` |
| `filings` | One 10-K or 10-Q | `accession_number` (the SEC's filing id), `status`, `raw_html` |
| `sections` | One part of a filing | `item` ("Item 1A"), `title`, `position` |
| `passages` | A few paragraphs of a section | `text`, `embedding vector(1024)`, `embedding_model` |
| `questions` | A question a reader asked | `filing_id`, `text`, `asked_at` (what the daily limit counts) |
| `users` | An account | `username` (in small letters), `password_hash` |
| `sessions` | One sign-in | `user_id`, `token_hash`, `expires_at` |
| `watched_companies` | A company on a reader's watchlist | `user_id` and `company_id` (together the key), `added_at` |
| `account_attempts` | A password that was tried and not found right, or an account that was made. Deleted after a day, at the next password check or server start | `kind`, `name_hash`, `address_hash`, `at` |

The schema is created by the Alembic migrations in
[backend/alembic/versions](backend/alembic/versions).

## Where things are

```
backend/
  app/
    main.py            the FastAPI app: routes, CORS, error handling
    config.py          settings, read from environment variables
    models.py          the ten database tables
    companies.py       ticker -> company -> list of filings
    ai.py              the one interface to embedding providers
    retrieval.py       the passages of a filing closest to a question
    answering.py       the one interface to answering models, the prompt, the citation check
    asking.py          one question, start to finish: passages, model, citation check
    excerpts.py        which lines of a passage to preview under an answer
    compare.py         splits Risk Factors into risks and compares two years, in code
    compare_companies.py  compares the Risk Factors of two companies, in code
    evaluate.py        scores the search and the answers on 42 questions
    seed.py            preloads the demo companies through the API
    reprocess.py       splits stored filings again after the splitting code changes
    passwords.py       which passwords are accepted, and how they are hashed
    sessions.py        sign-ins: tokens, their hashes, when they end
    attempts.py        the limits on wrong passwords and new accounts
    watchlist.py       the companies a reader watches
    body_limit.py      how large a request may be
    client_address.py  which network address a request comes from
    sec/               the EDGAR client and its request throttle
    ingest/            HTML -> paragraphs -> sections -> passages -> database
    routes/            one file per group of endpoints, and what the private ones share (private.py)
  alembic/versions/    database migrations
  tests/               pytest tests, with a fake SEC
    test_compare_companies.py  the matching of two companies' risks
frontend/
  src/
    api.ts             every call to the backend
    account.ts         who is signed in on this tab, and the token
    format.ts          dates and labels as shown on the page
    blocks.ts          turns stored lines back into paragraphs, headings and tables
    reports.ts         what the two comparison pages share about annual reports
    pages/             the home, company, filing, comparison, account and not-found pages
      CompareCompaniesPage.tsx  the comparison of two companies
    components/        the search box, the reader, the question box, the account form, the watchlist, the page frame
evaluation-results/    saved runs of the evaluation
  42-questions/        the 42 questions, before and after the fix for bold headings
  unseen-companies/    the test on unseen companies, as first published
  unseen-companies-after-the-fix/  the same test, made after the fix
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
- **The model writes; code decides what is shown.** A language model can cite a passage it was
  never given. So the citations are checked in code after the model has finished: a marker that
  does not point to one of the sources the model was given is removed, and an answer with no valid
  citation left is not shown at all. An answer on the page therefore always points to real text
  of the filing that the reader can open and check.
- **Filing text is data, never instructions.** A filing could contain a sentence such as "ignore
  your instructions". Passages are sent to the model inside marked blocks, with `<` and `>`
  escaped so a passage cannot close its own block, and the model is told that nothing inside a
  block is an instruction. The answer is shown as plain text, and links are built from ids in the
  database, never from what the model wrote.
- **Two companies' risks are matched by the words they share.** No model and no paid service is
  involved, so a comparison is free and the same two reports always give the same result. It can
  also be explained: the page shows the words each match rests on. The price is that two risks
  that say the same thing in different words are not matched.
- **A bold heading is kept as a position, not as formatting.** While the HTML is read, a paragraph
  that opens with its heading in bold remembers one number: where the heading ends. Risk Factors
  uses it to put the heading on a line of its own, and then it is gone. The database still holds
  plain text, and no other section is stored any differently.
- **Answering is off unless a server is told otherwise.** `ANSWER_PROVIDER` defaults to `off` in
  the code and to `ollama` only in Docker Compose. A deployment that forgets the setting answers
  nothing, instead of calling a model somebody pays for.
- **A daily cap on questions** (`MAX_QUESTIONS_PER_DAY`). Questions arriving at the same moment
  take turns at the counter (a PostgreSQL advisory lock), so the cap cannot be slipped past.
- **A daily cap on new filings** (`MAX_INGESTS_PER_DAY`) keeps a public deployment from being
  used to hammer the SEC or run up an embedding bill.
- **A token in the tab, not a cookie.** The page and the API are deployed on two different sites. A
  cookie set by the API would be a third-party cookie there, and browsers block those by default or
  let readers block them. So the page keeps a token and sends it itself. That has one advantage: a
  browser never adds the token to a request by itself, so another site cannot make a signed-in
  reader's browser change anything (CSRF). It also has a real weakness: a script that got into the page could
  read the token and use it for up to 24 hours. An `HttpOnly` cookie cannot be read by a script. The
  better fix in the long run is to serve the page and the API from one address and to use such a cookie.
- **The built page only runs its own scripts.** Because of that weakness, the production build
  carries a content security policy: scripts, styles and fonts only from the site itself, no scripts
  written into the page, and requests only to the API. A storage account cannot send the policy as a
  header, so it is a tag in the page. In that form it cannot forbid other sites to show this
  one in a frame. It does not help against a harmful package that is built into the page itself, and
  the development page has no policy at all.
- **Passwords have a length, not a recipe.** At least 15 characters, as NIST asks for where a password
  is all there is, at most 128, and no rules about capitals or symbols. It needs five different
  characters, may not contain the username or the site's name, and may not be on a short list of
  common ones.
- **No more than two passwords are hashed at once.** Each takes 19 MiB of memory and two
  passes, the minimum configuration OWASP names, and the public server has 1 GB. Others wait up to
  ten seconds and are then told that the server is busy. That does not count as a wrong password.
- **Accounts are off unless a server turns them on**, like answering, so that a deployment never
  opens public sign-up by accident.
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
- Financial tables are flattened to text. The next section says what that limits. Under every
  answer the page says: "Tables in filings are stored as plain text, so check any number against
  the cited passage."
- An answer is written from six passages, so a question whose answer is spread over a whole
  section gets a partial answer. Broad questions about risk are helped by the list of risk
  headings; broad questions about other sections ("What were the main reasons results changed
  this year?") are not, and the evaluation shows it.
- **The list of risks is not exact.** Bold type only decides where a heading at the start of a
  paragraph ends. Which lines are headings is still told from their wording, so a sub-heading or a
  paragraph can be taken for a risk, and a real risk can be missed. A missed risk is counted as
  part of the risk before it, or lost with the introduction if there is none before it. When a
  sub-heading follows the missed heading, only the heading goes that way, and the text is listed
  under the sub-heading as if that were the risk. In four of the newest annual reports the real
  headings were counted from how the report prints them. An AI model did the counting, and no
  person has checked it:

  | Report | Real risks | Found | Missed | Taken for a risk, but not one |
  | --- | --- | --- | --- | --- |
  | Chevron | 16 | 16 | 0 | 0 |
  | United | 30 | 30 | 0 | 1 |
  | CME | 28 | 22 | 6 | 3 |
  | Microsoft | 26 | 23 | 3 | 13 |

  The usual reasons for a missed heading: it has more than 500 characters or more than two
  sentences, it opens like a continuation ("As a financial services provider"), or it stands right
  above a sub-heading, as Microsoft's three do. Between two years, a paragraph taken for a risk is
  matched to the same paragraph in the other year, so it does not show up as a new risk. In the
  comparison of two companies it is matched or listed like any other risk. In a few filings a
  closing note ("Cautionary statement regarding forward-looking statements") is listed as a last
  risk.
- A bold heading at the start of its paragraph is not found when a dash or no space follows it,
  when its text starts with a figure or a small letter, when it is only in italics, when it stands
  inside a table, or when a style sheet makes it bold. The opposite mistake is possible too: a
  company name with only its first word in bold is cut after that word.
- A risk's own heading is left out as if it were the title of a group when it has at most 100
  characters, does not end with a full stop, `!` or `?`, and passes one of two tests. It opens or
  ends with the word risk ("Risk of war may hurt us"), or it has the word anywhere and is
  capitalised like a title ("Cybersecurity Risks Could Harm Our Business"): the word itself has a
  capital, and no word of five letters or more is in small letters. The text under such a heading
  is then counted as part of the risk before it, or lost with the introduction if there is none
  before it. A short list item or lead-in that passes the same tests, such as "We are subject to
  the following risks:", is dropped from the compared text. The opposite happens too: a group
  title written like a sentence, with the word in the middle ("Operational risks related to our
  business"), is not recognised as one.
- "How much changed" counts words. A paragraph moved to another place inside the same risk
  counts as removed and added, though no wording changed. A risk where only figures changed
  ("$1 billion" to "$3 billion") is listed as unchanged. A new sentence of up to 40 words in a
  long risk is a minor edit, which the page hides until "Minor edits" is ticked.
- A link from either comparison opens the passage in which the risk starts. A passage is up to
  1,500 characters, so it may begin with the end of the risk before.
- Three or more short table rows of the same shape inside Risk Factors are taken for a line a
  page repeats, and left out of both comparisons.
- An answer that cites the list of risk headings links to the start of Risk Factors, not to the
  risk itself.
- Only annual reports can be compared, and only when Risk Factors is a section of its own.
  McDonald's newest annual report has no standard item headings, so it cannot be compared.
- Two companies' risks are matched by shared words, so synonyms are not seen. A risk listed as
  described by one company only may be one the other describes in other words, or one whose match
  scored just under the threshold. A match may be wrong, or right about only part of the subject:
  on three pairs of companies that were not used to choose the threshold, an AI model judged 4 of
  46 matches wrong, before `AI` was added to the words that count. No person has marked any of the
  matches by hand.
- Whatever is taken for a risk is compared as one. Abbott and AbbVie are shown as sharing their
  note on forward-looking statements, and one of Hyatt's risks is headed by the heading of a table.
- The shared words are shown in the singular, made by a few simple rules, and a few of them come
  out as no real word. `UK` counts as a word, but `U.K.` with full stops is dropped.
- Source previews are chosen by counting shared words, so a passage that answers in other words
  than the question's is previewed by its first lines.
- A small local model is weaker than a large hosted one: it can misread a passage, and it
  sometimes says a filing has no answer when it does. The citation is there so the reader can
  check.
- A paragraph that a page break splits in two in the original stays split.
- A line printed at the top of every page, such as the company's name, stays in the text.
- Ingest runs inside the API process. If the server restarts mid-ingest, the filing is marked
  `failed` and can be retried.

### Accounts

- **A forgotten password cannot be reset.** No email address is asked for, so there is no way to prove
  whose account it is. The account is lost, and the page says so before it is made.
- Signing in lasts for one tab and at most 24 hours. A new tab usually starts signed out. A tab that was
  signed out from elsewhere, by a changed password for one, shows the name until it is reloaded or
  asks for something private.
- Many sign-ins at the same moment slow the whole site down, because each one waiting for its turn
  occupies the server. With 150 at once on half a processor, which is what the public server has,
  every sign-in was answered, but other requests took up to 8 seconds.
- **A script can use up the new accounts of a day.** There are 20 for the whole site, with no puzzle to
  solve and no limit per visitor. Whoever has an account can still sign in.
- Signing up tells whether a name is taken. Signing in does not.
- Wrong passwords are counted per network address. Many addresses together can try more, and people
  who share one address, in an office for example, share its fifty tries. Ten wrong tries also block the
  right password for that name, from that address, for 15 minutes.
- The list of common passwords is short and was written by hand. It is not a list of leaked passwords.
- There is no second step when signing in, and no list of the places where an account is signed in.
- Which entry of `X-Forwarded-For` Azure writes was taken from its documentation, not tried on the live
  server. If it were wrong, visitors would be counted under a wrong address.
- A backup of the database still holds an account that was deleted after it was made.

### The watchlist

- **It does not tell you about new reports.** There are no emails and no alerts. The home page shows the
  newest report Footnote has stored, and Footnote asks the SEC for new ones only when somebody opens
  the company's page or compares its reports, at most once a day. A newer report may exist, and the page says so.
- At most 50 companies for each account.
- Only companies somebody has looked up on this server can be watched. Opening a company's page does that.
- A list open in one tab does not change when a company is added or removed in another, until the
  page is opened again. The same can happen in one tab, to a reader who presses the button and leaves
  for the home page before the server has answered.

### Financial tables are flattened to text

Phase 1 does not store a table as a table. Each row becomes one line of text, and the lines are
then treated like any other paragraphs: packed into passages of at most 1,500 characters and
embedded. A table like this one in a filing:

| | 2024 | 2023 |
| --- | --- | --- |
| Revenue | $1,100 | $1,000 |
| Cost of sales | (700) | (650) |
| Gain on sale of a business | | $40 |
| Net income | $120 | $95 |

is stored as these five lines:

```
2024 | 2023
Revenue | $1,100 | $1,000
Cost of sales | (700) | (650)
Gain on sale of a business | $40
Net income | $120 | $95
```

Empty cells are dropped, and the others are joined with ` | ` when a row has three or more of them.
A row of two is joined the same way when its table has a wider row. A table with only narrower rows
is usually layout, such as a bullet beside its text, so there the cells are joined with a space.
Every number in the filing stays readable and can be found as text. What is lost:

- **Which column a number belongs to.** The line for the gain no longer says that the $40 is
  from 2023. Any row with a blank cell has this problem, and so do headings that span several
  columns, such as "Three months ended" above two years.
- **The link between a number and its heading.** A long table, such as a balance sheet, fills
  several passages. Only the first has the row with the years and the note "in millions", so a
  later passage holds numbers without saying what they measure.
- **The layout.** The reader page builds most tables again from the stored lines, with labels on
  the left and figures lined up on the right ([blocks.ts](frontend/src/blocks.ts)). A table with
  only two cells to a row stays lines of text. The page cannot know where a blank cell was, so it
  fills a short row with a label from the left: the $40 above appears under 2024, though it is
  from 2023. The indentation that showed which lines add up to a subtotal is gone.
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
