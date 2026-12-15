from __future__ import annotations

import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from repoatlas.cache import SummaryCache
from repoatlas.compactor import AnalysisResult, RepoatlasCompactor, build_llm
from repoatlas.config import settings
from repoatlas.fetcher import fetch_repo_files, parse_github_url

STATIC_DIR = Path(__file__).parent / "static"


class AnalyzeRequest(BaseModel):
    repo_url: str = Field(
        min_length=10,
        description="Public GitHub repository URL (e.g. https://github.com/owner/repo)",
    )
    force_refresh: bool = Field(
        default=False,
        description="Clear cached file summaries for this repo before analyzing.",
    )


class AnalyzeResponse(AnalysisResult):
    duration_ms: int


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Initialize shared dependencies once at startup and clean up on shutdown."""
    cache = SummaryCache(settings.cache_db_path)
    llm = build_llm(settings)
    app.state.cache = cache
    app.state.compactor = RepoatlasCompactor(
        cache=cache,
        llm=llm,
        max_file_chars=settings.max_file_chars,
    )
    yield


app = FastAPI(
    title="Repoatlas",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/")
def serve_ui() -> FileResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="UI file not found")
    return FileResponse(index_file)


@app.get("/api/health")
def health() -> dict:
    model = (
        settings.ollama_model
        if settings.llm_provider == "ollama"
        else settings.api_model
    )
    return {
        "status": "ok",
        "provider": settings.llm_provider,
        "model": model,
        "cached_files": app.state.cache.count(),
    }


@app.post("/api/analyze", response_model=AnalyzeResponse)
def analyze_repo(payload: AnalyzeRequest) -> AnalyzeResponse:
    """
    Sync endpoint (def, not async def) because fetch_repo_files and Ollama/httpx
    calls are synchronous—FastAPI automatically executes this in a worker threadpool
    so the event loop stays responsive.
    """
    start = time.perf_counter()

    try:
        owner, repo = parse_github_url(payload.repo_url)
        repo_id = f"{owner}/{repo}"

        if payload.force_refresh:
            app.state.cache.clear_repo(repo_id)

        repo_id, files = fetch_repo_files(
            payload.repo_url,
            max_files=settings.max_files,
            max_file_bytes=settings.max_file_bytes,
        )
        result = app.state.compactor.analyze(repo_id, files)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Upstream API error ({exc.response.status_code})",
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Analysis failed: {exc}") from exc

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return AnalyzeResponse(**result.model_dump(), duration_ms=elapsed_ms)
