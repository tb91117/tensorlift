"""Synthetic v10 validator for tensorlift's golden tests (not copied from any subnet)."""

from __future__ import annotations

import os
import time

import bittensor as bt
from bittensor.core.subtensor import Subtensor
from bittensor.utils.balance import Balance, tao
from bittensor_wallet import Keypair, Wallet

NETUID = int(os.environ.get("NETUID", "1"))


class Validator:
    def __init__(self, wallet: Wallet):
        self.wallet = wallet
        self.subtensor = Subtensor(network="test")
        self.metagraph = self.subtensor.metagraph(netuid=NETUID, lite=True)
        self.scores = [0.0] * self.metagraph.n.item()

    def registered(self) -> bool:
        hotkey = self.wallet.hotkey.ss58_address
        if not self.subtensor.is_hotkey_registered(hotkey, netuid=NETUID):
            bt.logging.error(f"{hotkey} is not registered on {NETUID}")
            return False
        anywhere = self.subtensor.is_hotkey_registered_any(hotkey_ss58=hotkey)
        same = self.subtensor.is_hotkey_registered(hotkey) == anywhere
        return same and self.subtensor.is_hotkey_registered_on_subnet(hotkey, NETUID)

    def step(self) -> None:
        block = self.subtensor.get_current_block()
        uid = self.subtensor.get_uid_for_hotkey_on_subnet(self.wallet.hotkey.ss58_address, NETUID)
        free = self.subtensor.get_balance(self.wallet.coldkeypub.ss58_address, block=block)
        both = self.subtensor.get_balances(self.wallet.coldkeypub.ss58_address, "5F3sa2TJAWMqDhXG6jhV4N8ko9SxwGy8TpaNS1repo5EYjQX")
        limit = self.subtensor.min_allowed_weights(netuid=NETUID)
        bt.logging.success(f"block {block}: uid {uid}, free {free}, both {both}, min weights {limit}")
        bt.logging.trace("step done")
        bt.logging.info("scores", self.scores)  # v10 logged "<scores> - scores"
        bt.logging.debug("weights", prefix="validator")

    def set_weights(self, uids: list[int], weights: list[float]) -> bool:
        result = self.subtensor.set_weights(
            wallet=self.wallet,
            netuid=NETUID,
            uids=uids,
            weights=weights,
            version_key=1001,
            wait_for_finalization=False,
        )
        if not result.success:
            bt.logging.warning(f"set_weights failed: {result.message}")
        return result.success

    def set_weights_default_key(self, uids: list[int], weights: list[float]):
        return self.subtensor.set_weights(self.wallet, NETUID, uids, weights)


def stake_value() -> Balance:
    return Balance.from_float(1.5) + tao(0.5)


if __name__ == "__main__":
    validator = Validator(Wallet(name="validator", hotkey="default"))
    while validator.registered():
        validator.step()
        time.sleep(12)
    print(Keypair)
