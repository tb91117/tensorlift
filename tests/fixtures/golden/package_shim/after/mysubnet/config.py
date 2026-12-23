import argparse

import bittensor as bt
from mysubnet import bt_compat


def get_config() -> "bt.Config":
    parser = argparse.ArgumentParser()
    parser.add_argument("--netuid", type=int, default=1)
    parser.add_argument("--neuron.epoch_length", type=int, default=100)
    bt_compat.add_wallet_args(parser)
    bt_compat.add_subtensor_args(parser)
    bt_compat.add_logging_args(parser)
    bt_compat.add_axon_args(parser)
    config = bt_compat.config(parser)
    bt_compat.check_logging_config(config)
    return config


def describe(config: bt_compat.Config) -> str:
    return f"{config.wallet.name}/{config.wallet.hotkey} on {config.subtensor.network}"
