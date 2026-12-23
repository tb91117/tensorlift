# tensorlift

**Upgrade a Bittensor subnet from SDK v9/v10 to v11: find every change, make the mechanical ones
automatically, and flag the silent ones.**

Bittensor 11 is not a rename. The `Subtensor` class and its ~165 methods are gone, `bt.axon` /
`bt.dendrite` / `bt.Synapse` are gone, `bt.config` and `bt.logging` are gone, the metagraph lost its
arrays, weights became 0..1 floats, and `btcli` changed its flags. Most large subnets still pin
bittensor 10, and one public migration pull request touches 90 files.

| Command | What it does |
| --- | --- |
| `tensorlift scan PATH` | Reads the repo (Python, requirements, `pyproject.toml`, Dockerfiles, shell scripts, pm2 and systemd configs, Markdown) and reports every use of the old SDK: file and line, what changed, **what to write in v11**, a link to the exact section of the [official migration guide](https://bittensor.com/docs/migration), and an action class: `rewrite` (mechanical), `review` (a behaviour or unit change) or `redesign` (no v11 equivalent, e.g. Axon/Dendrite). |
| `tensorlift apply PATH` | Makes the mechanical changes for you, format-preserving, and shows the diff first. On four real subnet repos it resolves **84% of the findings** (1,918 of 2,291), and every rewritten file still parses. |
| `tensorlift traps PATH` | Lists only the **silent** changes: code that keeps running on v11 without an error but does something different (u16 weight math, `version_key` now 0, slippage bounds, renamed env vars that are now ignored, ...). |

It needs no GPU, no TAO, no wallet, no network access and no bittensor install: it reads code and never
runs it. It works on Windows too (bittensor 11 itself does not).

Demo and pitch video (first draft, 91 s): [tb91117.github.io/tensorlift](https://tb91117.github.io/tensorlift/)
(file: [docs/media/tensorlift-draft.mp4](docs/media/tensorlift-draft.mp4)).

> Status: **v0.2, hackathon prototype** (2026 Bittensor Global Hackathon, Developer Tools &
> Infrastructure track). `scan`, `apply` and `traps` work today; see the roadmap for what is next.

## Quick start

```bash
pip install git+https://github.com/tb91117/tensorlift   # Python 3.10+, no dependencies on 3.11+
cd path/to/your-subnet
tensorlift scan .                 # what must change
tensorlift apply . --diff         # what tensorlift would rewrite (writes nothing)
tensorlift apply . --write        # make the mechanical rewrites; review them with git diff
tensorlift traps .                # the silent behaviour changes a person must check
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
tensorlift 0.2.0: bittensor v10 -> v11 scan of tests/fixtures/legacy_subnet
9 files scanned (4 Python), 70 findings in 9 files
  rewrite: 46   review: 19   redesign: 5
  code: 40   tests: 2   deps: 5   scripts: 19   docs: 4

Top rules
      6  review    TL086                    Launch flag that the v10 SDK parsed for you (bt.config) (silent)
      5  rewrite   TL011                    bt.logging is gone
      5  rewrite   TL070                    btcli wallet flag renamed
      4  rewrite   TL031                    config= construction is gone
      ...

Silent changes: 12 findings in 7 rules run without an error on v11 but behave differently; `tensorlift traps` lists them.

Findings
  neurons/validator.py:33  rewrite  TLS.get_current_block  self.subtensor.get_current_block
      v11: `sub.block` (blocking) / `await client.block()`
  neurons/validator.py:40  review  TL041  65535
      v11: pass floats to `bt.SetWeights`; v11 reads return weights and bonds normalized to 0..1
  ...
```

The same subnet rewritten for v11 by hand ([`tests/fixtures/migrated_subnet`](tests/fixtures/migrated_subnet))
scans clean, and that is a test.

## `apply`: the mechanical part, done for you

```text
$ tensorlift apply tests/fixtures/legacy_subnet
tensorlift 0.2.0: apply on tests/fixtures/legacy_subnet
41 rewrites in 8 files to change, 1 new: neurons/bt_compat.py
findings: 70 before, 22 after (48 resolved)
...
Not rewritten, and why
      1  TLS.set_weights          no version_key: v10 sent the SDK version number, bt.SetWeights sends 0. Pass your subnet's key, then rewrite

Dry run: nothing was written. --diff shows the changes, --write makes them.
```

```diff
-    bt.subtensor.add_args(parser)
-    bt.wallet.add_args(parser)
-    return bt.config(parser)
+    bt_compat.add_subtensor_args(parser)
+    bt_compat.add_wallet_args(parser)
+    return bt_compat.config(parser)
 ...
-        self.metagraph = self.subtensor.metagraph(self.config.netuid)
-        self.scores = np.zeros(self.metagraph.n, dtype=np.float32)
+        self.metagraph = self.subtensor.subnets.metagraph(self.config.netuid)
+        self.scores = np.zeros(len(self.metagraph), dtype=np.float32)
 ...
-        block = self.subtensor.get_current_block()
-        uid = self.subtensor.get_uid_for_hotkey_on_subnet(self.wallet.hotkey.ss58_address, self.config.netuid)
+        block = self.subtensor.block
+        uid = self.subtensor.neurons.uid(self.wallet.hotkey.ss58_address, self.config.netuid)
 ...
-        bt.logging.info(f"block {block} uid {uid} stake {stake} responses {len(responses)}")
+        logging.info(f"block {block} uid {uid} stake {stake} responses {len(responses)}")
```

What it rewrites (each category can be chosen with `--only` or left out with `--skip`):

| Category | Rewrites |
| --- | --- |
| `logging` | `bt.logging.info/debug/warning/error/...` to the standard `logging` module (`success` to `info`, `trace` to `debug`). A call with a prefix argument becomes the exact text v10 logged: `bt.logging.info("scores", s)` becomes `logging.info("%s - scores", s)`. |
| `shim` | `bt.config(parser)`, `bt.<X>.add_args(parser)`, `bt.Config`, `bt.subtensor(config=...)`, `bt.wallet(config=...)` and `bt.logging`'s configuration calls, to a generated `bt_compat` module (below). |
| `reads` | `Subtensor` reads with a one-to-one v11 read: `get_current_block()` to `.block`, `get_balance` to `balances.get`, `get_uid_for_hotkey_on_subnet` to `neurons.uid`, `metagraph(netuid)` to `subnets.metagraph(netuid)`, `is_hotkey_registered(...)` to `neurons.uid(...) is not None`, hyperparameters, epochs, ...; `metagraph.n` to `len(metagraph)`. |
| `weights` | `set_weights(...)` with an explicit `version_key` to `client.execute(bt.SetWeights(...), wallet, ...)`, with v10's waiting defaults written out so behaviour does not change. |
| `renames` | `bittensor_wallet` imports, v10 module paths (`bittensor.core.subtensor`, `bittensor.utils.balance`, ...), `AsyncSubtensor` in `async with`, `ExtrinsicResponse`, `Balance.from_float`. |
| `deps` | `bittensor` pins to `bittensor>=11,<12` (extras kept); `bittensor-cli` and `bittensor-wallet` removed (bittensor 11 ships both), in requirements files, `pyproject.toml`, `Pipfile`, `setup.py`, `setup.cfg`, conda files and `pip install` lines in Dockerfiles and scripts. |
| `env` | `BT_SUBTENSOR_NETWORK` to `BT_NETWORK`, `BT_WALLET_NAME` to `BT_WALLET` (unless something in the project reads the old name itself). |
| `btcli` | v9 flags (`--wallet.name` to `--wallet`, `--no-prompt` to `--yes`, `--json-output` to `--json`, ...) and moved commands (`subnets start` to `sudo start`, `config add-proxy` to `proxy book add`, `root subscribe`, `sudo set --param`), only inside a `btcli` command. |

How it stays safe:

- **Dry run by default.** Nothing is written without `--write`; `--diff` prints a unified diff and
  `--html FILE` writes a self-contained report with every diff.
- **Exact spans.** Each rewrite replaces exact source spans found with Python's `ast`; every other byte is
  kept, so comments, formatting, CRLF line endings, a UTF-8 BOM and non-ASCII text survive.
- **Only where it is the same behaviour.** A rewrite is made only when the v11 code does what the v10
  code did (or the guide gives it as the direct replacement with the same arguments). Everything else
  stays for a person, with the reason (`set_weights` without `version_key`, `*args`, comments inside a
  call, a lock file, a flag that would collide, ...), and `tensorlift scan` keeps reporting it.
- **Checked before it is written.** Every rewritten Python file must parse, or that file is left as it
  was. The result is scanned again in memory to count what was resolved, and a second `apply` finds
  nothing more to change (tested on every golden case and every evidence repo).
- `# tensorlift: ignore` comments are respected; `--check` exits 1 while anything is left to rewrite (for CI).

### The generated `bt_compat` module

bittensor 11 no longer parses command-line flags, builds `bt.config` objects or configures logging.
Rather than leave every `bt.config(parser)` for a person, `apply` writes one small module,
`bt_compat.py`, into the project and points those calls at it. It is plain argparse and `logging`, about
500 lines, and it is the project's own file afterwards:

- operators' existing commands keep working: `--wallet.name`, `--wallet.hotkey`, `--subtensor.network`,
  `--subtensor.chain_endpoint`, `--logging.debug`, `--logging.trace`, `--logging.record_log`,
  `--axon.port`, `--config FILE`, ... with v10's defaults, read first from the v11 environment variables
  (`BT_NETWORK`, `BT_WALLET`) and then the v10 ones;
- `config(parser)` returns the same nested object (`config.wallet.name`, `config.netuid`, `config.is_set(...)`),
  `wallet(config)` and `subtensor(config)` build the bittensor 11 `Wallet` and `Subtensor`, and
  `setup_logging(config)` maps the `--logging.*` flags onto the standard `logging` module the way v10 did;
- it is placed where each calling file can import it with the imports it already has (the top-level
  package, or next to a root script), the fewest copies that cover every caller (usually one);
  `--shim PATH` chooses the place, `--no-shim` leaves those calls for a person.

The module is tested twice: against a stand-in SDK on every platform, and against the real bittensor 11
from PyPI on Linux (see Tests).

## `traps`: the silent changes

```text
$ tensorlift traps tests/fixtures/legacy_subnet
tensorlift 0.2.0: silent changes in tests/fixtures/legacy_subnet
12 findings run without an error on bittensor 11 but behave differently.

TL086  Launch flag that the v10 SDK parsed for you (bt.config)  (6)
  what happens: A neuron that parses its flags with parse_known_args drops a flag it no longer defines
  without an error: --subtensor.network test would leave it on the default network.
  v11: define the flag in your own argparse (or drop it); the v11 SDK reads nothing from sys.argv
  Dockerfile:4  --axon.port
  ...
```

23 rules are marked silent ([docs/rules.md](docs/rules.md#silent-changes)), each with one sentence on what
happens, restating the migration guide: weight and bond reads now 0..1 floats (code that still divides by
65535 gets values 65535 times too small), `version_key` now 0, the 5% default price bound on staking,
`max_weight_limit` now a raw u16, child and take integers now raw shares, `InsufficientBalance` renamed,
failures returned instead of raised, `set_tempo` a no-op that still charges a fee, renamed environment
variables that are now ignored, and more. Every report marks them too: `(silent)` in text and Markdown,
`"silent": true` in JSON and a `silent-change` tag in SARIF. `tensorlift traps . --fail` exits 1 when
any are found.

## Real subnets

`scripts/evidence.py` runs `scan` and `apply` on public subnet repos at pinned commits in CI (read-only
copies: no forks, issues or pull requests; the reports keep counts, not their code). Run of December 23
([docs/evidence.md](docs/evidence.md)):

| Repo | Findings | rewrite | review | redesign | silent | `apply`: rewrites | findings left | resolved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SN13 Data Universe (`bittensor==10.3.0`) | 816 | 767 | 27 | 22 | 13 | 732 in 43 files | 70 | 91% |
| SN50 Synth (`bittensor==10.4.1`) | 540 | 353 | 165 | 22 | 135 | 292 in 36 files | 128 | 76% |
| SN33 Conversation Genome (`bittensor==10.3.0`) | 545 | 433 | 98 | 14 | 83 | 352 in 44 files | 113 | 79% |
| Official subnet template (archived) | 390 | 320 | 52 | 18 | 36 | 293 in 21 files | 62 | 84% |
| **Total** | **2,291** | **1,873** | **342** | **76** | **267** | **1,669 in 144 files** | **373** | **84%** |

In all four, every rewritten Python file parses and a second `apply` changes nothing. What is left is
mostly the real work: the Axon/Dendrite/Synapse layer and mocks (`redesign`), metagraph arrays that
became per-neuron records, and calls `apply` will not guess at, each with its reason.

## Usage

```text
tensorlift scan  [PATH] [--format text|md|json|sarif|html] [-o FILE] [--fail-on none|rewrite|review|redesign]
                 [-x GLOB ...] [--min-confidence medium|high] [--link-base URL] [--no-snippets]
tensorlift apply [PATH] [--write] [--diff] [--check] [--html FILE] [--only CAT ...] [--skip CAT ...]
                 [--no-shim | --shim PATH] [-x GLOB ...] [--format text|json] [-o FILE]
tensorlift traps [PATH] [--format text|md|json] [-o FILE] [-x GLOB ...] [--fail]
tensorlift rules [--format text|md|json]
```

| Goal | Command |
| --- | --- |
| Summary in the terminal | `tensorlift scan .` |
| Full report to share or plan with | `tensorlift scan . --format md -o migration.md` |
| One page with filters, to open in a browser | `tensorlift scan . --format html -o migration.html` |
| Machine-readable | `tensorlift scan . --format json -o findings.json` |
| GitHub code scanning annotations | `tensorlift scan . --format sarif -o tensorlift.sarif` |
| See the rewrites before making them | `tensorlift apply . --diff` or `tensorlift apply . --html apply.html` |
| Make them | `tensorlift apply . --write` |
| Only some categories | `tensorlift apply . --write --only logging --only deps` |
| Only the silent changes | `tensorlift traps .` |
| CI gate: no new v10 API use | `tensorlift scan . --fail-on rewrite` |
| Only the parts that need rebuilding | `tensorlift scan . --fail-on redesign` |
| Skip vendored code or docs | `tensorlift scan . -x 'vendor/*' -x 'docs/*'` |
| Every rule, its v11 replacement, and which ones `apply` fixes | `tensorlift rules --format md` ([docs/rules.md](docs/rules.md)) |

Exit codes: `0` done, `1` findings at or above `--fail-on` (or, for `apply --check` and `traps --fail`,
something found), `2` usage error.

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

339 rules ([docs/rules.md](docs/rules.md)); `apply` rewrites the mechanical cases of 52 of them:

| Area | Examples |
| --- | --- |
| `Subtensor` methods (227 rules) | `get_balance`, `get_current_block`, `get_uid_for_hotkey_on_subnet`, `metagraph`, `set_weights`, `add_stake`, `burned_register`, `query_subtensor`, `substrate`, ... |
| Metagraph arrays (52) | `mg.S`, `mg.W`, `mg.uids`, `mg.axons`, `mg.n`, `mg.sync()`, `mg.save()` |
| Removed top-level names | `bt.axon`, `bt.dendrite`, `bt.Synapse`, `bt.logging`, `bt.config(...)`, `bt.MockSubtensor`, `bt.AsyncSubtensor`, typed exceptions |
| Imports | `bittensor.core.*`, `bittensor.utils.*` (incl. `weight_utils`), `bittensor_wallet`, `bittensor_cli` |
| Keyword arguments | `config=`, `mock=True`, `raise_error=`, `safe_staking=` / `rate_tolerance=`, `mev_protection=` |
| Behaviour changes | u16 weight math, `set_weights` without `version_key` (now defaults to 0), `Balance.tao` on alpha, `from_tao(x, netuid)`, `InsufficientBalance`, manual commit/reveal, `set_tempo` no-ops, removed network aliases |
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
- **By hand** for what tables cannot express: imports, keyword arguments, silent changes, pins, env vars
  and `btcli` usage (`src/tensorlift/data/rules.toml`, 58 rules, and the `[traps]` sentences).

A weekly workflow ([`drift`](.github/workflows/drift.yml)) re-reads the live guide and fails if its tables
moved away from `guide.json`, and runs the rewrite checks against the newest bittensor 11 on PyPI.

### How the Python scan works

Pure `ast` analysis, nothing imported or executed. tensorlift works out which names refer to the
`bittensor` module, to a `Subtensor` client and to a metagraph: from imports, constructor calls
(`bt.subtensor(...)`, `Subtensor(...)`, `await bt.async_subtensor(...)`), annotations
(`chain: bt.Subtensor`) and naming conventions (`self.subtensor`, `self.metagraph`). `self.config.subtensor.*`
is recognized as configuration, not a client. A removed method called on a receiver it cannot identify
is reported only if the name is distinctive (`get_uid_for_hotkey_on_subnet`), and marked
**medium confidence**; `--min-confidence high` drops those. `apply` rewrites only calls on receivers it
identified.

## Tests

- 99 pytest tests on Linux (Python 3.10 to 3.14), Windows and macOS, and 29 more that need the real SDK.
- **Golden tests**: three synthetic projects (a script layout with logging and reads; a package whose
  config calls need the shim; dependency files, Docker, compose, conda, env templates, btcli scripts and
  docs) with the exact tree `apply` must produce, plus CRLF/BOM/non-ASCII, idempotence and dry-run checks.
- **Against the real SDK**: a CI job installs bittensor 11 from PyPI and checks that every v11 name the
  rewrites write exists (namespaces, `bt.SetWeights` and its arguments, module paths), that the rewritten
  golden projects import, and that `bt_compat` builds real `Wallet` and `Subtensor` objects from v10
  flags. No network access: bittensor 11 clients connect on first use.
- **Evidence**: `scan` and `apply` on the four repos above on every change to the rules or rewriters.

## Limits (v0.2)

- `apply` does the mechanical part. The networking layer (`bt.axon`, `bt.dendrite`, `bt.Synapse`),
  metagraph arrays (`mg.S`, `mg.uids`, ...), transactions other than `set_weights`, and anything it cannot
  prove equivalent stay for a person; `scan` and `traps` say where and why.
- Receiver detection is heuristic: a client stored under an unusual name and passed through several
  layers can be missed, and a method of your own that shares a removed SDK name on an object called
  `*subtensor*` will be reported (but not rewritten unless the receiver was identified).
- Shell parsing is line-based (with `\` continuations); unusual quoting can hide a flag.
- Real `.env` files are never read; only `.env.example`-style templates are.

## Roadmap

| When | What |
| --- | --- |
| v0.1 (Dec 18) | `scan`: 337 rules from the guide and the SDK source; text, Markdown, JSON, SARIF; CI gate |
| v0.2 (now) | `apply` with the generated `bt_compat` module; `traps`; HTML report; golden tests; tests against the real bittensor 11; weekly drift checks |
| v0.3 | GitHub Action and pre-commit hook; evidence on 10-15 subnets |
| v0.4 | `net`: generate a FastAPI server and httpx client with `bt.http_auth` signing from `Synapse` classes; `verify`: the same reads through v10 and v11 at one block, compared |

## Development

```bash
python -m pip install -e ".[dev]"
pytest -q
ruff check . && ruff format --check .
TENSORLIFT_UPDATE_GOLDEN=1 pytest tests/test_golden.py   # after a deliberate rewrite change; review the diff
python scripts/parse_guide.py --check                     # has the official guide changed?
python scripts/evidence.py --out reports --apply          # scan and apply the pinned subnet repos
```

## Hackathon disclosure

tensorlift was started for the 2026 Bittensor Global Hackathon (HackQuest); all code in this repository
was written during the hackathon. It is not affiliated with the Opentensor Foundation or RaoFoundation.

## License

Apache-2.0. The guide rows and API lists in `src/tensorlift/data/` are derived from the Bittensor
documentation and SDK source (Apache-2.0 and MIT); see [NOTICE](NOTICE). The `bt_compat.py` file that
`apply` writes into a project is the project's to use, change and relicense.
