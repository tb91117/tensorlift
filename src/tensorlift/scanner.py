"""Walk a source tree and run the Python and text scanners on each file."""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path

from .catalog import Catalog, load
from .model import ACTIONS, Finding, ScanResult
from .pyscan import scan_python
from .textscan import classify, scan_text

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "env",
    ".env",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    "build",
    "dist",
    "site-packages",
    ".eggs",
    ".idea",
    ".vscode",
    ".ipynb_checkpoints",
    "wandb",
}
MAX_BYTES = 1_000_000


def _excluded(rel: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(rel, p.rstrip("/") + "/*") for p in patterns)


def iter_files(root: Path, exclude: list[str] | None = None):
    exclude = exclude or []
    if root.is_file():
        yield root, root.name
        return
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in SKIP_DIRS
            and not d.endswith(".egg-info")
            and not _excluded(f"{rel_dir}/{d}".lstrip("./") if rel_dir != "." else d, exclude)
        )
        for name in sorted(filenames):
            rel = f"{rel_dir}/{name}" if rel_dir != "." else name
            if _excluded(rel, exclude):
                continue
            yield Path(dirpath) / name, rel


def scan_path(path: str | os.PathLike, exclude: list[str] | None = None, catalog: Catalog | None = None) -> ScanResult:
    cat = catalog or load()
    root = Path(path)
    result = ScanResult(root=root.as_posix())
    code_findings = 0
    for file, rel in iter_files(root, exclude):
        kind = classify(rel)
        if kind is None:
            continue
        ftype, area = kind
        try:
            if file.stat().st_size > MAX_BYTES:
                result.skipped.append(f"{rel} (over {MAX_BYTES // 1000} kB)")
                continue
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            result.errors.append(f"{rel}: {e}")
            continue
        result.files_scanned += 1
        found: list[Finding] = []
        if ftype == "python":
            result.python_files += 1
            py, _ = scan_python(cat, rel, text, area)
            found.extend(py)
            code_findings += len(py)
        found.extend(scan_text(cat, rel, text, ftype, area))
        result.findings.extend(found)
    # An open bittensor requirement only matters if the code still uses the v10 API.
    if code_findings == 0:
        result.findings = [f for f in result.findings if f.rule != "TL051"]
    order = {a: i for i, a in enumerate(ACTIONS)}
    result.findings.sort(key=lambda f: (f.path, f.line, f.col, order.get(f.action, 9), f.rule))
    return result
