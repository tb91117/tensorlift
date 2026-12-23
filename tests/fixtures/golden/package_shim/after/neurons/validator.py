import logging
import time

from mysubnet.neuron import BaseNeuron
from mysubnet import bt_compat


class Validator(BaseNeuron):
    def forward(self):
        logging.debug(f"forward at block {self.subtensor.block}")


if __name__ == "__main__":
    bt_compat.set_trace(True)
    validator = Validator()
    while True:
        validator.forward()
        time.sleep(12)
