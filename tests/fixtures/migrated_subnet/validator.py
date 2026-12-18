# Synthetic v11-style validator: tensorlift should find nothing here.
import asyncio
import logging

import bittensor as bt
from bittensor.wallet import Wallet

log = logging.getLogger(__name__)


async def main(netuid: int) -> None:
    wallet = Wallet(name="validator", hotkey="default")
    async with bt.Subtensor("test") as client:
        mg = await client.subnets.metagraph(netuid)
        stakes = [n.total_stake for n in mg]
        uid = await client.neurons.uid(hotkey_ss58=wallet.hotkey.ss58_address, netuid=netuid)
        weights = await client.weights.weights(netuid=netuid)
        block = await client.block()
        log.info("block %s uid %s stakes %s weights %s", block, uid, len(stakes), len(weights))
        result = await client.execute(
            bt.SetWeights(netuid=netuid, weights={n.uid: 1.0 for n in mg}, version_key=7), wallet
        )
        if not result.success:
            log.warning("%s: %s", result.error.code, result.error.remediation)
        balance = await client.balances.get(wallet.coldkeypub.ss58_address)
        log.info("free %s", balance.amount)


def blocking() -> int:
    sub = bt.Subtensor()
    return sub.block


if __name__ == "__main__":
    asyncio.run(main(1))
