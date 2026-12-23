FROM python:3.11-slim
RUN pip install --no-cache-dir "bittensor>=11,<12" && sh -c "pip install 'bittensor>=11,<12'"
ENV BT_NETWORK=finney
ENV BT_WALLET_NAME=miner
CMD ["python", "-m", "neurons.miner"]
