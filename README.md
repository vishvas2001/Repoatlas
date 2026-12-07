# RepoAtlas

Two-stage Map-Reduce codebase documentation engine with SHA-256 content-addressable caching. Paste any public GitHub repository URL to generate a structured architectural overview, tech stack breakdown, and per-file summaries without overflowing LLM context windows.

**Live Demo:** `https://<your-live-url>.onrender.com`

---

## Architecture

```text
GitHub Repo URL
      │
      ▼
In-Memory Zipball Fetcher (archive/HEAD.zip or GitHub API + .gitignore filter)
      │
      ▼
SHA-256 Content Hash ──▶ SQLite Cache (WAL mode)
                              │
                 ┌────────────┴────────────┐
                 │ Cache Hit               │ Cache Miss
                 ▼                         ▼
         Reuse FileSummary         Stage 1 (Map): LLM -> FileSummary (Pydantic v2)
                 │                         │
                 └────────────┬────────────┘
                              ▼
             Stage 2 (Reduce): LLM -> RepoOverview (Pydantic v2)
                              │
                              ▼
                  FastAPI REST API + Web UI
```

### Engineering Highlights

* **Map-Reduce Context Compaction:** Raw source files are never dumped into a single prompt. Stage 1 compresses each file into a compact `FileSummary` JSON schema; Stage 2 synthesizes the final `RepoOverview` strictly from the file tree and Stage 1 summaries.
* **Content-Addressable Caching (SQLite):** Each file is fingerprinted with `SHA-256`. Unchanged files return cached summaries immediately via an atomic `ON CONFLICT DO UPDATE` upsert schema, cutting repeat-run LLM calls down to a single Reduce call.
* **Zero-Disk Repository Ingestion:** Downloads public repositories directly into memory (`io.BytesIO` + `zipfile`) via GitHub's `archive/HEAD.zip` endpoint (with optional `GITHUB_TOKEN` Bearer auth for 5,000 req/hr), respecting `.gitignore` rules via `pathspec` and skipping binaries, lockfiles, and oversized files.
* **Provider-Agnostic Structured Outputs:** Uses a `StructuredLLM` Python `Protocol` supporting local **Ollama** (grammar-constrained JSON) and any **OpenAI-compatible cloud API** via `httpx` with `429`/5xx exponential backoff and `Retry-After` handling.
* **Deterministic Offline Test Suite:** 12 `pytest` unit and FastAPI `TestClient` tests run offline in under 2 seconds using a `FakeLLM` test double and isolated `tmp_path` SQLite databases.

---

## Technical Stack

* **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, pydantic-settings
* **Storage:** SQLite (WAL mode, composite primary key upsert)
* **HTTP & Parsing:** httpx, pathspec, zipfile (in-memory)
* **LLM Providers:** Ollama (local), OpenAI-compatible APIs (Gemini / Groq)
* **Frontend:** Vanilla HTML, CSS, JavaScript (single-page dark UI)
* **Tooling & Deployment:** uv, pytest, Docker

---

## Local Setup (Ollama)

### Prerequisites
* Python 3.12+ and [uv](https://docs.astral.sh/uv/)
* [Ollama](https://ollama.com/) running locally with a model pulled (e.g., `ollama pull qwen3.5:4b`)

### Run Locally

```bash
git clone [https://github.com/vishvas2001/repoatlas.git](https://github.com/vishvas2001/repoatlas.git)
cd repoatlas
uv sync
```

Create a `.env` file in the project root:

```env
LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen3.5:4b
OLLAMA_NUM_CTX=4096
CACHE_DB_PATH=data/repoatlas_cache.db
```

Start the server:

```bash
uv run uvicorn repoatlas.main:app --reload --port 9000
```

Open `http://127.0.0.1:9000` for the web UI, or `http://127.0.0.1:9000/docs` for interactive OpenAPI documentation.

---

## Cloud Deployment (Docker / Render)

RepoAtlas ships with a `Dockerfile` built with `uv`. To deploy with a cloud LLM API, set these environment variables:

| Variable | Description | Example |
| :--- | :--- | :--- |
| `LLM_PROVIDER` | `ollama` or `openai_compat` | `openai_compat` |
| `API_BASE_URL` | OpenAI-compatible base URL | `https://generativelanguage.googleapis.com/v1beta/openai` |
| `API_MODEL` | Target model name | `gemini-3.5-flash-lite` |
| `API_KEY` | Provider API key | `<your-api-key>` |
| `MAX_FILES` | Max source files analyzed per repo | `15` |
| `MAX_FILE_CHARS` | Character truncation cap per file | `3000` |
| `GITHUB_TOKEN` | Optional read-only token (5,000 req/hr) | `<optional-pat>` |

---

## API Reference

* `GET /api/health` — Returns active provider, model, and total cached file count.
* `POST /api/analyze` — Fetches, caches, and compacts a public GitHub repository.

```bash
curl -X POST [http://127.0.0.1:9000/api/analyze](http://127.0.0.1:9000/api/analyze) \
  -H "Content-Type: application/json" \
  -d '{"repo_url": "[https://github.com/owner/repo](https://github.com/owner/repo)", "force_refresh": false}'
```

---

## Running Tests

```bash
uv run pytest -v
```

---

## Production Notes & Trade-offs

* **Ephemeral SQLite on Free-Tier Hosting:** Local SQLite is ideal for single-instance demos and local API runs, though container restarts on free-tier PaaS platforms reset local disk state. For multi-worker production scale, `SummaryCache` is isolated behind a small class interface so it can be swapped for PostgreSQL or Redis without modifying the compaction pipeline.
* **Sync Threadpool Execution:** `/api/analyze` is intentionally defined as a synchronous FastAPI route (`def`) so blocking `httpx` and LLM calls execute in FastAPI's worker threadpool rather than blocking the main asyncio event loop.