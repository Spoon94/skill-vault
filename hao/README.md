# hao

`hao` is a CLI for **tiered multi-agent collaboration** on herdr - herdr is only the transport. It provides three things: a catalog of 28 roles with tiers (top/mid/low) including default formations, tiered dispatch (brief length and default output cap tighten by tier, so expensive models are spent only where it is hardest), and task-level waiting (waiting for "this task to finish", not "the peer to be idle"). The collaboration process has gates: requirements confirmation, design gate, delivery gate, final review, acceptance. Persisting and restoring names and roles across restarts is an accompanying capability. Role definitions are in `references/roles.md`; the full collaboration process is in `references/workflow.md`.

## Prerequisites

- POSIX (macOS/Linux; the ledger relies on `fcntl`, native Windows is not supported)
- herdr >= 0.9.5, running inside a pane with `HERDR_ENV=1`
- python3 >= 3.9 (standard library only, no third-party dependencies)
- Works with any CLI agent herdr supports (`herdr agent start --help` lists kinds)
- `hao` always lives inside the skill: do not copy, link, or install it elsewhere; invoke it as `python3 <skill-dir>/scripts/hao`. Below, `hao` is shorthand for that command.

## 30-second start: dispatch by role

```bash
hao doctor                              # self-check
hao name w2:p9 hawk --role reviewer     # -> agent hawk + label hao-hawk-reviewer; role=reviewer, tier=mid
hao ask w2:p9 "Explain in three sentences how to do code review well" --wait --timeout 120   # JSON brings back status/summary/role/tier/max_lines
```

Do not wait in the foreground for long tasks: after dispatch, run `hao wait` in the background (foreground commands inside an agent are subject to tool timeouts); the return includes `shortid` and a directly executable `next` command. `--wake` also works, but depends on the peer calling `hao done`:

```bash
hao ask w2:p9 "Run the full tests and report" --mode file --timeout 600      # -> {"shortid": "...", "next": "<python> <skill-dir>/scripts/hao wait w2:p9 --token ... --mode file --timeout 600 --json", ...}
hao wait w2:p9 --token <shortid> --mode file --timeout 600      # run in background
```

After a restart, recover names and roles from labels:

```bash
hao restore --dry-run
hao restore
```

Standard formation (details in `references/workflow.md`; send the coordinator startup brief from there to begin):

```bash
hao formation standard coordinator=w2:p9 architect=w2:p10 techlead=w2:p11 worker=w2:p12 --names heron,falcon,osprey,wren
```

## Command surface

