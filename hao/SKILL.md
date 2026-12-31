---
name: hao
description: "Tiered multi-agent collaboration on herdr. Use when agents already exist in panes and the user asks to name agents, assign or change roles (strategist, architect, projectmanager, reviewer, developer, ...), delegate tasks between agents of different capability tiers, wait for another agent to finish, or run a plan/decompose/implement/review workflow with gates (plan gate, delivery gate). Do not use to plan a new agent team from scratch, choose a CLI or model per role, or select single-agent vs subagent vs team: use hao-team for that. herdr is only the transport. Requires HERDR_ENV=1."
license: MIT
compatibility: "Requires herdr >= 0.9.5 with HERDR_ENV=1, python3 >= 3.9, POSIX (macOS/Linux)."
---

# hao

Use `hao` to manage naming, persistence, and task collaboration for herdr agents; roles and tiers decide how work is dispatched. When a task crosses a sensitive-information boundary, use the `#trusted` marker and fused egress in `references/boundary.md`.

## Prerequisites

- herdr >= 0.9.5, running inside a pane with `HERDR_ENV=1`
- python3 >= 3.9 (standard library only)
- POSIX (macOS/Linux; the ledger relies on `fcntl`)

## Locating the script

Resolve the script relative to **the directory containing this SKILL.md**; do not assume cwd. Claude Code can use `${CLAUDE_SKILL_DIR}`; other harnesses use their skill root:

```bash
SKILL_ROOT="${CLAUDE_SKILL_DIR:-<directory containing this SKILL.md>}"
python3 "$SKILL_ROOT/scripts/hao" restore --dry-run
```

Never rely on a variable left by a previous shell command; set it again inside each shell that needs it.

## Available scripts

- `scripts/hao`: the only CLI entry; `python3 scripts/hao <command>`. **Always invoke through the interpreter; never run it directly** (do not rely on the executable bit).
- `references/roles.md`: role catalog; `references/workflow.md`: team collaboration process, gates, handoff formats, and coordinator startup brief.
- `references/boundary.md`: authoritative information-boundary rules (`#trusted` labels, routing, exit 11, fused egress, integrity frames, honest limits); `references/protocol.md`: CLI/JSON contracts; `references/remote.md`: cross-machine protected path.

`hao` always stays inside the skill; do not copy, link, or install it elsewhere. Run the entry first (read-only preview):

```bash
python3 scripts/hao restore --dry-run
```

## Role catalog

The role is written in the `<role>` segment of the pane label: `hao-<name>-<role>`. A role describes "what it does"; the tier decides "how work is dispatched": `top` gets the compact brief, default output at most 15 lines; `mid` and `low` share the same full brief, `mid` defaults to at most 40 lines, `low` is unlimited.

- **Decision - top**: `strategist`, `prodmanager`, `planner`, `architect`, `arbiter`, `domainarchitect`
- **Coordination - mid**: `projectmanager`, `orchestrator`, `techlead`, `synthesizer`, `execassistant`, `supplyplanner`, `campaignplanner`, `incidentcommander`
- **Design Review - mid**: `designer`, `uxdesigner`, `reviewer`, `evaluator`, `analyst`, `auditor`, `businessanalyst`, `financeanalyst`, `contractreviewer`, `procurementanalyst`, `coursedesigner`, `uxresearcher`, `pricinganalyst`, `factchecker`, `apidesigner`, `reconanalyst`, `aievalengineer`
- **Implementation - low**: `developer`, `frontenddeveloper`, `backenddeveloper`, `debugger`, `refactorer`, `testengineer`, `accessibilitytester`, `mobiledeveloper`, `desktopdeveloper`, `jvmengineer`, `middlewareengineer`, `databaseengineer`, `migrationengineer`, `performanceengineer`, `automationtester`, `identityengineer`, `agentengineer`, `paymentengineer`, `retrievalengineer`, `fullstackdeveloper`, `mlengineer`, `securityengineer`
- **Support - low**: `explorer`, `researcher`, `docwriter`, `devopsengineer`, `dataengineer`, `promptengineer`, `memorycurator`, `minuteswriter`, `accountant`, `recruiter`, `presalesconsultant`, `supportspecialist`, `copywriter`, `videoeditor`, `translator`, `marketresearcher`, `slidedesigner`, `releaseengineer`, `platformengineer`, `reliabilityengineer`, `telemetryengineer`, `dataqualityengineer`, `datascientist`

