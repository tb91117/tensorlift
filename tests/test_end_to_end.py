import json
from collections import Counter
from pathlib import Path

import pytest

from tensorlift.catalog import load
from tensorlift.cli import main
from tensorlift.scanner import scan_path

FIXTURES = Path(__file__).parent / "fixtures"
LEGACY = FIXTURES / "legacy_subnet"
MIGRATED = FIXTURES / "migrated_subnet"


def test_legacy_subnet_counts():
    result = scan_path(LEGACY)
    rules = Counter(f.rule for f in result.findings)
    # networking stack, mocks and the argparse machinery
    assert rules["TL010"] == 3  # bt.axon, bt.dendrite, bt.Synapse
    assert rules["TL014"] == 1 and rules["TL030"] == 1
    assert rules["TLS.get_current_block"] == 2
    assert rules["TL050"] == 4  # requirements, pyproject, shell, Dockerfile
    assert result.counts()["redesign"] >= 5
    assert {f.area for f in result.findings} == {"code", "tests", "deps", "scripts", "docs"}


def test_migrated_subnet_is_clean():
    result = scan_path(MIGRATED)
    assert result.findings == []
    assert result.python_files == 1


def test_open_pin_dropped_when_code_is_migrated(tmp_path):
    (tmp_path / "requirements.txt").write_text("bittensor\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("import bittensor as bt\nsub = bt.Subtensor()\n", encoding="utf-8")
    assert scan_path(tmp_path).findings == []
    (tmp_path / "old.py").write_text("import bittensor as bt\nbt.logging.info('x')\n", encoding="utf-8")
    assert {f.rule for f in scan_path(tmp_path).findings} == {"TL011", "TL051"}


def test_exclude(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("btcli s list --wallet.name w\n", encoding="utf-8")
    assert len(scan_path(tmp_path).findings) == 1
    assert scan_path(tmp_path, exclude=["docs/*"]).findings == []


def test_cli_json(capsys):
    assert main(["scan", str(LEGACY), "--format", "json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["tool"]["name"] == "tensorlift"
    assert doc["summary"]["findings"] == len(doc["findings"])
    assert set(doc["rules"]) == {f["rule"] for f in doc["findings"]}


def test_cli_markdown(tmp_path, capsys):
    out = tmp_path / "r.md"
    assert main(["scan", str(LEGACY), "--format", "md", "-o", str(out), "--link-base", "https://x/blob/abc"]) == 0
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# tensorlift report")
    assert "## Rules hit" in text and "https://x/blob/abc/neurons/validator.py#L" in text


def test_cli_sarif(capsys):
    assert main(["scan", str(LEGACY), "--format", "sarif"]) == 0
    doc = json.loads(capsys.readouterr().out)
    run = doc["runs"][0]
    assert doc["version"] == "2.1.0"
    ids = {r["id"] for r in run["tool"]["driver"]["rules"]}
    assert all(res["ruleId"] in ids for res in run["results"])


@pytest.mark.parametrize(("level", "code"), [("none", 0), ("rewrite", 1), ("redesign", 1)])
def test_fail_on(level, code, capsys):
    assert main(["scan", str(LEGACY), "--fail-on", level]) == code


def test_fail_on_clean_tree(capsys):
    assert main(["scan", str(MIGRATED), "--fail-on", "rewrite"]) == 0


def test_min_confidence(capsys):
    assert main(["scan", str(LEGACY), "--format", "json", "--min-confidence", "high"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert all(f["confidence"] == "high" for f in doc["findings"])


def test_rules_command(capsys):
    assert main(["rules", "--format", "json"]) == 0
    rules = json.loads(capsys.readouterr().out)
    ids = [r["id"] for r in rules]
    assert len(ids) == len(set(ids))
    assert "TL010" in ids and "TLS.get_balance" in ids and "TLM.S" in ids


def test_catalog_covers_the_guide():
    cov = load().coverage()
    assert cov["guide_rows"] >= 190
    assert cov["sdk_method_rows_covered"] / cov["sdk_method_rows"] >= 0.9


def test_every_rule_has_an_action_and_replacement():
    for r in load().all_rules():
        assert r.action in ("rewrite", "review", "redesign"), r.id
        assert r.v11, r.id
        assert r.title, r.id
