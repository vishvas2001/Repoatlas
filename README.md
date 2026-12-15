# RepoAtlas

An AI-powered GitHub repository analysis engine that generates
structured architectural overviews, technology stack breakdowns,
and file-level documentation using a two-stage LLM pipeline.

RepoAtlas reduces redundant LLM processing through SHA-256
content-based caching, improving the efficiency of repeated
repository analysis.

## Performance Highlights

| Metric | Observed Improvement |
|--------|----------------------|
| LLM call reduction | 92.31% |
| Execution time reduction | 87.34% |
| Repeated analysis speedup | 7.90x |
| Warm-cache hit rate | 100% |

Results obtained from a cold-cache and warm-cache experiment
using a GitHub repository containing 12 eligible files.

## Problem Statement

Understanding an unfamiliar codebase can require significant time,
especially when documentation is incomplete or outdated.

Sending an entire repository to an LLM introduces several problems:

- Limited context windows.
- Unnecessary processing of unchanged source files.
- High inference latency.
- Repeated API calls.
- Inconsistent response structures.

RepoAtlas addresses these problems through a two-stage
summarization pipeline, persistent file-level caching,
and structured output validation.

## Features

- Analyze public GitHub repositories.
- Generate file-level documentation.
- Identify technologies and dependencies.
- Generate architectural overviews.
- Identify application entry points.
- Generate installation and setup summaries.
- Detect source file changes using SHA-256 hashing.
- Reuse cached summaries for unchanged files.
- Support local and cloud-based LLM providers.
- Validate generated outputs using Pydantic.
- Track execution time, cache hits, and logical LLM calls.
- Provide a browser-based interface and REST API.
- Support Docker-based execution.

## System Architecture

```text
                  Client / Web Interface
                           |
                           v
                      FastAPI API
                           |
                           v
                  Repository Fetcher
                           |
                           v
                   Source File Filter
                           |
                           v
                   SHA-256 Fingerprint
                           |
                           v
                    SQLite Cache
                     /          \
                Cache Hit     Cache Miss
                    |              |
                    |        Stage 1: Map
                    |       LLM File Summary
                    |              |
                    |        Cache Storage
                    |              |
                    +------+-------+
                           |
                    File Summaries
                           |
                    Stage 2: Reduce
                   Repository Synthesis
                           |
                  Pydantic Validation
                           |
                  Structured API Response
```

RepoAtlas follows a modular monolithic architecture that
separates repository ingestion, caching, LLM integration,
data validation, and HTTP request handling.

## Technical Stack

| Technology | Purpose |
|------------|---------|
| Python 3.12 | Core application logic |
| FastAPI | REST API development |
| Uvicorn | ASGI application server |
| Pydantic | Structured data validation |
| Pydantic Settings | Environment configuration |
| SQLite | Persistent summary caching |
| HTTPX | HTTP requests and cloud LLM integration |
| Ollama | Local LLM inference |
| SHA-256 | File content fingerprinting |
| Pathspec | Gitignore-based file filtering |
| Zipfile | In-memory archive processing |
| HTML, CSS, JavaScript | Browser-based interface |
| Pytest | Automated testing |
| Ruff | Linting and formatting |
| uv | Dependency management |
| Docker | Containerization |

## Engineering Highlights

### 1. Two-Stage Map-Reduce Pipeline

Instead of submitting an entire repository to an LLM,
RepoAtlas divides the analysis into two stages.

#### Stage 1: Map

Each eligible source file is processed independently.

The LLM generates a structured FileSummary containing:

- File purpose.
- Important components.
- Dependencies.

Large source files are truncated according to configurable
character limits before summarization.

#### Stage 2: Reduce

Individual file summaries are combined with the analyzed
file tree to generate a structured RepoOverview.

The final overview contains:

- Project summary.
- Technology stack.
- Architectural layers.
- Application entry points.
- Setup instructions.

This approach reduces the amount of raw source code submitted
during final repository synthesis.

