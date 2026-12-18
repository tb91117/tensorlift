FROM python:3.11-slim
RUN pip install "bittensor~=10.4" bittensor-cli
ENV BT_WALLET_NAME=miner
CMD ["python", "neurons/miner.py", "--axon.port", "8091", "--wallet.name", "miner"]
