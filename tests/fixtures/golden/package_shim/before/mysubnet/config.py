import argparse

import bittensor as bt


def get_config() -> "bt.Config":
    parser = argparse.ArgumentParser()
    parser.add_argument("--netuid", type=int, default=1)
    parser.add_argument("--neuron.epoch_length", type=int, default=100)
    bt.wallet.add_args(parser)
    bt.subtensor.add_args(parser)
    bt.logging.add_args(parser)
    bt.axon.add_args(parser)
    config = bt.config(parser)
    bt.logging.check_config(config)
    return config


def describe(config: bt.Config) -> str:
    return f"{config.wallet.name}/{config.wallet.hotkey} on {config.subtensor.network}"
