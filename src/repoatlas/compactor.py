from __future__ import annotations

import time
import json
import sys
from typing import Protocol, TypeVar

import httpx
import ollama
from pydantic import BaseModel, Field

from repoatlas.cache import SummaryCache
from repoatlas.config import Settings, settings
from repoatlas.fetcher import SourceFile, fetch_repo_files

T = TypeVar("T", bound=BaseModel)


# ---------------------------------------------------------------------------
# Pydantic v2 Output Schemas
# ---------------------------------------------------------------------------

class FileSummary(BaseModel):
    purpose: str = Field(
        description="1-2 concise sentences explaining what this file does."
    )
    key_components: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Main classes, functions, endpoints, or configs defined here.",
    )
    dependencies: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Notable external libraries or internal modules imported.",
    )


class RepoOverview(BaseModel):
    project_summary: str = Field(
        min_length=20,
        description="2-3 sentences describing what the project does and who it is for.",
    )
    tech_stack: list[str] = Field(
        min_length=1,
        max_length=12,
        description="Non-empty list of languages, frameworks, databases, and libraries found in the summaries (e.g. 'Python', 'FastAPI', 'LangGraph').",
    )
    architecture_layers: list[str] = Field(
        min_length=2,
        max_length=6,
        description="3-6 bullets in the format 'layer_name: one-sentence responsibility' explaining how major modules interact.",
    )
    entry_points: list[str] = Field(
        min_length=1,
        description="Main files or commands used to run the project.",
    )
    setup_notes: str = Field(
        min_length=10,
        description="Brief notes on how to install/run based on config files seen.",
    )


class FileAnalysis(BaseModel):
    path: str
    cached: bool
    summary: FileSummary


class AnalysisResult(BaseModel):
    repo_id: str
    total_files: int
    cache_hits: int
    llm_calls: int
    overview: RepoOverview
    files: list[FileAnalysis]


# ---------------------------------------------------------------------------
# Provider Abstraction (makes pytest mocking trivial)
# ---------------------------------------------------------------------------

class StructuredLLM(Protocol):
    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        max_retries: int = 4,
    ) -> T:
        schema_str = json.dumps(schema.model_json_schema())
        full_system = (
            f"{system_prompt}\n"
            f"Respond ONLY with valid JSON matching this JSON Schema:\n{schema_str}"
        )

        payload = {
            "model": self.model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": full_system},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        resp: httpx.Response | None = None
        for attempt in range(max_retries + 1):
            resp = httpx.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=45.0,
            )
            if resp.status_code not in (429, 502, 503, 504):
                break
            if attempt == max_retries:
                break

            retry_after = resp.headers.get("retry-after")
            try:
                wait_seconds = min(float(retry_after), 20.0) if retry_after else float(2 ** (attempt + 1))
            except ValueError:
                wait_seconds = float(2 ** (attempt + 1))
            time.sleep(wait_seconds)

        assert resp is not None
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"].strip()

        if content.startswith("```"):
            content = content.strip("`").removeprefix("json").strip()

        return schema.model_validate_json(content)

class OllamaLLM:
    """Local provider using Ollama's grammar-constrained structured output."""

    def __init__(self, model: str, num_ctx: int = 4096) -> None:
        self.model = model
        self.num_ctx = num_ctx

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
    ) -> T:
        response = ollama.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            format=schema.model_json_schema(),
            think=False,
            options={
                "num_ctx": self.num_ctx,
                "temperature": 0.0,
            },
        )
        return schema.model_validate_json(response.message.content)


class OpenAICompatLLM:
    """Cloud provider using plain httpx (no extra SDK required)."""

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        if not api_key:
            raise ValueError("API_KEY must be set when LLM_PROVIDER=openai_compat")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
    ) -> T:
        schema_str = json.dumps(schema.model_json_schema())
        full_system = (
            f"{system_prompt}\n"
            f"Respond ONLY with valid JSON matching this JSON Schema:\n{schema_str}"
        )

        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": full_system},
                    {"role": "user", "content": user_prompt},
                ],
            },
            timeout=45.0,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"].strip()

        # Defensive cleanup if a cloud model wraps JSON in markdown fences
        if content.startswith("```"):
            content = content.strip("`").removeprefix("json").strip()

        return schema.model_validate_json(content)


