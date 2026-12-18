"""Render a scan as terminal text, Markdown, JSON or SARIF 2.1.0."""

from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict

from . import __version__
from .catalog import Catalog
from .model import ACTION_HELP, ACTIONS, GUIDE_URL, ScanResult

AREAS = ("code", "tests", "deps", "scripts", "config", "docs")


def _rule_table(result: ScanResult, cat: Catalog) -> list[tuple[str, int, str, str, str, str]]:
    counts = Counter(f.rule for f in result.findings)
    rows = []
    for rule_id, n in counts.most_common():
        r = cat.get(rule_id)
        if r is None:  # pragma: no cover - every finding comes from a catalog rule
            continue
        rows.append((rule_id, n, r.action, r.title, r.v11, r.url))
    order = {a: i for i, a in enumerate(ACTIONS)}
    rows.sort(key=lambda x: (-x[1], order[x[2]], x[0]))
    return rows


def summary(result: ScanResult) -> dict:
    c = result.counts()
    areas = Counter(f.area for f in result.findings)
    return {
        "findings": len(result.findings),
        "files_scanned": result.files_scanned,
        "python_files": result.python_files,
        "files_with_findings": result.files_with_findings(),
        "by_action": c,
        "by_area": {a: areas.get(a, 0) for a in AREAS},
        "medium_confidence": sum(1 for f in result.findings if f.confidence == "medium"),
    }


# ------------------------------------------------------------------- text


def _color(enabled: bool):
    codes = {"rewrite": "36", "review": "33", "redesign": "31", "dim": "2", "bold": "1"}

    def paint(text: str, what: str) -> str:
        return f"\033[{codes[what]}m{text}\033[0m" if enabled else text

    return paint


def render_text(result: ScanResult, cat: Catalog, limit: int = 40, color: bool | None = None) -> str:
    if color is None:
        color = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
    paint = _color(color)
    s = summary(result)
    out = []
    out.append(paint(f"tensorlift {__version__}: bittensor v10 -> v11 scan of {result.root}", "bold"))
    out.append(
        f"{s['files_scanned']} files scanned ({s['python_files']} Python), "
        f"{s['findings']} findings in {s['files_with_findings']} files"
    )
    if not result.findings:
        out.append("No bittensor v9/v10 API use found.")
        return "\n".join(out) + "\n"
    out.append("  " + "   ".join(paint(f"{a}: {s['by_action'][a]}", a) for a in ACTIONS))
    out.append("  " + "   ".join(f"{a}: {n}" for a, n in s["by_area"].items() if n))
    out.append("")
    out.append(paint("Top rules", "bold"))
    for rule_id, n, action, title, _v11, _url in _rule_table(result, cat)[:12]:
        out.append(f"  {n:5d}  {paint(f'{action:8s}', action)}  {rule_id:24s} {title}")
    out.append("")
    out.append(paint(f"Findings (first {limit}; use --format md or json for all)", "bold"))
    for f in result.findings[:limit]:
        loc = f"{f.path}:{f.line}"
        out.append(f"  {loc}  {paint(f.action, f.action)}  {f.rule}  {f.symbol}")
        out.append(paint(f"      v11: {f.v11}", "dim"))
    if len(result.findings) > limit:
        out.append(f"  ... and {len(result.findings) - limit} more")
    out.append("")
    out.append(f"Guide: {GUIDE_URL}")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------- markdown


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(
    result: ScanResult, cat: Catalog, title: str | None = None, link_base: str | None = None, max_per_file: int = 200
) -> str:
    s = summary(result)
    lines = [f"# {title or 'tensorlift report'}", ""]
    lines.append(
        f"bittensor v9/v10 -> v11 migration scan by tensorlift {__version__}. "
        f"Rules follow the official [migration guide]({GUIDE_URL})."
    )
    lines.append("")
    lines.append(
        f"**{s['findings']} findings** in {s['files_with_findings']} of {s['files_scanned']} files scanned "
        f"({s['python_files']} Python)."
    )
    lines.append("")
    if not result.findings:
        lines.append("No bittensor v9/v10 API use found.")
        return "\n".join(lines) + "\n"
    lines += ["| Action | Findings | Meaning |", "| --- | ---: | --- |"]
    for a in ACTIONS:
        lines.append(f"| {a} | {s['by_action'][a]} | {ACTION_HELP[a]} |")
    lines.append("")
    lines += ["| Area | Findings |", "| --- | ---: |"]
    for a, n in s["by_area"].items():
        if n:
            lines.append(f"| {a} | {n} |")
    lines.append("")
    if s["medium_confidence"]:
        lines.append(
            f"{s['medium_confidence']} findings are medium confidence (matched by name, not by a known receiver); "
            "check them first if a number looks high."
        )
        lines.append("")
    lines += ["## Rules hit", "", "| Rule | Count | Action | What changed | v11 |", "| --- | ---: | --- | --- | --- |"]
    for rule_id, n, action, rtitle, v11, url in _rule_table(result, cat):
        lines.append(f"| [{rule_id}]({url}) | {n} | {action} | {_md_escape(rtitle)} | {_md_escape(v11)} |")
    lines.append("")
    lines.append("## Findings by file")
    lines.append("")
    by_file: dict[str, list] = defaultdict(list)
    for f in result.findings:
        by_file[f.path].append(f)
    for path in sorted(by_file, key=lambda p: (-len(by_file[p]), p)):
        items = by_file[path]
        c = Counter(f.action for f in items)
        label = ", ".join(f"{c[a]} {a}" for a in ACTIONS if c[a])
        lines.append(f"<details><summary><code>{path}</code>: {len(items)} ({label})</summary>")
        lines.append("")
        lines += ["| Line | Rule | Action | Found | v11 |", "| ---: | --- | --- | --- | --- |"]
        for f in items[:max_per_file]:
            loc = f"[{f.line}]({link_base.rstrip('/')}/{path}#L{f.line})" if link_base else str(f.line)
            conf = " (medium)" if f.confidence == "medium" else ""
            lines.append(f"| {loc} | {f.rule} | {f.action}{conf} | `{_md_escape(f.symbol)}` | {_md_escape(f.v11)} |")
        if len(items) > max_per_file:
            lines.append(f"| | | | ... {len(items) - max_per_file} more | |")
        lines.append("")
        lines.append("</details>")
        lines.append("")
    if result.skipped:
        lines.append("Skipped: " + ", ".join(result.skipped))
        lines.append("")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- json


