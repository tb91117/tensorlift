#!/usr/bin/env bash
btcli subnets register --netuid 1 --wallet miner --wallet-hotkey default --yes | tee register.log
btcli sudo start --netuid 1 --wallet owner && btcli sudo set-identity --netuid 1 --wallet owner
btcli proxy book add --name treasury --address 5F3sa2TJAWMqDhXG6jhV4N8ko9SxwGy8TpaNS1repo5EYjQX
btcli stake add --netuid 0 --hotkey 5F3sa2TJAWMqDhXG6jhV4N8ko9SxwGy8TpaNS1repo5EYjQX --amount 10 --yes
btcli sudo set --name tempo --value 360 --wallet owner --mev-shield
btcli stake add --netuid 1 --subtensor.network finney --subtensor.chain_endpoint ws://127.0.0.1:9944
btcli proxy add --proxy treasury --wallet owner
btcli stake remove --netuid 1 --proxy-for treasury --wallet owner
btcli crowd create --deposit 10
btcli wallet overview \
    --wallet miner \
    --json
python neurons/miner.py --wallet.name miner --subtensor.network test
