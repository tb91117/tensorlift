"""Find bittensor v9/v10 API use in Python source with the ``ast`` module.

Nothing is imported or executed. The scanner works out which local names refer
to the bittensor module, to a Subtensor client and to a metagraph (from
imports, constructor calls, annotations and naming conventions such as
``self.subtensor``), then checks attribute access, calls, keyword arguments
and constants against the catalog.
"""

from __future__ import annotations

import ast
import re

from .catalog import Catalog
from .model import Finding, Rule

SUBTENSOR_CTORS = {"Subtensor", "subtensor", "AsyncSubtensor", "async_subtensor", "get_async_subtensor", "SubtensorApi"}
METAGRAPH_CTORS = {"Metagraph", "metagraph", "AsyncMetagraph"}
WALLET_CTORS = {"Wallet", "wallet"}
GONE_PACKAGES = ("core", "utils", "extras")
DISTINCTIVE = (
    "netuid",
    "hotkey",
    "coldkey",
    "subnet",
    "stake",
    "neuron",
    "delegate",
    "commitment",
    "weights",
    "extrinsic",
    "registered",
    "register",
    "uid",
    "burn",
    "axon",
    "prometheus",
    "hyperparameter",
    "identity",
    "children",
    "parents",
    "balance",
    "emission",
    "metagraph",
    "block",
)
IGNORE = re.compile(r"tensorlift:\s*ignore(?:\[([^\]]*)\])?", re.I)
U16_NAMES = {"u16_max", "U16_MAX", "U16MAX", "MAX_U16"}


def _dotted(node: ast.AST) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _root_name(node: ast.AST) -> str | None:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _short(node: ast.AST, limit: int = 40) -> str:
    try:
        text = ast.unparse(node)
    except Exception:  # pragma: no cover - unparse handles every node ast.parse makes
        text = "<expr>"
    return text if len(text) <= limit else text[: limit - 3] + "..."


