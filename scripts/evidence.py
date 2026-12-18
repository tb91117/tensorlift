"""Scan real public subnet repos at pinned commits and summarize the results.

    python scripts/evidence.py --out reports            # every repo in evidence_repos.json
    python scripts/evidence.py --out reports --only synth-subnet

Each repo is fetched read-only at one commit (git fetch --depth 1) into a
temporary folder that is deleted afterwards. The reports keep counts, rule ids,
file paths and line links into the upstream repo; with --no-snippets the JSON
holds no copies of upstream source lines. Runs in CI (.github/workflows/evidence.yml).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tensorlift import __version__  # noqa: E402
from tensorlift.catalog import load  # noqa: E402
from tensorlift.model import ACTIONS  # noqa: E402
from tensorlift.report import render_json, render_markdown, summary  # noqa: E402
from tensorlift.scanner import scan_path  # noqa: E402


def fetch(repo: str, sha: str, dest: pathlib.Path) -> None:
    dest.mkdir(parents=True)
    run = lambda *a: subprocess.run(["git", *a], cwd=dest, check=True, capture_output=True, text=True)  # noqa: E731
    run("init", "-q")
    run("fetch", "-q", "--depth", "1", f"https://github.com/{repo}.git", sha)
    run("checkout", "-q", "FETCH_HEAD")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="reports")
    ap.add_argument("--only", action="append", default=[])
    args = ap.parse_args()

    repos = json.loads((ROOT / "scripts" / "evidence_repos.json").read_text(encoding="utf-8"))
    if args.only:
        repos = [r for r in repos if r["name"] in args.only]
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cat = load()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for r in repos:
            src = pathlib.Path(tmp) / r["name"]
            fetch(r["repo"], r["sha"], src)
            result = scan_path(src, catalog=cat)
            result.root = f"{r['repo']}@{r['sha'][:12]}"
            link = f"https://github.com/{r['repo']}/blob/{r['sha']}"
            title = f"{r['name']}: {r['subnet']} ({r['repo']}@{r['sha'][:12]})"
            (out / f"{r['name']}.md").write_text(
                render_markdown(result, cat, title=title, link_base=link), encoding="utf-8"
            )
            (out / f"{r['name']}.json").write_text(render_json(result, cat, include_snippets=False), encoding="utf-8")
            s = summary(result)
            pins = sorted({f.symbol for f in result.findings if f.rule in ("TL050", "TL051", "TL052", "TL053")})
            top = Counter(f.rule for f in result.findings).most_common(5)
            rows.append((r, s, pins, top))
            shutil.rmtree(src, ignore_errors=True)
            print(f"{r['name']}: {s['findings']} findings in {s['files_with_findings']} files", flush=True)

    lines = [
        "# tensorlift evidence run",
        "",
        f"tensorlift {__version__}, read-only scans of public subnet repos at pinned commits "
        "(no forks, issues or pull requests).",
        "",
        "| Repo | Subnet | Files scanned | Findings | rewrite | review | redesign | Files with findings | Old pins |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for r, s, pins, _ in rows:
        a = s["by_action"]
        lines.append(
            f"| [{r['repo']}](https://github.com/{r['repo']}/tree/{r['sha']}) | {r['subnet']} | {s['files_scanned']} "
            f"| {s['findings']} | {a['rewrite']} | {a['review']} | {a['redesign']} | {s['files_with_findings']} "
            f"| {', '.join(f'`{p}`' for p in pins) or '-'} |"
        )
    lines += ["", "Top rules per repo:", ""]
    for r, _, _, top in rows:
        lines.append(f"- **{r['name']}**: " + ", ".join(f"{rid} ({n})" for rid, n in top))
    lines += ["", "Actions: " + ", ".join(ACTIONS) + ". Full reports: one Markdown and one JSON file per repo.", ""]
    (out / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print((out / "summary.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
