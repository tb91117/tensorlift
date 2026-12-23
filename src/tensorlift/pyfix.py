"""Rewrite bittensor v9/v10 Python code to v11 where the change is mechanical.

Each rewrite replaces exact source spans found with ``ast`` and keeps every
other character, so formatting, comments and line endings survive. A rewrite
is made only when it is provably the same behaviour (or the official guide's
direct replacement with identical arguments); anything else is left for a
person, often with the reason, and the scan still reports it.

What is rewritten:

* ``bt.logging.info/debug/warning/error/critical/exception(msg)`` to the
  standard ``logging`` module (``success`` to ``info``, ``trace`` to
  ``debug``), adding ``import logging``. Calls with a second positional
  argument are left alone: v10 treated it as a prefix, stdlib logging treats
  it as a %-format argument.
* ``bt.config(parser)``, ``bt.<X>.add_args(parser)``, ``bt.subtensor(config=)``,
  ``bt.wallet(config=)`` and the ``bt.logging`` configuration calls to the
  generated ``bt_compat`` module (see ``shim.py``).
* Subtensor reads with a one-to-one v11 read (``get_current_block``,
  ``get_balance``, ``get_uid_for_hotkey_on_subnet``, ``metagraph``, ...),
  ``is_hotkey_registered*`` and ``set_weights`` with an explicit
  ``version_key`` (to ``bt.SetWeights`` executed with ``client.execute``;
  v10's waiting defaults are written out).
* ``bittensor_wallet`` imports (and its ``wallet``, ``keypair`` and ``keyfile``
  submodules), v10 module paths for ``Subtensor``,
  ``Balance``, ``Metagraph``, ``tao`` and ``rao``, ``AsyncSubtensor`` in
  ``async with``, ``metagraph.n`` and ``Balance.from_float``.
"""

from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
from dataclasses import dataclass, field

from .catalog import Catalog
from .edits import Edit, EditSet, Fix, Manual, SourceIndex, comment_free, separator_comma
from .model import Finding
from .pyscan import PythonScanner

LOG_METHODS = {
    "info": "info",
    "debug": "debug",
    "warning": "warning",
    "error": "error",
    "critical": "critical",
    "exception": "exception",
    "success": "info",
    "trace": "debug",
}
LOG_KWARGS = {"exc_info", "stack_info", "stacklevel", "extra"}

#: bt.logging configuration calls and their bt_compat replacement.
SHIM_LOGGING = {
    "set_config": "setup_logging",
    "add_args": "add_logging_args",
    "check_config": "check_logging_config",
    "register_primary_logger": "register_primary_logger",
    "set_debug": "set_debug",
    "set_trace": "set_trace",
    "set_info": "set_info",
    "set_warning": "set_warning",
    "set_default": "set_default",
    "enable_debug": "set_debug",
    "enable_trace": "set_trace",
    "enable_info": "set_info",
    "enable_warning": "set_warning",
    "enable_default": "set_default",
    "on": "set_default",
    "off": "logging_off",
    "disable_logging": "logging_off",
    "get_level": "get_level",
    "setLevel": "set_level",
    "enable_third_party_loggers": "enable_third_party_loggers",
    "disable_third_party_loggers": "disable_third_party_loggers",
}
#: v10 state-machine events: they took no real argument (anything passed was ignored).
LOGGING_TRANSITIONS = {
    "enable_debug",
    "enable_trace",
    "enable_info",
    "enable_warning",
    "enable_default",
    "disable_logging",
}


def _str_literal(value: str, quote: str = '"') -> str:
    """A Python string literal for value, in the file's quote style when that needs no escapes."""
    if value.isprintable() and "\\" not in value and quote not in value:
        return f"{quote}{value}{quote}"
    return repr(value)


SHIM_ADD_ARGS = {
    "subtensor": "add_subtensor_args",
    "Subtensor": "add_subtensor_args",
    "AsyncSubtensor": "add_subtensor_args",
    "async_subtensor": "add_subtensor_args",
    "wallet": "add_wallet_args",
    "Wallet": "add_wallet_args",
    "axon": "add_axon_args",
    "Axon": "add_axon_args",
    "logging": "add_logging_args",
    "PriorityThreadPoolExecutor": "add_priority_args",
}
SUBTENSOR_CTOR_KWARGS = {"config", "network", "fallback_endpoints", "archive_endpoints", "retry_forever"}
WALLET_CTOR_KWARGS = {"config", "name", "hotkey", "path"}
ASYNC_CTOR_KWARGS = {"network", "fallback_endpoints", "archive_endpoints", "retry_forever"}


@dataclass(frozen=True)
class Read:
    """A v10 Subtensor read with a one-to-one v11 read taking the same arguments."""

    target: str
    max_positional: int
    keywords: frozenset[str] = frozenset({"block"})


def _read(target: str, max_positional: int, *keywords: str) -> Read:
    return Read(target, max_positional, frozenset({"block", *keywords}))


