# hao read policy, role names, and leftover processes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** eliminate `hao wait` reads of an "animating" pane (root cause of back-and-forth scrolling), forbid hyphens in role names, and make `hao status` / `hao stop` able to see and end leftover child processes of agents.

**Architecture:** add a "read gate" to the wait kernel: never read the screen while the peer is working/blocked, only use `agent wait`; after the peer settles read once per state change, then at most once every 2s and only when pane content is static (two samples of `pane get` `revision` equal). Role-name regex changed to `^[a-z]{7,20}$`; 11 hyphenated roles renamed. Add process scan by `HERDR_PANE_ID` ownership (macOS `ps -E`, Linux `/proc`); `hao status <pane>` lists processes on that pane and hao processes waiting on it; `hao stop` adds `--waits`, `--orphans`.

**Tech Stack:** Python 3.9+ stdlib; unittest; `tests/hao/live/run_live.py`; herdr CLI; macOS `ps`, Linux `/proc`.

**Spec:** reproduction records and trade-offs in "Background" below; role formation design in `2026-11-30-hao-formation-design.md`.

**Division:** the tech lead reproduces, writes the plan, verifies with a counting shim; the developer implements Round F–H. Branch: the feature branch (cut from the feature branch), worktree `<worktree>`.

## Global Constraints

- Same constraints as the previous plan: stdlib only; hao stays inside the skill; zero runtime residue; no pipeline commands.
- Every `hao wait` must pass `--timeout`; foreground wait must not exceed the tool timeout.
- All changes start with a failing test, then code; one commit per Task.
- Live suite run by the tech lead; the developer only adds scenarios and does not run them (other agents are using this herdr).

## Background: reproduction record (the tech lead, 2026-12-02)

Using a herdr counting shim (a `herdr` on PATH that logs args then forwards) to measure a sentinel-mode waiter reading a worker pane:

```
At 10s   pane wait-output   peer still working: low-frequency fallback read it every 10s
At 22s   pane wait-output   peer settled
At 23–29s pane read --lines 200 and pane wait-output alternate, once each per second
```

No matter how many times a static pane is read it does not jump (sampling an idle pane for 60s, `scroll.offset_from_bottom` stayed 0); while the UI is moving, every `pane read --lines N` (herdr collects application history then restores the viewport) is a "scroll up then back". PR #11 only lowered the frequency; the immediate tail scan that Round B/E added for wrapped sentinels raised it back to once per second. Another user's localization report also noted that leftover background commands keep the UI refreshing and the waiter keeps reading.

## Review Focus

1. Peer `working` but herdr status lags (answer already out, status changes 1.7–2.5s later): the gate must not delay detection beyond that lag plus one round (Task F1).
2. `pane get` fails or `revision` is missing: the gate treats it as "reading allowed", and must not never read just because metadata is unavailable (Task F1).
3. After the peer settles the UI still moves (background task indicator): before this task's timeout there should be no reads, while ledger channel and result file complete normally (Task F1).
4. Legacy label with a hyphenated role (`hao-osprey-tech-lead`): `hao status` shows tier null instead of an error, `hao restore` does not crash (Task G1).
5. `--orphans` must never kill the agent itself, the pane's root shell, herdr, or hao itself; if the agent process cannot be identified, refuse rather than guess (Task H2).

---

## Round F — Read gate (the developer)

### Task F1: Wait kernel reads screen only when "peer settled and UI static"

**Files:**
- Modify: `hao/scripts/waiting.py` (`_wait_unified` sentinel and lifecycle branches, `_wait_file`; add `_pane_revision`, `_pane_quiet`, `_ReadGate`)
- Test: `tests/hao/test_wait_scroll.py` (update expectations), `tests/hao/test_read_gate.py` (new)

**Interfaces:**
- Produces:
  - `_pane_revision(pane, machine=None) -> int | None`: `result.pane.revision` from `herdr pane get <pane>`; None if unavailable.
  - `_pane_quiet(pane, machine=None) -> bool`: sample `_pane_revision` twice 0.4s apart; True if equal or either is None.
  - `class _ReadGate`: `allow(status, seq, machine) -> bool`. Rules: `status in ("working", "blocked")` → False; `seq` differs from last screen read, or since last screen read ≥ `SETTLED_SCAN_INTERVAL` (2s) and `_pane_quiet` → True; otherwise False. `note_read(status, seq)` records state when reading. `reset()`.
