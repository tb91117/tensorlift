"""A self-contained HTML report: one file, no external assets, every value escaped.

``render_html(scan, catalog)`` shows a scan; with ``apply=`` it shows what
``tensorlift apply`` rewrote (or would rewrite), the diffs, and what is left.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from html import escape

from . import __version__
from .apply import ApplyResult, category
from .catalog import Catalog
from .model import ACTION_HELP, ACTIONS, GUIDE_URL, Finding, ScanResult

STYLE = """
:root { color-scheme: light dark; --fg: #1d1f23; --muted: #5d6470; --bg: #fff; --card: #f5f6f8; --line: #d9dce1;
  --rewrite: #0b6e99; --review: #9a6700; --redesign: #b42318; --add: #e6f4ea; --del: #fdecea; --silent: #b42318; }
@media (prefers-color-scheme: dark) { :root { --fg: #e6e8eb; --muted: #9aa1ab; --bg: #15171a; --card: #1e2125;
  --line: #33373d; --rewrite: #5cb8e6; --review: #e3b341; --redesign: #ff7b72; --add: #12301c; --del: #3a1616;
  --silent: #ff7b72; } }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 1180px; padding: 24px;
  font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; color: var(--fg); background: var(--bg); }
h1 { font-size: 22px; margin: 0 0 4px; } h2 { font-size: 17px; margin: 28px 0 8px; }
.muted { color: var(--muted); } a { color: inherit; }
.cards { display: flex; flex-wrap: wrap; gap: 10px; margin: 16px 0; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 10px 14px;
  min-width: 120px; }
.card b { display: block; font-size: 20px; }
table { border-collapse: collapse; width: 100%; margin: 6px 0 12px; }
th, td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
th { font-weight: 600; } td.n { text-align: right; font-variant-numeric: tabular-nums; }
code, pre { font: 12.5px/1.45 ui-monospace, SFMono-Regular, Consolas, monospace; }
.rewrite { color: var(--rewrite); } .review { color: var(--review); } .redesign { color: var(--redesign); }
.tag { font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .03em; }
.silent { color: var(--silent); font-weight: 600; }
details { border: 1px solid var(--line); border-radius: 8px; margin: 8px 0; background: var(--card); }
summary { cursor: pointer; padding: 8px 12px; } details > div { padding: 0 12px 10px; background: var(--bg); }
pre.diff { overflow-x: auto; margin: 8px 0; padding: 8px; border: 1px solid var(--line); border-radius: 6px; }
pre.diff span { display: block; white-space: pre; } .add { background: var(--add); } .del { background: var(--del); }
.hunk { color: var(--muted); }
.filters { display: flex; flex-wrap: wrap; gap: 14px; align-items: center; padding: 10px 12px; background: var(--card);
  border: 1px solid var(--line); border-radius: 8px; position: sticky; top: 0; z-index: 1; }
.filters input[type=search] { min-width: 260px; padding: 4px 8px; }
.hidden { display: none; }
"""

SCRIPT = """
(function () {
  const q = document.getElementById('q');
  if (!q) return;
  const boxes = Array.from(document.querySelectorAll('[data-filter]'));
  const silentOnly = document.getElementById('silent');
  function apply() {
    const term = (q.value || '').toLowerCase();
    const on = new Set(boxes.filter(b => b.checked).map(b => b.dataset.filter));
    document.querySelectorAll('tr[data-action]').forEach(function (tr) {
      const ok = on.has(tr.dataset.action) && (!silentOnly.checked || tr.dataset.silent === '1') &&
        (!term || tr.dataset.text.indexOf(term) >= 0);
      tr.classList.toggle('hidden', !ok);
    });
    document.querySelectorAll('details[data-file]').forEach(function (d) {
      const rows = d.querySelectorAll('tr[data-action]');
      const shown = Array.from(rows).filter(r => !r.classList.contains('hidden')).length;
      d.classList.toggle('hidden', rows.length > 0 && shown === 0);
      const c = d.querySelector('.shown'); if (c) c.textContent = shown;
    });
  }
  [q, silentOnly, ...boxes].forEach(el => el.addEventListener('input', apply));
  apply();
})();
"""


def _e(value: object) -> str:
    return escape(str(value), quote=True)


def _silent(cat: Catalog, rule_id: str) -> bool:
    r = cat.get(rule_id)
    return bool(r and r.trap)


def _finding_row(f: Finding, cat: Catalog) -> str:
    silent = _silent(cat, f.rule)
    text = f"{f.path} {f.rule} {f.symbol} {f.title}".lower()
    mark = ' <span class="silent">silent</span>' if silent else ""
    conf = ' <span class="muted">(medium)</span>' if f.confidence == "medium" else ""
    return (
        f'<tr data-action="{_e(f.action)}" data-silent="{int(silent)}" data-text="{_e(text)}">'
        f'<td class="n">{f.line}</td><td><a href="{_e(f.guide)}">{_e(f.rule)}</a>{mark}</td>'
        f'<td class="tag {_e(f.action)}">{_e(f.action)}{conf}</td><td><code>{_e(f.symbol)}</code></td>'
        f"<td>{_e(f.v11)}</td></tr>"
    )


def _diff_html(diff: str) -> str:
    out = []
    for line in diff.splitlines():
        cls = ""
        if line.startswith("+") and not line.startswith("+++"):
            cls = "add"
        elif line.startswith("-") and not line.startswith("---"):
            cls = "del"
        elif line.startswith("@@"):
            cls = "hunk"
        out.append(f'<span class="{cls}">{_e(line) or " "}</span>' if cls else f"<span>{_e(line) or ' '}</span>")
    return '<pre class="diff">' + "".join(out) + "</pre>"


def render_html(result: ScanResult, cat: Catalog, apply: ApplyResult | None = None, title: str | None = None) -> str:
    """The scan (or, with ``apply``, what is left after it) as one HTML page."""
    findings = apply.after.findings if apply else result.findings
    counts = Counter(f.action for f in findings)
    silent = [f for f in findings if _silent(cat, f.rule)]
    heading = title or ("tensorlift apply report" if apply else "tensorlift scan report")
    h: list[str] = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_e(heading)}</title><style>{STYLE}</style></head><body>",
        f"<h1>{_e(heading)}</h1>",
        f'<div class="muted">bittensor v9/v10 &rarr; v11 by tensorlift {_e(__version__)} &middot; '
        f'<code>{_e(result.root)}</code> &middot; rules follow the <a href="{_e(GUIDE_URL)}">migration guide</a></div>',
        '<div class="cards">',
    ]
    if apply:
        s = apply.summary()
        state = "written" if apply.written else "dry run (nothing written)"
        h += [
            f'<div class="card"><b>{s["rewrites"]}</b>rewrites</div>',
            f'<div class="card"><b>{s["files_changed"]}</b>files changed</div>',
            f'<div class="card"><b>{s["files_created"]}</b>files added</div>',
            f'<div class="card"><b>{s["findings_before"]} &rarr; {s["findings_after"]}</b>findings</div>',
            f'<div class="card"><b>{len(silent)}</b><span class="silent">silent</span> left</div>',
            f'<div class="card"><b>{_e(state)}</b>status</div>',
        ]
    else:
        h.append(f'<div class="card"><b>{len(findings)}</b>findings</div>')
        h.append(f'<div class="card"><b>{len({f.path for f in findings})}</b>files</div>')
        h += [f'<div class="card"><b class="{a}">{counts[a]}</b>{a}</div>' for a in ACTIONS]
        h.append(f'<div class="card"><b class="silent">{len(silent)}</b>silent changes</div>')
    h.append("</div>")

    if silent:
        h += [
            "<h2>Silent changes</h2>",
            '<p class="muted">These run without an error on bittensor 11 but behave differently. Check them first.</p>',
            "<table><tr><th>Rule</th><th>Count</th><th>What happens</th></tr>",
        ]
        for rule_id, n in Counter(f.rule for f in silent).most_common():
            r = cat.get(rule_id)
            if r:
                h.append(
                    f'<tr><td><a href="{_e(r.url)}">{_e(rule_id)}</a></td>'
                    f'<td class="n">{n}</td><td>{_e(r.trap)}</td></tr>'
                )
        h.append("</table>")

    if apply:
        h += _apply_sections(apply, cat)

    if findings:
        h.append("<h2>" + ("Left for a person" if apply else "Rules hit") + "</h2>")
        h.append("<table><tr><th>Rule</th><th>Count</th><th>Action</th><th>What changed</th><th>v11</th></tr>")
        rule_counts = Counter(f.rule for f in findings)
        for rule_id, n in sorted(rule_counts.items(), key=lambda x: (-x[1], x[0])):
            r = cat.get(rule_id)
            if not r:  # pragma: no cover
                continue
            mark = ' <span class="silent">silent</span>' if r.trap else ""
            h.append(
                f'<tr><td><a href="{_e(r.url)}">{_e(rule_id)}</a>{mark}</td><td class="n">{n}</td>'
                f'<td class="tag {_e(r.action)}" title="{_e(ACTION_HELP[r.action])}">{_e(r.action)}</td>'
                f"<td>{_e(r.title)}</td><td>{_e(r.v11)}</td></tr>"
            )
        h.append("</table>")
        h += [
            "<h2>Findings by file</h2>",
            '<div class="filters"><input id="q" type="search" placeholder="Filter by path, rule or code">',
            *[
                f'<label><input type="checkbox" data-filter="{a}" checked> <span class="{a}">{a}</span></label>'
                for a in ACTIONS
            ],
            '<label><input type="checkbox" id="silent"> <span class="silent">silent only</span></label></div>',
        ]
        by_file: dict[str, list[Finding]] = defaultdict(list)
        for f in findings:
            by_file[f.path].append(f)
        for path in sorted(by_file, key=lambda p: (-len(by_file[p]), p)):
            items = by_file[path]
            label = ", ".join(f"{c} {a}" for a in ACTIONS if (c := sum(1 for f in items if f.action == a)))
            h.append(
                f'<details data-file="{_e(path)}"><summary><code>{_e(path)}</code>: '
                f'<span class="shown">{len(items)}</span> of {len(items)} ({_e(label)})</summary><div>'
            )
            h.append("<table><tr><th>Line</th><th>Rule</th><th>Action</th><th>Found</th><th>v11</th></tr>")
            h += [_finding_row(f, cat) for f in items]
            h.append("</table></div></details>")
    else:
        h.append("<p>No bittensor v9/v10 API use found.</p>")
    skipped = apply.skipped if apply else result.skipped
    if skipped:
        h.append(f'<p class="muted">Skipped: {_e(", ".join(skipped))}</p>')
    h.append(f"<script>{SCRIPT}</script></body></html>")
    return "\n".join(h) + "\n"


def _apply_sections(apply: ApplyResult, cat: Catalog) -> list[str]:
    h: list[str] = []
    fixes = Counter(fix.rule for _, fix in apply.fixes())
    if fixes:
        h += ["<h2>Rewritten</h2>", "<table><tr><th>Rule</th><th>Count</th><th>Category</th><th>What changed</th></tr>"]
        cats = {fix.rule: category(fix) for _, fix in apply.fixes()}
        for rule_id, n in sorted(fixes.items(), key=lambda x: (-x[1], x[0])):
            r = cat.get(rule_id)
            h.append(
                f'<tr><td>{_e(rule_id)}</td><td class="n">{n}</td><td>{_e(cats[rule_id])}</td>'
                f"<td>{_e(r.title if r else '')}</td></tr>"
            )
        h.append("</table>")
    reasons = Counter((m.rule, m.reason) for _, m in apply.manual())
    if reasons:
        h += [
            "<h2>Not rewritten, and why</h2>",
            "<table><tr><th>Rule</th><th>Count</th><th>Reason</th></tr>",
            *[
                f'<tr><td>{_e(rule_id)}</td><td class="n">{n}</td><td>{_e(reason)}</td></tr>'
                for (rule_id, reason), n in sorted(reasons.items(), key=lambda x: (-x[1], x[0]))
            ],
            "</table>",
        ]
    changed = apply.changed()
    if changed:
        h.append("<h2>Changes</h2>")
        for f in changed:
            what = "new file" if f.created else f"{len(f.fixes)} rewrites"
            note = f" &middot; {_e(f.note)}" if f.note else ""
            h.append(f"<details><summary><code>{_e(f.path)}</code>: {_e(what)}{note}</summary><div>")
            if f.fixes:
                h.append("<table><tr><th>Line</th><th>Rule</th><th>Rewrite</th></tr>")
                h += [
                    f'<tr><td class="n">{x.line}</td><td>{_e(x.rule)}</td><td>{_e(x.title)}</td></tr>' for x in f.fixes
                ]
                h.append("</table>")
            h.append(_diff_html(f.diff()) if not f.created else '<p class="muted">Generated module; see the file.</p>')
            h.append("</div></details>")
    notes = [f for f in apply.files if f.note and not f.created]
    if notes:
        h.append("<h2>Left as they were</h2><ul>")
        h += [f"<li><code>{_e(f.path)}</code>: {_e(f.note)}</li>" for f in notes]
        h.append("</ul>")
    return h
