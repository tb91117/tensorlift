#!/usr/bin/env bash
set -euo pipefail
pip install -U "bittensor>=11,<12"
btcli wallet overview --wallet validator --network test --json
pm2 start neurons/validator.py --name validator -- --netuid 1 --wallet.name validator --wallet.hotkey default --logging.debug
