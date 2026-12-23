"""``tensorlift apply``: make the mechanical part of a v10 to v11 migration.

``plan()`` reads the project, asks the Python and text fixers for rewrites,
adds the import lines they need, places the generated ``bt_compat`` module,
checks that every rewritten Python file still parses, and scans the result
again in memory to count what was resolved and what is left for a person.
Nothing touches the disk until ``write()``.
"""

from __future__ import annotations

import ast
import codecs
import difflib
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import shim
from .catalog import Catalog, load
from .edits import Edit, EditSet, Fix, Manual, apply_edits
from .model import ScanResult
from .pyfix import READS, PyResult, PythonFixer, logging_import_edit, shim_import_edit, unused_bt_import_edit
from .scanner import MAX_BYTES, iter_files, scan_path
from .textfix import ENV_RENAMES, FLAG_TARGETS, SUPERSEDED, TextFixer, env_reads_in
from .textscan import IGNORE, classify

#: What ``--only`` and ``--skip`` select.
CATEGORIES = {
    "logging": "bt.logging message calls to the standard logging module",
    "shim": "bt.config, add_args, bt.wallet/subtensor(config=) and logging setup to the generated bt_compat module",
    "reads": "Subtensor reads to their v11 namespaces; metagraph.n",
    "weights": "set_weights to client.execute(bt.SetWeights(...))",
    "renames": "renamed imports and names (bittensor_wallet, module paths, AsyncSubtensor, Balance.from_float)",
    "deps": "bittensor pins; bittensor-cli and bittensor-wallet removed",
    "env": "BT_SUBTENSOR_NETWORK and BT_WALLET_NAME renamed",
    "btcli": "btcli flags and moved commands",
}


#: Rules whose mechanical cases ``apply`` rewrites in Python code (other cases are left with a reason).
PYTHON_RULES = frozenset(
    {
        "TL001",
        "TL002",
        "TL011",
        "TL012",
        "TL013",
        "TL019",
        "TL031",
        "TL043",
        "TLM.n",
        "TLS.get_balances",
        "TLS.get_current_block",
        "TLS.is_hotkey_registered",
        "TLS.is_hotkey_registered_any",
        "TLS.is_hotkey_registered_on_subnet",
        "TLS.metagraph",
        "TLS.set_weights",
        *(f"TLS.{name}" for name in READS),
    }
)
#: The same for pins, environment variables and btcli commands (flag renames are added from the catalog).
TEXT_RULES = frozenset(
    {
        "TL050",
        "TL051",
        *SUPERSEDED.values(),
        *(rule for rule, _ in ENV_RENAMES.values()),
        "TL078",
        "TL080",
        "TL081",
        "TL085",
    }
)


def rewritable(cat: Catalog) -> frozenset[str]:
    """Every rule ``apply`` can rewrite at least some cases of."""
    flags = {r.id for r in cat.by_kind("btcli-flag") if any(f in FLAG_TARGETS for f in r.flags)}
    return frozenset(PYTHON_RULES | TEXT_RULES | flags)


def category(fix: Fix) -> str:
    r = fix.rule
    if "shim" in fix.needs or r in ("TL012", "TL031"):
        return "shim"
    if r == "TL011":
        return "logging"
    if r == "TLS.set_weights":
        return "weights"
    if r.startswith(("TLS.", "TLM.")):
        return "reads"
    if r in ("TL050", "TL051", "TL052", "TL053", "TL054"):
        return "deps"
    if r.startswith("TL06"):
        return "env"
    if r.startswith(("TL07", "TL08")):
        return "btcli"
    return "renames"


def ignored(line: str, rule_id: str) -> bool:
    """A ``# tensorlift: ignore`` (or ``ignore[RULE, PREFIX*]``) comment on the line covers the rule."""
    m = IGNORE.search(line)
    if not m:
        return False
    if not m.group(1):
        return True
    wanted = {x.strip() for x in m.group(1).split(",")}
    return rule_id in wanted or any(rule_id.startswith(w.rstrip("*")) for w in wanted if w.endswith("*"))


