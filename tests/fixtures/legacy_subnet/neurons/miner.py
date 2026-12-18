# Synthetic v10-style miner written for tensorlift's tests (not copied from any subnet).
import typing

import bittensor as bt
from bittensor.core.errors import NotRegisteredError

from protocol import PingSynapse


class Miner:
    def __init__(self, config: "bt.config"):
        self.config = config
        self.wallet = bt.wallet(config=config)
        self.subtensor = bt.subtensor(config=config)
        self.metagraph = self.subtensor.metagraph(config.netuid)
        self.axon = bt.axon(wallet=self.wallet, config=config)
        self.axon.attach(forward_fn=self.forward, blacklist_fn=self.blacklist)

    def forward(self, synapse: PingSynapse) -> PingSynapse:
        synapse.response = "pong"
        return synapse

    def blacklist(self, synapse: PingSynapse) -> typing.Tuple[bool, str]:
        if synapse.dendrite.hotkey not in self.metagraph.hotkeys:
            return True, "unregistered"
        uid = self.metagraph.hotkeys.index(synapse.dendrite.hotkey)
        if not self.metagraph.validator_permit[uid]:
            return True, "no permit"
        return False, "ok"

    def serve(self):
        try:
            self.axon.serve(netuid=self.config.netuid, subtensor=self.subtensor)
            self.axon.start()
        except NotRegisteredError:
            bt.logging.error("register first")
        is_registered = self.subtensor.is_hotkey_registered(
            netuid=self.config.netuid, hotkey_ss58=self.wallet.hotkey.ss58_address
        )
        return is_registered
