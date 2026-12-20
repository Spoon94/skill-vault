# hao test hardening: lifecycle dispatch gate + close unit-test gaps + live scenario suite

> Division: the tech lead designs and verifies; the developer implements. The feature branch (PR #12, not yet merged).
> User requested all three. Dispatched in two rounds: **round 1 = A + B** (done and accepted: A = 3bc8054, live 6/6; B = 849f9b9, 485 tests, coverage 93.8%), **round 2 = C** (spec in section 3).

## Background (live test 2026-11-27)

- **Unit test coverage 85.1%** (380 tests, `python3 tests/hao/tools/coverage.py`); with integration smoke 85.5%; with 23 live scenarios 86.6%.
- **Live scenarios not preserved**: this session verified about 50 different scenarios on real herdr + real agents, but the repo only has the integration smoke steps.
- **Lifecycle mode back-to-back dispatch always fails**: dispatching `ask --mode lifecycle` just as the previous `wait` returns → exit 6 (reproduced 3/3). The pre-dispatch gate rejects a working peer, while the peer stays working for 1.7–2.5 seconds after answering (measured on pi). Default sentinel mode has no such problem.

---

## A. Lifecycle mode: bounded wait for the peer to settle before dispatch

**Files**: `hao/scripts/hao` (`cmd_ask`), `hao/references/protocol.md`, tests.

**Current state** (`cmd_ask`, after taking snapshot):

```python
    submit_seq, st, snapshot_rc = _agent_snapshot(pane, machine)
    if snapshot_rc:
        return snapshot_rc
    if mode == "lifecycle" and not wait:
        return fail(2, "lifecycle mode requires --wait")
    if mode == "lifecycle" and st in ("working", "blocked", "unknown"):
        return fail(6, f"lifecycle mode needs an idle agent; {pane} is {st}")
```

**Change**: in lifecycle mode, when the peer is `working`, wait boundedly for it to settle, then take a fresh snapshot; `blocked` / `unknown` still exit 6 immediately.

```python
LIFECYCLE_SETTLE_SECONDS = 10      # module-level constant, next to other timeout constants
...
    if mode == "lifecycle" and not wait:
        return fail(2, "lifecycle mode requires --wait")
    if mode == "lifecycle" and st == "working":
        # A peer that has just finished its previous task stays `working`
        # for a moment (measured 1.7-2.5s on pi); wait for it to settle
        # instead of refusing the dispatch.
        deadline = time.time() + LIFECYCLE_SETTLE_SECONDS
        while time.time() < deadline:
            time.sleep(0.5)
            submit_seq, st, snapshot_rc = _agent_snapshot(pane, machine)
            if snapshot_rc or st != "working":
                break
        if snapshot_rc:
            return snapshot_rc
    if mode == "lifecycle" and st in ("working", "blocked", "unknown"):
        return fail(6, f"lifecycle mode needs an idle agent; {pane} is {st}")
```

Key points: after settling, **take a fresh snapshot** (`submit_seq` must use the settled state as baseline, otherwise the activity gate misjudges); if still working at timeout, keep existing exit 6 and message.

**Tests** (stub herdr + temporary `HAO_STATE_DIR`; `cmd_ask(..., wait=False)`):
1. `agent get` returns working the first 3 times, then idle → dispatch happens (`agent prompt` called once), rc 0.
2. Always working → exit 6, message contains "needs an idle agent"; patch `LIFECYCLE_SETTLE_SECONDS` to a small value (or fake clock) to avoid actually waiting 10 seconds.
3. blocked → exit 6 immediately without entering the settle loop (`time.sleep` never called).
4. unknown → exit 6 immediately.
5. Default sentinel mode + peer working → dispatch immediately (behavior unchanged, no settle wait).

**Docs**: add to the lifecycle sentence in `protocol.md` "Mode differences": if the peer is still settling (working) before dispatch, wait up to 10 seconds before dispatching; blocked / unknown still exit 6 immediately.

**Commit**: `fix(hao): lifecycle mode waits for a working peer to settle before dispatch`

---

## B. Close unit-test gaps

**Goal**: `python3 tests/hao/tools/coverage.py` overall statement coverage **≥ 92%**, and each function below no lower than its listed floor. Baseline 85.1%.

| Function | File | Current | Floor | Branches to cover |
|---|---|---|---|---|
| `cmd_restore` | hao | 60/98 | 90% | real restore succeeds; pane rename fails / agent rename fails → partial failures exit 6; shell-only skips; `--no-adopt` skips already-named; `--all`; `workspace_not_found` → empty; name conflict exits 6; no hao- pane |
| `_wait_unified` | waiting.py | 107/143 | 90% | gates: blocked → 5 + hint, exited/closed → 3, unknown → 9 (sentinel) / 6 (lifecycle), herdr failure → 8; pre-give-up rescan finds sentinel → done; verified sentinel completes at gate; timeout exit; backstop branches (agent wait times out and continues, rescan hits, confirmation fails and continues waiting); working-branch agent wait non-timeout error → 8; lifecycle no activity → 9 |
| `_wait_file` | waiting.py | 47/62 | 88% | timeout → 4; blocked → 5; exited → 3; ledger missing falls back to agreed path; file size not stable keeps waiting; `--no-agent` |
| `run_herdr` | hao | 26/38 | 85% | call timeout → rc 8 (message includes seconds and command summary); start failure → "herdr unavailable"; SIGTERM handling → SystemExit; handler restore |
| `cmd_abort` / `_abort_approved` | hao | 49/60, 14/19 | 85% / 80% | no authorization → 5; `HAO_ABORT_ALLOW=1`; 0600 auth file contains shortid; other env values → 2; record absent → 3 |
| `cmd_stop` | hao | 46/55 | 85% | already idle → `sent: []`; working → send keys + settled polling; blocked without auth → 5; unknown → 9; no agent → 3; dry-run |
| `cmd_clear` | hao | 25/35 | 85% | real clear; non-hao label needs `--force` → 6; failure branch |
| `cmd_result` | hao | 32/40 | 85% | path escape → 2; `--allow-any-path`; `--file`; record absent → 3; delete after read |
| `safe_read` | hao | 27/33 | 85% | path traversal rejected; symlink escape; file missing; non-regular file |
| `cmd_doctor` | hao | 40/52 | 80% | failure branches of each check (python version, herdr missing, `HERDR_ENV` unset, state dir unwritable, ledger failure, narrow pane) |
| `_machine_preflight` | hao | 10/14 | 75% | unknown machine → 7; herdr failure → 8 |
| `_agent_snapshot` | hao | 8/12 | 75% | agent_not_found; invalid JSON; error codes |
| `_wait_round_rec` | waiting.py | 4/8 | 100% | heartbeat raises → fallback read-only; all fail → `{}` |
| `_confirm_sentinel` / `_agent_status_gate` / `_sentinel_scan_tail` | waiting.py | 13/18, 18/22, 12/16 | 80% / 85% / 85% | their error branches |
| `Ledger` | ledger.py | 219/260 | 85% | lock wait timeout, write failure fallback, tidy branches, stale running target check |

**Rules**:
- Use deterministic stubs (patch `run_herdr` / `subprocess.Popen` / `time.sleep` / clock); do not start real agents or rely on real herdr; each new test module installs the offline guard (`install_offline_guard`), named `tests/hao/test_gap_*.py`.
- Each test asserts behavior (return code, JSON, herdr call sequence, filesystem result), not "runs without error".
- Pass in both normal and herdr-unreachable modes; integration smoke test passes.
- **Mutation self-check** (5 key behaviors: gate exit codes, restore partial failures, `run_herdr` timeout, abort authorization, `safe_read` path traversal): temporarily break the implementation (e.g. flip a condition), confirm the corresponding test fails, then restore; list the mutations tried in the brief.
- Do not change implementation code (B is tests only); if a real implementation bug is found, stop and report to the tech lead; do not fix it on the spot.
- Update the unit-test count in `hao/README.md`.
- Note: `tests/hao/tools/coverage.py` now excludes the docstring from statements (it is compiled as a constant and never produces execution events); the "Current" column below is the old convention, acceptance uses the new convention: overall 93.8%, all 18 functions meet their floors.

**Commit**: `test(hao): close the largest unit-test gaps` (may be split into multiple commits by theme)

---

## C. Live scenario suite `tests/hao/live/` (round 2)

Goal: freeze the scenarios verified in this session on real herdr + real agents into an **optionally run** suite to prevent regressions. Unit tests use stubs and cannot cover real herdr JSON shapes, real TUI rendering and status transitions, or how real agents cooperate — that is the part this suite fills in.

### Form

- Single file `tests/hao/live/run_live.py` (stdlib only) + `tests/hao/live/README.md` (how to run, what it runs). Directory has no `__init__.py`, and file names do not start with `test_`: it stays out of default unittest discovery and out of guard meta-test scans (those scan only `tests/hao/test_*.py`).
- Entry: `python3 tests/hao/live/run_live.py [--filter SUBSTR] [--quick] [--kinds pi,claude] [--list]`
  - `--filter`: run only scenarios whose names contain the substring; `--quick`: skip slow scenarios; `--kinds`: agent kinds for end-to-end validation (default `pi`); `--list`: list scenario names and exit.
  - Prerequisites: `HERDR_ENV=1` and `HERDR_WORKSPACE_ID` set, otherwise exit 2 with an explanation. Unreachable herdr also exits 2.
- Only operate one-shot instances it creates itself: start a one-shot agent in a background tab (`--label hao-live --no-focus`, `--cwd /tmp`). In `finally`, close the tab, run `hao clean --all`, and assert the state directory does not exist.
- One function per scenario, registered with decorator `@scenario("name", group="…", slow=False)`; within a scenario use `ctx.check(description, condition, detail)` to record sub-checks. A scenario passes when all sub-checks pass and no exception occurs; exceptions are recorded as FAIL with the end of the traceback.
- At the end print PASS/FAIL/SKIP per scenario, elapsed time, details, and totals; exit code 1 if any FAIL. Unmet prerequisites (e.g. agent kind cannot start) record SKIP with explanation.
- All herdr / hao calls have timeout caps; `pkill -f` / `killall` forbidden; do not send keys to other panes; do not read or write `~/.local/state/hao`.

### Verified interface facts (use directly when implementing)

- `herdr tab create --workspace W --cwd /tmp --label L --no-focus` → last stdout line is JSON; tab id in `result.tab_id` or `result.tab.tab_id`.
- `herdr pane list --workspace W` → `result.panes[]`, with `pane_id`, `tab_id`; use `tab_id` to find the pane in the new tab.
- `herdr agent start <name> --kind pi --pane P --timeout 60000` → rc 0; **wait about 6 seconds after start** before dispatching, otherwise input may be dropped.
- `herdr agent get P` → `result.agent.agent_status`, values idle / working / done / blocked / unknown; also `state_change_seq`, `name`.
- `herdr pane read P --source recent-unwrapped --lines N` → text; `--source visible` only reads the current viewport.
- `herdr agent rename P --clear` clears the agent name; `herdr pane rename P <label>` sets label directly; `herdr pane send-text P "…"` types without Enter; `herdr tab close <tab>`.
- `hao … --json`: last stdout line is a JSON object; on failure it is `{"ok":false,"error":…,"exit":N}`, with an extra text line on stderr.
- pi answers a simple task in about 3–12 seconds. Whether it calls `hao done` is unstable: if so, `summary` has a value (ledger channel), otherwise the result is in `tail` / `last_line` (sentinel channel). Assert "reply appears in any of summary / tail / last_line".
- **When wait returns, the peer may stay working for 1.7–2.5 seconds** before turning done: between scenarios use `ctx.settle()` to wait until idle/done before the next step.

### Scenario catalog (about 45)

**Naming and roles** (new instance)
1. `name_sets_label_with_role`: `hao name P moth --role arbiter --json` → rc 0, label `hao-moth-arbiter`, role arbiter, tier top; `herdr pane get` label matches.
2. `name_keeps_role_when_omitted`: set developer then `hao name P moth --json` → `kept` true, label still carries role.
3. `name_empty_role_clears`: `--role ""` → label `hao-moth`, role null, `kept` false; status role/tier null.
4. `name_unknown_role_exits_2`: `--role foo` → rc 2, stderr contains "reviewer" and "arbiter", no "Traceback".
5. `status_shows_role_tier_group`: reviewer → status JSON role/tier/group is reviewer / mid / Design Review; `--text` output contains `role: reviewer`.
6. `list_shows_role_and_tier`: in `list --json` the row for this pane has role, tier; text row contains role and tier columns.
7. `suggest_live_labels`: `hao suggest "review the PR" --live-labels hao-hawk-dev --live-names --json` → candidate list; `--label-roles` → rc 2.
8. `legacy_label_parses_with_null_tier`: after `herdr pane rename P hao-moth-ops`, status → role ops, tier null.

**Tiers and briefs**
9. `ask_top_tier`: arbiter, ask "What is 42 plus 8? Answer only the number." → rc 0, done, tier top, `max_lines` 15, reply contains "50".
10. `ask_low_tier`: developer → tier low, `max_lines` null.
11. `ask_mid_tier_max_lines_override`: reviewer + `--max-lines 3` → tier mid, `max_lines` 3.
12. `ask_unroled_target`: dispatch after clearing role → tier null, `max_lines` null.
13. `ask_rejects_negative_max_lines`: `--max-lines -1` → rc 2, stderr mentions max-lines, and no dispatch (status running task count 0).
14. `compact_brief_is_shorter`: in-process `build_prompt` top brief shorter than low; after dispatching to arbiter, "body no more than 15 lines" is readable on the peer pane.
15. `custom_role_from_roles_md`: copy `hao/` to a temp directory, append row `reliability-engineer` (mid) to roles.md, use the copy's hao `name --role reliability-engineer` → tier mid; copy `ask` → tier mid, `max_lines` 40. Then use the real hao to change the role back.

**Wait kernel**
16. `default_task_completes_with_result`: ordinary task → done, reply in one of summary / tail / last_line.
17. `long_task_is_waited` (slow): run `sleep 75` then answer → rc 0, done, elapsed > 70 seconds.
18. `text_only_back_to_back`: dispatch two `--text-only` in a row; the second reaches done within 20 seconds.
19. `back_to_back_six_dispatches` (slow): alternate roles and dispatch 6 times; all rc 0 with correct tier.
20. `ledger_channel_hao_done`: async dispatch gets shortid → directly run `hao done --token <sid> --summary "ledger answer"` → `hao wait P --token <sid> --timeout 10 --json` → done, summary is "ledger answer".
21. `lifecycle_mode_back_to_back`: after an ordinary task returns, **immediately** `ask --mode lifecycle --wait` → rc 0, done (A's fix); lifecycle also rc 0 when peer idle.
22. `lifecycle_requires_wait`: `ask --mode lifecycle` (without `--wait`) → rc 2.
23. `timeout_diagnostic_is_actionable`: against an idle peer `hao wait P --token <nonexistent 12-digit id> --timeout 5 --json` → rc 4, error contains "no ledger record was ever seen".
24. `working_peer_is_not_read_at_high_frequency` (slow, scroll regression): dispatch a task that outputs continuously for ~60 seconds; put a herdr wrapper script recording `pane read` / `pane wait-output` calls (first `exec` real herdr) at the front of PATH in a temp directory, run `hao wait` 20 seconds, count calls → ≤ 0.5 times/second (about 1.28 before fix, 0.15 after fix).
25. `peer_status_transitions`: start `ask --wait` with Popen, poll `agent get`, first see working then finally done, ask rc 0.

**File mode and cleanup**
26. `file_mode_inline_result`: `ask … --mode file --wait --json` → done, `tail` non-empty and contains "42", `result_consumed` true.
27. `file_mode_zero_residue`: following the above, `result_path` and its directory do not exist, no files under state directory.
28. `stale_record_is_cleaned`: start another one-shot pane, async dispatch `sleep 60`, directly close its tab → `hao clean --all --json` removed ≥ 1, state directory disappears.
29. `result_missing_task_exits_3`: `hao result beef11223344 --json` → rc 3.

**Control commands**
30. `cancel_keeps_peer_running`: async `sleep 60` → `hao cancel <sid> --json` → ok, `peer_running` true, gives abort hint; peer still working.
31. `abort_interrupts`: `hao abort <sid> --interrupt --json` → ok, `interrupted` true, peer leaves working within seconds.
32. `stop_working_peer`: async `sleep 60` → `hao stop P --json` → `sent` non-empty, status no longer working; `hao stop P` again → `sent` empty.
33. `stop_dry_run_sends_nothing`: `hao stop P --dry-run --json` → `dry_run` true, status unchanged.
34. `say_sends_plain_prompt`: `hao say P "answer only say-ok" --json` → rc 0, peer goes working then done, no task record created.
35. `say_strict_refuses_working`: while peer working `hao say P "x" --strict --json` → rc 6.

**Restore and clear**
36. `restore_after_name_cleared`: reviewer → `herdr agent rename P --clear` → `hao restore --dry-run --pick P` outputs "would restore name moth (role reviewer) on P"; `hao restore --pick P --json` → restored 1; status name is moth, label is `hao-moth-reviewer`.
37. `restore_all_dry_run`: `hao restore --all --dry-run --json` → rc 0.
38. `clear_dry_run_changes_nothing`: `hao clear P --dry-run --json` → rc 0, label unchanged.
39. `clear_removes_label`: `hao clear P --json` → rc 0, label empty, status name null.

**Read-only and diagnostics**
40. `doctor_reports_environment`: `hao doctor --json` → rc 0.
41. `read_only_commands_create_no_state`: when state directory does not exist, run in sequence `list`, `status`, `restore --dry-run`, `suggest`, `clean --dry-run` (all with `--json`) → state directory still does not exist.

**Dispatch and input box**
42. `draft_in_input_box_is_consumed`: after `herdr pane send-text P "UNSENT DRAFT"`, `hao ask P "answer only draft-ok" --wait --json` → done; `pane read --lines 200` can find "UNSENT DRAFT" right next to "[TASK" (pi prepends the draft before the task).

**Cross agent kind** (runs only when `--kinds` includes that kind)
43. `claude_code_peer_end_to_end`: `herdr agent start <name> --kind claude --pane P -- --dangerously-skip-permissions`, wait 45 seconds; arbiter dispatches a short task → done, tier top. SKIP when `claude` is not on PATH.

**Teardown**
44. `suite_leaves_zero_residue`: after suite ends state directory does not exist (always executed, not counted as a skip under `--quick`).

`--quick` skips scenarios marked slow (17, 19, 24).

### Acceptance (the tech lead on real machine)

- `python3 tests/hao/live/run_live.py --list` lists all scenarios.
- `--quick` all pass (~3 minutes); full run all pass (~7 minutes); state directory does not exist afterward, no leftover tabs.
- Default unit tests (`unittest discover`) do not touch this suite; guard meta-tests in `tests/hao/test_phase_r19.py` still pass.
- Deliberately cause one failure (e.g. temporarily change an expected value) to confirm the suite reports FAIL and returns non-zero exit code.

---

## Constraints

- Do not change sentinel matcher or tail extraction logic.
- Self-contained; entry remains `python3 scripts/hao`; zero external dependencies.
- `pkill -f` / `killall` forbidden; tests do not start real agents (unit tests); the tech lead runs live acceptance.