@dataclass
class FileChange:
    path: str  # posix, relative to the root
    ftype: str
    area: str
    before: str
    after: str
    fixes: list[Fix] = field(default_factory=list)
    manual: list[Manual] = field(default_factory=list)
    created: bool = False
    bom: bool = False
    note: str = ""  # why the file was left as it was

    @property
    def changed(self) -> bool:
        return self.created or self.before != self.after

    def diff(self, context: int = 3) -> str:
        return unified_diff(self.before, self.after, self.path, context, created=self.created)


@dataclass
class ApplyResult:
    root: str
    files: list[FileChange]
    before: ScanResult
    after: ScanResult
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    categories: tuple[str, ...] = tuple(CATEGORIES)
    written: bool = False

    def changed(self) -> list[FileChange]:
        return [f for f in self.files if f.changed]

    def fixes(self) -> list[tuple[str, Fix]]:
        return [(f.path, fix) for f in self.files for fix in f.fixes]

    def manual(self) -> list[tuple[str, Manual]]:
        return [(f.path, m) for f in self.files for m in f.manual]

    def resolved(self) -> Counter:
        """Findings per rule that the rewrites removed (before minus after, never below zero)."""
        before = Counter(f.rule for f in self.before.findings)
        after = Counter(f.rule for f in self.after.findings)
        return Counter({r: before[r] - after.get(r, 0) for r in before if before[r] > after.get(r, 0)})

    def summary(self) -> dict:
        changed = self.changed()
        return {
            "files_changed": sum(1 for f in changed if not f.created),
            "files_created": sum(1 for f in changed if f.created),
            "rewrites": sum(len(f.fixes) for f in self.files),
            "findings_before": len(self.before.findings),
            "findings_after": len(self.after.findings),
            "resolved": sum(self.resolved().values()),
            "left_with_reason": sum(len(f.manual) for f in self.files),
            "written": self.written,
        }


# ------------------------------------------------------------------ diffs


def unified_diff(before: str, after: str, path: str, context: int = 3, created: bool = False) -> str:
    """A unified diff without difflib's autojunk (which marks blank lines as changed in long files)."""
    a = before.splitlines(keepends=True)
    b = after.splitlines(keepends=True)
    out = [f"--- {'/dev/null' if created else 'a/' + path}\n", f"+++ b/{path}\n"]
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    hunks = 0
    for group in matcher.get_grouped_opcodes(context):
        hunks += 1
        i1, i2, j1, j2 = group[0][1], group[-1][2], group[0][3], group[-1][4]
        out.append(f"@@ -{_range(i1, i2)} +{_range(j1, j2)} @@\n")
        for tag, a1, a2, b1, b2 in group:
            if tag == "equal":
                out.extend(_lines(" ", a[a1:a2]))
                continue
            out.extend(_lines("-", a[a1:a2]))
            out.extend(_lines("+", b[b1:b2]))
    return "".join(out) if hunks else ""


def _range(start: int, stop: int) -> str:
    length = stop - start
    first = start + 1 if length else start
    return f"{first}" if length == 1 else f"{first},{length}"


def _lines(sign: str, lines: list[str]) -> Iterable[str]:
    for line in lines:
        body = line.rstrip("\r\n")
        yield f"{sign}{body}\n"
        if body == line:
            yield "\\ No newline at end of file\n"


# --------------------------------------------------------------- planning


@dataclass
class _Source:
    file: Path
    rel: str
    ftype: str
    area: str
    text: str
    bom: bool


def _read(file: Path, rel: str, skipped: list[str], errors: list[str]) -> tuple[str, bool] | None:
    try:
        if file.stat().st_size > MAX_BYTES:
            skipped.append(f"{rel} (over {MAX_BYTES // 1000} kB)")
            return None
        raw = file.read_bytes()
    except OSError as e:
        errors.append(f"{rel}: {e}")
        return None
    bom = raw.startswith(codecs.BOM_UTF8)
    try:
        text = raw[len(codecs.BOM_UTF8) :].decode("utf-8") if bom else raw.decode("utf-8")
    except UnicodeDecodeError:
        skipped.append(f"{rel} (not UTF-8)")
        return None
    return text, bom


