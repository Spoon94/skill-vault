# Changelog

按合并日期 + PR 编号倒序；不使用语义化版本号。日期与 PR 可直接对照 `git log` 和 GitHub PR。未合并的 PR 标注“待合并”。

## 2027-01-02 · decision-replay skill and offline comparison

- Add the top-level `decision-replay` skill for explicitly named, read-only reassessment of one earlier decision against new facts, feedback, or a changed audience: separate quoted evidence from inference, report continue / local revise / withdraw / verify-first with what can continue, what must pause, a responsible owner and one next step, and never execute material, write state, grant sending permission, or replace existing brainstorming/planning flows.
- Add the optional POSIX Python 3.9+ standard-library `scripts/compare.py`: strict UTF-8 JSON snapshot or single-event comparison over two explicit regular non-symlink files (≤4 MiB each, non-blocking open and fstat), deterministic one-line JSON output (`scope, pr_fields, added, removed, changed, uncompared`), exit codes 0/1/2, fixed one-line error categories, and no network, writes, subprocesses, config probing, input echo, or path following.
- Sync the bilingual README combination example and skill index, bilingual INSTALL notes for the optional script, self/skip upstream-manifest record, both skill maps, and this changelog.

## 2026-12-31 · #56 Pi editor and status-bar decoupling (pending merge)

- Decouple Pi editor emptiness from status-bar display: verify a bounded single-line box and scan the whole visible screen for approval with a top-border history barrier and tight active-overlay handling, classify bright interior text as draft, accept only a bounded passive status tail with compact structural evidence, and keep conservative `unknown` rejection for malformed frames, conflicts, interaction prompts, and unstructured prose. Ordinary Pi `ask` now defers old-running supersede, old file-result removal, and new-running record commit until the final pre-send guard check passes, leaving prior tasks/results untouched on refusal while preserving `superseded_by` on success; untested real footer/plugin configurations remain `stub-verified only`.
- Reject active Pi overlay misclassification and ambiguous status rows: keep an adjacent menu above the top border when a prior history/completion line precedes it, prioritize verified blocked Pi before ANSI parsing, add bounded 2–4-line soft-wrap approval joins only across ASCII-letter seams whose complete cross-seam word is covered by an existing English approval phrase, veto per-cell and middle-dot subgroup interactions, and limit single-column tails to a hierarchy string, hierarchy plus ASCII bracket tag, or 1–8 compact key-value pairs (the last 16-line box window includes blank physical lines). Replace the ordinary Pi final-refusal path with a preflight transaction that acquires a hidden per-pane placeholder and nonblocking standard record locks before the final read, re-verifies the old-running snapshot and shared-result fingerprint/ownership, stages new and cancellation copies with same-directory hardlink backups, publishes atomically only after the final guard allows, rolls back completed steps in reverse on failure, and cleans staged files/locks/placeholder without touching prior tasks/results on refusal or failure.
- Extend ordinary Pi `ask` transactions to cross-machine dispatch and harden preparation recovery: resolve selectors through the verified enabled machine inventory to a canonical ID, key per-pane placeholder locks and isolated `remote@<K>@<sid>.md` results by canonical machine and pane, keep final-check refusals from cancelling old tasks or deleting old results, verify old-result ownership/path/aliases before atomic replacement, release flock-held placeholders with inode-checked unlink-then-close so process exit or SIGKILL allows safe empty-marker reuse, and clean transaction-owned temporary files while re-raising KeyboardInterrupt/SystemExit. Accept the single ASCII `~` home marker as the first non-empty Pi tail row and allow one bounded Title-Case 2–3-word middle display subgroup in a vertical row when at least two compact-evidence sibling cells exist.

## 2026-12-29 · #53 external review fixes and pure refactors (pending merge)

