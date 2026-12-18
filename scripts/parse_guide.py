"""Rebuild src/tensorlift/data/guide.json from the official v11 migration guide.

The guide (docs/migration.mdx in RaoFoundation/subtensor, published at
https://bittensor.com/docs/migration) maps old calls to new ones in Markdown
tables. This script reads every table row, keeps the old and new cells as
written, and extracts the old identifiers each row covers, so a rule can cite
the exact row it came from.

    python scripts/parse_guide.py                     # pinned revision
    python scripts/parse_guide.py --file migration.mdx
    python scripts/parse_guide.py --check             # exit 1 if the live guide changed

Maintainers only; the package itself never touches the network.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "tensorlift" / "data" / "guide.json"
API = ROOT / "src" / "tensorlift" / "data" / "api.json"

GUIDE_REPO = "RaoFoundation/subtensor"
GUIDE_PATH = "docs/migration.mdx"
GUIDE_REF = "0ad057e705a06330bc28a4945ffd1c479af45f5e"  # 2026-12-18; last guide edit 9eb9699 (2026-12-10)
GUIDE_URL = "https://bittensor.com/docs/migration"

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\*?")


def slug(heading: str) -> str:
    s = heading.strip().lower()
    s = re.sub(r"[`*]", "", s)
    s = re.sub(r"[^a-z0-9 \-]", "", s)
    return re.sub(r"\s+", "-", s).strip("-")


def split_row(line: str) -> list[str]:
    """Split a Markdown table row on pipes that are not inside backticks."""
    cells, buf, in_code = [], [], False
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    for ch in body:
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    cells.append("".join(buf).strip())
    return cells


def old_identifiers(cell: str, known: set[str]) -> list[str]:
    """Identifiers named in an old-API cell, with `..._suffix` and `name*` expanded."""
    names: list[str] = []
    for span in re.findall(r"`([^`]+)`", cell):
        span = span.strip()
        if span.startswith("...") and names:
            suffix = span[3:]
            m = IDENT.match(suffix.lstrip("."))
            if m:
                names.append(names[0] + suffix[: len(m.group(0)) + (len(suffix) - len(suffix.lstrip(".")))])
            continue
        m = IDENT.match(span)
        if not m:
            continue
        ident = m.group(0)
        if ident.endswith("*"):
            prefix = ident[:-1].split(".")[-1]
            names.extend(sorted(k for k in known if k.startswith(prefix)))
            continue
        names.append(ident)
    out: list[str] = []
    for n in names:
        if n not in out:
            out.append(n)
    return out


def parse(text: str, known: set[str]) -> list[dict]:
    rows: list[dict] = []
    section = subsection = ""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("## "):
            section, subsection = line[3:].strip(), ""
        elif line.startswith("### "):
            subsection = line[4:].strip()
        if line.lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|\s*-{3}", lines[i + 1]):
            header = split_row(line)
            i += 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = split_row(lines[i])
                if len(cells) >= 2:
                    old, new = cells[-2], cells[-1]
                    if len(header) == 3 and header[0] == "":
                        old = f"{cells[0]}: {cells[1]}"
                    heading = subsection or section
                    rows.append(
                        {
                            "section": heading,
                            "anchor": slug(heading),
                            "old": old,
                            "new": new,
                            "names": old_identifiers(old, known),
                        }
                    )
                i += 1
            continue
        i += 1
    for n, r in enumerate(rows, 1):
        r["row"] = n
    return rows


def fetch(ref: str) -> str:
    url = f"https://raw.githubusercontent.com/{GUIDE_REPO}/{ref}/{GUIDE_PATH}"
    with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 (fixed https host)
        return r.read().decode("utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--file", help="read the guide from a local file instead of GitHub")
    ap.add_argument("--ref", default=GUIDE_REF)
    ap.add_argument("--check", action="store_true", help="compare the live guide (main) with the stored rows")
    args = ap.parse_args()

    api = json.loads(API.read_text(encoding="utf-8"))
    known = set(api["v10"]["subtensor"]) | set(api["v9"]["subtensor"])

    if args.check:
        stored = json.loads(OUT.read_text(encoding="utf-8"))
        live_rows = parse(fetch("main"), known)
        old_set = {(r["old"], r["new"]) for r in stored["rows"]}
        new_set = {(r["old"], r["new"]) for r in live_rows}
        added, removed = new_set - old_set, old_set - new_set
        for o, n in sorted(added):
            print(f"+ {o}  ->  {n}")
        for o, n in sorted(removed):
            print(f"- {o}  ->  {n}")
        print(f"guide drift: {len(added)} rows added or changed, {len(removed)} removed or changed")
        return 1 if added or removed else 0

    text = pathlib.Path(args.file).read_text(encoding="utf-8") if args.file else fetch(args.ref)
    rows = parse(text, known)
    data = {
        "source": f"{GUIDE_REPO}@{args.ref}:{GUIDE_PATH}" if not args.file else args.file,
        "url": GUIDE_URL,
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "rows": rows,
    }
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(rows)} table rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