- Behavior:
  - sentinel fast path: while working/blocked only do `agent wait --timeout 2000` (remove low-frequency read every 10s); other statuses call `_sentinel_check` only when the gate allows; on stale hit or miss, `_sentinel_scan_tail` follows in the same allowance (at most one read + one wait-output per round), and `time.sleep(0.5)` at loop end becomes `time.sleep(1)`.
  - sentinel backstop: after `agent wait --timeout 8000`, only `_sentinel_scan_tail` when the gate allows; working/blocked do not read.
  - lifecycle mode: `_sentinel_check` and `_sentinel_scan_tail` also gated; while working rely on `agent wait 8000`.
  - `_wait_file`: sentinel scan for a settled peer only when the gate allows.
  - `_confirm_sentinel` unchanged (it runs after a hit, peer already settled).

- [ ] **Step 1: Change `test_wait_scroll.py` expectations**: during 20s of peer working, `pane read` and `pane wait-output` call counts are both 0 (previously ≤2); keep the "detectable within 2s after settle" assertion.
- [ ] **Step 2: Create `test_read_gate.py`** (stub `run_herdr`, log call sequence):
  - `test_working_peer_is_never_read`;
  - `test_settled_peer_is_read_once_per_state_change`: status done, seq unchanged 10s → read + wait-output each once;
  - `test_settled_peer_is_reread_when_seq_changes`: after seq changes read once more;
  - `test_animating_settled_pane_is_not_read`: `pane get` revision different each time → 0 reads in 10s;
  - `test_missing_revision_allows_read`: `pane get` fails → read once every 2s;
  - `test_wrapped_sentinel_still_found_within_3s` (reuse `test_wait_settled_scan` case, confirm ≤3s);
  - `test_lifecycle_mode_reads_only_when_settled`.
- [ ] **Step 3: Run** new tests FAIL, old suite affected as expected.
- [ ] **Step 4: Implement** gate and change the three call sites.
- [ ] **Step 5: Run all unit tests in both modes**, coverage ≥93. Commit: `perf(hao): never read a pane that is working or still changing`
- [ ] **Step 6: Live scenario (new only)**: `wait_does_not_read_working_peer` — dispatch a `sleep 20` task to a self-started pi, start another `hao wait` with the counting shim, assert `pane read`/`wait-output` are 0 while the peer is working.

### Task F2: Docs

- [ ] `hao/README.md` sentinel row in "waiting and results" adds "read screen only when peer settled and UI static"; one sentence in `SKILL.md` conventions. Commit: `docs(hao): document the read gate`

---

## Round G — Role names forbid hyphens (the developer)

### Task G1: Regex and renaming

**Files:**
- Modify: `hao/scripts/names.py` (`ROLE_RE = re.compile(r"^[a-z]{7,20}$")`; error wording)
- Modify: `hao/references/roles.md` (renames; formation data table position key `tech-lead` → `techlead`)
- Modify: old role names in `hao/README.md`, `hao/SKILL.md`, `hao/references/workflow.md`, `hao/references/protocol.md`
- Test: old names in `tests/hao/test_roles.py`, `tests/hao/test_formation_cmd.py`, golden fixtures and assertions

**Interfaces:**
- New names (old → new): `product-manager` → `prodmanager`; `project-manager` → `projectmanager`; `tech-lead` → `techlead`; `ux-designer` → `uxdesigner`; `frontend-developer` → `frontenddeveloper`; `backend-developer` → `backenddeveloper`; `test-engineer` → `testengineer`; `devops-engineer` → `devopsengineer`; `data-engineer` → `dataengineer`; `prompt-engineer` → `promptengineer`; `memory-curator` → `memorycurator`; `doc-writer` → `docwriter`.
- `hao name <pane> <name> --role tech-lead` → exit 2, error lists available roles and states "role names contain no hyphens".
- Legacy labels (`hao-osprey-tech-lead`) still parse the role segment, `tier_of` returns None; `hao restore` does not error.

- [ ] **Step 1: Write failing tests**: `test_role_names_have_no_hyphen` (iterate `names.ROLES` assert `^[a-z]{7,20}$`); `test_hyphenated_role_is_rejected`; `test_legacy_hyphenated_label_parses_with_null_tier`.
- [ ] **Step 2: Run** FAIL.
- [ ] **Step 3: Implement** rename; globally replace old names in docs and tests (`grep -rn "tech-lead\|project-manager\|frontend-developer" hao tests` zero).
- [ ] **Step 4: README "Upgrading from old versions" section add a sentence**: hyphenated roles in old labels are no longer recognized as known roles; rerun `hao name … --role techlead` or `hao formation`.
- [ ] **Step 5: Run all unit tests both modes**, doc guards. Commit: `feat(hao)!: role names contain no hyphen; rename 12 hyphenated roles`

---

## Round H — Leftover processes visible and stoppable (the developer)

### Task H1: Find processes by pane

**Files:**
- Modify: `hao/scripts/hao` (add `pane_processes`, `classify_processes`; `cmd_status` adds `processes` and `waiters`)
- Test: `tests/hao/test_pane_processes.py` (new)