- Accept bounded Codex extended footer rows: 3–4 segment path/branch/position/client rows and exactly 5 segment usage rows with Decimal range checks (prefixed and capacity percentages 0–100, positive capacity, duration ≤86400s, version-anchored tail ≤64) plus 160-character line limits; partial, negative, free-text, and overflow rows remain rejected, preserving existing footer whitelist and shape rules.
- Preserve visible input inside Claude boxes: strip a single paired trailing side border only when matching same-character left/right borders frame the prompt, keeping unpaired or trailing bright `│`/`┃`/`║` as draft; require contiguous same-color background across the Codex shaded box middle row; and scope the Codex shaded-box placeholder to `Ask Codex to do anything` only (other dim text -> `unknown`) while generic unshaded input keeps its placeholder set.
- Harden dispatch input guard from external review: bounded approval scan below the input-box bottom border (approval priority; no clears or confirm keys on rejection), Claude upward approval scan stops at verified top borders, Codex rejects incomplete shaded boxes whose `›` row lacks background next to shaded padding, and verified Claude `❯`+NBSP boxes are final (bright text -> draft, style ambiguity -> unknown, no generic placeholder fallback).
- Recognize bounded Claude idle/done generative ghosts in verified equal-width single-line boxes (strict `❯`+NBSP and all-dim 1–160-char text -> `prompt_placeholder`; mixed/bright/oversized/malformed remain rejected) and Codex idle/done three-line shaded input boxes (unique same-background block, strict bounded footer whitelist, optional trailing ellipsis, wrapped/malformed/unknown rejected); other clients and non-ready statuses keep conservative behavior.
- Refine Pi prefix handling: version-prefixed footer words accept a single ASCII uppercase letter or lowercase `v` (other lowercase rejected), and the title prefix is fixed lowercase `pi` before slash/middle-dot suffix checks; old unversioned/compact forms remain unchanged.
- Extend Pi status field grammar for refined formats: compact ordered `dhms` durations in T, two-decimal `N%/Q` only when the same line's U is the single-uppercase-prefixed K/M form (old `N/N` keeps one-decimal guard), and version-prefixed `V`/`v` footer left/right groups with conservative rejection of unproven unversioned multi-dot shapes.
- Accept extended real Pi status bar fields without weakening the input guard: header `I +N` count, `pi · label` final slot, single-uppercase-prefixed K/M usage, `N%/Q` percentage/capacity, and `W V W · W` timing with optional `...`; old compact forms and conservative `unknown` rejection of unproven shapes remain, with no new permission or auto-clear/confirm behavior.
- Parse Pi status bars with finite field-level grammar (2/3/4-slot header, strict lowercase `pi`, optional `↑N ↓N`, required `used/total`/`▄N%`, optional timing/dots suffixes, strict header/metrics footer sequence); known Pi outside idle/done never falls back to generic prompt acceptance, while malformed/unknown Pi frames return `unknown` and `agy`/other clients keep their existing rules.
- Move wait runtime state to explicit per-invocation `WaitState`/`CommandOutcome`/`WaitContext` with lazy explicit clock/Herdr/store/policy dependencies; hand committed results to the owning command outcome (survives pre-output timeout, cleared after output), inject per-call Herdr deadlines for pull sends through explicit deps, isolate nested diagnostics/suspected-missing-done flags, deep-freeze `WaitConfig`, and wire store ledger/receipt/pull factories. B3 (direct-callback conversion) remains pending.
- Pass frozen `DispatchRequest`/`CardContext` plus a boundary-approved `ResolvedDispatch` to controlled dispatch, remove the two 25-parameter forwarding shells, forward the same three bundles to remote-controlled dispatch, and separate ask validation/route selection/sending helpers without changing `cmd_ask`'s signature. C3 (execution-internal transaction/compensation split) remains pending.
- Accept verified idle `pi` empty input boxes and the exact `agy` grey `Auto mode: edits...` placeholder (palette grey `38;5;8` and basic `90`), while rejecting drafts, prompt-like interior text, malformed/multiple boxes, unrecognized trailing lines and mis-colored or suffixed placeholders; agent kind/status metadata is reused through initial and pre-send checks without extra `say`/`release` queries.
- Resolve one approved adapter launcher path for `probe`, no-lease `start`, lease recovery, post-lock rechecks and `release` from applicable plans and instance leases; custom launcher paths now work end to end, conflicting/broken evidence refuses with exit 11 `identity_changed`, release plans preserve the approved path, and confirmed release permits a clean restart on the same slot. Cross-machine adapter paths remain `stub-verified only`.
- Replace ad hoc negation splitting with one finite left-to-right scanner for `suggest`: sentence-prefix and inline `也`/English negations, parallel first prohibitions with full objects (including descriptive `不可用`/`不可靠`/`不得不`), turn recovery, bounded length handling and exact-original constraint slices with ordered deduplication.
- Split conjunction negations such as `也不要做故障处置` into preserved `constraints` while keeping positive `也需要做...` in the objective, preserving deduplication, order and task-card constraints.
- Pin suggest, waiting-context and adapter CLI behavior, narrow `_NamespaceCtx` writes to a 13-key allowlist, make `build_role_plan` the single suggest planning entry point, split `cmd_adapter` into probe/start/release helpers, and add an empty-command control to the cold doctor zero-write test.

## 2026-12-27 · #51 unified task cards and review lifecycle (pending merge)