### 2. SHA-256 Content-Based Caching

Every eligible file receives a SHA-256 fingerprint based
on its contents.

The cache lookup uses:

```text
Repository ID + File Path + SHA-256 Hash
```

The caching workflow is:

```text
Read source file
       |
Calculate SHA-256
       |
Query SQLite cache
       |
       +-- Hash matches --> Reuse existing summary
       |
       +-- Hash differs --> Generate new summary
                                  |
                            Update cache
```

When a file changes, its hash changes, causing a cache miss
and triggering fresh summarization.

Unchanged files reuse their previously generated summaries,
reducing unnecessary LLM calls.

### 3. SQLite Persistence

File summaries are stored in a persistent SQLite database.

The cache stores:

- Repository identifier.
- Source file path.
- SHA-256 fingerprint.
- Structured summary as JSON.
- Last update timestamp.

The database uses a composite primary key consisting of
the repository identifier and file path.

SQLite upsert operations update existing records when
source file contents change.

Write-ahead logging (WAL) mode supports improved
database concurrency.

### 4. Provider-Independent LLM Interface

RepoAtlas defines a common LLM interface using Python Protocol.

```text
              StructuredLLM
                (Protocol)
               /          \
              /            \
        OllamaLLM      OpenAICompatLLM
              \            /
               \          /
             RepoatlasCompactor
```

This abstraction separates repository analysis logic from
specific LLM providers.

Supported provider types:

- Local Ollama models.
- OpenAI-compatible cloud APIs.

The same analysis pipeline can operate with different
providers without modifying its core business logic.

The interface also enables deterministic testing using
a FakeLLM implementation.

### 5. Structured LLM Outputs

Pydantic models define the expected structure of
generated summaries and repository overviews.

Structured validation helps detect malformed or
incomplete model responses.

However, schema validation does not guarantee the
factual correctness of generated documentation.

### 6. In-Memory Repository Ingestion

RepoAtlas downloads repository archives and processes
them using in-memory ZIP handling.

Source file filtering helps exclude unnecessary content
such as binaries, lockfiles, ignored files, and files
exceeding configured size limits.

The application exposes configurable restrictions for:

- Maximum number of analyzed files.
- Maximum file size in bytes.
- Maximum source characters per summarization request.

These restrictions control processing workload and
reduce unnecessary LLM input.

### 7. Synchronous Request Execution

Repository fetching and LLM communication use synchronous
operations.

The analysis endpoint is implemented as a synchronous
FastAPI route, allowing FastAPI to execute blocking
operations in its worker thread pool rather than directly
blocking the asynchronous event loop.

## Performance Benchmark

### Test Repository

Repository: TextLens API

https://github.com/vishvas2001/TextLens_API

Number of eligible files: 12

### Benchmark Methodology

1. Analyze the repository with force_refresh enabled.
2. Record execution time, cache hits, and logical LLM calls.
3. Analyze the same unchanged repository with caching enabled.
4. Compare the recorded metrics.

### Results

| Metric | Cold Cache | Warm Cache |
|--------|-----------:|-----------:|
| Files analyzed | 12 | 12 |
| Cache hits | 0 | 12 |
| Cache hit rate | 0% | 100% |
| Logical LLM calls | 13 | 1 |
| Execution time (ms) | 309,598 | 39,194 |
| Execution time (s) | 309.60 | 39.19 |

### Observed Improvements

| Metric | Result |
|--------|--------|
| LLM call reduction | 92.31% |
| Execution time reduction | 87.34% |
| Speedup | 7.90x |
| Execution time saved | 270.40 seconds |

### Execution Time Comparison

```text
Cold Cache   |██████████████████████████████| 309.60 s

Warm Cache   |████                          |  39.19 s
```

### LLM Call Comparison

```text
Cold Cache   |█████████████| 13 calls

Warm Cache   |█            |  1 call
```

During cold-cache execution, RepoAtlas generated 12 individual
file summaries followed by one repository synthesis call.

