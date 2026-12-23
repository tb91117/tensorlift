# Synthetic helpers for tensorlift's golden tests: logging only, non-ASCII text.
import logging


def greet(name: str) -> str:
    message = f"héllo {name} — ünïcode ✓"; logging.info(message)
    logging.debug(
        "a call over several lines"
    )
    return message
