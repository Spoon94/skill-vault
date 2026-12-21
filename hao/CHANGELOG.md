# Changelog

The `hao` skill records changes in reverse order by **merge date + PR number**, not semantic version numbers; dates and PRs map directly to `git log` and GitHub PRs for traceability.

## 2026-12-22 · #TBD Information boundary for hao and hao-team (pending merge)

- Added the `#trusted` pane-label boundary: a third label segment `-#trusted` (for example `'hao-raven-analyst-#trusted'`) is parsed fail-closed against the live presence and valid roles; only a human in an interactive terminal grants or revokes it through `hao name --trusted`/`--untrusted`; `restore` strips the marker first and never restores trust. `list`/`status --show-trust` expose `trust_marker`, `effective_trust`, and `trust_state`.
- Added boundary routing guards across `ask`, `say`, `wait`, `done`, `result`, and management commands, two-level `ordinary`/`sensitive` classification, approved high-side `--intent`/`--ref` inputs, `--as-human --wait` direct dispatch from an unlabeled interactive terminal, 80-column gate, structured `recent-unwrapped` reads, and sender integrity frames.
- Added fused egress: `hao release <ticket> [choice]` with frozen session config, group quota, sequential slots, `NEED_PUBLIC_GUIDE`, and `fcntl` reservation; `hao ask <target> --card <task|explain> -f key=value` with required `scope`, `recipient_scopes` pair checks, canonical rerendering, and `--thread` follow-up budget. Both share the final payload guard, fixed exit 11 redacted errors, zero bypass switches, and two-phase six-field session audit.
- Added read-only `hao doctor [--machine MACHINE] --boundary` self-check and the authoritative `references/boundary.md`; updated `protocol.md`, `workflow.md`, `remote.md`, `restore.md`, `SKILL.md`, and `README.md`. Remote protected paths are `stub-verified only` without a real profile, and `herdr` v0.9.5 has no pane-level access control.
- Added `hao-team` Boundary Gate references and rules for boundary-aware mode selection, layout width floor, CLI launch verification, and teardown; synced the root README index and changelog. (`#TBD`)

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
