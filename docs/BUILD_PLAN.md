# Build Plan: Automatic Regulatory Update System

_Last updated: 2026-12-04_

## Goal

Extend the Smart Compliance Assistant so that new and changed compliance regulations, from multiple jurisdictions, are collected automatically, versioned, and made searchable in the chat — without retraining any model. Trained models are added later to filter and classify incoming updates.

Users will be able to:

- Ask questions against **their own uploaded documents**, the **regulation library** the system maintains, or both.
- See **what changed** in a regulation, and when.
- Later, check **their own policies** against the latest regulations (gap analysis).

## Key design decision: retrieval, not retraining

New regulations reach the AI through **retrieval (RAG)**, not by fine-tuning the language model.

| | Fine-tuning on new regulations | Adding them to the RAG library |
|---|---|---|
| Time until an update is live | Days | Minutes |
| Cost per update | High (GPU training) | Pennies (embedding calls) |
| Accuracy on exact wording | Poor: models blur details like "72 hours" | Exact text is quoted |
| Source citations | Not possible | Chunk, document and version |
| Removing a repealed law | Very hard | Mark the version as superseded |

Training is reserved for **skills**, not facts: classifying which updates matter, extracting requirements from legal text, and formatting summaries (Phase 8 onwards).

## Starting scope

- **Topics:** data protection, privacy and cybersecurity. Other topics can be added through the same pipeline later.
- **Jurisdictions:** designed to support all of them; built in phases, starting with four that between them cover every kind of source (JSON API, XML feeds, RSS, plain websites and PDFs).

## Architecture

```
┌──────────── Python (ml/) ─────────────┐         ┌────────────── Node app (src/) ───────────────┐
│                                       │         │                                              │
│ Scheduler                             │         │ POST /api/admin/regulations                  │
│    │                                  │         │   ├─ change detection (content hash)         │
│    ▼                                  │  HTTP   │   ├─ versioning (current / superseded)       │
│ Adapters ─► Normalize ─► API client ──┼────────►│   ├─ chunk + embed (existing code)           │
│ (US, UK,    (standard                 │         │   └─ store in Postgres + pgvector            │
│  EU, NG)     format)                  │         │                                              │
│                                       │         │ /api/chat/ask ◄── users (frontend)           │
└───────────────────────────────────────┘         │   filters by jurisdiction, current versions  │
                                                  └──────────────────────────────────────────────┘
```

Python only fetches and cleans documents; Node owns all storage. This keeps a single copy of the chunking, embedding and versioning logic.

### Source adapter interface

Every source implements the same three steps:

```
list_updates()   → which items are new since the last check?
fetch(item)      → download the raw content (HTML, XML, JSON or PDF)
normalize(item)  → convert to the standard format:
                   { jurisdiction, regulator, externalId, title, text, url,
                     publishedAt, effectiveAt, language }
```

Adding a new jurisdiction means writing one new adapter; everything downstream is shared.

---

## Phases

Each phase ends with a check that can be run by hand, and is committed on its own branch.

### Phase 0: Frontend fixes

_Teaches: debugging an existing UI, handling API errors._

| Task | Detail |
|---|---|
| Upload error handling | Show the server's error instead of always reporting "Upload Successful!" |
| Citation layout | Build the citations block as one element so items render inside their box |
| Relative API URLs | Replace hardcoded `http://localhost:3000` so `PORT` changes and hosting work |
| Streaming answers | Use `/api/chat/ask-stream` so answers appear as they are generated |
| Document list | Show uploaded documents and allow limiting a question to one document |

**Done when:** a failed upload shows its error, citations sit inside their box, answers stream in, and the app works on a port other than 3000.

**Also fixed while building this phase:**
- The streaming endpoint returned unredacted citations and always reported "no PII"; it now redacts and warns like the standard endpoint.
- Questions without a selected document searched only the most recent upload; they now search all documents.
- `GET /upload` returned every document's full text; it now returns only id, filename, date and chunk count.
- Non-PDF uploads were accepted, and the AI OCR fallback stored invented text for them; uploads are now checked for a real PDF header.

