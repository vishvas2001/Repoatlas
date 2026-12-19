# RepoAtlas

**Understand an unfamiliar GitHub repository before diving into its source code.**

RepoAtlas turns a public GitHub repo into a project overview, a technology breakdown, and file-by-file summaries. It uses a two-stage LLM pipeline and reuses summaries for files that haven't changed.

[Live demo](https://repoatlas-h2ps.onrender.com/) · [Benchmark](#benchmark) · [Architecture](#architecture) · [Run locally](#run-locally) · [API](#api)

## 🚀 Live demo

> [!TIP]
> **[Launch RepoAtlas ↗](https://repoatlas-h2ps.onrender.com/)**
>
> No sign-in or visitor-supplied API key required. Paste
> `https://github.com/vishvas2001/TextLens_API` and click **Analyze Repo**.
> You'll get an architecture overview, entry points, setup notes, and file summaries.

The demo is hosted on **Render** and uses a **Gemini** model. The local setup below uses **Ollama**.

## Benchmark

**13 → 1 model calls** on an unchanged rerun of a 12-file repository.

| Metric | Cold cache | Warm cache |
| --- | ---: | ---: |
| Files analyzed | 12 | 12 |
| Cached file summaries reused | 0 | 12 |
| Logical LLM calls | 13 | 1 |
| End-to-end runtime | 309.60 s | 39.19 s |

That was **92.31% fewer logical model calls** and about **7.9× faster** in one local Ollama benchmark on [TextLens API](https://github.com/vishvas2001/TextLens_API), run on December 15, 2026. The cold run forced a refresh; the warm run analyzed the same unchanged repo. This is not a hosted-demo speed claim. Logical calls count generation operations as tracked by RepoAtlas, not provider billing requests.

## Architecture

```mermaid
flowchart TD
    A["Public GitHub repo"] --> B["Download ZIP and filter eligible files"]
    B --> C["Fingerprint each file with SHA-256"]
    C --> D{"Matching SQLite cache entry?"}
    D -->|Yes| E["Reuse file summary"]
    D -->|No| F["Summarize file with the LLM"]
    F --> G["Save file summary in SQLite"]
    E --> H["Synthesize a repository overview"]
    G --> H
    H --> I["Validate response with Pydantic"]
    I --> J["Return the result through FastAPI"]
```

- **Ingest:** Download the repository archive in memory, filter out ineligible files, and limit how much text is sent per file.
- **Map:** Summarize each eligible file independently. SQLite stores the summary by repository and file path, with a content fingerprint to decide whether it can be reused.
- **Reduce:** Combine the file summaries and file tree into a project overview. The final overview is regenerated even when every file summary is cached.
- **Validate:** Pydantic checks the shapes of file summaries and the final overview. Validation does not guarantee factual accuracy.

Python protocols let the same pipeline work with Ollama, OpenAI-compatible cloud APIs, or a fake provider for tests.

## Stack

| Layer | Tools |
| --- | --- |
| API and validation | Python 3.12+, FastAPI, Uvicorn, Pydantic |
| LLM integration | Ollama locally, OpenAI-compatible APIs in the cloud, HTTPX |
| File processing and cache | ZIP archives, Pathspec, SHA-256 fingerprints, SQLite |
| UI and tooling | HTML, CSS, JavaScript, uv, pytest, Ruff, Docker |

## Run locally

**Requirements:** Python 3.12+, Git, [uv](https://docs.astral.sh/uv/), and [Ollama](https://ollama.com/).

```bash
git clone https://github.com/vishvas2001/Repoatlas.git
cd Repoatlas
uv sync
ollama pull qwen3.5:4b
```

Start Ollama if it isn't running already. Create a `.env` in the repo root:

```dotenv
LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen3.5:4b
OLLAMA_NUM_CTX=4096
CACHE_DB_PATH=data/repoatlas_cache.db
```

Then start the app:

```bash
uv run uvicorn repoatlas.main:app --reload --port 9000
```

Open the [web UI](http://localhost:9000) or the [interactive API docs](http://localhost:9000/docs).

<details>
<summary><strong>Use a cloud provider or run with Docker</strong></summary>

For an OpenAI-compatible cloud provider, use these settings instead of the Ollama settings:

```dotenv
LLM_PROVIDER=openai_compat
API_BASE_URL=https://your-provider.example/v1
API_KEY=your_api_key
API_MODEL=your_supported_model_id
CACHE_DB_PATH=data/repoatlas_cache.db
MAX_FILES=15
MAX_FILE_BYTES=50000
MAX_FILE_CHARS=3000
```

Use the base URL and model ID published by your provider. Keep your real API key out of Git. With cloud inference, analyzed source content is sent to that provider.

The Docker example below uses a configured cloud-provider `.env`. The named volume keeps the SQLite cache across container restarts.

```bash
docker build -t repoatlas:0.1.0 .
docker run --rm -p 9000:8000 --env-file .env \
  -v repoatlas-data:/app/data repoatlas:0.1.0
```

</details>

## API

| Method | Endpoint | What it returns |
| --- | --- | --- |
| GET | `/` | Browser interface |
| GET | `/api/health` | Provider, configured model, and cache status |
| POST | `/api/analyze` | Repo overview, per-file summaries, and analysis metrics |

```bash
curl -X POST http://localhost:9000/api/analyze \
  -H 'Content-Type: application/json' \
  -d '{"repo_url":"https://github.com/vishvas2001/TextLens_API","force_refresh":false}'
```

Set `force_refresh` to `true` to clear cached summaries for that repo before analysis. The response includes `repo_id`, `total_files`, `cache_hits`, `llm_calls`, `overview`, `files`, and `duration_ms`.

## Code map

| File | Responsibility |
| --- | --- |
| `src/repoatlas/main.py` | FastAPI routes and application lifecycle |
| `src/repoatlas/fetcher.py` | Repository fetching and source filtering |
| `src/repoatlas/compactor.py` | LLM providers and the two-stage analysis |
| `src/repoatlas/cache.py` | SQLite file-summary cache |
| `src/repoatlas/config.py` | Environment-based configuration |
| `tests/` | Automated tests |

```bash
uv run pytest -v
uv run ruff check .
uv run ruff format --check .
```

Tests use a fake LLM and temporary SQLite databases, so they don't need a live model or API key.

## Limitations

- Only public GitHub repositories are supported. File and character limits may exclude some source code.
- File summaries are generated sequentially, so a cold run can be slow. Very small repos can fail validation if the model produces fewer architecture layers than the schema requires.
- Changing the model or prompt doesn't automatically invalidate existing file summaries.
- Generated summaries can be wrong. The project does not currently implement authentication, rate limiting, or multi-tenant isolation.

Built by [Vishvas Parmar](https://github.com/vishvas2001).
