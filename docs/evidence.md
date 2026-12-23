# Evidence: tensorlift on real subnets

Run on 2026-12-23 with tensorlift 0.2.0 by `python scripts/evidence.py --out reports --apply`, which the
[`evidence` workflow](../.github/workflows/evidence.yml) runs on every change to the rules or the
rewriters. Each repo is fetched read-only at one pinned commit, scanned, then rewritten **in a temporary
copy** with `tensorlift apply --write`, scanned again, and planned a second time. Nothing was forked,
opened or sent to any project, and the reports keep counts and line links, not their code. The per-file
reports (Markdown and JSON, with line links into each upstream repo) are the workflow's
`evidence-reports` artifact.

The repos: three live subnets that still pin bittensor 10 on their default branch, and the official
subnet template that many subnets started from (archived in July 2026, never migrated).

## Scan

| Repo | Subnet | Files scanned | Findings | rewrite | review | redesign | Silent changes | Files with findings | Old pins found |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| [macrocosm-os/data-universe](https://github.com/macrocosm-os/data-universe/tree/45adf5a142a19194b30f438f26bb050812911a3e) | SN13 Data Universe | 165 | 816 | 767 | 27 | 22 | 13 | 51 | `bittensor==10.3.0` |
| [synthdataco/synth-subnet](https://github.com/synthdataco/synth-subnet/tree/769abfd8e9041480647e48cfe09e27d53cbc2782) | SN50 Synth | 161 | 540 | 353 | 165 | 22 | 135 | 46 | `bittensor==10.4.1`, `bittensor-cli==9.22.3` |
| [afterpartyai/bittensor-conversation-genome-project](https://github.com/afterpartyai/bittensor-conversation-genome-project/tree/65f0275ff67c40c0291f0deb6539e5bfdc799f7f) | SN33 Conversation Genome | 193 | 545 | 433 | 98 | 14 | 83 | 56 | `bittensor==10.3.0` (and `6.6.0` in a frozen list) |
| [RaoFoundation/bittensor-subnet-template](https://github.com/RaoFoundation/bittensor-subnet-template/tree/539b77c30d60dea236ab1c48a3bde7f495caf516) | official subnet template | 50 | 390 | 320 | 52 | 18 | 36 | 26 | none (installs whatever is current) |
| **Total** | | **569** | **2,291** | **1,873** | **342** | **76** | **267** | **179** | |

The first run (December 18, tensorlift 0.1.0) found 2,301. The difference is 10 launch flags in the
template (`--neuron.*` and the like) that the template defines in its own argparse: 0.2.0 no longer
reports a flag the project defines itself.

### What the findings are

| Group | data-universe | synth-subnet | conversation-genome | subnet-template |
| --- | ---: | ---: | ---: | ---: |
| `bt.logging` calls | 699 | 206 | 270 | 146 |
| Metagraph arrays (`mg.S`, `mg.n`, `mg.axons`, `mg.uids`, ...) | 21 | 42 | 83 | 38 |
| `Subtensor` methods | 27 | 22 | 24 | 19 |
| Networking stack (`bt.axon`, `bt.dendrite`, `bt.Synapse`) | 22 | 21 | 10 | 17 |
| `btcli` flags and commands in scripts and docs | 0 | 63 | 50 | 112 |
| Launch flags the v10 SDK parsed (`--wallet.name`, `--logging.debug`, `--axon.port`, ...) | 12 | 118 | 78 | 32 |
| Silent changes (all kinds, launch flags included) | 13 | 135 | 83 | 36 |
| Requirement pins | 1 | 2 | 3 | 0 |

`Subtensor` methods in use, per repo:

- **data-universe**: `get_block_hash`, `get_commitment`, `get_current_block`, `get_uid_for_hotkey_on_subnet`,
  `is_hotkey_registered`, `metagraph`, `query_subtensor`, `set_commitment`, `set_weights`
- **synth-subnet**: `compose_call`, `get_balance`, `get_current_block`, `get_extrinsic_fee`, `get_hotkey_owner`,
  `get_neuron_for_pubkey_and_subnet`, `get_uid_for_hotkey_on_subnet`, `is_hotkey_registered`, `max_weight_limit`,
  `metagraph`, `min_allowed_weights`, `recycle`, `set_weights`, `sign_and_send_extrinsic`, `substrate`
- **conversation-genome**: `get_current_block`, `get_uid_for_hotkey_on_subnet`, `is_hotkey_registered`, `metagraph`,
  `neurons`, `query_subtensor`, `serve_axon`, `set_weights`, `subnet_exists`, `substrate`
- **subnet-template**: `get_current_block`, `is_hotkey_registered`, `max_weight_limit`, `metagraph`,
  `min_allowed_weights`, `neurons`, `serve_axon`, `set_weights`, `subnet_exists`

## Apply

| Repo | Rewrites | Files changed | `bt_compat.py` written to | Findings before | after | Resolved | Second run changes | Unparsable files |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| data-universe | 732 | 43 | `common/`, `dynamic_desirability/`, `tests/` | 816 | 70 | 91% | 0 | 0 |
| synth-subnet | 292 | 36 | `synth/` | 540 | 128 | 76% | 0 | 0 |
| conversation-genome | 352 | 44 | `conversationgenome/` | 545 | 113 | 79% | 0 | 0 |
| subnet-template | 293 | 21 | `template/`, `docs/stream_tutorial/` | 390 | 62 | 84% | 0 | 0 |
| **Total** | **1,669** | **144** | | **2,291** | **373** | **84%** | **0** | **0** |

Rewrites by category:

| Category | data-universe | synth-subnet | conversation-genome | subnet-template |
| --- | ---: | ---: | ---: | ---: |
| `logging` (`bt.logging` calls to standard `logging`) | 684 | 188 | 261 | 138 |
| `btcli` (flags and moved commands) | 0 | 62 | 50 | 112 |
| `reads` (`Subtensor` reads, `metagraph.n`) | 12 | 20 | 21 | 23 |
| `shim` (`bt.config`, `add_args`, `config=` constructors, logging setup) | 31 | 15 | 16 | 20 |
| `renames` (module paths, `bittensor_wallet`, ...) | 4 | 5 | 0 | 0 |
| `deps` (pins, superseded packages) | 1 | 2 | 3 | 0 |
| `env` (renamed environment variables) | 0 | 0 | 1 | 0 |

What is left after `apply` (373 findings): 76 `redesign` findings untouched by design (the
Axon/Dendrite/Synapse layer and the mocks), metagraph arrays that became per-neuron records
(`mg.S`, `mg.axons`, `mg.uids`, ...), transactions other than `set_weights`, and calls `apply` will not
guess at. Where it saw a case and chose not to rewrite it, it says why; in these repos: 12 uses of
`metagraph.n` as a tensor (`mg.n.item()` is rewritten, `mg.n[...]` and `mg.n.tolist()` are not), 4
`set_weights` results unpacked as a `(success, message)` tuple (v11 returns an `ExtrinsicResult`), and
one log call whose prefix argument it could not turn into a format string.

## What this shows

- **Most findings are cheap, and now they are done for you.** 58% of all findings (1,321 of 2,291) are
  `bt.logging` calls. With `btcli` flags, `Subtensor` reads, pins and the config machinery, `apply` resolves
  84% of the findings across the four repos (76% to 91% per repo), and the result still parses and is
  stable on a second run.
- **What remains is the real work.** The 76 `redesign` findings sit in 8 to 12 files per repo: the
  networking layer and the mocks. A maintainer sees that split before starting.
- **Code-only search misses a fifth of the work.** 485 findings (21%) are in docs, scripts, configs and
  dependency files: `btcli` flags renamed in v11 and launch flags such as `--wallet.name` that only worked
  because the v10 SDK parsed them for the subnet's own scripts. `apply` keeps those launch flags working
  through the generated `bt_compat` module instead of asking every operator to change their commands.
- **The silent changes are there.** u16 weight scaling (`U16_MAX = 65535` in copied `weight_utils.py`),
  `max_weight_limit` read as a 0..1 float, and `set_weights` calls without `version_key` all keep running
  under v11 and then compute wrong values or send version 0. `tensorlift traps` lists them per repo.
- **The template never moved.** 390 findings in 26 of its 50 files, so every subnet started from it
  inherits them.

## Precision

Samples of every rule hit in these reports were checked by hand against the upstream source, and so
were samples of every kind of rewrite in the `apply` diffs of all four repos. The first scan run (commit `7f52bb4`)
had one false-positive class: the word "Bittensor" in a `setup.py` description was read as an unpinned
requirement. Commit `8e964e7` fixed it and added tests. Findings marked **medium confidence** (a removed
method name on a receiver tensorlift could not identify, or a u16 constant) are 17 of 2,291;
`--min-confidence high` drops them, and `apply` never rewrites them.
