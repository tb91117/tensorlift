# Synthetic helpers for tensorlift's golden tests: logging only, non-ASCII text.
# Bittensor
import bittensor as bt


def greet(name: str) -> str:
    message = f"héllo {name} — ünïcode ✓"; bt.logging.info(message)
    bt.logging.debug(
        "a call over several lines"
    )
    return message