#: From the guide's tables, checked against the v10.5.0 and v11 signatures
#: (positional order and keyword names are the same; v11 makes ``block`` keyword-only on most reads).
READS: dict[str, Read] = {
    "get_balance": _read("balances.get", 2, "address"),
    "get_uid_for_hotkey_on_subnet": _read("neurons.uid", 2, "hotkey_ss58", "netuid"),
    "get_netuids_for_hotkey": _read("neurons.netuids_for_hotkey", 1, "hotkey_ss58"),
    "get_hotkey_owner": _read("neurons.hotkey_owner", 1, "hotkey_ss58"),
    "get_owned_hotkeys": _read("neurons.owned_hotkeys", 1, "coldkey_ss58"),
    "commit_reveal_enabled": _read("subnets.commit_reveal_enabled", 2, "netuid"),
    "get_subnet_burn_cost": _read("subnets.subnet_registration_cost", 0),
    "recycle": _read("subnets.burn", 2, "netuid"),
    "immunity_period": _read("hyperparameters.immunity_period", 1, "netuid"),
    "min_allowed_weights": _read("hyperparameters.min_allowed_weights", 1, "netuid"),
    "weights_rate_limit": _read("hyperparameters.weights_rate_limit", 1, "netuid"),
    "difficulty": _read("hyperparameters.difficulty", 1, "netuid"),
    "blocks_since_last_update": _read("epochs.blocks_since_last_update", 2, "netuid", "uid"),
    "blocks_since_last_step": _read("epochs.blocks_since_last_step", 1, "netuid"),
    "blocks_until_next_epoch": _read("epochs.blocks_until_next_epoch", 1, "netuid"),
    "get_next_epoch_start_block": _read("epochs.next_epoch_start_block", 1, "netuid"),
    "tx_rate_limit": _read("chain.tx_rate_limit", 0),
    "get_existential_deposit": Read("balances.existential_deposit", 0, frozenset()),
}

#: v10 module paths whose names now come from the top-level package.
TOP_LEVEL_MODULES = {
    "bittensor.core.subtensor": {"Subtensor"},
    "bittensor.utils.balance": {"Balance", "tao", "rao"},
    "bittensor.core.metagraph": {"Metagraph"},
}
#: What bittensor_wallet's names became.
WALLET_NAMES = {"Wallet": "bittensor.wallet", "Keypair": "bittensor.sp_core", "Keyfile": "bittensor.keyfiles"}
#: bittensor_wallet submodules and the one name each of them defines.
WALLET_SUBMODULES = {
    "bittensor_wallet.wallet": "Wallet",
    "bittensor_wallet.keypair": "Keypair",
    "bittensor_wallet.keyfile": "Keyfile",
}

SET_WEIGHTS_POSITIONAL = (
    "wallet",
    "netuid",
    "uids",
    "weights",
    "mechid",
    "block_time",
    "commit_reveal_version",
    "max_attempts",
    "version_key",
)
SET_WEIGHTS_INTENT = ("netuid", "uids", "weights", "mechid", "version_key")
SET_WEIGHTS_EXECUTE = ("wait_for_inclusion", "wait_for_finalization", "period")
SET_WEIGHTS_V10_DEFAULTS = {"wait_for_inclusion": "True", "wait_for_finalization": "True"}

#: Parents in which a bare comparison needs no parentheses.
LOOSE_PARENTS = (
    ast.Assign,
    ast.AnnAssign,
    ast.AugAssign,
    ast.Return,
    ast.If,
    ast.While,
    ast.IfExp,
    ast.BoolOp,
    ast.keyword,
    ast.List,
    ast.Tuple,
    ast.Set,
    ast.Dict,
    ast.Assert,
    ast.Expr,
    ast.NamedExpr,
    ast.Lambda,
)

STDLIB = frozenset(getattr(sys, "stdlib_module_names", ())) or frozenset(
    {"argparse", "asyncio", "copy", "json", "logging", "os", "re", "sys", "time", "typing"}
)


@dataclass
class PyResult:
    """Fixes and notes for one Python file, before the import lines are added."""

    path: str
    text: str
    index: SourceIndex
    tree: ast.Module
    findings: list[Finding]
    edits: EditSet = field(default_factory=EditSet)
    manual: list[Manual] = field(default_factory=list)
    needs_logging: bool = False
    needs_shim: bool = False
    bt_alias: str | None = None


