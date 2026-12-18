import pytest

from tensorlift.catalog import load
from tensorlift.textscan import classify, scan_text, spec_status


def scan(path: str, text: str):
    kind = classify(path)
    assert kind, path
    return scan_text(load(), path, text, *kind)


@pytest.mark.parametrize(
    ("spec", "status"),
    [
        ("==10.3.0", "old"),
        ("<11", "old"),
        ("~=10.4", "old"),
        (">=9.10,<11", "old"),
        ("^10.3", "old"),
        ("==9.*", "old"),
        ("", "open"),
        (">=9.10.1", "open"),
        ("!=10.0.0", "open"),
        (">=11", "new"),
        (">=11,<12", "new"),
        ("==11.1.0", "new"),
        ("~=11.3", "new"),
    ],
)
def test_spec_status(spec, status):
    assert spec_status(spec) == status


def test_requirements_file():
    found = scan(
        "requirements.txt", "bittensor==10.3.0\nbittensor-cli==9.12.1\nbittensor-subnet-template==1.0\nnumpy\n"
    )
    assert [(f.line, f.rule) for f in found] == [(1, "TL050"), (2, "TL052")]


def test_open_requirement():
    found = scan("requirements.txt", "bittensor>=9.12\n")
    assert [f.rule for f in found] == ["TL051"]


def test_migrated_requirement_is_clean():
    assert scan("requirements.txt", "bittensor>=11,<12\n") == []


def test_pyproject_pep621_and_poetry():
    text = "\n".join(
        [
            "[project]",
            'dependencies = ["bittensor[torch]>=9.10,<11", "bittensor-wallet>=4.0"]',
            "[tool.poetry.dependencies]",
            'bittensor = "^10.3.0"',
            'bittensor-cli = { version = "9.12.1" }',
        ]
    )
    got = [(f.line, f.rule) for f in scan("pyproject.toml", text)]
    assert (2, "TL050") in got and (2, "TL054") in got and (2, "TL053") in got
    assert (4, "TL050") in got and (5, "TL052") in got


def test_shell_btcli_flags_and_commands():
    text = "\n".join(
        [
            "btcli subnets register --netuid 1 --wallet.name v --wallet.hotkey d --no-prompt",
            "btcli sudo set --param tempo --value 360",
            "btcli subnets start --netuid 1 \\",
            "    --wallet.name owner --json-output",
            "btcli sudo senate",
            "btcli sudo set --name tempo --value 360 -w owner",
        ]
    )
    got = [(f.line, f.rule) for f in scan("run.sh", text)]
    assert (1, "TL070") in got and (1, "TL071") in got and (1, "TL074") in got
    assert (2, "TL078") in got
    assert (3, "TL080") in got
    assert (4, "TL070") in got and (4, "TL075") in got  # continuation line stays btcli context
    assert (5, "TL079") in got
    assert not [r for line, r in got if line == 6]  # v11 spelling


def test_neuron_flags_outside_btcli():
    got = scan("run.sh", "pm2 start neurons/miner.py -- --wallet.name m --axon.port 8091 --netuid 1\n")
    assert [f.symbol for f in got] == ["--wallet.name", "--axon.port"]
    assert all(f.rule == "TL086" for f in got)


def test_env_vars_everywhere():
    assert [f.rule for f in scan("Dockerfile", "ENV BT_SUBTENSOR_NETWORK=finney BT_WALLET_NAME=m\n")] == [
        "TL060",
        "TL062",
    ]
    found = scan("app/config.py", 'NET = os.environ.get("BT_SUBTENSOR_NETWORK", "finney")\n')
    assert [f.rule for f in found] == ["TL060"]


def test_dockerfile_pip_install():
    got = [f.rule for f in scan("Dockerfile", 'RUN pip install "bittensor~=10.4" bittensor-cli\n')]
    assert got == ["TL050", "TL052"]


def test_docs():
    got = [f.rule for f in scan("README.md", "Run `btcli stake list --wallet.name w --json-out`.\n")]
    assert got == ["TL070", "TL075"]


def test_setup_py_install_requires():
    got = [f.rule for f in scan("setup.py", 'install_requires=["bittensor==9.12.1", "torch"]\n')]
    assert got == ["TL050"]


def test_classify():
    assert classify("neurons/miner.py") == ("python", "code")
    assert classify("tests/test_x.py") == ("python", "tests")
    assert classify("requirements/dev.txt") == ("requirements", "deps")
    assert classify("min_compute.yml") == ("config", "config")
    assert classify("ecosystem.config.js") == ("shell", "scripts")
    assert classify("image.png") is None
    assert classify(".env") is None  # real env files are never read


def test_prose_is_not_a_requirement():
    assert scan("setup.py", 'description="Data Universe is a Bittensor subnet for data",\n') == []
    assert scan("README.md", "Install Bittensor with pip first, then run the miner.\n") == []
    assert scan("setup.py", "install_requires=[\"bittensor>=10,<11; python_version>='3.10'\"]\n")[0].rule == "TL050"


def test_pip_line_in_docs():
    got = [f.rule for f in scan("README.md", "```\npip install bittensor==10.4.0 numpy\n```\n")]
    assert got == ["TL050"]
