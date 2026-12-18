#!/usr/bin/env bash
# synthetic fixture
export BT_SUBTENSOR_NETWORK=finney
pip install bittensor==10.5.0
btcli subnets register --netuid 1 --wallet.name validator --wallet.hotkey default --no-prompt
btcli sudo set --param tempo --value 360 --wallet.name owner
btcli subnets start --netuid 1 \
    --wallet.name owner \
    --json-output
pm2 start neurons/validator.py --name validator -- \
    --netuid 1 --wallet.name validator --wallet.hotkey default --logging.debug --subtensor.network finney
