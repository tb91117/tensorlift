#!/usr/bin/env bash
btcli subnets register --netuid 1 --wallet.name miner --wallet.hotkey default --no-prompt | tee register.log
btcli s start --netuid 1 --wallet-name owner && btcli subnet set-identity --netuid 1 --wallet.name owner
btcli config add-proxy --name treasury --address 5F3sa2TJAWMqDhXG6jhV4N8ko9SxwGy8TpaNS1repo5EYjQX
btcli root subscribe --hotkey 5F3sa2TJAWMqDhXG6jhV4N8ko9SxwGy8TpaNS1repo5EYjQX --amount 10 --no_prompt
btcli sudo set --param tempo --value 360 --wallet.name owner --mev-protection
btcli stake add --netuid 1 --subtensor.network finney --subtensor.chain_endpoint ws://127.0.0.1:9944
btcli proxy add --proxy treasury --wallet.name owner
btcli stake remove --netuid 1 --proxy treasury --wallet.name owner
btcli crowd create --deposit 10
btcli wallet overview \
    --wallet.name miner \
    --json-out
python neurons/miner.py --wallet.name miner --subtensor.network test
