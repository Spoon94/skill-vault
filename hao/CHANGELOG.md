# Changelog

The `hao` skill records changes in reverse order by **merge date + PR number**, not semantic version numbers; dates and PRs map directly to `git log` and GitHub PRs for traceability.

## 2026-12-22 · #42 Delegated trust grants and trust confirmation terminal fix (pending merge)

- Fixed human trust confirmation on macOS control terminals: `boundary.py` opens `/dev/tty` as an unbuffered binary stream and wraps it in a UTF-8 `TextIOWrapper` with cleanup if wrapping fails; the prompt is explicitly flushed before reading the answer. Added `tests/hao/test_trust_pty.py` using real `pty.fork()` controlling terminals, full-prompt-before-answer reads, independent result pipes, timeouts and child reaping; it covers grant/revoke success, wrong confirmations, VEOF, invalid UTF-8, non-TTY stdin/stderr separately, no controlling terminal, and CLI grant/revoke end-to-end. Tests skip explicitly when PTY support is unavailable.
- After the first human `--trusted` grant, an active trusted agent (valid role; live status in `idle`/`working`/`done`/`blocked`; label/agent name match; non-empty `workspace_id`) may delegate `--trusted` to another online local pane. The caller must pass local `pane process-info --pane <caller>` `shell_pid` plus a contiguous PPID chain through the unique live matching agent main process under that shell and a non-PID-1 parent; a visible conflicting ancestor `HERDR_PANE_ID` vetoes, while an unreadable environment is not a failure. Target `pane process-info --pane <target>` `shell_pid` and unique live direct agent child start-time/`etime` evidence are sampled initially and before the marker; missing, ambiguous, tree-outside, same-name-restart, or remote `--machine` target evidence fails closed to human confirmation with zero marker writes (`E_TRUST_AUTHORITY` / `E_TRUST_BINDING`). Managed self-grant returns `E_TRUST_AUTHORITY` before the already-trusted target check; human repeat grants on a trusted target return `E_TRUST_BINDING`.
- Trusted grants now commit in four phases: initial inspection/authorization (zero writes), pre-write two-end recheck and remote width check, ordinary `agent rename` while the marker is absent, final two-end recheck, `pane rename` with `'hao-<name>-<role>-#trusted'` as the last permission write, then active-instance readback. `--trusted` requires an online active target agent (shell-only success removed). Failures before the marker write no marker (ordinary naming may already have happened; `agent rename` failure reports `partial_state`); a marker rename failure or lost response exits 8 without retry and reports actual permissions unknown / marker may already be active; readback failure exits 11 `E_TRUST_BINDING` with the same unknown-permission warning and never success. `--untrusted` remains human-only; revocation rechecks in-flight grants but does not cascade to already committed downstream grants; all revoked means the human restarts with a first grant. Successful `--trusted --json` adds `granted_by` (`human` or `agent:<name>`) only after active readback; failures, `--dry-run`, plain `name`, and `--untrusted` omit it, and `name --trusted` writes no `SessionAudit` record or state residue.
- Synced `SKILL.md`, `README.md`, `references/{boundary,protocol,restore,workflow,remote}.md`, `hao-team` boundary/launch/teardown docs, root README indexes, and changelogs. Remote trust paths remain `stub-verified only`; Linux real-PTY CI is still required beyond the macOS PTY regression.
- Final review fixes: managed grants re-sample and compare the target process generation after the marker write (mismatch, missing, or unreadable evidence reports actual permissions unknown, exits 11 `E_TRUST_BINDING`, omits `granted_by`, and never retries the marker); candidate identity now reconciles `pane process-info` foreground PID/PGID and the foreground process list against the unique shell child and rejects competing recognized foreground CLIs, while the caller's root parent must be `herdr` and non-PID 1; `etime` rejects same-generation backward movement before tolerance; failure recovery diagnostics include the actual target pane and `--machine <profile>` for remote targets; automatic grants require explicit string `label` metadata and fail closed on missing/null labels; child enumeration is limited to the target shell (Linux per-thread children files with targeted `pgrep -P` fallback; macOS minimal pid/ppid scan followed by targeted per-child `ps`) and fails closed on partial visibility; all `ps` probes force `LC_ALL=C`; the remote fail-closed branch no longer performs a redundant machine-list lookup; and the `HERDR_PANE_ID` conflict veto scans only caller-chain processes, not the herdr parent.
- Final review closure: foreground candidate matching now treats multiple recognized agent CLI kinds across a process's `name`/`comm`/`argv0`/`argv`/`cmdline` identity fields (for example `name=codex` with `argv0=claude`) as a conflict and rejects automatic grants with exit 11 and zero renames, while interpreter or unknown names still match the expected kind; remote manual failure recovery hints render their arguments with `shlex.join` so display names containing spaces remain one `--machine` value.
- Rework: the process-probe test pins the simulated platform and a synthetic Linux `/proc` root (R4); trust target resolution accepts only exact pane ids (with full tab-qualified `w:t:p` ids rechecked under the lock), exact labels, or unique exact agent names, fails closed on malformed lists/rows/ids, and re-resolves non-pane selectors under the lock before writes (R3); human confirmation pins `terminal_id` and typed `agent_session` shape (null/empty missing, malformed shapes rejected, extension fields retained in recursive sorted JSON) plus local target generation when observable, with redacted trust-read failures and no backend text leakage (R1); trust writes (`--trusted`, `--untrusted`, non-dry-run `restore`) serialize on an account-home `flock` with validated absolute root, close descriptors on interruption, recheck target/caller and revoked coordinates under the lock, emit a fixed busy-lock stderr explanation, and report marker-removed/name-verification on partial revoke failure; ordinary `name`, `formation`, and `clear` do not take the lock (R2). Synced `references/{boundary,protocol,remote}.md`, `README.md`, and changelogs; added regression tests including real PTY cases.

