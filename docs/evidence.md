# Evidence: tensorlift on real subnets

Run on 2026-12-18 with tensorlift 0.1.0 (commit `8e964e7`) by the
[`evidence` workflow](../.github/workflows/evidence.yml). Each repo was fetched read-only at one pinned
commit and scanned; nothing was forked, opened or sent to any project. The per-file reports (Markdown and
JSON, with line links into each upstream repo) are the workflow's `evidence-reports` artifact. To
reproduce: `python scripts/evidence.py --out reports`.

The repos: three live subnets that still pin bittensor 10 on their default branch, and the official
subnet template that many subnets started from (archived in July 2026, never migrated).

| Repo | Subnet | Files scanned | Findings | rewrite | review | redesign | Files with findings | Old pins found |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| [macrocosm-os/data-universe](https://github.com/macrocosm-os/data-universe/tree/45adf5a142a19194b30f438f26bb050812911a3e) | SN13 Data Universe | 165 | 816 | 767 | 27 | 22 | 51 | `bittensor==10.3.0` |
| [synthdataco/synth-subnet](https://github.com/synthdataco/synth-subnet/tree/769abfd8e9041480647e48cfe09e27d53cbc2782) | SN50 Synth | 161 | 540 | 353 | 165 | 22 | 46 | `bittensor==10.4.1`, `bittensor-cli==9.22.3` |
| [afterpartyai/bittensor-conversation-genome-project](https://github.com/afterpartyai/bittensor-conversation-genome-project/tree/65f0275ff67c40c0291f0deb6539e5bfdc799f7f) | SN33 Conversation Genome | 193 | 545 | 433 | 98 | 14 | 56 | `bittensor==10.3.0` (and `6.6.0` in a frozen list) |
| [RaoFoundation/bittensor-subnet-template](https://github.com/RaoFoundation/bittensor-subnet-template/tree/539b77c30d60dea236ab1c48a3bde7f495caf516) | official subnet template | 50 | 400 | 320 | 62 | 18 | 26 | none (installs whatever is current) |
| **Total** | | **569** | **2,301** | **1,873** | **352** | **76** | **179** | |

## What the findings are

| Group | data-universe | synth-subnet | conversation-genome | subnet-template |
| --- | ---: | ---: | ---: | ---: |
| `bt.logging` calls | 699 | 206 | 270 | 146 |
| Metagraph arrays (`mg.S`, `mg.n`, `mg.axons`, `mg.uids`, ...) | 21 | 42 | 83 | 38 |
| `Subtensor` methods | 27 | 22 | 24 | 19 |
| Networking stack (`bt.axon`, `bt.dendrite`, `bt.Synapse`) | 22 | 21 | 10 | 17 |
| `btcli` flags and commands in scripts and docs | 0 | 63 | 50 | 112 |
| Launch flags the v10 SDK parsed (`--wallet.name`, `--logging.debug`, `--axon.port`, ...) | 12 | 118 | 78 | 42 |
| Silent traps (u16 weight math, `Balance.tao`, `set_weights` without `version_key`, ...) | 1 | 11 | 3 | 3 |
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

## What this shows

- **Most findings are cheap; a few are not.** 57% of all findings (1,321 of 2,301) are `bt.logging`
  calls, one mechanical rewrite to standard `logging`. The 76 `redesign` findings sit in 8 to 12 files
  per repo: that is the Axon/Dendrite/Synapse layer and the mocks, the real work of a v11 migration. A
  maintainer can see that split before starting.
- **Code-only search misses a fifth of the work.** 489 findings (21%) are in docs, scripts and
  configs: `btcli` flags renamed in v11 and launch flags such as `--wallet.name` that only worked
  because the v10 SDK parsed them for the subnet's own scripts.
- **The silent traps are there.** u16 weight scaling (`U16_MAX = 65535` in copied `weight_utils.py`),
  `.tao` on balances and `set_weights` calls without `version_key` all compile fine under v11 and
  then compute wrong values or send version 0.
- **The template never moved.** 400 findings in 26 of its 50 files, so every subnet started from it
  inherits them.

## Precision

Samples of every rule hit in these reports were checked by hand against the upstream source. The first
run (commit `7f52bb4`) had one false-positive class: the word "Bittensor" in a `setup.py` description was
read as an unpinned requirement. Commit `8e964e7` fixed it (package names now match in lower case and a
quoted requirement must be the whole string) and added tests; the numbers above are from the fixed run.
Findings marked **medium confidence** (a removed method name on a receiver tensorlift could not identify,
or a u16 constant) were 17 of 2,301; `--min-confidence high` drops them.
