# Cross-machine management

hao treats **same-named workspaces as one project group**: local `myproject` and `myproject` on remote machines are one project; members are all panes under that workspace on every machine. Pane ids are unique only within one machine, so cross-machine records are isolated by `(machine, pane_id)` and aggregated by workspace name.

## Prerequisites

- A remote herdr server is already running and is version-compatible with the local one (both support machine API forwarding).
- A human completes `herdr machine add` and SSH authentication; agents never run `machine add` / `reconnect` on the user's behalf.
- Confirm the profile's `enabled` is true with `herdr machine list --json`; self-check with `hao doctor --machine <m>`.
- `hao` does not need to be installed remotely: management and messaging use `herdr --machine`; paired default-mode high-trust cross-machine `ask`/`done`/`wait` is available only when an administrator configures local `receipt-pairings.json` commands on each side in D (human SSH authentication remains the human's job; no auto `machine add`/`reconnect`). All real cross-machine links are `stub-verified only`.

## Create a same-named environment remotely

```bash
# 1. Create a same-named workspace (label is the project name); record the returned root pane
herdr --machine <m> workspace create --label myproject

# 2. Split the panes you need from the root pane, then start agents
herdr --machine <m> pane split <root> --direction right
herdr --machine <m> agent start <name> --kind claude --pane <pane>

# 3. Attach formation/roles with hao (position names match the local setup)
hao formation compact coordinator=<p1> architect=<p2> worker=<p3> \
  --names heron,falcon,osprey --machine <m>
```

Repeat on each remote machine; the workspace label must be the same for `list --all-machines` to count them in the same project.

## Management and status

```bash
hao list --all-machines --status          # members and online/offline/unadopted across all project machines
hao list --all-machines --project myproject --status --json
hao status <pane> --machine <m>           # one remote pane; --machine requires a target
hao say <pane> "..." --machine <m>        # send one plain prompt
```

`list --all-machines` defaults the project to the local current workspace name; when no local workspace has that name, pass `--project NAME`. Each machine short-circuits at workspace -> pane -> agent; a single unreachable machine goes only into `unreachable` and does not affect other machines.

## Cross-machine duplicate check and remote removal

- **Duplicate check**: before building a team, expanding, dispatching, accepting, or dissolving one, run `hao list --all-machines --project <project> --status --json`. Reuse a remote member with the same role and `presence == "online"`; do not create a new one; if `unreachable` is non-empty, global state is unknown: stop and report to the human.
- **Removing one remote member**: `hao status <pane> --machine <m>` -> `hao stop <pane> --waits --machine <m>` -> have the human exit gracefully (or force close after human confirmation) -> `hao clear <pane> --machine <m>` -> `herdr --machine <m> pane close <pane>` -> verify with `hao list --all-machines --project <project> --status --json`. Doing only `stop` + `clear` unregisters logically; the process still lingers.
- `status --machine` does not report the remote process tree, and `stop --machine` does not kill remote local child processes; before closing a pane, ask the human to confirm there is no unsaved remote work. Remote duplicate checks and removal are stub-verified only when this machine has no real profile; the first real-machine run needs a human watching.

## Limitations

- The ordinary cross-machine `ask`/`wait` completion channel does not exist: the remote cannot run the caller's hao or ledger. Ordinary cross-machine collaboration sends tasks with `--text-only` only; results use the text channel. The protected `#trusted` path described below uses local `hao` with `--machine` and validated `recent-unwrapped` reads instead.
- `status --machine` does not scan the remote process tree; `processes` / `waiters` are empty; `stop --machine` likewise does not end remote local processes.
- These paths are stub-verified only when the local machine has no real remote profile; the first real-machine run needs a human watching.

## Protected `#trusted` path across machines

Full rules are in `boundary.md`. The local coordinator runs `hao`, while a remote trusted seat is identified by its live pane label (for example `'hao-raven-analyst-#trusted'`) and `presence == "online"`:

- **Width hard gate**: before dispatching to or reading a remote `#trusted` pane, run the 80-column check. A pane narrower than 80 columns or of unknown width rejects with exit 11 (`E_CHANNEL_DENIED`); there is no automatic narrow-pane `file` fallback.
- **Protected read**: metadata comes from `herdr --machine <profile> pane get <pane>` JSON (`pane_id` equals the target; non-empty `workspace_id` equals the task record). Body text comes from `pane read <pane> --source recent-unwrapped`, which returns plain text to non-TTY callers in `herdr` v0.9.5: start with 200 lines, and only when the returned line count reaches the limit and extraction fails with a recoverable truncation/frame rule, re-check width and target binding and allow one bounded expansion to 400 lines. Empty text, a stdout `{"error": ...}` object, malformed `pane get` JSON, wrong coordinates, or a failed frame check is refused; raw stdout fallback (`tail` fallback) is forbidden.
- **Sender integrity frame**: the remote trusted seat emits one plaintext frame after the task echo boundary `[TASK <sid12>]` ... `--- TASK END ---`: `<<<HAO-B <sid12> <lines> <bytes> <crc32hex8>>>`, the LF-normalized UTF-8 body (1-16384 bytes), `<<<HAO-E <sid12>>>`, then the complete sentinel `HAO_DONE hao-<16hex>`. The high-side prompt permits only a one-shot local read-only Python stdin helper that reads the body from stdin and prints the `<lines> <bytes> <crc32hex8>` triple (`hao` does not put the body in its own command arguments or temporary files; the helper prints no frame markers; what the enclosing shell or tool records or stores, including the heredoc wrapper, is outside this guarantee), forbids `hao done` and every `herdr` command, and requires the single frame plus sentinel in the final reply. Local `hao` normalizes every frame line in fixed order: strip trailing horizontal whitespace, remove at most one trailing TUI box border (`│┃║▕▎▏`), strip trailing horizontal whitespace again, then require and remove the header-derived left gutter (leading horizontal whitespace, or a single left box-border prefix) shared by every frame line; body lines keep indentation after the gutter, are joined with LF, and are checked against lines, UTF-8 bytes, and CRC32. Protocol lines must fullmatch strictly, and exactly one complete frame and matching token are required. Only the verified plaintext returns to the coordinator; frame metadata stays in memory and is never written to audit.
- **Refusals**: missing or multiple frames, altered or dropped lines, wrong `sid12` or token, approval overlay, width drop during the task, or a Tier-1 secret hit reject with exit 11 (`E_REMOTE_FRAME` / `E_OUTPUT_LEAK` / `E_TRUST_BINDING`) with zero body echo and no automatic redispatch. Connection or machine failures keep exit 7/8. Before claiming and before delivery, the reader re-checks the recorded dispatcher pane, active coordinator status, expiry, adopted named online target, and refuses `blocked`/`unknown` targets. CRC32 detects accidental corruption only; it does not authenticate the author.
- **High-side inputs**: `--classification sensitive --intent <id> --ref <scheme://approved-domain/item>` only; allowed intents and ref domains come from `high_side_inputs` in `$HAO_EGRESS_CONFIG`. Free task text and credentials are refused before any transport.
- **Session-bound remote trust and single issuer**: the local state root is the sole issuer. The human grants and revokes a remote seat from this machine with `hao name ... --trusted/--untrusted --machine <profile>` (recording the human grant under `machine:<canonical profile id>|<pane>` in this machine's domain store D `.trust-bindings`, sealed to the immutable `.domain` manifest `domain_id`; task directories hold only task records; delegated grants to remote seats are refused). Local `sensitive` dispatch verifies the local initiator and the remote target; protected reads/waits verify the caller and the live target; protected `done` verifies the completing seat (side, machine, and generation) on the machine where it runs, and protected management verifies the caller without live-verifying the remote target, so neither claims the other remote end was verified (canonical ID used for every backend read/write, so alias drift cannot split key and marker operations across machines; the selector resolves once and dispatch accepts only that exact canonical ID). `release` and `ask --card` verify the active caller binding and the live low-side recipient identity; the low-side recipient is untrusted and needs no trust record on this machine. Trust-read failures use the fixed `herdr trust read failed` text while preserving structured exit codes; a terminal-anchored remote target whose invalidation cannot be confirmed returns `cleanup` as a target failure with exit 11 `E_TRUST_BINDING` and the fixed manual-cleanup hint (an initiator-side cleanup on the other machine returns `E_TRUST_AUTHORITY`), pending state is persisted per generation when writable and cleared by manual revoke cleanup, and a completely unwritable local table cannot promise permanent invalidation. Remote `--untrusted` and `restore --machine <m>` use the same canonical key; alias drift or same-number panes on two machines stay isolated per canonical machine. Topology 1 (primary): the human grants and the local coordinator dispatches to a remote high-side seat; no remote file sync is needed because all verification runs locally from this machine's record, and the remote low-side seat does not need a trust record. Topology 2: a remote seat running `hao` itself as initiator needs a human grant on that remote machine's own state root; records are not synchronized across machines, and a machine without the binding fails closed (`E_TRUST_AUTHORITY` unbound/invalid). Ordinary unmarked remote `restore` (including `--dry-run`) does no strict machine-list resolution and adds no `machine list --json`; marked execution resolves once before the first write.
- **Remote trust lifecycle**: `hao name <pane> <name> --role <role> --trusted --machine <profile>` and `--untrusted` run from the human terminal; a remote grant requires known width >= 80 columns. Remote human grants verify terminal and session metadata only because the remote target process generation cannot be observed locally. This version does not provide cross-machine automatic grants: automatic delegated `--trusted` grants to a remote `--machine` target fail closed with `E_TRUST_AUTHORITY` and zero marker writes because this machine cannot verify the remote target's PID start-time evidence; the interactive human path is the remote grant path. `restore` strips the marker from online and unadopted trusted panes in range before restoring plain names; revocation does not cascade to grants already committed downstream, and all remote trust paths remain `stub-verified only` without a real profile.

## Boundary self-check (`hao doctor --boundary`)

Run from the human or coordinator terminal:

```bash
hao doctor --machine <profile> --boundary --json
```

It is a read-only self-check: it does not read a running pane body, dispatch tasks, create sessions, modify SSH settings, install components, or clean the ledger in boundary mode. It keeps the existing `ok` and exit semantics and adds:

```json
{
  "ok": true,
  "checks": [{"name": "machine", "ok": true}, {"name": "ledger", "ok": true}],
  "boundary": {
    "state": "valid",
    "scope": "hao_only_remote_disk_isolated_not_pane_acl",
    "trusted_pane_count": 1,
    "checks": [
      {"name": "profile_reachable", "status": "pass"},
      {"name": "trusted_labels_and_presence", "status": "pass"},
      {"name": "trusted_pane_width_ge_80", "status": "pass"},
      {"name": "read_source_recent_unwrapped", "status": "pass"},
      {"name": "egress_config_valid", "status": "pass"},
      {"name": "session_audit_writable", "status": "pass"},
      {"name": "os_profile_isolation", "status": "unverified"}
    ]
  }
}
```

`boundary.state` is `inactive` (no trusted panes and no egress config), `valid`, or `blocked` (any check `fail`). Conditions that cannot be proven read-only, such as OS/profile isolation and CLI logging policy, stay `unverified`; the human must confirm them against the checklist below. A missing `$HAO_EGRESS_CONFIG` blocks only when trusted panes exist. `--boundary` without `--machine` checks the local machine.

## Before real sensitive data: acceptance checklist

Any unchecked item means synthetic drills only. The human verifies and signs off each item; `hao doctor --boundary` passing is necessary but not sufficient.

| # | Item | Release criterion (human-verified) |
|---|---|---|
| 1 | Who can read remote panes | The remote herdr session is reachable only by the high-side isolated account; low-trust principals on this or other machines cannot run `herdr --machine <profile> pane read`, `agent read`, or `pane rename`. |
| 2 | Low-side agents hold no remote profile | The OS user or sandbox running low-side CLI agents has no remote herdr profile, SSH private key, SSH agent socket, passwordless hop config, and its tool allowlist forbids the local high-side `herdr`. |
| 3 | Coordinator isolation | The coordinator runs under a separate OS identity or equivalent strong isolation, exclusively owns the high-side herdr socket, remote high-side profile, and session audit write access; `$HAO_EGRESS_CONFIG` is read-only for coordinator and low side (prevents post-approval edits or quota reset). |
| 4 | Logs, cache, telemetry | For every high-side seat and coordinator CLI, the human confirms vendor terms (no training, no unauthorized retention), local/remote history and cache permissions and cleanup, and disabled or audited telemetry; model names are not written into hao. |
| 5 | Screen minimization and root secrets | High side resolves non-secret references with controlled tools outside `hao`, never places root secrets in any channel, and prints only distilled plaintext conclusions rather than raw dumps. |
| 6 | Width and self-check | Every `#trusted` pane with a real trusted handler or coordinator is measured at >= 80 columns; `hao doctor --machine <profile> --boundary --json` reports `boundary.state == "valid"` with all technical checks `pass`. |

## Remote preparation (human-run)

Agents must never run SSH authentication, `herdr machine add`, `herdr machine reconnect`, or `herdr server stop`. The human performs:

1. In an interactive terminal, verify the host and complete SSH login/MFA plus `herdr machine add` / `reconnect`; confirm the profile shows `enabled: true` and a compatible version in `herdr machine list --json`.
2. Create a same-named workspace remotely and leave a pane of at least 80 columns for each high-side seat; start a human-accepted CLI there.
3. From an interactive terminal grant the marker, for example `hao name <remote-pane> raven --role analyst --trusted --machine <profile>` (full label becomes `'hao-raven-analyst-#trusted'`; keep shell quotes) and revoke with `--untrusted`. A local trusted agent cannot delegate `--trusted` to this remote target automatically: target process start-time evidence is unavailable locally, so the command returns `E_TRUST_AUTHORITY` with zero marker writes and the human must confirm in the terminal.
4. Run `hao doctor --machine <profile> --boundary --json`, confirm all technical checks pass, and run one synthetic drill before deciding on real data against the checklist above.

## Sanitized issue diagnostics template

Never include raw pane dumps, business data, `deny_terms` values, credentials, secret references, prompts, replies, payload lengths, hashes, full logs, hostnames, IPs, profile names, absolute paths, task IDs, accounts, or model names.

```markdown
## Environment (Sanitized Only)
- `hao` commit / revision:
- Local & remote `herdr --version`:
- Coarse OS (local / remote, e.g. macOS / Linux):
- Path & stage: local-to-remote / remote-to-local; stage (`authorize` / `dispatch` / `extract_frame` / `release` / `card` / `audit` / `doctor`)
- Reproducibility: always / intermittent

## Enumerated Diagnostics (No Raw Text)
- Exit code & `error_code`: (e.g. `11` / `E_REMOTE_FRAME`)
- `field` / `rule_id` (if card rejection):
- Profile reachable: `yes` / `no`
- Target `#trusted` marker & `presence`: `active` / `unadopted` / `invalid` / `offline`
- Target pane width bucket: `<40` / `40-79` / `>=80`
- Tail & frame status: `ok` / `null` / `truncated` / `approval_ui` / `missing_frame` / `multi_frame` / `secret_hit`
- Audit pre-write / post-write status: `ok` / `failed`

## Synthetic Repro Steps
1. ...
2. Expected vs actual behavior:

## Redaction Self-Check (MUST confirm before submitting)
- [ ] Zero real hostnames/IPs, profile names, absolute home paths, pane/task IDs, accounts, or model names
- [ ] Zero business data, `deny_terms` values, root secrets or secret references
- [ ] Zero raw `pane read` dumps, prompts, replies, payload lengths, hashes, or full logs
```

## Honest boundary: remote isolation is disk placement, not pane ACL

`herdr` v0.9.5 has no per-pane access control by caller pane, role, or label. With a shared remote profile, a low-trust agent can bypass `hao` and run `herdr --machine <profile> pane read` or `pane rename` directly. **Remote isolation separates where data is stored, not who can read a remote pane.** Mitigations: apply checklist items 1-4 before real data, keep each high-side seat on an isolated remote OS account/profile, and re-run `hao doctor --boundary` after any change. Same-user local processes can likewise forge `HERDR_PANE_ID`, fool `isatty()` with a pseudo-terminal, or edit same-UID temporary files; see `boundary.md` for the full honest-limits list.

## Paired cross-machine high-trust ask/done/wait (issue #48)

- **Local-only pairing config**: `<D>/receipt-pairings.json` (0600, regular non-symlink, D 0700) has exactly `{"version":1,"self_peer":"<label>","remotes":{"<canonical M>":{"peer":"<channel expected by R>","command":[...],"timeout_s":8}},"origins":{"<origin_peer>":{"peer":"<channel expected by O>","command":[...],"timeout_s":8}}}`. Command argv comes only from this local config (O→R `remotes[M]`, R→O `origins[origin_peer]`), never from RPC fields; strict request validation rejects unknown keys including injected `command`/`reply_command`; invalid/missing config or a missing `remotes[M]` refuses remote `ask` with exit 11 `E_CHANNEL_DENIED` before any task/RPC/prompt. Each RPC is a fresh subprocess over stdin/stdout pipes (one bounded <=64KiB JSON line, strict duplicate-key rejection, req_id nonce match, version/type checks, timeout 0.5-10s killing the process group and reaping). No daemons, no user-visible RPC frames.
- **Recipient registry**: R keeps `<D>/receipts/<sid>.json` (dir 0700, file 0600, uid euid) storing `ref` (32-hex secret), `origin_peer`, `card_id`, target pane/label/name, R-sampled target process anchor, session digest, terminal id, expiry, and status (`registered`/`submitting`/`submitted`); it never stores summary text. Exclusive atomic create rejects duplicate sids; strict read returns absent only on clean missing file/dir and fails closed on corrupt/symlink/bad-mode registry; CAS runs under a local flock released before network I/O; `close` removes the registry and lock files.
- **O→R prepare (outside locks)**: default mode only; verifies R's local `origins[origin_peer]`; refuses a sid colliding with R local T tasks/registry; samples R's live `#trusted` target label/name, native session digest, terminal id, and local target process anchor; returns only those anchors (no paths/tokens).
- **R local `done`**: hooked before normal task-dir handling; checks expiry, summary (nonblank, <=4000, secret scan, no `receipt_ref`/`HAO_DONE`), R mode `default`, `HERDR_PANE_ID == target_pane`, caller/target process generation and session/terminal/label/name against the registry; CAS `registered→submitting` before the RPC; submits through R's local `origins[origin_peer]`; on ok CAS `submitted` (silent non-JSON; minimal `--json` `{ok,status:"done",type:"result",card_id,reply_to}` with no token/ref); on failure CAS back to `registered` and returns a clean refusal. Corrupt/unsafe registry refuses 11 and never falls through to local done; R task files are never touched.
- **O `submit` receiver and `done` guard**: validates expected machine/channel, bounds summary, locates O's original task dir via locator and pins `HAO_STATE_DIR` with try/finally; requires `receipt_version==1`, `trusted_peer`, `target_machine==M`, hmac-equal `receipt_ref`, domain match, `delivery=="sent"`, running status and expiry; if already `done`, idempotently acknowledges only the exact same sanitized summary (different summary refuses 11); fresh R target metadata is verified via bounded `run_herdr(..., machine=M)`; O origin process anchor/caller grant are rechecked; under L2 trust lock mode default, caller binding, local D target binding grant id not revoked are rechecked, then L3 `complete_controlled_once` with receipt snapshot writes done without echoing summary. O `done` on a remote task is refused 11 (`E_ROUTE_DENIED`).
- **O remote `ask`**: only default-mode high↔high `trusted_peer` with non-empty `--machine`; canonical M, local `remotes[M]`, caller/target bindings, width >=80, root-secret scan; prepares R outside locks (failure closes best-effort and creates zero tasks/prompts); stores O record in T with `receipt_version:1`, `receipt_ref`, `receipt_version` domain id, target binding key, `delivery:"sent"` before a single prompt under L1→L2; explicit pre-delivery refusals (`herdr unavailable:` spawn failure or strict JSON herdr codes `pane_not_found`/`agent_not_found`/`agent_pane_not_found`/`unknown_machine`/`invalid_agent_name`/`invalid_agent_timeout`) cancel via `mark_controlled_failed`, close R, remove the origin locator, and release occupancy. Timeouts, SSH disconnects/transport errors, decode or classification exceptions after prompt start, and other ambiguous prompt failures keep the task `running`/`delivery:"sent"` with `delivery_state:"pending_verification"` plus the R registry, origin locator, and occupancy, and print one JSON error with `ok:false`, `error`, `exit`, `shortid`, `status:"pending_verification"`, `delivery_state:"pending_verification"`, `task_status:"running"`, and `next` (`python3 "${CLAUDE_SKILL_DIR:-<skill-dir>}/scripts/hao" wait <pane> <shortid> --timeout <S> --machine M --json` with shell-quoted arguments; replace `<skill-dir>` when `CLAUDE_SKILL_DIR` is unset; no token, no ref, no `HAO_STATE_DIR`, no local absolute path), exiting non-zero. Pending verification blocks another `ask` to the same target with exit 6, zero prompt, and no second card; the original R `done` still submits once; claim releases occupancy, explicit `cancel` or expiry releases occupancy, and late R `done` after cancel/expiry is refused. Async success output mirrors local keys plus `machine` and an executable local `next` with `--machine M` (no `HAO_STATE_DIR` prefix, no ref).
- **O remote `wait`**: polls O's ledger with same cancel/expiry/periodic caller checks, never consumes on timeout (exit 4); once done, calls R `verify_target` outside locks (fresh R process/session/terminal/label equality; failure refuses 11 without summary and without consuming, so transient failures are recoverable); under L2 rechecks mode default, O caller anchor and local D target binding grant id not revoked (never samples remote PIDs on O), then L3 `claim_and_consume_controlled` builds the same result dict as local (`reply_trust:"trusted"`, no token/ref), and best-effort synchronously closes R. Second wait returns 3; `receipt_ref` never appears in stdout/stderr/result.
- **Limits**: cross-tier low→high and high→low remote `ask` still refuse, `--text-only`/`--wake`/`--feedback` remain refused on remote high-trust ask, enhanced mode refuses the default free path (contract rules apply), and all real cross-machine paths (SSH/wrappers/remote profile isolation) are **`stub-verified only`**.