def _const_none(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _const_true(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _const_false(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


class PythonFixer:
    def __init__(self, catalog: Catalog, path: str, text: str, area: str = "code", shim: bool = True):
        self.cat = catalog
        self.path = path
        self.text = text
        self.area = area
        self.allow_shim = shim
        self.scanner = PythonScanner(catalog, path, text, area)
        self.findings = self.scanner.scan()
        self.tree = ast.parse(text)
        self.ix = SourceIndex(text)
        self.parents: dict[int, ast.AST] = {}
        for parent in ast.walk(self.tree):
            for child in ast.iter_child_nodes(parent):
                self.parents[id(child)] = parent
        self.result = PyResult(path, text, self.ix, self.tree, self.findings)
        self.aliases = self.scanner.bt_aliases
        self.result.bt_alias = "bt" if "bt" in self.aliases else (sorted(self.aliases)[0] if self.aliases else None)
        self.comments = self._comment_offsets()
        self.logging_blocked = self._logging_name_taken()

    # ----------------------------------------------------------------- helpers

    def _comment_offsets(self) -> list[int]:
        out = []
        try:
            for tok in tokenize.generate_tokens(io.StringIO(self.text).readline):
                if tok.type == tokenize.COMMENT:
                    out.append(self.ix.line_start(tok.start[0]) + tok.start[1])
        except (tokenize.TokenError, IndentationError, SyntaxError):  # pragma: no cover - ast.parse passed
            pass
        return out

    def _has_comment(self, node: ast.AST) -> bool:
        s, e = self.ix.start(node), self.ix.end(node)
        return any(s <= c < e for c in self.comments)

    def _logging_name_taken(self) -> bool:
        """True if the module binds the name ``logging`` to anything but the standard module."""
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                bound = [a.asname for a in node.names if a.asname and a.name.split(".")[0] != "logging"]
            elif isinstance(node, ast.ImportFrom):
                bound = [a.asname or a.name for a in node.names]
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bound = [node.name]
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                bound = [node.id]
            elif isinstance(node, ast.arg):
                bound = [node.arg]
            else:
                continue
            if "logging" in bound:
                return True
        return False

    def _bt(self, node: ast.AST) -> bool:
        return isinstance(node, ast.Name) and node.id in self.aliases

    def _is_bt_logging(self, node: ast.AST) -> bool:
        return isinstance(node, ast.Attribute) and node.attr == "logging" and self._bt(node.value)

    def _fix(self, rule: str, node: ast.AST, title: str, edits: list[Edit | None], needs: tuple[str, ...] = ()) -> bool:
        if not edits or any(e is None for e in edits):
            return False
        if self._in_fstring(node) and not self._span_ok(node):
            return False  # f-string positions were unreliable before 3.12: rewrite only where they check out
        before = self.ix.segment(node) if hasattr(node, "lineno") else ""
        fix = Fix(
            rule=rule,
            line=getattr(node, "lineno", 0),
            title=title,
            edits=[e for e in edits if e is not None],
            before=before,
            needs=frozenset(needs),
        )
        if not self.result.edits.add(fix):
            self._manual(rule, node, before[:60], "overlaps another rewrite on the same code")
            return False
        if "logging" in needs:
            self.result.needs_logging = True
        if "shim" in needs:
            self.result.needs_shim = True
        return True

    def _in_fstring(self, node: ast.AST) -> bool:
        p = self.parents.get(id(node))
        while p is not None:
            if isinstance(p, ast.JoinedStr):
                return True
            p = self.parents.get(id(p))
        return False

    def _manual(self, rule: str, node: ast.AST, symbol: str, reason: str) -> None:
        self.result.manual.append(Manual(rule, getattr(node, "lineno", 0), symbol, reason))

    def _needs_parens(self, node: ast.AST) -> bool:
        """True unless the parent binds more loosely than a comparison (so ``x is None`` can stand bare)."""
        parent = self.parents.get(id(node))
        if isinstance(parent, ast.Call):
            return node is parent.func
        return not isinstance(parent, LOOSE_PARENTS)

    def _span_ok(self, node: ast.AST) -> bool:
        """The text at the node's position parses back to the same node (guards every replaced span)."""
        if not isinstance(node, ast.expr):
            return True
        try:
            parsed = ast.parse(self.ix.segment(node), mode="eval").body
        except SyntaxError:
            return False
        return ast.dump(parsed) == ast.dump(node)

    def _replace(self, node: ast.AST, text: str) -> Edit | None:
        if not self._span_ok(node):
            return None
        return Edit(self.ix.start(node), self.ix.end(node), text)

    def _replace_attr(self, node: ast.Attribute, text: str) -> Edit | None:
        span = self.ix.attr_name_span(node)
        return Edit(span[0], span[1], text) if span else None

    def _ordered_args(self, call: ast.Call) -> list[ast.AST]:
        items: list[ast.AST] = [*call.args, *call.keywords]
        return sorted(items, key=lambda n: (n.lineno, n.col_offset))

    def _remove_keyword(self, call: ast.Call, kw: ast.keyword) -> Edit | None:
        """Delete one keyword argument with its separating comma; None if a comment is in the way."""
        items = self._ordered_args(call)
        i = next(k for k, n in enumerate(items) if n is kw)
        if i > 0:
            prev_end = self.ix.end(items[i - 1])
            comma = separator_comma(self.text, prev_end, self.ix.start(kw))
            stretch = self.text[prev_end : self.ix.end(kw)]
            if comma is None or "#" in stretch:
                return None
            return Edit(comma, self.ix.end(kw), "")
        if len(items) > 1:
            nxt = self.ix.start(items[1])
            stretch = self.text[self.ix.start(kw) : nxt]
            if "#" in stretch:
                return None
            return Edit(self.ix.start(kw), nxt, "")
        return Edit(self.ix.start(kw), self.ix.end(kw), "")

    # ------------------------------------------------------------------- run

    def run(self) -> PyResult:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                self._call(node)
            elif isinstance(node, ast.Attribute):
                self._attribute(node)
            elif isinstance(node, ast.ImportFrom):
                self._import_from(node)
        return self.result

    # ----------------------------------------------------------------- calls

    def _call(self, node: ast.Call) -> None:
        func = node.func
        if not isinstance(func, ast.Attribute):
            return
        # bt.logging(...)
        if self._is_bt_logging(func):
            self._shim_call(node, "TL011", "setup_logging", "bt.logging(...) configures logging through bt_compat")
            return
        # bt.logging.<method>(...)
        if self._is_bt_logging(func.value):
            self._logging_call(node, func)
            return
        # bt.<class>.add_args(parser)
        if func.attr == "add_args" and isinstance(func.value, ast.Attribute) and self._bt(func.value.value):
            target = SHIM_ADD_ARGS.get(func.value.attr)
            if target:
                self._shim_call(node, "TL012", target, f"bt.{func.value.attr}.add_args -> bt_compat.{target}")
            return
        if self._bt(func.value):
            self._bt_call(node, func)
            return
        kind = self.scanner.kind_of(func.value)
        if kind == "subtensor":
            self._subtensor_call(node, func)
        elif func.attr == "from_float" and self.scanner._is_balance(func.value):
            if len(node.args) == 1 and not node.keywords and not isinstance(node.args[0], ast.Starred):
                e = self._replace_attr(func, "from_tao")
                if e:
                    self._fix("TL043", node, "Balance.from_float -> Balance.from_tao", [e])

    def _shim_call(self, node: ast.Call, rule: str, target: str, title: str) -> None:
        if not self.allow_shim:
            self._manual(rule, node, self.ix.segment(node.func), "left as is (--no-shim)")
            return
        self._fix(rule, node, title, [self._replace(node.func, f"bt_compat.{target}")], needs=("shim",))

    def _transition_call(self, node: ast.Call, func: ast.Attribute, symbol: str, target: str) -> None:
        """v10's enable_*/disable_logging were state-machine events: any argument was ignored."""
        if not node.args and not node.keywords:
            self._shim_call(node, "TL011", target, f"{symbol} -> bt_compat.{target}")
            return
        only_true = (
            len(node.args) == 1
            and not node.keywords
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value is True
        )
        tail = self.ix.text[self.ix.end(func) : self.ix.end(node)]
        if not only_true or not comment_free(tail):
            what = "switched logging off" if func.attr == "disable_logging" else f"switched {func.attr[7:]} on"
            self._manual(
                "TL011",
                node,
                symbol,
                f"v10 ignored this argument and always {what}; bt_compat.{target} would honour it: "
                "write the call you mean",
            )
            return
        if not self.allow_shim:
            self._manual("TL011", node, symbol, "left as is (--no-shim)")
            return
        edits = [self._replace(func, f"bt_compat.{target}"), Edit(self.ix.end(func), self.ix.end(node), "()")]
        self._fix(
            "TL011", node, f"{symbol}(True) -> bt_compat.{target}() (v10 ignored the argument)", edits, needs=("shim",)
        )

    def _logging_call(self, node: ast.Call, func: ast.Attribute) -> None:
        method = func.attr
        symbol = f"bt.logging.{method}"
        if method in LOGGING_TRANSITIONS:
            self._transition_call(node, func, symbol, SHIM_LOGGING[method])
            return
        if method in SHIM_LOGGING:
            self._shim_call(node, "TL011", SHIM_LOGGING[method], f"{symbol} -> bt_compat.{SHIM_LOGGING[method]}")
            return
        new = LOG_METHODS.get(method)
        if new is None:
            self._manual("TL011", node, symbol, "no standard-logging equivalent; configure the logger yourself")
            return
        if self.logging_blocked:
            self._manual("TL011", node, symbol, "this module binds the name 'logging' to something else")
            return
        kws = {k.arg for k in node.keywords}
        if None in kws or any(isinstance(a, ast.Starred) for a in node.args):
            self._manual("TL011", node, symbol, "*args/**kwargs: check what the call passes")
            return
        if {"prefix", "suffix"} & kws:
            self._manual("TL011", node, symbol, "prefix=/suffix= have no stdlib equivalent; fold them into the message")
            return
        extra = kws - LOG_KWARGS - {"msg"}
        if extra:
            self._manual("TL011", node, symbol, f"keyword {sorted(extra)[0]}= has no stdlib equivalent")
            return
        positional = len(node.args)
        if positional > 1:
            self._prefixed_log(node, func, symbol, new)
            return
        if positional == 0 and "msg" not in kws:
            self._manual("TL011", node, symbol, "no message: stdlib logging needs one")
            return
        if new == method:
            edit = self._replace(func.value, "logging")
            title = f"{symbol} -> logging.{new}"
        else:
            edit = self._replace(func, f"logging.{new}")
            title = f"{symbol} -> logging.{new} (stdlib has no {method.upper()} level)"
        self._fix("TL011", node, title, [edit], needs=("logging",))

    def _prefixed_log(self, node: ast.Call, func: ast.Attribute, symbol: str, new: str) -> None:
        """bt.logging.info(msg, prefix[, suffix]): v10 logged "prefix - msg - suffix" (each part stripped, empty
        parts left out). Written as one %-format with the dynamic parts as arguments."""
        args = node.args
        why = (
            "a second positional argument was a prefix in v10 (logged as 'prefix - msg'); stdlib logging "
            "would treat it as a %-format argument. Write e.g. logging.info('weights: %s', weights)"
        )
        if len(args) > 3:
            self._manual("TL011", node, symbol, why)
            return
        seps = [self.ix.text[self.ix.end(a) : self.ix.start(b)] for a, b in zip(args, args[1:])]
        if not all(comment_free(s) for s in seps) or not all(self._span_ok(a) for a in args):
            self._manual("TL011", node, symbol, why)
            return
        ordered = [args[1], args[0], *args[2:]]  # prefix, msg, suffix
        parts: list[str | None] = []  # literal text, or None for a %s placeholder
        dynamic: list[ast.expr] = []
        for arg in ordered:
            if isinstance(arg, ast.Constant) and (arg.value is None or isinstance(arg.value, str)):
                text = (arg.value or "").strip()
                if text:
                    parts.append(text)
            elif isinstance(arg, ast.Constant) and not isinstance(arg.value, bytes):
                parts.append(str(arg.value).strip())
            else:
                parts.append(None)
                dynamic.append(arg)
        if not any(p is not None for p in parts):
            self._manual("TL011", node, symbol, why)  # nothing static: keep the caller's own wording
            return
        literal = [p for p in (args[0], args[1], *args[2:]) if isinstance(p, ast.Constant)]
        quote = "'" if literal and self.ix.segment(literal[0]).lstrip("rRbBuU")[:1] == "'" else '"'
        fmt = " - ".join(("%s" if p is None else p.replace("%", "%%") if dynamic else p) for p in parts)
        sep = seps[0] if "\n" in seps[0] else ", "
        text = sep.join([_str_literal(fmt, quote), *(self.ix.segment(a) for a in dynamic)])
        edits = [
            self._replace(func.value, "logging") if new == func.attr else self._replace(func, f"logging.{new}"),
            Edit(self.ix.start(args[0]), self.ix.end(args[-1]), text),
        ]
        shown = " - ".join("%s" if p is None else p for p in parts)
        shown = shown if shown.isprintable() else repr(shown)[1:-1]
        self._fix(
            "TL011",
            node,
            f"{symbol}(msg, prefix) -> logging.{new}('{shown}', ...): the text v10 logged",
            edits,
            needs=("logging",),
        )

    def _bt_call(self, node: ast.Call, func: ast.Attribute) -> None:
        """bt.<name>(...): config, constructors, async clients."""
        name = func.attr
        kws = {k.arg for k in node.keywords}
        if name in ("config", "Config"):
            if None in kws or kws - {"parser", "args", "strict", "default"} or len(node.args) > 1:
                return
            self._shim_call(node, "TL012", "config", f"bt.{name}(parser) -> bt_compat.config(parser)")
            return
        if name in ("subtensor", "Subtensor") and "config" in kws:
            if node.args or None in kws or kws - SUBTENSOR_CTOR_KWARGS:
                self._manual("TL031", node, f"bt.{name}(config=...)", "other constructor arguments: pass them yourself")
                return
            self._shim_call(node, "TL031", "subtensor", f"bt.{name}(config=...) -> bt_compat.subtensor(config=...)")
            return
        if name in ("wallet", "Wallet") and "config" in kws:
            if node.args or None in kws or kws - WALLET_CTOR_KWARGS:
                self._manual("TL031", node, f"bt.{name}(config=...)", "other constructor arguments: pass them yourself")
                return
            self._shim_call(node, "TL031", "wallet", f"bt.{name}(config=...) -> bt_compat.wallet(config=...)")
            return
        if name in ("AsyncSubtensor", "async_subtensor", "get_async_subtensor"):
            parent = self.parents.get(id(node))
            in_async_with = isinstance(parent, ast.withitem) and isinstance(self.parents.get(id(parent)), ast.AsyncWith)
            awaited = isinstance(parent, ast.Await)
            ok_place = (name == "get_async_subtensor" and awaited) or (name != "get_async_subtensor" and in_async_with)
            if not ok_place:
                self._manual("TL013", node, f"bt.{name}", "only `async with` / `await` uses are rewritten")
                return
            if None in kws or kws - ASYNC_CTOR_KWARGS or len(node.args) > 1:
                self._manual("TL013", node, f"bt.{name}", "arguments v11 does not take")
                return
            e = self._replace_attr(func, "Subtensor")
            if e:
                self._fix("TL013", node, f"bt.{name} -> bt.Subtensor", [e])

    # ------------------------------------------------------------- subtensor

    def _subtensor_call(self, node: ast.Call, func: ast.Attribute) -> None:
        name = func.attr
        if name in self.cat.v11_subtensor and name not in ("weights", "neurons"):
            return
        if name == "get_current_block":
            self._get_current_block(node, func)
        elif name in ("is_hotkey_registered", "is_hotkey_registered_on_subnet", "is_hotkey_registered_any"):
            self._is_registered(node, func)
        elif name == "metagraph":
            self._metagraph_read(node, func)
        elif name == "get_balances":
            self._get_balances(node, func)
        elif name == "set_weights":
            self._set_weights(node, func)
        elif name in READS:
            self._simple_read(node, func, READS[name])

    def _plain_args(self, node: ast.Call) -> bool:
        return not any(isinstance(a, ast.Starred) for a in node.args) and all(k.arg for k in node.keywords)

    def _simple_read(self, node: ast.Call, func: ast.Attribute, read: Read) -> None:
        rule = f"TLS.{func.attr}"
        kws = {k.arg for k in node.keywords}
        if not self._plain_args(node) or len(node.args) > read.max_positional or kws - read.keywords:
            self._manual(rule, node, func.attr, f"arguments differ from {read.target}(...): rewrite by hand")
            return
        e = self._replace_attr(func, read.target)
        if e:
            self._fix(rule, node, f"subtensor.{func.attr} -> {read.target}", [e])

    def _get_current_block(self, node: ast.Call, func: ast.Attribute) -> None:
        if node.args or node.keywords:
            return
        span = self.ix.attr_name_span(func)
        if not span:
            return
        if isinstance(self.parents.get(id(node)), ast.Await):
            e = Edit(span[0], span[1], "block")
            title = "await subtensor.get_current_block() -> await client.block()"
        else:
            e = Edit(span[0], self.ix.end(node), "block")
            title = "subtensor.get_current_block() -> sub.block"
        self._fix("TLS.get_current_block", node, title, [e])

    def _is_registered(self, node: ast.Call, func: ast.Attribute) -> None:
        name = func.attr
        rule = f"TLS.{name}"
        if not self._plain_args(node) or len(node.args) > 2:
            self._manual(rule, node, name, "unusual arguments: rewrite by hand")
            return
        kws = {k.arg: k for k in node.keywords}
        if set(kws) - {"hotkey_ss58", "netuid", "block"}:
            self._manual(rule, node, name, "unusual arguments: rewrite by hand")
            return
        if name == "is_hotkey_registered_any":
            if len(node.args) > 1 or "netuid" in kws:
                return
            has_netuid = False
        else:
            has_netuid = len(node.args) == 2 or ("netuid" in kws and not _const_none(kws["netuid"].value))
            if name == "is_hotkey_registered_on_subnet" and not has_netuid:
                return
        span = self.ix.attr_name_span(func)
        if not span:
            return
        parent = self.parents.get(id(node))
        expr: ast.AST = parent if isinstance(parent, ast.Await) else node
        outer = self.parents.get(id(expr))
        edits = []
        if has_netuid:
            edits.append(Edit(span[0], span[1], "neurons.uid"))
            negated = isinstance(outer, ast.UnaryOp) and isinstance(outer.op, ast.Not)
            anchor = outer if negated else expr
            assert anchor is not None
            test = " is None" if negated else " is not None"
            parens = self._needs_parens(anchor)
            if negated:
                if self.text[self.ix.start(outer) : self.ix.start(expr)].strip() != "not":
                    return
                edits.append(Edit(self.ix.start(outer), self.ix.start(expr), "(" if parens else ""))
            elif parens:
                edits.append(Edit(self.ix.start(expr), self.ix.start(expr), "("))
            edits.append(Edit(self.ix.end(expr), self.ix.end(expr), test + (")" if parens else "")))
            title = f"{'not ' if negated else ''}subtensor.{name}(...) -> neurons.uid(...){test}"
        else:
            edits.append(Edit(span[0], span[1], "neurons.netuids_for_hotkey"))
            if "netuid" in kws:
                e = self._remove_keyword(node, kws["netuid"])
                if e is None:
                    return
                edits.append(e)
            edits.append(Edit(self.ix.start(expr), self.ix.start(expr), "bool("))
            edits.append(Edit(self.ix.end(expr), self.ix.end(expr), ")"))
            title = f"subtensor.{name}(hotkey) -> bool(neurons.netuids_for_hotkey(hotkey))"
            anchor = expr
        self._fix(rule, anchor, title, edits)

    def _metagraph_read(self, node: ast.Call, func: ast.Attribute) -> None:
        rule = "TLS.metagraph"
        if not self._plain_args(node) or len(node.args) > 1:
            self._manual(rule, node, "metagraph", "positional mechid/lite/block: rewrite by hand")
            return
        kws = {k.arg: k for k in node.keywords}
        if set(kws) - {"netuid", "block", "lite", "mechid"}:
            self._manual(rule, node, "metagraph", "unusual arguments: rewrite by hand")
            return
        if "mechid" in kws and not (isinstance(kws["mechid"].value, ast.Constant) and kws["mechid"].value.value == 0):
            self._manual(rule, node, "metagraph", "v11 metagraphs have no mechid argument")
            return
        if not node.args and "netuid" not in kws:
            return
        edits = []
        span = self._replace_attr(func, "subnets.metagraph")
        if span is None:
            return
        edits.append(span)
        for name in ("lite", "mechid"):
            if name in kws:
                e = self._remove_keyword(node, kws[name])
                if e is None:
                    return
                edits.append(e)
        self._fix(rule, node, "subtensor.metagraph(netuid) -> subnets.metagraph(netuid)", edits)

    def _get_balances(self, node: ast.Call, func: ast.Attribute) -> None:
        kws = {k.arg for k in node.keywords}
        if not node.args or None in kws or kws - {"block"}:
            return
        e = self._replace_attr(func, "balances.get_many")
        if e is None:
            return
        first, last = node.args[0], node.args[-1]
        edits = [
            e,
            Edit(self.ix.start(first), self.ix.start(first), "["),
            Edit(self.ix.end(last), self.ix.end(last), "]"),
        ]
        self._fix("TLS.get_balances", node, "subtensor.get_balances(*a) -> balances.get_many([...])", edits)

    def _set_weights(self, node: ast.Call, func: ast.Attribute) -> None:
        rule = "TLS.set_weights"
        alias = self.result.bt_alias
        if alias is None:
            self._manual(rule, node, "set_weights", "no `import bittensor as ...` in this file to name bt.SetWeights")
            return
        if not self._plain_args(node) or len(node.args) > len(SET_WEIGHTS_POSITIONAL):
            self._manual(rule, node, "set_weights", "*args/**kwargs: rewrite by hand")
            return
        values: dict[str, ast.AST] = {}
        for i, a in enumerate(node.args):
            values[SET_WEIGHTS_POSITIONAL[i]] = a
        for k in node.keywords:
            if k.arg in values:
                return  # duplicate: the code would not run anyway
            values[k.arg] = k.value  # type: ignore[index]
        known = {"wallet", *SET_WEIGHTS_INTENT, *SET_WEIGHTS_EXECUTE, "raise_error"}
        other = set(values) - known
        if other:
            self._manual(
                rule, node, "set_weights", f"{', '.join(sorted(other))}: no SetWeights equivalent; rewrite by hand"
            )
            return
        if not {"wallet", "netuid", "uids", "weights"} <= set(values):
            self._manual(rule, node, "set_weights", "missing wallet/netuid/uids/weights")
            return
        if "version_key" not in values:
            self._manual(
                rule,
                node,
                "set_weights",
                "no version_key: v10 sent the SDK version number, bt.SetWeights sends 0. "
                "Pass your subnet's key, then rewrite",
            )
            return
        raise_error = values.pop("raise_error", None)
        if raise_error is not None and not (_const_true(raise_error) or _const_false(raise_error)):
            self._manual(rule, node, "set_weights", "raise_error= is not a literal: add result.raise_for_failure()")
            return
        if self._has_comment(node):
            self._manual(rule, node, "set_weights", "comments inside the call: rewrite by hand")
            return
        parent = self.parents.get(id(node))
        holder = self.parents.get(id(parent)) if isinstance(parent, ast.Await) else parent
        if isinstance(holder, ast.Assign) and any(isinstance(t, (ast.Tuple, ast.List)) for t in holder.targets):
            self._manual(rule, node, "set_weights", "the result is unpacked as a tuple; v11 returns ExtrinsicResult")
            return
        seg = self.ix.segment
        intent = ", ".join(f"{k}={seg(values[k])}" for k in SET_WEIGHTS_INTENT if k in values)
        call_items = [f"{alias}.SetWeights({intent})", seg(values["wallet"])]
        for k in SET_WEIGHTS_EXECUTE:
            if k in values:
                call_items.append(f"{k}={seg(values[k])}")
            elif k in SET_WEIGHTS_V10_DEFAULTS:  # spell out v10's defaults so waiting does not change
                call_items.append(f"{k}={SET_WEIGHTS_V10_DEFAULTS[k]}")
        if node.lineno != node.end_lineno and (node.args or node.keywords):
            first = self._ordered_args(node)[0]
            indent = " " * (len(self.ix.line(first.lineno)) - len(self.ix.line(first.lineno).lstrip()))
            close_line = self.ix.line(node.end_lineno)
            close_indent = " " * (len(close_line) - len(close_line.lstrip()))
            nl = self.ix.newline
            body = "".join(f"{nl}{indent}{item}," for item in call_items)
            text = f"execute({body}{nl}{close_indent})"
        else:
            text = f"execute({', '.join(call_items)})"
        if _const_true(raise_error):
            text += ".raise_for_failure()"
        span = self.ix.attr_name_span(func)
        if span is None:
            return
        title = "subtensor.set_weights(...) -> client.execute(bt.SetWeights(...), wallet)"
        self._fix(rule, node, title, [Edit(span[0], self.ix.end(node), text)])

    # -------------------------------------------------------------- attributes

    def _attribute(self, node: ast.Attribute) -> None:
        parent = self.parents.get(id(node))
        is_call = isinstance(parent, ast.Call) and parent.func is node
        if not isinstance(node.ctx, ast.Load):
            return
        # bt.Config in annotations and isinstance checks
        if self._bt(node.value) and node.attr == "Config" and not is_call:
            self._shim_attr(node, "TL012", "Config", "bt.Config -> bt_compat.Config")
            return
        if self._bt(node.value) and node.attr == "ExtrinsicResponse":
            e = self._replace_attr(node, "ExtrinsicResult")
            if e:
                self._fix("TL019", node, "bt.ExtrinsicResponse -> bt.ExtrinsicResult", [e])
            return
        if node.attr == "n" and self.scanner.kind_of(node.value) == "metagraph":
            self._metagraph_n(node, parent)

    def _shim_attr(self, node: ast.Attribute, rule: str, target: str, title: str) -> None:
        if not self.allow_shim:
            return
        self._fix(rule, node, title, [self._replace(node, f"bt_compat.{target}")], needs=("shim",))

    def _metagraph_n(self, node: ast.Attribute, parent: ast.AST | None) -> None:
        recv = self.ix.segment(node.value)
        if isinstance(parent, ast.Attribute):
            grand = self.parents.get(id(parent))
            if parent.attr == "item" and isinstance(grand, ast.Call) and grand.func is parent and not grand.args:
                self._fix(
                    "TLM.n", grand, "metagraph.n.item() -> len(metagraph)", [self._replace(grand, f"len({recv})")]
                )
            else:
                self._manual("TLM.n", node, f"{recv}.n.{parent.attr}", "v11 metagraph.n is len(mg), an int")
            return
        if isinstance(parent, ast.Subscript) and parent.value is node:
            self._manual("TLM.n", node, f"{recv}.n[...]", "v11 metagraph.n is len(mg), an int")
            return
        self._fix("TLM.n", node, "metagraph.n -> len(metagraph)", [self._replace(node, f"len({recv})")])

    # ----------------------------------------------------------------- imports

    def _import_from(self, node: ast.ImportFrom) -> None:
        if node.level or not node.module:
            return
        mod = node.module
        if any(a.name == "*" for a in node.names):
            return
        stmt = self.ix.segment(node)
        m = re.match(r"from\s+([\w.]+)", stmt)
        if not m:
            return
        start = self.ix.start(node) + m.start(1)
        mod_edit_span = (start, start + len(m.group(1)))
        if mod == "bittensor_wallet" or mod in WALLET_SUBMODULES:
            only = WALLET_SUBMODULES.get(mod)
            targets = {WALLET_NAMES.get(a.name) if only in (None, a.name) else None for a in node.names}
            if None in targets:
                self._manual("TL002", node, f"from {mod} import ...", "a name with no known v11 home")
                return
            if len(targets) == 1:
                (target,) = targets
                self._fix("TL002", node, f"{mod} -> {target}", [Edit(*mod_edit_span, target)])
                return
            if node.lineno != node.end_lineno or self.parents.get(id(node)) is not self.tree:
                self._manual("TL002", node, f"from {mod} import ...", "split the import by hand")
                return
            lines = []
            for a in node.names:
                alias = f" as {a.asname}" if a.asname else ""
                lines.append(f"from {WALLET_NAMES[a.name]} import {a.name}{alias}")
            title = f"{mod} -> {', '.join(sorted(t for t in targets if t))}"
            self._fix("TL002", node, title, [Edit(self.ix.start(node), self.ix.end(node), self.ix.newline.join(lines))])
            return
        allowed = TOP_LEVEL_MODULES.get(mod)
        if allowed and all(a.name in allowed for a in node.names):
            self._fix("TL001", node, f"from {mod} -> from bittensor", [Edit(*mod_edit_span, "bittensor")])


# ------------------------------------------------------------------ import lines


def _leading_imports(tree: ast.Module) -> list[ast.stmt]:
    body = list(tree.body)
    out = []
    for i, stmt in enumerate(body):
        if i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue  # docstring
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            out.append(stmt)
            continue
        if isinstance(stmt, ast.Try) and all(isinstance(s, (ast.Import, ast.ImportFrom)) for s in stmt.body):
            out.append(stmt)
            continue
        if isinstance(stmt, ast.If) and all(isinstance(s, (ast.Import, ast.ImportFrom)) for s in stmt.body):
            out.append(stmt)
            continue
        break
    return out


def _has_module_import(tree: ast.Module, name: str) -> bool:
    for stmt in tree.body:
        if isinstance(stmt, ast.Import) and any(a.name == name and not a.asname for a in stmt.names):
            return True
    return False


def _after_docstring_line(tree: ast.Module) -> int:
    """1-based line where new imports go when the module has none: after the docstring and __future__ imports."""
    line = 1
    for i, stmt in enumerate(tree.body):
        if i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            line = stmt.end_lineno + 1  # type: ignore[operator]
            continue
        if isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__":
            line = stmt.end_lineno + 1  # type: ignore[operator]
            continue
        break
    return line


def logging_import_edit(res: PyResult) -> Edit | None:
    tree, ix = res.tree, res.index
    if _has_module_import(tree, "logging"):
        return None
    nl = ix.newline
    block = [s for s in _leading_imports(tree) if not (isinstance(s, ast.ImportFrom) and s.module == "__future__")]
    plain_std = [
        s
        for s in block
        if isinstance(s, ast.Import)
        and len(s.names) == 1
        and s.names[0].name.split(".")[0] in STDLIB
        and s.col_offset == 0
    ]
    if plain_std:
        for s in plain_std:
            if s.names[0].name > "logging":
                return Edit(ix.line_start(s.lineno), ix.line_start(s.lineno), "import logging" + nl)
        last = plain_std[-1]
        pos = ix.line_end(last.end_lineno)  # type: ignore[arg-type]
        return Edit(pos, pos, "import logging" + nl)
    if block:
        first = block[0]
        mod = first.names[0].name if isinstance(first, ast.Import) else (getattr(first, "module", "") or "")
        gap = "" if mod.split(".")[0] in STDLIB else nl
        return Edit(ix.line_start(first.lineno), ix.line_start(first.lineno), "import logging" + nl + gap)
    line = _after_docstring_line(tree)
    if line > len(ix.starts):
        pos = len(ix.text)
        prefix = "" if ix.text.endswith(("\n", "\r")) or not ix.text else nl
        return Edit(pos, pos, prefix + "import logging" + nl)
    return Edit(ix.line_start(line), ix.line_start(line), "import logging" + nl)


def shim_import_edit(res: PyResult, statement: str) -> Edit | None:
    tree, ix = res.tree, res.index
    for stmt in tree.body:
        if isinstance(stmt, ast.ImportFrom) and any(
            a.name == "bt_compat" or a.asname == "bt_compat" for a in stmt.names
        ):
            return None
        if isinstance(stmt, ast.Import) and any((a.asname or a.name.split(".")[-1]) == "bt_compat" for a in stmt.names):
            return None
    block = _leading_imports(tree)
    nl = ix.newline
    if block:
        pos = ix.line_end(block[-1].end_lineno)  # type: ignore[arg-type]
        return Edit(pos, pos, statement + nl)
    line = _after_docstring_line(tree)
    if line > len(ix.starts):
        pos = len(ix.text)
        prefix = "" if ix.text.endswith(("\n", "\r")) or not ix.text else nl
        return Edit(pos, pos, prefix + statement + nl)
    return Edit(ix.line_start(line), ix.line_start(line), statement + nl)


def _line_count(ix: SourceIndex) -> int:
    return len(ix.starts) - (1 if ix.text.endswith(("\n", "\r")) else 0)


def unused_bt_import_edit(res: PyResult, path: str, edits: list[Edit]) -> Edit | None:
    """Remove ``import bittensor as bt`` once ``edits`` leave nothing that uses ``bt``.

    Kept when any other reference survives, when a string mentions ``bt.``
    (a lazy annotation or ``eval``), in ``__init__.py`` (others may import the
    name from it), or when the statement shares its line with other code.
    """
    if path.endswith("__init__.py"):
        return None
    tree, ix = res.tree, res.index
    spans = [(e.start, e.end) for e in edits]
    for stmt in tree.body:
        if not (isinstance(stmt, ast.Import) and len(stmt.names) == 1 and stmt.names[0].name == "bittensor"):
            continue
        alias = stmt.names[0].asname or "bittensor"
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == alias:
                s, e = ix.start(node), ix.end(node)
                if not any(a <= s and e <= b for a, b in spans):
                    return None
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and f"{alias}." in node.value:
                return None
            if isinstance(node, (ast.Global, ast.Nonlocal)) and alias in node.names:
                return None
        word = re.compile(rf"\b{re.escape(alias)}\.")
        if any(word.search(e.text) for e in edits):
            return None
        start, end = ix.line_start(stmt.lineno), ix.line_end(stmt.end_lineno)  # type: ignore[arg-type]
        if ix.text[start:end].strip() != ix.segment(stmt).strip():
            return None
        if any(e.start < end and start < e.end for e in edits):
            return None
        first, last = stmt.lineno, stmt.end_lineno or stmt.lineno
        if first > 1 and re.fullmatch(r"\s*#\s*bittensor\s*", ix.line(first - 1), re.I):
            prev = ix.line_start(first - 1)
            if not any(e.start < start and prev < e.end for e in edits):
                start, first = prev, first - 1
        # between two blank lines (its own import group): take one blank line along
        if first > 1 and not ix.line(first - 1).strip() and last < _line_count(ix) and not ix.line(last + 1).strip():
            following = ix.line_end(last + 1)
            if not any(end <= e.start < following for e in edits):
                end = following
        return Edit(start, end, "")
    return None