def build_llm(cfg: Settings = settings) -> StructuredLLM:
    if cfg.llm_provider == "ollama":
        return OllamaLLM(model=cfg.ollama_model, num_ctx=cfg.ollama_num_ctx)
    return OpenAICompatLLM(
        base_url=cfg.api_base_url,
        api_key=cfg.api_key,
        model=cfg.api_model,
    )


# ---------------------------------------------------------------------------
# Two-Stage Map-Reduce Compactor
# ---------------------------------------------------------------------------

MAP_SYSTEM_PROMPT = (
    "You are a senior software engineer documenting a codebase. "
    "Summarize the given source file accurately and concisely in JSON. "
    "Do not invent components or libraries that are not present in the code."
)

REDUCE_SYSTEM_PROMPT = (
    "You are a staff software architect writing an architectural overview of a repository. "
    "Using ONLY the provided file tree and per-file summaries, synthesize a clear, accurate "
    "RepoOverview in JSON. Do not guess features that are not supported by the summaries."
)


class RepoatlasCompactor:
    def __init__(
        self,
        cache: SummaryCache,
        llm: StructuredLLM,
        max_file_chars: int = settings.max_file_chars,
    ) -> None:
        self.cache = cache
        self.llm = llm
        self.max_file_chars = max_file_chars

    def _summarize_file(self, repo_id: str, src: SourceFile) -> tuple[FileSummary, bool]:
        """Stage 1 (Map): Return (FileSummary, was_cached)."""
        cached_dict = self.cache.get(repo_id, src.path, src.sha256)
        if cached_dict is not None:
            return FileSummary.model_validate(cached_dict), True

        snippet = src.content[: self.max_file_chars]
        if len(src.content) > self.max_file_chars:
            snippet += "\n... [truncated]"

        user_prompt = f"File path: {src.path}\n\nSource code:\n```\n{snippet}\n```"
        summary = self.llm.generate_json(
            system_prompt=MAP_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema=FileSummary,
        )
        self.cache.set(repo_id, src.path, src.sha256, summary.model_dump())
        return summary, False

    def _synthesize_overview(
        self,
        repo_id: str,
        file_analyses: list[FileAnalysis],
    ) -> RepoOverview:
        """Stage 2 (Reduce): Combine compact file summaries into one RepoOverview."""
        tree_block = "\n".join(f"- {item.path}" for item in file_analyses)
        summaries_block = "\n\n".join(
            f"### {item.path}\n"
            f"Purpose: {item.summary.purpose}\n"
            f"Components: {', '.join(item.summary.key_components) or 'none'}\n"
            f"Dependencies: {', '.join(item.summary.dependencies) or 'none'}"
            for item in file_analyses
        )

        user_prompt = (
            f"Repository: {repo_id}\n\n"
            f"File tree ({len(file_analyses)} files):\n{tree_block}\n\n"
            f"Per-file summaries:\n{summaries_block}"
        )
        return self.llm.generate_json(
            system_prompt=REDUCE_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema=RepoOverview,
        )

    def analyze(self, repo_id: str, files: list[SourceFile]) -> AnalysisResult:
        file_analyses: list[FileAnalysis] = []
        cache_hits = 0
        llm_calls = 0

        for src in files:
            summary, was_cached = self._summarize_file(repo_id, src)
            if was_cached:
                cache_hits += 1
            else:
                llm_calls += 1
            file_analyses.append(
                FileAnalysis(path=src.path, cached=was_cached, summary=summary)
            )

        overview = self._synthesize_overview(repo_id, file_analyses)
        llm_calls += 1

        return AnalysisResult(
            repo_id=repo_id,
            total_files=len(files),
            cache_hits=cache_hits,
            llm_calls=llm_calls,
            overview=overview,
            files=file_analyses,
        )


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "https://github.com/vishvas2001/MultiModel-Research-Agent"
    repo_id, extracted = fetch_repo_files(
        target,
        max_files=settings.max_files,
        max_file_bytes=settings.max_file_bytes,
    )
    compactor = DoclifyCompactor(
        cache=SummaryCache(settings.cache_db_path),
        llm=build_llm(settings),
    )
    result = compactor.analyze(repo_id, extracted)
    print(f"\nRepo: {result.repo_id}")
    print(f"Files: {result.total_files} | Cache hits: {result.cache_hits} | LLM calls: {result.llm_calls}")
    print(f"\nSummary:\n{result.overview.project_summary}")
    print(f"\nTech stack: {', '.join(result.overview.tech_stack)}")
    print("\nArchitecture layers:")
    for layer in result.overview.architecture_layers:
        print(f"  - {layer}")