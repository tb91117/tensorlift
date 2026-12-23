"""Rewrite old pins, environment variable names and btcli usage outside Python code.

Works on the files ``textscan`` reads: requirement files, ``pyproject.toml``,
``Pipfile``, ``setup.py`` strings, Dockerfiles, shell scripts, Makefiles,
YAML and Markdown. Every rewrite is one the official migration guide states
as a direct replacement:

* ``bittensor`` pins that exclude v11 (or leave the upgrade open while the
  code is being migrated) become ``bittensor>=11,<12``; extras are kept, so
  a ``[torch]`` extra stays for a person to review (TL054).
* ``bittensor-cli`` and ``bittensor-wallet`` requirements are removed
  (bittensor 11 ships both); in an install command with no other bittensor
  requirement they become ``bittensor``.
* btcli global flags (``--wallet.name`` to ``--wallet``, ``--no-prompt`` to
  ``--yes``, ...) and moved commands (``subnets start`` to ``sudo start``,
  ``config add-proxy`` to ``proxy book add``, ``root subscribe`` to
  ``stake add --netuid 0``, ``sudo set --param`` to ``--name``), only inside
  a btcli command.
* ``BT_SUBTENSOR_NETWORK`` and ``BT_WALLET_NAME`` become ``BT_NETWORK`` and
  ``BT_WALLET``, unless something in the project reads the old name itself
  (then renaming one side would break the other, so a person decides).
"""

from __future__ import annotations

import io
import re
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .catalog import Catalog
from .edits import Edit, EditSet, Fix, Manual, SourceIndex
from .textscan import BTCLI, POETRY, REQ, spec_status

V11_SPEC = ">=11,<12"
SUPERSEDED = {"bittensor-cli": "TL052", "bittensor-wallet": "TL053"}

#: btcli v9 global flag -> v11 flag (the guide's "Global flags" table).
FLAG_TARGETS = {
    "--wallet.name": "--wallet",
    "--wallet-name": "--wallet",
    "--wallet.hotkey": "--wallet-hotkey",
    "--wallet.path": "--wallet-path",
    "--subtensor.network": "--network",
    "--chain": "--network",
    "--subtensor.chain_endpoint": "--network",
    "--no-prompt": "--yes",
    "--no_prompt": "--yes",
    "--json-output": "--json",
    "--json-out": "--json",
    "--mev-protection": "--mev-shield",
    "--no-mev-protection": "--no-mev-shield",
    "--proxy": "--proxy-for",
}
#: Old environment variable -> (rule, v11 name). Other env rules have no one-to-one rename.
ENV_RENAMES = {"BT_SUBTENSOR_NETWORK": ("TL060", "BT_NETWORK"), "BT_WALLET_NAME": ("TL062", "BT_WALLET")}

PIP_LINE = re.compile(r"\b(pip3?|uv\s+pip|poetry\s+add|uv\s+add|conda\s+install)\b")
INSTALL_VERB = re.compile(r"\b(install|add)\b")
EVENT = re.compile(
    r"(?P<btcli>(?<![\w/.-])btcli(?![\w-]))"
    r"|(?P<sep>&&|\|\||[;|])"
    r"|(?P<flag>(?<![\w.-])--[A-Za-z][\w.-]*)"
)
SUBNET_TO_SUDO = re.compile(
    r"(subnets|subnet|s)(\s+)(start|check-start|check_start|set-identity|set_identity|get-identity|get_identity"
    r"|set-symbol|set_symbol|mechanisms)\b"
)
PROXY_BOOK = re.compile(r"(config|c)\s+(add-proxy|add_proxy|proxies|remove-proxy|remove_proxy)\b")
PROXY_BOOK_TARGET = {
    "add-proxy": "add",
    "add_proxy": "add",
    "proxies": "list",
    "remove-proxy": "remove",
    "remove_proxy": "remove",
}
ROOT_SUBSCRIBE = re.compile(r"root\s+subscribe\b")
SUDO_SET = re.compile(r"(sudo|su)\s+set\b")
DEPS_TYPES = ("requirements", "pyproject", "python")


def _norm(name: str) -> str:
    return name.lower().replace("_", "-")


@dataclass
class TextResult:
    path: str
    text: str
    edits: EditSet = field(default_factory=EditSet)
    manual: list[Manual] = field(default_factory=list)


@dataclass
class _Segment:
    """One btcli command inside a logical line: its group word and the flags in it."""

    group: str = ""
    command: str = ""
    flags: list[tuple[str, int, int, int]] = field(default_factory=list)  # flag, start, end, line