- **Session-bound trust**: `name --trusted` now records a binding in `<HAO_STATE_DIR>/.trust-bindings` with a fresh `grant_id` and salted session/terminal digests, preferred session anchor (or terminal fallback, requiring an anchor), and canonical machine keys; `--untrusted` and `restore` delete bindings, zero-residue cleanup removes the file, and unreadable/unsafe state fails closed with fixed redacted diagnostics. Verification covers delegated grants, sensitive dispatch (initiator and target), `ask --card`/`release`, `--card-stdin` recheck, protected waits/claims/delivery, protected `done`, protected management, and grant-generation fields stored on sensitive tasks; missing/mismatched legacy generations and generation changes reject with zero body output. Added route-level session-binding tests and updated boundary/protocol/remote/README docs. Not in this round: binding state in `status`/`list`/`doctor`, extra reads for ordinary direct `say`, and a local `pi` session-file parser. Round-2 hardening: unconfirmed terminal-anchor invalidation returns `cleanup` with exit 11 `E_TRUST_AUTHORITY` and fixed manual-cleanup text; shared verification rejects explicit coordinate conflicts and final target/caller checks re-read live identity; sensitive, `--card`, and `release` pin grant generations across stdin and re-verify inside reservation locks before audit intent; protected `done` verifies task side, machine, and grant generation; `stop` refuses unreadable target labels and rechecks each protected cancellation; target read failures use fixed text preserving structured codes; `ask` resolves an explicit machine selector once; `status` hides protected details for inactive binding callers. Round-3 hardening: pending cleanup for a terminal-anchored generation persists until manual revoke cleanup: when the trust write lock is busy the fallback records a `.trust-pending.<grant_id>` marker file created without the lock instead of rewriting the table, the lock-held in-table `pending_cleanup` flag stays, verification checks the marker for the record's generation before other state decisions, and revoke/restore/confirmed invalidation remove the marker with the record; final target responses require known active statuses and the in-lock response updates task seq/status; protected `done --final` re-verifies after the blocking state query; `stop` enforces target coordinates, refuses error-envelope and non-object `result` pane responses, and validates all `--waits` candidates (including unreadable record files) before cancelling; the remaining sensitive target snapshot read is removed; low-side release/card checks reject explicit coordinate conflicts; target `cleanup` prints the fixed manual-cleanup hint; and stop distinguishes unreadable/malformed pane metadata from a missing label key.

