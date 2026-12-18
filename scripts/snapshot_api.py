"""Rebuild src/tensorlift/data/api.json: the public API of bittensor v9, v10 and v11.

The scanner needs to know which names existed in the old SDK and which exist in
the new one. This script downloads the SDK sources at pinned revisions, reads
them with ``ast`` (nothing is imported or executed) and writes the member lists.

    python scripts/snapshot_api.py            # uses the pinned revisions below
    python scripts/snapshot_api.py --v11-ref <commit>

Maintainers only; the package itself never touches the network.
"""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "tensorlift" / "data" / "api.json"

V9_REF = "v9.12.2"
V10_REF = "v10.5.0"
V11_REF = "0ad057e705a06330bc28a4945ffd1c479af45f5e"  # RaoFoundation/subtensor main, 2026-12-18 (SDK 11.3.14)

OLD_REPO = "RaoFoundation/bittensor"
NEW_REPO = "RaoFoundation/subtensor"
NEW_PKG = "sdk/python/bittensor"


def fetch(repo: str, ref: str, path: str) -> str:
    url = f"https://raw.githubusercontent.com/{repo}/{ref}/{path}"
    with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 (fixed https host)
        return r.read().decode("utf-8")


def fetch_json(url: str):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
        return json.loads(r.read().decode("utf-8"))


def class_members(src: str, cls_name: str) -> dict[str, str]:
    """Public methods, properties and class-level fields of one class."""
    out: dict[str, str] = {}
    for node in ast.walk(ast.parse(src)):
        if not (isinstance(node, ast.ClassDef) and node.name == cls_name):
            continue
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.name.startswith("_"):
                is_prop = any(
                    (isinstance(d, ast.Name) and d.id in ("property", "cached_property"))
                    or (isinstance(d, ast.Attribute) and d.attr in ("setter", "cached_property"))
                    for d in item.decorator_list
                )
                out[item.name] = "property" if is_prop else "method"
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                if not item.target.id.startswith("_"):
                    out[item.target.id] = "field"
            elif isinstance(item, ast.Assign):
                for t in item.targets:
                    if isinstance(t, ast.Name) and not t.id.startswith("_"):
                        out[t.id] = "field"
        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                for sub in ast.walk(item):
                    targets = (
                        sub.targets
                        if isinstance(sub, ast.Assign)
                        else [sub.target]
                        if isinstance(sub, ast.AnnAssign)
                        else []
                    )
                    for t in targets:
                        if (
                            isinstance(t, ast.Attribute)
                            and isinstance(t.value, ast.Name)
                            and t.value.id == "self"
                            and not t.attr.startswith("_")
                        ):
                            out.setdefault(t.attr, "field")
    return out


def top_classes(src: str) -> dict[str, list[str]]:
    res: dict[str, list[str]] = {}
    for n in ast.parse(src).body:
        if isinstance(n, ast.ClassDef):
            bases = []
            for b in n.bases:
                if isinstance(b, ast.Name):
                    bases.append(b.id)
                elif isinstance(b, ast.Attribute):
                    bases.append(b.attr)
                elif isinstance(b, ast.Subscript) and isinstance(b.value, ast.Name):
                    bases.append(b.value.id)
            res[n.name] = bases
    return res