class TextFixer:
    def __init__(
        self,
        catalog: Catalog,
        path: str,
        text: str,
        ftype: str,
        area: str,
        env_reads: dict[str, str] | None = None,
        fix_open_pins: bool = True,
    ):
        self.cat = catalog
        self.path = path
        self.text = text
        self.ftype = ftype
        self.area = area
        self.ix = SourceIndex(text)
        self.result = TextResult(path, text)
        self.env_reads = env_reads or {}
        self.fix_open_pins = fix_open_pins
        self.name = PurePosixPath(path).name.lower()
        self.flag_rules = {flag: rule.id for rule in catalog.by_kind("btcli-flag") for flag in rule.flags}

    # ----------------------------------------------------------------- helpers

    def _lines(self) -> Iterator[tuple[int, str, int]]:
        count = len(self.ix.starts) - (1 if self.text.endswith(("\n", "\r")) else 0) if self.text else 0
        for no in range(1, count + 1):
            yield no, self.ix.line(no), self.ix.line_start(no)

    def _fix(self, rule: str, line: int, title: str, edits: list[Edit]) -> bool:
        fix = Fix(rule=rule, line=line, title=title, edits=edits, before=self.ix.line(line).strip())
        if not self.result.edits.add(fix):
            self._manual(rule, line, title, "overlaps another rewrite on the same line")
            return False
        return True

    def _manual(self, rule: str, line: int, symbol: str, reason: str) -> None:
        note = Manual(rule, line, symbol, reason)
        if not any((m.rule, m.line, m.symbol) == (rule, line, symbol) for m in self.result.manual):
            self.result.manual.append(note)

    def _remove_line(self, no: int) -> Edit:
        return Edit(self.ix.line_start(no), self.ix.line_end(no), "")

    def _wants_pin(self, spec: str) -> str | None:
        """The rule a bittensor requirement breaks (and so gets rewritten), or None."""
        status = spec_status(spec)
        if status == "old":
            return "TL050"
        if status == "open" and self.fix_open_pins and (self.ftype in DEPS_TYPES or spec.strip()):
            return "TL051"
        return None

    # ------------------------------------------------------------------- run

    def run(self) -> TextResult:
        t = self.ftype
        if t == "requirements":
            self._requirement_lines()
        elif t == "pyproject":
            self._toml_lines()
            self._btcli()
            self._env()
        elif t == "python":
            if self.name == "setup.py":
                for no, line, base in self._lines():
                    self._quoted(no, line, base, python=True)
            self._python_btcli()
        else:
            self._pip_lines()
            self._btcli()
            self._env()
        return self.result

    # -------------------------------------------------------------------- pins

    def _requirement_lines(self) -> None:
        """requirements*.txt, constraints, setup.cfg, environment.yml: one requirement per line."""
        locked = "--hash=" in self.text or re.search(r"^\s*#\s*via\b", self.text, re.M) is not None
        for no, line, base in self._lines():
            code = line.split("#", 1)[0]
            for m in REQ.finditer(code):
                if code[m.end() :].lstrip().startswith("@"):
                    continue
                pkg = _norm(m.group(1))
                head = code[: m.start()].strip()
                tail = code[m.end() :].strip()
                if head not in ("", "-"):
                    continue  # "key = value" (setup.cfg metadata) or an option line, not a requirement
                if locked:
                    if pkg == "bittensor" and self._wants_pin(m.group(3) or "") or pkg in SUPERSEDED:
                        rule = SUPERSEDED.get(pkg) or self._wants_pin(m.group(3) or "") or "TL050"
                        reason = "a compiled lock file: change the input requirements and compile it again"
                        self._manual(rule, no, m.group(0).strip(), reason)
                    continue
                if pkg == "bittensor":
                    self._pin(m, no, base, in_shell=False)
                elif pkg in SUPERSEDED:
                    if not tail or tail.startswith(";"):
                        self._fix(
                            SUPERSEDED[pkg], no, f"remove {m.group(1)} (bittensor 11 ships it)", [self._remove_line(no)]
                        )
                    else:
                        self._manual(SUPERSEDED[pkg], no, m.group(1), "remove it by hand (shares the line)")

    def _pin(self, m: re.Match, no: int, base: int, in_shell: bool) -> None:
        """Rewrite one REQ match (offsets relative to ``base``); ``in_shell``: quote ``<``/``>`` for a shell."""
        spec = m.group(3) or ""
        rule = self._wants_pin(spec)
        if rule is None:
            return
        end = m.end(3) if m.group(3) is not None else m.end(2) if m.group(2) is not None else m.end(1)
        end -= len(spec) - len(spec.rstrip(" \t,")) if spec else 0
        new = f"{m.group(1)}{m.group(2) or ''}{V11_SPEC}"
        line_text = self.ix.line(no)
        if in_shell:
            new = self._shell_quote(line_text, m.start(1), new)
        old = line_text[m.start(1) : end]
        self._fix(rule, no, f"{old.strip() or m.group(1)} -> {new}", [Edit(base + m.start(1), base + end, new)])

    @staticmethod
    def _shell_quote(line: str, pos: int, token: str) -> str:
        """Quote a requirement with ``<``/``>`` for a shell, matching any quotes already open around it."""
        if pos > 0 and line[pos - 1] in "\"'":
            return token
        before = line[:pos]
        doubles = len(re.findall(r'(?<!\\)"', before))
        singles = len(re.findall(r"(?<!\\)'", before))
        if doubles % 2:
            return f"'{token}'"
        if singles % 2:
            return f'"{token}"'
        return f'"{token}"'

    def _toml_lines(self) -> None:
        """pyproject.toml and Pipfile: PEP 508 strings and poetry/pipenv ``name = spec`` tables."""
        for no, line, base in self._lines():
            pm = POETRY.match(line)
            if pm:
                self._poetry(pm, no, base, line)
                continue
            if re.match(r"\s*(name|description|summary|readme|keywords)\s*=", line):
                continue
            self._quoted(no, line, base, python=False)

    def _poetry(self, pm: re.Match, no: int, base: int, line: str) -> None:
        pkg = _norm(pm.group(1))
        if pkg in SUPERSEDED:
            tail = line[pm.end() :].split("#", 1)[0].strip()
            if not tail:
                self._fix(SUPERSEDED[pkg], no, f"remove {pm.group(1)} (bittensor 11 ships it)", [self._remove_line(no)])
            else:
                self._manual(SUPERSEDED[pkg], no, pm.group(1), "remove it by hand")
            return
        if pkg != "bittensor":
            return
        if pm.group(4) is not None:  # inline table: rewrite its version string only
            table_start = pm.start(4)
            vm = re.search(r"version\s*=\s*([\"'])([^\"']*)\1", pm.group(4))
            if not vm:
                return
            rule = self._wants_pin(vm.group(2))
            if rule:
                s = base + table_start + vm.start(2)
                self._fix(
                    rule, no, f"version {vm.group(2)!r} -> {V11_SPEC!r}", [Edit(s, s + len(vm.group(2)), V11_SPEC)]
                )
            return
        group = 2 if pm.group(2) is not None else 3
        spec = pm.group(group)
        rule = self._wants_pin(spec)
        if rule:
            s = base + pm.start(group)
            self._fix(rule, no, f"bittensor = {spec!r} -> {V11_SPEC!r}", [Edit(s, s + len(spec), V11_SPEC)])

    def _quoted(self, no: int, line: str, base: int, python: bool) -> None:
        """Quoted PEP 508 strings ("bittensor==10.3.0", "bittensor-cli>=9") on one line."""
        for q in re.finditer(r"([\"'])\s*(bittensor[^\"']*)\1", line):
            content = q.group(2)
            m = REQ.match(content)
            if not m:
                continue
            rest = content[m.end() :].strip()
            if rest and not rest.startswith(";"):
                continue
            pkg = _norm(m.group(1))
            if pkg == "bittensor":
                offset = base + q.start(2)
                spec = m.group(3) or ""
                rule = self._wants_pin(spec)
                if rule is None:
                    continue
                end = m.end(3) if m.group(3) is not None else m.end(2) if m.group(2) is not None else m.end(1)
                end -= len(spec) - len(spec.rstrip(" \t,")) if spec else 0
                new = f"{m.group(1)}{m.group(2) or ''}{V11_SPEC}"
                self._fix(rule, no, f"{content[:end].strip()} -> {new}", [Edit(offset, offset + end, new)])
            elif pkg in SUPERSEDED:
                edit = self._remove_element(no, base + q.start(), base + q.end())
                if edit is None:
                    self._manual(SUPERSEDED[pkg], no, content, "remove it from the list by hand")
                else:
                    self._fix(SUPERSEDED[pkg], no, f"remove {m.group(1)} (bittensor 11 ships it)", [edit])

    def _remove_element(self, no: int, start: int, end: int) -> Edit | None:
        """Remove one list element (a quoted string) with its comma; None when the layout is unusual."""
        line_start, line_end = self.ix.line_start(no), self.ix.line_end(no)
        content_end = line_start + len(self.ix.line(no))
        before = self.text[line_start:start]
        after = self.text[end:content_end]
        comma_after = re.match(r"\s*,[ \t]*", after)
        if comma_after:
            rest = after[comma_after.end() :]
            if not before.strip() and (not rest.strip() or rest.lstrip().startswith("#")):
                return Edit(line_start, line_end, "")  # the element had its own line
            return Edit(start, end + comma_after.end(), "")
        comma_before = re.search(r",\s*$", before)
        if comma_before:
            return Edit(line_start + comma_before.start(), end, "")
        if before.rstrip().endswith(("[", "(")) and after.lstrip().startswith(("]", ")")):
            return Edit(start, end, "")
        return None

    def _pip_lines(self) -> None:
        """pip/uv/poetry/conda install commands in scripts, Dockerfiles, YAML and docs."""
        for no, line, base in self._lines():
            if not PIP_LINE.search(line):
                continue
            code = line.split("#", 1)[0]
            verb = INSTALL_VERB.search(code)
            if not verb:
                continue
            reqs = [m for m in REQ.finditer(code, verb.end()) if not code[m.end() :].lstrip().startswith("@")]
            has_bittensor = any(_norm(m.group(1)) == "bittensor" for m in reqs)
            for m in reqs:
                pkg = _norm(m.group(1))
                if pkg == "bittensor":
                    self._pin(m, no, base, in_shell=True)
                elif pkg in SUPERSEDED:
                    self._pip_superseded(m, no, base, line, has_bittensor)
                    has_bittensor = True  # a second superseded package on the line is removed

    def _pip_superseded(self, m: re.Match, no: int, base: int, line: str, has_bittensor: bool) -> None:
        rule = SUPERSEDED[_norm(m.group(1))]
        start, end = m.start(1), m.end(3) if m.group(3) is not None else m.end()
        spec = m.group(3) or ""
        end -= len(spec) - len(spec.rstrip(" \t,")) if spec else 0
        quoted = start > 0 and line[start - 1] in "\"'" and end < len(line) and line[end] == line[start - 1]
        if quoted:
            start, end = start - 1, end + 1
        if has_bittensor:
            lead = len(line[:start]) - len(line[:start].rstrip(" \t"))
            if lead == 0:
                self._manual(rule, no, m.group(1), "remove it from the command by hand")
                return
            title = f"remove {m.group(1)} from the install (bittensor 11 ships it)"
            self._fix(rule, no, title, [Edit(base + start - lead, base + end, "")])
        else:
            new = '"bittensor"' if quoted and line[start] == '"' else "'bittensor'" if quoted else "bittensor"
            self._fix(
                rule, no, f"{m.group(1)} -> bittensor (one package in v11)", [Edit(base + start, base + end, new)]
            )

    # ------------------------------------------------------------------ btcli

    def _groups(self) -> Iterator[list[tuple[int, str, int]]]:
        """Logical lines: physical lines joined by a trailing ``\\`` (or a backtick in PowerShell)."""
        group: list[tuple[int, str, int]] = []
        marks = ("\\", "`") if self.name.endswith(".ps1") else ("\\",)
        for item in self._lines():
            group.append(item)
            if item[1].rstrip().endswith(marks):
                continue
            yield group
            group = []
        if group:
            yield group

    def _btcli(self) -> None:
        for group in self._groups():
            if not any(BTCLI.search(text) for _, text, _ in group):
                continue
            seg: _Segment | None = None
            for no, text, base in group:
                for ev in EVENT.finditer(text):
                    if ev.group("btcli"):
                        self._close(seg)
                        seg = _Segment()
                        self._command(seg, no, text, base, ev.end())
                    elif ev.group("sep"):
                        self._close(seg)
                        seg = None
                    elif seg is not None:
                        seg.flags.append((ev.group("flag"), base + ev.start(), base + ev.end(), no))
            self._close(seg)

    def _command(self, seg: _Segment, no: int, text: str, base: int, pos: int) -> None:
        """Read the group and command after ``btcli`` and rewrite moved commands."""
        ws = re.match(r"\s+", text[pos:])
        if not ws:
            return
        at = pos + ws.end()
        words = re.match(r"([A-Za-z][\w-]*)(?:\s+([A-Za-z][\w-]*))?", text[at:])
        if words:
            seg.group = words.group(1)
            seg.command = words.group(2) or ""
        m = SUBNET_TO_SUDO.match(text, at)
        if m:
            s = base + m.start(1)
            title = f"btcli {m.group(1)} {m.group(3)} -> btcli sudo {m.group(3)}"
            self._fix("TL080", no, title, [Edit(s, s + len(m.group(1)), "sudo")])
            seg.group = "sudo"
            return
        m = PROXY_BOOK.match(text, at)
        if m:
            target = f"proxy book {PROXY_BOOK_TARGET[m.group(2)]}"
            self._fix(
                "TL081", no, f"btcli {m.group(0)} -> btcli {target}", [Edit(base + m.start(), base + m.end(), target)]
            )
            seg.group = "proxy"
            return
        m = ROOT_SUBSCRIBE.match(text, at)
        if m:
            target = "stake add --netuid 0"
            self._fix(
                "TL085", no, f"btcli root subscribe -> btcli {target}", [Edit(base + m.start(), base + m.end(), target)]
            )
            seg.group = "stake"
            return
        if SUDO_SET.match(text, at):
            seg.group, seg.command = "sudo", "set"

    def _close(self, seg: _Segment | None) -> None:
        if seg is None or not seg.flags:
            return
        present = {f for f, *_ in seg.flags}
        renamed: dict[str, list[tuple[str, int, int, int]]] = {}
        for item in seg.flags:
            flag = item[0]
            if flag == "--param" and seg.group == "sudo" and seg.command == "set":
                renamed.setdefault("--name", []).append(item)
                continue
            if flag not in FLAG_TARGETS or flag not in self.flag_rules:
                continue
            if flag == "--proxy" and seg.group == "proxy":
                continue
            renamed.setdefault(FLAG_TARGETS[flag], []).append(item)
        for target, items in renamed.items():
            clash = len(items) > 1 or target in present
            for flag, start, end, no in items:
                rule = "TL078" if flag == "--param" else self.flag_rules[flag]
                if clash:
                    self._manual(rule, no, flag, f"more than one flag would become {target}: keep one by hand")
                else:
                    self._fix(rule, no, f"btcli {flag} -> {target}", [Edit(start, end, target)])

    def _python_btcli(self) -> None:
        """btcli flags inside string literals on Python lines that name btcli (subprocess calls)."""
        try:
            tokens = list(tokenize.generate_tokens(io.StringIO(self.text).readline))
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return
        kinds = {tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", tokenize.STRING)}
        strings: dict[int, list[tuple[int, int]]] = {}
        for tok in tokens:
            if tok.type in kinds and tok.start[0] == tok.end[0]:
                strings.setdefault(tok.start[0], []).append((tok.start[1], tok.end[1]))
        for no, line, base in self._lines():
            if not BTCLI.search(line) or no not in strings:
                continue
            for flag, rule in self.flag_rules.items():
                if flag == "--proxy" or flag not in FLAG_TARGETS:
                    continue
                for fm in re.finditer(rf"(?<![\w.-]){re.escape(flag)}(?![\w.-])", line):
                    if any(a <= fm.start() and fm.end() <= b for a, b in strings[no]):
                        target = FLAG_TARGETS[flag]
                        self._fix(
                            rule, no, f"btcli {flag} -> {target}", [Edit(base + fm.start(), base + fm.end(), target)]
                        )

    # -------------------------------------------------------------------- env

    def _env(self) -> None:
        for old, (rule, new) in ENV_RENAMES.items():
            rx = re.compile(rf"\b{old}\b")
            for no, line, base in self._lines():
                for m in rx.finditer(line):
                    reader = self.env_reads.get(old)
                    if reader:
                        self._manual(
                            rule, no, old, f"{reader} reads {old} itself: rename the reads and settings together"
                        )
                        continue
                    self._fix(rule, no, f"{old} -> {new}", [Edit(base + m.start(), base + m.end(), new)])


# ------------------------------------------------------------------ env reads

ENV_READ_PATTERNS = (
    r"\$\{?{name}\b",  # $NAME, ${NAME} (shell, compose, Makefile)
    r"%{name}%",  # cmd
    r"\$env:{name}\b",  # PowerShell
    r"process\.env(?:\.{name}\b|\[\s*[\"']{name}[\"'])",  # pm2 / node
    r"\$\({name}\)",  # Makefile
)


def env_reads_in(text: str, ftype: str, names: tuple[str, ...] = tuple(ENV_RENAMES)) -> dict[str, int]:
    """Old env names this file reads (not sets), with the first line that does."""
    found: dict[str, int] = {}
    lines = text.splitlines()
    for name in names:
        if ftype == "python":
            rx = re.compile(rf"[\"']{name}[\"']")
        else:
            rx = re.compile("|".join(p.replace("{name}", name) for p in ENV_READ_PATTERNS))
        for no, line in enumerate(lines, 1):
            if rx.search(line):
                found[name] = no
                break
    return found
