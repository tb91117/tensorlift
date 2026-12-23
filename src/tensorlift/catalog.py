"""The rule catalog: hand-written rules plus rules generated from the guide and the API snapshot.

Three data files ship with the package:

* ``data/rules.toml``: hand-written rules (imports, removed names, keyword
  arguments, silent behaviour changes, pins, environment variables, btcli).
* ``data/guide.json``: every table row of the official migration guide, built
  by ``scripts/parse_guide.py``.
* ``data/api.json``: the public API of bittensor v9, v10 and v11, built by
  ``scripts/snapshot_api.py`` from the SDK sources.

Subtensor-method and metagraph rules are generated from the last two, so each
finding can cite the guide row it came from. A v10 method that the guide does
not list but that no longer exists in v11 still gets a finding, from the API
diff.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field, replace
from functools import lru_cache
from importlib import resources

from .model import Rule

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised on Python 3.10 in CI
    import tomli as tomllib

#: Guide sections whose tables map ``Subtensor`` methods.
SDK_SECTIONS = {
    "Balances and stake",
    "Subnets and hyperparameters",
    "Neurons, registration, delegates",
    "Chain, blocks, and the rest",
    "Transactions",
}

#: Methods named only in the guide's prose ("Reading chain state" and "Connecting").
PROSE_RULES = {
    "query_subtensor": "client.query(bt.storage.SubtensorModule.Item, [params])",
    "query_module": "client.query(bt.storage.Pallet.Item, [params])",
    "query_map_subtensor": "client.query_map(bt.storage.SubtensorModule.Item, ...)",
    "query_constant": "client.constant(bt.constants.Pallet.NAME)",
    "query_runtime_api": "client.runtime(bt.runtime_api.Api.method, [params])",
    "state_call": "client.runtime(bt.runtime_api.Api.method, [params])",
    "chain_endpoint": "sub.endpoint",
    "metagraph": "client.subnets.metagraph(netuid) (blocking: sub.subnets.metagraph(netuid))",
    "get_metagraph_info": "client.subnets.metagraph(netuid)",
}

#: v10 metagraph members that map to a v11 per-neuron field or another read.
METAGRAPH_HINTS = {
    "S": "[n.total_stake for n in mg]",
    "stake": "[n.total_stake for n in mg]",
    "total_stake": "[n.total_stake for n in mg]",
    "AS": "[n.alpha_stake for n in mg]",
    "alpha_stake": "[n.alpha_stake for n in mg]",
    "TS": "[n.tao_stake for n in mg]",
    "tao_stake": "[n.tao_stake for n in mg]",
    "I": "[n.incentive for n in mg]",
    "incentive": "[n.incentive for n in mg]",
    "D": "[n.dividends for n in mg]",
    "dividends": "[n.dividends for n in mg]",
    "C": "[n.consensus for n in mg]",
    "consensus": "[n.consensus for n in mg]",
    "E": "[n.emission for n in mg]",
    "emission": "[n.emission for n in mg]",
    "ranks": "[n.rank for n in mg]",
    "trust": "[n.trust for n in mg]",
    "active": "[n.active for n in mg]",
    "last_update": "[n.last_update for n in mg]",
    "validator_permit": "[n.validator_permit for n in mg] (or mg.validators)",
    "block_at_registration": "[n.block_at_registration for n in mg]",
    "pruning_score": "[n.pruning_score for n in mg]",
    "uids": "[n.uid for n in mg]",
    "axons": '[n.axon for n in mg] ("ip:port" strings or None, not AxonInfo)',
    "addresses": "[n.axon for n in mg]",
    "identities": "[n.identity for n in mg]",
    "n": "len(mg)",
    "W": "await client.weights.weights(netuid=...) (0..1 floats, not u16)",
    "weights": "await client.weights.weights(netuid=...) (0..1 floats, not u16)",
    "B": "await client.weights.bonds(netuid=...) (0..1 floats, not u16)",
    "bonds": "await client.weights.bonds(netuid=...) (0..1 floats, not u16)",
    "sync": "refetch: client.subnets.metagraph(netuid, block=...)",
    "save": "gone: persist mg.raw yourself if needed",
    "load": "gone: persist mg.raw yourself if needed",
    "load_from_path": "gone: persist mg.raw yourself if needed",
    "Tv": "no per-neuron validator_trust in v11: read it through client.query(...) if needed",
    "validator_trust": "no per-neuron validator_trust in v11: read it through client.query(...) if needed",
}

#: Result-object attributes renamed in v11 (distinctive enough to match on any receiver).
RESULT_ATTRS = {
    "extrinsic_fee": ".fee",
    "extrinsic_receipt": ".block_hash, .extrinsic_id, .events, .explorer_url",
}


def _tuple(v) -> tuple:
    if v is None:
        return ()
    if isinstance(v, str):
        return (v,)
    return tuple(v)


def _guide_action(new: str) -> str:
    low = new.lower()
    if re.search(r"\bremoved\b|\bgone\b", low) and "no named read" not in low:
        return "redesign"
    if any(k in low for k in ("no named read", "not** u16", "unit change", "shape change", "never sum")):
        return "review"
    return "rewrite"


def _clean(cell: str) -> str:
    return cell.replace("**", "").strip()


@dataclass
class Catalog:
    rules: dict[str, Rule]
    subtensor: dict[str, Rule]
    metagraph: dict[str, Rule]
    result_attrs: dict[str, Rule]
    api: dict
    guide_rows: list[dict]
    guide_source: str
    v11_subtensor: frozenset[str] = field(default_factory=frozenset)
    v11_namespaces: frozenset[str] = field(default_factory=frozenset)
    v11_names: frozenset[str] = field(default_factory=frozenset)
    v10_exports: frozenset[str] = field(default_factory=frozenset)

    def by_kind(self, kind: str) -> list[Rule]:
        return [r for r in self.rules.values() if r.kind == kind]

    def get(self, rule_id: str) -> Rule | None:
        if rule_id in self.rules:
            return self.rules[rule_id]
        for table in (self.subtensor, self.metagraph, self.result_attrs):
            for r in table.values():
                if r.id == rule_id:
                    return r
        return None

    def all_rules(self) -> list[Rule]:
        seen: dict[str, Rule] = {}
        for table in (self.rules, self.subtensor, self.metagraph, self.result_attrs):
            for r in table.values():
                seen.setdefault(r.id, r)
        return list(seen.values())

    def coverage(self) -> dict:
        """How many guide table rows the catalog acts on."""
        covered = 0
        sdk_rows = [r for r in self.guide_rows if r["section"] in SDK_SECTIONS]
        for r in sdk_rows:
            if any(n.split(".")[-1] in self.subtensor for n in r["names"]):
                covered += 1
        return {
            "guide_rows": len(self.guide_rows),
            "sdk_method_rows": len(sdk_rows),
            "sdk_method_rows_covered": covered,
        }


def _read(name: str) -> str:
    return resources.files("tensorlift").joinpath("data", name).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def load() -> Catalog:
    raw = tomllib.loads(_read("rules.toml"))
    api = json.loads(_read("api.json"))
    guide = json.loads(_read("guide.json"))

    rules: dict[str, Rule] = {}
    for r in raw["rule"]:
        rule = Rule(
            id=r["id"],
            kind=r["kind"],
            title=r["title"],
            action=r["action"],
            v11=r.get("v11", ""),
            guide=r.get("guide", ""),
            note=r.get("note", ""),
            names=_tuple(r.get("names")),
            modules=_tuple(r.get("modules")),
            call_only=_tuple(r.get("call_only")),
            on=_tuple(r.get("on")),
            missing=r.get("missing", ""),
            receiver=r.get("receiver", ""),
            pattern=r.get("pattern", ""),
            packages=_tuple(r.get("packages")),
            when=r.get("when", ""),
            flags=_tuple(r.get("flags")),
        )
        if rule.id in rules:
            raise ValueError(f"duplicate rule id {rule.id}")
        rules[rule.id] = rule

    v10_sub = set(api["v10"]["subtensor"]) | set(api["v9"]["subtensor"])
    v11_sub = set(api["v11"]["subtensor"])
    namespaces = {
        "balances",
        "chain",
        "collateral",
        "delegation",
        "epochs",
        "gamma",
        "hyperparameters",
        "identity",
        "leasing",
        "lending",
        "limit_orders",
        "locks",
        "neurons",
        "prices",
        "staking",
        "subnets",
        "weights",
    } & v11_sub

    # Subtensor methods from the guide's tables.
    subtensor: dict[str, Rule] = {}
    for row in guide["rows"]:
        if row["section"] not in SDK_SECTIONS:
            continue
        for full in row["names"]:
            name = full.split(".")[-1]
            if name not in v10_sub:
                continue
            new = _clean(row["new"])
            old = _clean(row["old"])
            if name in subtensor:
                prev = subtensor[name]
                subtensor[name] = Rule(**{**prev.__dict__, "alternatives": prev.alternatives + ((old, new),)})
                continue
            subtensor[name] = Rule(
                id=f"TLS.{name}",
                kind="subtensor-method",
                title=f"Subtensor.{name} is gone in v11",
                action=_guide_action(row["new"]),
                v11=new,
                guide=row["anchor"],
                source="guide",
                old=old,
                guide_row=row["row"],
            )
    for name, new in PROSE_RULES.items():
        if name not in subtensor and name in v10_sub | {"metagraph"}:
            subtensor[name] = Rule(
                id=f"TLS.{name}",
                kind="subtensor-method",
                title=f"Subtensor.{name} is gone in v11",
                action="rewrite",
                v11=new,
                guide="reading-chain-state" if name.startswith(("query", "state")) else "connecting",
                source="guide",
            )
    # v10 methods the guide does not list but v11 no longer has.
    for name in sorted(api["v10"]["subtensor"]):
        if name in subtensor or name in v11_sub:
            continue
        subtensor[name] = Rule(
            id=f"TLS.{name}",
            kind="subtensor-method",
            title=f"Subtensor.{name} is gone in v11 (not in the guide's tables)",
            action="review",
            v11=(
                "find the named read with client.reads / `btcli query --help`, or use "
                "client.query(bt.storage...); for writes, `btcli tools` lists every intent"
            ),
            guide="reading-chain-state",
            source="api",
        )

    # Metagraph attributes: v10 members that the v11 Metagraph does not have.
    v11_mg = set(api["v11"]["metagraph"])
    metagraph: dict[str, Rule] = {}
    for name in sorted(api["v10"]["metagraph"]):
        if name in v11_mg or name.startswith("_"):
            continue
        hint = METAGRAPH_HINTS.get(name)
        action = "rewrite" if hint and not hint.startswith(("gone", "no per-neuron")) else "review"
        if name in ("save", "load", "load_from_path"):
            action = "redesign"
        metagraph[name] = Rule(
            id=f"TLM.{name}",
            kind="metagraph-attr",
            title=f"Metagraph.{name} is gone (v11 metagraphs hold per-neuron records, no arrays)",
            action=action,
            v11=hint or "per-neuron fields: iterate `for n in mg` (see MetagraphNeuron)",
            guide="the-metagraph",
            source="guide" if name in METAGRAPH_HINTS else "api",
        )

    result_attrs = {
        name: Rule(
            id=f"TLX.{name}",
            kind="result-attr",
            title=f"ExtrinsicResponse.{name} was renamed in ExtrinsicResult",
            action="rewrite",
            v11=new,
            guide="results-and-errors",
            source="guide",
        )
        for name, new in RESULT_ATTRS.items()
    }

    # Silent behaviour changes, keyed by rule id (hand-written or generated).
    traps: dict = raw.get("traps", {})
    for table in (rules, subtensor, metagraph, result_attrs):
        for key, rule in table.items():
            if rule.id in traps:
                table[key] = replace(rule, trap=traps[rule.id])
    unknown = set(traps) - {r.id for t in (rules, subtensor, metagraph, result_attrs) for r in t.values()}
    if unknown:
        raise ValueError(f"traps for unknown rules: {sorted(unknown)}")

    v11_names = set(api["v11"]["exports"]) | set(api["v11"]["intents"]) | set(api["v11"]["modules"])
    v11_names |= {"__version__", "subtensor", "wallet", "config"}

    return Catalog(
        rules=rules,
        subtensor=subtensor,
        metagraph=metagraph,
        result_attrs=result_attrs,
        api=api,
        guide_rows=guide["rows"],
        guide_source=guide["source"],
        v11_subtensor=frozenset(v11_sub),
        v11_namespaces=frozenset(namespaces),
        v11_names=frozenset(v11_names),
        v10_exports=frozenset(api["v10"]["exports"]),
    )