- Add a read-only `status --tasks` view (five states, 15-key whitelist, JSON/text rendering, active-coordinator filtering and fail-closed revoked-trust exit 11), remove `waiting.py` exec loading in favor of an explicit context namespace with standalone loading and unchanged patch seams, and unify wait budgets across status/fetch/verify probes with `ContextVar` budget propagation into bounded Herdr calls (no signature change, monotonic deadlines, process-group reclamation, preserved exit classification).
- Add deliverable-based role suggestion: expand `ROLE_HINTS` for copywriting/announcement work, split negative clauses into preserved `constraints` instead of scoring forbidden actions, return read-only `reuse_candidates` and `review_recommendation`, support `--role`/`--require-trusted`, and emit a validated `--task-card` object or one-line JSON for direct `ask --task` use; no trust changes.
- Add an on-demand cross-machine adapter lifecycle: frame-local read-only `ping` (`_OPS`/`_READ_ONLY_OPS`) with a closed ten-key result and zero receipt/nonce writes, origin `pull.probe`, and `hao adapter probe|start|release` with fixed JSON/exit codes, borrowed reuse without lease markers, plan-authorized created leases, generation rechecks, and six-guard loop-only release. Default `doctor --task-pull` stays static and read-only; all verification is stub-verified only until real two-machine acceptance.
- Protect unsent drafts and approval screens before dispatch with two read-only visible ANSI input checks (bounded snapshot, in-memory classification, no draft text logged or echoed): reject drafts with exit 6 `input_not_empty`, approval/blocked screens with exit 5 `approval_pending`, and unreadable/unknown screens with exit 8 `input_unverified` before side effects and again immediately before `agent prompt`; clean up only the new record and treat second-check rejection as definitely unsent.
- Remove the custom dual-end HMAC shared-key pairing from pull transport and config schema (`key` fields are rejected); verify receipts over Herdr using pinned adapter/target pane metadata, existing trust bindings, per-task private receipt capabilities, nonces/deadlines and request hashes.
- State the trust boundary of the keyless pull transport accurately: reply authentication is weaker than with the removed key for principals that can write the adapter pane through Herdr without reading remote files, and list the five isolation conditions a trustworthy receipt depends on.
- Rename the v2 pull diagnostics from pairing wording to configuration wording: reason codes `target_not_configured`, `origin_config_on_origin_host` and `executor_config_required`, the `pull_config` checks, and updated next-step hints. v1 question pairing terms are unchanged.
- Report a wait budget that runs out on a v2 pull task as exit 4 with the task not claimed yet, bound probe retries with backoff before reporting exit 8 for an unresponsive adapter, keep timeouts of state-changing requests as exit 8, and classify transport lock wait timeouts separately from real refusals.
- Add body-free staged error codes for v2 pull: executor `done` refusals name one of eight fixed `E_PULL_*` causes in a fixed order that does not reveal whether a task exists, and origin exit 8 distinguishes an unsent registration from an unknown confirmation. Exit codes are unchanged.
- Apply the shared wait budget rules to the final verification before claiming a v2 pull result, keep the first round's necessary remote reads on the real remaining budget without a minimum floor, apply minimum budget floors only to later rounds, and distinguish unsent registration from an unknown outcome.
- Validate task fields before dispatch and keep constraints visible across allowed routes. Add seven templates and examples for reconciling payments and reviewing announcements.
- Check controlled seat occupancy across task directories in the same trust domain. Release the executor at delivery and exclude expired work from the running list.
- Pull approved, sanitized task results over Herdr from the originating coordinator. Require an explicitly paired adapter. Keep protected results local and return only a handle. Physical two-machine verification is pending.
- Record acceptance separately from delivery and claim. Link rework to the original card and preserve evidence, reviewer requirements, and the original task on uncertain delivery.
- Separate v2 task-pull status from question readiness in status --show-trust, and add a strictly read-only deployment preflight (doctor --task-pull) and a repeatable synthetic first-acceptance sample.
- Keep executor task-pull diagnostics strictly local and role-aware (reject cross-machine selection before resolution or Herdr calls, report origin items as unverified on executors, and verify local allowed targets), and parse component versions against minimum Python 3.9 and Herdr 0.9.5 requirements.
- Resolve doctor --task-pull --target through unique trust target selection (pane ID, label, or unique agent name) with distinct unverified reasons for unresolved selectors, lookup failures, and unreachable targets, and document a minimal restricted adapter launcher and first-run checks.
- Canonicalize machine selectors on trusted say paths so display labels deliver once to the right host while refusing unknown or ambiguous names, and compute status --show-trust sendability internally for non-coordinator viewers without exposing binding details.
- Add a diagnostic-only --role origin/executor hint to doctor --task-pull local preflight so unconfigured executors report missing local pairing on executor items and keep origin items unverified without changing default output or executor isolation.
- Keep adapter metadata and capacity checks strictly local during --role executor preflight so a misplaced origin configuration reports role_config_mismatch as unverified without selecting or probing remote machines.

## 2026-12-25 · #49 trust-domain credential reuse and cross-machine peer tasks (pending merge)

