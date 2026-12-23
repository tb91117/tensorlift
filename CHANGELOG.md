# Changelog

## 0.2.0 (2026-12-23)

- `tensorlift apply`: format-preserving rewrites of the mechanical part of a v10 to v11 migration, as a
  dry run unless `--write`; `--diff`, `--check` (CI), `--html`, `--format json`, `--only` / `--skip`
  categories (logging, shim, reads, weights, renames, deps, env, btcli). Exact-span edits keep comments,
  formatting, CRLF, BOM and non-ASCII text; every rewritten Python file must parse; a second run changes
  nothing; anything not provably equivalent is left for a person with the reason.
- The generated `bt_compat` module: `bt.config(parser)`, the `add_args` helpers, `bt.Config`,
  `bt.wallet(config=)`, `bt.subtensor(config=)` and `bt.logging`'s configuration calls keep working on
  bittensor 11, with v10's flags and defaults (`--wallet.name`, `--subtensor.network`, `--logging.debug`,
  `--axon.port`, `--config FILE`, ...). Placed where each calling file can import it; `--shim PATH`,
  `--no-shim`.
- `tensorlift traps`: only the silent behaviour changes, each with one sentence on what happens (23 rules).
  Every report marks them: `(silent)` in text and Markdown, `"silent": true` in JSON, a `silent-change`
  tag in SARIF.
- `scan --format html`: one self-contained page with filters; `apply --html` adds every diff.
- New rules: TL047 (`set_tempo` / `set_activity_cutoff_factor` are no-ops that still charge a fee) and TL065
  (network aliases `dev`, `rao`, `latent-lite` removed); 339 rules in all. `docs/rules.md` marks the 52
  rules `apply` can rewrite and the silent ones.
- Scanner: launch flags the project defines itself (or through `bt_compat`) are no longer reported;
  `Pipfile` read as TOML; v11 namespace calls (`client.hyperparameters.x(...)`) no longer flagged; files
  with a UTF-8 BOM read correctly.
- Tests: golden before/after projects, the shim at run time, the CLI, and a CI job that checks every
  rewrite target and the generated module against the real bittensor 11 from PyPI. CI on Linux
  (Python 3.10 to 3.14), Windows and macOS. A weekly `drift` workflow re-reads the live guide and runs the
  SDK checks against the newest bittensor 11.
- Evidence: `scripts/evidence.py --apply` measures `apply` on the pinned subnet repos: 1,918 of 2,291
  findings resolved (84%), every rewritten file parses, a second run changes nothing.

## 0.1.0 (2026-12-18)

- `tensorlift scan`: read-only scan of Python, requirements, pyproject.toml, setup.py/cfg, Dockerfiles,
  shell scripts, pm2/systemd configs, YAML and Markdown for bittensor v9/v10 API use.
- 337 rules: 227 Subtensor methods and 52 metagraph members generated from the official migration
  guide's tables and the v10/v11 API snapshot, plus 56 hand-written rules.
- Reports: terminal text, Markdown, JSON, SARIF 2.1.0. `--fail-on` CI gate, `# tensorlift: ignore` suppressions.
- `scripts/parse_guide.py` (with `--check` for drift), `scripts/snapshot_api.py`, `scripts/evidence.py`.
