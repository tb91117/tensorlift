"""Data types shared by the catalog, the scanners and the reports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

GUIDE_URL = "https://bittensor.com/docs/migration"

#: Order matters: reports sort by it and --fail-on compares against it.
ACTIONS = ("rewrite", "review", "redesign")

ACTION_HELP = {
    "rewrite": "mechanical change with a direct v11 equivalent",
    "review": "behaviour or units change; a person must check the result",
    "redesign": "no v11 equivalent; this part must be rebuilt",
}


@dataclass(frozen=True)
class Rule:
    id: str
    kind: str
    title: str
    action: str
    v11: str
    guide: str = ""
    note: str = ""
    source: str = "catalog"  # catalog | guide | api
    old: str = ""  # the guide row's old cell, for generated rules
    guide_row: int | None = None
    alternatives: tuple[tuple[str, str], ...] = ()
    # matcher parameters (which ones apply depends on kind)
    names: tuple[str, ...] = ()
    modules: tuple[str, ...] = ()
    call_only: tuple[str, ...] = ()
    on: tuple[str, ...] = ()
    missing: str = ""
    receiver: str = ""
    pattern: str = ""
    packages: tuple[str, ...] = ()
    when: str = ""
    flags: tuple[str, ...] = ()
    trap: str = ""  # set for silent behaviour changes: what happens without an error

    @property
    def url(self) -> str:
        return f"{GUIDE_URL}#{self.guide}" if self.guide else GUIDE_URL

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "title": self.title,
            "action": self.action,
            "v11": self.v11,
            "guide": self.url,
            "source": self.source,
        }
        if self.note:
            d["note"] = self.note
        if self.old:
            d["old"] = self.old
        if self.alternatives:
            d["alternatives"] = [{"old": o, "v11": n} for o, n in self.alternatives]
        if self.trap:
            d["trap"] = self.trap
        return d


@dataclass
class Finding:
    rule: str
    path: str
    line: int
    col: int
    symbol: str
    action: str
    title: str
    v11: str
    guide: str
    area: str  # code | deps | scripts | config | docs
    confidence: str = "high"  # high | medium
    snippet: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ScanResult:
    root: str
    files_scanned: int = 0
    python_files: int = 0
    skipped: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        c = {a: 0 for a in ACTIONS}
        for f in self.findings:
            c[f.action] += 1
        return c

    def files_with_findings(self) -> int:
        return len({f.path for f in self.findings})
