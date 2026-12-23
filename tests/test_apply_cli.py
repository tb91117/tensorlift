"""The ``apply``, ``traps`` and HTML entry points, end to end through the CLI."""

import json
import shutil
from pathlib import Path

import pytest

from tensorlift.catalog import load
from tensorlift.cli import main
from tensorlift.edits import apply_edits
from tensorlift.pyfix import PythonFixer
from tensorlift.report import render_rules

FIXTURES = Path(__file__).parent / "fixtures"
LEGACY = FIXTURES / "legacy_subnet"


def _snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def legacy(tmp_path):
    work = tmp_path / "legacy"
    shutil.copytree(LEGACY, work)
    return work


def test_dry_run_check_then_write(legacy, capsys):
    before = _snapshot(legacy)
    assert main(["apply", str(legacy), "--check"]) == 1
    assert _snapshot(legacy) == before
    out = capsys.readouterr().out
    assert "Dry run: nothing was written" in out and "neurons/bt_compat.py" in out
    assert main(["apply", str(legacy), "--write"]) == 0
    assert (legacy / "neurons" / "bt_compat.py").is_file()
    assert main(["apply", str(legacy), "--check"]) == 0
    assert "Nothing to rewrite." in capsys.readouterr().out


def test_json_report(legacy, capsys):
    assert main(["apply", str(legacy), "--format", "json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    s = doc["summary"]
    assert not doc["written"] and s["rewrites"] > 0 and s["findings_after"] < s["findings_before"]
    assert {f["path"] for f in doc["files"] if f["created"]} == {"neurons/bt_compat.py"}
    validator = next(f for f in doc["files"] if f["path"] == "neurons/validator.py")
    assert validator["diff"].startswith("--- a/neurons/validator.py")
    assert {x["category"] for x in validator["fixes"]} >= {"logging", "shim", "reads"}
    assert all(r in doc["rules"] for r in doc["resolved_by_rule"])


def test_only_and_skip(legacy, capsys):
    assert main(["apply", str(legacy), "--format", "json", "--only", "deps"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["categories"] == ["deps"]
    assert {x["category"] for f in doc["files"] for x in f["fixes"]} == {"deps"}
    assert main(["apply", str(legacy), "--format", "json", "--skip", "logging", "--skip", "shim"]) == 0
    doc = json.loads(capsys.readouterr().out)
    cats = {x["category"] for f in doc["files"] for x in f["fixes"]}
    assert cats and not cats & {"logging", "shim"}
    assert not any(f["created"] for f in doc["files"])


def test_no_shim_leaves_config_calls_with_a_reason(legacy, capsys):
    assert main(["apply", str(legacy), "--format", "json", "--no-shim"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert not any(f["created"] for f in doc["files"])
    reasons = {m["reason"] for f in doc["files"] for m in f["manual"]}
    assert "left as is (--no-shim)" in reasons


def test_ignore_comment_is_respected(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "import bittensor as bt\nbt.logging.info('a')\nbt.logging.info('b')  # tensorlift: ignore[TL011]\n",
        encoding="utf-8",
    )
    assert main(["apply", str(tmp_path), "--write"]) == 0
    text = (tmp_path / "app.py").read_text(encoding="utf-8")
    assert "logging.info('a')" in text and "bt.logging.info('b')" in text


def test_html_report_escapes_source_text(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "import bittensor as bt\nbt.logging.info('<script>alert(1)</script>')\n", encoding="utf-8"
    )
    page = tmp_path / "apply.html"
    assert main(["apply", str(tmp_path), "--html", str(page)]) == 0
    html = page.read_text(encoding="utf-8")
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert html.count("<script>") == 1  # only the page's own filter script
    assert main(["scan", str(LEGACY), "--format", "html", "-o", str(tmp_path / "scan.html")]) == 0
    assert "silent" in (tmp_path / "scan.html").read_text(encoding="utf-8")


def test_traps_command(capsys):
    assert main(["traps", str(LEGACY)]) == 0
    text = capsys.readouterr().out
    assert "behave differently" in text and "what happens:" in text and "TL040" in text
    assert main(["traps", str(LEGACY), "--fail"]) == 1
    capsys.readouterr()
    assert main(["traps", str(LEGACY), "--format", "json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["silent"] == sum(len(r["findings"]) for r in doc["rules"])
    assert all(r["trap"] for r in doc["rules"])
    assert main(["traps", str(LEGACY), "--format", "md"]) == 0
    assert capsys.readouterr().out.startswith("# Silent changes in")


def test_traps_on_a_clean_tree(capsys):
    assert main(["traps", str(FIXTURES / "migrated_subnet"), "--fail"]) == 0
    assert "No silent behaviour changes found." in capsys.readouterr().out


def test_reports_mark_silent_findings(capsys):
    assert main(["scan", str(LEGACY), "--format", "json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    silent = [f for f in doc["findings"] if f["silent"]]
    assert silent and doc["summary"]["silent"] == len(silent)
    assert main(["scan", str(LEGACY), "--format", "sarif"]) == 0
    rules = json.loads(capsys.readouterr().out)["runs"][0]["tool"]["driver"]["rules"]
    assert any("silent-change" in r["properties"]["tags"] for r in rules)


def test_rule_reference_marks_apply_and_silent():
    md = render_rules(load(), "md")
    assert "## Silent changes" in md
    assert "| [TL011](" in md and "| yes |" in md
    main_rows = [line for line in md.splitlines() if line.startswith("| [TL") and line.count(" | ") >= 5]
    tl040 = next(line for line in main_rows if line.startswith("| [TL040]("))
    tl011 = next(line for line in main_rows if line.startswith("| [TL011]("))
    assert "| review, silent |" in tl040 and "| yes |" in tl011


def test_every_trap_restates_a_rule():
    cat = load()
    for r in cat.all_rules():
        if r.trap:
            assert r.trap.endswith("."), r.id
            assert len(r.trap) < 320, r.id


def test_bittensor_wallet_submodule_imports():
    src = (
        "from bittensor_wallet.keypair import Keypair\n"
        "from bittensor_wallet.wallet import Wallet as W\n"
        "from bittensor_wallet.keyfile import Keyfile\n"
        "from bittensor_wallet.errors import KeyFileError\n"
    )
    res = PythonFixer(load(), "x.py", src).run()
    assert apply_edits(src, res.edits.edits()) == (
        "from bittensor.sp_core import Keypair\n"
        "from bittensor.wallet import Wallet as W\n"
        "from bittensor.keyfiles import Keyfile\n"
        "from bittensor_wallet.errors import KeyFileError\n"
    )
