from __future__ import annotations

import json
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS file_summaries (
    repo_id      TEXT NOT NULL,
    file_path    TEXT NOT NULL,
    sha256       TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    updated_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (repo_id, file_path)
);
"""


class SummaryCache:
    """SQLite-backed content-addressable cache for per-file LLM summaries."""

    def __init__(self, db_path: Path | str = Path("data/repoatlas_cache.db")) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def get(self, repo_id: str, file_path: str, sha256: str) -> dict[str, Any] | None:
        """Return cached summary dict if (repo_id, file_path) exists with a matching SHA-256."""
        sql = """
        SELECT summary_json
        FROM file_summaries
        WHERE repo_id = ? AND file_path = ? AND sha256 = ?
        """
        with self._connect() as conn:
            row = conn.execute(sql, (repo_id, file_path, sha256)).fetchone()
        if row is None:
            return None
        return json.loads(row["summary_json"])

    def set(
        self,
        repo_id: str,
        file_path: str,
        sha256: str,
        summary: dict[str, Any],
    ) -> None:
        """Insert a new summary or overwrite a stale one when a file's hash changes."""
        sql = """
        INSERT INTO file_summaries (repo_id, file_path, sha256, summary_json, updated_at)
        VALUES (?, ?, ?, ?, datetime('now'))
        ON CONFLICT(repo_id, file_path) DO UPDATE SET
            sha256 = excluded.sha256,
            summary_json = excluded.summary_json,
            updated_at = datetime('now')
        """
        payload = json.dumps(summary, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(sql, (repo_id, file_path, sha256, payload))

    def clear_repo(self, repo_id: str) -> int:
        """Delete all cached entries for a given repository. Returns rows deleted."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM file_summaries WHERE repo_id = ?", (repo_id,)
            )
            return cur.rowcount

    def count(self, repo_id: str | None = None) -> int:
        """Count cached file summaries globally or for a single repository."""
        with self._connect() as conn:
            if repo_id is None:
                row = conn.execute("SELECT COUNT(*) FROM file_summaries").fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) FROM file_summaries WHERE repo_id = ?",
                    (repo_id,),
                ).fetchone()
            return int(row[0])


if __name__ == "__main__":
    # Smoke test in a temporary directory so we never leave dummy rows in data/
    with tempfile.TemporaryDirectory() as tmp:
        cache = SummaryCache(Path(tmp) / "test.db")
        sample = {
            "purpose": "FastAPI entry point",
            "key_components": ["app"],
            "dependencies": ["fastapi"],
        }

        # 1. Cold miss
        print("1. Cold lookup:", cache.get("owner/repo", "src/main.py", "hash_v1"))

        # 2. Store & hit
        cache.set("owner/repo", "src/main.py", "hash_v1", sample)
        print("2. Warm hit:   ", cache.get("owner/repo", "src/main.py", "hash_v1"))

        # 3. File changed (new SHA-256) -> automatic cache miss
        print("3. Stale hash: ", cache.get("owner/repo", "src/main.py", "hash_v2"))

        # 4. Upsert overwrites old hash instead of creating a duplicate row
        updated = {**sample, "purpose": "FastAPI entry point with auth"}
        cache.set("owner/repo", "src/main.py", "hash_v2", updated)
        print("4. Row count after upsert:", cache.count("owner/repo"))
        print("5. Updated hit:", cache.get("owner/repo", "src/main.py", "hash_v2"))
