# Synthetic v10-style validator written for tensorlift's tests (not copied from any subnet).
import argparse
import time

import bittensor as bt
import numpy as np
from bittensor.utils.weight_utils import process_weights_for_netuid

from protocol import PingSynapse


def get_config():
    parser = argparse.ArgumentParser()
    parser.add_argument("--netuid", type=int, default=1)
    bt.subtensor.add_args(parser)
    bt.wallet.add_args(parser)
    bt.logging.add_args(parser)
    return bt.config(parser)


class Validator:
    def __init__(self):
        self.config = get_config()
        bt.logging(config=self.config)
        self.wallet = bt.wallet(config=self.config)
        self.subtensor = bt.subtensor(config=self.config)
        self.dendrite = bt.dendrite(wallet=self.wallet)
        self.metagraph = self.subtensor.metagraph(self.config.netuid)
        self.network = self.config.subtensor.network
        self.scores = np.zeros(self.metagraph.n, dtype=np.float32)

    def step(self):
        block = self.subtensor.get_current_block()
        uid = self.subtensor.get_uid_for_hotkey_on_subnet(self.wallet.hotkey.ss58_address, self.config.netuid)
        axons = [self.metagraph.axons[u] for u in self.metagraph.uids]
        responses = self.dendrite.query(axons, PingSynapse(), timeout=12)
        stake = self.metagraph.S[uid]
        bt.logging.info(f"block {block} uid {uid} stake {stake} responses {len(responses)}")
        weights = self.subtensor.weights(self.config.netuid)
        u16 = [w / 65535 for _, w in weights[0][1]]
        return u16

    def set_weights(self):
        uids, weights = process_weights_for_netuid(
            uids=self.metagraph.uids,
            weights=self.scores,
            netuid=self.config.netuid,
            subtensor=self.subtensor,
            metagraph=self.metagraph,
        )
        result = self.subtensor.set_weights(
            wallet=self.wallet,
            netuid=self.config.netuid,
            uids=uids,
            weights=weights,
            wait_for_inclusion=False,
        )
        if not result.success:
            bt.logging.error(result.message)

    def balances(self):
        free = self.subtensor.get_balance(self.wallet.coldkeypub.ss58_address)
        alpha = bt.Balance.from_tao(1.5, 7)
        return free.tao + alpha.tao

    def run(self):
        while True:
            self.step()
            self.metagraph.sync(subtensor=self.subtensor)
            time.sleep(12)


def mock_chain():
    return bt.MockSubtensor()
