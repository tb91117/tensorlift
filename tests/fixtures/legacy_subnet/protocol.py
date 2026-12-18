# Synthetic v10-style protocol written for tensorlift's tests.
import typing

import bittensor as bt


class PingSynapse(bt.Synapse):
    request: str = "ping"
    response: typing.Optional[str] = None

    def deserialize(self) -> typing.Optional[str]:
        return self.response
