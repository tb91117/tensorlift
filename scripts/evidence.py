"""Scan real public subnet repos at pinned commits and summarize the results.

    python scripts/evidence.py --out reports            # every repo in evidence_repos.json
    python scripts/evidence.py --out reports --only synth-subnet
    python scripts/evidence.py --out reports --apply    # also run `tensorlift apply --write` on a copy

Each repo is fetched read-only at one commit (git fetch --depth 1) into a
temporary folder that is deleted afterwards. The reports keep counts, rule ids,
file paths and line links into the upstream repo; with --no-snippets the JSON
holds no copies of upstream source lines. Runs in CI (.github/workflows/evidence.yml).

With --apply, each fetched copy is also rewritten (tensorlift apply --write), scanned
again, planned a second time (which must change nothing) and every rewritten Python
file is parsed. Only counts are kept: no diffs, no upstream code.
"""

from __future__ import annotations

import argparse
import ast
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
from tensorlift.apply import category, plan, write  # noqa: E402
from tensorlift.catalog import load  # noqa: E402
from tensorlift.model import ACTIONS  # noqa: E402
from tensorlift.report import render_json, render_markdown, summary, trap_findings  # noqa: E402
from tensorlift.scanner import scan_path  # noqa: E402


def fetch(repo: str, sha: str, dest: pathlib.Path) -> None:
    dest.mkdir(parents=True)
    run = lambda *a: subprocess.run(["git", *a], cwd=dest, check=True, capture_output=True, text=True)  # noqa: E731
    run("init", "-q")
    run("fetch", "-q", "--depth", "1", f"https://github.com/{repo}.git", sha)
    run("checkout", "-q", "FETCH_HEAD")


def apply_stats(src: pathlib.Path, cat) -> dict:
    """Rewrite a copy in place and return counts only."""
    res = plan(src, catalog=cat)
    s = res.summary()
    unparsable = [f.path for f in res.changed() if f.path.endswith(".py") and not _parses(f.after)]
    write(res)
    again = plan(src, catalog=cat)
    s.update(
        new_files=[f.path for f in res.changed() if f.created],
        by_category=dict(Counter(category(fix) for _, fix in res.fixes()).most_common()),
        by_rule=dict(Counter(fix.rule for _, fix in res.fixes()).most_common()),
        left_reasons=dict(Counter(m.reason for _, m in res.manual()).most_common(15)),
        left_by_action=dict(Counter(f.action for f in res.after.findings)),
        second_run_changes=len(again.changed()),
        unparsable=unparsable,
    )
    return s


def _parses(text: str) -> bool:
    try:
        ast.parse(text)
    except SyntaxError:
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="reports")
    ap.add_argument("--only", action="append", default=[])
    ap.add_argument("--apply", action="store_true", help="also measure tensorlift apply on each repo")
    ap.add_argument("--src", help="use local checkouts DIR/<name> at the pinned commits instead of fetching")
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
            if args.src:
                shutil.copytree(pathlib.Path(args.src) / r["name"], src, ignore=shutil.ignore_patterns(".git"))
            else:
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
            s["silent"] = len(trap_findings(result, cat))
            pins = sorted({f.symbol for f in result.findings if f.rule in ("TL050", "TL051", "TL052", "TL053")})
            top = Counter(f.rule for f in result.findings).most_common(5)
            fixed = None
            if args.apply:
                fixed = apply_stats(src, cat)
                (out / f"{r['name']}.apply.json").write_text(json.dumps(fixed, indent=2) + "\n", encoding="utf-8")
            rows.append((r, s, pins, top, fixed))
            shutil.rmtree(src, ignore_errors=True)
            print(f"{r['name']}: {s['findings']} findings in {s['files_with_findings']} files", flush=True)
            if fixed:
                print(
                    f"  apply: {fixed['rewrites']} rewrites in {fixed['files_changed']} files, "
                    f"{fixed['findings_before']} -> {fixed['findings_after']} findings, "
                    f"second run changes {fixed['second_run_changes']}, unparsable {len(fixed['unparsable'])}",
                    flush=True,
                )

    lines = [
        "# tensorlift evidence run",
        "",
        f"tensorlift {__version__}, read-only scans of public subnet repos at pinned commits "
        "(no forks, issues or pull requests).",
        "",
        "| Repo | Subnet | Files scanned | Findings | rewrite | review | redesign | Silent changes "
        "| Files with findings | Old pins |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for r, s, pins, _, _ in rows:
        a = s["by_action"]
        lines.append(
            f"| [{r['repo']}](https://github.com/{r['repo']}/tree/{r['sha']}) | {r['subnet']} | {s['files_scanned']} "
            f"| {s['findings']} | {a['rewrite']} | {a['review']} | {a['redesign']} | {s['silent']} "
            f"| {s['files_with_findings']} "
            f"| {', '.join(f'`{p}`' for p in pins) or '-'} |"
        )
    lines += ["", "Top rules per repo:", ""]
    for r, _, _, top, _ in rows:
        lines.append(f"- **{r['name']}**: " + ", ".join(f"{rid} ({n})" for rid, n in top))
    if args.apply:
        lines += [
            "",
            "## tensorlift apply",
            "",
            "| Repo | Rewrites | Files changed | New files | Findings before | after | Left with a reason "
            "| Second run changes | Unparsable files |",
            "| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for r, _, _, _, f in rows:
            lines.append(
                f"| {r['name']} | {f['rewrites']} | {f['files_changed']} | "
                f"{', '.join(f'`{p}`' for p in f['new_files']) or '-'} | {f['findings_before']} | "
                f"{f['findings_after']} | {f['left_with_reason']} | {f['second_run_changes']} "
                f"| {len(f['unparsable'])} |"
            )
    lines += ["", "Actions: " + ", ".join(ACTIONS) + ". Full reports: one Markdown and one JSON file per repo.", ""]
    (out / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print((out / "summary.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
