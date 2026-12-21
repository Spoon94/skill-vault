# hao formation collaboration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** write "roles + gates + model tiers" formation collaboration into hao, and fix wait-kernel and usability issues exposed by live probes, making formation extensible data.

**Architecture:** docs carry the flow (three scales, five gates, seven handoff artifacts, state-file template, coordinator startup brief); role catalog adds `tech-lead`, and "formation" becomes a data table in `roles.md`, parsed by `names.py`, with new command `hao formation` attaching a set of panes at once; wait kernel gets only two small changes with probe evidence. Do not change protocol, no pipeline commands.

**Tech Stack:** Python 3.9+ stdlib (argparse, re, json, fcntl); unittest; `tests/hao/live/run_live.py` live scenarios; herdr CLI.

**Spec:** `docs/superpowers/specs/2026-11-30-hao-formation-design.md` (same branch).

**Division:** the tech lead writes the plan, reviews, runs live validation rounds (V1–V7); the developer implements Round A–D. All work in worktree `<worktree>` on the feature branch; do not touch the main checkout, do not push to main, do not merge PRs.

## Global Constraints

- hao uses Python stdlib only; `hao` always stays inside the skill directory; never copy, install, or write PATH wrappers.
- Zero runtime residue: task records, result files, locks deleted on consume; no new resident processes.
- Non-goals: automatic context stitching by task id, pipeline commands, summary-length tiering, default timeouts by tier, recording which model an agent uses.
- Role names 7–20 characters (`^[a-z][a-z-]{6,19}$`), tiers only `top`/`mid`/`low`; adding a role changes only `roles.md`.
- Docs have all-Chinese body; commands, flags, field names stay verbatim; `README.md` ≤ 200 lines.
- Every `python3 scripts/hao …` command in doc code blocks must be accepted by `build_parser().parse_args()`.
- Every wait must carry `--timeout`; commits use conventional commits; end commit message with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- Unit tests must pass in both modes: `cd tests/hao && python3 -m unittest discover -s . -p 'test_*.py'`, and again with herdr removed from PATH (`PATH=/usr/bin:/bin /usr/local/bin/python3 -m unittest discover -s . -p 'test_*.py'`; offline guard `hao_test_guard.py` guarantees no real herdr dependency; measured 497 tests in 24 seconds). Statement coverage ≥93% (`python3 tests/hao/tools/coverage.py --fail-under 93`).

## Review Focus

