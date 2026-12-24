"""Project scanner for BuildToPost.

Walks a project directory and extracts:
  1. PRD/TRD files (primary source of intent)
  2. README.md
  3. Manifest files (for stack detection)
  4. Git log
  5. Code signatures fallback (regex-based, central files only)

All extracted text passes through redact_secrets() before leaving this module.
"""

from __future__ import annotations

import fnmatch
import json
import re
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

import httpx
from rich.console import Console

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None  # type: ignore[assignment]

console = Console(stderr=True)

# ---------------------------------------------------------------------------
# File name matchers
# ---------------------------------------------------------------------------

# Priority 1 — PRD/TRD/spec docs (case-insensitive basename match)
# Matches: PRD.md, TRD.md, spec.md, requirements.md, BuildToPost_PRD.md, my-app-TRD.md, etc.
_PRD_PATTERNS = re.compile(
    r"(^|[_\-\s\.])?(prd|trd|spec|requirements|product.requirements|technical.requirements)([_\-\s\.]|$)",
    re.IGNORECASE,
)

# Priority 2 — README
_README_PATTERN = re.compile(r"^readme(\.(md|txt|rst))?$", re.IGNORECASE)

# Priority 3 — Manifest files (exact names, case-sensitive)
_MANIFEST_NAMES = {
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "composer.json",
    "Gemfile",
    "mix.exs",
    "pubspec.yaml",
    "Package.swift",
    "CMakeLists.txt",
    "setup.py",
    "setup.cfg",
}

# ---------------------------------------------------------------------------
# Secret redaction patterns
# ---------------------------------------------------------------------------

_SECRET_PATTERNS: List[re.Pattern[str]] = [
    # Generic key=value assignments (api_key=, secret=, token=, password=, etc.)
    re.compile(
        r'(?i)(api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key'
        r'|password|passwd|pwd|secret|token)\s*[:=]\s*["\']?[\w\-./+]{8,}["\']?',
        re.IGNORECASE,
    ),
    # OpenAI/Anthropic/Groq/Google API keys
    re.compile(r'\b(sk-[a-zA-Z0-9\-_]{20,}|ant-[a-zA-Z0-9\-_]{20,}|gsk_[a-zA-Z0-9]{20,}|AIza[0-9A-Za-z\-_]{35})', re.IGNORECASE),
    # AWS access key IDs
    re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
    # AWS secret-like base64 blobs following common AWS patterns
    re.compile(r'(?i)aws.{0,30}secret.{0,30}["\']?[A-Za-z0-9/+=]{40}["\']?'),
    # Bearer tokens in headers
    re.compile(r'(?i)bearer\s+[A-Za-z0-9\-_=+/]{20,}'),
    # GitHub PATs
    re.compile(r'\bgh[pousr]_[A-Za-z0-9]{36,}\b'),
    # Generic hex secrets (32+ chars)
    re.compile(r'(?i)(secret|key|token)\s*[:=]\s*["\']?[0-9a-fA-F]{32,}["\']?'),
]

_REDACTION_PLACEHOLDER = "[REDACTED]"


def redact_secrets(text: str) -> str:
    """Apply all secret-pattern redactions to *text*."""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(_REDACTION_PLACEHOLDER, text)
    return text


# ---------------------------------------------------------------------------
# Git log extraction
# ---------------------------------------------------------------------------

def _is_public_http_url(url: str) -> bool:
    """Return True if url is a non-local http(s) URL."""
    u = url.strip()
    if not u.startswith(("http://", "https://")):
        return False
    lower = u.lower()
    return not any(h in lower for h in ("localhost", "127.0.0.1", "0.0.0.0"))


def _parse_github_slug(remote_url: str) -> Optional[str]:
    """Extract 'owner/repo' from a GitHub remote URL, or None if not GitHub."""
    match = re.search(
        r"github\.com[:/](?P<owner>[^/]+)/(?P<repo>[^/\s]+?)(?:\.git)?/?$",
        remote_url.strip(),
    )
    if not match:
        return None
    return f"{match.group('owner')}/{match.group('repo')}"


