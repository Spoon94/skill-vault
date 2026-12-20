# herdr-agent-ops six-dimension review and improvement plan

> Roles: Claude reviews and designs; forge (<pane>) implements and fixes. Branch: the feature branch (PR #8).
> Each phase: forge implements + adds tests + commits + briefs (≤40 lines) then `hao done`; Claude reviews diff + runs tests + probes live.

## Review conclusion

Core wait/ledger/naming correctness passed 15 review rounds; performance healthy (CLI ~84ms/call, names.md parse ~10ms). Shortcomings concentrate in the **agent-friendliness and usability contract layer**: silent errors, help with zero descriptions, inconsistent output shapes, and several flags promised by the design not delivered.

## Live evidence

```
hao --help                      → subcommand list with zero descriptions
hao wait --help                 → no help for arguments; --token displays as TOKEN_OPT (dest leak)
hao result zzzz99999999         → rc=3, stderr completely silent
hao wait <pane> not-a-token      → rc=4 (wastes time until timeout) instead of rc=2
hao suggest "review PR"          → human-readable line + JSON line mixed (without --json)
hao status                      → passes through raw herdr agent_info blob
hao restore --workspace wZZZ    → rc=0 with no output (typo workspace silently succeeds)
hao name <pane> forge (already has -ops scope) → scope silently dropped
12/12 probed error paths have no stderr output
```

---

## Phase A — P1 contract fixes (prerequisite for reliable agent use)

### A1 Error paths must have a stderr reason line
- **Current state**: all non-zero exits are silent; an agent only gets the exit code and cannot tell whether `result`'s 3 is "task missing / no result_path / TTL expired".
- **Requirement**: every non-zero exit prints one stderr line `hao <cmd>: <human-readable reason> (exit N)`. Cover all cmd_* return branches (use an `EXIT_REASON` table or centralized `fail(rc, msg)` helper; avoid scattered bare returns).
- **Acceptance**: `hao result deadbeef000000` → stderr `hao result: task not found (exit 3)`; `hao wait … --timeout 2` timeout → stderr contains `timeout after 2s`; `hao name <pane> BAD_NAME` → stderr states legal format `^[a-z]{4,6}$`. Success-path stdout contract unchanged.
- **Tests**: each command has at least 1 error-path assertion for stderr content + rc.

### A2 `normalize_id` rejects non-hex fake shortids
- **Current state**: bare id passes through `[a-z0-9_-]{1,64}`, so `not-a-token` is treated as shortid and waits until timeout.
- **Requirement**: CLI boundary (`normalize_id`) bare id must be `^[0-9a-f]{12}$`; full token branch unchanged (`hao-` + 12–16 hex → take first 12). Ledger-layer `SHORTID_RE` stays lenient (test fixtures need it).
- **Acceptance**: `hao wait <pane> not-a-token --timeout 2` → rc=2 + stderr reason; `hao cancel deadbeef000000` still rc=3 (valid id, absent). Update tests using non-hex fixtures (e.g. `run1`) on CLI paths.

### A3 `suggest` output contract
- **Current state**: text mode prints an extra JSON line; human-readable line has trailing spaces.
- **Requirement**: default = single human-readable line (`Verification and review: hawk, lens, ward`); `--json` = JSON only. The two modes are mutually exclusive.
- **Acceptance**: `hao suggest "review PR"` stdout is exactly 1 line with no JSON; `--json` stdout is `json.loads`-able.

### A4 `status` compact documented schema + outstanding tasks
- **Current state**: passes through herdr `agent_info` (with terminal_id/agent_session/revision noise).
- **Requirement**:
  ```json
  {"pane_id":"<pane>","label":"hao-forge-ops","agent":"claude","agent_status":"idle",
   "name":"forge","scope":"ops","tasks":{"running":[{"shortid":"…","age_s":12}],"done":n,"cancelled":n}}
  ```
  `tasks` scans ledger records where `target == pane` (running age computed from updated; no heartbeat >TTL marked `orphan: true`). Agent-less pane outputs shell info + `agent: null`, rc=0. Text mode prints compact lines.
- **Acceptance**: `hao status <pane>` output `json.loads`-able with fixed key set; protocol.md "JSON schema" synced.

---

## Phase B — P2 usability and design alignment

### B1 Complete help text
- Each subcommand: one-line description; each argument: `help=`; fix metavars (`--token TOKEN`, `--workspace WORKSPACE`, don't expose dest names); `hao --help` lists one-line purpose for each subcommand; top-level epilog gives 4 typical examples + "see references/protocol.md for exit codes".
- **Acceptance**: `hao --help` / `hao wait --help` / `hao ask --help` have no parameter missing help; output ≤ 40 lines/command.

### B2 `--json` consistent across all commands
- **Current state**: protocol.md heading "JSON schema (each command --json)", but actually only suggest/list have the flag.
- **Requirement**: add `--json` to `name/clear/restore/cancel/abort/status/result` (stable schema: `{"ok":bool,"…result fields…}` / on error `{"ok":false,"error":"…","exit":N}` on stdout with unchanged rc). `ask` (async) and `wait` always JSON on success (current); `done` keeps sentinel as last stdout line, with `--json` sending JSON to stderr (current documented). Text mode keeps A1 stderr error line.
- **Acceptance**: `hao cancel <sid> --json` outputs single-line JSON; protocol.md adds a "command × default output × --json behavior" table.

### B3 `name` idempotently preserves scope
- **Current state**: rerunning `hao name <pane> x` without `--scope` on a pane already labeled `hao-x-scope` drops the scope.
- **Requirement**: when `--scope` omitted and current label has hao- scope → keep that scope; explicit clear uses `--scope ""`. dry-run output notes `scope=ops (kept)`.
- **Acceptance**: `hao name <pane> forge` twice keeps label `hao-forge-ops`; `--scope ""` → `hao-forge`.

### B4 `restore` feedback
- **Current state**: empty/typo workspace silently rc=0.
- **Requirement**: always output summary: `restored N, skipped M (shell-only K, named L), failed J`; with zero hao- panes output `no hao- panes in workspace W` (rc=0); `--json` same info structured.
- **Acceptance**: `hao restore --workspace wZZZ --dry-run` has explicit hint line.

### B5 Flags promised by design but not delivered (v33 §3/§4/§8)
| Item | Spec | Priority |
|---|---|---|
| `suggest --custom <name>` | custom name passes `^[a-z]{4,6}$` + reserved/grey word validation, outputs candidate | P2 |
| `ask --strict-ledger` | report error when ledger write fails (not degraded warning) | P2 |
| `result --file <p> --allow-any-path` | path outside safe root + warning (user explicit responsibility) | P2 |
| Ledger `caller` field | ask records `HERDR_PANE_ID` as caller (diagnostics/future wake fallback) | P2 |
| `wait_consumed` / `result_consumed` | wait success / result read sets flag (spec terminal-state model) | P3 |

### B6 `ask` write-ahead ledger
- **Current state**: sends prompt first then writes ledger; strict write failure returns 8 after the task is already dispatched, creating an orphan task.
- **Requirement**: first sample submit_seq/submit_state and `write_running`, then `agent prompt`. strict write failure → `_set_error` + exit 8, no dispatch; non-strict → warning then dispatch and return token; record written but prompt fails → mark cancelled and return herdr error code.
- **Acceptance/tests**: strict unwritable does not call prompt; non-strict unwritable still dispatches and returns token+warning; prompt failure sets ledger status=cancelled.

---

## Phase C — P3 docs and polish

- **C1 README**: add "Prerequisites" (herdr ≥0.9.5, `HERDR_ENV=1`, python3) + 30-second quick-start path (doctor → suggest → name → ask --wait) + exit-code quick table; fix suggest example output shape (after A3).
- **C2 SKILL.md**: give agents a one-line output contract: "results to stdout (JSON or single-line text); failure reasons to stderr as one line; check exit code before reading stderr".
- **C3 startup overhead (optional, zero-risk items only)**: lazy-import `argparse`, non-suggest commands do not trigger names.md load. Do not change single-file structure, no .pyc packaging. Target ≤ 70ms; do not block if unreachable.

---

## Constraints

1. Do not change wait-loop/matcher core (11 rounds hardened); A1 only wraps its return points.
2. Each change has tests; full suite 101 → ≥130 green; integration smoke passes.
3. One conventional commit per phase (`feat(hao): …` / `fix(hao): …`), commit message references this document's IDs (A1…C3).
4. Brief format: one line per item "ID status key point", test count at end; ≤40 lines; print body then `hao done`.


---

## Phase D — end-to-end hardening

### D1 Completion protocol takes priority over task body
- **Problem**: adversarial task "reply only one word: good" overrides the completion protocol in the prompt; peer replies only "good", no sentinel and no hao done.
- **Requirement**: wrap task body in `--- TASK START ---` / `--- TASK END ---`; put completion protocol after the task and state it is not part of the task body and must be executed regardless of requested reply length; keep prompt free of full token.
- **Acceptance**: same adversarial task `ask --wait` completes (ledger done or sentinel match).

### D2 wait timeout diagnostics
- **Requirement**: sentinel/lifecycle wait records whether agent working was observed after dispatch and final status; timeout stderr adds diagnosis, e.g. no working observed → hint peer may have skipped completion protocol; if observed, give last status. Do not change matcher.
- **Acceptance**: timeout message includes `agent_status` and `never observed working`/`observed working`.

### D3 heartbeat must not create empty stubs + integration isolation
- **Requirement**: `Ledger.heartbeat` only refreshes an existing record, does not create `{updated}` empty stub; `hao wait` on nonexistent id waits purely on pane evidence. Integration tests use temporary `XDG_STATE_HOME`, do not write the user's real ledger.
- **Acceptance**: heartbeat on missing record returns None, no JSON file; user ledger unchanged after integration.


### D4 result summary payload
- **Problem**: `ask --wait` completes with `summary:null`; caller cannot get the reply body.
- **Requirement**: prompt asks peer to call `hao done --token <full token> --summary "<key conclusion/reply body>"`, summary ≤600 characters and includes the task answer itself; wait return body carries summary via ledger; sync protocol/README.
- **Acceptance**: after `done --summary`, `wait` return body has equal summary.


### D6 concrete reasons for non-zero exits
- **Requirement**: all `cmd_*` non-zero integer returns must go through `fail()` or be immediately followed by `_set_error`; fill misleading generic messages in name/clear/ask/done/abort/say/doctor; AST guard test prevents regression.
- **state**: status for agent-less pane has `agent_status` null (agent present but unknown remains unknown); sync protocol.
- **Acceptance**: AST scan 0 violations; five misleading messages have concrete target/status/--force/--wait hints.

---

# Merged follow-up (M1–M3): JSON contract and done semantics

After PR #8 merged, ran a systematic `--json` stdout scan over all subcommands (assert stdout empty or exactly one JSON value), and live-tested `restore` non-dry-run and `abort --interrupt` success paths with a one-shot pi instance (both passed). The scan found three places:

| # | Phenomenon | Violated convention |
|---|---|---|
| M1 | `hao abort <sid> --interrupt --json` outputs **two lines** of JSON (internal `cmd_cancel` line + abort's own line), and `json.loads(stdout)` raises `Extra data` | `--json` outputs a single JSON value |
| M2 | `ask` / `wait` stdout is empty on error (only stderr reason line) | protocol.md output matrix: ask/wait **always JSON** |
| M3 | `hao done <nonexistent task id>` returns 0, prints sentinel and **creates** a done record out of thin air | Design: "after TTL delete exit3" — missing record should exit 3 |

## Fixes

### M1 `abort --interrupt --json` single-line JSON
- Intermediate cancel no longer prints to stdout; final output is one line: `{"ok":true,"shortid":"…","cancelled":true,"interrupted":true}` (on failure `{"ok":false,"error":"…","exit":N}`).

### M2 `ask` / `wait` also output JSON on error
- On non-zero exit, stdout also outputs `{"ok":false,"error":"<same reason as stderr>","exit":N}`, with stderr reason line and exit code unchanged. "Always JSON" holds on both success and failure.

### M3 `hao done` returns 3 for nonexistent task
- Ledger **readable** and no record for that id (never dispatched or TTL-cleaned) → do not create a record, do not print sentinel, stderr `hao done: task <id> not found (exit 3)`.
- Ledger **unreadable** (degraded) → keep current behavior: print sentinel + one-time warning.
- Repeated done on an existing done record remains idempotent rc=0; on cancelled still rc=6.

### Guard tests
- Walk all subcommands' success and error paths (stub `run_herdr`), asserting that with `--json` (ask/wait always JSON) stdout is empty or exactly one JSON value; `done` excepted (last stdout line is sentinel, JSON goes to stderr).
- M3 cases each asserted: no record and readable → 3 and no new ledger file; unreadable → degraded; existing done → 0.

## Acceptance (Claude)
- Rerun systematic stdout scan: all 16 commands are "exactly one JSON" or (done) follow the documented exception.
- `hao done <nonexistent 12-hex>` → rc=3, ledger file count unchanged.

---

# Addendum (R1–R3): directly control peer agent + narrow pane warning

## Background

The user saw forge continuously spamming the screen and asked to "control it, kill the process". Investigation found no runaway process (forge idle, no child processes, screen unchanged for 22 seconds), but exposed two gaps:

1. **When there is no task record, hao cannot make an agent stop the current turn**. The only way is `abort <sid> --interrupt`, which depends on a task record; in this case only hand-written native `herdr agent send-keys` works.
2. **Narrow panes get no warning**. This time forge's pane was only 25 columns wide. A narrow pane makes any output look like crazy scrolling and was also the root cause of previous consecutive sentinel mismatches (keywords wrapped, tokens broken, r7–r13), yet dispatch gave no reminder.

## R1 `hao stop <target>`: make the agent stop the current turn

- Semantics: send `esc` → `ctrl+c` to the target agent; no task-record dependency, no ledger read/write.
- Guards (safety first: prefer not sending to sending wrongly):
  | Target status | Behavior |
  |---|---|
  | working | Send `esc`, `ctrl+c`; read status back into output |
  | idle / done / exited / closed | **Do not send keys** (sending `ctrl+c` to an idle TUI may trigger exit), exit 0, output `already idle` |
  | blocked | Same user-level authorization as `abort --interrupt`: TTY confirmation, or 0600 `~/.config/hao/abort-approval` file containing this pane id; no authorization exit 5 |
  | unknown | Do not send keys, exit 9, hint |
  | pane has no agent | Exit 3, do not send keys |
- Flags: `--dry-run`, `--json`, `--machine`. JSON: `{"ok":true,"pane_id":"…","agent_status_before":"working","sent":["esc","ctrl+c"],"agent_status_after":…}`; when already idle `sent: []`.
- Docs (README / SKILL.md / protocol.md / top-level help) distinguish from abort: `abort <sid> --interrupt` = void task and stop peer; `stop` = stop only the current turn.

## R2 Narrow pane warning

- `ask`: after resolving target pane, read width from `herdr pane layout --pane <id>`; if < 40 columns → one stderr warning line (non-blocking, exit code unchanged): peer TUI wraps every line, text sentinel may be unrecognizable, ledger channel unaffected, suggest widening pane. JSON output adds `target_cols`. If layout unavailable, silently skip.
- `doctor`: when `HERDR_PANE_ID` available, report current pane width (< 40 columns warns), skip if unavailable; create no files.
- Tests (stub layout): narrow → warning and `target_cols`; wide → no warning; layout fetch failure → silent.

## R3 Acceptance (Claude)

One-shot instance goes in a **background tab**, no longer crowding the user's current tab.

- `hao stop`: working agent → stops; idle → no keys, rc=0; agent-less pane → rc=3; blocked → unauthorized rc=5, with 0600 approval file rc=0 (if a blocked state can be produced).
- `ask` warns for panes narrower than 40 columns, not for wide panes.

## Addendum (R4–R6): three issues from acceptance and real use

### R4 `agent_status_after` read too early
- Symptom: `hao stop` (and `abort --interrupt`) read status immediately after sending keys; herdr has not updated, so output is still `working` / `blocked` and the agent reading it thinks stop failed.
- Fix: after sending, poll every 0.3s until status changes relative to before-keys or 3s elapse; output the last observed `agent_status_after`. If unchanged within 3s, append a stderr line "status unchanged within 3s; peer may not respond".

### R5 Cleanup must not delete running record of peer still working
- Symptom: in real use, an async + wake task has no waiter from dispatch, hence no heartbeat (measured one task with no update for 34 minutes while the peer was still working). Under the existing TTL rule (running with no heartbeat over 24h cleared), a long task over 24h has its record cleared by `doctor` / `clean` before the peer completes; the peer's later `hao done` gets exit 3, no wake is sent, and the result is lost.
- Fix: `clean` / `doctor` / tidy check the target agent's status before deleting a running record; when the peer is still working or blocked, **keep** the record (not cleanable). Abnormal cases such as an unreadable ledger keep existing conservative behavior.

### R6 Upgrade note
- Old versions (before PR #9) put the ledger at `~/.local/state/hao/tasks/`; the new version defaults to the system temp directory. On upgrade, for tasks dispatched by an old version and not yet consumed, run `hao wait` with `HAO_STATE_DIR=~/.local/state/hao/tasks`.
- README adds a short "Upgrading from old versions" section stating this.

## Acceptance (Claude)
- R4: run `stop` on a working one-shot agent; output `agent_status_after` is the new status after keys.
- R5: construct a running record whose target is working; `hao clean --all` does not delete it; when the target is not working, delete per the old rule.

## Addendum (R7): stale records for a missing target pane can never be deleted

### Symptom (measured during R5 acceptance)
- For a closed target pane, `current_state()` returns `'unknown'`.
- R5's `_record_peer_active` treats `unknown` as "peer may still be working" and keeps the record.
- Result: stale running records whose target pane or agent no longer exists cannot be deleted by `hao clean --ttl 0`, `--all`, or `doctor`, leaving record and lock files forever. Triggered by closing one-shot panes, agent exit, or pane renumbering after herdr restart; violates zero residue.

### Fix
- `_record_peer_active` distinguishes "peer does not exist" from "state unreadable":
  - herdr returns `pane_not_found` / `agent_not_found` (or pane has no agent) → treat as inactive, deletable after expiry;
  - agent exists and status is `working` / `blocked` → keep;
  - agent exists and status is `unknown` → keep (conservative);
  - other errors (herdr unreachable, etc.) → keep (conservative).
- `hao stop` / `abort --interrupt` guards unchanged (unknown never sends keys).

### Tests
- expired running record + target pane missing → `clean --ttl 0` deletes;
- expired running record + target pane exists but no agent → delete;
- expired running record + target agent working → keep;
- expired running record + agent status unknown → keep;
- expired running record + herdr reports other error → keep.

## Addendum (R8–R9): two issues exposed in real use

### R8 Target given as agent name not resolved to pane id
- Symptom: `hao ask the developer …` can be delivered (herdr recognizes agent names), but `resolve_target("the developer")` returns the name unchanged, so all pane-id-dependent features silently fail for name targets: narrow-pane warning does not trigger, `target_cols` is null, ledger record's `target` stores the name rather than the pane id (`status` tasks-by-pane does not match). Help explicitly says target can be an agent name.
- Cause: `resolve_target` only matches pane label and agent type (claude/pi), not herdr agent name.
- Fix: after normal matching fails, `resolve_target` resolves the pane id by `name == target` using `herdr agent list` (or `agent get`); only if unresolved does it return the original. Once resolved, all the above features work for name targets.
- Tests: name → pane id; label / pane id / `w:t:p` behavior unchanged; nonexistent name returned unchanged.

### R9 Running `abort --interrupt` during long wait can give the waiter the wrong exit code
- Symptom: after wait exceeds 30s and enters backstop phase, each round blocks in server-side `agent wait` up to 8s before checking the ledger again; `abort --interrupt` writes the cancel record, sends keys, and deletes the record after about 3s. The waiter easily misses the cancellation-record window; on the next check the record is gone and it gets rc=3 "task record already consumed" instead of rc=10 cancelled. (Measured: a waiter in the fast poll phase gets the correct rc=10.)
- Fix: `abort --interrupt` no longer deletes the cancellation record immediately; mark it interrupted; the record is deleted by the waiter observing cancelled; tidy reclaims only when that record **has no fresh heartbeat** (no active waiter) and the flag is older than 60s. The C2 rule changes to "cancelled records are retained until observed by a waiter, or the peer is no longer working, or 1 hour after cancel, or `clean`; `abort --interrupt` only marks, does not delete".
- Tests: with a waiter in the backstop phase (use a stub so the first round enters backstop, or make the 8s block injectable), execute `abort --interrupt` → waiter rc=10; with no active waiter, tidy reclaims after 60s.

## Addendum (R10–R12): cross-machine error paths and third-agent live tests

### R10 `--machine` pointing to an unavailable machine behaves inconsistently
Live-tested `--machine no-such-profile-xyz` (herdr's error is plain text `error: unknown machine '…'`, not JSON):

| Command | Current | Expected |
|---|---|---|
| `name … --dry-run` | rc=0, reports success | rc=7 |
| `clear … --dry-run` | rc=0, reports success | rc=7 |
| `suggest` | **rc=1, Traceback crash** | rc=7 |
| `list` / `restore` / `ask` / `wait` | rc=8 | rc=7 |
| `stop` | rc=3 "target not found" | rc=7 |
| `doctor` | rc=7 | unchanged |

- Fix: after parsing arguments, `main()` runs one precheck for all commands with `--machine` except `doctor` (`herdr machine status <m>`); if unavailable, uniformly return 7 with machine name and reason, without further actions. `herdr_error_rc` also recognizes plain-text `unknown machine`. `doctor` keeps its own report format.
- Robustness: before any `json.loads(out)`, check the `run_herdr` return code; if herdr is unreachable or returns non-JSON, return 8 with reason, never raise Traceback (`suggest`'s crash comes from this).
- Tests: stub `run_herdr` to simulate "unknown machine" and "herdr unreachable", walk all `--machine` commands plus `suggest` / `list` / `restore` / `name`, assert correct exit code, no exception, stdout exactly one JSON, and no dispatch or ledger write.

### R11 Early warning when the peer never responds
- Symptom: when a just-started agent has not finished initializing, `herdr agent prompt` returns success but the TUI drops input (measured on another CLI agent). `wait` waits the full timeout before reporting "never observed working".
- Fix: in the wait loop within ~15s after dispatch, if the peer status never leaves idle/done and there is no ledger or sentinel evidence, output one stderr warning: "peer still unresponsive 15s after dispatch; it may not have received the prompt (e.g. still starting); use herdr pane read <pane> to inspect". **Warn only, do not fail** (agents whose status cannot be detected may still be working). Do not emit this warning when status is unknown.
- Tests: stub status always idle → warning appears around 15s and wait continues; status becomes working → no warning.

### R12 An agent requiring human approval for commands gets stuck by `hao done`
- Symptom: under another CLI agent's default permission mode, when the peer executes the `hao done …` command given in the prompt it gets an "Allow this command to run?" popup and becomes blocked, making the ledger main channel unusable (measured).
- Fix: change build_prompt's preferred reporting sentence to explicitly cover this: "If the command cannot be executed, or executing it requires asking the user for approval, **do not request approval**; just print the backup signal." The peer then completes via the text sentinel channel.
- protocol.md records: agents needing approval default to the backup channel (no summary); the user can allow that command or use an approval-free mode to enable the ledger channel (measured: that CLI agent launched in an approval-free mode completed via ledger in 13s after initialization).

### Live records (2026-11-25)
- pi, Claude Code, and one other CLI agent: end-to-end passed. A further CLI agent: not logged in on this machine, cannot test.
- Cross-machine `--machine`: no SSH machine on this machine, cannot verify end-to-end; call-site propagation statically audited complete, error paths covered by R10.

## Addendum (R13–R14): herdr calls with no timeout hang hao indefinitely

### R13 `hao ask` hangs indefinitely when the herdr client hangs
- Symptom (measured): dispatching to another CLI agent, child `herdr agent prompt` never returned; `hao ask … --wait --timeout 150` hung for **3 hours 50 minutes**, returning rc=8 only after manually ending the herdr client. `--timeout` only bounds the wait loop; the dispatch action itself had no cap.
- Root cause: `run_herdr` called herdr via `subprocess.run(cmd, capture_output=True, text=True)` with no timeout. **All** herdr calls affected: any hung herdr client makes the corresponding hao command never return.
- Fix: `run_herdr` caps every call; on timeout kills the child process and returns failure (rc treated as herdr error, exit code 8, message states which herdr command and how long it waited):
  | Call | Cap |
  |---|---|
  | `agent prompt` (dispatch) | 30s |
  | `pane wait-output --timeout N` (ms) | N/1000 + 5s |
  | `agent wait --timeout N` | N/1000 + 5s |
  | others (get / list / rename / send-keys / pane read / machine status, etc.) | 20s |
- When `ask`'s dispatch call fails or times out: record cancelled (keep current behavior), error text explicitly says "whether the prompt was delivered is unknown", and hints to inspect with `herdr pane read <pane>` and redispatch if needed.
- Tests: herdr shim on PATH that does `sleep 60`; verify one by one that commands using each kind of call return rc=8 within their cap, no exception, no residue (ledger, process).

### R14 `status` misreports herdr unreachable as "target not found"
- Symptom (measured, herdr unreachable): `hao status <pane>` → rc=3 "target not found". Actual cause was herdr unreachable.
- Fix: `status` distinguishes "query failed" from "truly absent"; former returns 8 with reason.
- Tests: herdr shim returns non-0 → `status` rc=8; normal return but no match → rc=3.

## Addendum (R15): when herdr hangs, `wait` ignores `--timeout` and repeats requests each round

### Symptom (measured during R13 acceptance; herdr stub hangs on every call)
- `hao wait … --timeout 20` took **60s** to return rc=8. It has a cap and no longer hangs forever, but does not honor the caller's timeout.
- One wait round made three consecutive herdr calls each capped at 20s: ① R11 response check `current_state` → `agent get`; ② status gate `_agent_gate` → another `agent get`; ③ after gate failure, "rescan before giving up" `pane read`.
- Also: even with herdr normal, ① and ② send **two identical `agent get` requests every round** (extra overhead introduced by R11, ~1 extra herdr process every 1.5s on fast path).
- Also: when the hao process is externally terminated, in-flight herdr child processes (independent sessions) become orphan residue.

### Fix
1. **Send `agent get` only once per round**: status gate returns status for reuse by response check. Same for lifecycle / file modes.
2. **Do not rescan when herdr itself failed**: when the gate fails because of herdr failure (timeout, unreachable, non-JSON, i.e. 8), return 8 immediately; "rescan before giving up" only applies to agent-state gates (3 / 5 / 9).
3. **Check deadline between steps**: after any step, if deadline passed do not initiate a new herdr call, return directly (stop due to herdr failure → 8, otherwise → 4).
4. **Always reap child process**: `run_herdr` uses try/finally to ensure every exit path (including hao killed by SIGTERM) terminates the herdr process group it started, leaving no orphans.

### Acceptance criteria
- When herdr stub hangs: `wait --timeout 20` (sentinel / lifecycle / file modes) returns within about one call cap (≤ 25s), rc=8, stdout exactly one JSON, no orphan processes.
- When herdr normal: wait loop sends exactly one `agent get` per round (stub count), existing behavior (timeout diagnostics, R11 warning, blocked / exited gates, cancel) unchanged.

## Addendum (R16): timeout error must not dump the entire prompt

- Symptom (measured): when `herdr agent prompt` times out, error is "herdr command timed out after 30s: " plus full command line (all args joined by spaces), so the entire prompt (task body and protocol text, including newlines) is stuffed into stderr and `--json` `error` field: stderr floods a dozen lines, JSON error body over a thousand characters.
- Fix: command summary in timeout message keeps only subcommand and target (e.g. `herdr agent prompt <pane>`), omitting other args; any argument over 60 characters truncated. Dispatch timeout error keeps "whether prompt delivered is unknown" guidance.
- Tests: construct a herdr call timeout with overlong args, assert error message ≤120 characters and contains no prompt body.

## Addendum (R17): duplicate requests before dispatch, and continuing calls after herdr failure

### Symptom (measured during R16 acceptance)
- `hao ask` took **90s** to return rc=8 when herdr was completely hung (bounded, but slow): before dispatch it ran `pane layout` (for narrow-pane warning), `agent get` (for state_change_seq), another `agent get` (for agent_status), each capped at 20s, plus 30s for `agent prompt`.
- Even when herdr normal, each dispatch sends two identical `agent get` requests plus one layout query only for warnings — same duplicate class as the R15 wait-loop fix.
- After the first call has already failed due to herdr failure, subsequent calls were still sent.

### Fix
1. `cmd_ask` sends `agent get` once, taking both `state_change_seq` and `agent_status`.
2. Calls that only serve hints (`pane layout` for width) use a short cap (5s); on timeout treat as unavailable, do not block dispatch.
3. If any pre-dispatch step fails due to herdr failure (timeout, unreachable, i.e. 8), return 8 immediately and stop further calls (no ledger write, no dispatch).
4. Check other commands for the same "continue after one failure" paths.

### Acceptance criteria
- When herdr stub hangs: `hao ask` returns rc=8 within 30s, writes no ledger record.
- When herdr normal: each `hao ask` sends exactly one `agent get` (count assertion); lifecycle mode precheck reuses the same result.
- Existing tests and integration smoke test all green.

## Addendum (R18): unit tests must not depend on real herdr

### Symptom (measured)
- Full regression ~23 runs had 1 intermittent failure (total duration unchanged, so not a slow-test timeout).
- With herdr unreachable (a stub on PATH that directly does `exit 1`), run unit tests: **10 of 311 failed** —
  `test_restore_dry_run_env_workspace`, `test_wait_file_missing_pane_exit3`, `test_status_nonexistent`,
  `test_clear_dry_run`, `test_name_dry_run`, `test_ask_mode_error`, `test_abort_json`,
  `test_ask_lifecycle_requires_wait`, `test_ask_error_without_json_flag`, `test_cancel_tombstone_remains_until_wait`.
- Cause: these tests call real herdr directly (e.g. real `agent get` on a nonexistent pane to verify exit code 3); any transient herdr failure makes them fail; in environments without herdr the whole unit suite cannot pass.

### Fix
1. The 10 tests above (and any unit test that can reach real herdr) change to stub `run_herdr`: they verify hao's handling of specific herdr returns, so deterministic stub returns (e.g. `pane_not_found`, `agent_not_found`, timeout, non-JSON) suffice with unchanged semantics.
2. Add an offline guard: after tests load hao, by default replace `run_herdr` with a stub that "records calls and returns failure"; tests needing specific herdr behavior must explicitly install their own stub. Thus any new unit test implicitly depending on real herdr fails deterministically rather than intermittently.
3. Keep real herdr coverage in integration smoke (`integration/test_integration.py`, requires `HERDR_ENV=1`).

### Acceptance criteria
- With herdr unreachable (stub `exit 1`): 0 unit test failures.
- With herdr normal: all pass; 10 consecutive runs with 0 failures.
- Integration smoke passes as usual.

## Addendum (R19): the offline guard must enforce itself

### Symptom (R18 acceptance)
- Offline guard `hao_test_guard.install_offline_guard(hao)` is installed **explicitly** by each test module. The two modules currently not installing it (`test_ledger.py`, `test_names.py`) only test ledger and vocabulary and do not load hao, so no problem.
- But no check can detect "a newly written test module loaded hao but forgot to install the guard" — such a module would silently use real herdr again, bringing back the intermittent failures R18 fixed.

### Fix
Add a meta-test: scan `tests/herdr-agent-ops/test_*.py`; any module that loads `scripts/hao` must call `install_offline_guard(hao)` (or equivalently explicitly declare it needs none). Modules that do not load hao are unconstrained.

### Acceptance criteria
- All current modules pass.
- Temporarily add a test module that "loads hao but installs no guard": the meta-test must fail; passes again after removal.
- With herdr unreachable: 0 failures entire suite; with normal herdr: all pass.

## Addendum (R20): R12's idea does not hold — completion signal must precede `hao done`

### Live conclusion (verified after first producing a truly approval-prompting Claude Code instance)
- In this machine's shell, `claude` is an alias (with skip-approval flags), so Claude Code instances launched via herdr always ran in approval-free mode, making approval scenarios untestable before. Starting via `command claude` (bypassing alias) in a temporary project with `permissions.defaultMode=default` produced a truly approval-type instance.
- Result: the peer ignored the hint "if approval needed do not request approval", still called `hao done`, immediately stuck at "This command requires approval"; `hao wait` returned rc=5 after 7s, and **the task had no completion signal**.
- Root cause: approval is intercepted by the peer's tool layer when the command is emitted; the model does not know whether a popup will appear when deciding to call the command, so such hints are unactionable for models. The current prompt order is also wrong: it asks "print reply body then call hao done, with backup signal as last line of final message", but tool calls happen before the final message; once stuck, sentinel never appears.

### Fix
1. **Reorder so completion signal does not depend on any command execution**: final message = full reply body + backup sentinel on last line; call `hao done` **after printing sentinel** (only when directly executable). Thus even if the tool call is stuck in approval, the sentinel is already on screen and the waiter can complete via text channel. The existing wait loop "rescan before gate failure" logic finds the sentinel and completes while the peer is blocked.
2. **Text channel also returns result**: when completing via sentinel and the ledger has no done record, `wait` return body adds `tail` field — peer's final reply text before the sentinel line (TUI decorations stripped, max 40 lines, 2000 chars). The caller still gets the reply, not just "done". `summary` still only comes from the ledger.
3. Prompt wording rewritten accordingly: state print sentinel first, then call command; do not request approval just to call the command. `--wake` wakeup depends on `hao done`, best-effort on approval-type peers; document it.
4. Sync protocol.md / README / SKILL.md: approval-type peers (default-permission Claude Code, etc.) complete via text channel, result in `tail`; to enable the ledger channel allow that command or use approval-free mode.

### Acceptance criteria
- Live (approval-type Claude Code instance): `ask --wait` returns rc=0, `matched_line` non-empty, `tail` contains peer reply (e.g. "48"), approval dialog may appear on screen but must not block completion.
- Approval-free peer (pi / normally launched Claude Code): behavior unchanged, still completes via ledger with `summary`; `hao done` called after sentinel.
- Unit tests: scenario where sentinel printed before approval dialog appears → completes via gate rescan path with `tail`; `tail` line/char caps; narrow pane line wrapping still leaves `tail` readable.
- Existing 312 tests green in all three modes, integration smoke passes.

## Addendum (R21): approval-type peers need a deterministic path; `tail` must strip protocol echo

### Symptom (R20 live validation, approval-type Claude Code instance, same prompt run twice)
- One success: the peer chose not to call the command, directly output reply and sentinel, `wait` rc=0, `tail` ends with reply "48".
- One failure: the peer thought it could execute, called `hao done` first, stuck at approval dialog, `wait` rc=5, no completion signal.
- Conclusion: "whether to call the command" depends on the peer model's on-the-spot judgment; R20's change works but is **not deterministic**. Prompt wording alone cannot guarantee it.
- Also: `tail` took 40 lines before sentinel and in a narrow pane included echoed protocol text (dozens of wrapped lines), drowning the actual reply at the end.

### Fix
1. **Add `hao ask --text-only`**: prompt contains no `hao done` command at all; only asks the peer to output the reply and print the sentinel on the last line. Use for known approval-type peers or peers unable to access hao (cross-machine). The caller now has a **deterministic** path not relying on peer judgment.
2. **Blocked error gives an actionable way out**: when `wait` returns 5 because the peer is blocked and no sentinel was seen before, the error message says "the peer may be approval-type: ask the user to approve the command once, or redispatch with `hao ask --text-only`".
3. **`tail` denoise**: start after the last "--- TASK END ---" marker (our own task separator, which appears in echo); strip harness status lines (such as "Thought for …", "✻ … for …", "Update available", separator lines, empty prompts); still subject to 40-line / 2000-char caps. Goal: `tail` contains only peer reply body.
4. Sync docs (README / SKILL.md / protocol.md, guarded): purpose of `--text-only`; in default mode approval-type peer result is nondeterministic.

### Acceptance criteria
- Live (approval-type Claude Code instance): `hao ask --text-only … --wait` 3 consecutive times all rc=0, `matched_line` non-empty, `tail` contains "48" and no protocol text, no approval dialog appears on screen.
- Live (approval-free peer): default behavior unchanged, still completes via ledger with `summary`; with `--text-only` completes via text channel with `tail`.
- Unit tests: `--text-only` prompt contains no `hao done`; `tail` denoise (content before task separator dropped, status lines stripped, caps still apply); blocked-with-no-sentinel error message.
- Existing tests green in all three modes, integration smoke passes.

## Addendum (R22): `tail` boundary should start at end of prompt echo (R21 denoise design was wrong)

### Symptom (R21 live validation, approval-type Claude Code, narrow pane, `--text-only` run 3 times)
- All 3 rc=0, `matched_line` non-empty, no approval dialog, replies (42 / 44 / 46) at end of `tail` — deterministic path holds.
- But `tail` still mixed protocol echo, e.g. "task requires reply only how many words or no other content… one half 2e04ca25, second half f20c3d25… last line print backup signal…".
- Cause: R21 specified "start after the last '--- TASK END ---'". But prompt layout is task body → "--- TASK END ---" → protocol text, so protocol text is naturally after the separator; that separator separates task from protocol, not prompt echo from peer reply. **This is the tech lead's proposal design error, not an implementation deviation.**

### Fix
1. `tail` starts from **the end of the prompt echo**. The caller knows the prompt it sent (`build_prompt` return value); pass it to result extraction: locate the prompt's end in pane text, take content after it as the reply region.
   - Location must tolerate wrapping and TUI decorations: normalize both pane text and prompt (remove all whitespace and strip known line-leading decorations such as ⏺, │, indent, list markers), find normalized prompt in normalized pane text, take content after match end; then map back to original lines (walk original lines accumulating normalized length to determine start).
   - If prompt echo has scrolled out of window (long reply, window only 200 lines) and cannot be found, fall back to existing heuristic; still subject to 40-line / 2000-char caps.
2. Stripping harness status lines ("Thought for …", "✻ … for …", "Update available", separators, empty prompts) unchanged.
3. Tests: narrow pane wrapping + decorated pane text, with full prompt visible `tail` is exactly peer reply; when prompt scrolled out fall back to heuristic; both `--text-only` and default prompts; caps still apply.

### Acceptance criteria
- Live (approval-type Claude Code, narrow pane, `--text-only`) 3 consecutive times: `tail` is exactly the reply (e.g. `"42"`), with no protocol text.
- Approval-free peer completing via text channel also has clean `tail`.
- Existing tests green in all three modes, integration smoke passes.

## Addendum (R23): a sentinel already seen must not be lost; `tail` may contain the peer's thinking process

### Symptom 1: peer prints sentinel first, then calls `hao done` and is stuck by the approval dialog; waiter still returns rc=5
- Live (approval-type Claude Code, default mode): wait loop sees and verifies this task's sentinel line via incremental output (`pane wait-output`), records `sentinel_seen`; then stability confirmation fails because peer is blocked; gate returns 5; "rescan before giving up" reads the screen — **approval dialog covers the screen, herdr screen snapshots from all three sources have only ~30 visible lines**, sentinel line no longer in snapshot — rescan fails; since `sentinel_seen` is true, the `--text-only` hint is suppressed; finally returns generic rc=5.
- In other words: the peer already emitted the completion signal, the waiter had that line in hand, yet threw away the evidence and reported failure.

### Fix 1
- When fast path (`pane wait-output`) verifies a sentinel line, save **that line text** (not just a boolean flag).
- When the gate returns a status-class result (3 / 5 / 9): first rescan as before; if rescan finds nothing but we hold a verified sentinel line → complete with it (via text channel), do not return the gate code. herdr failure (8) still returns immediately.
- In this case `tail` best-effort extracts from snapshot; if sentinel line is not in snapshot (covered by dialog) `tail` is null, and add an explanation field (e.g. `"tail_note": "peer screen not readable (dialog may cover it)"`), do not fill with protocol echo.
- Tests: stub makes `pane wait-output` return this task's sentinel line, then `agent get` returns blocked, `pane read` returns a short snapshot without sentinel → assert rc=0, `matched_line` equals that line, `tail` null with note.

### Symptom 2: `tail` may contain the thinking process shown by the peer UI
- Live (pi, `--text-only`): `tail` is "The task: 9 + 6 = 15. Only answer the number. Then print sentinel last line: …" — pi's UI displays reasoning content, and screen text cannot reliably separate reasoning from reply.

### Fix 2
- Return body adds `last_line`: the last non-empty, non-UI-status line before the sentinel line (for "answer only the number" tasks, that is the reply itself).
- Docs (protocol.md / README) state: `tail` is the text the peer displayed before the sentinel and may include the thinking process shown by its UI; `last_line` is the last line of it.
- Tests: `last_line` strips status lines and decorations; null when no usable line.

### Acceptance criteria
- Live (approval-type Claude Code, default mode): if the peer prints the sentinel then gets stuck by the approval dialog → `ask --wait` rc=0, `matched_line` non-empty; if the peer gets stuck before printing the sentinel → rc=5 and the hint includes `--text-only`.
- Live (pi, `--text-only`): `last_line` is the reply (e.g. `"15"`).
- Existing tests green in all three modes, integration smoke passes.