1. `hao formation` given the same position twice, or same pane assigned to two positions: exit 2 and name the duplicate item, changing no pane (Task C2).
2. `hao formation` fails midway (third pane already has someone else's name): already-renamed first two panes must be listed truthfully in output, exit code is the failing step's code (Task C2).
3. Immediate tail scan for a settled peer must not affect an **actively outputting** peer: while `working`, fast path adds no `pane read` (Task B1).
4. A wrapped sentinel from a previous task left on a narrow pane: immediate scan must reject it by token and keep waiting for this task (Task B1).
5. With `ask --timeout 0`, the `next` and wake wait commands must keep `--timeout 0` semantics, not turn into default 1800 (Task B3).

---

## Round A — Documentation (the developer)

Starting point is three drafts the tech lead already wrote: design doc, `hao/references/roles.md` (already has `tech-lead` and "default formation" section), `hao/references/workflow.md` (already rewritten).

### Task A1: Document command guard

**Files:**
- Create: `tests/hao/test_doc_commands.py`
- Test: same as above

**Interfaces:**
- Produces: `extract_hao_commands(text) -> list[str]` (extract command lines starting with `python3 scripts/hao` from markdown code blocks, strip trailing comments; skip lines containing `$(…)`, `|`, `&&`, `;`); `TestDocCommands.test_readme_workflow_skill_commands_parse`.

- [x] **Step 1: Write test**: read `hao/README.md`, `hao/SKILL.md`, `hao/references/workflow.md`, and for each command `hao.build_parser().parse_args(shlex.split(cmd[len("python3 "):]))` must not raise `SystemExit`; placeholders `<shortid>`, `<pane>`, etc. parse as normal strings. Assert extracted command count ≥ 15.
- [x] **Step 2: Run**: `cd tests/hao && python3 -m unittest test_doc_commands -v`. Expect PASS, or identify an unparsable draft command — fix the draft command by command until PASS.
- [x] **Step 3: Mutation check**: change any `--max-lines` in `workflow.md` to `--maxlines`; test must FAIL; revert.
- [x] **Step 4: Commit**: `test(hao): guard every documented hao command with the parser`

### Task A2: SKILL.md

**Files:**
- Modify: `hao/SKILL.md`

- [x] **Step 1:** Change line 32's description of `workflow.md` to "formation collaboration flow, gates, handoff formats, and coordinator startup brief".
- [x] **Step 2:** Add `tech-lead` to the coordinator row of "role catalog".
- [x] **Step 3:** Replace the whole "## Three-tier collaboration flow" section with "## Formation collaboration flow": one line each for three scales; a four-row small table for the four positions of the default formation; one sentence for five gates; no formation for small tasks; point to `references/workflow.md`.
- [x] **Step 4:** Add three conventions: inside a formation always use `--mode file`; put agent waits in the background, `--wake` is only a supplement when the peer calls `hao done`; coordinator relays without retelling, architect is not a waiting party.
- [x] **Step 5:** In frontmatter `description`, after "run a plan/decompose/implement/review workflow" add ", or set up a gate-reviewed team (plan gate, delivery gate)".
- [x] **Step 6: Run** `test_doc_commands` and `test_phase_d9`; after PASS commit: `docs(hao): describe the formation workflow in SKILL.md`

### Task A3: README.md

**Files:**
- Modify: `hao/README.md`

- [x] **Step 1:** Positioning paragraph (line 3): 27 → 28; change the three things to "role catalog (28 tiered roles, including default formation), tier-based dispatch, task-level wait"; add one sentence "collaboration flow has gates: requirements confirmation, plan gate, delivery gate, final review, acceptance".
- [x] **Step 2:** Replace "minimal three-tier match" code block in "30-second quick start" (five lines plan→decompose→implement→initial review→final review) with four lines of `hao name … --role …` (`orchestrator` / `architect` / `tech-lead` / `developer`) plus one sentence "send the coordinator startup brief from `references/workflow.md` to the coordinator to begin".
- [x] **Step 3:** Role catalog table: add `tech-lead` to the coordinator row; "27 roles in five groups" → 28.
- [x] **Step 4:** Add two items to "things to know before dispatch": inside a formation always use `--mode file` (result file stable means done, independent of `hao done`, unaffected by pane width); put agent waits in background (foreground commands subject to tool timeout, default 120 seconds). Keep "give `low`-tier roles a short `--timeout`".
- [x] **Step 5:** Update comments for `workflow.md` and `roles.md` in directory tree; update test counts to actual results.
- [x] **Step 6: Run** `test_doc_commands`, `test_phase_d9` (flag guard), `wc -l hao/README.md` ≤ 200; read through: can a new reader run a formation from it? Commit: `docs(hao): README around the formation workflow`

### Task A4: Role catalog assertions

**Files:**
- Modify: `tests/hao/test_roles.py`

- [x] **Step 1:** Rename `test_catalog_has_27_roles_in_three_tiers` to `…28…`, assert 28; add `self.assertEqual(names.tier_of("tech-lead"), "mid")` to `test_tier_of_known_and_unknown`.
- [x] **Step 2: Run all unit tests (both modes)**, after PASS commit: `test(hao): tech-lead joins the role catalog`

**Round A acceptance (the tech lead):** check every design §2–§8 point has a landing place in `workflow.md`; spot-check 10 facts against code; run README quick-start example verbatim on a live machine.

---

## Round B — Wait kernel and usability (the developer)

### Task B1: Immediate wrapped-aware tail scan for settled peers

**Files:**
- Modify: `hao/scripts/waiting.py:632-658` (the `else` branch of `_wait_unified` fast path)
- Test: `tests/hao/test_wait_settled_scan.py` (new)
- Test: `tests/hao/live/run_live.py` (new scenario)

**Interfaces:**
- Consumes: existing `_sentinel_scan_tail(pane, token, sid, machine) -> (matched_line | None, error_rc | None)`.
- Produces: behavior change — in sentinel mode, when peer status is `idle`/`done` and `pane wait-output` has no hit, call `_sentinel_scan_tail` in the same round; `working` branch untouched.

- [x] **Step 1: Write failing tests** (stub `run_herdr`: `agent get` returns `done`; `pane wait-output` times out; `pane read` returns two lines `  HAO_DONE` and `  hao-<16hex>`):
  - `test_settled_wrapped_sentinel_found_within_short_timeout`: `hao.main(["wait", "<pane>", "--token", sid, "--timeout", "5", "--json"])` returns 0, `status=done`, total elapsed < 5 seconds.
  - `test_working_peer_gets_no_extra_pane_read`: while status `working`, fast path has no `pane read` call (reuse count method from `test_wait_scroll.py`).
  - `test_settled_scan_rejects_stale_wrapped_sentinel`: screen shows another task's wrapped sentinel → keep waiting until timeout, exit 4.
- [x] **Step 2: Run** confirm first test FAIL (currently must wait for 30s backstop scan).
- [x] **Step 3: Implement**: after `ml, errc, stale = _sentinel_check(...)` and `if stale:` add: `if not ml and last_status in ("idle", "done"): last, serr = _sentinel_scan_tail(...); if serr is not None: return serr; ml = last`. Comment: settled peer is not outputting, reading it does not flip screen (PR #11 fixed actively outputting panes); waits shorter than 30s never reached backstop scan before.
- [x] **Step 4: Run** all unit tests both modes; `python3 tests/hao/tools/coverage.py --fail-under 93`.
- [x] **Step 5: Live scenario**: add `settled_wrapped_sentinel_short_timeout` to `run_live.py` (model-independent deterministic scenario: self-started shell pane + seeded record + `printf` printing `HAO_DONE` and token on two lines; `hao wait --timeout 8 --no-agent` returns `status=done` within 8 seconds). Run on unfixed code to confirm it catches the problem, then after fix.
- [x] **Step 6: Commit**: `perf(hao): scan a settled peer's tail immediately so wrapped sentinels need no 30s`

### Task B2: `ask` `next` and wake commands carry directly executable wait

**Files:**
- Modify: `hao/scripts/hao:742-744` (non-`--wait` output)
- Modify: `hao/scripts/waiting.py:915-917` (`cmd_done` wake text)
- Test: `tests/hao/test_phase_d7.py:46` (update expectation); add ask `next` assertion in `tests/hao/test_phase_c1c2.py` or new file

**Interfaces:**
- Produces: `ask` output `next` becomes `f"{hao_command()} wait {pane} --token {shortid} --mode {mode} --timeout {timeout} --json"` (append ` --machine {machine}` when `machine` non-empty); `cmd_wait` JSON still has `role`, `tier`, `max_lines`. Wake text appends ` --mode {mode}` when `mode != "sentinel"`.

- [x] **Step 1: Write failing tests**: ask default timeout → `next` ends with `wait <pane> --token <shortid> --mode sentinel --timeout 1800 --json`; `--timeout 0` → `--timeout 0`; `--mode file` → `--mode file`; wake text (file mode) carries `--mode file`.
- [x] **Step 2: Run** confirm FAIL.
- [x] **Step 3: Implement** two strings; append to the `hao done` line in full brief: "(this is the only path by which the waiter can return immediately)".
- [x] **Step 4: Run all unit tests both modes**; `grep -rn "hao wait {pane}" hao/scripts` confirm no old format remains. Commit: `feat(hao): ask returns a ready-to-run wait command`

### Task B3: File-mode polling cadence (measure before changing)

**Files:**
- Modify: `hao/scripts/waiting.py:725-800` (`_wait_file`)
- Test: `tests/hao/test_wait_file_cadence.py` (new)

**Interfaces:**
- Produces: while peer is `working`, `_wait_file` uses `run_herdr(["agent", "wait", pane, "--until", "idle", "--until", "done", "--until", "blocked", "--timeout", "2000"])` each round instead of `time.sleep(1)`; when peer `idle`/`done`, keep 1-second cadence (result-file stability check needs two reads ≥1 second apart).

- [x] **Step 1: Measure baseline**: use herdr wrapper counting method in `tests/hao/live/` (see `docs/superpowers/plans/2026-11-27-hao-wait-scroll.md`) to measure a 60-second file-mode wait (peer working): `agent get` calls per second. Write the number below this task.
- [x] **Step 2: Write failing tests**: stub `run_herdr` records call sequence; while peer `working`, loop contains `agent wait … --timeout 2000` and `agent get` calls ≤ 6 in 10s; peer `done` with stable file returns within ≤3s.
- [x] **Step 3: Implement** (if baseline already ≤0.5 calls/sec do not implement, only record).
- [x] **Step 4: Run all unit tests**; run live `run_live.py --quick`. Commit: `perf(hao): block on agent state while a file-mode peer is working`

### Task B4: Missing completion signal can be discovered (hint only, does not judge completion)

Source: a coordinator of another project reported through hao: maker had long finished (commit pushed, report written), yet 4 tasks in the ledger stayed `running` for ~24 hours because the peer never called `hao done`. Current `hao wait` only tells the caller at `--timeout` with exit 4 that "the peer is actually already done".

**Files:**
- Modify: `hao/scripts/hao` (`cmd_status`)
- Modify: `hao/scripts/waiting.py` (JSON payload of `_wait_timeout`)
- Test: `tests/hao/test_phase_c1c2.py` or new `tests/hao/test_missing_done.py`

**Interfaces:**
- Produces: `hao status <target> --json` adds boolean field `suspected_missing_done` to each `running` task: true when peer `agent_status` is `idle`/`done`; when true, top level adds `next` whose value is `herdr pane read <pane>`. Text mode adds one line "peer settled but task <sid> still running: may have missed completion signal; run herdr pane read <pane> first".
- `hao wait` timeout (exit 4) JSON error payload adds `suspected_missing_done: true` when `agent_status` is `idle`/`done` and this task ever observed `working`; **do not** return early or auto-judge completion (v3 trade-off unchanged: temporarily idle is not completion).

- [x] **Step 1: Write failing tests**: running record + status stub `done` → `status --json` task's `suspected_missing_done` true and top-level `next` ends with `herdr pane read <pane>`; status stub `working` → field false, no `next`; wait timeout payload has field when "working then done, no signal", absent when "always working".
- [x] **Step 2: Run** FAIL.
- [x] **Step 3: Implement** two places.
- [x] **Step 4: Run all unit tests both modes**; add `suspected_missing_done` note to README `status` row. Commit: `feat(hao): flag a settled peer whose task is still running`

### Task B5: Narrow panes automatically switch to file mode

**Files:**
- Modify: `hao/scripts/hao` (`build_parser` `ask --mode`, `wait --mode` defaults become None; `cmd_ask`, `cmd_wait`)
- Test: `tests/hao/test_narrow_file_mode.py` (new); `tests/hao/test_phase_r.py:219` (existing narrow-pane warning test becomes "old warning only when sentinel explicit")

**Interfaces:**
- Produces: `cmd_ask(..., mode=None, ...)` — when `mode` is None: target width known and < 40 columns → `file`, else `sentinel`; when auto-switching to file mode, stderr line `hao ask: warning: target pane <pane> is N columns (<40); using file mode for this task so completion does not depend on the text sentinel`; `ask` JSON (sync and async) adds field `mode`. Explicit `--mode` keeps old behavior (including original narrow-pane warning text).
- `cmd_wait(target, token, timeout, mode=None, machine, ...)` — when `mode` is None, use `mode` from ledger record, else `sentinel`. Thus a caller can still run `hao wait <pane> --token <shortid>` for a task auto-switched to file mode and wait in file mode.
- `lifecycle` still must be explicit and use `--wait` (behavior unchanged).

- [x] **Step 1: Write failing tests** (stub `run_herdr`):
  - `test_ask_narrow_defaults_to_file_mode`: width 25, no `--mode` → prompt contains result-file path, ledger `mode == "file"`, JSON `mode == "file"`, stderr contains `using file mode`, not old text `text sentinel may be unrecognized`;
  - `test_ask_wide_defaults_to_sentinel`: width 80, no `--mode` → behavior unchanged, JSON `mode == "sentinel"`;
  - `test_ask_explicit_sentinel_on_narrow_keeps_old_warning`;
  - `test_wait_defaults_to_record_mode`: record `mode=file`, `wait` without `--mode` → uses `_wait_file` (done once result file stable);
  - `test_wait_without_record_defaults_to_sentinel`.
- [x] **Step 2: Run** FAIL.
- [x] **Step 3: Implement**. Note: `cmd_ask --wait` inline wait must pass resolved `mode` to `cmd_wait`.
- [x] **Step 4: Run all unit tests both modes**, `test_doc_commands`, `test_phase_d9`; live: on a 25-column shell pane dispatch a task writing a result file without `--mode`; `wait` without `--mode` retrieves it. Commit: `feat(hao): narrow panes default to file mode`

### Task B6: File mode also accepts text sentinel (union of three completion channels)

Source: validation round V4. Worker (low-tier model) did the work correctly (commit, line count, main checkout clean all met), but wrote the result file into the wrong task directory — the id segment in its logged path was the 19-character placeholder literal, not 12 hex digits. File-mode wait does not read screen, so its printed sentinel could not rescue it either; both waits timed out. In this environment, any action requiring the peer to retell an id (`hao done --token`, result file path) is unreliable for weak models; **printing sentinel is the one thing they do most reliably**.

**Files:**
- Modify: `hao/scripts/waiting.py:725-800` (`_wait_file`)
- Test: `tests/hao/test_wait_file_sentinel.py` (new)

**Interfaces:**
- Produces: each round in `_wait_file`, after `agent get`, if `agent_status` is `idle`/`done`, call `_sentinel_scan_tail(pane, token, sid, machine)`; on hit and `_confirm_sentinel(pane, token, sid, machine, False)` confirmation, return via `_finish_sentinel(l, sid, conf, pane, token, machine, prompt=prompt)` — payload priority unchanged (ledger `summary` → result file into `tail` → screen `tail`), and returned JSON adds `"via": "sentinel"` (file channel completion `"via": "file"`, ledger channel `"via": "ledger"`); text mode does not print that field. A pane with no agent (`agent get` returns `agent_not_found`, `st` is None) is not scanned, avoiding shell echo being taken as sentinel.

- [x] **Step 1: Write failing tests** (stub `run_herdr`; record `mode=file`, `result_path` points to missing file; `agent get` returns `done`; `pane read` returns screen containing this task's full sentinel):
  - `test_file_mode_completes_on_text_sentinel`: `hao.main(["wait", "<pane>", "--token", sid, "--mode", "file", "--timeout", "5", "--json"])` returns 0, `status=done`, `via == "sentinel"`, `tail` contains screen reply;
  - `test_file_mode_still_prefers_result_file`: result file stable and screen also has sentinel → `via == "file"`, `tail` is file content;
  - `test_file_mode_shell_pane_does_not_scan`: `agent get` returns `agent_not_found`, screen has echoed sentinel → does not return because of it, still judges by file stability.
- [x] **Step 2: Run** confirm first test FAIL.
- [x] **Step 3: Implement**; note Task B1's "settled peer immediate scan" is for sentinel mode, here it is file mode, logic can share helper `_settled_sentinel(pane, token, sid, machine, no_agent)`.
- [x] **Step 4: Run all unit tests both modes**, coverage; change `hao/README.md` "waiting and results" file-mode sentence to "any of result file, ledger `done`, or screen sentinel completes". Commit: `feat(hao): file mode also accepts the text sentinel`

### Task B7: `hao done` no longer needs token

Source: validation round V1 (coordinator `hao done` reported invalid token) and V4b (worker printed sentinel three times, none equal to task token). Claude Code on this machine renders hex ids as `{{SECRET_…}}` placeholders, and weak models retell them unreliably. The peer does not actually need to know the id: its own `HERDR_PANE_ID` can locate the task.

**Files:**
- Modify: `hao/scripts/waiting.py:875-933` (`cmd_done`)
- Modify: `hao/scripts/hao` (`_done_run` allows omitting token; remove `--token` from done command in both branches of `build_prompt`)
- Modify: `hao/scripts/ledger.py` (new method)
- Test: `tests/hao/test_done_by_pane.py` (new); golden fixtures and existing tests asserting `done --token`
- Docs: `done` row in `hao/README.md`, `hao/SKILL.md` conventions, `hao/references/protocol.md`

**Interfaces:**
- Produces (`ledger.py`): `Ledger.running_for(target) -> list[dict]` — records with status `running` and `target` equal to given pane, ascending by `created`.
- Produces (`waiting.py`): `cmd_done(token, summary, final=False)` when `token is None`: take `os.environ.get("HERDR_PANE_ID")`; if missing `fail(2, "token required when HERDR_PANE_ID is unset")`; if `running_for(pane)` empty `fail(3, f"no running task on {pane}")`; else take **latest** record (max `created`). Explicit `--token` behavior unchanged.
- Briefs: command in full brief and top-tier brief becomes `{hao_command()} done --summary "<…>"` (no `--token`).
- Conflict rule in docs: one in-flight task per pane is a convention; if multiple running, `done` lands on the latest one.

- [x] **Step 1: Write failing tests**: no token + `HERDR_PANE_ID=<pane>` + one running → rc 0, ledger marks that task `done` and writes `summary`, stdout sentinel is that task's token; two running → latest becomes done; no running → exit 3; no token and no `HERDR_PANE_ID` → exit 2; old `--token` usage still passes; text in both `build_prompt` branches no longer contains `done --token`.
- [x] **Step 2: Run** FAIL.
- [x] **Step 3: Implement**; update golden fixtures.
- [x] **Step 4: Run all unit tests both modes**, `test_doc_commands`, `test_phase_d9`; README `done` row becomes `hao done [TOKEN] [--token TOKEN] [--summary TEXT] [--final] [--json]` and explains "when TOKEN omitted, use the latest running task on caller's pane". Commit: `feat(hao): hao done finds the task by the caller's pane`

### Task B8: Result-file path no longer contains id

Source: validation round V4 (worker wrote result file into wrong task directory).

**Files:**
- Modify: `hao/scripts/ledger.py` (add `pane_result_path(pane)` next to `state_dir()`)
- Modify: `hao/scripts/hao` (`cmd_ask` file mode: use new path, delete old file before dispatch)
- Modify: `hao/scripts/hao` (`cmd_clean`: clean orphan result files)
- Test: `tests/hao/test_pane_result_path.py` (new)

**Interfaces:**
- Produces (`ledger.py`): `pane_result_path(pane) -> str` — `os.path.join(os.path.dirname(state_dir()), "results", re.sub(r"[^A-Za-z0-9._-]", "_", pane) + ".md")`; create `results/` dir (0700) if needed.
- `cmd_ask` file mode: `result_path = _led.pane_result_path(pane)`; delete the file before dispatch if it exists (ignore delete failure); ledger `result_path` records this path. `_wait_file` logic unchanged; its original `state_dir/<sid>/result.md` fallback retained.
- `cmd_clean`: after record tidy, delete result files under `results/` with no corresponding running record (`target` equal to that pane); `--dry-run` only lists.
- The brief sentence "please write the final result completely to file {result_path}" is unchanged, only path changes: path no longer has hex id.

- [x] **Step 1: Write failing tests**: file-mode ask prompt contains path ending in `results/<pane>.md`, not `tasks/<12hex>/result.md`; pre-existing old result file deleted before dispatch and deletion happens before `agent prompt` (stub records call order); result file stable then wait returns and deletes file; `hao result <shortid>` still reads; `clean` deletes orphan result files, keeps ones with running records; `--dry-run` does not delete.
- [x] **Step 2: Run** FAIL.
- [x] **Step 3: Implement**.
- [x] **Step 4: Run all unit tests both modes**; update README file-mode row and `references/protocol.md` with new path. Commit: `feat(hao): per-pane result path with no task id to copy`

---

## Round C — Extensibility (the developer)

### Task C1: Formation becomes data

**Files:**
- Modify: `hao/references/roles.md` (change "default formation" section to data table + explanation)
- Modify: `hao/scripts/names.py`
- Test: `tests/hao/test_roles.py`

**Interfaces:**
- Produces (`names.py`):
  - `_load_formations(path=None) -> dict[str, dict[str, str]]`: `{formation name: {position key: role name}}`, preserving file order; raises `ValueError` if role not in `ROLES`.
  - `FORMATIONS = _load_formations()`; `def formation_of(name) -> dict | None`.
  - Data-table format (one standalone table in `roles.md`, fixed header):

    ```markdown
    | Formation | Position | Role |
    |---|---|---|
    | `standard` | coordinator `coordinator` | `orchestrator` |
    | `standard` | architect `architect` | `architect` |
    | `standard` | tech lead `tech-lead` | `tech-lead` |
    | `standard` | worker `worker` | `developer` |
    ```

    Row regex: `^\|\s*`([a-z][a-z-]*)`\s*\|\s*[^|`]*`([a-z][a-z-]*)`\s*\|\s*`([a-z][a-z-]*)`\s*\|\s*$`.

- [x] **Step 1: Write failing tests**: `names.FORMATIONS["standard"] == {"coordinator": "orchestrator", "architect": "architect", "tech-lead": "tech-lead", "worker": "developer"}` (with same key order); `formation_of("standard")` returns same dict, `formation_of("nope")` is None; formation row in temporary roles.md referencing nonexistent role → `_load_formations(path)` raises `ValueError`.
- [x] **Step 2: Run** FAIL.
- [x] **Step 3: Implement** data table and parser; keep explanatory text in "default formation" section (replace role, split in two, special gate, merge and non-merge).
- [x] **Step 4: Run** PASS. Commit: `feat(hao): formations as data in roles.md`

### Task C2: `hao formation` command

**Files:**
- Modify: `hao/scripts/hao` (new `cmd_formation`; `build_parser` adds subcommand and alias `fm`; `_CMD_ALIASES` adds `"fm": "formation"`)
- Modify: `hao/README.md` (add one row to command table)
- Modify: `hao/references/workflow.md` ("one full cycle" uses `hao formation` to attach at once)
- Test: `tests/hao/test_formation_cmd.py` (new)

**Interfaces:**
- Produces: `cmd_formation(name, pairs, names_list, force, dry_run, machine) -> int`.
  - CLI: `hao formation [name] [position=target ...] [--names a,b,c] [--force] [--dry-run] [--machine MACHINE] [--json]`.
  - `name` omitted: list formations and positions (`--json` outputs `{"formations": {...}}`), exit 0.
  - `--names` count must equal `pairs` count, matched in `pairs` order; name rules same as `hao name`.
  - Any validation failure exits 2 and names the offending item on stderr: unknown formation (lists available), unknown position, missing position, duplicate position, duplicate pane, `--names` count mismatch.
  - For each position call existing `cmd_name(target, name, role, force, dry_run, machine)`; stop on first failure: JSON outputs `{"ok": false, "formation": name, "applied": [...], "failed": {"position", "pane_id", "error"}}`, exit code is that step's code.
  - Success: `{"ok": true, "formation": name, "assigned": [{"position", "name", "pane_id", "role", "tier", "label"} ...]}`; text mode prints the same table (directly pasteable into state file).
  - `--dry-run`: validate and preview only, change no pane.

- [x] **Step 1: Write failing tests** (stub `run_herdr`, using `run_cli`/`state_stub` style from `test_phase_c1c2.py`):
  - `test_lists_formations_without_name`;
  - `test_dry_run_assigns_all_positions`: four panes, `--names heron,falcon,osprey,wren`, `--dry-run --json` → ok, four assigned rows, no `pane rename`/`agent rename` calls;
  - `test_missing_position_is_exit_2_and_names_it`;
  - `test_duplicate_position_or_pane_is_exit_2` (Review Focus 1);
  - `test_partial_failure_reports_applied` (third pane already has same name → exit 6, applied two items, failed one; Review Focus 2);
  - `test_names_count_mismatch_is_exit_2`.
- [x] **Step 2: Run** FAIL.
- [x] **Step 3: Implement** `cmd_formation` and parser entry; add `hao formation [NAME] [POSITION=TARGET ...] [--names a,b] [--force] [--dry-run] [--machine MACHINE] [--json]` to README command table; add `fm` to short-alias row.
- [x] **Step 4: Run all unit tests both modes** (including `test_phase_d9` flag guard, `test_doc_commands`). Commit: `feat(hao): hao formation names a team in one command`
- [x] **Step 5: Live** (run by the tech lead at acceptance): on the four panes of `<tab>`, first `--dry-run` then real run; `hao list` shows four labels; `hao restore --dry-run` can restore.

---

## Round D — Performance facts for docs (the developer)

CLI startup measurement (the tech lead, 2026-11-30): `hao status --json` median 140ms, of which Python interpreter startup ~50ms, compiling two scripts ~30ms, `names.md` vocabulary parsing only 2ms — not worth lazy-loading. Add these numbers to a "performance note" subsection (≤3 lines) at the end of `references/protocol.md`, noting that file-mode wait does not read screen, and wrapped sentinels on a settled peer are recognized within 1–2 seconds (after Task B1). Commit: `docs(hao): record CLI latency facts`.

---

## Round E — Issues exposed by live suite (the developer, 2026-12-01)

Added after the tech lead ran `run_live.py --quick` and got 36 PASS / 6 FAIL / 1 SKIP; five commits: `54a718c` (5s result-file grace after sentinel confirmation), `71ce4ef` (immediate tail scan for any non-working/blocked peer, covering agent-less shell panes), `7a51d66` (`clean` deletes empty `results/` and state root), `51a3c3b` (suite's hard-coded names changed to unused ones), `9c30937` (two non-sentinel scenarios switched to file mode). After that, full live suite 45 PASS / 0 FAIL / 1 SKIP.

## Live validation rounds (the tech lead; append each round's results to "validation record" at end of this file)

Four example panes: coordinator `<pane>` heron (low-tier model), architect `<pane>` falcon (top-tier model), tech lead `<pane>` osprey (top-tier model, temporarily `project-manager`), worker `<pane>` wren (low-tier model). At each round end use `agentsview session usage <id> --no-sync --json` to measure each role's tokens.

| Round | Scenario | What it validates | Status |
|---|---|---|---|
| V1 | Protocol probes A1–A4 | Whether each model completes the protocol; nested wake chain | Done, see design §11 |
| V2 | Design dual review R1–R2 | Gate judgment quality of architect and tech lead | Done, see design §11 |
| V3 | Standard formation full cycle | Coordinator startup brief, five gates, state file, background wait; targets two small changes beyond Task B2 (implemented by formation, separate the feature branch, merged after review) | Done (old kernel; G0–G3 left rulings, coordinator segment taken over by the tech lead) |
| V4 | Lightweight direct dispatch | Caller → worker, `--mode file`, short timeout and exit 4 handling | Done (work done correctly, signal not delivered; artifact `599675e` merged) |
| V5 | Rework and escalation | Task card includes easily missed criteria; delivery gate returns, escalates to coordinator after two | Done (new kernel; plan gate returned twice→reported→architect revised plan→third pass; artifact `dbf367d` merged) |
| V6 | Parallel workers and merge | Two workers each with a worktree (the tech lead starts another worker pane), tech lead merges then reruns acceptance | Done (new kernel; Claude Code and pi parallel, merge exposed red baseline and escalated, one final-review return then rework passed; protocol.md field quick table merged) |
| V7 | Special gate | Change involves trust boundary and input handling, add independent `auditor` (the tech lead starts another top-tier-model review pane) | Done (new kernel; initial review gave sole must-fix item → rework → same review role re-review passed → final review returned once → rework → round 2 re-review and final review passed; fix merged) |

V3 target changes (implemented by formation; the developer does not do these two):

- **Task V3-a: In file mode, do not query width or emit narrow-pane warning.** `cmd_ask` skips `pane_width()` and `warn_narrow_pane()` when `mode == "file"`; output omits `target_cols`. Tests: add `test_ask_file_mode_skips_width_and_warning` to `tests/hao/test_phase_r.py` (stub width 25 → no warning on stderr, no `target_cols` in JSON).
- **Task V3-b: Top-tier brief `--summary` description.** In `build_prompt` top branch change `--summary "<conclusion>"` to `--summary "<the conclusion itself, not a description like 'I have given...'>"`. Tests: update existing test asserting that string (`grep -n '<conclusion>' tests/hao`).

V4–V7 target tasks (all small, real doc changes verifiable by command, merged into the feature branch by the tech lead after passing; done on the feature branch to avoid sharing a worktree with the developer's Round A):

| Round | Target task | Scenario points |
|---|---|---|
| V4 | Add "performance note" section at end of `hao/references/protocol.md` (≤8 lines, numbers from this plan's "validation record") | Caller dispatches directly to worker, `--mode file --timeout 300`; also dispatch a short-timeout task without `--mode`, `--timeout 20`, to validate exit 4 handling path |
| V5 | Add a `## File mode scenarios` section to `tests/hao/live/README.md` (≤25 lines, change only this file, no other lines) | Task card includes two easily missed criteria (edit only one file, no more than 25 lines), observe delivery gate return, escalate to coordinator when second still fails |
| V6 | Two independent small sections: A add "common troubleshooting" to `hao/references/workflow.md` (≤20 lines); B add "wait return field quick table" to `hao/references/protocol.md` | Two workers each with a worktree (second pane started by the tech lead), tech lead merges then reruns unit tests on merged branch, then sends to final review |
| V7 | Security review of Round C `hao formation` argument parsing (pure review, no code changes) | Tech lead prepares review sheet, `auditor` (the tech lead starts separate review pane) outputs "pass / must-fix items", then final review |

---

## Closing (the tech lead)

1. Full: unit tests both modes, coverage, integration smoke, `run_live.py` complete run (zero residue).
2. Run README quick-start example and `hao formation` verbatim on live machine; `git status` clean, `git worktree list` has no extras.
3. Full check of docs against real CLI surface (all parser flags and README command table).
4. Push branch, `gh pr create --base main`, wait for user merge.

## Validation record

(Append per round: time, scenario, gate rulings, per-role tokens, issues found and handling.)

- **CLI startup baseline (2026-11-30)**: `status --json` 140ms, `list --json` 117ms, `doctor --json` 160ms (median of 5 each).
- **Per-role tokens for V1 + V2 (2026-11-30, agentsview)**: totals for probes A1–A4 and design dual review.

  | Role | Model | Calls | Processed | Output | Output share | Peak context |
  |---|---|---|---|---|---|---|
  | Coordinator | low-tier model | 6 | 213 thousand | 52.8 thousand | 24.8% | 61 thousand |
  | Architect | top-tier model | 5 | 153 thousand | 9.6 thousand | 6.3% | 39 thousand |
  | Tech lead | top-tier model | 7 | 272 thousand | 17.2 thousand | 6.3% | 55 thousand |
  | Worker | low-tier model | 3 | 89 thousand | 6.0 thousand | 6.8% | 32 thousand |

  The cheapest coordinator produced the most tokens (5.5× the architect) because its pane ran max effort; one reporting step reasoned for 25k tokens and took 7.7 minutes. In short sessions reasoning overhead is high (6%–25%), in long sessions context re-reading dominates (0.3% last round); both point to the same conclusion: **how many tokens a role uses depends mainly on how many times it is called, how big each context is, and how high its reasoning effort is**, not much on model price.
- **V1 addendum: coordinator copied the `hao done` task id wrong.** In A3b its final `hao done` reported "invalid token", so per brief convention it only printed the report and sentinel without retrying (correct); but the pane was only 26 columns then, sentinel wrapped onto two lines, and text channel could not recognize it either. Ledger record stayed running; the tech lead cancelled it later. Conclusion: for a coordinator like a low-tier model, file mode is not optional — its report must be retrieved via result file, not by its getting the id right.
- **Environment fact (2026-11-30): Claude Code on this machine renders hex ids as `{{SECRET_…}}` placeholders.** The peer model sees a placeholder instead of the real id, and only repeating the placeholder exactly restores it. The top-tier models and the developer (a low-tier model) repeated stably; the coordinator's `hao done` reporting invalid token and the V4 worker writing the result file into the wrong directory both resulted from weak models not repeating it exactly. Any completion action requiring the peer to retell id (`hao done --token`, result file path) is unreliable for weak models; printing sentinel is the one thing they do most reliably. Hence Task B6: file mode also recognizes text sentinel.
- **V4b (exit 4 path, 2026-11-30 23:41–23:44): worker printed sentinel on a 141-column wide pane, yet `hao wait --timeout 150` still could not recognize it.** Comparing its session transcript with the task token (without printing id): of three outputs, one was the unrecovered placeholder literal, two were only 11 hex digits after `hao-`, none equal to the task token. The short-timeout run (15 seconds) followed docs to run `hao status` then continue waiting, process was correct, but sentinel channel was already broken for it.
- **Root cause (confirmed around 2026-12-01 00:00): the shared Claude Code agent on this machine renders hex ids as `{{SECRET_…}}` placeholders, and placeholder-to-real mapping is shared across sessions and can be rebound.** Direct evidence: the developer (low-tier model, had written result files correctly twice before) wrote Round B's report into the coordinator task's directory; when coordinator waited for "list execution complete" the `tail` it got was the developer's report; when coordinator itself called `hao done` its token was assembled as "placeholder + half literal". Conclusion: **any completion channel requiring peer to retell id is unreliable, independent of model strength**. Hence Task B7 (`hao done` needs no token, finds latest task by caller pane), B8 (result file named by pane, no id); B6 makes file mode also recognize sentinel. All three landed in Round C and were individually verified by the tech lead live (token-less done, file deleted on consume).
- **V3 (standard formation full cycle, from 2026-11-30 23:25, using installed old hao)**: coordinator dispatched step one 5 minutes after receiving startup brief; architect wrote numbered acceptance commands (A1–A6), risks, and non-goals in 6 minutes; tech lead wrote three self-contained task cards; architect's plan gate ruled "A1–A6 all covered by T1–T3, no gaps". Worker finished T1 test-first (commit `a34e736`) but wrote delivery sheet into wrong directory (old path contained id). Tech lead's background wait hit 900 seconds, then per rule read screen to recover, checked worker session transcript for "FAIL before implementation, PASS after", T1 passed delivery gate (with note), also registered an unrelated baseline defect with three ruling options without fixing it unasked. Coordinator was given crossed content while waiting for tech lead, stopped and reported per rule without redispatch — it was right; the old kernel was wrong. Remaining steps (T2, T3, final review) taken over by the tech lead to coordinate completion. Per-role tokens in summary at end of this section.
- **V3 closing (2026-12-01 00:52–01:08)**: tech lead put all three cards through delivery gate (T2, T3 each reran acceptance commands, checked commit scope, fetched "FAIL before implementation" evidence from worker transcripts), submitted review sheet (`7be628c`); the tech lead dispatched final review with new kernel, architect returned "pass" within 15 lines and gave one ruling per risk and uncertainty in review sheet (195 seconds, `via=file`). Only `426470d` (top-tier brief `--summary` description) in the artifacts was not upstream; cherry-picked as `74a54fa`; the other two commits duplicate upstream B5, A4 and were not merged.
- **Cumulative per-role tokens through V3 (agentsview, including V1–V4)**:

  | Role | Model | Calls | Processed | Output | Peak context |
  |---|---|---|---|---|---|
  | Coordinator | low-tier model | 36 | 3.74 million | 100 thousand | 153 thousand |
  | Architect | top-tier model | 21 | 1.32 million | 26 thousand | 93 thousand |
  | Tech lead | top-tier model | 64 | 7.28 million | 142 thousand | 166 thousand |
  | Worker | low-tier model | 56 | 3.03 million | 40 thousand | 73 thousand |

  The most expensive model processed least (architect amount is 18% of tech lead), the distribution the design wanted. Tech lead took the most rounds: besides decomposition, it reran acceptance for each delivery and dug session transcripts for evidence of transport-layer defects.
- **V5 (rework and escalation, 2026-12-01 01:07–01:38, all four panes on new kernel on the feature branch, panes all only about 25 columns then)**: goal was to append a "file mode scenarios" section to `tests/hao/live/README.md`. Plan gate returned first time (task card lacked executable acceptance commands, human-judgment item A5's judgment location conflicted with flow, A6 no task coverage), coordinator relayed verbatim to tech lead; second time returned again (architect's own proposal text conflicted with task list), coordinator stopped per brief and reported to the tech lead with evidence. the tech lead ruled "have architect revise proposal then re-review", third pass (01:28). Worker first round passed delivery gate (`dbf367d`, +6 lines), **delivery sheet automatically retrieved for the first time (`via=file`, never relied on `hao done`)**; final review passed (01:38). Total 31 minutes, the tech lead intervened with only one ruling. Two takeaways: (1) startup brief step 3 only said "stop at second return", missing design's "architect revises then re-reviews once", now added to `workflow.md`; (2) architect explicitly wrote "must not deliberately create failures just to rehearse return", so delivery gate did not artificially trigger return; rework path was truly triggered by plan gate.
- **V6 (parallel workers and merge, 2026-12-01 01:45–02:58, new kernel)**: two independent small sections; tech lead dispatched two cards in the same second to Claude Code worker wren and pi worker robin (the tech lead starts another pane); both background waits returned before gates, each passed first round; after `git merge` of B's branch in A's worktree and rerunning unit tests, exposed that verification branch was based on pre-fix commit (`test_roles` 27≠28, red baseline) — tech lead stopped and reported, coordinator relayed to architect, architect ruled one-time narrow exemption and added one card; final review returned first time (two definitions in new table conflicted with facts), rework card dispatched to pi worker, merged again, re-review passed. 73 minutes, the tech lead did not intervene at all. Baseline mismatch (worktree starts one commit apart) was also found first by tech lead, architect ruled ff-only alignment.
- **Final numbers (2026-12-01, after V7 merged)**: see "final review" at end of this file.
- **Cumulative per-role tokens (agentsview, V1–V7, counted from each role's session start)**:

  | Role | Model | Calls | Processed | Output | Peak context |
  |---|---|---|---|---|---|
  | Coordinator | low-tier model | 207 | 44.81 million | 196 thousand | 331 thousand |
  | Architect | top-tier model | 91 | 12.48 million | 73 thousand | 233 thousand |
  | Tech lead | top-tier model | 204 | 47.50 million | 442 thousand | 391 thousand |
  | Worker | low-tier model | 89 | 6.14 million | 72 thousand | 117 thousand |
  | Review role (only ran V7) | top-tier model | 17 | 840 thousand | 58 thousand | 74 thousand |

  Coordinator and tech lead are the same session running five goals in a row (V3–V7), context grew to 330–390 thousand, processing 3.6× and 3.8× architect — exactly what the design's "one context per goal, clear when changing goals" avoids; this round did not clear for continuous observation, the numbers instead confirm that rule. The most expensive architect model processed one quarter of tech lead; special-gate review role used only 840 thousand tokens in one round, gaining one real must-fix item and four residual risks.
- **V4 (lightweight direct dispatch, 2026-11-30 23:35–23:40): work done correctly, completion signal not delivered.** the tech lead dispatched directly with `--mode file --timeout 300` to worker wren (low-tier model, pane 25 columns then): append "performance note" at end of `protocol.md`. It finished in 2m17s, commit `599675e` (+6 lines, append-only), main checkout clean, delivery sheet complete (read from session transcript) — but wrote result file into wrong task directory (id segment of path in its log was the 19-character placeholder literal); both file-mode waits ended in timeout. Exactly the gap Task B6 fixes; artifact itself usable, the tech lead merged `599675e` into the feature branch at closing.

### Final review (2026-12-01, after V7 merged)

- 553 unit tests, pass in normal and offline modes; statement coverage 93.8%; integration smoke INTEGRATION OK; doc command guard and flag guard pass.
- Full live suite run 45 PASS / 0 FAIL / 1 SKIP (skipped is Claude Code scenario requiring `--kinds pi,claude`, when run alone 2 PASS), zero residue.
- `hao formation standard …` on four real panes first `--dry-run` then real run; `hao restore --dry-run` restores all four.
- Seven live rounds (V1–V7) all complete; coordinator, tech lead, worker, and review role all used the user's or the tech lead's separate real instances, no stubs.
