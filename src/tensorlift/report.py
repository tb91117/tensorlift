"""Render a scan as terminal text, Markdown, JSON or SARIF 2.1.0."""

from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict

from . import __version__
from .apply import CATEGORIES, ApplyResult, category, rewritable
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


def trap_findings(result: ScanResult, cat: Catalog) -> list:
    """Findings whose rule is a silent behaviour change."""
    return [f for f in result.findings if (r := cat.get(f.rule)) is not None and r.trap]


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
        mark = paint(" (silent)", "redesign") if (r := cat.get(rule_id)) and r.trap else ""
        out.append(f"  {n:5d}  {paint(f'{action:8s}', action)}  {rule_id:24s} {title}{mark}")
    traps = trap_findings(result, cat)
    if traps:
        out.append("")
        out.append(
            paint(f"Silent changes: {len(traps)} findings in {len({f.rule for f in traps})} rules", "bold")
            + " run without an error on v11 but behave differently; `tensorlift traps` lists them."
        )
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
    traps = trap_findings(result, cat)
    if traps:
        lines += [
            "## Silent changes",
            "",
            f"{len(traps)} findings run without an error on bittensor 11 but behave differently. Check these first.",
            "",
            "| Rule | Count | What happens |",
            "| --- | ---: | --- |",
        ]
        for rule_id, n in Counter(f.rule for f in traps).most_common():
            r = cat.get(rule_id)
            lines.append(f"| [{rule_id}]({r.url}) | {n} | {_md_escape(r.trap)} |")  # type: ignore[union-attr]
        lines.append("")
    lines += ["## Rules hit", "", "| Rule | Count | Action | What changed | v11 |", "| --- | ---: | --- | --- | --- |"]
    for rule_id, n, action, rtitle, v11, url in _rule_table(result, cat):
        silent = " (silent)" if (r := cat.get(rule_id)) and r.trap else ""
        lines.append(f"| [{rule_id}]({url}) | {n} | {action}{silent} | {_md_escape(rtitle)} | {_md_escape(v11)} |")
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
        r = cat.get(f.rule)
        d["silent"] = bool(r and r.trap)
        if not include_snippets:
            d.pop("snippet", None)
        findings.append(d)
    doc = {
        "tool": {"name": "tensorlift", "version": __version__},
        "guide": {"url": GUIDE_URL, "source": cat.guide_source},
        "api": cat.api.get("sources", {}),
        "root": result.root,
        "summary": {**summary(result), "silent": len(trap_findings(result, cat))},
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
                    "text": "\n".join(x for x in (f"v11: {r.v11}", r.note, r.trap and f"Silent change: {r.trap}") if x),
                    "markdown": "\n\n".join(
                        x for x in (f"**v11:** {r.v11}", r.note, r.trap and f"**Silent change:** {r.trap}") if x
                    ),
                },
                "properties": {"tags": ["bittensor", "migration", r.action, *(["silent-change"] if r.trap else [])]},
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
    auto = rewritable(cat)
    if fmt == "json":
        return json.dumps([{**r.to_dict(), "apply": r.id in auto} for r in rules], indent=2) + "\n"
    if fmt == "md":
        cov = cat.coverage()
        silent = [r for r in rules if r.trap]
        lines = [
            "# tensorlift rules",
            "",
            f"{len(rules)} rules. {sum(r.source == 'catalog' for r in rules)} are hand-written "
            f"(`src/tensorlift/data/rules.toml`); the rest are generated from the official "
            f"[migration guide]({GUIDE_URL}) ({cov['guide_rows']} table rows; {cov['sdk_method_rows_covered']} of "
            f"{cov['sdk_method_rows']} Subtensor-method rows) and from the v10/v11 API snapshot "
            f"(`src/tensorlift/data/api.json`).",
            "",
            f"**apply**: `tensorlift apply` rewrites the mechanical cases of these {sum(r.id in auto for r in rules)} "
            "rules and leaves every other case for a person, with the reason. "
            f"**silent**: the {len(silent)} rules marked silent find code that keeps running on bittensor 11 but "
            "behaves differently; `tensorlift traps` lists only those, with what happens.",
            "",
            "| Rule | Action | What changed | v11 | apply | Source |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for r in rules:
            action = f"{r.action}, silent" if r.trap else r.action
            lines.append(
                f"| [{r.id}]({r.url}) | {action} | {_md_escape(r.title)} | {_md_escape(r.v11)} "
                f"| {'yes' if r.id in auto else ''} | {r.source} |"
            )
        if silent:
            lines += ["", "## Silent changes", "", "| Rule | What happens |", "| --- | --- |"]
            lines += [f"| [{r.id}]({r.url}) | {_md_escape(r.trap)} |" for r in sorted(silent, key=lambda r: r.id)]
        return "\n".join(lines) + "\n"
    out = []
    for r in rules:
        marks = " ".join(m for m, on in (("[apply]", r.id in auto), ("[silent]", bool(r.trap))) if on)
        out.append(f"{r.id:28s} {r.action:8s} {r.title}{'  ' + marks if marks else ''}")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ apply


def render_apply_text(res: ApplyResult, cat: Catalog, diff: bool = False, color: bool | None = None) -> str:
    if color is None:
        color = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
    paint = _color(color)
    s = res.summary()
    out = [paint(f"tensorlift {__version__}: apply on {res.root}", "bold")]
    created = [f.path for f in res.changed() if f.created]
    verb = "changed" if res.written else "to change"
    line = f"{s['rewrites']} rewrites in {s['files_changed']} files {verb}"
    if created:
        line += f", {len(created)} new: {', '.join(created)}"
    out.append(line)
    out.append(
        f"findings: {s['findings_before']} before, {s['findings_after']} after ({s['resolved']} resolved)"
        + ("" if len(res.categories) == len(CATEGORIES) else f"; categories: {', '.join(res.categories)}")
    )
    for f in res.files:
        if f.note and not f.created:
            out.append(paint(f"  left as it is: {f.path}: {f.note}", "dim"))
    counts = Counter(fix.rule for _, fix in res.fixes())
    if counts:
        out.append("")
        out.append(paint("Rewritten, by rule", "bold"))
        for rule_id, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:15]:
            r = cat.get(rule_id)
            out.append(f"  {n:5d}  {rule_id:24s} {r.title if r else ''}")
    if res.after.findings:
        out.append("")
        c = res.after.counts()
        out.append(
            paint(f"Left for a person: {len(res.after.findings)} findings", "bold")
            + "  "
            + "   ".join(paint(f"{a}: {c[a]}", a) for a in ACTIONS)
        )
        for rule_id, n, action, title, _v11, _url in _rule_table(res.after, cat)[:10]:
            out.append(f"  {n:5d}  {paint(f'{action:8s}', action)}  {rule_id:24s} {title}")
    reasons = Counter((m.rule, m.reason) for _, m in res.manual())
    if reasons:
        out.append("")
        out.append(paint("Not rewritten, and why", "bold"))
        for (rule_id, reason), n in sorted(reasons.items(), key=lambda x: (-x[1], x[0]))[:10]:
            out.append(f"  {n:5d}  {rule_id:24s} {reason}")
    if diff:
        out.append("")
        for f in res.changed():
            out.append(f.diff().rstrip("\n"))
    out.append("")
    if res.written:
        out.append("Written. Review with `git diff`; `tensorlift scan` lists what is left.")
    elif res.changed():
        out.append("Dry run: nothing was written. --diff shows the changes, --write makes them.")
    else:
        out.append("Nothing to rewrite.")
    return "\n".join(out) + "\n"