def _detect_project_links(project_root: Path) -> Tuple[Optional[str], Optional[str]]:
    """Detect public GitHub repo URL and production/live URL if available.

    Prefers `gh` CLI when logged in; falls back to `git remote` + GitHub public API.
    Never returns private or internal repository URLs.
    """
    github_url: Optional[str] = None
    production_url: Optional[str] = None

    # 1. Prefer GitHub CLI (`gh`) if installed and authenticated
    try:
        proc = subprocess.run(
            ["gh", "repo", "view", "--json", "url,visibility,homepageUrl"],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            if str(data.get("visibility", "")).upper() == "PUBLIC":
                url = (data.get("url") or "").strip()
                if url:
                    github_url = url
            homepage = (data.get("homepageUrl") or "").strip()
            if homepage and _is_public_http_url(homepage):
                production_url = homepage
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError):
        pass

    # 2. Fallback: git remote + unauthenticated GitHub REST API (succeeds only for public repos)
    if github_url is None:
        try:
            remote_proc = subprocess.run(
                ["git", "remote", "get-url", "origin"],
                cwd=str(project_root),
                capture_output=True,
                text=True,
                timeout=3,
            )
            if remote_proc.returncode == 0 and remote_proc.stdout.strip():
                slug = _parse_github_slug(remote_proc.stdout)
                if slug:
                    resp = httpx.get(
                        f"https://api.github.com/repos/{slug}",
                        headers={"Accept": "application/vnd.github+json"},
                        timeout=5.0,
                    )
                    if resp.status_code == 200:
                        repo_data = resp.json()
                        if repo_data.get("private") is False:
                            github_url = repo_data.get("html_url") or f"https://github.com/{slug}"
                            homepage = (repo_data.get("homepage") or "").strip()
                            if not production_url and homepage and _is_public_http_url(homepage):
                                production_url = homepage
        except (subprocess.SubprocessError, OSError, httpx.HTTPError, ValueError):
            pass

    # 3. Fallback for production URL from package.json / pyproject.toml
    if production_url is None:
        pkg_json = project_root / "package.json"
        if pkg_json.is_file():
            try:
                pkg = json.loads(pkg_json.read_text(encoding="utf-8", errors="replace"))
                hp = (pkg.get("homepage") or "").strip()
                if hp and _is_public_http_url(hp) and "github.com/" not in hp.lower():
                    production_url = hp
            except (OSError, ValueError):
                pass

    if production_url is None and tomllib is not None:
        pyproject = project_root / "pyproject.toml"
        if pyproject.is_file():
            try:
                py_data = tomllib.loads(pyproject.read_text(encoding="utf-8", errors="replace"))
                urls = py_data.get("project", {}).get("urls", {})
                if isinstance(urls, dict):
                    for key in ("Homepage", "homepage", "Website", "website", "Live", "live", "Demo", "demo"):
                        val = str(urls.get(key) or "").strip()
                        if val and _is_public_http_url(val) and "github.com/" not in val.lower():
                            production_url = val
                            break
            except (OSError, ValueError):
                pass

    return github_url, production_url


