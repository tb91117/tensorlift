"""Command line: ``tensorlift scan``, ``apply``, ``traps`` and ``rules``."""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

from . import __version__
from .apply import CATEGORIES, plan, write
from .catalog import load
from .htmlreport import render_html
from .model import ACTIONS
from .report import (
    render_apply_json,
    render_apply_text,
    render_json,
    render_markdown,
    render_rules,
    render_sarif,
    render_text,
    render_traps,
)
from .scanner import scan_path

EPILOG = """\
exit codes: 0 = done (and nothing at or above --fail-on), 1 = findings at or above --fail-on, 2 = usage error

examples:
  tensorlift scan .                              summary in the terminal
  tensorlift scan . --format md -o report.md     full Markdown report
  tensorlift scan . --format sarif -o tl.sarif   for GitHub code scanning
  tensorlift scan . --format html -o report.html one self-contained page with filters
  tensorlift scan . --fail-on rewrite            CI gate: fail on any v10 API use
  tensorlift apply . --diff                      what apply would rewrite (writes nothing)
  tensorlift apply . --write                     make the mechanical rewrites
  tensorlift traps .                             only the silent behaviour changes
  tensorlift rules --format md                   every rule, with its v11 replacement
"""


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tensorlift",
        description="Find what must change to move a Bittensor subnet from SDK v9/v10 to v11.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"tensorlift {__version__}")
    sub = p.add_subparsers(dest="command")

    s = sub.add_parser("scan", help="scan a file or directory (read-only)")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument("--format", "-f", choices=("text", "md", "json", "sarif", "html"), default="text")
    s.add_argument("--output", "-o", help="write the report to a file instead of stdout")
    s.add_argument(
        "--exclude",
        "-x",
        action="append",
        default=[],
        metavar="GLOB",
        help="skip paths matching GLOB (repeatable), e.g. -x 'docs/*'",
    )
    s.add_argument(
        "--fail-on",
        choices=("none", *ACTIONS),
        default="none",
        help="exit 1 if any finding has this action or a more serious one (rewrite < review < redesign)",
    )
    s.add_argument(
        "--min-confidence",
        choices=("medium", "high"),
        default="medium",
        help="drop medium-confidence findings with 'high'",
    )
    s.add_argument("--title", help="Markdown report title")
    s.add_argument("--link-base", help="Markdown: link each line to BASE/<path>#L<line> (e.g. a GitHub blob URL)")
    s.add_argument("--no-snippets", action="store_true", help="JSON: leave source lines out")
    s.add_argument("--limit", type=int, default=40, help="text: findings to list (default 40)")

    a = sub.add_parser(
        "apply",
        help="rewrite what has a mechanical v11 equivalent (a dry run unless --write)",
        description="Rewrite the v10 code, pins, scripts and btcli calls that have a direct v11 equivalent. "
        "Without --write nothing is written. Categories: " + "; ".join(f"{k}: {v}" for k, v in CATEGORIES.items()),
    )
    a.add_argument("path", nargs="?", default=".")
    a.add_argument("--write", "-w", action="store_true", help="write the changes (default: only report them)")
    a.add_argument("--diff", "-d", action="store_true", help="print a unified diff of every change")
    a.add_argument("--check", action="store_true", help="exit 1 if anything would change (for CI)")
    a.add_argument("--only", action="append", choices=list(CATEGORIES), metavar="CATEGORY", help="only these")
    a.add_argument("--skip", action="append", choices=list(CATEGORIES), metavar="CATEGORY", help="all but these")
    a.add_argument("--no-shim", action="store_true", help="do not write bt_compat.py; leave its calls for a person")
    a.add_argument("--shim", metavar="PATH", help="put bt_compat.py at PATH (relative to the project) for every file")
    a.add_argument("--exclude", "-x", action="append", default=[], metavar="GLOB", help="skip paths matching GLOB")
    a.add_argument("--format", "-f", choices=("text", "json"), default="text")
    a.add_argument("--output", "-o", help="write the report to a file instead of stdout")
    a.add_argument("--html", metavar="FILE", help="also write a self-contained HTML report with the diffs")

    t = sub.add_parser("traps", help="list only the silent behaviour changes (code that runs but behaves differently)")
    t.add_argument("path", nargs="?", default=".")
    t.add_argument("--format", "-f", choices=("text", "md", "json"), default="text")
    t.add_argument("--output", "-o", help="write the report to a file instead of stdout")
    t.add_argument("--exclude", "-x", action="append", default=[], metavar="GLOB", help="skip paths matching GLOB")
    t.add_argument("--fail", action="store_true", help="exit 1 if any silent change is found")

    r = sub.add_parser("rules", help="list the rule catalog")
    r.add_argument("--format", "-f", choices=("text", "md", "json"), default="text")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if (getattr(stream, "encoding", "") or "").lower().replace("-", "") != "utf8" and hasattr(
            stream, "reconfigure"
        ):
            with contextlib.suppress(OSError, ValueError):  # detached or unusual streams
                stream.reconfigure(encoding="utf-8", errors="replace")
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 2
    cat = load()
    if args.command == "rules":
        sys.stdout.write(render_rules(cat, args.format))
        return 0

    path = Path(args.path)
    if not path.exists():
        parser.error(f"no such file or directory: {args.path}")
    if args.command == "apply":
        return _apply(args, path, cat)
    result = scan_path(path, exclude=args.exclude, catalog=cat)
    if args.command == "traps":
        text = render_traps(result, cat, args.format, color=None if not args.output else False)
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 1 if args.fail and any((r := cat.get(f.rule)) and r.trap for f in result.findings) else 0
    if args.min_confidence == "high":
        result.findings = [f for f in result.findings if f.confidence == "high"]

    if args.format == "md":
        text = render_markdown(result, cat, title=args.title, link_base=args.link_base)
    elif args.format == "json":
        text = render_json(result, cat, include_snippets=not args.no_snippets)
    elif args.format == "sarif":
        text = render_sarif(result, cat)
    elif args.format == "html":
        text = render_html(result, cat, title=args.title)
    else:
        text = render_text(result, cat, limit=args.limit, color=None if not args.output else False)

    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        counts = result.counts()
        print(
            f"tensorlift: {len(result.findings)} findings "
            f"({', '.join(f'{counts[a]} {a}' for a in ACTIONS)}) -> {args.output}"
        )
    else:
        sys.stdout.write(text)

    if args.fail_on != "none":
        threshold = ACTIONS.index(args.fail_on)
        if any(ACTIONS.index(f.action) >= threshold for f in result.findings):
            return 1
    return 0


def _apply(args: argparse.Namespace, path: Path, cat) -> int:
    res = plan(
        path,
        exclude=args.exclude,
        catalog=cat,
        only=args.only,
        skip=args.skip,
        use_shim=not args.no_shim,
        shim_path=args.shim,
    )
    pending = bool(res.changed())
    if args.write and pending:
        write(res)
    if args.html:
        Path(args.html).write_text(render_html(res.before, cat, apply=res), encoding="utf-8")
    if args.format == "json":
        text = render_apply_json(res, cat, include_diff=True)
    else:
        text = render_apply_text(res, cat, diff=args.diff, color=None if not args.output else False)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        s = res.summary()
        print(
            f"tensorlift: {s['rewrites']} rewrites in {s['files_changed'] + s['files_created']} files -> {args.output}"
        )
    else:
        sys.stdout.write(text)
    return 1 if args.check and pending and not args.write else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
