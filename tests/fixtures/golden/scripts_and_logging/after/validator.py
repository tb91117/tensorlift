"""Synthetic v10 validator for tensorlift's golden tests (not copied from any subnet)."""

from __future__ import annotations

import logging
import os
import time

import bittensor as bt
from bittensor import Subtensor
from bittensor import Balance, tao
from bittensor.sp_core import Keypair
from bittensor.wallet import Wallet

NETUID = int(os.environ.get("NETUID", "1"))


class Validator:
    def __init__(self, wallet: Wallet):
        self.wallet = wallet
        self.subtensor = Subtensor(network="test")
        self.metagraph = self.subtensor.subnets.metagraph(netuid=NETUID)
        self.scores = [0.0] * len(self.metagraph)

    def registered(self) -> bool:
        hotkey = self.wallet.hotkey.ss58_address
        if self.subtensor.neurons.uid(hotkey, netuid=NETUID) is None:
            logging.error(f"{hotkey} is not registered on {NETUID}")
            return False
        anywhere = bool(self.subtensor.neurons.netuids_for_hotkey(hotkey_ss58=hotkey))
        same = bool(self.subtensor.neurons.netuids_for_hotkey(hotkey)) == anywhere
        return same and self.subtensor.neurons.uid(hotkey, NETUID) is not None

    def step(self) -> None:
        block = self.subtensor.block
        uid = self.subtensor.neurons.uid(self.wallet.hotkey.ss58_address, NETUID)
        free = self.subtensor.balances.get(self.wallet.coldkeypub.ss58_address, block=block)
        both = self.subtensor.balances.get_many([self.wallet.coldkeypub.ss58_address, "5F3sa2TJAWMqDhXG6jhV4N8ko9SxwGy8TpaNS1repo5EYjQX"])
        limit = self.subtensor.hyperparameters.min_allowed_weights(netuid=NETUID)
        logging.info(f"block {block}: uid {uid}, free {free}, both {both}, min weights {limit}")
        logging.debug("step done")
        logging.info("%s - scores", self.scores)  # v10 logged "<scores> - scores"
        bt.logging.debug("weights", prefix="validator")

    def set_weights(self, uids: list[int], weights: list[float]) -> bool:
        result = self.subtensor.execute(
            bt.SetWeights(netuid=NETUID, uids=uids, weights=weights, version_key=1001),
            self.wallet,
            wait_for_inclusion=True,
            wait_for_finalization=False,
        )
        if not result.success:
            logging.warning(f"set_weights failed: {result.message}")
        return result.success

    def set_weights_default_key(self, uids: list[int], weights: list[float]):
        return self.subtensor.set_weights(self.wallet, NETUID, uids, weights)


def stake_value() -> Balance:
    return Balance.from_tao(1.5) + tao(0.5)


if __name__ == "__main__":
    validator = Validator(Wallet(name="validator", hotkey="default"))
    while validator.registered():
        validator.step()
        time.sleep(12)
    print(Keypair)