### Phase 1: Foundations in the Node app

_Teaches: database design for versioned data, API design, securing endpoints._

| Task | Detail |
|---|---|
| New `Document` fields | `sourceType` (user / regulation), `jurisdiction`, `regulator`, `externalId`, `version`, `contentHash`, `sourceUrl`, `language`, `publishedAt`, `effectiveAt`, `isCurrent`, `supersededAt` |
| Migration | Existing uploads become `sourceType = user`, version 1 |
| Admin authentication | Require an `ADMIN_API_KEY` header on admin routes (currently open to anyone) |
| `POST /api/admin/regulations` | Accepts one normalized document and responds **unchanged** (skipped), **new** (version 1) or **updated** (new version; previous one marked superseded) |
| Search filters | Use current versions only by default; optional `jurisdiction` filter for chat and search |

**Done when:** sending the same regulation twice stores it once; sending changed text creates version 2; chat answers from version 2 only.

**As built:**
- Embeddings are generated in batches of 100 before anything is written; the version switch happens in one transaction, so a failure never leaves a half-stored regulation.
- Citations now include the document title, jurisdiction and source link.
- Superseded versions can still be queried by passing their `documentId` explicitly.
- `/api/query` search results are now PII-redacted, like chat.
- Null bytes and other control characters are stripped before storage (found in real Federal Register texts).

### Phase 2: Python pipeline and the US Federal Register

_Teaches: REST APIs, paging, retries, data validation, testing against recorded responses._

```
ml/
├── pyproject.toml
├── ingestion/
│   ├── models.py        ← standard document format (pydantic)
│   ├── base.py          ← adapter interface
│   ├── client.py        ← sends documents to the Node API
│   ├── state.py         ← remembers each source's last check
│   ├── cli.py           ← python -m ingestion run --source us_federal_register
│   └── adapters/
│       └── us_federal_register.py
└── tests/
```

- Libraries: `httpx`, `pydantic`, `tenacity`, `pytest`.
- Fetches final rules matching privacy and cybersecurity terms since the last run, plus their full text.
- Polite by default: rate limiting, an honest User-Agent, retries with backoff.
- Tests use saved sample responses and never call the live API.

**Done when:** one command imports new US privacy rules; a second run reports 0 new; chat answers questions about them with citations.

**As built:**
- Filters by the official topic tags `privacy` and `computer-technology`. The free-text term "privacy" matched 7,000+ rules, and the `security-measures` topic mostly covers Coast Guard waterway safety zones.
- Documents over 1,500,000 characters are skipped and reported (annual Medicare payment rules reach 4.4 million).
- Progress is saved per source and stops at the first failure, so failed items are retried on the next run.
- First live run (rules since 2026-11-01): 6 found, 4 stored, 2 skipped as oversized. The results still include payment rules unrelated to privacy, which is training data for the Phase 8 relevance classifier.
- Usage and design notes: [ml/README.md](../ml/README.md).

### Phase 3: United Kingdom (legislation.gov.uk)

_Teaches: XML and Atom feeds, tracking amendments._

- Watches UK GDPR, the Data Protection Act 2018 and related legislation.
- Uses the site's own change history to detect amendments.

**Done when:** an amended UK law appears as a new version, with the earlier version kept.

### Phase 4: European Union (EUR-Lex)

_Teaches: RSS feeds, official document identifiers, multilingual content._

- Uses CELEX numbers as `externalId`.
- Stores the English text with its language recorded; other languages can follow.
- Covers GDPR, NIS2, the AI Act and the Data Act.

**Done when:** EU acts are searchable and English questions find the right EU text.

### Phase 5: Nigeria (NDPC)

_Teaches: web scraping without an API — HTML parsing, link crawling, PDF extraction._

- `beautifulsoup4` for pages; the app's existing PDF extraction for gazettes.
- Respects `robots.txt`, rate-limits requests, caches pages locally during development.
- Serves as the template for most other jurisdictions, which also lack APIs.

**Done when:** new NDPC publications are detected and stored without duplicates.

