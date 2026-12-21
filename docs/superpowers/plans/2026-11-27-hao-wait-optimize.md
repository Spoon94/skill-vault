# hao wait optimization: merge wait loops + response payload chain + delete-on-consume for file mode

> Division: the tech lead designs and verifies; the developer implements. The feature branch (contains the PR #12 split; waiting.py is already separate).
> The user has approved the proposal. Prerequisite: the PR #12 split is already on this branch.

## Goals

1. **Merge duplicate wait logic in `_wait_sentinel` and `_wait_lifecycle`** (behavior unchanged, pure refactor).
2. **Make the reply payload a priority chain `summary` → `result.md` → `tail`**, so file becomes the preferred reply channel for peers that can write files.
3. **In file mode, read JSON and delete the result file on return** (consume-and-delete, zero residue).
4. **Keep tail extraction as the fallback for peers that cannot write files** (do not simplify; preserve reply quality).

## Design

### A. Merge wait loops (behavior unchanged)

`_wait_sentinel` (~146 lines) and `_wait_lifecycle` (~115 lines) largely duplicate ledger polling, agent-status gate, backstop, timeout handling, `response_warned`, and `_finish_sentinel`/`_finish_done`. Merge into `_wait_unified(pane, sid, token, timeout, machine, no_agent, accept_unknown, mode)`:

- **Shared**: `_wait_round_rec`, `_wait_common_check`, `_agent_status_gate`, `_sentinel_scan_tail`, `_confirm_sentinel`, `_finish_sentinel`, `_wait_timeout`, `_maybe_warn_unresponsive`.
- **Only the fast-path sentinel search differs by `mode`**: sentinel uses `pane wait-output`; lifecycle uses the `submit_seq` activity gate.
- Unify fast path / backstop into one logic + parameterized scan cadence: **when working, `agent wait` + fallback scan every `WORKING_SCAN_INTERVAL` (10s); when not working, scan normally** (preserving PR #11's scroll fix and W1's herdr timeout handling).
- `_wait_file` stays separate (file-mode logic differs).
- Effect: roughly 100 fewer lines of duplicate code, and eliminates the regression risk of fixing one loop and missing the other (both R13 and the scroll fix once required editing two loops).

### B. Reply payload chain

When `wait`/`ask --wait` returns, choose the reply payload by priority:

1. **Ledger `summary`**: the peer ran `hao done --summary`.
2. **`result.md` file**: the peer wrote a result file → read its contents into the `tail` field, **delete the file and record**.
3. **`tail` extraction**: the peer only printed a sentinel → extract the reply from the screen with the existing `_tail_from_pane_text` (fallback).

Take whatever the peer provided without requiring a specific method; `summary` still comes only from the ledger.

### C. File mode consumes and deletes (behavior change)

Current `--mode file` "keeps the result file after return, deleting it only when `hao result` reads it again". Change to:

- Peer writes `result.md`; once wait detects a non-empty file whose size is stable for two consecutive rounds, **read its contents into the `tail` field**, and **delete the result file, task record, lock, and result directory** (if `tasks/` becomes empty, delete it too).
- The returned JSON carries the reply content directly (`tail`); callers no longer need to read a file.
- Keep the `result_path` field (original path, annotated as already read and deleted).
- Async (`--wake`): the `hao result` command in the wake message performs "read content + delete".

### D. Keep tail extraction as fallback

Keep existing implementations of `_tail_from_pane_text`, `_normalize_for_match`, `_strip_tui_line`, `_prompt_end_line`, and `_is_harness_noise` **without simplification**, as the fallback for peers that cannot write files. tail is no longer the primary path (the primary paths are summary and file).

## Acceptance

- **Tests**: all 372 unit tests pass in both normal and herdr-unreachable modes (update file/payload tests if needed to reflect the new behavior; core completion judgment, sentinel matching, and tail extraction logic are unchanged); integration smoke test passes.
- **Live functional regression (the tech lead)**: default-mode short task, long task (sleep 75), two text-only tasks, tier levels, and file-mode dispatch all work normally.
- **File cleanup verification (the tech lead)**: after file mode returns, result files, records, locks, and result directories under `$TMPDIR/hao-<uid>/tasks` are all deleted, with zero residue.
- **Performance**: no regression in load/wait behavior.

## Constraints

- Do not change the sentinel matcher (`_token_matches`, `_join_wrapped_sentinels`, `SENTINEL_RE`, `_PREFIX_LINE_RE`, `_HEX_CONT_RE`).
- Do not simplify tail extraction (keep current implementation as fallback).
- Self-contained; entry point remains `python3 scripts/hao`; zero external dependencies.
- `pkill -f`/`killall` are forbidden; tests do not start real agents (use stubs + a temporary `HAO_STATE_DIR`); the tech lead runs live acceptance.