**Interfaces:**
- Produces: `pane_processes(pane) -> list[dict]`, each `{"pid", "ppid", "pgid", "elapsed_s", "command"}`, two steps (the tech lead measured: macOS full `ps -E` omits Claude Code tool process environments, so environment ownership alone misses child processes started by the agent):
  1. Seed: from full `ps -axwwE -o pid=,command=` output, processes whose environment section contains full token `HERDR_PANE_ID=<pane>` (usually the pane's root shell and the agent process itself); Linux reads `/proc/<pid>/environ`.
  2. Expand: use `ps -axww -o pid=,ppid=,pgid=,etime=,command=` without `-E` to get the whole process table, expand all descendants of seeds by `ppid`, obtaining that pane's process set.
  Exclude the current process and its direct children (`ps` itself). `command` is the part before environment variables, truncated to 160 chars; environment section values must never appear in any output.
- Produces: `classify_processes(procs, pane, agent_kind) -> dict`: `root` (process whose ppid is not in the set), `agent` (longest-running descendant of root whose command line contains `agent_kind`), `hao_wait` (command line contains `scripts/hao` and (`ask <pane>` with `--wait` or `wait <pane>`)), `shell` (command line starts with `sh`/`bash`/`zsh`/`dash` `-c` form and is descendant of agent), `other`.
- `hao status <pane> --json` adds: `"processes": {"count": N, "items": [{"pid","ppid","pgid","elapsed_s","kind","command"}...]}` (excluding root and agent), `"waiters": [{"pid","elapsed_s","command"}...]` (whole-machine hao processes waiting on that pane: command line contains `scripts/hao` and `ask <pane>`/`wait <pane>`, and belongs to another pane or no pane). Text mode adds one line "this pane has N other processes: …" only when non-agent processes exist.
- [ ] **Step 1: Write failing tests** (test parsing, ownership, classification with a fixed `ps` output sample and a temporary `/proc` sample dir; when `ps` is unavailable return empty list, not error).
- [ ] **Step 2: Run** FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4: Run all unit tests**. Commit: `feat(hao): status lists the processes running on a pane`

### Task H2: `hao stop` ends leftovers

**Files:**
- Modify: `hao/scripts/hao` (`cmd_stop(target, dry_run, machine, waits=False, orphans=False)`; parser adds `--waits`, `--orphans`)
- Modify: `hao/README.md` (stop row), `hao/references/protocol.md`
- Test: `tests/hao/test_stop_leftovers.py` (new)

**Interfaces:**
- `cmd_stop` after sending esc/ctrl+c (or when peer is already idle) scans and outputs `"leftovers": [...]` (same as `processes.items`); text mode prints list and hint.
- `--waits`: (1) mark all `running` records on target pane as cancelled (caller gets exit 10); (2) end `hao_wait` processes on that pane (SIGTERM first, SIGKILL if still alive after 2s, by pid, not process group).
- `--orphans`: end `shell`-kind processes on that pane and all their descendants (same signal order); when the `agent` process cannot be identified `fail(6, "cannot identify the agent process on <pane>; refusing --orphans")`. Never end root, agent, herdr, or hao itself.
- `--dry-run`: only list processes that would be ended, send no signal and no esc/ctrl+c (as current).
- Without either flag, `stop` does not read or write task records (contract unchanged).

- [ ] **Step 1: Write failing tests**: `--dry-run` lists hao_wait and shell; `--waits` cancels records and kills by pid; `--orphans` only kills shell-kind descendants of agent and their descendants, agent/root not listed; exit 6 when agent cannot be identified; normal `stop` outputs `leftovers` but kills nothing.
- [ ] **Step 2: Run** FAIL.
- [ ] **Step 3: Implement** (replace `os.kill` with `mock`).
- [ ] **Step 4: Run all unit tests**, doc guards. Commit: `feat(hao): hao stop can end leftover waits and shell commands`
- [ ] **Step 5: Live scenario (new only)**: `status_lists_on pane_processes` — start `env HERDR_PANE_ID=<pi pane>` with `sh -c 'sleep 60'`, `hao status` `processes.items` includes it, `hao stop --dry-run` lists it, clean up after.

### Task H3: discipline in docs

- [ ] Add three rules to `hao/SKILL.md` conventions and `hao/README.md` "things to know before dispatch": inside an agent do not run `hao ask --wait` in the foreground; put waits in the background with `--timeout`, and `hao cancel` when no longer needed; long commands use `timeout`, background commands are cleaned up before task end; task cards must state absolute paths of work directory and branch so the peer does not land in the default main checkout. Change the `hao stop` row to "stops only the current turn; background commands it started are not stopped; `hao status <pane>` shows leftovers; `hao stop <pane> --waits` / `--orphans` ends them". Commit: `docs(hao): leftover processes and waiting discipline`

---

## Acceptance (the tech lead)

1. Counting shim reproduces the same scenario: during peer working `pane read` and `wait-output` are 0; within 10s after settle read ≤5 times.
2. `hao name … --role tech-lead` exit 2; `hao formation standard coordinator=… architect=… techlead=… worker=… --dry-run` works; the user's four example panes reattached with new role names.
3. Live: in a Claude Code pane let agent run `sleep 300` in background; `hao status <pane>` sees it, `hao stop <pane> --orphans --dry-run` lists it, `--orphans` ends it, agent remains.
4. Unit tests both modes, coverage, integration smoke, full live suite (including `--kinds pi,claude`) all pass.
5. Update PR: new branch stacked on the feature branch, open PR noting merge #17 first.

## Acceptance record (the tech lead, 2026-12-02)

### Read gate (Task F1)

Same scenario (worker pane running a long command in foreground, another sentinel-mode waiter attached, counted via herdr shim), before vs after fix:

| | During peer working | Within 10s after peer settles |
|---|---|---|
| Before fix | `pane wait-output` once per 10s (low-frequency fallback) | `pane read --lines 200` and `wait-output` once each per second (7 reads) |
| After fix | 0 | `pane read` 4 times, `wait-output` 4 times, at most one group every 2.5s |

A static pane never jumps no matter how many reads: sampling an idle pane 60s and a worker pane with a background task 20s, `scroll.offset_from_bottom` stayed 0; same sampling on own pane in an active tab of the TUI also showed no offset. So "scroll up then back" is only visible to the eye while the peer UI is changing; this time no metric directly measured jumps, what was measured and eliminated are the reads that cause jumps.

### Role names (Task G1)

`hao name … --role tech-lead` → exit 2, error lists available roles and states "role names contain no hyphens"; `hao formation standard coordinator=<pane> architect=<pane> techlead=<pane> worker=<pane>` dry-run and real run both work; four example pane labels are now `hao-osprey-techlead`; old label `hao-osprey-tech-lead` still parses role segment, tier null; none of the 28 roles has a hyphen.

### Leftover processes (Task H1/H2)

All done on worker wren's real pane:

- `hao status <pane>` lists `caffeinate` (Claude Code helper process, `other`), background `/bin/zsh -c …` (`shell`) and its `sleep 3000` (`other`); `hao stop --dry-run --orphans` marks the two shell-kind entries and sleep for termination, `caffeinate` kept; after actually running, zsh and sleep disappear, `caffeinate` and agent remain.
- Let wren start `hao wait` in background (waiting for a task on another pane): `hao status <pane>` lists it as `hao_wait`, `hao status <pane>` `waiters` includes it; `hao stop <pane> --waits` ends it, its `herdr pane wait-output` child process and zsh wrapper, and marks the record it was waiting on as cancelled; agent remains.

Live tests caught and fixed four problems (all fixed by the tech lead):

1. Command line was truncated to 160 chars at parse time, so the python interpreter path pushed `wait <pane>` past the truncation point and the wait process could not be identified. Changed to match on full text, truncate only for output.
2. The wait-process rule on a pane only recognized waits "targeting that pane", while a waiting process left on the pane was polling a different pane. Changed to count any `hao wait` / `ask --wait` among agent descendants.
3. `pane_processes` excluded hao itself using "command line contains `scripts/hao`", which also excluded leftover wait processes. Changed to exclude only the current process and its children.
4. `--waits` only cancelled records "targeting that pane", while leftover waits were for another pane. Changed to also cancel by `--token` in the waiting process command line.

Two more output improvements: `stop` now explicitly distinguishes processes "will end" vs "kept"; `--waits` also ends the wait process's own children.

### Known limitations

- The Linux `/proc` path has only unit tests (sample dir), no live verification.
- After ending an agent's background task, Claude Code starts a new round for "background task ended", so the pane briefly shows working.
- Agent helper processes like `caffeinate` are classified `other` and kept; `--orphans` only ends commands started by the agent with `sh -c`/`bash -c` and their descendants.

### Final review (2026-12-02)

- 577 unit tests, pass in normal and offline modes; statement coverage 93.6%; integration smoke INTEGRATION OK; doc command and flag guards pass.
- Live suite `--kinds pi,claude` complete run **48 PASS / 0 FAIL / 0 SKIP**, zero residue; the new `claude_code_leftover_process_visible_and_stoppable` ran "start background command → status lists → dry-run no action → --orphans ends → agent remains" on a fresh Claude Code instance.
- `custom_role_from_roles_md` once SKIP: the custom role name in the scenario, `reliability-engineer`, had a hyphen, so the whole catalog failed to parse under the new regex, appearing as "all candidate names taken". Changed to `reliability` and brought the real error into the assertion.
- the developer's initial leftover scenario used `pane run` to type a shell command into the pi TUI, so the process never started; changed to let real Claude Code start a background command.