The full duty, forbid, and deliverable table (76 roles) is in `references/roles.md`. To add a role, add one row to the matching table and sync the test/doc counts: role name 7-20 lowercase letters, no hyphen, tier `top`/`mid`/`low`, duty, forbid (<=80 chars), and a concrete deliverable. Roles describe responsibility and output only: assigning or recommending a role never grants `#trusted` or any trust authority.

## Team collaboration process

- **Lightweight**: one task that can finish within tens of minutes; the caller dispatches directly to one `low`-tier role, with no gates.
- **Standard team**: a goal to split into multiple tasks; coordinator, architect, tech lead, worker; goes through G0-G4.
- **Standard team + special gates**: when the change touches a specialized area such as security, interaction, or performance, add a special gate before G3.

Before forming a team, choose the shape with the 3 questions at the top of `references/workflow.md`: for a small job dispatch `low` directly; for 3 panes use `compact` (coordinator also tech lead). For 4 panes use `standard`; with more than 12 cards or >=3 parallel streams, split the tech lead; when security, interaction, or performance is involved, stack the matching special gate.

Default formation's four positions:

| Position | Role | Tier | Duty |
|---|---|---|---|
| Coordinator | `orchestrator` | mid | Human interface, dispatch and handoff, hand off without retelling |
| Architect | `architect` | top | Write design and acceptance criteria, design gate, final review |
| Tech lead | `techlead` | mid | Decompose, dispatch to workers, delivery gate |
| Worker | `developer` | low | Take task cards only |

Five gates: G0 human confirms requirements, G1 architect reviews decomposition, G2 tech lead reviews delivery, G3 architect final review, G4 human acceptance; special gates go between G2 and G3. Small tasks do not form a team; dispatch directly to one role. Full process, handoff formats, and coordinator startup brief are in `references/workflow.md`.

## Workflow

The following `python3 scripts/hao` commands are all relative to the SKILL.md directory.

1. **Naming**: `python3 scripts/hao name <target> <name> [--role R]` (omit `--role` to keep the existing role; `--role ""` clears it), or `python3 scripts/hao suggest "<task>" [--custom NAME]`; attach a formation at once with `python3 scripts/hao formation standard coordinator=<pane> architect=<pane> techlead=<pane> worker=<pane> --names a,b,c,d` (`--dry-run` previews). `suggest` also returns recommended `roles` (with `deliverable`) alongside names in JSON, extracts negative clauses with one finite scanner (including conjunction forms such as `也不要做...`, `但也禁止...`, and parallel first prohibitions whose objects keep descriptive words such as `不可用` intact) into `constraints` instead of scoring forbidden actions, adds read-only `reuse_candidates` and `review_recommendation`, and `--task-card` emits a validated task card (pipe it to `ask --task`); `--role` prefers a catalog role and `--require-trusted` filters reuse to trusted members, while `--count`/`--offset` page through available names (`--offset` fetches a fresh batch without repeating page 1); `hao formation --json` returns both `formations` and the live `roles` catalog.
2. **Persistence/recovery**: `python3 scripts/hao restore [--workspace W|--all]` (defaults to the current workspace).
3. **Dispatch and waiting**: `python3 scripts/hao ask <target> "<task>" [--wait] [--mode sentinel|lifecycle|file] [--wake TARGET] [--timeout S] [--text-only] [--max-lines N] [--machine M]`; `--max-lines` overrides the tier default (`0` unlimited, negative exit 2); when `--mode` is omitted, a narrow pane (<40 columns) automatically uses file. `python3 scripts/hao wait <target> --token <t> [--timeout S]` enforces one shared wait budget across status/fetch/verify probes and bounded Herdr calls (each wait uses a fresh explicit WaitState/CommandOutcome/WaitContext; committed results belong to the command outcome, each pull Herdr call has a bounded scope, and nested wait diagnostics stay isolated; B3 direct-callback refactor is still pending); `status --tasks [--json]` lists the coordinator's active tasks read-only with five states and a fixed 15-key whitelist; `python3 scripts/hao done --summary "<result payload>"` (omit token to use the newest running task on the caller pane); `python3 scripts/hao cancel <t>` / `python3 scripts/hao abort <t> [--interrupt]` / `python3 scripts/hao stop <target> [--dry-run]`. **cancel only cancels waiting, it does not stop the peer**; `stop` stops only the current turn and does not read or write the ledger; when the target is working, cancel suggests `abort --interrupt`.
4. **Other**: `python3 scripts/hao list [--status|--all-machines [--project NAME]] [--tab TAB] [--tabs] [--show-trust]` / `status [target] [--machine M] [--show-trust]` / `say [--machine M]` / `result` / `doctor [--machine M] [--boundary]` / `clean [--all] [--ttl S] [--dry-run]`; cross-machine management in `references/remote.md`.

