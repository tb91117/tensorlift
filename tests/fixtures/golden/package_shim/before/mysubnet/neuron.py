import copy

import bittensor as bt

from mysubnet import spec_version
from mysubnet.config import get_config


class BaseNeuron:
    def __init__(self, config=None):
        self.config = copy.deepcopy(config or get_config())
        bt.logging.set_config(config=self.config.logging)
        bt.logging.info(self.config)
        self.wallet = bt.wallet(config=self.config)
        self.subtensor = bt.subtensor(config=self.config)
        self.metagraph = self.subtensor.metagraph(self.config.netuid)
        self.spec_version = spec_version

    def sync(self):
        self.metagraph = self.subtensor.metagraph(self.config.netuid)
        bt.logging.info(f"metagraph has {self.metagraph.n} neurons")

    def quiet(self):
        bt.logging.enable_default(True)

    def verbose(self, on: bool):
        bt.logging.enable_debug(on)
