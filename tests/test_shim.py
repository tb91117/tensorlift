"""Runtime tests for the generated bt_compat module, run against a stand-in ``bittensor`` package.

bittensor 11 has no Windows build, so these tests give the module a stub that records what it
builds, and run everywhere. tests/test_v11.py runs the same module against the real SDK (in CI).
"""

import argparse
import importlib.util
import logging
import os
import sys
import types

import pytest

from tensorlift import shim

ENV = (
    "BT_NETWORK",
    "BT_SUBTENSOR_NETWORK",
    "BT_SUBTENSOR_CHAIN_ENDPOINT",
    "BT_WALLET",
    "BT_WALLET_NAME",
    "BT_WALLET_HOTKEY",
    "BT_WALLET_PATH",
    "BT_LOGGING_DEBUG",
    "BT_LOGGING_TRACE",
    "BT_LOGGING_INFO",
    "BT_LOGGING_RECORD_LOG",
    "BT_AXON_PORT",
)


class FakeWallet:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class FakeSubtensor:
    def __init__(self, network, **kwargs):
        self.network = network
        self.kwargs = kwargs


@pytest.fixture
def compat(monkeypatch, tmp_path):
    fake = types.ModuleType("bittensor")
    fake.Wallet = FakeWallet
    fake.Subtensor = FakeSubtensor
    monkeypatch.setitem(sys.modules, "bittensor", fake)
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "bt_compat.py"
    path.write_text(shim.render(), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("bt_compat_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    yield module
    for h in root.handlers:
        if h not in handlers:
            h.close()
    root.handlers[:] = handlers
    root.setLevel(level)


def _parser(compat, *adders):
    p = argparse.ArgumentParser()
    p.add_argument("--netuid", type=int, default=1)
    for name in adders:
        getattr(compat, name)(p)
    return p


ALL = ("add_wallet_args", "add_subtensor_args", "add_logging_args", "add_axon_args")


def test_config_reads_the_v10_flags(compat):
    argv = ["--netuid", "3", "--wallet.name", "w1", "--wallet.hotkey", "h1", "--subtensor.network", "test"]
    argv += ["--logging.debug", "--axon.port", "9000"]
    cfg = compat.config(_parser(compat, *ALL), args=argv)
    assert cfg.netuid == 3
    assert (cfg.wallet.name, cfg.wallet.hotkey, cfg.subtensor.network) == ("w1", "h1", "test")
    assert cfg.logging.debug is True and cfg.logging.trace is False
    assert cfg.axon.port == 9000
    assert cfg.neuron is None  # a missing section reads as None, as in v10
    assert cfg.is_set("wallet.name") and not cfg.is_set("wallet.path")


def test_defaults_match_v10(compat):
    cfg = compat.config(_parser(compat, *ALL), args=[])
    assert (cfg.wallet.name, cfg.wallet.hotkey) == ("default", "default")
    assert cfg.wallet.path.endswith(os.path.join(".bittensor", "wallets"))
    assert cfg.subtensor.network == "finney" and cfg.subtensor.chain_endpoint is None
    assert cfg.axon.port == 8091 and cfg.axon.max_workers == 10
    assert cfg.logging.debug is False and cfg.logging.record_log is False


def test_unknown_flags_are_ignored_unless_strict(compat):
    cfg = compat.config(_parser(compat, "add_wallet_args"), args=["--not.a.flag", "x"])
    assert cfg.netuid == 1
    with pytest.raises(SystemExit):
        compat.config(_parser(compat, "add_wallet_args"), args=["--not.a.flag", "x"], strict=True)
    with pytest.raises(SystemExit):
        compat.config(_parser(compat, "add_wallet_args"), args=["--strict", "--not.a.flag", "x"])


def test_environment_defaults_v11_names_first(compat, monkeypatch):
    monkeypatch.setenv("BT_SUBTENSOR_NETWORK", "local")
    monkeypatch.setenv("BT_WALLET_NAME", "legacy")
    cfg = compat.config(_parser(compat, *ALL), args=[])
    assert (cfg.subtensor.network, cfg.wallet.name) == ("local", "legacy")
    monkeypatch.setenv("BT_NETWORK", "test")
    monkeypatch.setenv("BT_WALLET", "current")
    cfg = compat.config(_parser(compat, *ALL), args=[])
    assert (cfg.subtensor.network, cfg.wallet.name) == ("test", "current")


def test_add_args_twice_and_with_a_prefix(compat):
    p = _parser(compat, "add_wallet_args", "add_wallet_args")
    compat.add_wallet_args(p, prefix="target")
    cfg = compat.config(p, args=["--wallet.name", "a", "--target.wallet.name", "b"])
    assert cfg.wallet.name == "a" and cfg.target.wallet.name == "b"


def test_add_args_defines_every_flag(compat):
    p = argparse.ArgumentParser()
    compat.add_args(p)
    defined = {opt for action in p._actions for opt in action.option_strings}
    assert shim.flags() - {"--config", "--strict", "--no_version_checking"} <= defined


def test_config_without_a_parser_is_the_defaults(compat):
    cfg = compat.config()
    assert cfg.wallet.name == "default" and cfg.subtensor.network == "finney"


def test_config_file(compat, tmp_path):
    yaml = pytest.importorskip("yaml")
    path = tmp_path / "config.yml"
    path.write_text(yaml.safe_dump({"wallet": {"name": "from-file", "hotkey": "hk"}, "netuid": 7}), encoding="utf-8")
    cfg = compat.config(_parser(compat, "add_wallet_args"), args=["--config", str(path), "--wallet.hotkey", "cli"])
    assert (cfg.wallet.name, cfg.wallet.hotkey, cfg.netuid) == ("from-file", "cli", 7)


def test_wallet_from_config(compat, tmp_path):
    cfg = compat.config(_parser(compat, "add_wallet_args"), args=["--wallet.name", "w", "--wallet.path", "~/keys"])
    w = compat.wallet(cfg)
    assert isinstance(w, FakeWallet)
    assert w.kwargs == {"name": "w", "hotkey": "default", "path": os.path.expanduser("~/keys")}
    assert compat.wallet(cfg, name="other", hotkey="hk").kwargs["name"] == "other"
    assert compat.wallet().kwargs == {"name": "default", "hotkey": "default"}


def test_subtensor_from_config(compat):
    p = _parser(compat, "add_subtensor_args")
    assert compat.subtensor(compat.config(p, args=["--subtensor.network", "test"])).network == "test"
    endpoint = ["--subtensor.network", "test", "--subtensor.chain_endpoint", "ws://127.0.0.1:9944"]
    assert compat.subtensor(compat.config(p, args=endpoint)).network == "ws://127.0.0.1:9944"
    assert compat.subtensor(compat.config(p, args=[]), network="local").network == "local"
    assert compat.subtensor().network == "finney"
    assert compat.subtensor(compat.Config({"subtensor": {"network": "archive"}})).network == "archive"


def test_setup_logging_levels(compat):
    root = logging.getLogger()
    root.setLevel(logging.WARNING)
    p = _parser(compat, "add_logging_args")
    compat.setup_logging(compat.config(p, args=[]))
    assert root.level == logging.WARNING  # nothing set: the level stays
    compat.setup_logging(compat.config(p, args=["--logging.info"]))
    assert root.level == logging.INFO
    compat.setup_logging(compat.config(p, args=["--logging.trace"]))
    assert root.level == logging.DEBUG
    root.setLevel(logging.WARNING)
    compat.setup_logging(debug=True)
    assert root.level == logging.DEBUG
    root.setLevel(logging.WARNING)
    compat.setup_logging(compat.config(p, args=[]).logging, info=True)  # a logging section works too
    assert root.level == logging.INFO


def test_setup_logging_writes_one_log_file(compat, tmp_path):
    cfg = compat.config(
        _parser(compat, "add_logging_args"), args=["--logging.record_log", "--logging.logging_dir", str(tmp_path)]
    )
    compat.setup_logging(cfg)
    compat.setup_logging(cfg)
    files = [h for h in logging.getLogger().handlers if getattr(h, "baseFilename", "").startswith(str(tmp_path))]
    assert len(files) == 1 and files[0].baseFilename.endswith("bittensor.log")


def test_level_switches(compat):
    root = logging.getLogger()
    compat.set_debug()
    assert compat.get_level() == logging.DEBUG
    compat.set_info(False)  # not at INFO: nothing changes, as in v10
    assert root.level == logging.DEBUG
    compat.set_debug(False)
    assert root.level == logging.WARNING
    compat.set_info(True)
    assert root.level == logging.INFO
    compat.logging_off()
    assert root.level == logging.CRITICAL
    compat.set_default()
    assert root.level == logging.WARNING


def test_third_party_loggers(compat):
    other = logging.getLogger("tensorlift-test.some-library")
    mine = logging.getLogger("tensorlift-test-mine")
    sdk = logging.getLogger("bittensor.tensorlift-test")
    try:
        compat.register_primary_logger("tensorlift-test-mine")
        compat.disable_third_party_loggers()
        assert other.level == logging.CRITICAL
        assert mine.level == logging.NOTSET and sdk.level == logging.NOTSET
        compat.enable_third_party_loggers()  # accepted, nothing to undo
    finally:
        for logger in (other, mine, sdk):
            logger.setLevel(logging.NOTSET)


def test_check_logging_config(compat):
    with pytest.raises(ValueError):
        compat.check_logging_config(compat.Config({"wallet": {"name": "w"}}))
    compat.check_logging_config(compat.config(_parser(compat, "add_logging_args"), args=[]))


def test_config_object(compat):
    import copy

    cfg = compat.config(_parser(compat, "add_wallet_args"), args=["--wallet.name", "w"])
    clone = copy.deepcopy(cfg)
    assert clone == cfg and clone.is_set("wallet.name")
    clone.wallet.name = "changed"
    assert cfg.wallet.name == "w"
    assert cfg.to_dict()["wallet"]["name"] == "w" and cfg.toDict() == cfg.to_dict()
    cfg.merge({"wallet": {"hotkey": "hk"}, "extra": {"x": 1}})
    assert cfg.wallet.hotkey == "hk" and cfg.wallet.name == "w" and cfg.extra.x == 1
    assert "wallet:" in str(cfg) and "  name: 'w'" in str(cfg)
    del cfg.extra
    assert cfg.extra is None
    with pytest.raises(AttributeError):
        del cfg.extra
    with pytest.raises(AttributeError):
        cfg.__wrapped__  # noqa: B018 (dunder lookups must not read as None)


def test_flags_are_the_documented_ones():
    text = shim.render()
    for flag in shim.flags():
        assert flag in text.split('"""', 2)[1], f"{flag} is defined but not listed in the module docstring"
