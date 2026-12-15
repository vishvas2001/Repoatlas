from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import TypeVar

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from repoatlas.cache import SummaryCache
from repoatlas.compactor import FileSummary, RepoatlasCompactor, RepoOverview
from repoatlas.fetcher import SourceFile, fetch_repo_files, parse_github_url
from repoatlas.main import app

T = TypeVar("T", bound=BaseModel)


# ---------------------------------------------------------------------------
# Test Double (implements StructuredLLM Protocol without inheriting anything)
# ---------------------------------------------------------------------------


class FakeLLM:
    def __init__(self) -> None:
        self.calls = 0

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
    ) -> T:
        self.calls += 1
        if schema is FileSummary:
            return FileSummary(
                purpose="Handles core application logic.",
                key_components=["main", "handler"],
                dependencies=["fastapi"],
            )
        if schema is RepoOverview:
            return RepoOverview(
                project_summary="A clean Python web service built with FastAPI for testing.",
                tech_stack=["Python", "FastAPI"],
                architecture_layers=[
                    "API Layer: Exposes HTTP endpoints.",
                    "Core Layer: Processes business logic.",
                ],
                entry_points=["src/app.py"],
                setup_notes="Install dependencies with uv sync and run uvicorn.",
            )
        raise AssertionError(f"Unexpected schema: {schema}")


def _make_zip_bytes(entries: dict[str, bytes | str]) -> bytes:
    """Build an in-memory GitHub-style zipball for testing."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            raw = data.encode("utf-8") if isinstance(data, str) else data
            zf.writestr(f"owner-repo-a1b2c3d/{name}", raw)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 1. Fetcher Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/octocat/hello-world", ("octocat", "hello-world")),
        ("https://github.com/octocat/hello-world/", ("octocat", "hello-world")),
        ("https://github.com/octocat/hello-world.git", ("octocat", "hello-world")),
        (
            "https://github.com/octocat/hello-world/tree/main/src",
            ("octocat", "hello-world"),
        ),
    ],
)
def test_parse_github_url_valid(url: str, expected: tuple[str, str]) -> None:
    assert parse_github_url(url) == expected


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://github.com/owner/repo",
        "https://gitlab.com/owner/repo",
        "https://github.com/only-owner",
        "not-a-url",
    ],
)
def test_parse_github_url_invalid(bad_url: str) -> None:
    with pytest.raises(ValueError):
        parse_github_url(bad_url)


def test_fetch_repo_files_filters_gitignore_junk_and_binaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    zip_bytes = _make_zip_bytes(
        {
            ".gitignore": "ignored.py\nsecret_dir/\n",
            "src/app.py": "print('hello')",
            "ignored.py": "print('skip via gitignore')",
            "secret_dir/keys.py": "API_KEY='123'",
            "node_modules/pkg/index.js": "module.exports = {}",
            "assets/logo.png": b"\x89PNG\r\n\x1a\n",
            "weird.bin": b"\x80\x81\x82\xff",
        }
    )

    class DummyResponse:
        status_code = 200
        content = zip_bytes

        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr("repoatlas.fetcher.httpx.get", lambda *a, **kw: DummyResponse())

    repo_id, files = fetch_repo_files("https://github.com/owner/repo")
    assert repo_id == "owner/repo"
    assert [f.path for f in files] == [".gitignore", "src/app.py"]


# ---------------------------------------------------------------------------
# 2. Cache Tests
# ---------------------------------------------------------------------------


def test_cache_hit_invalidation_and_upsert(tmp_path: Path) -> None:
    cache = SummaryCache(tmp_path / "cache.db")
    v1 = {"purpose": "v1", "key_components": [], "dependencies": []}
    v2 = {"purpose": "v2", "key_components": [], "dependencies": []}

    assert cache.get("owner/repo", "src/app.py", "hash1") is None

    cache.set("owner/repo", "src/app.py", "hash1", v1)
    assert cache.get("owner/repo", "src/app.py", "hash1") == v1
    assert cache.get("owner/repo", "src/app.py", "hash2") is None  # Stale hash misses

    cache.set("owner/repo", "src/app.py", "hash2", v2)
    assert cache.count("owner/repo") == 1  # Upsert overwrote instead of duplicating
    assert cache.get("owner/repo", "src/app.py", "hash2") == v2


# ---------------------------------------------------------------------------
# 3. Compactor Tests (Map-Reduce + Caching)
# ---------------------------------------------------------------------------


def test_compactor_uses_cache_on_second_run(tmp_path: Path) -> None:
    cache = SummaryCache(tmp_path / "cache.db")
    llm = FakeLLM()
    compactor = RepoatlasCompactor(cache=cache, llm=llm)

    files = [
        SourceFile(path="src/a.py", content="def a(): pass", size=13, sha256="aaa"),
        SourceFile(path="src/b.py", content="def b(): pass", size=13, sha256="bbb"),
    ]

    # Run 1 (cold): 2 Map calls + 1 Reduce call = 3 LLM calls
    first = compactor.analyze("owner/repo", files)
    assert first.cache_hits == 0
    assert first.llm_calls == 3

    # Run 2 (warm): 2 cache hits + 1 Reduce call = 1 LLM call
    second = compactor.analyze("owner/repo", files)
    assert second.cache_hits == 2
    assert second.llm_calls == 1
    assert all(f.cached for f in second.files)


# ---------------------------------------------------------------------------
# 4. FastAPI Endpoint Tests
# ---------------------------------------------------------------------------


def test_api_health_and_analyze_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample_files = [
        SourceFile(path="src/app.py", content="print('ok')", size=11, sha256="abc123")
    ]
    monkeypatch.setattr(
        "repoatlas.main.fetch_repo_files",
        lambda *a, **kw: ("owner/repo", sample_files),
    )

    with TestClient(app) as client:
        # Inject isolated test dependencies after lifespan runs
        test_cache = SummaryCache(tmp_path / "api_test.db")
        app.state.cache = test_cache
        app.state.compactor = RepoatlasCompactor(cache=test_cache, llm=FakeLLM())

        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # Invalid URL returns 400 Bad Request
        bad = client.post("/api/analyze", json={"repo_url": "https://gitlab.com/a/b"})
        assert bad.status_code == 400

        # Valid URL returns 200 with structured RepoOverview + latency
        ok = client.post(
            "/api/analyze", json={"repo_url": "https://github.com/owner/repo"}
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["repo_id"] == "owner/repo"
        assert body["cache_hits"] == 0
        assert body["llm_calls"] == 2
        assert body["duration_ms"] >= 0