- Moved trust bindings, `.trust-revoked` grant tombstones, `.boundary-egress` frozen config/quota, `boundary-audit.jsonl`, `.boundary.lock`, `.enhanced-required`, `receipt-pairings.json`, and the private receipt registry into the domain trust store D (`HAO_TRUST_DIR`/`HAO_TRUST_DOMAIN`, strict 0700/0600 ownership/no-symlink, never `HAO_STATE_DIR`/`TMPDIR`/cwd fallback) so credentials and quota are reused across task directories T while task records stay in T; switching T never resets quota and a missing state/latch/legacy-T egress file fails closed instead of silently downgrading enhanced mode.
- Added human-gated repair for already-`#trusted` labeled panes unbound in D with a fresh `grant_id`, and added read-only `status --show-trust` diagnostics (`caller_binding`, `communication`, informational `legacy_review`, fixed enums only) plus `doctor --boundary` sibling fields (`trust_domain`, `remote_receipt`) without changing existing checks or `state` rules.
- Added paired default-mode high-trust cross-machine `ask`/`done`/`wait` using daemonless on-demand stdio JSON-RPC from local `receipt-pairings.json` (single-use ref, R local OS process checks, O L3 atomic completion, single O wait claim, idempotent lost-ACK retry, fail-closed `E_CHANNEL_DENIED` exit 11); all real cross-machine links are `stub-verified only` and low→high remote/cross-tier routes remain refused.
- Synced `hao` SKILL/README/references, bilingual root README rows, and both changelogs. A few existing test fixtures' storage paths and env plumbing were updated to match the domain store while security assertions, expected values, and goldens were preserved unchanged.

## 2026-12-25 · #47 unified peer and egress standard cards (pending merge)

- Unified ordinary low-side peer messages and questions: member-to-member `say` sends a visible `message` card (`card_id: msg-<12hex>`) with `say --json` adding `type`, `card_id`, and `created_at`, and local low↔low `ask` wraps the verbatim question in a visible `question` card (`card_id: card-<shortid>`) inside the existing prompt template while returning `type`, `card_id`, `task_id`, and `created_at` alongside all existing keys; no new task record, token, ledger lock, or backend call is added, and `--text-only`, remote, human/self, missing/invalid-label, trusted, and refused routes stay unchanged.
- Added `result` card correlation for ordinary and enhanced completions: successful `wait`/`ask --wait` on card-linked records returns `type: "result"`, `card_id: res-<shortid>`, `reply_to`, `task_id`, and `created_at` while preserving legacy payload semantics, existing record/token/target checks, and unchanged results for cardless, error, timeout, cancelled, or default controlled records; enhanced `ask --card`/`release` gain only local ledger and JSON linkage (`type: "task"`, `task_id`, `card_id`, `created_at`) with wire prompts, approval contract, audit rows, quotas, and `.boundary-egress` bytes untouched.
- Synced `hao/README.md`, `hao/references/protocol.md`, `hao/SKILL.md`, root README rows, and changelogs; generated `test_issue43_card_unification.py` and adapted one legacy prompt assertion. Cross-machine member `say` and remote paths remain `stub-verified only`.

## 2026-12-25 · #45 hao and hao-team catalog and communication expansion (pending merge)

- Expanded `hao`'s role catalog from 28 to 76 roles with duties, forbid lines, and concrete deliverables across R&D and non-R&D work; replaced the name list with a curated 2,000-name pool (40 groups × 50 with real glosses), removed 78 words including 3 CLI-kind collisions, added a two-layer sensitive/CLI-kind denylist with zero-echo interception across `name`/`formation --names`/`suggest --custom`, and preserved clean custom names and `restore`/`clear` compatibility.
- Extended `suggest` with phrase-weighted scoring, name+role recommendations (cross-domain `roles` with `deliverable`/`matched_by`), `--count`/`--offset` pagination, and fixed no-match/exhausted hints while keeping the default 3 candidates and existing callers compatible.
- Added default and enhanced security modes for trusted communication: checked high↔high `ask`/`say`, high→low single controlled ledger replies with `reply_trust`/`untrusted_data_notice` and untrusted-data handling, low→high and high→low `say` refusal, atomic `.boundary-egress` anti-downgrade activation, read-only `doctor --boundary` mode reporting (default mode does not block solely for a missing approval config), and retained session-binding and grant-generation defenses; enhanced mode keeps approval contracts, cards, `--intent`/`--ref`, quotas, and audit.
- Synced `hao` and `hao-team` documentation, bilingual root README rows, and changelogs; reconciled existing tests with the new catalogs/routes and added two end-to-end `World` fake-herdr scenario demos (quarterly review and payment incident). Cross-machine and remote paths remain `stub-verified only`.

## 2026-12-22 · #42 Delegated trust grants and trust confirmation terminal fix (pending merge)