def _keep(fixes: Iterable[Fix], lines: list[str], allowed: set[str]) -> list[Fix]:
    kept = []
    for fix in fixes:
        if category(fix) not in allowed:
            continue
        if 0 < fix.line <= len(lines) and ignored(lines[fix.line - 1], fix.rule):
            continue
        kept.append(fix)
    return kept


def plan(
    path: str | Path,
    exclude: list[str] | None = None,
    catalog: Catalog | None = None,
    only: Iterable[str] | None = None,
    skip: Iterable[str] | None = None,
    use_shim: bool = True,
    shim_path: str | None = None,
) -> ApplyResult:
    cat = catalog or load()
    target = Path(path)
    root = target.parent if target.is_file() else target
    allowed = set(only or CATEGORIES) - set(skip or ())
    if not use_shim:
        allowed.discard("shim")
    before = scan_path(target, exclude, cat)
    skipped: list[str] = list(before.skipped)
    errors: list[str] = []

    sources: list[_Source] = []
    for file, rel in iter_files(target, exclude):
        kind = classify(rel)
        if kind is None:
            continue
        got = _read(file, rel, skipped, errors)
        if got is None:
            continue
        sources.append(_Source(file, rel, kind[0], kind[1], got[0], got[1]))

    # An env var the project reads somewhere (outside docs) keeps its name everywhere.
    env_reads: dict[str, str] = {}
    for src in sources:
        if src.area != "docs":
            for name, line in env_reads_in(src.text, src.ftype).items():
                env_reads.setdefault(name, f"{src.rel}:{line}")
    fix_open = any(f.rule == "TL051" for f in before.findings)

    files: list[FileChange] = []
    drafts: list[_Draft] = []
    for src in sources:
        if src.ftype == "python":
            if shim.is_generated(src.text):
                continue
            draft = _draft_python(cat, src, allowed, env_reads, fix_open)
            drafts.append(draft)
            files.append(draft.change)
        else:
            res = TextFixer(cat, src.rel, src.text, src.ftype, src.area, env_reads, fix_open).run()
            fixes = _keep(res.edits.fixes, src.text.splitlines(), allowed)
            after = apply_edits(src.text, [e for f in fixes for e in f.edits])
            files.append(FileChange(src.rel, src.ftype, src.area, src.text, after, fixes, res.manual, bom=src.bom))

    callers = {d.change.path: d.tree for d in drafts if d.tree is not None and any("shim" in f.needs for f in d.fixes)}
    candidates = {h.path for rel, tree in callers.items() for h in shim.homes(root, rel, tree)}
    if shim_path:
        candidates |= {p.path for p in shim.place_all(root, callers, shim_path).values() if p}
    blocked = {
        c
        for c in candidates
        if (root / c).exists() and not shim.is_generated((root / c).read_text(encoding="utf-8", errors="replace"))
    }
    placements = shim.place_all(root, callers, shim_path, blocked)
    if shim_path:
        placements = {rel: (None if p and p.path in blocked else p) for rel, p in placements.items()}
    users: dict[str, list[str]] = {}
    for d in drafts:
        placement = placements.get(d.change.path)
        _finish_python(d, placement)
        if placement and any("shim" in f.needs for f in d.change.fixes):
            users.setdefault(placement.path, []).append(d.change.path)

    for rel, callers_of in sorted(users.items()):
        if (root / rel).exists():
            continue  # generated earlier: it is the project's file now
        note = (
            "imported by "
            + ", ".join(callers_of[:3])
            + (f" and {len(callers_of) - 3} more" if len(callers_of) > 3 else "")
        )
        files.append(FileChange(rel, "python", "code", "", shim.render(), created=True, note=note))

    overrides = {f.path: f.after for f in files if f.changed}
    after = scan_path(target, exclude, cat, overrides=overrides) if overrides else before
    return ApplyResult(
        root=root.as_posix(),
        files=files,
        before=before,
        after=after,
        skipped=skipped,
        errors=errors,
        categories=tuple(c for c in CATEGORIES if c in allowed),
    )