def _extract_git_log(project_root: Path) -> Optional[str]:
    """Return git log as a string, or None if not a git repo."""
    try:
        # Count commits first
        result = subprocess.run(
            ["git", "rev-list", "--count", "HEAD"],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return None

        commit_count = int(result.stdout.strip())

        if commit_count < 200:
            # Full log for small repos
            log_result = subprocess.run(
                ["git", "log", "--pretty=format:%h %s (%an, %ar)"],
                cwd=str(project_root),
                capture_output=True,
                text=True,
                timeout=15,
            )
        else:
            # Oneline summary for large repos
            log_result = subprocess.run(
                ["git", "log", "--oneline", "-100"],
                cwd=str(project_root),
                capture_output=True,
                text=True,
                timeout=15,
            )

        if log_result.returncode == 0 and log_result.stdout.strip():
            return f"[Git log — {commit_count} commits total]\n{log_result.stdout.strip()}"
        return None

    except (subprocess.TimeoutExpired, FileNotFoundError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Code signature extraction (lightweight regex, fallback only)
# ---------------------------------------------------------------------------

_SIGNATURE_PATTERNS = [
    # Python functions/classes
    re.compile(r'^(?:async\s+)?def\s+(\w+)\s*\(', re.MULTILINE),
    re.compile(r'^class\s+(\w+)\s*[:(]', re.MULTILINE),
    # JavaScript/TypeScript functions/classes/exports
    re.compile(r'(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(', re.MULTILINE),
    re.compile(r'(?:export\s+)?class\s+(\w+)\s*[{(]', re.MULTILINE),
    re.compile(r'(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\(', re.MULTILINE),
    # Go functions
    re.compile(r'^func\s+(?:\(\w+\s+\*?\w+\)\s+)?(\w+)\s*\(', re.MULTILINE),
    # Rust functions
    re.compile(r'^(?:pub\s+)?fn\s+(\w+)\s*[(<]', re.MULTILINE),
]


def _extract_signatures(file_path: Path) -> str:
    """Extract function/class names from a file using lightweight regex."""
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""

    names: List[str] = []
    for pattern in _SIGNATURE_PATTERNS:
        names.extend(pattern.findall(text))

    if not names:
        return ""

    unique_names = list(dict.fromkeys(names))  # preserve order, dedupe
    return f"[Signatures from {file_path.name}]\n" + ", ".join(unique_names[:50])


# ---------------------------------------------------------------------------
# Main scanner
# ---------------------------------------------------------------------------

def scan_project(
    path: str,
    excluded_dirs: List[str] | None = None,
    max_files: int = 300,
    max_file_bytes: int = 512_000,
) -> Tuple[str, str]:
    """Scan a project directory and return (scanned_profile, detected_stack).

    *scanned_profile* is the full text profile sent to the LLM.
    *detected_stack* is a one-line summary of the detected tech stack.

    All text passes through redact_secrets() before being returned.
    """
    project_root = Path(path).resolve()

    if excluded_dirs is None:
        excluded_dirs = [
            ".git", "node_modules", "venv", ".venv", "dist", "build",
            "__pycache__", ".next", ".nuxt", "target", "out", ".cache",
            "coverage", ".tox",
        ]

    # Also never scan the tool's own state directory
    excluded_dirs = list(excluded_dirs) + [".buildtopost"]

    sections: List[str] = []
    prd_trd_found: List[str] = []
    readme_found: List[str] = []
    manifest_found: List[str] = []
    all_files: List[Path] = []
    skipped_large: List[str] = []
    files_scanned = 0

    def _is_excluded(p: Path) -> bool:
        for part in p.parts:
            for excl in excluded_dirs:
                if fnmatch.fnmatch(part, excl):
                    return True
        return False

    def _is_binary(p: Path) -> bool:
        """Quick binary check: read first 8KB and look for null bytes."""
        try:
            chunk = p.read_bytes()[:8192]
            return b"\x00" in chunk
        except OSError:
            return True

    # Gather all non-excluded files first (respecting size ceiling)
    for file_path in sorted(project_root.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(project_root)
        if _is_excluded(rel):
            continue
        # Never open .env* files
        if fnmatch.fnmatch(file_path.name.lower(), ".env*"):
            continue
        if file_path.stat().st_size > max_file_bytes:
            skipped_large.append(str(rel))
            continue
        if _is_binary(file_path):
            continue
        all_files.append(file_path)

    if skipped_large:
        console.print(
            f"[yellow][WARNING] Skipped {len(skipped_large)} file(s) over 500KB size limit.[/yellow]"
        )

    # --- Priority 1: PRD/TRD ---
    for fp in all_files:
        if _PRD_PATTERNS.search(fp.name):
            try:
                content = fp.read_text(encoding="utf-8", errors="replace")
                prd_trd_found.append(f"[{fp.name}]\n{content}")
                files_scanned += 1
            except OSError:
                pass

    if prd_trd_found:
        sections.append("=== PRD / TRD / Spec Documents ===\n" + "\n\n".join(prd_trd_found))

    # --- Priority 2: README ---
    for fp in all_files:
        if _README_PATTERN.match(fp.name):
            try:
                content = fp.read_text(encoding="utf-8", errors="replace")
                readme_found.append(f"[{fp.name}]\n{content}")
                files_scanned += 1
            except OSError:
                pass

    if readme_found:
        sections.append("=== README ===\n" + "\n\n".join(readme_found))

    # --- Priority 3: Manifest files ---
    for fp in all_files:
        if fp.name in _MANIFEST_NAMES and files_scanned < max_files:
            try:
                content = fp.read_text(encoding="utf-8", errors="replace")
                manifest_found.append(f"[{fp.name}]\n{content}")
                files_scanned += 1
            except OSError:
                pass

    if manifest_found:
        sections.append("=== Manifest / Dependency Files ===\n" + "\n\n".join(manifest_found))

    # --- Priority 4: Git log ---
    git_log = _extract_git_log(project_root)
    if git_log:
        sections.append("=== Git History ===\n" + git_log)

    # --- Project Links (public GitHub repo & production URL) ---
    github_url, production_url = _detect_project_links(project_root)
    link_lines: List[str] = []
    if github_url:
        link_lines.append(f"GitHub Repository (public): {github_url}")
    if production_url:
        link_lines.append(f"Production / Live URL: {production_url}")
    if link_lines:
        sections.append("=== Project Links ===\n" + "\n".join(link_lines))

    # --- Priority 5: Code signatures (fallback) ---
    if files_scanned < max_files:
        # Pick "central" files: largest files by size (up to 3)
        non_priority = [
            fp for fp in all_files
            if not _PRD_PATTERNS.search(fp.name)
            and not _README_PATTERN.match(fp.name)
            and fp.name not in _MANIFEST_NAMES
        ]
        non_priority.sort(key=lambda p: p.stat().st_size, reverse=True)
        central_files = non_priority[:3]

        sigs: List[str] = []
        for fp in central_files:
            sig = _extract_signatures(fp)
            if sig:
                sigs.append(sig)
                files_scanned += 1

        if sigs:
            sections.append("=== Code Signatures (central files) ===\n" + "\n\n".join(sigs))

    if files_scanned >= max_files:
        console.print(
            f"[yellow][WARNING] File cap ({max_files}) reached. "
            "Some files were not scanned.[/yellow]"
        )

    # Combine and redact
    raw_profile = "\n\n".join(sections)
    scanned_profile = redact_secrets(raw_profile)

    # Derive detected_stack from manifests + file extensions
    detected_stack = _derive_stack(manifest_found, all_files)

    return scanned_profile, detected_stack


# ---------------------------------------------------------------------------
# Stack detection
# ---------------------------------------------------------------------------

_MANIFEST_STACK_MAP = {
    "package.json": "Node.js / JavaScript",
    "requirements.txt": "Python",
    "pyproject.toml": "Python",
    "setup.py": "Python",
    "setup.cfg": "Python",
    "Cargo.toml": "Rust",
    "go.mod": "Go",
    "pom.xml": "Java (Maven)",
    "build.gradle": "Java / Kotlin (Gradle)",
    "build.gradle.kts": "Kotlin (Gradle)",
    "composer.json": "PHP",
    "Gemfile": "Ruby",
    "mix.exs": "Elixir",
    "pubspec.yaml": "Dart / Flutter",
    "Package.swift": "Swift",
    "CMakeLists.txt": "C/C++ (CMake)",
}

_EXT_STACK_MAP = {
    ".py": "Python",
    ".js": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript/React",
    ".jsx": "React",
    ".rs": "Rust",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
    ".rb": "Ruby",
    ".php": "PHP",
    ".ex": "Elixir",
    ".exs": "Elixir",
    ".dart": "Dart",
    ".swift": "Swift",
    ".c": "C",
    ".cpp": "C++",
    ".cs": "C#",
}

_FRAMEWORK_HINTS = {
    "fastapi": "FastAPI",
    "flask": "Flask",
    "django": "Django",
    "express": "Express",
    "next": "Next.js",
    "nuxt": "Nuxt.js",
    "react": "React",
    "vue": "Vue",
    "angular": "Angular",
    "svelte": "Svelte",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "prisma": "Prisma",
    "sqlalchemy": "SQLAlchemy",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "terraform": "Terraform",
}


def _derive_stack(manifest_contents: List[str], all_files: List[Path]) -> str:
    """Produce a one-line stack summary from manifests and file extensions."""
    found: dict[str, bool] = {}

    # From manifest file names
    for entry in manifest_contents:
        for mname, stack in _MANIFEST_STACK_MAP.items():
            if entry.startswith(f"[{mname}]"):
                found[stack] = True
                # Scan manifest content for framework hints
                lower = entry.lower()
                for hint, label in _FRAMEWORK_HINTS.items():
                    if hint in lower:
                        found[label] = True

    # From file extensions
    ext_counts: dict[str, int] = {}
    for fp in all_files:
        ext = fp.suffix.lower()
        if ext in _EXT_STACK_MAP:
            ext_counts[ext] = ext_counts.get(ext, 0) + 1

    if ext_counts:
        # Top extension by count
        top_ext = max(ext_counts, key=lambda e: ext_counts[e])
        lang = _EXT_STACK_MAP[top_ext]
        if lang not in found:
            found[lang] = True

    if not found:
        return "Unknown (no recognizable stack indicators found)"

    return ", ".join(found.keys())