- Fixed the human `--trusted` / `--untrusted` confirmation gate on macOS control terminals: `/dev/tty` is opened as an unbuffered binary stream and wrapped in a UTF-8 `TextIOWrapper` with explicit flush and close cleanup, so the confirmation prompt appears instead of failing before display. Added real controlling-PTY regression tests for grant/revoke success, wrong confirmations, VEOF, invalid UTF-8, non-TTY stdin/stderr, no controlling terminal, and CLI end-to-end flow.
- Added delegated `--trusted` grants after the first human grant: an active trusted agent may grant another online local pane after `hao` verifies strict caller metadata, local `pane process-info --pane <caller>` `shell_pid` and a contiguous PPID chain to the unique live matching agent main process and non-PID-1 parent (environment values are only a conflict veto), plus target `pane process-info --pane <target>` `shell_pid` and unique live direct agent child start-time/`etime` evidence rechecked before naming and before the marker. Missing, ambiguous, tree-outside, same-name-restart, or remote-target evidence fails closed with zero marker writes to human confirmation; managed self-grant is refused before the already-trusted check.
- Changed trusted grants to commit the ordinary `agent rename` first, recheck both endpoints and target generation, write the `pane rename` `'hao-<name>-<role>-#trusted'` marker last, and require active readback before success. Marker write failures/lost responses exit 8 without retry and report actual permissions unknown / marker may already be active; readback failures exit 11 `E_TRUST_BINDING` with the same warning. `--untrusted` remains human-only; revocation does not cascade to already committed downstream grants. Successful `--trusted --json` adds `granted_by` (`human` or `agent:<name>`) only after active readback; failures, `--dry-run`, plain `name`, and `--untrusted` omit it, and no `SessionAudit` record is written. Synced `hao` and `hao-team` documentation, bilingual root README index rows, and tests.
- Final review fixes: managed grants now re-sample target process generation after the marker write and return the unknown-permission warning without `granted_by` on mismatch/missing/unreadable evidence; foreground PID/PGID and foreground process-list reconciliation rejects a non-foreground or ambiguous candidate and requires a `herdr` root parent; `etime` rejects backward movement before tolerance; remote manual failure diagnostics include the correct `--machine <profile>` and pane for status and revocation; automatic grants require explicit string `label` metadata; child enumeration is limited to the target shell with fail-closed partial-visibility handling; all `ps` probes force `LC_ALL=C`; the remote fail-closed path drops the redundant machine-list lookup; and the environment conflict veto excludes the herdr parent process. This version does not provide cross-machine automatic grants; remote targets remain human-granted.
- Final review closure: conflicting recognized agent CLI kinds across one foreground process's identity fields reject automatic grants with zero renames while interpreter or unknown names still match the expected kind; remote manual failure recovery hints shell-quote all arguments via `shlex.join` so display names containing spaces remain one `--machine` value.
- Rework: the process-probe test pins the simulated platform and a synthetic Linux `/proc` root; trust target resolution accepts only exact pane ids (rechecking the full tab-qualified id under the lock), exact labels, or unique exact agent names, fails closed on malformed lists/rows/ids, and re-resolves non-pane selectors under the lock before writes; human confirmation pins `terminal_id` and typed `agent_session` shape (null/empty missing, malformed rejected, extension fields retained) plus local target generation when observable, with redacted trust-read failures; trust writes (`--trusted`, `--untrusted`, non-dry-run `restore`) serialize on an account-home `flock`, close descriptors on interruption, recheck target/caller and revoked coordinates under the lock, and surface fixed busy-lock diagnostics; ordinary `name`, `formation`, and `clear` do not take the lock. Synced `hao` documentation and added regression tests. This version does not provide cross-machine automatic grants; remote targets remain human-granted.

- **Session-bound trust**: `hao name --trusted` records a session/terminal binding (salted digests and a fresh `grant_id`) in the state directory, rejects first grants without a verifiable anchor, and `--untrusted`/`restore` delete bindings; remote operations bind keys and backend work to one canonical profile ID. Live verification now covers delegated grants, sensitive dispatch targets, `ask --card`/`release`, `--card-stdin` after stdin, protected waits and management, and task records store caller/target grant generations checked before claim and delivery. Fails closed on missing, changed, suspended, or unreadable bindings; documents two remote topologies, limits, and unsupported follow-ups; adds route-level tests. Round-2 hardening: unconfirmed terminal-anchor invalidation returns `cleanup` (`E_TRUST_AUTHORITY`, fixed manual-cleanup text); shared verification rejects explicit coordinate conflicts; sensitive/`--card`/`release` pin grant generations across stdin and re-verify caller and target inside reservation locks before audit intent; protected `done` checks task side, machine, and generation; `stop` refuses unreadable target labels and rechecks protected cancellation; target read errors use fixed text; `ask` resolves the machine ID once; `status` hides details for inactive binding callers. Round-3 hardening: persistent per-generation pending cleanup cleared by revoke cleanup, with a lock-free `.trust-pending.<grant_id>` marker file (never a table rewrite) when the trust write lock is busy, the lock-held in-table `pending_cleanup` flag retained, and marker removal on revoke/restore/confirmed invalidation; known active target statuses and in-lock seq/status updates; protected `done --final` re-verification; `stop` coordinate and candidate-all validation, malformed error/non-object `result` refusal, and unreadable `--waits` record exit 8; removal of the remaining sensitive snapshot read; low-side coordinate-conflict rejection; and target cleanup hints.

