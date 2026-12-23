#!/usr/bin/env bash
set -euo pipefail
pip install -U "bittensor-cli>=9.10" bittensor==10.5.0
btcli wallet overview --wallet.name validator --subtensor.network test --json-output
pm2 start neurons/validator.py --name validator -- --netuid 1 --wallet.name validator --wallet.hotkey default --logging.debug
