# Modularizing the hao wait kernel (waiting.py)

> Division: the tech lead designs and verifies; the developer implements. The feature branch (based on main 73ae0ae, after PR #11 merged).
> Requirement (user): **guarantee both performance and correctness.**

## Goal

Split the **wait kernel** out of `hao/scripts/hao` (2732 lines) into `hao/scripts/waiting.py` (883 lines), reducing the main file to **1786 lines**. Pure code move, no logic changes.

## Approach: physical file split + exec into the same namespace at load time (verified)

Add `_include_waiting()` to the main file; before `build_parser()`, it **execs `waiting.py` into its own namespace**. All functions/constants remain in the `hao` module namespace.

**Why not a separate-namespace module**: existing tests load the single-file `hao` with `SourceFileLoader` and use `mock.patch.object(hao, …)`, while the offline guard replaces `hao.run_herdr`. With a separate module, internal references inside functions point to **their own module** namespace, so all those patches would fail (`hao._sentinel_check`, `hao.FAST_PATH_SECONDS`, the guard, etc.) and every test and guard would need changes. An exec include preserves one namespace — **none of the 372 tests need changes, guards work as before, and there is zero extra runtime indirection**.

## Completed feasibility verification (the tech lead, <tmp>/poc)

- All 372 unit tests pass in both normal and herdr-unreachable modes.
- The integration smoke test passes.
- 11/11 key functions produce identical output before and after the split (`build_prompt` in three tiers, `_token_matches`, `_normalize_for_match`, `_join_wrapped_sentinels`, `_tail_from_pane_text`, `SENTINEL_RE.pattern`, and scan constants).

## Split boundary

- **Moved to `waiting.py`** (about 883 lines): `_wait_sentinel`, `_wait_lifecycle`, `_wait_file`, `cmd_wait`, `cmd_done`, sentinel matching (`_token_matches`, `_join_wrapped_sentinels`, `_sentinel_check`, `_sentinel_scan_tail`, `_confirm_sentinel`), tail extraction (`_tail_from_pane_text`, `_normalize_for_match`, `_strip_tui_line`, `_prompt_end_line`, `_completion_tail`), wait helpers (`_timeout_detail`, `_wait_round_rec`, `_agent_status_gate`, `_finish_sentinel`, `_finish_done`, etc.), and related constants (`SENTINEL_RE`, `_PREFIX_LINE_RE`, `FAST_PATH_SECONDS`, `WORKING_SCAN_INTERVAL`, `SETTLED_SCAN_INTERVAL`, etc.).
- **Retained in `hao`**: basic utilities (`run_herdr`, `normalize_id`, `label_role`...), name/clear/restore, suggest, `build_prompt`/`cmd_ask`, cancel/abort/stop, mode helpers, status/list/result/clean/doctor, CLI parser/main.

## Implementation steps for the developer

1. `git checkout main && git pull --ff-only` (you should be on the feature branch; if it does not exist yet, create it with `git checkout -b <feature-branch>`).
2. Run the split script the tech lead already verified: `python3 <tmp>/poc_split.py <repo>`. It uses AST to split precisely by function/constant name, generates `hao/scripts/waiting.py`, and rewrites `hao/scripts/hao` (including `_include_waiting`).
3. Check: `hao/scripts/hao` 1786 lines, `hao/scripts/waiting.py` 883 lines, and both files pass `ast.parse`.
4. Run tests: normal environment + herdr unreachable (a herdr stub on PATH that does `exit 1`) + `tests/hao/integration/test_integration.py`; all pass.
5. `git add hao/scripts/hao hao/scripts/waiting.py`, commit `refactor(hao): split the waiting kernel into waiting.py`, push.
6. Brief ≤10 lines (line-count change, test counts in both modes, integration result), then `hao done` per protocol.

## Acceptance (the tech lead)

- 372 tests pass in both modes + integration smoke test.
- Key function behavior is identical before and after the split (re-run the verified method).
- Real-machine functional regression: short task, long task (sleep 75), two text-only tasks, and tier levels all work normally.
- **Performance**: compare `hao` load/startup overhead before and after the split (exec include should add only milliseconds), confirm no regression; runtime code paths in the wait loop are unchanged.
- After passing, the tech lead opens the PR and **does not merge** (the user merges).

## Constraints

- **Pure code move, no logic changes**; do not change any test file; do not change `ledger.py`/`names.py`.
- Self-contained (inside the skill directory); entry point remains `python3 scripts/hao`; zero external dependencies.
- The split script `<tmp>/poc_split.py` is a one-off tool and is **not committed to the repository** (the commit contains only `hao/scripts/hao` and `hao/scripts/waiting.py`).
- `pkill -f`/`killall` are forbidden; tests do not start real agents; the tech lead runs real-machine acceptance.