- Round 3 review rework: protected management writes (`cancel`, `abort`, `abort --interrupt`, `stop --waits`, labeled `stop` before the first terminate/key send) re-verify the entry pane, active coordinator role, active binding, and `grant_id` inside the trust write lock, with one pinned generation and batch cancellation for `--waits`; protected `done --final` re-verifies and writes completion under one trust write lock and protected wait final delivery re-verifies/writes/consumes under one trust write lock (human direct and pure ordinary tasks take no lock); the plain `ask` implicit supersede path refuses protected in-flight records (`E_ROUTE_DENIED`, zero cancel/send) and exits 8 on unreadable records. `status --show-trust` now adds read-only `binding` (`active`/`changed`/`suspended`/`unbound`/`invalid`/`cleanup` or `absent`) and fixed `binding_hint` (visible to human callers, the pane itself, and active-binding callers; omitted for other callers viewing a `#trusted` pane; no extra local backend round trip; text mode prints one `binding: <state>` line; `list --show-trust` unchanged). Delegated grants now require a native session anchor on the caller and a live native `agent_session` reference on the target (terminal-only caller or session-less target exits 11 `E_TRUST_AUTHORITY` before any write with a fixed hint to grant from an interactive human terminal; human grants to session-less terminal-anchored seats remain allowed). Synced `references/boundary.md`, `references/protocol.md`, `README.md`, and `SKILL.md`.

## 2026-12-22 · #40 Information boundary for hao and hao-team (pending merge)

- Added the `#trusted` pane-label information boundary: fail-closed live trust parsing, human-only `--trusted`/`--untrusted` authorization, lifecycle and `restore` marker stripping, protected routing across `ask`/`say`/`wait`/`done`/`result`/management commands, approved high-side `--intent`/`--ref` inputs, 80-column gate, structured `recent-unwrapped` reads, and sender integrity frames.
- Added fused egress (`hao release` and `hao ask --card`) with session-temporary `$HAO_EGRESS_CONFIG`, `recipient_scopes` pair checks, shared final payload guard, fixed exit 11 redacted errors, zero bypass switches, session quota that never resets, and two-phase six-field session audit; added read-only `hao doctor --machine <profile> --boundary` and `hao/references/boundary.md`.
- Added `hao-team` Boundary Gate documentation and rules for sensitive team formation, layout 80-column floor, CLI launch verification, teardown, and remote isolation disclosure; synced bilingual root README index rows and `hao` documentation. Remote protected paths are `stub-verified only` without a real profile, and `herdr` v0.9.5 has no pane-level access control.

## 2026-12-21 · #38 Prune unused upstream skills, sync vendored skills, and translate hao/hao-team to English (pending merge)

- **Guardrails**: add a stdlib repository validator (`tests/test_repo_skills.py`) and `docs/upstream-manifest.json` recording per-skill origin, release tag, pinned commit, review head, license, merge strategy, local adaptations, `excluded_paths`, and verification evidence; point the Codex install paths in `INSTALL.md` / `INSTALL.zh.md` to `~/.agents/skills/` and project `.agents/skills/`; add `rule-diet/agents/openai.yaml` with implicit invocation disabled while keeping `show-me`'s field; narrow the `AGENTS.md` / `AGENTS.zh.md` frontmatter rules (`compatibility` only when prerequisites exist; descriptions must be valid YAML strings).
- **Part C — remove 12 unused upstream skills (`66 -> 54`)**: delete 8 `anthropics/skills/*` and 4 `superpowers/*` directories; update the bilingual README indexes and counts (`21 -> 17`, `6 -> 5`, `8 -> 7`, `12 -> 6`), `anthropics/README.md`, both `skill-map` SVGs, `.ai_task/skills-task.md`, and `tdd-playbook/SKILL.md` with its test; register the 12 paths in `excluded_paths`. Known dangling skill-name instructions in retained upstream files are intentional and left unpatched.
- **Part B — upstream sync and re-adaptation**: pin `obra/superpowers` v7.1.0 (`522986d`), `kepano/obsidian-skills` 1.2.4 (`bd08ace`, excluding `obsidian-headless`), `max-sixty/worktrunk` v0.85.1 (`d275e56`), `tt-a1i/archify` v3.4.0 (`50e924b`, `diagram-html`), `cli/cli` v2.108.0 (`2f28d66`, `gh`), and `modem-dev/hunk` v0.26.0 (`924f95a`, `hunk-review`); pin `anthropics/skills` at `c82f95b` (no release tag) and `yizhiyanhua-ai/fireworks-tech-graph` (`diagram-image`) at `1ca1ff9`; reapply local adaptations (`I1`, `I2`, `I7`, `I8`) and record verified upstream origins for the remaining skills. `diagram-html` (archify v3.2 -> v3.4.0; upstream license MIT -> Apache-2.0 with MIT terms preserved, already at the v3.2 base) grows from about 5.2 MiB / 195 files to about 28 MB / 789 files; license review found no copyleft or incompatible terms.
- **Part A — English migration for `hao`, `hao-team`, and historical docs**: translate `hao/`, `hao-team/`, `docs/superpowers/` (36 files), `hao/CHANGELOG.md`, `tests/hao*`, and the active `AGENTS*.md` language rules to English without changing machine-readable contracts (sentinels, labels, regexes, JSON schema, CLI flags, exit codes). `waiting.py` keeps bilingual English/Chinese legacy echo and task-end delimiters; `names.md` keeps all 1,600 unique names and `Keywords (zh):` lines; historical `docs/superpowers/` text replaces local agent names, absolute paths, and model names with role names and generic descriptions, while upstream-shipped generic path examples and model names stay as-is.

