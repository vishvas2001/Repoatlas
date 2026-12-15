from __future__ import annotations

import hashlib
import io
import sys
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urlparse

import httpx
import pathspec

IGNORED_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    ".pytest_cache",
    ".mypy_cache",
}

IGNORED_FILENAMES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "uv.lock",
    "poetry.lock",
    "Cargo.lock",
}

IGNORED_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".svg",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".woff",
    ".woff2",
    ".ttf",
    ".mp4",
    ".mp3",
    ".exe",
    ".dll",
    ".pyc",
    ".db",
    ".sqlite",
    ".min.js",
    ".min.css",
)


@dataclass
class SourceFile:
    path: str
    content: str
    size: int
    sha256: str


def parse_github_url(url: str) -> tuple[str, str]:
    """Extract (owner, repo) from a public GitHub URL."""
    parsed = urlparse(url.strip())

    if parsed.scheme not in ("http", "https"):
        raise ValueError("URL must start with http:// or https://")

    if parsed.netloc.lower() not in ("github.com", "www.github.com"):
        raise ValueError("Only github.com repository URLs are supported")

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        raise ValueError("URL must include both owner and repository name")

    owner = parts[0]
    repo = parts[1].removesuffix(".git")
    return owner, repo


def _strip_root_prefix(zip_member_name: str) -> str:
    """Remove GitHub's dynamic top-level folder (e.g. 'owner-repo-a1b2c3d/')."""
    parts = zip_member_name.split("/", 1)
    return parts[1] if len(parts) == 2 else ""


def _load_gitignore(zf: zipfile.ZipFile) -> pathspec.PathSpec | None:
    """Find and compile the repository's root .gitignore, if present."""
    for info in zf.infolist():
        if info.is_dir():
            continue
        if _strip_root_prefix(info.filename) == ".gitignore":
            raw = zf.read(info)
            lines = raw.decode("utf-8", errors="ignore").splitlines()
            return pathspec.PathSpec.from_lines("gitignore", lines)
    return None


def _should_skip(rel_path: str, gitignore_spec: pathspec.PathSpec | None) -> bool:
    """Return True if a file is noise, binary, or matched by .gitignore."""
    posix_path = PurePosixPath(rel_path)

    # 1. Skip known junk directories anywhere in the path
    if any(part in IGNORED_DIRS for part in posix_path.parts):
        return True

    # 2. Skip lockfiles and known binary/minified extensions
    if posix_path.name in IGNORED_FILENAMES:
        return True
    if rel_path.lower().endswith(IGNORED_EXTENSIONS):
        return True

    # 3. Respect the repository's own .gitignore rules
    return bool(gitignore_spec and gitignore_spec.match_file(rel_path))


def fetch_repo_files(
    repo_url: str,
    max_files: int = 40,
    max_file_bytes: int = 50_000,
    github_token: str = "",
) -> tuple[str, list[SourceFile]]:
    """Download a public GitHub repo zipball in memory and return filtered source files."""
    owner, repo = parse_github_url(repo_url)

    headers = {"User-Agent": "repoatlas-app"}
    if github_token:
        zip_url = f"https://api.github.com/repos/{owner}/{repo}/zipball"
        headers["Accept"] = "application/vnd.github+json"
        headers["Authorization"] = f"Bearer {github_token}"
    else:
        zip_url = f"https://github.com/{owner}/{repo}/archive/HEAD.zip"

    try:
        resp = httpx.get(
            zip_url,
            headers=headers,
            follow_redirects=True,
            timeout=30.0,
        )
    except httpx.RequestError as exc:
        raise ValueError(f"Network error while contacting GitHub: {exc}") from exc

    if resp.status_code == 404:
        raise ValueError(f"Repository '{owner}/{repo}' not found or is private")
    if resp.status_code in (403, 429):
        raise ValueError(
            "GitHub rate limit exceeded. Add GITHUB_TOKEN in .env or try again later."
        )
    resp.raise_for_status()

    files: list[SourceFile] = []

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        gitignore_spec = _load_gitignore(zf)

        for info in zf.infolist():
            if info.is_dir():
                continue

            rel_path = _strip_root_prefix(info.filename)
            if not rel_path:
                continue

            if info.file_size == 0 or info.file_size > max_file_bytes:
                continue

            if _should_skip(rel_path, gitignore_spec):
                continue

            raw_bytes = zf.read(info)
            try:
                content = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                # Unknown binary file (e.g., custom asset or compiled artifact)
                continue

            sha256 = hashlib.sha256(raw_bytes).hexdigest()
            files.append(
                SourceFile(
                    path=rel_path,
                    content=content,
                    size=len(raw_bytes),
                    sha256=sha256,
                )
            )

    if not files:
        raise ValueError("No readable source files found in repository")

    files.sort(key=lambda f: f.path)
    return f"{owner}/{repo}", files[:max_files]


if __name__ == "__main__":
    target = (
        sys.argv[1]
        if len(sys.argv) > 1
        else "https://github.com/vishvas2001/MultiModel-Research-Agent"
    )
    repo_id, extracted = fetch_repo_files(target)
    print(f"Repo: {repo_id} | Kept {len(extracted)} files:")
    for f in extracted:
        print(f"  - {f.path} ({f.size} bytes, sha256={f.sha256[:8]}...)")