def render_apply_json(res: ApplyResult, cat: Catalog, include_diff: bool = True) -> str:
    files = []
    for f in res.files:
        if not (f.changed or f.manual or f.note):
            continue
        files.append(
            {
                "path": f.path,
                "created": f.created,
                "note": f.note,
                "fixes": [{"rule": x.rule, "line": x.line, "category": category(x), "title": x.title} for x in f.fixes],
                "manual": [{"rule": m.rule, "line": m.line, "symbol": m.symbol, "reason": m.reason} for m in f.manual],
                "diff": f.diff() if include_diff and f.changed else "",
            }
        )
    used = sorted({f.rule for f in res.after.findings} | {x.rule for _, x in res.fixes()} | set(res.resolved()))
    doc = {
        "tool": {"name": "tensorlift", "version": __version__},
        "root": res.root,
        "written": res.written,
        "categories": list(res.categories),
        "summary": res.summary(),
        "resolved_by_rule": dict(sorted(res.resolved().items(), key=lambda x: (-x[1], x[0]))),
        "rules": {rid: cat.get(rid).to_dict() for rid in used if cat.get(rid)},
        "files": files,
        "left": [f.to_dict() for f in res.after.findings],
        "skipped": res.skipped,
        "errors": res.errors,
    }
    return json.dumps(doc, indent=2) + "\n"


