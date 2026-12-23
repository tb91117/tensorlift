"""Find old SDK pins, environment variables and btcli usage in non-Python files.

Covers requirement files, pyproject.toml, setup.py/setup.cfg, Pipfile, conda
environment files, Dockerfiles, shell scripts, Makefiles, pm2 and systemd
configs, YAML and Markdown docs. Python files get only the environment
variable and btcli checks here (the AST scanner handles the rest).
"""

from __future__ import annotations

import operator
import re
from pathlib import PurePosixPath

from .catalog import Catalog
from .model import Finding, Rule

IGNORE = re.compile(r"tensorlift:\s*ignore(?:\[([^\]]*)\])?", re.I)
BTCLI = re.compile(r"(?<![\w/.-])btcli(?![\w-])")
REQ = re.compile(
    r"(?<![\w./@-])(bittensor(?:[-_](?:cli|wallet))?)"
    r"(\[[^\]]*\])?"
    r"((?:\s*(?:===|==|~=|!=|<=|>=|<|>)\s*[0-9][\w.*+!]*\s*,?)*)"
    r"(?![\w./-])",
)
POETRY = re.compile(
    r"^\s*[\"']?(bittensor(?:[-_](?:cli|wallet))?)[\"']?\s*=\s*"
    r"(?:\"([^\"]*)\"|'([^']*)'|\{([^}]*)\})",
    re.I,
)
CLAUSE = re.compile(r"(===|==|~=|!=|<=|>=|<|>|\^|~)?\s*([0-9][\w.*+!]*)")
ORDER_OPS = {">=": operator.ge, ">": operator.gt, "<=": operator.le, "<": operator.lt}
CURRENT_V11 = (11, 3, 14)
V11_SAMPLES = ((11, 0, 0), (11, 1, 0), (11, 3, 14), (11, 99, 0))


def classify(relpath: str) -> tuple[str, str] | None:
    """(file type, report area) for a path, or None to skip the file."""
    p = PurePosixPath(relpath)
    name = p.name.lower()
    parts = [x.lower() for x in p.parts[:-1]]
    if name.endswith((".py", ".pyi")):
        is_test = name.startswith("test_") or name.endswith("_test.py") or "tests" in parts or "test" in parts
        return ("python", "tests" if is_test else "code")
    if re.match(r"^(dev-|test-)?(requirements|constraints)[\w.-]*\.(txt|in)$", name) or (
        "requirements" in parts and name.endswith(".txt")
    ):
        return ("requirements", "deps")
    if name == "pyproject.toml":
        return ("pyproject", "deps")
    if name == "pipfile":
        return ("pyproject", "deps")  # TOML tables of name = "spec", like poetry's
    if name == "setup.cfg":
        return ("requirements", "deps")
    if name in ("environment.yml", "environment.yaml", "conda.yml", "conda.yaml"):
        return ("requirements", "deps")
    if name.startswith(("dockerfile", "containerfile")) or name.endswith((".dockerfile", ".containerfile")):
        return ("shell", "scripts")
    if name in ("makefile", "gnumakefile") or name.endswith(".mk"):
        return ("shell", "scripts")
    if name.endswith((".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd", ".service", ".timer")):
        return ("shell", "scripts")
    if name.startswith(("ecosystem", "pm2")) and name.endswith((".js", ".cjs", ".json", ".yml", ".yaml", ".config.js")):
        return ("shell", "scripts")
    if name.endswith((".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf")):
        return ("config", "config")
    if name in (".env.example", ".env.sample", ".env.template", "env.example", "example.env") or name.endswith(
        (".env.example", ".env.sample", ".env.template")
    ):
        return ("config", "config")
    if name.endswith((".md", ".mdx", ".rst")) or name in ("readme", "readme.txt"):
        return ("docs", "docs")
    return None


def _version(text: str) -> tuple[int, ...] | None:
    nums = []
    for piece in text.split("."):
        m = re.match(r"\d+", piece)
        if not m:
            break
        nums.append(int(m.group(0)))
    return tuple(nums) if nums else None


def _pad(v: tuple[int, ...]) -> tuple[int, int, int]:
    return (tuple(v) + (0, 0, 0))[:3]  # type: ignore[return-value]