## 2026-12-14 · #36 hao 等待滚屏与台账缺失死等修复（待合并）

- `hao wait` 的读屏门控改为 `(seq, revision)` + `visible` 优先：稳态 idle 不再每 2 秒触发 `--lines 200` 翻页，同 `seq` 深扫最多 1 次并带 `(2, 8, 30)` 秒退避；覆盖 sentinel/lifecycle/file 与命中确认。
- 台账健康但记录自始缺失时，同 pane 有更新 `running` 立即 exit 10，否则 `idle`/`done` 满 10 秒仍无证据 exit 3；台账不可读（含 `chmod 000`）仍降级到 pane 证据。
- 同步 `hao/references/protocol.md`，新增 9 条离线测试。

## 2026-12-12 · #35 全局盘点防重复建员与单成员真清理（待合并）

- `hao doctor` 在存在 `enabled: true` 的远端 profile 时输出 `remote_machines` 与一行提醒，指向 `hao list --all-machines`；无远端时输出与旧版逐字节一致，`ok` 与退出码不变。
- `hao` 与 `hao-team` 文档要求建队、派活、验收、解散前做全机盘点，`unreachable` 非空时停手；新建前按在线成员查重，同角色直接复用。
- `hao-team` 解散与 teardown 写明 `hao stop` + `hao clear` 只是逻辑摘牌；单成员移除必须退出进程、清身份、关 pane 并全机复验。远端移除仅桩验证，首次真机须人盯。

## 2026-12-11 · #34 hao list/status 补 tab 字段，hao-team 补齐选型与全生命周期（待合并）

- `hao list` / `hao status` JSON 在 pane 有 `tab_id` 时透出 `tab_id`；`--tab` 过滤，`--tab` / `--tabs` 补 `tab_label`，失败降级 `null`。
- 不加新 flag 或旧 stub 无 `tab_id` 时输出与旧版逐字节一致，且不增加 herdr 调用；`--tab` 与 `--all-machines` 互斥 exit 2。
- `hao-team` 新增单代理、单代理加子代理、编队三种方式的选型指南与“先判：该不该建队”入口（原 #32）。
- `hao-team` 补齐 tab 编排、等分布局、解散 7 步与 worktree 清理；根 README 双语行同步。

## 2026-12-06 · #31 全局指令定稿的三处措辞修订（待合并）

- `agents/CLAUDE.md` 与 `agents/AGENTS.md` 同步修订三处：可逆对外动作除非会触发部署、发布或通知到人，否则直接做，PR 开成草稿；进入自主模式的信号写明是用户交出决定权，或经 `/goal` 这类明确的命令设目标；“先写失败的行为测试”限定为落地的新改动。定稿由 3102 字节增至 3303 字节。
- `hao` 的对外动作口径同步补充：自主模式下开的 PR 一律是草稿，会通知到人的工单更新按不可逆处理。
- 方案升到 v9，记录这三项决定。

## 2026-12-06 · #30 rule-diet 技能、hao 工程参考与 CLAUDE.md 只留原则方案（待合并）

- 方案文档：`docs/superpowers/plans/2026-12-06-claude-md-principles-only.md`（整份 `CLAUDE.md` 草稿、逐句对照、五个真分歧的取舍、pstack 60 个技能的吸收定案）与设计推演留档。全局配置本身未改动。
- 新增 `agents/CLAUDE.md` 与同文的 `agents/AGENTS.md`（仅标题不同）：新版全局指令的定稿，供自行替换。
- 新增 `rule-diet` 技能：入口 + 3 份按需参考 + 来源页。默认干跑，只出报告；用户逐批批准后，才把可执行规则转成检查并删掉被替代的文字；拿不准的规则做盲评消融。
- `hao` 新增四份按需参考：证据复核（G3）、决策台账（自主模式）、汇报与恢复交接（G4）、架构师设计原则；对外动作口径与方案同步。
- `rule-diet` 的 5 条硬护栏：默认干跑；删改前逐批经人确认；仓库规则用独立 worktree、全局配置改前做时间戳备份；软链只标记，不通过链接修改或删除；安全红线在机械检查上线验真前不删散文。
- 根 `README.md` / `README.zh.md` 的技能索引与开发流程分类已同步（65→66、20→21）。

