# tensorlift

**Find everything that must change to move a Bittensor subnet from SDK v9/v10 to v11, in one read-only scan.**

Bittensor 11 is not a rename. The `Subtensor` class and its ~165 methods are gone, `bt.axon` /
`bt.dendrite` / `bt.Synapse` are gone, `bt.config` and `bt.logging` are gone, the metagraph lost its
arrays, weights became 0..1 floats, and `btcli` changed its flags. Most large subnets still pin
bittensor 10, and one public migration pull request touches 90 files.

`tensorlift scan` walks a subnet repo (Python, requirements, `pyproject.toml`, Dockerfiles, shell scripts,
pm2 and systemd configs, Markdown) and reports every place that uses the old SDK, with:

- the file and line,
- what changed and **what to write in v11**,
- a link to the exact section of the [official migration guide](https://bittensor.com/docs/migration),
- an action class: `rewrite` (mechanical), `review` (a silent behaviour or unit change a person must
  check) or `redesign` (no v11 equivalent, e.g. Axon/Dendrite).

It needs no GPU, no TAO, no wallet, no network access and no bittensor install: it reads code, it never
runs it. It works on Windows too (bittensor 11 itself does not).

Demo and pitch video (first draft, 91 s): [tb91117.github.io/tensorlift](https://tb91117.github.io/tensorlift/)
(file: [docs/media/tensorlift-draft.mp4](docs/media/tensorlift-draft.mp4)).

> Status: **v0.1, hackathon prototype** (2026 Bittensor Global Hackathon, Developer Tools &
> Infrastructure track). `scan` works today; `apply` (automatic rewrites) and `verify` are next, see
> the roadmap.

## Quick start

```bash
pip install git+https://github.com/tb91117/tensorlift   # Python 3.10+, no dependencies on 3.11+
tensorlift scan path/to/your-subnet
```

or without installing:

```bash
uvx --from git+https://github.com/tb91117/tensorlift tensorlift scan .
pipx run --spec git+https://github.com/tb91117/tensorlift tensorlift scan .
```

From a clone, no install at all: `PYTHONPATH=src python -m tensorlift scan path/to/subnet`.

## What a scan looks like

On the synthetic v10 subnet in [`tests/fixtures/legacy_subnet`](tests/fixtures/legacy_subnet):

```text
$ tensorlift scan tests/fixtures/legacy_subnet
tensorlift 0.1.0: bittensor v10 -> v11 scan of tests/fixtures/legacy_subnet
9 files scanned (4 Python), 70 findings in 9 files
  rewrite: 46   review: 19   redesign: 5
  code: 40   tests: 2   deps: 5   scripts: 19   docs: 4

Top rules
      6  review    TL086                    Launch flag that the v10 SDK parsed for you (bt.config)
      5  rewrite   TL011                    bt.logging is gone
      5  rewrite   TL070                    btcli wallet flag renamed
      4  rewrite   TL031                    config= construction is gone
      4  rewrite   TL050                    bittensor pinned below 11
      3  redesign  TL010                    The miner/validator networking stack (Axon, Dendrite, Synapse) is gone
      ...

Findings
  neurons/validator.py:33  rewrite  TLS.get_current_block  self.subtensor.get_current_block
      v11: `sub.block` (blocking) / `await client.block()`
  neurons/validator.py:37  rewrite  TLM.S  self.metagraph.S
      v11: [n.total_stake for n in mg]
  neurons/validator.py:40  review  TL041  65535
      v11: pass floats to `bt.SetWeights`; v11 reads return weights and bonds normalized to 0..1
  neurons/validator.py:51  review  TL040  self.subtensor.set_weights(...)
      v11: `bt.SetWeights(netuid=..., weights=..., version_key=<the subnet's required key>)`
  ...
```

The same subnet rewritten for v11 ([`tests/fixtures/migrated_subnet`](tests/fixtures/migrated_subnet))
scans clean, and that is a test.

## Real subnets

`scripts/evidence.py` scans public subnet repos at pinned commits in CI (read-only: no forks, issues or
pull requests). First run, December 18 ([docs/evidence.md](docs/evidence.md)):

| Repo | Findings | rewrite | review | redesign | Files with findings |
| --- | ---: | ---: | ---: | ---: | ---: |
| SN13 Data Universe (`bittensor==10.3.0`) | 816 | 767 | 27 | 22 | 51 of 165 |
| SN50 Synth (`bittensor==10.4.1`) | 540 | 353 | 165 | 22 | 46 of 161 |
| SN33 Conversation Genome (`bittensor==10.3.0`) | 545 | 433 | 98 | 14 | 56 of 193 |
| Official subnet template (archived) | 400 | 320 | 62 | 18 | 26 of 50 |

57% of the findings are `bt.logging` calls (one mechanical rewrite); the 76 `redesign` findings show
where the real work is (the Axon/Dendrite/Synapse layer and the mocks), and 21% sit in docs, scripts
and configs that a code-only search would miss.

## Usage

```text
tensorlift scan [PATH] [--format text|md|json|sarif] [-o FILE] [--fail-on none|rewrite|review|redesign]
                [-x GLOB ...] [--min-confidence medium|high] [--link-base URL] [--no-snippets]
tensorlift rules [--format text|md|json]
```

| Goal | Command |
| --- | --- |
| Summary in the terminal | `tensorlift scan .` |
| Full report to share or plan with | `tensorlift scan . --format md -o migration.md` |
| Machine-readable | `tensorlift scan . --format json -o findings.json` |
| GitHub code scanning annotations | `tensorlift scan . --format sarif -o tensorlift.sarif` |
| CI gate: no new v10 API use | `tensorlift scan . --fail-on rewrite` |
| Only the parts that need rebuilding | `tensorlift scan . --fail-on redesign` |
| Skip vendored code or docs | `tensorlift scan . -x 'vendor/*' -x 'docs/*'` |
| Every rule and its v11 replacement | `tensorlift rules --format md` ([docs/rules.md](docs/rules.md)) |

Exit codes: `0` done, `1` findings at or above `--fail-on`, `2` usage error.

To accept a finding on purpose, add `# tensorlift: ignore` (or `# tensorlift: ignore[TL011]`) to the line.

### In GitHub Actions

```yaml
- uses: actions/setup-python@v5
  with:
    python-version: "3.12"
- run: pip install git+https://github.com/tb91117/tensorlift
- run: tensorlift scan . --format sarif -o tensorlift.sarif
- uses: github/codeql-action/upload-sarif@v3
  with:
    sarif_file: tensorlift.sarif
```

A packaged action and a pre-commit hook are on the roadmap.

## What it checks

337 rules ([docs/rules.md](docs/rules.md)):

| Area | Examples |
| --- | --- |
| `Subtensor` methods (227 rules) | `get_balance`, `get_current_block`, `get_uid_for_hotkey_on_subnet`, `metagraph`, `set_weights`, `add_stake`, `burned_register`, `query_subtensor`, `substrate`, ... |
| Metagraph arrays (52) | `mg.S`, `mg.W`, `mg.uids`, `mg.axons`, `mg.n`, `mg.sync()`, `mg.save()` |
| Removed top-level names | `bt.axon`, `bt.dendrite`, `bt.Synapse`, `bt.logging`, `bt.config(...)`, `bt.MockSubtensor`, `bt.AsyncSubtensor`, typed exceptions |
| Imports | `bittensor.core.*`, `bittensor.utils.*` (incl. `weight_utils`), `bittensor_wallet`, `bittensor_cli` |
| Keyword arguments | `config=`, `mock=True`, `raise_error=`, `safe_staking=` / `rate_tolerance=`, `mev_protection=` |
| Silent behaviour changes | u16 weight math, `set_weights` without `version_key` (now defaults to 0), `Balance.tao` on alpha, `from_tao(x, netuid)`, `InsufficientBalance`, manual commit/reveal |
| Requirements | `bittensor<11` / `==10.x` / `~=10` pins, open ranges that will pull v11, `bittensor-cli`, `bittensor-wallet`, `bittensor[torch]` |
| Scripts and docs | `btcli` flags (`--wallet.name`, `--no-prompt`, `--json-output`, ...), moved or removed commands, launch flags the v10 SDK parsed for you, renamed environment variables |

### How the rules are built

- **From the official guide.** `scripts/parse_guide.py` reads every table row of the guide
  (`docs/migration.mdx` in [RaoFoundation/subtensor](https://github.com/RaoFoundation/subtensor), 200 rows)
  into `src/tensorlift/data/guide.json`. Each `Subtensor`-method finding quotes its row's v11 cell and
  links to its section. 96 of the 102 method rows are matched automatically; the other six are prose
  rows ("crowdloan methods", "identity via extrinsics").
- **From the SDK source.** `scripts/snapshot_api.py` reads the public API of bittensor 9.12.2, 10.5.0
  and 11.3.14 with `ast` into `src/tensorlift/data/api.json`. A v10 method that is gone in v11 but not
  in the guide's tables still gets a finding (76 such methods, e.g. `subtensor.substrate`).
- **By hand** for what tables cannot express: imports, keyword arguments, silent traps, pins, env vars
  and `btcli` usage (`src/tensorlift/data/rules.toml`, 56 rules).

`python scripts/parse_guide.py --check` reports any drift between the stored rows and the live guide.

### How the Python scan works

Pure `ast` analysis, nothing imported or executed. tensorlift works out which names refer to the
`bittensor` module, to a `Subtensor` client and to a metagraph: from imports, constructor calls
(`bt.subtensor(...)`, `Subtensor(...)`, `await bt.async_subtensor(...)`), annotations
(`chain: bt.Subtensor`) and naming conventions (`self.subtensor`, `self.metagraph`). `self.config.subtensor.*`
is recognized as configuration, not a client. A removed method called on a receiver it cannot identify
is reported only if the name is distinctive (`get_uid_for_hotkey_on_subnet`), and marked
**medium confidence**; `--min-confidence high` drops those.

## Limits (v0.1)

- It finds and explains; it does not rewrite yet (`apply` is next).
- Receiver detection is heuristic: a client stored under an unusual name and passed through several
  layers can be missed, and a method of your own that shares a removed SDK name on an object called
  `*subtensor*` will be reported.
- Shell parsing is line-based (with `\` continuations); unusual quoting can hide a flag.
- Real `.env` files are never read; only `.env.example`-style templates are.

## Roadmap

| When | What |
| --- | --- |
| v0.1 (now) | `scan`: 337 rules from the guide and the SDK source; text, Markdown, JSON, SARIF; CI gate |
| v0.2 | `apply`: format-preserving rewrites of the `rewrite` class (pins, imports, reads to typed namespaces, transactions to intents, `bt.logging`, env vars, btcli flags) with a diff before writing; an argparse shim that keeps operators' old `--wallet.name` style flags working |
| v0.3 | `traps` report with fix-it hints; GitHub Action and pre-commit hook; evidence on 10-15 subnets |
| v0.4 | `net`: generate a FastAPI server and httpx client with `bt.http_auth` signing from `Synapse` classes; `verify`: the same reads through v10 and v11 at one block, compared |

## Development

```bash
python -m pip install -e ".[dev]"
pytest -q
ruff check . && ruff format --check .
python scripts/parse_guide.py --check     # has the official guide changed?
```

## Hackathon disclosure

tensorlift was started for the 2026 Bittensor Global Hackathon (HackQuest); all code in this repository
was written during the hackathon. It is not affiliated with the Opentensor Foundation or RaoFoundation.

## License

Apache-2.0. The guide rows and API lists in `src/tensorlift/data/` are derived from Apache-2.0 sources;
see [NOTICE](NOTICE).
