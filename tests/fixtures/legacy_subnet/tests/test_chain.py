import bittensor as bt


def test_mock():
    subtensor = bt.subtensor(network="mock", mock=True)
    assert subtensor.get_current_block() >= 0
