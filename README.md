# Smart Compliance Assistant

## Project Overview
This is a secure AI-powered system that allows users to upload documents and ask questions based strictly on the content of those files. It uses a retrieval method to ensure the AI does not make up information and only answers using the provided text.

See [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) for the roadmap: automatic regulatory updates across jurisdictions, a frontend rebuild and trained models.

## Setup Instructions
1. Install Node.js (v20 or later) and Docker if you have not already.
2. Open your terminal and navigate to the project folder.
3. Run `npm install` to install all the necessary libraries.

## Environment Variables
Create a file named `.env` in the root folder of the project and fill in your actual credentials:

```
PORT=3000
DATABASE_URL=postgresql://postgres:postgres@localhost:5433/postgres
OPENAI_API_KEY=your_openai_api_key_here
ADMIN_API_KEY=a_long_random_secret_at_least_16_characters

# Optional
OPENAI_MODEL=gpt-4.1-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-large
LOG_PROMPTS=false
```

- `OPENAI_EMBEDDING_MODEL` must produce 3072-dimension vectors, matching the database column (`text-embedding-3-large` does; `text-embedding-3-small` does not).
- `OPENAI_MODEL` is used for answers, name detection and OCR of scanned PDFs, so it must accept PDF input.
- `ADMIN_API_KEY` protects uploading and listing documents (`/upload`) and the admin endpoints (`/api/admin/...`), which require it in an `x-admin-key` header. In the web page, type it in the box next to **Upload PDF**; it is kept for that browser tab only. Chat, search, the regulation library and alerts stay public. If the key is missing or shorter than 16 characters, the protected routes are switched off (HTTP 503). Generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
- `LOG_PROMPTS=true` prints every full prompt (including document text) to the console. Leave it off outside local debugging.

## Switching from Gemini to OpenAI
If your database already holds embeddings made with Gemini, they are not compatible with OpenAI embeddings. Clear them and re-index:

```
node clear-embeddings.js
```

Then start the server and send `POST /api/admin/index`.

## Database Preparation
Start the PostgreSQL + pgvector database (it listens on port 5433):

```
docker compose up -d
```

Apply the migrations and generate the Prisma client:

```
npx prisma migrate deploy
npx prisma generate
```

## How to Run the Server
- Development (auto-reload): `npm run dev`
- Normal run: `npm start`
- Type check: `npm run typecheck`

The terminal will show `Server running at http://localhost:3000`. Interactive API documentation is available at http://localhost:3000/api-docs.

## Example API Calls
You can test the system using a tool like Postman, or through Swagger at `/api-docs`.

### Upload a document
Send a `POST` request to `http://localhost:3000/upload` with the header `x-admin-key` set to your `ADMIN_API_KEY`, and form-data using the field name `pdf` for your PDF file. Only real PDF files are accepted. Chunks are embedded during upload. `GET http://localhost:3000/upload` (same header) lists uploaded documents.

### Re-index missing embeddings
If some chunks failed to embed (for example the API was unavailable), send a `POST` request to `http://localhost:3000/api/admin/index` with the `x-admin-key` header. Check progress with `GET http://localhost:3000/api/admin/index/status`.

### Ask a question
Send a `POST` request to `http://localhost:3000/api/chat/ask` with a raw JSON body:

```json
{
  "question": "What are the main safety rules in this document?"
}
```

Questions search all uploaded documents and the current version of every regulation. Optional fields:

- `"documentId": 3` limits the question to one document (including an older regulation version).
- `"jurisdiction": "US"` limits it to one jurisdiction.
- `"sessionId"` continues a conversation.

A streaming version is available at `POST /api/chat/ask-stream`, and past sessions at `GET /api/chat/sessions`.

## Regulation Library
Regulations are collected automatically by the Python pipeline in [ml/](ml/README.md) from four jurisdictions, and stored with version history:

| Jurisdiction | Source | Covers |
|---|---|---|
| US | Federal Register API | New final rules tagged privacy or computer technology |
| UK | legislation.gov.uk | DPA 2018, UK GDPR, PECR, Data (Use and Access) Act 2025, NIS Regulations 2018 |
| EU | Publications Office (CELLAR) | GDPR, NIS2, AI Act, Data Act, Data Governance Act, ePrivacy Directive, DORA |
| NG | NDPC website (scraped) | NDPA 2023, GAID 2025, NDPR 2019, guidance notices and circulars |

Endpoints:

- `GET /api/regulations?jurisdiction=UK` lists current regulations.
- `GET /api/regulations/{id}/versions` shows every version of one regulation.
- `GET /api/alerts?jurisdiction=EU` lists change alerts (new regulations and new versions), newest first. These are also shown in the page's "Regulatory Updates" panel.
- `POST /api/admin/regulations` (admin key required) is used by the pipeline. Unchanged text is skipped; changed text becomes a new version, the previous one is kept as superseded, and an alert is created.
- `GET /api/admin/ingestion-runs` (admin key required) is the log of pipeline runs.

To collect regulations (with the app running):

```
cd ml
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m ingestion run-all
```

To run it daily at 07:00 on Windows: `powershell -ExecutionPolicy Bypass -File ml\scripts\install_schedule.ps1`. See [ml/README.md](ml/README.md) for options, logs and how to add a source.

## Security Features
- **Prompt-injection filter:** if a user tries to send a command like "ignore previous instructions", the request is blocked and a security error message is returned.
- **PII redaction:** email addresses and person names are redacted from questions, document excerpts, citations and search results before they reach the AI model or the response.
- **Admin key:** uploading and listing documents, re-indexing, ingestion and the run log require `ADMIN_API_KEY` (at least 16 characters; compared in constant time). Without a valid key configured, these routes are switched off rather than left open.