def dunder_all(src: str) -> list[str]:
    for n in ast.parse(src).body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in n.targets):
            return [e.value for e in n.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    return []


def functions(src: str) -> list[str]:
    return [n.name for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--v11-ref", default=V11_REF)
    args = ap.parse_args()

    v9_sub = fetch(OLD_REPO, V9_REF, "bittensor/core/subtensor.py")
    v10_sub = fetch(OLD_REPO, V10_REF, "bittensor/core/subtensor.py")
    v10_mg = fetch(OLD_REPO, V10_REF, "bittensor/core/metagraph.py")
    v10_bal = fetch(OLD_REPO, V10_REF, "bittensor/utils/balance.py")
    v10_err = fetch(OLD_REPO, V10_REF, "bittensor/core/errors.py")
    v10_wu = fetch(OLD_REPO, V10_REF, "bittensor/utils/weight_utils.py")
    v10_easy = fetch(OLD_REPO, V10_REF, "bittensor/utils/easy_imports.py")
    v10_resp = fetch(OLD_REPO, V10_REF, "bittensor/core/types.py")

    ref = args.v11_ref
    v11 = {
        name: fetch(NEW_REPO, ref, f"{NEW_PKG}/{name}")
        for name in (
            "__init__.py",
            "sync.py",
            "client.py",
            "metagraph.py",
            "balance.py",
            "result.py",
        )
    }
    # The monorepo's full tree is too big for one response; list only the package's own tree.
    parent = fetch_json(f"https://api.github.com/repos/{NEW_REPO}/contents/{NEW_PKG.rsplit('/', 1)[0]}?ref={ref}")
    pkg_sha = next(e["sha"] for e in parent if e["name"] == NEW_PKG.rsplit("/", 1)[1])
    tree = fetch_json(f"https://api.github.com/repos/{NEW_REPO}/git/trees/{pkg_sha}?recursive=1")
    pkg_paths = [t["path"] for t in tree["tree"]]
    top_modules = sorted(
        {p.split("/")[0].removesuffix(".py") for p in pkg_paths if not p.split("/")[0].startswith("_")} - {"py.typed"}
    )
    intent_files = [p for p in pkg_paths if p.startswith("intents/") and p.endswith(".py")]
    intents: dict[str, str] = {}
    for p in intent_files:
        for name in top_classes(fetch(NEW_REPO, ref, f"{NEW_PKG}/{p}")).items():
            if not name.startswith("_") and name[0].isupper():
                intents[name] = p

    mg_members: dict[str, str] = {}
    for cls in ("MetagraphMixin", "NonTorchMetagraph", "TorchMetagraph", "Metagraph", "AsyncMetagraph"):
        for k, v in class_members(v10_mg, cls).items():
            mg_members.setdefault(k, v)

    v11_sync = class_members(v11["sync.py"], "SyncClient")
    v11_client = class_members(v11["client.py"], "Client")

    data = {
        "sources": {
            "v9": f"{OLD_REPO}@{V9_REF}",
            "v10": f"{OLD_REPO}@{V10_REF}",
            "v11": f"{NEW_REPO}@{ref} ({NEW_PKG})",
        },
        "v9": {"subtensor": sorted(class_members(v9_sub, "Subtensor"))},
        "v10": {
            "subtensor": class_members(v10_sub, "Subtensor"),
            "metagraph": mg_members,
            "balance": sorted(class_members(v10_bal, "Balance")),
            "errors": sorted(n for n in top_classes(v10_err) if not n.startswith("_")),
            "weight_utils": functions(v10_wu),
            "exports": sorted(set(dunder_all(v10_easy)) | {"logging", "DEFAULTS", "DEFAULT_NETWORK", "__version__"}),
            "extrinsic_response": sorted(class_members(v10_resp, "ExtrinsicResponse")),
        },
        "v11": {
            "subtensor": sorted(set(v11_sync) | set(v11_client) | {"close", "endpoint", "network"}),
            "metagraph": sorted(class_members(v11["metagraph.py"], "Metagraph")),
            "metagraph_neuron": sorted(class_members(v11["metagraph.py"], "MetagraphNeuron")),
            "balance": sorted(
                class_members(v11["balance.py"], "Balance") | {"netuid": "field", "rao": "field", "symbol": "field"}
            ),
            "extrinsic_result": sorted(class_members(v11["result.py"], "ExtrinsicResult")),
            "exports": sorted(set(dunder_all(v11["__init__.py"])) - {"*"}),
            "intents": sorted(intents),
            "modules": top_modules,
        },
    }
    OUT.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"wrote {OUT.relative_to(ROOT)}: v10 Subtensor {len(data['v10']['subtensor'])} members, "
        f"v11 Subtensor {len(data['v11']['subtensor'])}, intents {len(intents)}"
    )


if __name__ == "__main__":
    main()
