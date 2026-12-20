# hao P2 design: cross-machine status and member snapshots (aggregated by project name)

> Status: **proposal under review, not implemented** (revised 2026-12-05). This file contains only orion's proposal and acceptance criteria for user review; after approval, split into cards for implementation.
> Goal: online/offline member snapshots (aggregated across machines by workspace name), `status --machine`, and a cross-machine management guide.
> Hard convention: on the local and remote machines, **the same workspace name means the same project group**; members are aggregated across machines by project name.

## Proposal and acceptance criteria

### 1. Online/offline member snapshots and cross-machine project aggregation (computed live, not stored)

- **Two-dimensional keys**: **aggregation key = `workspace name` (project name)**, treating local and remote workspaces with the same name as one project group; **isolation key = `(machine, pane_id)`** (local is `None`/displayed as `"local"`, remote is the profile name), preventing same-named `w1:p1` on different machines from joining by mistake.
- **Shared presence predicate `_member_presence(label, ag)`**: derive `expected` from `HAO_LABEL_RE`, compare against same-machine `ag` (`st = ag.get("agent_status")`): `ag is None` or `st in ("exited", "closed")` → `offline`; active and (`expected is None` or `ag.get("name") == expected`) → `online`; active and `expected` non-empty but `ag.get("name") != expected` → `unadopted`.
- **CLI extension (backward-compatible)**:
  - `hao list [WORKSPACE] [--workspace W] [--machine M] [--status] [--all-machines] [--project NAME] [--json]`: with no new flags, keeps 1 hop and byte-identical output; `--machine` and `--all-machines` are mutually exclusive (exit 2).
  - Single-machine `--status`: adds 1 `agent list` call (local **2 hops**, explicit `--machine` **3 hops** including precheck), joined by `(machine, pane_id)`, each entry gains `presence`/`agent_status`/`agent_name`; an `agent list` failure reports via `herdr_error_rc(..., 8)`.
  - Cross-machine aggregation `--all-machines` (optional `--project NAME`, defaulting to the `workspace name` for local `HERDR_WORKSPACE_ID`): first run local `herdr machine list --json` once to take only `enabled` profiles, then use stdlib `ThreadPoolExecutor` to query local + each remote **concurrently**. Each machine short-circuits at two levels: ① `workspace list` matches `name == project` (if none, **stop at 1 hop**); ② `pane list --workspace <ws_id>` filters `hao-` panes (if none, **stop at 2 hops**); ③ if `--status`, query `agent list` (at most **3 hops**, skipping the redundant `machine status` precheck). An unreachable machine does not block the global result and is recorded in `unreachable` (stderr warning; exit 8 only if all fail).
  - Output format: `--all-machines` JSON is `{"project": str, "panes": [{"project", "machine", "workspace_id", "pane_id", "label", "role", "tier", "agent", "agent_name"?, "agent_status"?, "presence"?, "cwd"}], "unreachable": [{"machine", "error", "exit"}]}`; text columns are `project machine pane_id label role tier [presence agent_status]`.
- **`hao status`**: reuses existing `agent get` + `pane get` (**0 extra round trips**); JSON gains `"presence"` and `"machine"` (local is `"local"`), and `--text` appends `presence`. Everything is computed in memory with zero disk writes.

### 2. `status --machine` and cross-machine isolation

- **CLI and pass-through** (`cmd_status(target, text_mode=False, machine=None)`, `build_parser` around line 2234): add `--machine` to `status` (reusing `main()` `_machine_preflight`, exit 7/8); when `machine` is non-empty and `target` is omitted, return `fail(2, "target required when --machine is set")`; cross-machine round trips: pane id **3 hops**, label **4 hops**, agent name **5 hops**; the `next` and text hint for `suspected_missing_done` include `--machine <m>`.
- **Skip local `ps`**: when `machine` is non-empty, `cmd_status:1671,1691` skips `pane_processes`/`pane_waiters` (returns empty); `cmd_stop:1204` likewise skips `pane_processes` (`procs = []`).
- **Ledger filtered by `(machine, target)`**: `Ledger.running_for`/`cancelled_for` (`ledger.py:162–202`) and `_status_tasks` (`hao:1591`) filter by `(rec.get("machine") or None) == (machine or None)` (compatible with old records lacking the `machine` key); `cmd_ask:832`, `cmd_stop:1223`, and `cmd_status:1701` pass `machine` through; `cmd_done` stays `None`.

