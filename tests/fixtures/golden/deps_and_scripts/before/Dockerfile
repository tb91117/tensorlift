FROM python:3.11-slim
RUN pip install --no-cache-dir bittensor==10.5.0 && sh -c "pip install bittensor~=10.4"
ENV BT_SUBTENSOR_NETWORK=finney
ENV BT_WALLET_NAME=miner
CMD ["python", "-m", "neurons.miner"]