## 2026-12-22 · #40 Information boundary for hao and hao-team (pending merge)

- Added the `#trusted` pane-label boundary: a third label segment `-#trusted` (for example `'hao-raven-analyst-#trusted'`) is parsed fail-closed against the live presence and valid roles; only a human in an interactive terminal grants or revokes it through `hao name --trusted`/`--untrusted`; `restore` strips the marker first and never restores trust. `list`/`status --show-trust` expose `trust_marker`, `effective_trust`, and `trust_state`.
- Added boundary routing guards across `ask`, `say`, `wait`, `done`, `result`, and management commands, two-level `ordinary`/`sensitive` classification, approved high-side `--intent`/`--ref` inputs, `--as-human --wait` direct dispatch from an unlabeled interactive terminal, 80-column gate, structured `recent-unwrapped` reads, and sender integrity frames.
- Added fused egress: `hao release <ticket> [choice]` with frozen session config, group quota, sequential slots, `NEED_PUBLIC_GUIDE`, and `fcntl` reservation; `hao ask <target> --card <task|explain> -f key=value` with required `scope`, `recipient_scopes` pair checks, canonical rerendering, and `--thread` follow-up budget. Both share the final payload guard, fixed exit 11 redacted errors, zero bypass switches, and two-phase six-field session audit.
- Added read-only `hao doctor [--machine MACHINE] --boundary` self-check and the authoritative `references/boundary.md`; updated `protocol.md`, `workflow.md`, `remote.md`, `restore.md`, `SKILL.md`, and `README.md`. Remote protected paths are `stub-verified only` without a real profile, and `herdr` v0.9.5 has no pane-level access control.
- Added `hao-team` Boundary Gate references and rules for boundary-aware mode selection, layout width floor, CLI launch verification, and teardown; synced the root README index and changelog. (`#40`)

## 2026-12-14 · #36 Wait scroll-loop and missing-ledger dead-wait fixes (pending merge)

- `_ReadGate` now gates on `(state_change_seq, pane.revision)`: in steady-state idle, each round performs only 1 `pane get` and 0 `pane read`; `note_read` moved after the screen read and absorbs revision increments caused by `--lines 200` paging, while same-`seq` rescans are capped by `(2, 8, 30)`-second backoff and a retry ceiling.
- Settle screen reads now prefer `visible`; each `seq` gets at most 1 `recent-unwrapped --lines 200` deep scan, covering sentinel, lifecycle, and file modes plus hit confirmation; on completion, if `tail` is insufficient, one more deep read follows.
- When the ledger is healthy but the record has been missing from the start: if the same pane has a newer `running` record, exit 10 immediately; otherwise, after the first scan on `idle`/`done`, if no evidence appears within 10 seconds, exit 3; an unreadable ledger or inaccessible directory still degrades per r9#2. Added 9 offline tests and synced `protocol.md`.

## 2026-12-12 · #35 Global inventory reminder and true removal end state (pending merge)

- `hao doctor` adds a purely local `herdr machine list --json` check: when a remote profile with `enabled: true` exists, it outputs a `remote_machines` field and a one-line reminder pointing to `hao list --all-machines --project <name> --status --json`; with no remote, a failed list, or a malformed result, output is byte-for-byte identical to the old version, with `ok` and the exit code unchanged.
- `workflow.md` now completes the four full-machine inventory checkpoints, stops on `unreachable`, checks for duplicates and reuses existing members before creating new ones, and states that `stop` + `clear` is not removal.
- `remote.md` adds cross-machine duplicate checks and key points for true remote single-member cleanup; remote removal is stub-verified only, and the first real-machine run needs a human watching.

## 2026-12-11 · #34 hao list/status expose tab fields (pending merge)