def render_json(result: ScanResult, cat: Catalog, include_snippets: bool = True) -> str:
    used = sorted({f.rule for f in result.findings})
    findings = []
    for f in result.findings:
        d = f.to_dict()
        if not include_snippets:
            d.pop("snippet", None)
        findings.append(d)
    doc = {
        "tool": {"name": "tensorlift", "version": __version__},
        "guide": {"url": GUIDE_URL, "source": cat.guide_source},
        "api": cat.api.get("sources", {}),
        "root": result.root,
        "summary": summary(result),
        "rules": {rid: cat.get(rid).to_dict() for rid in used if cat.get(rid)},
        "findings": findings,
        "skipped": result.skipped,
        "errors": result.errors,
    }
    return json.dumps(doc, indent=2) + "\n"


# ------------------------------------------------------------------ sarif

SARIF_LEVEL = {"rewrite": "warning", "review": "warning", "redesign": "error"}


def render_sarif(result: ScanResult, cat: Catalog) -> str:
    used = sorted({f.rule for f in result.findings})
    rules = []
    index = {}
    for i, rid in enumerate(used):
        r = cat.get(rid)
        if r is None:  # pragma: no cover
            continue
        index[rid] = i
        rules.append(
            {
                "id": rid,
                "name": rid.replace(".", "_"),
                "shortDescription": {"text": r.title},
                "fullDescription": {"text": f"{r.title}. v11: {r.v11}"},
                "helpUri": r.url,
                "help": {
                    "text": f"v11: {r.v11}\n{r.note}".strip(),
                    "markdown": f"**v11:** {r.v11}\n\n{r.note}".strip(),
                },
                "properties": {"tags": ["bittensor", "migration", r.action]},
                "defaultConfiguration": {"level": SARIF_LEVEL[r.action]},
            }
        )
    results = []
    for f in result.findings:
        results.append(
            {
                "ruleId": f.rule,
                "ruleIndex": index.get(f.rule, 0),
                "level": SARIF_LEVEL[f.action],
                "message": {"text": f"{f.title}: `{f.symbol}`. v11: {f.v11}"},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": f.path, "uriBaseId": "%SRCROOT%"},
                            "region": {"startLine": f.line, "startColumn": max(1, f.col)},
                        }
                    }
                ],
                "properties": {"action": f.action, "confidence": f.confidence, "area": f.area},
            }
        )
    doc = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "tensorlift",
                        "version": __version__,
                        "informationUri": "https://github.com/tb91117/tensorlift",
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(doc, indent=2) + "\n"


def render_rules(cat: Catalog, fmt: str = "text") -> str:
    rules = sorted(cat.all_rules(), key=lambda r: (r.source != "catalog", r.id))
    if fmt == "json":
        return json.dumps([r.to_dict() for r in rules], indent=2) + "\n"
    if fmt == "md":
        cov = cat.coverage()
        lines = [
            "# tensorlift rules",
            "",
            f"{len(rules)} rules. {sum(r.source == 'catalog' for r in rules)} are hand-written "
            f"(`src/tensorlift/data/rules.toml`); the rest are generated from the official "
            f"[migration guide]({GUIDE_URL}) ({cov['guide_rows']} table rows; {cov['sdk_method_rows_covered']} of "
            f"{cov['sdk_method_rows']} Subtensor-method rows) and from the v10/v11 API snapshot "
            f"(`src/tensorlift/data/api.json`).",
            "",
            "| Rule | Action | What changed | v11 | Source |",
            "| --- | --- | --- | --- | --- |",
        ]
        for r in rules:
            lines.append(
                f"| [{r.id}]({r.url}) | {r.action} | {_md_escape(r.title)} | {_md_escape(r.v11)} | {r.source} |"
            )
        return "\n".join(lines) + "\n"
    out = []
    for r in rules:
        out.append(f"{r.id:28s} {r.action:8s} {r.title}")
    return "\n".join(out) + "\n"
