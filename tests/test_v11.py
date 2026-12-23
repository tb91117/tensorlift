"""Check tensorlift's rewrites against the real bittensor 11 SDK.

Skipped unless bittensor 11 is installed (it has no Windows build); CI's ``v11-sdk`` job installs it.
Nothing here touches the network: bittensor 11 clients connect on first use, and these tests only
build them and look up attributes.
"""

import argparse
import importlib
import inspect
import shutil
import sys
from pathlib import Path

import pytest

bt = pytest.importorskip("bittensor")
if not str(getattr(bt, "__version__", "")).startswith("11."):
    pytest.skip(f"needs bittensor 11, found {getattr(bt, '__version__', '?')}", allow_module_level=True)

from tensorlift.apply import plan, write  # noqa: E402
from tensorlift.pyfix import READS, SET_WEIGHTS_EXECUTE, SET_WEIGHTS_INTENT, TOP_LEVEL_MODULES, WALLET_NAMES  # noqa: E402

GOLDEN = Path(__file__).parent / "fixtures" / "golden"

#: Client attributes the rewrites write besides the one-to-one reads.
EXTRA_TARGETS = (
    "neurons.uid",
    "neurons.netuids_for_hotkey",
    "subnets.metagraph",
    "balances.get_many",
    "execute",
)


@pytest.fixture
def client():
    return bt.Subtensor("finney")  # cold: no network I/O until the first read


def _resolve(obj, dotted: str):
    for part in dotted.split("."):
        obj = getattr(obj, part)
    return obj


@pytest.mark.parametrize("target", sorted({r.target for r in READS.values()} | set(EXTRA_TARGETS)))
def test_rewrite_targets_exist(client, target):
    assert callable(_resolve(client, target)), target


def test_block_is_a_property():
    # subtensor.get_current_block() becomes subtensor.block on the blocking client
    assert isinstance(inspect.getattr_static(type(bt.Subtensor("finney")), "block"), property)


def test_names_the_rewrites_import():
    for module, names in TOP_LEVEL_MODULES.items():
        for name in names:
            assert hasattr(bt, name), f"{module}.{name} -> bittensor.{name}"
    for name, module in WALLET_NAMES.items():
        assert hasattr(importlib.import_module(module), name), f"{module}.{name}"
    assert hasattr(bt, "ExtrinsicResult")
    assert bt.Balance.from_tao(1.5) + bt.tao(0.5) == bt.Balance.from_tao(2)


def test_set_weights_intent():
    intent = bt.SetWeights(netuid=1, uids=[0, 1], weights=[0.5, 0.5], mechid=0, version_key=1001)
    assert intent is not None
    params = inspect.signature(bt.SetWeights).parameters
    assert set(SET_WEIGHTS_INTENT) <= set(params), sorted(params)


def test_execute_takes_the_waiting_flags(client):
    executor = getattr(getattr(client, "_client", None), "_executor", None)
    if executor is None:
        pytest.skip("this SDK keeps its executor elsewhere")
    params = inspect.signature(type(executor).execute).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        pytest.skip("execute takes **kwargs: the names are checked further down")
    assert set(SET_WEIGHTS_EXECUTE) <= set(params), sorted(params)


def _import_tree(root: Path, monkeypatch) -> dict:
    """Import every module of a rewritten tree (no setup.py, no __main__ blocks run)."""
    monkeypatch.syspath_prepend(str(root))
    loaded = {}
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if rel.name == "setup.py":
            continue
        name = ".".join(rel.with_suffix("").parts)
        if name.endswith(".__init__"):
            name = name[: -len(".__init__")]
        loaded[name] = importlib.import_module(name)
    return loaded


@pytest.fixture
def clean_modules():
    before = set(sys.modules)
    yield
    for name in set(sys.modules) - before:
        if not name.startswith(("bittensor", "_pytest", "yaml")):
            sys.modules.pop(name, None)


@pytest.mark.parametrize("case", ["scripts_and_logging", "package_shim"])
def test_rewritten_golden_trees_import(case, tmp_path, monkeypatch, clean_modules):
    work = tmp_path / case
    shutil.copytree(GOLDEN / case / "before", work)
    write(plan(work))
    modules = _import_tree(work, monkeypatch)
    assert modules


def test_rewritten_code_runs_without_a_chain(tmp_path, monkeypatch, clean_modules):
    work = tmp_path / "package_shim"
    shutil.copytree(GOLDEN / "package_shim" / "before", work)
    write(plan(work))
    modules = _import_tree(work, monkeypatch)
    monkeypatch.setattr(
        sys, "argv", ["validator", "--netuid", "4", "--wallet.name", "w", "--subtensor.network", "test"]
    )
    config = modules["mysubnet.config"].get_config()
    assert config.netuid == 4
    assert modules["mysubnet.config"].describe(config) == "w/default on test"
    compat = modules["mysubnet.bt_compat"]
    wallet = compat.wallet(config)
    assert isinstance(wallet, bt.Wallet)
    client = compat.subtensor(config)
    assert isinstance(client, bt.Subtensor)
    assert client.network == "test"


def test_shim_with_the_real_sdk(tmp_path, monkeypatch, clean_modules):
    from tensorlift import shim

    (tmp_path / "bt_compat.py").write_text(shim.render(), encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    compat = importlib.import_module("bt_compat")
    parser = argparse.ArgumentParser()
    compat.add_args(parser)
    cfg = compat.config(
        parser, args=["--wallet.name", "ci", "--wallet.path", str(tmp_path), "--subtensor.network", "local"]
    )
    wallet = compat.wallet(cfg)
    assert isinstance(wallet, bt.Wallet) and wallet.name == "ci"
    assert compat.subtensor(cfg).network == "local"