During warm-cache execution, all 12 file summaries were
retrieved from SQLite. Only the final repository synthesis
required an LLM call.

The final repository overview is not currently cached.

These results represent a single cold-cache and warm-cache
experiment conducted on December 15, 2026.

Performance varies depending on repository size, model
selection, hardware, network conditions, and provider latency.

The logical LLM call count represents generation operations
tracked by the application, rather than provider-side
billing or network request measurements.

## Project Structure

```text
RepoAtlas/
├── src/
│   └── repoatlas/
│       ├── __init__.py
│       ├── main.py
│       ├── cache.py
│       ├── compactor.py
│       ├── config.py
│       ├── fetcher.py
│       └── static/
│           └── index.html
├── tests/
├── data/
│   └── repoatlas_cache.db
├── Dockerfile
├── pyproject.toml
├── uv.lock
├── .gitignore
└── README.md
```

The cache database is generated at runtime.

### Module Responsibilities

| Module | Responsibility |
|--------|----------------|
| main.py | API endpoints and application lifecycle |
| cache.py | SQLite persistence and cache management |
| compactor.py | LLM providers and analysis pipeline |
| config.py | Environment-based configuration |
| fetcher.py | Repository fetching and source filtering |
| static/index.html | Browser-based user interface |
| tests/ | Automated tests |

## Getting Started

### Prerequisites

- Python 3.12 or newer.
- Git.
- uv package manager.
- Ollama or an OpenAI-compatible API provider.

Docker is optional.

### Installation

Clone the repository:

```bash
git clone https://github.com/vishvas2001/Repoatlas.git
cd Repoatlas
```

Install dependencies:

```bash
uv sync
```

## Configuration

Create a `.env` file in the project root.

### Option A: Local LLM with Ollama

```env
LLM_PROVIDER=ollama

OLLAMA_MODEL=qwen3.5:4b
OLLAMA_NUM_CTX=4096

CACHE_DB_PATH=data/repoatlas_cache.db

MAX_FILES=40
MAX_FILE_BYTES=50000
MAX_FILE_CHARS=6000
```

Ensure the configured model is installed:

```bash
ollama pull qwen3.5:4b
```

Start Ollama if it is not already running:

```bash
ollama serve
```

### Option B: OpenAI-Compatible Cloud Provider

```env
LLM_PROVIDER=openai_compat

API_BASE_URL=https://api.groq.com/openai/v1
API_KEY=your_api_key
API_MODEL=llama-3.1-8b-instant

CACHE_DB_PATH=data/repoatlas_cache.db

MAX_FILES=15
MAX_FILE_BYTES=50000
MAX_FILE_CHARS=3000
```

Provider URLs and model identifiers must match the
selected provider's supported configuration.

Never commit API keys or access tokens to GitHub.

### Environment Variables

| Variable | Description |
|----------|-------------|
| LLM_PROVIDER | Local or cloud LLM provider |
| OLLAMA_MODEL | Local model identifier |
| OLLAMA_NUM_CTX | Ollama context window configuration |
| API_BASE_URL | OpenAI-compatible API base URL |
| API_KEY | Cloud provider authentication key |
| API_MODEL | Cloud model identifier |
| CACHE_DB_PATH | SQLite cache database location |
| MAX_FILES | Maximum files analyzed per repository |
| MAX_FILE_BYTES | Maximum eligible source file size |
| MAX_FILE_CHARS | Maximum source characters per file |
| GITHUB_TOKEN | Optional GitHub authentication token |

## Running the Application

Start the FastAPI server:

```bash
uv run uvicorn repoatlas.main:app --reload --port 9000
```

Web interface:

```text
http://localhost:9000
```

Interactive API documentation:

```text
http://localhost:9000/docs
```

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | / | Browser-based interface |
| GET | /api/health | Application and cache status |
| POST | /api/analyze | Analyze a GitHub repository |

### Health Check

```bash
curl http://localhost:9000/api/health
```