### 3. Cross-machine management guide

- Add `hao/references/remote.md` (about 50 lines): ① convention "same-named workspace across machines = same project group"; ② prerequisites (remote runs compatible `herdr server`, a human runs `herdr machine add` and SSH authentication, `hao doctor --machine <m>` self-check); ③ use `herdr --machine <m>` to create same-named workspace/pane and `agent start`; ④ manage via `hao list --all-machines --status`/`status --machine`/`say --machine`; ⑤ limits — cross-machine `ask`/`wait` use only `--text-only`, `status --machine` does not report remote processes, and **this machine has no remote profile, so it is stub-verified only**.
- Extend the existing lines of `hao/README.md` inline with `--status`/`--all-machines`/`--project`/`--machine` and a `remote.md` reference (keep ≤ 200 lines); sync schema in `SKILL.md` and `protocol.md` and update the risk at `protocol.md:52`.

### Acceptance criteria

1. **P2-1 snapshots and cross-machine project aggregation (machine-checked)**: single-machine `list --status` (2 hops) and no new flags (1 hop, byte-identical) work; `list --all-machines --status` aggregates local + multiple remotes by `workspace name` (including same-named `w1:p1` on different machines) and marks `machine`/`presence` correctly; no same-named workspace short-circuits at 1 hop, no `hao-` panes at 2 hops; an unreachable remote degrades into `unreachable`; passing both `--machine` and `--all-machines` exits 2; zero disk writes; `status` returns `presence` (0 extra round trips).
   Command: `cd /Users/spoon/Code/.worktrees/skill-vault-p2/tests/hao && python3 -m unittest test_presence_and_status_machine -v`
2. **P2-2 `status --machine` (machine-checked)**: pass-through `machine` (3/4/5 hops), unknown exits 7, unreachable exits 8, omitted target (with `HERDR_PANE_ID` set) exits 2, `next` includes `--machine`; included in `test_presence_and_status_machine.py`.
3. **P2-3 cross-machine `ps` skip and ledger isolation (machine-checked)**: `status`/`stop --machine` do not call local `pane_processes`/`pane_waiters`; `running_for`/`cancelled_for`/`_status_tasks`/`cmd_ask`/`cmd_stop` isolate local and remote `w1:p1` by `(machine, target)`; included in `test_presence_and_status_machine.py`.
4. **P2-4 full regression and doc guards (machine-checked)**: full unit tests, offline `PATH`, `test_doc_commands`, `test_phase_d9`, coverage ≥93%, and `hao/README.md` ≤200 lines all pass.
   Command: `cd /Users/spoon/Code/.worktrees/skill-vault-p2/tests/hao && python3 -m unittest discover -s . -p 'test_*.py' < /dev/null && python3 -m unittest test_doc_commands test_phase_d9 && wc -l /Users/spoon/Code/.worktrees/skill-vault-p2/hao/README.md`
5. **P2-5 cross-machine doc check (manual)**: `remote.md`/`protocol.md`/`README.md`/`SKILL.md` match the implementation and state the same-named workspace convention, `ask/wait` limits, and "stub-verified only".

### Risks

1. **Stub-verified only, no real-machine regression**: local `herdr machine list --json` is empty, and real remote `workspace list`/`machine list --json` field names and latency are untested; support both `id`/`workspace_id` and `label`/`id`, and add smoke tests once a remote machine is available.
2. **Slow-machine tail and the `README.md` 200-line cap**: concurrent traversal is bounded in the worst case by `HERDR_TIMEOUT_DEFAULT` (20s); a single machine's timeout must degrade into `unreachable`; the 4 new flags must be added inline to `hao/README.md` to keep ≤200 lines.

### Not doing

- No persisted snapshot/cache file, no background polling or event subscription (P4 rejected).
- No cross-machine `file` mode/`done`/`--wake` completion channel, and no fully automatic remote team formation/provisioning (belongs to P3's separate thin skill).
- Do not probe the remote process tree over SSH (`status --machine`'s `processes`/`waiters` stay empty).
