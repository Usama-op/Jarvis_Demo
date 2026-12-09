"""Static integrity, cleanup, and frontend wiring checks for Jarvis V12 Public Demo."""
from __future__ import annotations

import ast
import re
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parent.parent

TEXT_EXTENSIONS = {".py", ".html", ".txt", ".md", ".example"}

FORBIDDEN_FILES = {
    "package.json",
    "package-lock.json",
    "tsconfig.json",
    "vite.config.ts",
    "vite.config.js",
    "main.js",
    "server.ts",
    "server.js",
    "run.bat",
}

FORBIDDEN_DIR_NAMES = {
    "node_modules",
    "dist",
    "build",
    "electron",
    "python_engine",
    "src",
}

# Created by setup, git or test runs: not part of the project.
LOCAL_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache"}


def _project_files(pattern: str):
    return [p for p in DEMO_ROOT.rglob(pattern) if not LOCAL_DIRS.intersection(p.relative_to(DEMO_ROOT).parts)]


FORBIDDEN_CODE_PATTERNS = [
    (re.compile(r"\bimport\s+three\b|\bTHREE\."), "Three.js dependency reference"),
    (re.compile(r"\bmaplibregl\b|\bMapLibre\b", re.IGNORECASE), "Globe/MapLibre reference"),
    (re.compile(r"\bmediapipe\b", re.IGNORECASE), "MediaPipe vision reference"),
    (re.compile(r"\bpyautogui\b", re.IGNORECASE), "Removed pyautogui dependency"),
    (re.compile(r"\bsqlite3\b|\bmemory\.db\b", re.IGNORECASE), "Removed SQLite memory DB"),
    (re.compile(r"\bplaywright\b|\bselenium\b|\bbrowser_use\b", re.IGNORECASE), "Browser automation lib"),
    (re.compile(r"\belectron\b|\bipcRenderer\b|\bcontextBridge\b", re.IGNORECASE), "Electron reference"),
    (re.compile(r"react-dom|from ['\"]react['\"]", re.IGNORECASE), "React reference"),
    (re.compile(r"(?i)C:[\\/]+Users[\\/]+(?!Public\b|Default\b|<)[A-Za-z0-9._-]+"), "Hardcoded local Windows user profile path"),
    (re.compile(r"AIzaSy[0-9A-Za-z\-_]{20,}"), "Real Gemini API key literal"),
]


def test_python_files_parse_cleanly() -> None:
    py_files = list(_project_files("*.py"))
    assert py_files, "Expected Python source files in Jarvis_V12_Demo"
    for path in py_files:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_no_excluded_stack_files_or_directories() -> None:
    for p in DEMO_ROOT.iterdir():
        assert p.name not in FORBIDDEN_FILES, f"Excluded file present in root: {p.name}"
        if p.is_dir():
            assert p.name not in FORBIDDEN_DIR_NAMES, f"Excluded directory present: {p.name}"

    assert not list(_project_files("*.ts"))
    assert not list(_project_files("*.tsx"))
    assert not list(_project_files("*.jsx"))
    assert not list(_project_files("*.js"))
    assert not list(_project_files("*.css"))
    assert not list(_project_files("*.bat"))
    assert not list(_project_files("*.db"))
    assert not list(_project_files("*.sqlite"))


def test_no_forbidden_imports_or_personal_secrets() -> None:
    for path in _project_files("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in TEXT_EXTENSIONS:
            continue
        rel = path.relative_to(DEMO_ROOT).as_posix()
        # Skip test files themselves (which contain pattern definitions)
        if rel.startswith("tests/"):
            continue
        content = path.read_text(encoding="utf-8", errors="ignore")
        for rx, reason in FORBIDDEN_CODE_PATTERNS:
            # Skip intentional refusal notice keywords in core/identities.py regex patterns
            if rel == "core/identities.py" and reason == "MediaPipe vision reference":
                continue
            assert not rx.search(content), f"{reason} found in {rel}"


def test_frontend_html_wiring_and_xss_hygiene() -> None:
    index_html = (DEMO_ROOT / "web" / "index.html").read_text(encoding="utf-8")

    html_ids = set(re.findall(r'id="([A-Za-z0-9_-]+)"', index_html))
    referenced_ids = set(re.findall(r'document\.getElementById\("([A-Za-z0-9_-]+)"\)', index_html))
    missing = referenced_ids - html_ids
    assert not missing, f"Script references missing HTML element IDs: {missing}"

    assert ".innerHTML" not in index_html, "Unsafe .innerHTML assignment in web/index.html"
    assert "cdn." not in index_html.lower() and "unpkg.com" not in index_html.lower()
    assert ":root" in index_html
    assert 'html[data-identity="friday"]' in index_html
    assert "prefers-reduced-motion" in index_html
    assert "<script type=\"module\">" in index_html
