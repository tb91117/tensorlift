# Changelog

## 0.1.0 (2026-12-18)

- `tensorlift scan`: read-only scan of Python, requirements, pyproject.toml, setup.py/cfg, Dockerfiles,
  shell scripts, pm2/systemd configs, YAML and Markdown for bittensor v9/v10 API use.
- 337 rules: 227 Subtensor methods and 52 metagraph members generated from the official migration
  guide's tables and the v10/v11 API snapshot, plus 56 hand-written rules.
- Reports: terminal text, Markdown, JSON, SARIF 2.1.0. `--fail-on` CI gate, `# tensorlift: ignore` suppressions.
- `scripts/parse_guide.py` (with `--check` for drift), `scripts/snapshot_api.py`, `scripts/evidence.py`.
