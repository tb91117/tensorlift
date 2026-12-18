"""Command line: ``tensorlift scan PATH`` and ``tensorlift rules``."""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

from . import __version__
from .catalog import load
from .model import ACTIONS
from .report import render_json, render_markdown, render_rules, render_sarif, render_text
from .scanner import scan_path

EPILOG = """\
exit codes: 0 = done (and nothing at or above --fail-on), 1 = findings at or above --fail-on, 2 = usage error

examples:
  tensorlift scan .                              summary in the terminal
  tensorlift scan . --format md -o report.md     full Markdown report
  tensorlift scan . --format sarif -o tl.sarif   for GitHub code scanning
  tensorlift scan . --fail-on rewrite            CI gate: fail on any v10 API use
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
    s.add_argument("--format", "-f", choices=("text", "md", "json", "sarif"), default="text")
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
    result = scan_path(path, exclude=args.exclude, catalog=cat)
    if args.min_confidence == "high":
        result.findings = [f for f in result.findings if f.confidence == "high"]

    if args.format == "md":
        text = render_markdown(result, cat, title=args.title, link_base=args.link_base)
    elif args.format == "json":
        text = render_json(result, cat, include_snippets=not args.no_snippets)
    elif args.format == "sarif":
        text = render_sarif(result, cat)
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


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