## 2026-12-05 · #26 tdd-playbook 语言无关 TDD 技能

- 新增 `tdd-playbook` 技能：入口 + 7 份工作流参考 + 来源页，覆盖任务拆解、用例设计、测试结构与诚实性、双学派与测试替身、两层重构。
- 语言无关：不绑定具体语言、框架或命令；课程内容已脱敏，开源参考实名列于 `references/sources.md`。
- 根 `README.md` / `README.zh.md` 的技能索引与开发流程分类已同步（64→65、19→20）。
- 技能经过 14 个项目、13 种语言的实战验证（19 次运行 18 次通过，112 处定向变异杀死 106 处），三轮反馈共 30 条落进文档；见 `docs/superpowers/specs/2026-12-06-tdd-playbook-validation-report.md`。

## 2026-12-05 · #25 AGENTS.md 与 CLAUDE.md

- 新增仓库级开发规则 `AGENTS.md` 与中文 `AGENTS.zh.md`；`CLAUDE.md` 作为入口指针。

## 2026-12-05 · #24 hao-team 薄编排技能

- 新增 `hao-team` 技能：4 问向导、Plan-then-Apply 确认闸门、复用 `hao` 实时编队数据、CLI/模型参数运行时探测。
- 只做编排：建队由 `herdr` 执行，角色、编队与任务协作仍归 `hao`。

## 2026-12-05 · #22 跨机状态与项目聚合

- `hao list` 增加 `--status` 与 `--all-machines`：在线/离线/未纳管快照、按 workspace 名（如 `myproject`）跨机聚合、零快照落盘。
- `hao status --machine` 与台账 `(machine, target)` 隔离；新增跨机纳管指南 `hao/references/remote.md`。

## 2026-12-05 · #23 实战教训沉淀进 workflow

- 把一周多 agent 协作的实战教训写成规则落进 `hao/references/workflow.md`：完成判据可靠性分级与原子写、零信任自然语言与机器预检回执、G2 硬性步骤、派发与监视分离、重试只对瞬时故障、流水线锁、角色分工归属 hao。

## 2026-12-05 · #21 场景决策、角色锚点与 compact 编队

- 新增组队前 3 问与场景→形态决策表；角色表增加“禁区”列，`ask` 简报注入一行 `[ROLE ...]` 锚点。
- 编队数据新增 3 pane 的 `compact`（协调者兼技术负责人），由 `hao formation` 自动加载。

## 2026-12-05 · #20 跨机 say 与根文档同步

- `hao say` 支持 `--machine`：统一预检、未知 machine exit 7、不可达 exit 8；带 `--machine` 省略 target 返回 exit 2 防误发。
- 同步根 README/INSTALL 与 hao 文档，新增 `hao/CHANGELOG.md`；修复 `test_phase_r13r14` 的测试超时。

## 2026-12-05 · #19 编队键禁连字符

- 编队名与位置名要求 `^[a-z]{4,20}$`；数据表里写带连字符的键时启动即报错，不再静默忽略。

## 2026-12-02 · #18 读取闸门、角色名与残留进程

- 等待时对端 working 或界面变化中不读屏，消除来回滚动；`Breaking:` 12 个角色名去掉连字符（如 `prodmanager`、`techlead`）。
- `hao status` 显示 pane 残留进程与等待方；`stop --waits` / `--orphans` 可结束遗留等待与 shell 命令。

## 2026-12-01 · #17 编队协作与门禁

- 新增 `hao formation`、默认编队与 G0–G4 门禁流程。
- 一个 pane 同时只有一个在途任务；新派发取代旧任务并显式提示被顶替的等待方。

## 2026-11-28 · #16 英文默认文档

- README 与 INSTALL 改为英文默认；中文版保留为对应的 `.zh.md` 文件。

## 2026-11-28 · #15 双语 README

- 新增英文版 `README.en.md` 与 `INSTALL.en.md`，与中文版对齐。

## 2026-11-27 · #14 hao/README 命令面

- 重写 `hao/README.md`，补齐命令面与使用说明。

## 2026-11-27 · #13 哨兵连字符容忍

- 哨兵匹配容忍 token 两段之间插入一个连字符（仅当两侧各 8 位且拼接后与已知令牌一致）。

## 2026-11-27 · #12 等待内核拆分

- 等待内核拆分为 `hao/scripts/waiting.py`，加载时合并进 `hao` 命名空间。

## 2026-11-27 · #11 读屏降频与滚动收敛

- `hao wait` 的 fast path 按 agent 状态分流读取频率，降低对端活跃输出时的翻屏。

## 2026-11-26 · #10 更名为 hao

- `herdr-agent-ops` 更名为 `hao`，引入 28 个带档位的角色目录与按档位派活。
