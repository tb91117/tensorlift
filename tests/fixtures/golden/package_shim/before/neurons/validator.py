import time

import bittensor as bt

from mysubnet.neuron import BaseNeuron


class Validator(BaseNeuron):
    def forward(self):
        bt.logging.debug(f"forward at block {self.subtensor.get_current_block()}")


if __name__ == "__main__":
    bt.logging.set_trace(True)
    validator = Validator()
    while True:
        validator.forward()
        time.sleep(12)