### Phase 6: Scheduling and change alerts

_Teaches: running pipelines unattended, logging and monitoring._

- Daily runs via Windows Task Scheduler (a cloud scheduler later).
- A run log per source: items found, new, updated, errors.
- Alerts listing what changed and which jurisdiction is affected; shown in the app first, email later.

**Done when:** the system updates itself daily and every change is visible with its date.

### Phase 7: Frontend rebuild (React + Vite)

_Teaches: component-based UI, state management, consuming a REST API._

The single `index.html` page cannot comfortably hold the features added in Phases 1–6. Rebuild it with:

- Chat with streaming answers, citations, confidence and privacy notices (carried over from Phase 0).
- **Regulation library browser:** filter by jurisdiction, regulator and topic.
- **Version history:** view earlier versions of a regulation and what changed.
- **Alerts panel** for the Phase 6 change alerts.
- **My documents:** the user's own uploads, kept separate from the library.

**Done when:** every feature from Phases 0–6 is usable from the new frontend, and `index.html` is retired.

### Phase 8: First trained model and evaluation

_Teaches: the core ML workflow — labeling, training, evaluating, deploying._

- Label the items collected by the scraper as **material change** or **noise** (press releases, consultations, speeches), using a small **Streamlit** labeling tool.
- Train a relevance classifier: a TF-IDF + logistic regression baseline first, then a fine-tuned small transformer; compare precision and recall.
- Put the model into the pipeline so only material changes trigger alerts.
- Build a fixed evaluation set of questions with known answers to score chat answer quality.

**Done when:** a metrics table shows the trained model beating the baseline, and it filters live updates.

---

## Later

- **User accounts and private uploads.** Today all uploads go into one shared pool that anyone can search. Required before real companies use the app.
- **Gap analysis:** compare a company's policy against the latest regulation, rating each requirement covered, partial or missing, with citations from both documents. The system suggests changes; a person approves them.
- **More jurisdictions** through new adapters: Canada, India, South Africa, Kenya, Brazil, Australia and others.
- **Section-aware chunking** so citations can point to a specific article or clause, for example "Article 33(1)".
- **Confidence score calibration:** the current formula was tuned for Gemini and scores correct OpenAI answers low (0.09–0.36 in testing). Replace it with a model trained on answers labeled right or wrong.
- **Requirement extraction model** to turn legal text into a structured list of obligations, feeding gap analysis.

## Data sources (Phase 2–5)

| Jurisdiction | Source | Access | Cost |
|---|---|---|---|
| US | Federal Register API | JSON API, no key | Free |
| UK | legislation.gov.uk | XML / Atom feeds, no key | Free (Open Government Licence) |
| EU | EUR-Lex | RSS feeds and search; formal web service needs free registration | Free, attribution required |
| Nigeria | NDPC website and gazettes | Web scraping and PDFs | Free |

Details should be confirmed on each source's developer page before building its adapter.

**Not usable:** copyrighted paid standards (for example ISO 27001) and commercial regulatory databases.

### Scraping rules

- Check and respect each site's `robots.txt` and terms of use.
- Wait between requests; never flood a server.
- Identify the scraper honestly in its User-Agent.
- Prefer an API or feed whenever one exists.
- Keep the source URL with every document so answers credit the source.

## Running costs

- **Embeddings:** about $0.13 per million tokens with `text-embedding-3-large`; the full GDPR text costs roughly one cent to embed.
- **Answers:** a few dollars a month at learning and testing volumes.
- **Scheduler, scraper and database:** free when run locally.

## Progress

- [x] Phase 0: Frontend fixes (2026-12-04)
- [x] Phase 1: Foundations in the Node app (2026-12-04)
- [x] Phase 2: Python pipeline and the US Federal Register (2026-12-04)
- [ ] Phase 3: United Kingdom
- [ ] Phase 4: European Union
- [ ] Phase 5: Nigeria
- [ ] Phase 6: Scheduling and change alerts
- [ ] Phase 7: Frontend rebuild
- [ ] Phase 8: First trained model and evaluation
