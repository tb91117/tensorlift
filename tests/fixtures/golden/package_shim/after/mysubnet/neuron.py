import copy
import logging

import bittensor as bt

from mysubnet import spec_version
from mysubnet.config import get_config
from mysubnet import bt_compat


class BaseNeuron:
    def __init__(self, config=None):
        self.config = copy.deepcopy(config or get_config())
        bt_compat.setup_logging(config=self.config.logging)
        logging.info(self.config)
        self.wallet = bt_compat.wallet(config=self.config)
        self.subtensor = bt_compat.subtensor(config=self.config)
        self.metagraph = self.subtensor.subnets.metagraph(self.config.netuid)
        self.spec_version = spec_version

    def sync(self):
        self.metagraph = self.subtensor.subnets.metagraph(self.config.netuid)
        logging.info(f"metagraph has {len(self.metagraph)} neurons")

    def quiet(self):
        bt_compat.set_default()

    def verbose(self, on: bool):
        bt.logging.enable_debug(on)
