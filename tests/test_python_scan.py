import textwrap

import pytest

from tensorlift.catalog import load
from tensorlift.pyscan import scan_python


def scan(src: str):
    findings, _ = scan_python(load(), "x.py", textwrap.dedent(src))
    return findings


def rules(src: str) -> list[str]:
    return [f.rule for f in scan(src)]


def test_subtensor_method_from_guide_row():
    found = scan("""
        import bittensor as bt
        sub = bt.Subtensor(network="finney")
        bal = sub.get_balance("5F...")
    """)
    assert [f.rule for f in found] == ["TLS.get_balance"]
    assert found[0].v11 == "`await client.balances.get(address)`"
    assert found[0].guide.endswith("#balances-and-stake")
    assert found[0].line == 4


def test_receiver_by_name_convention():
    assert rules("""
        import bittensor as bt
        def f(self):
            return self.subtensor.get_current_block()
    """) == ["TLS.get_current_block"]


def test_receiver_from_annotation():
    assert rules("""
        import bittensor as bt
        def f(chain: "bt.Subtensor"):
            return chain.get_uid_for_hotkey_on_subnet("5F", 1)
    """) == ["TLS.get_uid_for_hotkey_on_subnet"]


def test_config_namespace_is_not_a_subtensor():
    assert (
        rules("""
        import bittensor as bt
        def f(self):
            return self.config.subtensor.network, self.config.subtensor.chain_endpoint
    """)
        == []
    )


def test_v11_calls_are_clean():
    assert (
        rules("""
        import bittensor as bt
        async def f():
            async with bt.Subtensor() as client:
                mg = await client.subnets.metagraph(1)
                w = await client.weights.weights(netuid=1)
                n = await client.neurons.uid(hotkey_ss58="5F", netuid=1)
                return [x.total_stake for x in mg], w, n, client.block
    """)
        == []
    )


def test_namespace_name_called_directly_is_old():
    # v10: subtensor.weights(netuid) / subtensor.neurons(netuid); v11: namespaces
    assert rules("""
        import bittensor as bt
        sub = bt.subtensor()
        a = sub.weights(1)
        b = sub.neurons(1)
        c = sub.weights.weights(netuid=1)
    """) == ["TLS.weights", "TLS.neurons"]


def test_method_missing_from_guide_comes_from_api_diff():
    found = scan("""
        import bittensor as bt
        sub = bt.subtensor()
        x = sub.substrate
    """)
    assert [f.rule for f in found] == ["TLS.substrate"]
    assert "not in the guide" in found[0].title


def test_removed_top_level_names():
    got = rules("""
        import bittensor as bt
        class P(bt.Synapse):
            pass
        bt.logging.info("x")
        cfg = bt.config(parser)
        m = bt.MockSubtensor()
    """)
    assert got == ["TL010", "TL011", "TL012", "TL014"]


def test_config_module_attribute_without_call_is_fine():
    # bt.config exists in v11 (as the CLI-config module); only calling it is old.
    assert (
        rules("""
        import bittensor as bt
        def f(config: bt.config):
            return config
    """)
        == []
    )


def test_imports():
    got = rules("""
        from bittensor.core.errors import NotRegisteredError
        from bittensor.utils.weight_utils import process_weights_for_netuid
        from bittensor_wallet import Wallet
        from bittensor import Axon
    """)
    assert got == ["TL001", "TL018", "TL005", "TL002", "TL010"]


def test_metagraph_arrays():
    got = scan("""
        import bittensor as bt
        def f(self):
            s = self.metagraph.S
            h = self.metagraph.hotkeys
            n = self.metagraph.n
            self.metagraph.sync(subtensor=self.subtensor)
    """)
    assert [f.rule for f in got] == ["TLM.S", "TLM.n", "TLM.sync"]
    assert got[0].v11 == "[n.total_stake for n in mg]"


def test_metagraph_variable_from_subtensor_call():
    assert rules("""
        import bittensor as bt
        sub = bt.subtensor()
        graph = sub.metagraph(1)
        x = graph.uids
    """) == ["TLS.metagraph", "TLM.uids"]


def test_kwargs_and_traps():
    got = rules("""
        import bittensor as bt
        sub = bt.subtensor(config=cfg, mock=True)
        sub.set_weights(wallet=w, netuid=1, uids=u, weights=x)
        sub.add_stake(w, 1, "5F", bt.tao(1), safe_staking=True)
    """)
    assert "TL031" in got and "TL030" in got
    assert "TL040" in got  # set_weights without version_key
    assert "TL033" in got  # safe_staking
    assert "TLS.set_weights" in got and "TLS.add_stake" in got


def test_set_weights_with_version_key_has_no_trap():
    got = rules("""
        import bittensor as bt
        sub = bt.subtensor()
        sub.set_weights(wallet=w, netuid=1, uids=u, weights=x, version_key=7)
    """)
    assert "TL040" not in got


def test_balance_traps():
    got = rules("""
        import bittensor as bt
        from bittensor import Balance
        a = Balance.from_tao(1.0, 3)
        b = bt.Balance.from_float(2.0)
        c = a.tao
        d = bt.tao(1.0)
    """)
    assert got == ["TL044", "TL043", "TL042"]


def test_u16_math_only_in_bittensor_files():
    assert rules("x = [w / 65535 for w in ws]") == []
    assert rules("""
        import bittensor as bt
        x = [w / 65535 for w in ws]
    """) == ["TL041"]


def test_distinctive_method_on_unknown_receiver_is_medium():
    found = scan("""
        import bittensor as bt
        def f(chain):
            return chain.get_uid_for_hotkey_on_subnet("5F", 1)
    """)
    assert [(f.rule, f.confidence) for f in found] == [("TLS.get_uid_for_hotkey_on_subnet", "medium")]


def test_self_methods_are_not_guessed():
    assert (
        rules("""
        import bittensor as bt
        class V:
            def step(self):
                return self.get_current_block()
    """)
        == []
    )


def test_files_without_bittensor_are_quiet():
    assert rules("""
        def f(subtensor_like):
            return subtensor_like.get_balance("x")
    """) == ["TLS.get_balance"]  # receiver named *subtensor* still counts
    assert (
        rules("""
        def f(client):
            return client.get_uid_for_hotkey_on_subnet("x", 1)
    """)
        == []
    )


@pytest.mark.parametrize("comment", ["# tensorlift: ignore", "# tensorlift: ignore[TLS.get_balance]"])
def test_suppression(comment):
    assert (
        rules(f"""
        import bittensor as bt
        sub = bt.subtensor()
        bal = sub.get_balance("5F")  {comment}
    """)
        == []
    )


def test_suppression_of_other_rule_keeps_finding():
    assert rules("""
        import bittensor as bt
        sub = bt.subtensor()
        bal = sub.get_balance("5F")  # tensorlift: ignore[TL011]
    """) == ["TLS.get_balance"]


def test_syntax_error_is_skipped():
    assert rules("def broken(:\n") == []


def test_u16_trap_once_per_line():
    assert rules("""
        import bittensor as bt
        U16_MAX = 65535
    """) == ["TL041"]