def _satisfies(version: tuple[int, int, int], clauses: list[tuple[str, str]]) -> bool:
    for op, raw in clauses:
        wild = raw.endswith(".*")
        base = _version(raw.rstrip(".*"))
        if base is None:
            continue
        b = _pad(base)
        if op in ("==", "===", ""):
            if wild or op == "" and len(base) < 3:
                if tuple(version[: len(base)]) != tuple(base):
                    return False
            elif version != b:
                return False
        elif op == "!=":
            if wild and tuple(version[: len(base)]) == tuple(base):
                return False
            if not wild and version == b:
                return False
        elif op in ORDER_OPS:
            if not ORDER_OPS[op](version, b):
                return False
        elif op == "~=":
            if version < b:
                return False
            keep = max(1, len(base) - 1)
            if tuple(version[:keep]) != tuple(base[:keep]):
                return False
        elif op == "^":
            if version < b:
                return False
            first = next((i for i, x in enumerate(base) if x != 0), len(base) - 1)
            if tuple(version[: first + 1]) != tuple(base[: first + 1]):
                return False
        elif op == "~":
            if version < b:
                return False
            keep = 2 if len(base) >= 2 else 1
            if tuple(version[:keep]) != tuple(base[:keep]):
                return False
    return True


def spec_status(spec: str) -> str:
    """'old' (excludes v11), 'open' (allows v11 without asking for it) or 'new' (asks for v11)."""
    spec = spec.strip()
    if not spec or spec == "*":
        return "open"
    clauses = [(m.group(1) or "", m.group(2)) for m in CLAUSE.finditer(spec)]
    if not clauses:
        return "open"
    if _satisfies(CURRENT_V11, clauses):
        lower_v11 = any(
            op in (">=", ">", "~=", "^", "~", "==", "===") and (_version(v) or (0,))[0] >= 11 for op, v in clauses
        )
        return "new" if lower_v11 else "open"
    if any(_satisfies(s, clauses) for s in V11_SAMPLES):
        return "new"
    return "old"