For an assignment, turn the user's goal into one [task card](references/task-cards.md) per executor. Use `ask --task` with JSON on stdin. Show the objective, deliverables, acceptance criteria, and every constraint. Include only materials needed for this task.

The executor delivers with `done`. The originating coordinator claims with `wait`, checks the evidence, then records `review hold`, `review accept`, or `review rework`. Only rework needs a new reply. Acceptance grants no permission to publish or merge.

## Information boundary

- A pane is trusted only when its live label carries the third segment `-#trusted` (for example `'hao-raven-analyst-#trusted'`), its role is valid, and its presence is online. Always single-quote complete labels in shell commands. Without the marker a pane is untrusted.
- The first grant and every revocation are done by a human in an unlabeled interactive terminal with `hao name <pane> <name> --role <role> --trusted` / `--untrusted`; a remote grant needs pane width >= 80 columns. After the first grant, an active trusted agent that passes the local process binding and PPID-chain checks in `references/boundary.md` and whose own binding is a native session anchor may delegate `--trusted` to another online local pane that reports a live native `agent_session` reference; a terminal-only caller or session-less target exits 11 `E_TRUST_AUTHORITY` before any write with a fixed hint to grant from an interactive human terminal (a human may still grant a session-less terminal-anchored seat), and missing, ambiguous, tree-outside, or remote-target evidence fails closed to human confirmation. Agents never self-grant `--trusted`, ordinary untrusted agents never grant, and no agent renames a pane directly to add `-#trusted`; `restore` strips the marker first and never restores trust.
- In enhanced security mode, a boundary session's trusted coordinator does not send plain `ask`/`say` to a low-side pane. Deliver conclusions or fixed cards with `hao release <ticket> [choice]` and engineering or explanation cards with `hao ask <target> --classification ordinary --card <task|explain> -f key=value ...`; both use `$HAO_EGRESS_CONFIG`, the shared final payload scan, exit 11 fixed redacted errors, and session quota that never resets.
- High-side sensitive dispatch accepts only an approved `--intent` and non-secret `--ref`; root secrets never enter any channel. Session audit records exactly six contentless fields; an audit write failure blocks sending. Remote paths need width >= 80 and a verified integrity frame.
- Self-check with `hao doctor [--machine <profile>] --boundary --json`; input `#trusted` labels are audited with `hao list --all-machines --status --show-trust --json`. Remote profile isolation is `stub-verified only`; `herdr` has no pane ACL, so apply the checklist in `references/remote.md` before real sensitive data.
- **Input guard**: before dispatch and immediately before `agent prompt`, `hao ask` checks a bounded read-only visible ANSI snapshot and rejects drafts (6 `input_not_empty`), approval/blocked screens (5 `approval_pending`), or unreadable/unknown screens (8 `input_unverified`) with zero prompt and no draft text in output; empty inputs, verified idle/done `pi` boxes whose candidate-empty single-line interior is framed by two equal-width pure-`─` edges (box located within the last 16 physical lines including blank lines; at most 8 physical tail lines) and whose bounded passive status tail has compact structural evidence (0–4 non-empty rows, row ≤256 chars, cell ≤96, 1–8 tokens/cell, 2–12 cells, per-cell and middle-dot subgroup interaction/prompt/option veto with anchored cell-start checks, no adjacent pure words and at most two pure words per subgroup, single-column rows only as hierarchy string, hierarchy plus ASCII bracket tag, or 1–8 compact key-value pairs with no fallback, the first non-empty tail row may be the single ASCII `~` home marker, a vertical row of 3–12 cells may relax one candidate cell once (with at least two compact-evidence sibling cells) to exactly three H-surrounded subgroups whose first passes strict segment rules with compact evidence, last is one strict-legal token, and middle is 2–3 Title-Case pure words (2–16 letters, Lu/Lt+Ll, single H, ≤40 chars, closed interaction words rejected, no row evidence), bounded identity-style `pi` rule; approval scanned across the full visible screen with the top border as history barrier, bounded adjacent 2–4-line windows that never cross blanks/barriers/borders and soft-wrap only ASCII-letter seams when the complete cross-seam word belongs to an existing English approval phrase covered by the matching pattern, and a tight adjacent active overlay suffix above the top border), and known client placeholders (including `agy` grey `Auto mode: edits...`) pass; verified blocked `pi` returns approval before ANSI parsing; verified `pi` status outside idle/done keeps reject-only classification, malformed/conflicting/unknown Pi frames or unstructured prose tails return 8 `input_unverified`, and known Pi never falls back to generic prompt acceptance; for ordinary Pi `ask` (local and cross-machine), a preflight transaction resolves the selector through the verified enabled machine inventory to its canonical ID (missing/ambiguous/unknown inventory exits 8 with zero delivery), takes a hidden machine-scoped per-pane placeholder (local name unchanged, remote `.pi-remote-<K>.lock` keyed by canonical machine ID and pane; O_EXCL 0600 plus one nonblocking flock, reusing only an empty euid-owned 0600 single-link regular marker and preserving foreign/nonempty markers) plus nonblocking standard record locks before the final read, re-verifies the same-machine old-running snapshot and destination/old-result fingerprint/ownership (isolated remote result `remote@<K>@<sid>.md`; shared/done/alias conflicts exit 6 before publish while preserving the final guard 6/5/8), stages new and cancellation copies with same-directory backups, publishes atomically only after the final `_send_agent_prompt` check allows (new record via no-overwrite link, old cancellation copies and old result via atomic moves), rolls back completed steps in reverse on failure, exits 6 `target busy` for lock/occupancy/stale-state conflicts and 8 for strict write failures with zero delivery, cleans staged files/locks/placeholder on refusal or preparation interrupt (guarding each action and re-raising KeyboardInterrupt/SystemExit) without touching prior tasks/results, releases record locks before the prompt and the flock-held placeholder last (inode-checked unlink then close, so process exit/kill frees the lock for safe reuse), keeps `superseded_by` on success, and allows non-strict degradation only for a pure new-record staging failure with no old record/result; verified kind/status metadata is reused through both checks; untested real Pi footer configurations are `stub-verified only`. Known Claude idle/done equal-width single-line boxes accept bounded 1–160-char all-dim `❯`+NBSP ghost text as placeholder (bright/mixed drafts rejected; grey-only/malformed/over-length unknown); known Codex idle/done unique three-line shaded boxes accept blank or exact dim/grey `Ask Codex to do anything` placeholder with strict at-most-four-line footer whitelist (bright/wrapped drafts rejected, missing/duplicate/unknown boxes unknown); other kinds and non-ready statuses do not use these paths.
- **Communication modes**: in default mode (no `HAO_EGRESS_CONFIG` key and no persisted `.boundary-egress` activation), active session-bound `#trusted` members of any valid role (`trusted_coordinator` or `trusted_handler`) can `ask`/`say` each other freely with `--wait` and root-secret scanning; a high-trust seat can `ask` a low-trust seat a checked ordinary task and collect its single reply; low-trust→high-trust initiated `ask`/`say` are refused, and high-trust→low-trust `say` is refused; `doctor --boundary` does not report `blocked` solely for a missing approval config. In enhanced security mode (setting `HAO_EGRESS_CONFIG` or once `.boundary-egress` activation exists in the domain trust store D, `HAO_TRUST_DIR`/`HAO_TRUST_DOMAIN`), the approval contract, `--intent`/`--ref`, `release`, `ask --card`, quotas, and audit rules apply; missing or invalid live config refuses restricted operations (never silently falls back to default), `clean --all` does not clear the activation, and ending enhanced mode requires starting a separate clean state directory. Controlled dispatch passes frozen `DispatchRequest`/`CardContext` plus a `ResolvedDispatch` constructed only after target resolution and boundary allow (no 25-parameter forwarding shells; validation, route decision, and sending are separated; C3 execution-internal split is pending). Role names never grant trust by themselves; route details are in `references/boundary.md`. Ordinary low↔low member `say`/`ask` wrap a visible `message`/`question` card (`card_id: msg-<12hex>` / `card-<shortid>`), and successful `wait`/`ask --wait` on card-linked ordinary or enhanced `card`/`release` tasks add `type: "result"`, `card_id: "res-<shortid>"`, `reply_to`, and `created_at`; enhanced `ask --card`/`release` also return `type: "task"`, `task_id`, `card_id`, and `created_at` without changing wire/approval/audit payloads.