| Command | Purpose (`hao <cmd> --help` has full details) |
|---|---|
| `hao name <target> <name> [--role ROLE] [--trusted] [--untrusted] [--force] [--dry-run] [--machine MACHINE] [--json]` | Rename the agent and set its label to `hao-<name>[-role]`; omitting `--role` keeps the existing role, `--role ""` clears it; `--trusted` grants `'hao-<name>-<role>-#trusted'` and records a session binding (session reference or terminal id anchor with salt-hashed digests and a fresh grant generation): the first grant requires an unlabeled interactive human terminal (`confirm trusted <name>`) and verifiable identity, then an active trusted agent may delegate `--trusted` to another online local pane after local `pane process-info`/PPID-chain, target instance-generation, and binding checks (missing, ambiguous, changed, or remote target evidence fails closed to manual `E_TRUST_AUTHORITY`; self-grant exits 11 and the target must have an online agent); `--untrusted` revokes it, deletes the binding first, and always requires the human terminal (`confirm untrusted <name>`); remote grants need at least 80 columns; `--dry-run` previews without confirmation, probes, or state writes; successful `--trusted --json` adds `granted_by` (`human` or `agent:<name>`) only after active readback and binding write |
| `hao clear <target> [--force] [--dry-run] [--machine MACHINE] [--json]` | Clear the hao- label and agent name |
| `hao formation [NAME] [PAIRS: POSITION=TARGET ...] [--names NAMES] [--force] [--dry-run] [--machine MACHINE] [--json]` | Attach a formation to a set of panes at once; omit NAME to list available formations; use `compact` for 3 panes (`hao formation compact coordinator=<p1> architect=<p2> worker=<p3> --names a,b,c`) |
| `hao suggest <task> [--json] [--live-names NAME] [--live-labels LABEL] [--custom NAME] [--machine MACHINE]` | Pick a name by task keywords; `--custom` validates a custom name |
| `hao restore [WORKSPACE] [--workspace WORKSPACE] [--all] [--adopt] [--no-adopt] [--dry-run] [--pick PANE] [--machine MACHINE] [--json]` | Recover names and roles from labels |
| `hao ask <target> <text> [--wait] [--mode MODE] [--wake TARGET] [--timeout SECONDS] [--machine MACHINE] [--strict-ledger] [--text-only] [--max-lines N] [--classification ordinary|sensitive] [--intent ID] [--ref URI] [--card TEMPLATE] [-f KEY=VALUE] [--card-stdin] [--thread RELEASE_ID] [--as-human] [--json]` | Dispatch a task; `--mode` is sentinel/lifecycle/file; when omitted, a narrow pane (<40 columns) automatically uses file, otherwise sentinel; `--wake` wakes on completion and is live-verified against trusted targets; `--text-only` omits the `hao done` command for the peer; before dispatch, cancels old running tasks on the target pane (one in-flight task per pane at a time); `--classification`, `--intent`, `--ref`, and `--as-human` select boundary dispatch rules; `--card` with `-f KEY=VALUE`, `--card-stdin`, and `--thread RELEASE_ID` dispatch a validated egress slot card; an ordinary request from an untrusted pane or unlabeled terminal to a trusted coordinator without `--wait` is one-way (`delivery: "one_way"`, `mode: "one_way"`, no `next`; `--wait` on any ordinary request to a trusted coordinator is rejected `E_ROUTE_DENIED` before sending or creating a record, even with `--as-human`; same-machine plain requests require the coordinator's explicit `done --token <shortid>` without `--summary` (a token-less one-way `done` rejects `E_ROUTE_DENIED` before side effects), while `--text-only` and remote-target requests reserve no running record, and both kinds refuse while any active record holds the coordinator; a new one-way request does not replace a running prior one-way record and dispatch stays blocked while a release is pending) |
| `hao release <ticket> [choice] [--json]` | Deliver one pre-approved egress ticket to its bound recipient with shared final payload checks and session quota |
| `hao wait <target> [TOKEN] [--token TOKEN] [--timeout SECONDS] [--mode MODE] [--machine MACHINE] [--no-agent] [--accept-unknown] [--as-human] [--json]` | Wait for task completion; when `--mode` is omitted, use the mode recorded in the ledger, default sentinel; the live target label is checked before every ordinary screen/body read (a target upgraded to trusted during the wait or a trusted target without a valid protected record rejects before the read); `--json` always outputs JSON; standalone `--as-human` is refused (human direct dispatch returns its result only inside `ask --as-human --wait`) |
| `hao done [TOKEN] [--token TOKEN] [--summary TEXT] [--final] [--json]` | Write done to the ledger and print the sentinel; when TOKEN is omitted, use the newest running task on the caller pane (`HERDR_PANE_ID`); JSON goes to stderr |
| `hao cancel <shortid> [--json]` | Cancel only the wait; does not stop the peer |
| `hao abort <shortid> [--interrupt] [--json]` | Invalidate the task; `--interrupt` also stops the peer |
| `hao stop <target> [--dry-run] [--waits] [--orphans] [--machine MACHINE] [--json]` | Stop only the current turn; background commands it started are not stopped; `hao status <pane>` shows leftovers, `hao stop <pane> --waits` / `--orphans` end them |
| `hao list [WORKSPACE] [--workspace WORKSPACE] [--machine MACHINE] [--all-machines] [--project NAME] [--tab TAB] [--tabs] [--status] [--show-trust] [--json]` | List hao- panes (including role, tier); `--status` adds presence/agent_status/agent_name; `--show-trust` adds `trust_marker`, `effective_trust`, and `trust_state` (`active`/`absent`/`unadopted`/`stale`/`invalid`) and lists malformed `#` labels; `--all-machines` aggregates across machines by workspace name (mutually exclusive with `--machine`; optional `--project`, defaults to current project); `--tab` filters by tab id, `--tab`/`--tabs` add tab_label (mutually exclusive with `--all-machines`), see `references/remote.md` |
| `hao status [TARGET] [--text] [--machine MACHINE] [--show-trust] [--json]` | Pane/agent/task overview (role, tier, group, `presence`, `machine`; running tasks carry `suspected_missing_done`; `processes`/`waiters` list leftover processes and waiters), defaults to the current pane; `--machine` queries a remote pane (does not report remote processes); `--show-trust` adds `trust_marker`, `effective_trust`, and `trust_state` |
| `hao say TEXT... [--strict] [--classification ordinary] [--machine MACHINE] [--json]` | Send a plain prompt without creating a task; add `--machine` for cross-machine; with `--machine` a target is required (otherwise exit 2); `--classification` applies boundary routing (only ordinary is allowed) |
| `hao result <shortid> [--target PANE] [--file PATH] [--allow-any-path] [--json]` | Read the result or an explicitly allowed file |
| `hao doctor [--machine MACHINE] [--boundary] [--json]` | Environment/machine self-check; `--boundary` adds a read-only information-boundary check (`boundary.state`, trusted pane count, per-check `pass`/`fail`/`unverified`, no pane body read or dispatch) |
| `hao clean [--all] [--ttl SECONDS] [--dry-run] [--json]` | Clean terminal/orphan ledger records and result directories |

Short aliases: `n` name, `c` clear, `r` restore, `a` ask, `w` wait, `d` done, `l` list, `s` suggest, `st` status, `sy` say, `rs` result, `fm` formation. All commands accept `--json`; `ask`/`wait` are always JSON and the flag is a no-op.

`--machine` goes before or after positional arguments: `hao say --machine m1 w2:p9 "hi"`, `hao say w2:p9 "hi" --machine m1`; it cannot be in the middle (`hao say w2:p9 --machine m1 "hi"` is rejected by argparse).

## Role catalog

28 roles in five groups; a role says what it does, and the tier decides how work is dispatched. Full duties are in `references/roles.md`.

| Group | Tier | Roles |
|---|---|---|
| Decision | top | strategist · prodmanager · planner · architect · arbiter |
| Coordination | mid | projectmanager · orchestrator · techlead · synthesizer |
| Design Review | mid | designer · uxdesigner · reviewer · evaluator · analyst · auditor |
| Implementation | low | developer · frontenddeveloper · backenddeveloper · debugger · refactorer · testengineer |
| Support | low | explorer · researcher · docwriter · devopsengineer · dataengineer · promptengineer · memorycurator |

Role names are 7-20 lowercase letters and contain no hyphen (`-` is the label separator). Naming is decoupled from roles: `suggest` only picks names; to add a role, add one row to the matching table in `references/roles.md`. Each table also has a "Forbid" column (one hard red line); `ask` injects `duty: ...; forbid: ...` into the brief as one `[ROLE ...]` anchor line.

## Dispatch by tier

| Tier | Brief | Default output cap |
|---|---|---|
| `top` | Compact brief | 15 lines |
| `mid` | Full brief shared with `low` | 40 lines |
| `low` / no role | Full brief | Unlimited |

`ask --max-lines N` overrides the default: `0` unlimited, negative exit 2. The returned JSON `role`, `tier`, `max_lines` reflect the effective values.

## Waiting and results

Completion requires task-level evidence: ledger `status=done`, the sentinel `HAO_DONE <token>` on the peer screen, or the file-mode result file being stable; lifecycle state is only an activity gate, not a completion signal. Reply payload priority: `summary` (peer called `hao done --summary`) -> result file (file mode reads it into `tail`, then deletes the file) -> `tail` (extracted from the screen). For protected frame replies, only the verified body is returned: the ordinary `result.md` fallback is skipped, no `result_path`/`result_consumed` is added, and the task record/directory is still cleaned up; ordinary waits re-check the live target label before every screen or body read, so a target upgraded to trusted during the wait (including the file-mode grace window after sentinel confirmation) or a repeated wait without a valid protected record rejects cleanly with a policy exit before the next read and no body output. A boundary session stays strict even when its ledger cannot be listed: empty, revision-only, or label-less pane metadata rejects rather than acting as a minimal stub, which is accepted only in a confirmed ordinary session.

Common `wait` fields: `status`, `via`, `summary`, `tail`, `file` (file body when both ledger `summary` and a result file exist), `last_line`, `tail_note`, `matched_line`, `result_path`, `result_consumed`. An `ask --wait` return also carries `role`, `tier`, `max_lines`, `mode`, plus `target_cols` when the layout can be read. `tail` may include thinking from the peer's UI; `last_line` is the last non-UI line; when the screen is covered by an approval box, `tail` may be null with `tail_note`. A one-way ordinary request to a trusted coordinator returns `delivery: "one_way"` and `mode: "one_way"` with no `next`; same-machine plain requests complete with coordinator `done --token <shortid>` without `--summary` and the record is consumed immediately; a token-less `done` on a one-way record rejects `E_ROUTE_DENIED` before any ledger write, deletion, or success output while ordinary tasks keep token-less completion, and the record stays `release_pending` (still occupying the seat) until deletion. `--text-only` and remote-target requests reserve no running record (fire-and-forget) so they cannot occupy the coordinator. A new one-way request does not replace a still-running prior one-way record (it rejects with `E_ROUTE_DENIED`, zero prompt); ledger-less one-way requests also check active records before sending (rejecting `E_ROUTE_DENIED`, or exit 8 when the ledger is unreadable). A failed one-way release—including a false `consume` result or a record that remains—keeps the record running (`release_failed`), still occupying the seat, and reports exit 8.

The task ledger is a runtime cache: by default at `hao-<uid>/tasks` under the system temp directory (on Linux, under `hao/tasks` inside `XDG_RUNTIME_DIR` when present); file-mode result files live in the sibling `results/` named by pane; `HAO_STATE_DIR` can override. Task records are deleted as soon as `wait`/`result` consumes them; the user home directory and XDG state directory are not used. Trust bindings live in the same state directory as `.trust-bindings` (mode 0600 in a 0700 directory; salt-hashed digests only, no plaintext session values or paths) and are not task records or boundary evidence.

| Mode | When to use |
|---|---|
| `sentinel` (default on wide panes, or explicit) | Text sentinel + ledger; reads the screen only when the peer has settled and the UI is static; after the ~30s fast path, switches to agent wait fallback and large-window rescan |
| `lifecycle` | Uses the peer's `submit_seq` as the activity gate; before dispatch, if the peer is still working, waits at most 10 seconds for it to settle; must be paired with `--wait` |
| `file` | Peer writes the result to a pane-named result file (`results/<pane>.md`, no task id); result file, ledger `done`, or screen sentinel - any one completes the task, `via` names the source; the file is read into `tail` then deleted, `result_consumed` marks consumption |

`--timeout` defaults to 1800 seconds; timeout exits 4, and the error message carries `agent_status` and next-step hints.

## Things to know before dispatching

- Do not run `hao ask --wait` in the foreground inside an agent: put the wait in the background with `--timeout`; use `hao cancel` when it is no longer needed.
- Add `timeout` to long commands; clean up background commands before the task ends.
- Task cards must state the absolute paths of the working directory and branch, so the peer does not land in the default main checkout.
- **Task text must be self-contained, bounded, and carry `--timeout`.** The peer sees only the text you send and its own working directory. Observed: sending "review PR 7" to pi whose working directory was `/tmp` made it spend minutes finding which repo and which PR, then actually review a merged PR and even create a worktree in the repo.
- The peer's input box must be empty; unsubmitted text gets submitted together with the prompt or lost.
- Inside a team, ordinary tasks always use `--mode file`: result file, ledger `done`, or screen sentinel - any one completes the task (`via` names the source); it does not depend on the peer retelling the task id and is unaffected by pane width. Boundary egress (`hao release` and `hao ask --card`) uses its own text-only sentinel delivery instead.
- One pane runs one task at a time: dispatching again to the same pane cancels the old running task on it, and the old waiter gets exit 10 (the message names which task replaced it); use multiple panes for parallelism.
- On a narrow pane (<40 columns), omitting `--mode` automatically uses file mode and prints a one-line hint to stderr; only explicit sentinel/lifecycle gets the old text sentinel warning; when the layout can be read, the return carries `target_cols`.
- Put waits in an agent in the background (foreground commands are subject to tool timeouts, default 120 seconds); `--wake` is only a supplement when the peer calls `hao done`. Wake targets are resolved and live-checked before notification; a trusted target, unverified boundary metadata, broken rc=0 metadata (non-JSON, an `error` object, missing pane, non-string label, or a mismatched `pane_id`), or a non-zero live query in an ordinary session refuses `[HAO_WAKE]` (with the policy or transport exit code, while the approved minimal stub—an empty object or pane object without a label—still notifies) and the task stays `done` with its summary and sentinel preserved (`done --json` emits exactly one policy JSON object to stderr); `ask --wake` propagates wake resolution/live-query failures before dispatch with zero prompt and zero task record.
- A low-side/unlabeled ordinary request to a trusted coordinator without `--wait` is one-way: no `next`, same-machine plain prompt says `done --token <shortid>` without summary, `done --summary` remains denied, and the coordinator's no-summary completion consumes the record so the next request is not blocked. A new one-way request while the prior one is still running rejects (`E_ROUTE_DENIED`, zero prompt) instead of replacing it; `--text-only` and remote-target one-way requests reserve no running record but still refuse while any active record occupies the coordinator (exit 8 if the ledger is unreadable); a token-less `done` on a one-way record rejects `E_ROUTE_DENIED` before side effects (ordinary tasks unchanged), and the record keeps occupying the seat via `release_pending` until deleted or `release_failed`; if a one-way release write or cleanup fails (including a false `consume` or a remaining record), the record stays running with `release_failed` and the command reports exit 8 instead of claiming release.
- When the peer finishes work without sending a completion signal, `hao status` marks the task `suspected_missing_done` and gives `next`; wait returns at timeout (exit 4). Read the peer screen first, then decide whether to redispatch or report; do not retry blindly. Give `low`-tier roles a short `--timeout`.
- Weak models may not call `hao done`, and `summary` may be empty; then look at `tail` / `last_line`. In file mode `hao done` is only a backup: after the waiter consumes the result file it returns exit 3, and the peer need not investigate.
- Peers that need approval or cannot access hao use `ask --text-only`; results use the text channel only.
- When `ask --wait` returns, the peer may still be working for a second or two; dispatching the next default-mode task right away is usually fine.
- `agent_status=unknown` add `--accept-unknown`; a shell pane with no agent uses `--no-agent` or `--mode file`.
- Cross-machine adds `--machine` (including `say`; with `--machine` a target is required): unknown machine exit 7, herdr unreachable exit 8. This path is stub-verified only, with no end-to-end real-machine validation.
- Do not omit `--timeout` for long polling.

## Naming and restore

Names match `^[a-z]{4,6}$`, unique per machine; the label has the form `hao-<name>-<role>` and is the only persistent carrier for name and role (zero registry). A non-role segment in an old label is preserved as-is (tier is null). A trusted pane carries the third label segment `-#trusted` (for example `'hao-raven-analyst-#trusted'`); without an active marker the pane is untrusted. The first grant and every revocation require an interactive human terminal (`confirm trusted <name>` / `confirm untrusted <name>`); after the first grant, an active trusted agent may delegate `--trusted` to another online local pane under the checks in `references/boundary.md` (a managed agent can never self-grant, and revocation is never delegated). A pane carrying the marker cannot be renamed, re-roled, cleared, or swept into a formation batch until `--untrusted` revokes it; revocation does not cascade to grants already committed downstream, and when no active trusted pane remains the human restarts the chain with a first grant. `restore` recovers names and roles from labels, strips the marker first from every trusted pane in range, and never restores trust; it supports `--workspace` / `--all` / `--pick` / `--dry-run` / `--adopt`; see `references/restore.md` for the algorithm.

## Information boundary

Sensitive handling can use a `#trusted` boundary around an existing role: a trusted pane label has the third segment `-#trusted` (for example `'hao-raven-analyst-#trusted'`), and agent names stay plain. Without the marker a pane is untrusted. Full rules, route matrix, exit 11 error codes, JSON increments, and honest limits are in `references/boundary.md`.

- **Authorization**: the first `--trusted` grant and every `--untrusted` revocation use `hao name` from an unlabeled interactive human terminal (TTY stdin/stderr plus `/dev/tty` confirmation `confirm trusted <name>` or `confirm untrusted <name>`); remote grants need width >= 80 columns. After the first grant, an active trusted agent (any valid role, live status `idle`/`working`/`done`/`blocked`, label/agent name match, non-empty `workspace_id`, explicit string `label`) may delegate `--trusted` to another online local pane: `hao` checks the caller's local `pane process-info --pane <caller>` `shell_pid` and foreground PID/PGID reconciliation (the candidate must be the foreground group leader whose recognized identity fields name only its agent kind with no competing recognized foreground CLI; conflicting known CLI kinds across one process's identity fields reject, while interpreter or unknown names are ignored), a contiguous PPID chain to the unique live matching agent main process under that shell, and a non-PID-1 parent whose comm/argv0 is `herdr` (a visible conflicting `HERDR_PANE_ID` on the caller chain vetoes; unreadable environment is not a failure). It checks the target's `pane process-info --pane <target>` `shell_pid`, unique live matching direct child, start-time/`etime` evidence before naming, before writing the marker, and again after the marker write before success. A same-name target restart, missing/ambiguous evidence, missing/null label metadata, tree-outside tool executor, or remote `--machine` target fails closed (`E_TRUST_AUTHORITY` / `E_TRUST_BINDING`) with zero pre-marker writes or an unknown-permission warning and no `granted_by` after the marker; this version does not provide cross-machine automatic grants, and humans grant remote seats from the interactive terminal. Managed self-grant exits 11 (`E_TRUST_AUTHORITY`) before the already-trusted check, while a human repeating a grant on a trusted target gets `E_TRUST_BINDING`. `--untrusted` is human-only; revocation stops new calls and is rechecked before the marker write, but grants already committed downstream are not cascaded. Failure recovery guidance names the actual target machine (`--machine <profile>` for remote targets) and pane for both status verification and revocation, with shell-quoted arguments so profiles containing spaces stay intact. Successful `--trusted --json` adds `granted_by` (`human` or `agent:<name>`) only after active readback; failures, `--dry-run`, plain `name`, and `--untrusted` omit it, and no `SessionAudit` record is written. Trust targets resolve only by exact pane id (including tab-qualified `w:t:p`, rechecked under the lock), exact full label, or unique exact agent name, never a CLI kind; malformed or empty list output exits 8 (empty stdout or whitespace is invalid; only an explicit empty array is a valid empty candidate table), ambiguity or CLI-kind-only exits 6, zero hits (including two valid empty tables) or tab mismatch exits 3, and non-pane selectors are re-resolved inside the lock before writes with nothing written on change. Human confirmation pins `terminal_id` and typed `agent_session` shape (null/missing allowed; malformed values reject before the gate) plus local target process generation when observable; trust-read failures redact backend text. Grant, revoke, and non-dry-run `restore` write segments hold an exclusive `flock` on the account home directory (no files created): busy exits 11 with field `trust_write_lock` and a fixed stderr explanation, unavailable exits 8, both zero writes; revoke rechecks frozen pane coordinates, workspace, agent presence/name, and instance fields and still allows stable shell-only targets; ordinary `name`, `formation`, and `clear` do not take this lock. An active trusted pane must be revoked before rename/re-role/`clear`/`formation`; `restore` strips the marker before restoring names and never restores trust; when all trusted panes are revoked, the human restarts with a first grant. Audit with `hao list --all-machines --status --show-trust --json` and `hao status <pane> --show-trust --json`.
- **Session-bound trust**: every `#trusted` marker is bound to the recorded native session (or terminal when the agent reports no session) in `.trust-bindings` under the state directory: a grant stores a fresh `grant_id` and salted SHA-256 digests of the session value and `terminal_id` (never plaintext), keyed by `local|<pane>` or `machine:<canonical profile id>|<pane>`; remote selectors canonicalize once and all backend reads/writes use that canonical ID. Delegated grants, `sensitive` dispatch, `--card`/`release`, protected waits, protected `done`, and protected management (`cancel`/`abort`/`stop`/`clean`) verify the live session/terminal/label/agent kind before sending or reserving; failures are `E_TRUST_AUTHORITY` (initiator) or `E_TRUST_BINDING` (target) with fixed texts telling the human to revoke and re-grant (`changed`, `suspended`, `unbound` for a marker with no table/record, `invalid` for a corrupt/unreadable table or conflicting live identity, `cleanup` for unconfirmed terminal-anchor invalidation: initiator-side exits 11 `E_TRUST_AUTHORITY`, target-side exits 11 `E_TRUST_BINDING`, and target verification prints the fixed manual-cleanup hint without identity values); trust-read failures use the fixed text `herdr trust read failed` while preserving structured exit codes. A sensitive target check adds two read-only `pane get`/`agent get` pairs (one before the reservation lock and one inside it); human `--as-human --wait` checks only the target generation; `--card-stdin` re-reads the caller pair after stdin; reservation locks re-read the live caller before audit intent and recheck pinned `grant_id`s (release/`--card` also recheck the live low-side recipient, which needs no trust record); `release` runs the local audit precheck before binding validation, so a malformed audit/state path reports `E_AUDIT_UNAVAILABLE` first while an inactive caller still rejects before config reads or machine/pane lists. Sensitive task records retain `caller_grant_id` and `target_grant_id`; protected claim checks compare both, and protected `done` determines the completing side and machine from its live pane and uses that side's field (target side `target_grant_id`, including a coordinator on the target end; caller side `caller_grant_id`), rejecting mismatched or missing legacy generations and keeping the task running (one-way ordinary completion keeps its rule); `done --final` re-verifies the completing side and generation after its blocking state query and prints no completion sentinel on failure. Revoke and `restore` delete the binding before/with stripping the marker; a terminal-anchored seat is permanently invalidated when it later reports a valid session, creating a `.trust-pending.<grant_id>` marker file without the lock when the trust write lock is busy (never rewriting the table) or persisting a per-generation `pending_cleanup` flag when the lock was held and deletion failed, so later verifications keep returning `cleanup` even after the session reference disappears; manual revoke or markerless cleanup removes the pending record and its marker and allows a fresh grant, `clean`/`clean --all` keep markers whose grant exists, and a completely unwritable state directory cannot promise permanent invalidation. An explicit `--machine` selector resolves once to a canonical profile ID and dispatch accepts only that exact ID. Pre-upgrade `#trusted` labels without a record fail closed until `--untrusted` then `--trusted`. Limits: terminal-only seats cannot detect an in-place session swap at the same terminal, same-UID processes can still edit state files, and no cross-machine sync exists (a remote seat acting as initiator needs a local human grant there; the human grants/revokes remote seats from this machine, delegated remote grants are refused, and a low-side recipient needs no remote trust record here). Not in this round: binding state in `status`/`list`/`doctor`, extra reads for ordinary direct `say`, and a local `pi` session-file parser. `status`/`list`/`doctor` do not display binding state, and `status` hides protected task, process, and read-hint details for callers whose binding is not `active` (same hidden branch as low-trust callers); `ask`/`say`/`wait` routes inherit the active initiator/target bindings described above.
- **Approved egress**: the human approves a session-temporary file at `$HAO_EGRESS_CONFIG` (mode 0600 in a mode 0700 directory). A trusted coordinator delivers conclusions or fixed cards with `hao release <ticket> [choice]` and engineering/explanation cards with `hao ask <target> --classification ordinary --card <task|explain> -f key=value ... [--card-stdin] [--thread RELEASE_ID]`. Both share recipient uniqueness across local and enabled machines (ambiguity/mismatch exits 6 before quota/audit/send; an explicit `--machine` ID or unique display label resolves to the same canonical profile before comparison; card `--card-stdin` revalidates live `pane get`/`agent get` identity and cross-machine uniqueness after reading and again inside the egress lock, rejecting identity changes with exit 11 before any quota, audit, state, or record write; the in-lock check reads `state_change_seq`/`agent_status` from that same final verified `agent get` response with no extra query). Occupancy locks and `running_for` match legacy display-label and fallback records to the same canonical machine; an ambiguous or unknown alias keeps the seat occupied and fails closed. Frozen config revision validation (also applied to sensitive `ask`, including the first boundary operation and blocked audit state), final payload scanning, `recipient_scopes` binding, exit 11 redacted errors, and session quota that never resets across exits, threads, or revisions.
- **High side**: `--classification sensitive` accepts only approved `--intent` and non-secret `--ref` values; root secrets never enter any channel. Sensitive dispatch validates the generated shortid/token and wrapper/frame structure, scans `intent` and `ref` for Tier-1/Tier-2 PII, and keeps the no-skip Tier-1 root-secret scan on the full prompt (random ID/template are not PII-scanned). `--as-human --wait` works only from an unlabeled real interactive terminal and never bypasses a check; ordinary requests to a trusted coordinator never accept `--wait` (with or without `--as-human`), and the legal human waiting path is `--classification sensitive --as-human --wait`. The session audit file has exactly six contentless fields and is written in two phases; an intent write failure blocks sending, and a post-send failure blocks retries.
- **Remote and limits**: protected cross-machine dispatch and reads require width >= 80 columns and a verified plaintext integrity frame over `recent-unwrapped`; failures are `stub-verified only` without a real profile. This version does not provide cross-machine automatic grants: automatic delegated `--trusted` grants to a remote `--machine` target fail closed to human confirmation (`E_TRUST_AUTHORITY`, zero marker writes) because the local machine cannot verify the remote target's process start-time evidence; remote grants remain interactive human operations. Self-check with `hao doctor --machine <profile> --boundary --json`. `herdr` v0.9.5 has no server-side caller credential or conditional rename, no pane-level access control, and only owner-only local sockets: remote isolation separates disk placement, not pane read access; same-user processes can bypass `hao` directly. The trust write lock excludes only same-machine same-UID `hao` trust-marker writers that honor it; direct `herdr pane rename`, cross-machine operations, and non-trust commands (`name`, `formation`, `clear`) are outside it, and no conditional rename leaves a window after the last initiator label read. Apply the checklist in `references/remote.md` before real sensitive data.
- **Round trips**: ordinary outputs are unchanged, but read-only `pane get` calls and selector-inventory `machine list --json` calls are added. With `HERDR_PANE_ID` set to a labeled pane, a direct pane id adds one caller `pane get` for `ask` (4->5) and adds target-label plus caller `pane get` for `say` (1->3); local pane label or agent name targets reuse the local `pane list` result and add none (`ask` 5/6, `say` 2/3 unchanged), while a remote `--machine` target has no local caller label in the remote `pane list` and adds one local caller `pane get` plus one `machine list --json` for `ask` (pane id `ask` 5->7, `say` 2->4; label `ask` 6->8, `say` 3->4; agent name `ask` 7->9, `say` 4->5). Legacy records without `target_label` add one `pane get` for `wait`/`done`/`result` (0->1); new records with `target_label`, `cancel` (1), `list --status` (2), and local `status` (2) are unchanged. `status --machine` canonicalizes its selector through `machine list --json` and returns/matches the canonical profile ID (pane id/label/agent name `3/4/5` -> `4/5/6`), so display-label and canonical-ID queries match the same running tasks. Completed records that need no read keep these counts; an ordinary wait that reads the screen adds one live `pane get` before each read for the read-time trust guard. In an ordinary session (no `$HAO_EGRESS_CONFIG`, no protected ledger) without `HERDR_PANE_ID`, direct pane id `ask` stays 4 (`4->4`), direct pane id `say` stays 1 (`1->1`), and label/agent-name targets add none (`ask` `5->5`, `say` `2->2`); a remote `--machine` pane id with no caller is `ask` `5->6` (one added `machine list --json`, including a canonical ID selector), and in a boundary session a no-caller direct pane-id `ask`/`say` reads the target label once (`say` `1->2`) before routing. Full table and reasons: `references/boundary.md`.