- The JSON from `hao list` / `hao status` exposes `tab_id` when the pane has one; `--tab` filters by tab, `--tab` / `--tabs` adds `tab_label`, and a failed query degrades to `null`.
- Without new flags, or when an old stub has no `tab_id`, output is byte-for-byte identical to the old version and adds no herdr calls; `--tab` and `--all-machines` are mutually exclusive, and conflict exits 2.
- Updated the `protocol.md` schema and `workflow.md` context handoff conventions; added 7 offline tests.

## 2026-12-06 · #31 hao outward-action policy adds draft PRs and ticket notifications (pending merge)

- PRs opened in autonomous mode are always drafts; ticket updates that notify people are treated as irreversible actions, in sync with the global-instruction revision.

## 2026-12-06 · #30 hao absorbs four engineering references and the B1 outward-action policy (pending merge)

- Added four on-demand references, `references/evidence-review.md`, `decision-log.md`, `handoff-brief.md`, and `architect-principles.md`, linked to G3, autonomous mode, G4, and the architect role respectively.
- G3 final review checks key security facts against the proof ladder. G4 reporting and resume handoffs now use the decision-brief / recovery-capsule format. The architect role gains a design-principles pointer.
- The outward-action policy is in sync with B1: in human-in-the-loop mode, outward actions go to a human for review. In autonomous mode, reversible outward actions may run directly. Irreversible actions always pause. The repository hard constraints "never push to main; a human merges PRs" are unchanged.

## 2026-12-05 · #20 Cross-machine `say` and doc sync

- `say` adds `--machine`: it runs the unified precheck `herdr machine status`; an unknown machine exits 7 and unreachable herdr exits 8; omitting the target with `--machine` exits 2 to prevent falling back to the local `HERDR_PANE_ID` and mis-sending to a same-named pane on a remote machine.
- Synced hao and root docs; fixed an occasional timeout in `test_phase_r13r14` (the test itself set its herdr call timeout too low).
- This machine has no remote machine profile, so cross-machine paths are stub-verified only, with no end-to-end real-machine verification.

## 2026-12-05 · #19 Formation and position names forbid hyphens

- Formation names and position names also forbid hyphens (`^[a-z]{4,20}$`); the formation data table in `references/roles.md` contained hyphenated keys, so hao now errors at startup instead of silently ignoring them.

## 2026-12-02 · #18 Read gate, role names, and leftover processes

- Read gate: do not read the screen while the peer is working or its UI is still changing, eliminating back-and-forth scrolling during waits.
- `Breaking:` 12 role names drop hyphens, with new names such as `prodmanager`, `techlead`, and `testengineer`; a hyphenated role segment in an old label is no longer recognized as a known role (`tier` is null).
- `status` shows leftover processes and waiters on the pane; `stop --waits` / `--orphans` can end leftover waits and shell commands.

## 2026-12-01 · #17 Formation collaboration

- Added `hao formation`: default formations, G0–G4 gates, and handoff formats.
- A pane has only one in-flight task at a time; a new dispatch replaces the old task, and the displaced waiter receives an explicit notice.
- Added a documentation command guard (`test_doc_commands.py`): it checks that every hao command in `hao/README.md`, `SKILL.md`, and `references/workflow.md` parses with `build_parser()`.

## 2026-11-27 · #14 hao/README.md rewrite and CLI surface completion

- Rewrote `hao/README.md` and completed its command surface and usage notes.

## 2026-11-27 · #13 Sentinel hyphen tolerance

- Sentinel matching tolerates one hyphen inserted between the two token halves (only when each half is 8 characters and the concatenation matches a known token).

## 2026-11-27 · #12 Wait kernel split

- Split the wait kernel into `scripts/waiting.py`, merged into the `hao` namespace at load time, keeping unit-test patches and offline guards unchanged.

## 2026-11-27 · #11 Screen-read throttling and scroll convergence

- The `wait` fast path routes read frequency by agent state, reducing screen flips and scrolling while the peer is actively outputting.

## 2026-11-26 · #10 Renamed to hao

- `herdr-agent-ops` was renamed to `hao`, introducing 28 tiered role directories and tier-based dispatch (brief length and default output limits tighten with the tier).
