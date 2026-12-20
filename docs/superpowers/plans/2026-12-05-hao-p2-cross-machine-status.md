# hao P2: cross-machine status and member snapshots (2026-12-05)

> Branch `feat/hao-p2-cross-machine-status` (cut from main `e8271af`), worktree `/Users/spoon/Code/.worktrees/skill-vault-p2`. Never push to main, never merge PRs; a human decides merges.
> **Process**: orion writes proposal → submits to user for review → after approval, split into cards for implementation → acceptance → final review → open PR.

## Requirements

- **Goal**: P2 three parts — ① online/offline member snapshots; ② `hao status <target>` supports `--machine`; ③ cross-machine management guide.
- **In scope**: `hao/scripts/hao` (`cmd_status`, `cmd_list`, cross-machine filtering), `hao/scripts/ledger.py` (filter by machine), docs and tests.
- **Out of scope**: P3 (standalone thin skill), P4 (event subscription, rejected); fully automatic remote provisioning.
- **Constraints**: stdlib only; snapshots are **not stored** (compare herdr's `pane list` + `agent list` live at call time, zero residue); behavior byte-identical without `--machine`; reuse existing error codes (unknown machine exit 7, herdr unreachable exit 8).
- **Decided items**:
  - Snapshots compute online/offline/unadopted live when calling `hao list`/`status`; **no snapshot file is written to disk**.
  - `status --machine` exits 2 when target is omitted (prevents mis-sending/mis-querying same-named remote panes), consistent with say.
  - Cross-machine `status`/`stop` skips local `ps` process scans (`pane_processes`/`pane_waiters` are local, meaningless cross-machine); `running_for`/`cancelled_for`/`_status_tasks` filter by `machine` to avoid mixing remote `w1:p1` with local `w1:p1`.
  - This machine stores no remote machine; cross-machine paths can only be stub-verified; docs state this honestly.
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-p2`, branch `feat/hao-p2-cross-machine-status`. Use absolute paths for all reads/writes. **Never touch the main checkout, do not push, do not merge.**

## Collaboration rules

(Do not change after kickoff)

hao invocation: `python3 /Users/spoon/.claude/skills/hao/scripts/hao <command>`. The tech lead also acts as coordinator and communicates directly with the human.

| Position | Name | Pane |
|---|---|---|
| Architect | orion | `w2:pFC` |
| Tech lead and coordinator | quill | `w2:p1` |
| Developer | verse | `w2:p9` |

**Waiting (applies to roles that wait on others)**

1. Dispatch: `python3 /Users/spoon/.claude/skills/hao/scripts/hao ask <peer pane> "<task>" --mode file --max-lines <N> --timeout <T> --json`, record the returned `shortid`.
2. Immediately use Bash tool **background execution** (`run_in_background: true`) to run `hao wait <peer pane> --token <shortid> --mode file --timeout <T> --json`, end this turn, and continue after it returns.
3. When `status` is `done`, the reply is in `tail` (or `summary`). `exit 4` is timeout: run `herdr pane read <peer pane>` to check the screen and decide; **do not immediately redispatch**.
4. Do not wait in the foreground for more than 100 seconds. Do not use `--wake`.

**To the developer**: accept only task cards; change only files on the card; every change starts with a failing test before code; delivery sheet states changes, commands and output, commit hash, unfinished items, uncertainties.

**To the architect**: reply in ≤15 lines, conclusion first. Write the proposal in the "Proposal and acceptance criteria" section (≤80 lines); the reply gives only the file path and a summary.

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

### Non-goals

- No persisted snapshot/cache file, no background polling or event subscription (P4 rejected);
- No cross-machine `file` mode/`done`/`--wake` completion channel, and no fully automatic remote team formation/provisioning (belongs to P3's standalone thin skill);
- Do not probe the remote process tree over SSH (`status --machine`'s `processes`/`waiters` stay empty).

## Task list

By dependency T1 (snapshots and aggregation) → T2 (status --machine and isolation) → T3 (docs).

| ID | Goal | Scope | Acceptance reference | Status | Branch | Rejections |
|---|---|---|---|---|---|---|
| T1 | Online/offline snapshots and cross-machine project aggregation | `hao/scripts/hao` (`_member_presence`, `cmd_list`, `build_parser`), `tests/hao/test_presence_and_status_machine.py` | P2-1 | done | feat/hao-p2-cross-machine-status | 0 |
| T2 | `status --machine` and cross-machine isolation | `hao/scripts/hao` (`cmd_status`, `cmd_stop`, `cmd_ask`), `hao/scripts/ledger.py`, tests | P2-2, P2-3 | done | feat/hao-p2-cross-machine-status | 0 |
| T3 | Cross-machine management guide docs | `hao/references/remote.md`, `hao/README.md`, `hao/SKILL.md`, `hao/references/protocol.md` | P2-4, P2-5 | done | feat/hao-p2-cross-machine-status | 0 |

### Task card T1 — online/offline snapshots and cross-machine project aggregation

- **Goal**: ① shared predicate `_member_presence(label, ag)`: derive expected name from label, compare with same-machine agent — `ag is None` or `st in ("exited","closed")` → `offline`; active and (expected empty or `ag.name == expected`) → `online`; active and expected non-empty but `ag.name != expected` → `unadopted`. ② add `--status` to `hao list` (2 hops single-machine, 3 hops with explicit --machine including precheck, joined by `(machine, pane_id)` to add `presence`/`agent_status`/`agent_name`, byte-identical without new flags). ③ add `--all-machines` (optional `--project NAME`, default current workspace name): first `herdr machine list --json` to take enabled profiles, then `ThreadPoolExecutor` concurrently queries local + each remote; each machine short-circuits at two levels (workspace list no same-named project stops at 1 hop, pane list no hao- pane stops at 2 hops, with --status then agent list at most 3 hops, skipping redundant prechecks); an unreachable machine enters `unreachable` (exit 8 only if all fail). `--machine` and `--all-machines` are mutually exclusive, exit 2. ④ `hao status` reuses existing agent get+pane get, JSON adds `presence` and `machine` (local `"local"`), 0 extra round trips.
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-p2`, branch `feat/hao-p2-cross-machine-status`. Use absolute paths for all reads/writes.
- **Change scope**: `hao/scripts/hao` (only `_member_presence`, `cmd_list`, list/status entries in `build_parser`), new `tests/hao/test_presence_and_status_machine.py` (shared by T1, T2). Do not change `cmd_ask`/`cmd_stop`/ledger.
- **Output format**: `--all-machines` JSON is `{"project": str, "panes": [{"project","machine","workspace_id","pane_id","label","role","tier","agent","agent_name"?,"agent_status"?,"presence"?,"cwd"}], "unreachable":[{"machine","error","exit"}]}`; text columns `project machine pane_id label role tier [presence agent_status]`.
- **Steps (test first)**: write tests first (stub run_herdr, multiple machines and workspaces, including same-named `w1:p1` on different machines, no same-named project short-circuit, no hao- pane short-circuit, one unreachable machine degrades, `--machine`+`--all-machines` mutually exclusive, byte-identical without new flags), run FAIL; change code; run PASS.
- **Acceptance (P2-1)**: `cd tests/hao && python3 -m unittest test_presence_and_status_machine -v` passes.
- **Commit**: one commit, first line `feat(hao): member presence and cross-machine project aggregation`, ending with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- **Timeout**: 900 seconds. **Delivery sheet** (≤20 lines): three-state predicate, new CLI flags, how traversal and short-circuiting work, output format, test count, commit hash, uncertainties.

### Task card T2 — `status --machine` and cross-machine isolation

- **Goal**: ① add `--machine` to `status` (reuse main() precheck, exit 7/8); when target omitted, `fail(2, "target required when --machine is set")`; pass machine to `_resolve_target_ex`/`agent get`/`pane get`; `suspected_missing_done`'s `next` includes `--machine`. ② cross-machine `cmd_status`/`cmd_stop` skip local `pane_processes`/`pane_waiters` (return empty). ③ `Ledger.running_for`/`cancelled_for`/`_status_tasks` gain `machine` and filter by `(rec.get("machine") or None) == (machine or None)` (old records without machine key belong to local); `cmd_ask`/`cmd_stop`/`cmd_status` pass machine through, `cmd_done` stays None.
- **Work directory and branch**: same as T1.
- **Change scope**: `hao/scripts/hao` (`cmd_status`, `cmd_stop`, `cmd_ask`), `hao/scripts/ledger.py`, `tests/hao/test_presence_and_status_machine.py`.
- **Steps (test first)**: write tests first (pass-through 3/4/5 hops, unknown exit 7, unreachable exit 8, omitted target exit 2, cross-machine ps skip, ledger isolated by machine between local and remote `w1:p1`), run FAIL; change code; run PASS.
- **Acceptance (P2-2, P2-3)**: `cd tests/hao && python3 -m unittest test_presence_and_status_machine -v` passes.
- **Commit**: one commit, first line `feat(hao): status --machine and cross-machine task isolation`, ending as in T1.
- **Timeout**: 900 seconds. **Delivery sheet** (≤20 lines): CLI changes, which local behaviors are skipped, how ledger filtering is done, test count, commit hash, uncertainties.

### Task card T3 — cross-machine management guide docs

- **Goal**: add `hao/references/remote.md` (about 50 lines): ① convention "same-named workspace across machines = same project group"; ② prerequisites (remote runs compatible herdr server, a human runs machine add and SSH authentication, `hao doctor --machine <m>` self-check); ③ `herdr --machine <m>` creates same-named workspace/pane and agent start; ④ manage via `hao list --all-machines --status`/`status --machine`/`say --machine`; ⑤ limits (cross-machine `ask`/`wait` only `--text-only`, `status --machine` does not report remote processes, this machine has no remote profile, stub-verified only). Extend existing lines of `hao/README.md` inline with `--status`/`--all-machines`/`--project`/`--machine` and a remote.md reference (keep ≤200 lines); sync schema in `SKILL.md` and `protocol.md` and update risk at protocol.md:52.
- **Work directory and branch**: same as T1.
- **Change scope**: `hao/references/remote.md`, `hao/README.md`, `hao/SKILL.md`, `hao/references/protocol.md`. Do not change code.
- **Acceptance (P2-4, P2-5)**: `cd tests/hao && python3 -m unittest test_doc_commands test_phase_d9` passes; full unit tests in both modes, coverage ≥93%; `wc -l hao/README.md` ≤ 200; docs state the same-named workspace convention, ask/wait limits, and stub-verified only.
- **Commit**: one commit, first line `docs(hao): cross-machine remote guide and schema`, ending as in T1.
- **Timeout**: 600 seconds. **Delivery sheet** (≤20 lines): what changed in each doc, README line count, acceptance output, commit hash, uncertainties.

## Execution record

| Time | Gate | Conclusion | Reason |
|---|---|---|---|
| 2026-12-05 | G0 requirements confirmation | Confirmed | User decided to proceed with P2 (P1 done, #21 pending merge) |

## Addendum hard convention (user confirmed 2026-12-05): project = workspace name (cross-machine)

The user stated explicitly: on local and remote machines, **the same workspace name is the same project group**; all agents under that workspace are members of this project.

- **Project boundary = workspace name (cross-machine), not machine.** Local `skill-vault` and remote `skill-vault` are the same project group.
- **Members = panes/agents under that workspace name on all machines**; local `w2:p9` and remote `w1:p3` can belong to the same project group.
- **Snapshots and member lists must aggregate cross-machine by project name (workspace name)**: `hao list --status`/`hao status` must list "this project's members on all machines" together, marking machine and online status for each.
- **Cross-machine isolation uses `(machine, pane_id)` to distinguish same-named panes, but aggregation uses `workspace name`**: same pane id on different machines in one project is normal; cannot join only by pane id.
- Snapshots are still **not stored**, computed live on call; evaluate the cost of traversing each machine cross-machine.
| 2026-12-05 | G1 proposal gate (P2) | Pass | orion: proposal fully covered, machine-checkable, reasonable order, no scope expansion. Note: T1 goal ④ changing cmd_status to add presence/machine requires allowing cmd_status (allowed), and T1 unit tests add a "no snapshot file written" assertion |
| 2026-12-05 | G2 delivery gate T1 | Pass | quill rerun: all 16 test_presence_and_status_machine tests pass (three states, cross-machine same-named w1:p1 aggregation, two-level short-circuit, unreachable degradation, mutual exclusion zero calls, zero snapshot file writes, status 0 extra round trips); test_phase_d9 fails because new flags are not in README, an expected dependency (T3 adds them). Commit ca50a52 |
| 2026-12-05 | G2 delivery gate T2 | Pass | quill rerun: all 29 test_presence_and_status_machine tests pass (status --machine pass-through 3/4/5 hops, exit 7/8/2, cross-machine ps skip, ledger running/cancelled/_status_tasks isolated by machine); running_for/cancelled_for signatures both add machine. Commit ddc55c7. verse notes wait does not pass machine to running_for, consistent with proposal "cross-machine ask/wait is text-only only", not a defect |
| 2026-12-05 | G2 delivery gate T3 | Pass | quill rerun: remote.md conventions and limits correct; README exactly 200 lines, flags complete, test_phase_d9 turns green; all 629 tests pass in both modes; coverage 93.4% (fixed _machine_snapshot from false report 1/43 to 37/43); integration OK. verse also fixed the coverage tool's thread coverage (sys.settrace does not cover thread pools; added threading.settrace), a necessary tool fix, verified |
| 2026-12-05 | G3 final review (P2) | Pass | orion: three-state and cross-machine aggregation correct (same-named w1:p1 does not wrongly join), CLI mutual exclusion two layers hold, byte-identical without new flags, status --machine and ledger isolation hold, docs consistent with limits stated, coverage tool's threading.settrace only removes thread blind spots without changing measurement semantics. The whole PR (11 files) is deliverable |
| 2026-12-05 | G4 acceptance | Waiting for human | quill pushes and converts #22 to a regular PR, waiting for user merge; then start P3 (standalone thin skill) proposal |