- **Domain trust store and diagnostics (issue #48)**: binding tables, `.trust-revoked` tombstones, `.domain` manifests, `.boundary-egress`/audit/L1 `.boundary.lock`, `.enhanced-required`, `receipt-pairings.json`, and `receipts/` live in D (default `${XDG_STATE_HOME:-$HOME/.local/state}/hao/trust-domains/<domain>`; `HAO_TRUST_DIR` overrides the root, `HAO_TRUST_DOMAIN` defaults to `local`); task records stay in `HAO_STATE_DIR`. An already-`#trusted` labeled pane unbound in D is repaired only by a human confirmation gate, never auto-imported from legacy task-dir files. `status --show-trust --json` adds `caller_binding` and (same visibility gate as target binding; restricted viewers omit target internals) `communication` plus informational `legacy_review`; `doctor --boundary --json` adds sibling `trust_domain` and `remote_receipt` without changing its seven checks. Paired default-mode high↔high cross-machine `ask`/`done`/`wait` uses on-demand stdio receipts configured in D (`stub-verified only`; unpaired/failed channels fail closed with `E_CHANNEL_DENIED` exit 11); low→high remote and cross-tier protected routes stay refused, `--text-only` is unchanged, and remote unreachable/unknown states remain unverified.

## Long tasks: put the wait in the background after dispatch

```bash
# returns shortid and a directly executable next command immediately after dispatch
python3 scripts/hao ask <target> "<task>" --mode file --timeout 600 --json
python3 scripts/hao wait <target> --token <shortid> --mode file --timeout 600 --json
```

Foreground commands inside agents are subject to tool timeouts (Claude Code default 120 seconds), so `ask --wait` in the foreground gets cut off; run `wait` in the background (in Claude Code use the Bash tool `run_in_background`) and continue after it returns.

`--wake "$HERDR_PANE_ID"` is another way: after the peer calls `hao done`, the caller receives a **task completion notification** (fixed template, not a user instruction, and does not contain the result body); retrieve `{status, summary}` with the command in the notification, with no need to confirm with the user:

```text
[HAO_WAKE] <shortid> done - run: HAO_STATE_DIR="<caller ledger dir>" <python> <skill-dir>/scripts/hao wait <target> --token <shortid>
```

The notification carries a directly executable full command (`<python> <skill-dir>/scripts/hao` is the full hao invocation resolved by the caller at ask time). It depends on the peer calling `hao done`, and is only for when the peer is a model that will call it. Use `python3 scripts/hao status <target>` at any time to check the task; when the peer has finished but the task is still running, that task carries `suspected_missing_done`.

Full commands, error codes, and wait protocol in `references/protocol.md`. Information boundary in `references/boundary.md`. Cross-machine management in `references/remote.md`. restore algorithm in `references/restore.md`. Word list in `references/names.md`. G3 evidence review in `references/evidence-review.md`. Long-task decision ledger in `references/decision-log.md`. G4 report and recovery handoff in `references/handoff-brief.md`. Architect design principles in `references/architect-principles.md`.

## Conventions

- Inside a team, ordinary tasks (no `#trusted` boundary) always use `--mode file`: result file, ledger `done`, or screen sentinel - any one completes the task (`via` in the return names the source); it does not depend on the peer calling `hao done` and is unaffected by pane width; only a settled peer idle is tail-scanned. Boundary egress (`release` and `ask --card`) uses its own text-only sentinel delivery and must not switch to file mode.
- Put waits inside agents in the background; `--wake` is only a supplement for when the peer calls `hao done`.
- The coordinator hands off without retelling; the architect does not wait.
- `done` may omit the token: use the newest running task on `HERDR_PANE_ID`; one in-flight task per pane at a time is the convention.
- A narrow pane (<40 columns) without `--mode` automatically uses file; a running task in `status` carries `suspected_missing_done`, hinting that the peer has finished but may have missed the completion signal.
- Do not run `hao ask --wait` in the foreground inside an agent: put waits in the background with `--timeout`; use `hao cancel` when no longer needed.
- Add `timeout` to long commands; clean up background commands before the task ends.
- Task cards must state the absolute paths of the working directory and branch, so the peer does not land in the default main checkout.
- Tasks dispatched to top-tier roles should be small and clear; orchestration is done by the caller or an intermediate role.
- Bottom-tier roles may finish work without sending a completion signal; then `ask --wait` returns only at `--timeout` (exit 4, `agent_status=done`); give them a short timeout, see `references/workflow.md`.
- Names match `^[a-z]{4,6}$` (unique per machine), and labels look like `hao-<name>-<role>`; a non-role segment in an old label is preserved as-is (tier is null).
- Zero registry: names and roles persist only via `hao-` labels; task coordination uses a zero-residue temporary ledger (created in the system temp directory only while a task exists, deleted as soon as `wait`/`result` consumes it; `HAO_STATE_DIR` can override; the user home or XDG state directory is not used).
- Completion confirmation must have task-level evidence: sentinel `HAO_DONE <token>` or ledger `status=done`, and may degrade. The prompt requires the final message to end with the sentinel first, then call done only when it can execute directly; approval-gated peers use the text channel, with results in `wait.tail` (may include UI thinking; `last_line` is the last non-UI line; when the screen is covered by an approval box, tail may be null + tail_note); wake depends on done and is best effort.
- Known approval-gated peers or peers that cannot access hao use `ask --text-only`: the prompt contains no hao done command and sends only reply + sentinel; default-mode results are uncertain, and blocked with no sentinel gives a hint to switch to --text-only.
- The cancel tombstone is deleted by the waiter that observes rc10; abort --interrupt only marks it, and tidy collects it when there is no fresh heartbeat and the mark is older than 60s.
- `stop` (stops only the current turn, independent of task records) differs from `abort --interrupt` (invalidates the task and stops the peer); after sending, take settled status for up to 3s; both need authorization when blocked. A narrow pane without `--mode` automatically uses file; only explicit sentinel/lifecycle gets the old narrow-pane warning.
- For running records past TTL, clean/doctor check the target first: delete if the target pane/agent does not exist, keep if still working/blocked/unknown or the state is unreadable.
- Output contract: results go to stdout (JSON or a single text line); failure reasons go to one stderr line; look at the exit code first, then stderr.
- Any command accepts `--json` for structured output (ask/wait success and failure are always JSON; the flag is a no-op; done's JSON goes to stderr); see protocol.md for `ask --strict-ledger` and `result --allow-any-path`.
- The hao invocation embedded in prompts/wake carries `HAO_STATE_DIR="<caller ledger dir>"`, so even if the peer environment differs it writes to the same ledger.
- When `agent_status=unknown`, add `--accept-unknown`; a shell pane with no agent uses `--no-agent` or `--mode file`.
- Do not touch `herdr server stop` and do not close panes proactively; mutating commands are not retried blindly; cross-machine commands validate the machine profile first (unknown machine exit7). wait warns only once after 15s with no response. Cross-machine management uses `list --all-machines --status` / `status --machine` / `say --machine`; paired default-mode high-trust cross-machine `ask`/`done`/`wait` uses local stdio receipts (stub-verified only; unpaired exit 11 `E_CHANNEL_DENIED`), other cross-machine `ask`/`wait` remain limited to `--text-only`, and remote processes are not reported across machines.