The endpoint returns the configured LLM provider,
model identifier, and number of cached files.

### Analyze Repository

```bash
curl -X POST http://localhost:9000/api/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "repo_url": "https://github.com/vishvas2001/TextLens_API",
    "force_refresh": false
  }'
```

### Request Parameters

| Field | Type | Description |
|-------|------|-------------|
| repo_url | string | Public GitHub repository URL |
| force_refresh | boolean | Clear existing summaries before analysis |

### Response Fields

| Field | Description |
|-------|-------------|
| repo_id | Repository identifier |
| total_files | Number of analyzed files |
| cache_hits | Number of reused file summaries |
| llm_calls | Number of logical LLM generation calls |
| overview | Structured repository overview |
| files | Individual file analysis results |
| duration_ms | End-to-end analysis duration |

## Running with Docker

Build the Docker image:

```bash
docker build -t repoatlas:0.1.0 .
```

Run the container with a configured cloud provider:

```bash
docker run --rm \
  -p 9000:8000 \
  --env-file .env \
  -v repoatlas-data:/app/data \
  repoatlas:0.1.0
```

The Docker volume preserves the SQLite cache between
container restarts.

Open:

```text
http://localhost:9000
```

When using Ollama with Docker, additional networking
configuration may be required to access the host's
Ollama service.

## Automated Testing

Run the test suite:

```bash
uv run pytest -v
```

The project uses test doubles to isolate application
logic from external LLM providers.

Testing with a FakeLLM enables predictable outputs
without requiring live model inference.

Temporary SQLite databases isolate cache tests from
application data.

## Code Quality

Check linting:

```bash
uv run ruff check .
```

Check formatting:

```bash
uv run ruff format --check .
```

## Design Decisions and Trade-offs

| Decision | Reason |
|----------|--------|
| Two-stage summarization | Reduce raw source context requirements |
| SHA-256 hashing | Detect source content changes |
| SQLite | Lightweight persistent caching |
| Python Protocol | Decouple LLM providers from business logic |
| Pydantic | Validate structured model responses |
| Sequential processing | Simplify inference and execution management |
| Modular monolith | Reduce deployment complexity |
| In-memory ZIP processing | Avoid extracting entire repositories to disk |
| uv | Reproducible dependency management |
| Docker | Consistent application execution |

## Known Limitations

- Only public GitHub repositories are currently supported.
- File summarization is performed sequentially.
- Cold-cache execution can be slow for larger repositories.
- The final repository overview is regenerated for each analysis.
- Generated documentation may contain factual inaccuracies.
- File and character limits may exclude relevant source code.
- Large repository archives can increase memory consumption.
- Cache entries are not automatically invalidated when the
  model or summarization prompt changes.
- Source code may contain adversarial instructions that
  influence LLM-generated summaries.
- Authentication, rate limiting, and multi-tenant isolation
  are not implemented.
- The application has not been validated under production-scale load.

When using cloud LLM providers, analyzed source content
is transmitted to the configured provider.

## Future Improvements

- Bounded concurrent file summarization.
- Model-aware and prompt-aware cache invalidation.
- Repository-level overview caching.
- Token-aware context management.
- Provider retry and exponential backoff mechanisms.
- Repository archive size restrictions.
- Prompt injection resistance.
- Automated documentation quality evaluation.
- Markdown documentation export.
- Load testing and performance monitoring.
- Background processing for long-running analysis requests.

## Learning Outcomes

This project demonstrates practical application of:

- LLM application architecture.
- Structured output generation.
- Dependency inversion and provider abstraction.
- Content-based caching.
- Cache invalidation strategies.
- Cryptographic hashing.
- SQLite database operations.
- REST API design.
- Context management.
- Automated testing with test doubles.
- Performance benchmarking.
- Containerized application deployment.

## Author

**Vishvas Parmar**

Computer Engineering Graduate

Python Backend Development | Software Engineering | Generative AI

GitHub: https://github.com/vishvas2001