## Control commands

- `cancel` / `abort` (without `--interrupt`): invalidate only the wait; does not stop the peer; when the target is working, output `peer_running:true` and `next`.
- `abort --interrupt`: invalidate the task first, then stop the peer; blocked requires TTY or 0600 authorization.
- `stop <target>`: stops only the current turn, independent of task records; blocked likewise requires authorization.
- Expired running records are checked against the target in `clean`/`doctor`: delete only if the target no longer exists; keep if still working/blocked/unknown or the state is unreadable.
- Details such as when cancel records are collected and approval file formats are in `references/protocol.md`.

## Output contract and exit codes

Results go to stdout (JSON or a single text line); failure reasons go to one stderr line; read the exit code first, then stderr.

```text
hao name: name 'forge' already taken by agent on w2:p9 (exit 6)
```

| Code | Meaning |
|---|---|
| 0 | Success |
| 2 | Usage/argument error |
| 3 | target/task/result missing |
| 4 | Timeout |
| 5 | blocked or missing authorization |
| 6 | Conflict, ambiguity, name taken |
| 7 | machine/profile unavailable |
| 8 | herdr/server error |
| 9 | Protocol error |
| 10 | cancelled |
| 11 | policy blocked (fixed redacted JSON error for boundary refusals) |

Full error codes and JSON schema are in `references/protocol.md`.