class PythonScanner:
    def __init__(self, catalog: Catalog, path: str, source: str, area: str = "code"):
        self.cat = catalog
        self.path = path
        self.source = source
        self.lines = source.splitlines()
        self.area = area
        self.findings: list[Finding] = []
        self._seen: set[tuple] = set()
        self.bt_aliases: set[str] = set()
        self.imports_bittensor = False
        self.subtensor_ctor_names: set[str] = set()
        self.metagraph_ctor_names: set[str] = set()
        self.wallet_ctor_names: set[str] = set()
        self.balance_names: set[str] = {"Balance"}
        self.subtensor_names: set[str] = set()
        self.subtensor_attrs: set[str] = set()
        self.metagraph_names: set[str] = set()
        self.metagraph_attrs: set[str] = set()
        self.parents: dict[int, ast.AST] = {}
        self.module_rules = sorted(catalog.by_kind("import"), key=lambda r: -max(len(m) for m in r.modules))
        self.attr_rules = {n: r for r in catalog.by_kind("module-attr") for n in r.names}
        self.kwarg_rules = catalog.by_kind("kwarg")

    # ------------------------------------------------------------------ helpers

    def _ignored(self, line: int, rule_id: str) -> bool:
        if not 0 < line <= len(self.lines):
            return False
        m = IGNORE.search(self.lines[line - 1])
        if not m:
            return False
        if not m.group(1):
            return True
        wanted = {x.strip() for x in m.group(1).split(",")}
        return rule_id in wanted or any(rule_id.startswith(w.rstrip("*")) for w in wanted if w.endswith("*"))

    def add(self, rule: Rule, node: ast.AST, symbol: str, confidence: str = "high") -> None:
        line = getattr(node, "lineno", 1)
        col = getattr(node, "col_offset", 0) + 1
        key = (line, rule.id) if rule.kind == "u16-math" else (line, rule.id, symbol)
        if key in self._seen or self._ignored(line, rule.id):
            return
        self._seen.add(key)
        snippet = self.lines[line - 1].strip() if 0 < line <= len(self.lines) else ""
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
                snippet=snippet[:200],
            )
        )

    def _is_ctor(self, func: ast.AST, names: set[str], local: set[str]) -> bool:
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in self.bt_aliases:
            return func.attr in names
        if isinstance(func, ast.Name):
            return func.id in local
        return False

    def _call_kind(self, value: ast.AST) -> str | None:
        """'subtensor' / 'metagraph' if the expression builds one."""
        if isinstance(value, ast.Await):
            value = value.value
        if not isinstance(value, ast.Call):
            return None
        func = value.func
        if self._is_ctor(func, SUBTENSOR_CTORS, self.subtensor_ctor_names):
            return "subtensor"
        if self._is_ctor(func, METAGRAPH_CTORS, self.metagraph_ctor_names):
            return "metagraph"
        if isinstance(func, ast.Attribute) and func.attr == "metagraph" and self.kind_of(func.value) == "subtensor":
            return "metagraph"
        return None

    def _annotation_kind(self, ann: ast.AST | None) -> str | None:
        if ann is None:
            return None
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            text = ann.value
        else:
            text = _dotted(ann) or ""
        last = text.split(".")[-1]
        if last in SUBTENSOR_CTORS:
            return "subtensor"
        if last in METAGRAPH_CTORS:
            return "metagraph"
        return None

    def _mark(self, target: ast.AST, kind: str) -> None:
        names = self.subtensor_names if kind == "subtensor" else self.metagraph_names
        attrs = self.subtensor_attrs if kind == "subtensor" else self.metagraph_attrs
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, ast.Attribute):
            attrs.add(target.attr)
        elif isinstance(target, (ast.Tuple, ast.List)):
            pass

    def kind_of(self, node: ast.AST) -> str | None:
        if isinstance(node, ast.Call):
            return self._call_kind(node)
        if isinstance(node, ast.Name):
            ident = node.id
            if ident in self.bt_aliases:
                return None
            if ident in self.subtensor_names:
                return "subtensor"
            if ident in self.metagraph_names:
                return "metagraph"
        elif isinstance(node, ast.Attribute):
            chain = (_dotted(node) or "").lower()
            if "config" in chain.split(".")[:-1] or ".config" in chain or chain.startswith("config"):
                return None
            root = _root_name(node)
            if root in self.bt_aliases:
                # bt.subtensor is the class, not an instance: class-level access such as bt.subtensor.add_args
                return "subtensor-class" if node.attr in SUBTENSOR_CTORS else None
            ident = node.attr
            if ident in self.subtensor_attrs:
                return "subtensor"
            if ident in self.metagraph_attrs:
                return "metagraph"
        else:
            return None
        low = ident.lower()
        if "subtensor" in low:
            return "subtensor"
        if "metagraph" in low or low in ("mg",):
            return "metagraph"
        return None

    # ----------------------------------------------------------------- passes

    def scan(self) -> list[Finding]:
        try:
            tree = ast.parse(self.source)
        except SyntaxError:
            return []
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                self.parents[id(child)] = parent
        self._collect(tree)
        for node in ast.walk(tree):
            method = getattr(self, f"_visit_{type(node).__name__}", None)
            if method:
                method(node)
        return self.findings

    def _collect(self, tree: ast.AST) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name == "bittensor" or a.name.startswith("bittensor."):
                        self.imports_bittensor = True
                        self.bt_aliases.add(a.asname if a.asname and a.name == "bittensor" else "bittensor")
                        if a.asname and a.name != "bittensor":
                            pass
                    if a.name.startswith("bittensor_wallet"):
                        self.imports_bittensor = True
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                mod = node.module
                if mod == "bittensor" or mod.startswith("bittensor.") or mod.startswith("bittensor_wallet"):
                    self.imports_bittensor = True
                    for a in node.names:
                        local = a.asname or a.name
                        if a.name in SUBTENSOR_CTORS:
                            self.subtensor_ctor_names.add(local)
                        elif a.name in METAGRAPH_CTORS:
                            self.metagraph_ctor_names.add(local)
                        elif a.name in WALLET_CTORS:
                            self.wallet_ctor_names.add(local)
                        elif a.name == "Balance":
                            self.balance_names.add(local)
        # Second sweep: assignments and annotations now that constructor names are known.
        for _ in range(2):
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    kind = self._call_kind(node.value)
                    if kind:
                        for t in node.targets:
                            self._mark(t, kind)
                elif isinstance(node, ast.AnnAssign):
                    kind = self._annotation_kind(node.annotation) or (
                        self._call_kind(node.value) if node.value else None
                    )
                    if kind:
                        self._mark(node.target, kind)
                elif isinstance(node, (ast.With, ast.AsyncWith)):
                    for item in node.items:
                        kind = self._call_kind(item.context_expr)
                        if kind and item.optional_vars is not None:
                            self._mark(item.optional_vars, kind)
                elif isinstance(node, ast.arg):
                    kind = self._annotation_kind(node.annotation)
                    if kind:
                        self.subtensor_names.add(node.arg) if kind == "subtensor" else self.metagraph_names.add(
                            node.arg
                        )

    # ------------------------------------------------------------------ visitors

    def _visit_Import(self, node: ast.Import) -> None:
        for a in node.names:
            self._check_module(a.name, node)

    def _visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if not node.module or node.level:
            return
        if self._check_module(node.module, node):
            # The path is gone; also say what the imported names became (e.g. typed exceptions, Axon).
            if node.module.startswith("bittensor."):
                for a in node.names:
                    rule = self.attr_rules.get(a.name)
                    if rule and a.name not in rule.call_only:
                        self.add(rule, node, f"from {node.module} import {a.name}")
            return
        if node.module == "bittensor":
            for a in node.names:
                full = f"{node.module}.{a.name}"
                hit = self._check_module(full, node)
                if not hit:
                    self._check_bt_name(a.name, node, symbol=f"from bittensor import {a.name}", is_call=None)

    def _check_module(self, module: str, node: ast.AST) -> bool:
        for rule in self.module_rules:
            for m in rule.modules:
                if module == m or module.startswith(m + "."):
                    self.add(rule, node, module)
                    return True
        return False

    def _check_bt_name(self, name: str, node: ast.AST, symbol: str, is_call: bool | None) -> None:
        rule = self.attr_rules.get(name)
        if rule:
            if name in rule.call_only and is_call is False:
                return
            if name in rule.call_only and is_call is None:
                return  # `from bittensor import config` alone proves nothing
            self.add(rule, node, symbol)
            return
        if name not in self.cat.v11_names and name in self.cat.v10_exports:
            generic = self.cat.rules["TL020"]
            self.add(generic, node, symbol)

    def _visit_Attribute(self, node: ast.Attribute) -> None:
        parent = self.parents.get(id(node))
        is_call = isinstance(parent, ast.Call) and parent.func is node
        value = node.value

        # bt.X
        if isinstance(value, ast.Name) and value.id in self.bt_aliases:
            if node.attr in GONE_PACKAGES:
                outer: ast.AST = node
                while isinstance(self.parents.get(id(outer)), ast.Attribute):
                    outer = self.parents[id(outer)]
                dotted = (_dotted(outer) or "").replace(value.id, "bittensor", 1)
                if not self._check_module(dotted, node):
                    self.add(self.cat.rules["TL001"], node, dotted)
                return
            self._check_bt_name(node.attr, node, f"{value.id}.{node.attr}", is_call)
            return

        # bt.<class>.add_args(parser) and friends
        if node.attr == "add_args" and isinstance(value, ast.Attribute) and _root_name(value) in self.bt_aliases:
            self.add(self.cat.rules["TL012"], node, f"{_short(value)}.add_args")
            return

        kind = self.kind_of(value)
        if kind == "subtensor":
            self._check_subtensor_attr(node, is_call)
        elif kind == "metagraph":
            rule = self.cat.metagraph.get(node.attr)
            if rule:
                self.add(rule, node, f"{_short(value)}.{node.attr}")
        elif kind is None and is_call and self.imports_bittensor:
            self._check_distinctive(node)

        if self.imports_bittensor:
            if node.attr == "tao" and not (isinstance(value, ast.Name) and value.id in self.bt_aliases):
                self.add(self.cat.rules["TL042"], node, f"{_short(value)}.tao", confidence="medium")
            if node.attr in self.cat.result_attrs:
                self.add(self.cat.result_attrs[node.attr], node, f"{_short(value)}.{node.attr}", confidence="medium")
            if node.attr in ("set_unit", "get_unit", "rao_unit", "from_float"):
                balance_recv = self._is_balance(value)
                if balance_recv or node.attr != "from_float":
                    self.add(
                        self.cat.rules["TL043"],
                        node,
                        f"{_short(value)}.{node.attr}",
                        confidence="high" if balance_recv else "medium",
                    )
            if node.attr in U16_NAMES:
                self.add(self.cat.rules["TL041"], node, node.attr, confidence="medium")

    def _is_balance(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            return node.id in self.balance_names
        if isinstance(node, ast.Attribute):
            return node.attr == "Balance"
        return False

    def _check_subtensor_attr(self, node: ast.Attribute, is_call: bool) -> None:
        name = node.attr
        symbol = f"{_short(node.value)}.{name}"
        if name in self.cat.v11_subtensor:
            # v11 namespaces share names with v10 methods (sub.weights, sub.neurons): only a direct call is old.
            if is_call and name in self.cat.v11_namespaces and name in self.cat.subtensor:
                self.add(self.cat.subtensor[name], node, symbol)
            return
        rule = self.cat.subtensor.get(name)
        if rule:
            self.add(rule, node, symbol)

    def _check_distinctive(self, node: ast.Attribute) -> None:
        name = node.attr
        if isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
            return
        if isinstance(node.value, ast.Attribute) and node.value.attr in self.cat.v11_namespaces:
            return  # client.hyperparameters.min_allowed_weights(...) is already the v11 call
        rule = self.cat.subtensor.get(name)
        if not rule or name in self.cat.v11_subtensor or len(name) < 12:
            return
        if not any(k in name for k in DISTINCTIVE):
            return
        self.add(rule, node, f"{_short(node.value)}.{name}", confidence="medium")

    def _visit_Call(self, node: ast.Call) -> None:
        func = node.func
        kwargs = {k.arg for k in node.keywords if k.arg}
        contexts: set[str] = set()
        if self._is_ctor(func, SUBTENSOR_CTORS, self.subtensor_ctor_names):
            contexts.add("subtensor-ctor")
        if self._is_ctor(func, WALLET_CTORS, self.wallet_ctor_names):
            contexts.add("wallet-ctor")
        if self._is_ctor(func, METAGRAPH_CTORS, self.metagraph_ctor_names):
            contexts.add("metagraph-ctor")
        sub_method = isinstance(func, ast.Attribute) and self.kind_of(func.value) == "subtensor"
        if sub_method:
            contexts.add("subtensor-method")
        if contexts:
            for rule in self.kwarg_rules:
                if not contexts & set(rule.on):
                    continue
                for kw in node.keywords:
                    if kw.arg in rule.names:
                        self.add(
                            rule, kw.value if hasattr(kw.value, "lineno") else node, f"{_short(func)}({kw.arg}=...)"
                        )
        if sub_method:
            name = func.attr
            for rule in self.cat.by_kind("call-missing-kwarg"):
                if name in rule.names and rule.missing not in kwargs:
                    self.add(rule, node, f"{_short(func)}(...)")
            for rule in self.cat.by_kind("manual-commit-reveal"):
                if name in rule.names:
                    self.add(rule, node, f"{_short(func)}(...)")
        if isinstance(func, ast.Attribute) and func.attr == "from_tao" and self._is_balance(func.value):
            if len(node.args) >= 2 or "netuid" in kwargs:
                self.add(self.cat.rules["TL044"], node, f"{_short(func)}(..., netuid)")

    def _visit_Constant(self, node: ast.Constant) -> None:
        if not self.imports_bittensor:
            return
        if isinstance(node.value, int) and not isinstance(node.value, bool) and node.value in (65535, 65536):
            self.add(self.cat.rules["TL041"], node, str(node.value), confidence="medium")
        elif isinstance(node.value, str) and "InsufficientBalance" in node.value:
            if re.search(self.cat.rules["TL045"].pattern, node.value):
                self.add(self.cat.rules["TL045"], node, "'InsufficientBalance'")

    def _visit_BinOp(self, node: ast.BinOp) -> None:
        if (
            self.imports_bittensor
            and isinstance(node.op, ast.Pow)
            and isinstance(node.left, ast.Constant)
            and node.left.value == 2
            and isinstance(node.right, ast.Constant)
            and node.right.value == 16
        ):
            self.add(self.cat.rules["TL041"], node, "2**16", confidence="medium")

    def _visit_Name(self, node: ast.Name) -> None:
        if self.imports_bittensor and node.id in U16_NAMES:
            self.add(self.cat.rules["TL041"], node, node.id, confidence="medium")


def scan_python(catalog: Catalog, path: str, source: str, area: str = "code") -> tuple[list[Finding], bool]:
    """Return the findings and whether the file imports bittensor."""
    s = PythonScanner(catalog, path, source, area)
    findings = sorted(s.scan(), key=lambda f: (f.line, f.col, f.rule))
    return findings, s.imports_bittensor
