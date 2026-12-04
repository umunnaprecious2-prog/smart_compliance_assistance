# Regulation Ingestion Pipeline

Collects regulations from official sources, converts them into one standard format, and sends them to the Smart Compliance Assistant API, which detects changes, stores versions, creates change alerts and makes everything searchable in chat.

```
list_updates() → fetch() → normalize() → POST /api/admin/regulations
   (adapter)      (adapter)   (adapter)        (Node app: hash, version, chunk, embed, alert)
```

## Sources

| Source | Jurisdiction | How it collects | Tracking |
|---|---|---|---|
| `us_federal_register` | US | JSON API: final rules tagged privacy or computer technology | stream |
| `uk_legislation` | UK | XML from legislation.gov.uk for watched laws (DPA 2018, UK GDPR, PECR, DUAA 2025, NIS 2018) | catalog |
| `eu_cellar` | EU | SPARQL + XHTML from the EU Publications Office for watched acts (GDPR, NIS2, AI Act, Data Act, DGA, ePrivacy, DORA) | catalog |
| `ng_ndpc` | NG | HTML scraping of the NDPC Resources page, then PDF text extraction | catalog |

### Tracking modes

- **stream**: a feed of new documents in date order. Progress is the publication date of the last item processed without error, and stops at the first failure so failed items are retried.
- **catalog**: a fixed set of documents that get amended. Each document has a *mark* that changes when it changes: the UK feed's modification date, the EU consolidated-version id, or the NDPC file URL. A document is downloaded again only when its mark changes. Failed documents keep their old mark and are retried.

Progress is saved in `ml/.state/<source>.json`.

## Setup

Requires Python 3.11 or later.

```
cd ml
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

The pipeline reads the project's root `.env`:

| Variable | Purpose | Default |
|---|---|---|
| `ADMIN_API_KEY` | Must match the app's key; sent as `x-admin-key` | required |
| `INGESTION_API_URL` | Where the app is running | `http://localhost:$PORT` |
| `INGESTION_LOOKBACK_DAYS` | How far back a stream source's first run looks | `30` |
| `INGESTION_STATE_DIR` | Where progress is saved | `ml/.state` |

## Usage

The app must be running (`npm start` in the project root).

```
.venv\Scripts\python -m ingestion sources                                  # list sources
.venv\Scripts\python -m ingestion run --source uk_legislation --dry-run    # preview, sends nothing
.venv\Scripts\python -m ingestion run --source uk_legislation              # one source
.venv\Scripts\python -m ingestion run-all                                  # every source
.venv\Scripts\python -m ingestion status                                   # recent runs from the app
```

Options for `run`: `--since YYYY-MM-DD` (stream sources), `--limit N`, `--dry-run`, and `--force` (re-check everything; the app still skips unchanged text).

Each run prints a summary, for example:

```
uk_legislation: 5 found, 5 new, 0 updated, 0 unchanged, 0 already done, 0 skipped, 0 failed
```

- **new / updated / unchanged**: what the app did. A new or updated regulation also creates a change alert.
- **already done**: not downloaded, because saved progress shows it has not changed.
- **skipped**: deliberately not ingested, with the reason listed (too large, not a regulation, scanned PDF).
- **failed**: an error. It is retried on the next run, and the exit code is 1.

Every run is also recorded in the app's run log (`GET /api/admin/ingestion-runs`, or `python -m ingestion status`).

## Daily schedule (Windows)

```
powershell -ExecutionPolicy Bypass -File ml\scripts\install_schedule.ps1            # daily at 07:00
powershell -ExecutionPolicy Bypass -File ml\scripts\install_schedule.ps1 -Time 18:30
powershell -ExecutionPolicy Bypass -File ml\scripts\uninstall_schedule.ps1          # remove
schtasks /Run /TN SmartCompliance\RegulationIngestion                              # run now
```

- The task runs `scripts/run_ingestion.ps1` as the current user while logged on.
- Output goes to `ml/logs/ingestion-YYYY-MM-DD.log`, and logs older than 30 days are deleted.
- The app must be running at that time. If it is not, the log says so and the run exits with code 2.

## Source notes

### `us_federal_register`

- API: https://www.federalregister.gov/developers/documentation/api/v1, free with no key.
- Uses the official topic tags `privacy` and `computer-technology`.
  - The free-text search for "privacy" matched over 7,000 rules that merely mention the word.
  - The `security-measures` topic mostly tags Coast Guard waterway safety zones.
- Full text comes from `raw_text_url`, with the HTML wrapper, page markers and null bytes removed.
- Documents over 1,500,000 characters (for example, annual Medicare payment rules) are skipped.

### `uk_legislation`

- legislation.gov.uk, under the Open Government Licence. `robots.txt` sets `Crawl-delay: 5`, which the client obeys.
- Change check: each law's Atom feed (about 4 KB) gives the date of its latest revised XML.
- Text comes from the CLML XML (up to 6 MB, generated slowly, so the timeout is 5 minutes). Editorial amendment notes are left out, and XML is parsed with `defusedxml`.

### `eu_cellar`

- EUR-Lex's website answers automated requests with a JavaScript bot challenge (HTTP 202, empty body), so it is not scraped. The Publications Office's CELLAR service is the official machine route to the same documents.
- Change check: a SPARQL query finds the latest consolidated version (for example, `02024R1689-20260727` for the AI Act).
- Some acts are listed with a consolidated version that has no English text (seen for acts never amended). The original act is then used.
- Citation links point to the human-readable EUR-Lex page.

### `ng_ndpc`

- Scrapes https://ndpc.gov.ng/resources/, where each publication is a flipbook element and its PDF address is in a `window.option_df_N` script block. `robots.txt` only disallows `/wp-admin/`.
- Annual reports, journals, bulletins, white papers, drafts, the 2022 bill, strategy documents and translations are skipped with a reason, before downloading.
- PDFs without a text layer (scanned) are skipped; they would need OCR.

## Adding a source

1. Create `ingestion/adapters/<name>.py` with a class that extends `SourceAdapter` and implements `list_updates`, `fetch` and `normalize`. Set `tracking` to `"stream"` or `"catalog"`.
2. Register it in `ingestion/adapters/__init__.py`.
3. Add tests with saved sample responses in `tests/fixtures/`; tests never call live servers.

## Politeness

`PoliteClient` (in `ingestion/http.py`), used by every adapter:

- sends an honest User-Agent
- waits between requests to the same site: at least one second, or the site's `robots.txt` Crawl-delay
- checks `robots.txt` before every fetch
- retries temporary errors (429 and 5xx) with increasing waits

## Tests

```
.venv\Scripts\python -m pytest
```