@dataclass
class _Draft:
    """A Python file's rewrites before the shim's home is known."""

    change: FileChange
    tree: ast.Module | None = None
    res: PyResult | None = None
    fixes: list[Fix] = field(default_factory=list)


def _draft_python(cat: Catalog, src: _Source, allowed: set[str], env_reads: dict[str, str], fix_open: bool) -> _Draft:
    text = src.text
    draft = _Draft(FileChange(src.rel, src.ftype, src.area, text, text, bom=src.bom))
    if "\r" in text.replace("\r\n", ""):
        draft.change.note = "old Mac line endings (CR only): left as it is"
        return draft
    try:
        draft.tree = ast.parse(text)
    except SyntaxError as e:
        draft.change.note = f"does not parse ({e.msg}, line {e.lineno}): left as it is"
        return draft
    draft.res = PythonFixer(cat, src.rel, text, src.area, shim="shim" in allowed).run()
    text_res = TextFixer(cat, src.rel, text, "python", src.area, env_reads, fix_open).run()
    draft.fixes = _keep([*draft.res.edits.fixes, *text_res.edits.fixes], text.splitlines(), allowed)
    draft.change.manual = [*draft.res.manual, *text_res.manual]
    return draft


def _finish_python(draft: _Draft, placement: shim.Placement | None) -> None:
    change, res = draft.change, draft.res
    if res is None:
        return
    fixes = draft.fixes
    if placement is None and any("shim" in f.needs for f in fixes):
        reason = "bt_compat.py exists there and was not written by tensorlift: pass --shim PATH"
        for f in fixes:
            if "shim" in f.needs:
                change.manual.append(Manual(f.rule, f.line, f.before[:60], reason))
        fixes = [f for f in fixes if "shim" not in f.needs]
    kept = EditSet()
    for f in fixes:
        kept.add(f)
    edits = kept.edits()
    # The import lines added below never use `bt.`, so the unused-import check needs only the rewrites.
    removal = unused_bt_import_edit(res, change.path, edits)
    added: list[Edit | None] = []
    if any("logging" in f.needs for f in kept.fixes):
        added.append(logging_import_edit(res))
    if placement is not None and any("shim" in f.needs for f in kept.fixes):
        added.append(shim_import_edit(res, placement.statement))
    extra: list[Edit] = []
    for e in added:
        if e is None:
            continue
        if removal and removal.start < e.start < removal.end:
            # The removed lines held the anchor: insert before them, without the gap kept for a third-party import.
            text = e.text[: -len(res.index.newline)] if e.text.endswith(res.index.newline * 2) else e.text
            e = Edit(removal.start, removal.start, text)
        extra.append(e)
    if removal and not any(removal.overlaps(x) for x in edits + extra):
        extra.append(removal)
    after = apply_edits(change.before, edits + extra)
    try:
        ast.parse(after)
    except SyntaxError as err:  # pragma: no cover - a bug in a rewrite; never write a broken file
        change.note = f"rewrites would not parse ({err.msg}, line {err.lineno}): left as it is"
        return
    change.after = after
    change.fixes = kept.fixes


# ---------------------------------------------------------------- writing


def write(result: ApplyResult) -> list[str]:
    """Write every changed file (in place, so permissions survive); return the paths written."""
    root = Path(result.root)
    written = []
    for f in result.changed():
        dest = root / PurePosixPath(f.path)
        data = f.after.encode("utf-8")
        if f.bom:
            data = codecs.BOM_UTF8 + data
        if f.created:
            dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        written.append(f.path)
    result.written = True
    return written