class TextScanner:
    def __init__(self, catalog: Catalog, path: str, text: str, ftype: str, area: str):
        self.cat = catalog
        self.path = path
        self.lines = text.splitlines()
        self.ftype = ftype
        self.area = area
        self.findings: list[Finding] = []
        self._seen: set[tuple] = set()
        self.env_rules = [(r, re.compile(r.pattern)) for r in catalog.by_kind("env")]
        self.cmd_rules = [(r, re.compile(r.pattern, re.I)) for r in catalog.by_kind("btcli-command")]
        self.flag_rules = catalog.by_kind("btcli-flag")
        self.neuron_rule = catalog.rules.get("TL086")
        self.pin_rules = catalog.by_kind("pin")

    def _ignored(self, line: int, rule_id: str) -> bool:
        m = IGNORE.search(self.lines[line - 1]) if 0 < line <= len(self.lines) else None
        if not m:
            return False
        if not m.group(1):
            return True
        return rule_id in {x.strip() for x in m.group(1).split(",")}

    def add(self, rule: Rule, line: int, col: int, symbol: str, confidence: str = "high") -> None:
        key = (line, rule.id, symbol)
        if key in self._seen or self._ignored(line, rule.id):
            return
        self._seen.add(key)
        snippet = "" if self.area == "config" and ".env" in self.path.lower() else self.lines[line - 1].strip()[:200]
        self.findings.append(
            Finding(
                rule=rule.id,
                path=self.path,
                line=line,
                col=col,
                symbol=symbol,
                action=rule.action,
                title=rule.title,
                v11=rule.v11,
                guide=rule.url,
                area=self.area,
                confidence=confidence,
                snippet=snippet,
            )
        )

    # ------------------------------------------------------------------- pins

    def _pin(self, name: str, extras: str, spec: str, line: int, col: int) -> None:
        pkg = name.lower().replace("_", "-")
        status = spec_status(spec)
        for rule in self.pin_rules:
            if pkg not in {p.lower().replace("_", "-") for p in rule.packages}:
                continue
            symbol = f"{name}{extras or ''}{spec.strip()}"
            if rule.when == "any":
                self.add(rule, line, col, symbol)
            elif rule.when == "torch-extra":
                if extras and "torch" in extras.lower():
                    self.add(rule, line, col, symbol)
            elif rule.when == status:
                self.add(rule, line, col, symbol)

    def _scan_requirement_text(self, text: str, line: int, quoted_only: bool = False) -> None:
        stripped = text.split("#", 1)[0] if not quoted_only else text
        if quoted_only:
            # A quoted requirement is the whole string: "bittensor==10.3.0", not "a Bittensor subnet".
            for q in re.finditer(r"[\"']\s*(bittensor[^\"']*)[\"']", stripped):
                m = REQ.match(q.group(1))
                rest = q.group(1)[m.end() :].strip() if m else ""
                if m and (not rest or rest.startswith(";")):  # allow an environment marker
                    self._pin(m.group(1), m.group(2) or "", m.group(3) or "", line, q.start(1) + 1)
            return
        if self.ftype != "requirements":
            # pip/uv/poetry lines in scripts and docs: only what follows the install verb
            verb = re.search(r"\b(install|add)\b", stripped)
            stripped = stripped[verb.end() :] if verb else ""
        for m in REQ.finditer(stripped):
            after = stripped[m.end() :].lstrip()
            if after.startswith("@"):
                continue  # direct URL install: the version is not in the text
            self._pin(m.group(1), m.group(2) or "", m.group(3) or "", line, m.start() + 1)

    # ------------------------------------------------------------- btcli / env

    def _logical_lines(self):
        """Yield [(line number, text), ...] groups: a trailing backslash (or a PowerShell backtick) continues."""
        group: list[tuple[int, str]] = []
        marks = ("\\", "`") if self.path.lower().endswith(".ps1") else ("\\",)
        for i, raw in enumerate(self.lines, 1):
            group.append((i, raw))
            if raw.rstrip().endswith(marks):
                continue
            yield group
            group = []
        if group:
            yield group

    def _scan_commands(self, allow_neuron_flags: bool) -> None:
        for group in self._logical_lines():
            joined = " ".join(t for _, t in group)
            for rule, rx in self.env_rules:
                for no, text in group:
                    for m in rx.finditer(text):
                        self.add(rule, no, m.start() + 1, m.group(0))
            m = BTCLI.search(joined)
            if m:
                tail = joined[m.end() :]
                for rule, rx in self.cmd_rules:
                    hit = rx.search(tail)
                    if hit:
                        no = self._line_of(group, hit.group(0))
                        self.add(rule, no, 1, "btcli " + " ".join(hit.group(0).split()))
                group_word = (tail.split() or [""])[0].lower()
                for rule in self.flag_rules:
                    for flag in rule.flags:
                        if flag == "--proxy" and group_word == "proxy":
                            continue
                        for no, text in group:
                            for fm in re.finditer(rf"(?<![\w.-]){re.escape(flag)}(?![\w.-])", text):
                                self.add(rule, no, fm.start() + 1, flag)
            elif allow_neuron_flags and self.neuron_rule:
                for flag in self.neuron_rule.flags:
                    for no, text in group:
                        for fm in re.finditer(rf"(?<![\w.-]){re.escape(flag)}(?![\w.-])", text):
                            self.add(self.neuron_rule, no, fm.start() + 1, flag)

    @staticmethod
    def _line_of(group: list[tuple[int, str]], needle: str) -> int:
        first = needle.split()[0] if needle.split() else needle
        for no, text in group:
            if first in text:
                return no
        return group[0][0]

    def _scan_pip_lines(self) -> None:
        for no, text in enumerate(self.lines, 1):
            if re.search(r"\b(pip3?|uv\s+pip|poetry\s+add|uv\s+add|conda\s+install)\b", text):
                self._scan_requirement_text(text, no)

    # ------------------------------------------------------------------ entry

    def scan(self) -> list[Finding]:
        t = self.ftype
        if t == "requirements":
            for no, text in enumerate(self.lines, 1):
                self._scan_requirement_text(text, no)
        elif t == "pyproject":
            for no, text in enumerate(self.lines, 1):
                pm = POETRY.match(text)
                if pm:
                    spec = pm.group(2) or pm.group(3) or ""
                    extras = ""
                    if pm.group(4):
                        vm = re.search(r"version\s*=\s*[\"']([^\"']*)[\"']", pm.group(4))
                        spec = vm.group(1) if vm else ""
                        if "torch" in pm.group(4):
                            extras = "[torch]"
                    self._pin(pm.group(1), extras, spec, no, 1)
                else:
                    self._scan_requirement_text(text, no, quoted_only=True)
            self._scan_commands(allow_neuron_flags=False)
        elif t == "python":
            if PurePosixPath(self.path).name == "setup.py":
                for no, text in enumerate(self.lines, 1):
                    self._scan_requirement_text(text, no, quoted_only=True)
            for group in self._logical_lines():
                for rule, rx in self.env_rules:
                    for no, text in group:
                        for m in rx.finditer(text):
                            self.add(rule, no, m.start() + 1, m.group(0))
            # btcli invoked from Python (subprocess lists or strings): flags only, on lines naming btcli
            for no, text in enumerate(self.lines, 1):
                if BTCLI.search(text):
                    for rule in self.flag_rules:
                        for flag in rule.flags:
                            for fm in re.finditer(rf"(?<![\w.-]){re.escape(flag)}(?![\w.-])", text):
                                self.add(rule, no, fm.start() + 1, flag)
        else:
            self._scan_pip_lines()
            self._scan_commands(allow_neuron_flags=True)
        return self.findings


def scan_text(catalog: Catalog, path: str, text: str, ftype: str, area: str) -> list[Finding]:
    return TextScanner(catalog, path, text, ftype, area).scan()