# ------------------------------------------------------------------ traps


def render_traps(
    result: ScanResult, cat: Catalog, fmt: str = "text", color: bool | None = None, limit: int = 10
) -> str:
    """Only the silent behaviour changes, grouped by rule, with what happens and where."""
    traps = trap_findings(result, cat)
    by_rule: dict[str, list] = defaultdict(list)
    for f in traps:
        by_rule[f.rule].append(f)
    order = sorted(by_rule, key=lambda r: (-len(by_rule[r]), r))
    if fmt == "json":
        doc = {
            "tool": {"name": "tensorlift", "version": __version__},
            "root": result.root,
            "silent": len(traps),
            "rules": [
                {
                    **cat.get(rid).to_dict(),  # type: ignore[union-attr]
                    "findings": [{"path": f.path, "line": f.line, "symbol": f.symbol} for f in by_rule[rid]],
                }
                for rid in order
            ],
        }
        return json.dumps(doc, indent=2) + "\n"
    if fmt == "md":
        lines = [f"# Silent changes in {result.root}", ""]
        if not traps:
            return "\n".join([*lines, "No silent behaviour changes found.", ""])
        lines += [
            f"{len(traps)} findings run without an error on bittensor 11 but behave differently.",
            "",
        ]
        for rid in order:
            r = cat.get(rid)
            lines += [f"## [{rid}]({r.url}): {r.title}", "", f"> {r.trap}", "", f"v11: {r.v11}", ""]  # type: ignore[union-attr]
            lines += [f"- `{f.path}:{f.line}` `{_md_escape(f.symbol)}`" for f in by_rule[rid]]
            lines.append("")
        return "\n".join(lines)
    if color is None:
        color = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
    paint = _color(color)
    out = [paint(f"tensorlift {__version__}: silent changes in {result.root}", "bold")]
    if not traps:
        out.append("No silent behaviour changes found.")
        return "\n".join(out) + "\n"
    out.append(f"{len(traps)} findings run without an error on bittensor 11 but behave differently.")
    for rid in order:
        r = cat.get(rid)
        items = by_rule[rid]
        out.append("")
        out.append(paint(f"{rid}  {r.title}  ({len(items)})", "bold"))  # type: ignore[union-attr]
        out.append(f"  what happens: {r.trap}")  # type: ignore[union-attr]
        out.append(paint(f"  v11: {r.v11}", "dim"))  # type: ignore[union-attr]
        for f in items[:limit]:
            out.append(f"  {f.path}:{f.line}  {f.symbol}")
        if len(items) > limit:
            out.append(f"  ... and {len(items) - limit} more")
    return "\n".join(out) + "\n"