## Directory

```
hao/
├── SKILL.md                    # skill entry and constraints
├── README.md                   # this file
├── scripts/
│   ├── hao                     # main CLI file
│   ├── waiting.py              # wait kernel; exec-merged into the hao namespace on load, not a standalone module
│   ├── ledger.py               # task ledger (per-shortid lock + field merge)
│   ├── names.py                # word list and role catalog parser
│   └── boundary.py             # boundary core: labels, scanners, egress validation, frame, audit
└── references/
    ├── names.md                # 40 groups x 40 names with English/Chinese keywords
    ├── roles.md                # 28 roles, tiers, and default formations
    ├── protocol.md             # wait protocol, error codes, JSON schema
    ├── boundary.md             # information boundary: labels, route matrix, exit 11, fused egress, frames, limits
    ├── restore.md              # label parsing, pre-flight, adopt, cleanup
    ├── evidence-review.md      # G3 review: proof ladder and adversarial defect threshold
    ├── decision-log.md         # autonomous mode: append-only decision ledger and handoff checks
    ├── handoff-brief.md        # G4 report: decision brief and recovery brief
    ├── architect-principles.md # architect: boundaries, idempotence, isolation, domain design
    └── workflow.md             # team process, gates, handoff formats, startup brief
```

## Tests

```bash
cd tests/hao
python3 -m unittest discover -s . -p 'test_*.py'       # unit (589)
python3 integration/test_integration.py                  # integration smoke (needs HERDR_ENV=1)
python3 live/run_live.py --list                          # optional live scenarios, 48 (needs HERDR_ENV=1 + HERDR_WORKSPACE_ID; --quick about 4 minutes, full about 10 minutes; Claude Code scenarios need --kinds pi,claude)
```

## Upgrading from older versions

Ledgers from older versions (before PR #9) live at `~/.local/state/hao/tasks/`; if unfinished tasks remain when upgrading, read them with `HAO_STATE_DIR=~/.local/state/hao/tasks python3 <skill-dir>/scripts/hao wait <target> --token <token>`. The old directory is read-only: do not migrate or overwrite the new ledger. Pre-upgrade `#trusted` labels have no session binding and are refused until a human revokes then re-grants them with the human terminal (`hao name <pane> <name> --role <role> --untrusted` then `--trusted`).

Hyphenated roles in old labels are no longer recognized as known roles (tier is null); rename with a new role using `hao name ... --role techlead` or `hao formation`.

## Design documents and sources

- Current design: [docs/superpowers/specs/2026-11-26-hao-skill-design.md](../docs/superpowers/specs/2026-11-26-hao-skill-design.md)
- Historical design: [docs/superpowers/specs/2026-11-22-herdr-agent-ops-design.md](../docs/superpowers/specs/2026-11-22-herdr-agent-ops-design.md)

Built from scratch (not vendored); the name word list is generated by script and checked for reserved and sensitive words. MIT.
