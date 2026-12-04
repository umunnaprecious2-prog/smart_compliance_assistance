# Regulation Ingestion Pipeline

Collects regulations from official sources, converts them into one standard format, and sends them to the Smart Compliance Assistant API, which detects changes, stores versions and makes them searchable in chat.

```
list_updates() → fetch() → normalize() → POST /api/admin/regulations
   (adapter)      (adapter)   (adapter)        (Node app: hash, version, chunk, embed)
```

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
| `INGESTION_LOOKBACK_DAYS` | How far back the first run looks | `30` |
| `INGESTION_STATE_DIR` | Where progress is saved | `ml/.state` |

## Usage

The app must be running (`npm start` in the project root).

```
.venv\Scripts\python -m ingestion sources                                      # list sources
.venv\Scripts\python -m ingestion run --source us_federal_register --dry-run   # preview, sends nothing
.venv\Scripts\python -m ingestion run --source us_federal_register             # collect new rules
.venv\Scripts\python -m ingestion run --source us_federal_register --since 2026-11-01 --limit 5
```

Each run prints a summary:

```
us_federal_register since 2026-11-09: 6 found, 2 new, 0 updated, 2 unchanged, 1 already done, 1 skipped, 0 failed
```

- **new / updated / unchanged**: what the app did. Unchanged text is never stored twice.
- **already done**: skipped without downloading, based on saved progress.
- **skipped**: deliberately not ingested (for example, above the size limit), with the reason listed.
- **failed**: an error; progress is not saved past the first failure, so the item is retried next run. The exit code is 1.

## How progress works

Progress for each source is saved in `ml/.state/<source>.json` as the publication date of the last item processed without error, plus the ids already handled on that date. Without `--since`, a run continues from there. On a first run it looks back `INGESTION_LOOKBACK_DAYS`.

## Sources

### `us_federal_register` (US)

- API: https://www.federalregister.gov/developers/documentation/api/v1, free with no key.
- Final rules (`RULE`) tagged with the official topics `privacy` or `computer-technology`.
  - The free-text search for "privacy" matched over 7,000 rules that merely mention the word.
  - The `security-measures` topic mostly tags Coast Guard waterway safety zones, so it is excluded.
- Full text comes from each document's `raw_text_url`. The HTML wrapper, page markers and null bytes are removed.
- Documents over 1,500,000 characters (for example, annual Medicare payment rules) are skipped to keep embedding time and cost predictable.
- `robots.txt` allows both the API and the full-text pages.

## Adding a source

1. Create `ingestion/adapters/<name>.py` with a class that extends `SourceAdapter` and implements `list_updates`, `fetch` and `normalize`.
2. Register it in `ingestion/adapters/__init__.py`.
3. Add tests with saved sample responses in `tests/fixtures/`; tests never call live servers.

## Politeness

`PoliteClient` (in `ingestion/http.py`), used by every adapter:

- sends an honest User-Agent
- waits at least one second between requests
- checks each site's `robots.txt` before fetching
- retries temporary errors (429 and 5xx) with increasing waits

## Tests

```
.venv\Scripts\python -m pytest
```
