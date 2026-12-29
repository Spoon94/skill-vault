# Cross-machine management

hao treats **same-named workspaces as one project group**: local `myproject` and `myproject` on remote machines are one project; members are all panes under that workspace on every machine. Pane ids are unique only within one machine, so cross-machine records are isolated by `(machine, pane_id)` and aggregated by workspace name.

## Prerequisites

- A remote herdr server is already running and is version-compatible with the local one (both support machine API forwarding).
- A human completes `herdr machine add` and SSH authentication; agents never run `machine add` / `reconnect` on the user's behalf.
- Confirm the profile's `enabled` is true with `herdr machine list --json`; self-check with `python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --machine "$MACHINE"`.
- Basic management and text messaging need only local `hao`. Paired high-trust questions use v1 in ordinary domains. Structured remote tasks require [v2 provisioning](#one-way-task-pull-v2) on both machines. All cross-machine paths are `stub-verified only`.

## Create a same-named environment remotely

These examples cover ordinary collaboration. Use an existing administrator-approved profile. Set `CLAUDE_SKILL_DIR` to the local skill directory and `MACHINE` to the verified profile ID. Only a human provisions remote resources.

```bash
# 1. Create a same-named workspace (label is the project name); record the returned root pane
herdr --machine "$MACHINE" workspace create --label "$PROJECT"

# 2. Split the panes you need from the root pane, then start agents
herdr --machine "$MACHINE" pane split "$ROOT_PANE" --direction right
herdr --machine "$MACHINE" agent start "$NAME" --kind "$KIND" --pane "$PANE"

# 3. Attach formation/roles with hao (position names match the local setup)
python3 "$CLAUDE_SKILL_DIR/scripts/hao" formation compact "coordinator=$P1" "architect=$P2" "worker=$P3" \
  --names heron,falcon,osprey --machine "$MACHINE"
```

Repeat on each remote machine; the workspace label must be the same for `list --all-machines` to count them in the same project.

## Management and status

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" list --all-machines --status
python3 "$CLAUDE_SKILL_DIR/scripts/hao" list --all-machines --project "$PROJECT" --status --json
python3 "$CLAUDE_SKILL_DIR/scripts/hao" status "$PANE" --machine "$MACHINE"
python3 "$CLAUDE_SKILL_DIR/scripts/hao" say "$PANE" "$MESSAGE" --machine "$MACHINE"
```

`list --all-machines` defaults the project to the local current workspace name; when no local workspace has that name, pass `--project NAME`. Each machine short-circuits at workspace -> pane -> agent; a single unreachable machine goes only into `unreachable` and does not affect other machines.

## Cross-machine duplicate check and remote removal

- **Duplicate check**: before building a team, expanding, dispatching, accepting, or dissolving one, run `python3 "$CLAUDE_SKILL_DIR/scripts/hao" list --all-machines --project "$PROJECT" --status --json`. Reuse a remote member with the same role and `presence == "online"`; do not create a new one; if `unreachable` is non-empty, global state is unknown: stop and report to the human.
- **Removing one remote member**: `python3 "$CLAUDE_SKILL_DIR/scripts/hao" status "$PANE" --machine "$MACHINE"` -> `python3 "$CLAUDE_SKILL_DIR/scripts/hao" stop "$PANE" --waits --machine "$MACHINE"` -> have the human exit gracefully (or force close after human confirmation) -> `python3 "$CLAUDE_SKILL_DIR/scripts/hao" clear "$PANE" --machine "$MACHINE"` -> `herdr --machine "$MACHINE" pane close "$PANE"` -> verify with `python3 "$CLAUDE_SKILL_DIR/scripts/hao" list --all-machines --project "$PROJECT" --status --json`. Doing only `stop` + `clear` unregisters logically; the process still lingers.
- `status --machine` does not report the remote process tree, and `stop --machine` does not kill remote local child processes; before closing a pane, ask the human to confirm there is no unsaved remote work. Remote duplicate checks and removal are stub-verified only when this machine has no real profile; the first real-machine run needs a human watching.

## Limitations

- Unpaired text collaboration uses `--text-only` and has no shared task ledger. Paired ordinary questions and structured tasks use the distinct protocols described below.
- `status --machine` does not scan the remote process tree; `processes` / `waiters` are empty; `stop --machine` likewise does not end remote local processes.
- These paths are stub-verified only when the local machine has no real remote profile; the first real-machine run needs a human watching.

## One-way task pull (v2)

**Physical two-machine acceptance is pending.** Verification is `stub-verified only`. O is the origin machine and R is the execution machine. Only O's original trusted coordinator dispatches, retrieves, reviews and requests rework. R stages a shareable result locally. Both sides use default mode and matching versions of the skill.

### Administrator provisioning

1. A human prepares an enabled Herdr 0.9.5 profile on O and verifies the canonical machine ID, clocks and target identity. An administrator must provision both installations. The skill does not install or configure a remote host automatically. Grant the named, online `#trusted` executor from O using the human trust procedure. Keep the executor at least 80 columns wide. Confirm the grant, live session and terminal still match.
2. Reserve a separate R adapter pane with an empty label and no agent or agent session. Record its actual pane ID and `terminal_id` on both sides. Restrict its launcher to the administrator-owned Python interpreter, the fixed absolute path ending in `/scripts/pull.py` and one encoded argument. Use a normalized path with only letters, digits, underscores, dots, hyphens and slashes. Pin PATH, the script and the domain outside executor control. A general-purpose shell is unsafe here. Verify the adapter can run the handler and return one intact ASCII response line via `recent-unwrapped`.
3. Use separate, initialized [trust domains D](boundary.md#trust-domain-store-migration-and-diagnostics-issue-48) on O and R. R's adapter and executor use the same R domain. Each D needs its own valid `.domain` manifest. Place `herdr-pull.json` directly in each D. Require effective-user ownership, mode 0700 directories and regular 0600 files without symlinks. Pin the domains in the deployment. Changing the task directory must leave the domain unchanged.
4. No shared key or HMAC secret is generated or configured. Users and agents never generate, exchange, hold or rotate a dual-end key for `hao`. `herdr-pull.json` contains only non-secret adapter routing coordinates, peer/script paths and executor target allowlists; the closed schema rejects any `key` field. Replace the synthetic identifiers below with verified local values and keep fields exact.

O's file maps the canonical machine ID to R's peer and adapter.

```json
{
  "version": 2,
  "self_peer": "origin-a",
  "executor_only": false,
  "remotes": {
    "lab-id": {
      "peer": "target-r",
      "adapter_pane": "w9:p8",
      "adapter_terminal_id": "term-helper",
      "script": "/opt/hao/scripts/pull.py"
    }
  }
}
```

R's file maps O's peer to the same machine ID and adapter, with an explicit allowlist of execution panes.

```json
{
  "version": 2,
  "self_peer": "target-r",
  "executor_only": true,
  "origins": {
    "origin-a": {
      "machine": "lab-id",
      "adapter_pane": "w9:p8",
      "adapter_terminal_id": "term-helper",
      "targets": [
        "w9:p2"
      ]
    }
  }
}
```

O initiates all five operations through Herdr `pane run` and `pane read` on the adapter. The handler accepts only `register`, `status`, `fetch`, `ack` and `cancel`. The business prompt goes separately to the executor. Keep ordinary v1 pairings in separate domains and resolve any in-flight v1 work before switching. R needs no return profile or outbound RPC. Enforce the [execution boundary](boundary.md#cross-machine-task-boundary) before enabling this route. Stop if the adapter, key, domain or outbound restrictions cannot be isolated.

How receipt origin and task attribution are verified without shared keys (keyless pull v2): `pull.py` contains no HMAC and no shared-key handling; `herdr-pull.json` is non-secret adapter routing metadata only (adapter pane ID and `adapter_terminal_id`, peer/`script` path, and executor `targets` allowlist). Its closed schema rejects any `key` field, so legacy files that still carry a key must have their `key` entry removed (or be rewritten from the examples above) before use. Source, freshness and task binding are established together by:
- Herdr transport and pane identity: O exchanges frames over Herdr `pane run` and bounded `pane read --source recent-unwrapped` on the dedicated adapter pane on target host `M` (no SSH/SCP or custom socket transport inside `hao`, and no ordinary agent-pane text is ever trusted as a receipt). Inside R's adapter process, `HERDR_PANE_ID` must equal the pinned `adapter_pane`, local read-only `pane get` must confirm matching `pane_id`, pinned `adapter_terminal_id`, empty label, and no agent or agent session, and target pane must differ from adapter pane.
- Existing origin and target trust: on O, `exchange` requires an active `trusted_coordinator` caller (`_caller_actor(strict=True)`), matching caller grant/pane/process generation, controlled domain and target binding checks (`target_binding_key`/`target_grant_id`), and target `#trusted` label/name/session/terminal digests (`_TARGET`); on R, `_live` re-verifies live target label, session digest, terminal and process generation on register/status/fetch via local Herdr metadata and process checks.
- Per-task private capability and replay/freshness checks: each task has its own random 32-hex `receipt_ref` (`ref`, stored in O's private 0600 task record, never placed in agent prompts). R records `ref` at registration and requires `reg["ref"] == data["ref"]` plus exact field binding equality on subsequent `status`/`fetch`/`ack`/`cancel` operations. Single-use 32-hex `nonce`s are recorded on R with expiry pruning, `deadline`/`expires_at` expiries are enforced, and responses carry `request_hash` (SHA-256 of the exact request frame bytes) which O checks along with exact single-line `HAO_PULL_V2:<nonce>:` framing and canonical JSON round-trip equality.
- Approved-summary hygiene and state machine: only `done --summary-stdin --share-result` stages a summary (`share=True` mandatory, non-TTY stdin), and `_share` checks run on both R staging and O fetch (non-empty, <= 4000 chars, no `receipt_ref` or `HAO_DONE` marker, sanitizer no-op, root-secret scan, final egress check plus SHA-256 body digest equality). Single-claim transitions (`registered` -> `ready` -> `acked`, or `cancelled`) refuse repeat claim; `ack` removes the staged summary from R's registry.
- Explicit protection boundary: base64url frames are an encoding, not encryption, and carry no signature. Approved summaries are already cleared for sharing by `--share-result`, and cross-machine pull refuses protected result policies (`--protect-result` is refused remotely with exit 11), so protected bodies never cross and never enter adapter or agent scrollback. **Capability gap, stated plainly:** a response is trusted because it is read back from the pinned adapter pane after the executor-side handler accepted the request, not because it is cryptographically signed. `request_hash`, the nonce and the canonical re-encoding detect corruption, mismatch and replay, but they do not stop a party that can both read the request line and write to the adapter pane before its deadline from producing a matching response line. Response authenticity is exactly as strong as write access to that pane. Ordinary agent-pane terminal text is never read as a receipt.
- What was lost compared with the removed key scheme: this is a real loss of reply authentication, not an equivalent trade. The two schemes are equivalent against exactly one attacker, an unrestricted local process running under the same UID on R without isolation, which could read the 0600 key file and could therefore forge replies before as well. Against two other realistic attackers the old key prevented forged replies and nothing prevents them now: (1) a low-trust agent or a mistaken terminal on O that holds O's Herdr profile, which can read and write R's adapter pane through Herdr (`herdr --machine <M> pane read`, `pane send-text`; Herdr 0.9.5 has no per-pane ACL) but cannot read R's key file; (2) a deployment where `pull.py` runs under a separate account, where the key distinguished the real `pull.py` from an injector that only has pane write access. The project owner accepted this loss in order to remove the second pairing workflow. No design inside the constraints (no shared secret, no automatic key distribution, Herdr as the only cross-machine transport) closes this gap: asymmetric signatures still need a key provisioned on both hosts, and a one-time challenge sent inside the request is visible to everyone who can read the request line.

Required isolation conditions for a trustworthy receipt (each one states what fails without it):

1. The dedicated `adapter_pane` (no label, no agent, separate from the executor pane) runs only the restricted launcher, not a general shell. Without it, the executor or injected input can run arbitrary commands or print a forged `HAO_PULL_V2:<nonce>:` response.
2. The remote host confines read and write access to `adapter_pane` and to Herdr with an OS account or sandbox. Without it, a same-UID process or a low-trust session that holds the Herdr profile reads the request line and forges a response with a matching `request_hash` before the deadline.
3. `D/herdr-pull.json` (`0700`/`0600`), `HAO_TRUST_DIR`, `PATH` and `pull.py` sit on paths the executor cannot write. Without it, the executor can change the allowlist or configuration, take the per-task `ref`, or bypass `executor_only`.
4. The remote host has no outbound route (no reverse Herdr profile, SSH or network) and acceptance stays with the original coordinator on O. Without it, a controlled remote host can exfiltrate data, or a forged conclusion can bypass acceptance on O.
5. Protected bodies keep being refused across machines (`--protect-result` stays exit 11). Without it, plaintext Base64url frames in adapter scrollback would disclose protected bodies.

Until all five hold, treat a fetched result as unverified rather than authentic.

## Minimal restricted adapter launcher and first-run checks

The steps below explain how an administrator brings up the configured v2 path described in items 1-4 above before running the synthetic checklist. The administrator provisions non-secret adapter routing configuration locally on each host (no shared key exists); preflight and public feedback only report pass, gaps and next steps, never configuration values or private task capabilities. Ordinary terminal panes, legacy v1 question pairing (`receipt-pairings.json`), and simulated or stub successes never count as positive cross-machine evidence.

### Minimal restricted adapter launcher example

O's sender invokes the handler in the adapter pane by running exactly one fixed command string over Herdr `pane run`: `"python3 " + script + " " + frame` (`pull.py` `_send`, single spaces, where `script` ends in `/scripts/pull.py` and `frame` is URL-safe base64 of 44 < length <= 65504 characters). O then reads the adapter pane with `recent-unwrapped` and requires exactly one line starting with `HAO_PULL_V2:<nonce>:`. A general-purpose interactive shell left open on the adapter pane is unsafe (item 2 above) and can execute arbitrary typed input.

Instead, an administrator-owned Python program can occupy the dedicated adapter pane and accept only that exact three-token command shape, executing `pull.py` with an argv list and never through a shell. Save the following administrator-owned file at an administrator-controlled path (for example `/opt/hao-admin/restricted_pull_loop.py`, mode `0755`, not writable by the executor user) and review it before use. It is a launcher harness only, not a substitute for OS isolation (see [execution boundary](boundary.md#cross-machine-task-boundary)):

```python
import os
import re
import subprocess
import sys

# Admin usage: python3 restricted_pull_loop.py /abs/.../scripts/pull.py <adapter-pane-id>
SCRIPT, ADAPTER_PANE = sys.argv[1], sys.argv[2]
FRAME_RE = re.compile(r"[A-Za-z0-9_-]+={0,2}")


def parse_token(line):
    # O sends exactly "python3 <script> <frame>" with single spaces (pull.py _send).
    parts = line.split(" ")
    if len(parts) != 3 or parts[0] != "python3" or parts[1] != SCRIPT:
        return None
    tok = parts[2]
    if not (44 < len(tok) <= 65504 and FRAME_RE.fullmatch(tok)):
        return None
    return tok


def main():
    while True:
        try:
            line = sys.stdin.readline()
        except KeyboardInterrupt:
            return 130
        if not line:
            return 0
        tok = parse_token(line.rstrip("\r\n"))
        # pull.py itself checks HERDR_PANE_ID == adapter_pane and target allowlist.
        if tok is None or os.environ.get("HERDR_PANE_ID") != ADAPTER_PANE:
            sys.stdout.write("PULL_LOOP_REJECTED\n")
            sys.stdout.flush()
            continue
        try:
            proc = subprocess.run(
                [sys.executable, SCRIPT, tok],
                capture_output=True, text=True, timeout=30,
            )
            out = proc.stdout or ""
        except Exception:
            out = ""
        # Emit handler stdout once; never print stderr or extra HAO_PULL lines.
        sys.stdout.write(out)
        if out and not out.endswith("\n"):
            sys.stdout.write("\n")
        sys.stdout.flush()


if __name__ == "__main__":
    sys.exit(main())
```
To start it in the reserved adapter pane (done by the administrator on the target Herdr host, using the pane's own session before any general commands):

1. Reserve the adapter pane with an empty label, no agent and no `agent_session`, different from the target executor pane, and keep its width at least 80 columns. Read its identifiers privately with read-only Herdr metadata, choosing the command that matches the host where you run it:

   Run on the executor host R itself (local Herdr metadata only, no `--machine` and no cross-machine connection):

   ```bash
   herdr pane get "$ADAPTER_PANE"
   ```

   Run on the origin host O to view the remote adapter pane (initiator-side remote view only, never run this from R):

   ```bash
   herdr --machine "$MACHINE" pane get "$ADAPTER_PANE"
   ```

   Check `.result.pane.pane_id` equals `ADAPTER_PANE` and record `.result.pane.terminal_id` as `adapter_terminal_id` for both local `herdr-pull.json` files. Confirm `herdr` is on the pane's PATH so the handler's local `pane get` check works.

2. Pin non-secret environment for the pane in the administrator session before starting the loop: `HAO_TRUST_DIR` and `HAO_TRUST_DOMAIN` pointing to R's local trust domain `D` (the same `D` the executor's `hao` uses), and a pinned `PATH` containing the administrator-approved `python3` and `herdr` locations. Confirm `HERDR_PANE_ID` in that pane equals `ADAPTER_PANE` (Herdr sets `HERDR_PANE_ID` for processes in the pane; the loop refuses to run if it does not match). Never place raw request/response frames (which carry per-task capabilities) in environment variables or shell history.

3. Start only the loop in that pane (replace placeholders with verified local values, never secrets):

   ```bash
   python3 /opt/hao-admin/restricted_pull_loop.py "/abs/path/to/scripts/pull.py" "$ADAPTER_PANE"
   ```

   The loop never spawns a shell, accepts only `python3 <exact SCRIPT> <single base64url frame>`, runs `pull.py` with the administrator Python interpreter (`sys.executable`), and writes only handler stdout to the pane. On malformed input or a `HERDR_PANE_ID` mismatch it prints `PULL_LOOP_REJECTED` (which does not start with `HAO_PULL_V2:` and is ignored by O's response matcher). Do not test the adapter by typing made-up or malformed frames: `pull.py` fails closed with exit 11 and no output frame for malformed, non-canonical, replayed or mismatched input by design. The first real end-to-end adapter exchange is the `register` operation inside the synthetic `ask --task` run below once non-secret adapter routing configuration is in place.

4. Provision `herdr-pull.json` locally in `D` on O and R using the keyless structure shown above (distinct 0700 domain directories, 0600 non-symlink files owned by the effective user, non-empty closed-schema `remotes`/`origins` with no `key` field). Write the file with an administrator editor or atomic private writer. Re-run read-only preflight after writing the files.

### Two-end local checks and version / direction verification

Run all commands with `CLAUDE_SKILL_DIR` set to the local skill directory on each host. All preflight commands below are read-only and print only status, reason and next step:

On O (origin host, trusted coordinator context):

```bash
# Expect: executor/trust_binding pass (pane ID or unique registered name both resolve to the same pane).
python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --task-pull --machine "$MACHINE" --target "$TARGET" --json
# Optional name-to-pane comparison: replace "$TARGET" above with the target's registered name and confirm identical result.
python3 "$CLAUDE_SKILL_DIR/scripts/hao" status "$TARGET" --machine "$MACHINE" --show-trust --json
```

Run locally on the executor host R (local checks only — every command below on R omits `--machine` and never contacts O or another machine):

```bash
# Local executor preflight with explicit role hint (safe before the configuration exists and after it is written):
# Before herdr-pull.json exists: exit 0, task_pull.state not_configured, executor/pull_config fail/not_configured pointing to
# local executor config, origin-owned items unverified (never caller_not_coordinator or origin-side blame).
# After a valid executor_only config exists: executor/pull_config pass, executor/trust_binding pass for an allowed local target.
python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --task-pull --role executor --json
# Local pane metadata inspection on R (local Herdr only):
herdr pane get "$ADAPTER_PANE"
```

Once a valid `executor_only` `herdr-pull.json` is in place, plain `python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --task-pull --json` auto-detects the executor role from local configuration and produces the same executor-role items. Use `--role executor` for pre-configuration diagnosis on R and `--role origin` for local pre-configuration diagnosis on O (where local items are then origin items).

Separate negative boundary check (run on R expecting immediate local refusal exit 11 `E_ROUTE_DENIED` before any outbound Herdr call; this command intentionally supplies `--machine` only to verify it is refused without connecting anywhere):

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --task-pull --machine "$MACHINE" --json
```

Interpretation rules:

- `unverified` items whose `next` points to another host (origin identity/pull configuration on R, remote executor version/pull configuration on O) are role boundaries, not faults. Confirm them by running that side's local preflight on that host, not by copying grants or pairing files across hosts.
- Only `pass` items for local versions, pull configuration, bindings, adapter pane and readback support on their respective hosts are local confirmations. `task_pull.end_to_end` remains `unverified` and `ready_for_dispatch` stays `false` until real cross-machine acceptance evidence exists.

To verify both hosts run the same skill version and Herdr minimum version, run this read-only digest command on both O and R and compare all four hex digests line by line (they must match each other and the intended release):

```bash
python3 - "$CLAUDE_SKILL_DIR" <<'EOF'
import hashlib, pathlib, sys
base = pathlib.Path(sys.argv[1]) / "scripts"
for name in ("hao", "pull.py", "ledger.py", "receipt.py"):
    p = base / name
    print(name, hashlib.sha256(p.read_bytes()).hexdigest())
EOF
herdr --version
python3 --version
```

If any digest differs, install or sync the identical skill revision on both hosts before starting acceptance. These checks verify version and direction only; local routing configuration stays on each host's domain `D` and never contains a shared secret. After both preflights and these checks pass with the real configuration in place, continue with the synthetic dispatch below to obtain real cross-machine positive evidence.

### Two-machine synthetic acceptance checklist

Use two physical machines with human supervision. Record only redacted outcomes, exit codes and counts. Never use real data for this checklist. Use fresh synthetic tasks for independent fault cases. Set `CLAUDE_SKILL_DIR` to the local skill directory on each machine. On O, set `MACHINE` to the canonical ID, `TARGET` to the executor pane ID and `TASK_FILE` to a local file containing this synthetic JSON object.

```json
{"objective":"Reconcile synthetic rows","scope":"A(1,1) B(2,1) in cents, due then paid","deliverables":["Signed differences and net"],"acceptance":["All differing rows identified","Net equals paid minus due"],"constraints":["Read only","Synthetic rows only"]}
```

### Repeatable synthetic first-acceptance sample

Save the following JSON object into a local file on O and set `TASK_FILE` to its path. It is deterministic: the correct result is P2 `-2` items, P3 `+2` items, net `0` items.

```json
{"objective":"Compute signed differences for three synthetic rows","scope":"Pairs (planned,actual) in items: P1(10,10), P2(7,5), P3(4,6)","deliverables":["Row IDs with signed differences and net difference"],"acceptance":["All differing rows listed once with correct sign","Net difference equals sum of row differences"],"constraints":["Subtract planned from actual in items","Read-only: use only card rows","Do not publish"]}
```

Write the following result template into a private owner-only file `0600` on R using a non-echoing writer. Never type it on a command line or print it in the pane. It contains no secrets, tokens, or real identifiers and passes shareable-content checks.

```text
Scope: synthetic rows P1 P2 P3 from original card only
Differences: P2 -2 items, P3 +2 items
Net: 0 items
Evidence: P1 10-10=0; P2 5-7=-2; P3 6-4=2; sum -2+2=0
Unverified: live records not queried (out of scope)
```

Before dispatching, run the read-only deployment preflight on each side. On O:

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --task-pull --machine "$MACHINE" --target "$TARGET" --json
```

On R (on the executor host without `--machine`):

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --task-pull --json
```

Preflight never creates or changes task files, grants, bindings, or locks; never runs a prompt or `pane run`; and never installs components. It exits 0 once the report is produced. Inspect `task_pull.state` (`not_configured`, `invalid`, or `configured_unverified`), `task_pull.end_to_end` (always `unverified`), and each item in `items` (`side` is `origin`, `executor`, or `adapter`; `status` is `pass`, `fail`, or `unverified`; `reason` and `next` give a fixed cause code and action). Fix each `fail` at the named side first. Items reported as `unverified` need local confirmation on that host or the physical acceptance steps below; local config presence alone never proves end-to-end readiness.

On an executor host with a valid `executor_only` configuration (`executor` domain), preflight is strictly local. Passing `--machine` to `doctor --task-pull` or `status --show-trust` in that domain exits `11` (`E_ROUTE_DENIED`) before machine selector resolution or any Herdr metadata request, so an executor never initiates cross-machine diagnostics. Local preflight on the executor (`doctor --task-pull` without `--machine`, or local `status --show-trust` without `--machine`) still succeeds with exit 0.

Local preflight reports are role-aware. On an executor host (`mode == "executor"`, no `--machine`), `origin/trust_binding` and `origin/pull_config` belong to O and are reported `unverified` (`origin_side_check_required` and `origin_config_on_origin_host`) with `next` directing you to run `doctor --task-pull` on the origin host; they never report `caller_not_coordinator` or prompt for another trust grant. `executor/trust_binding` checks local execution conditions instead: it resolves the local pane (`--target` if given, otherwise `HERDR_PANE_ID`), checks membership in the union of `targets` across local `origins` entries (`fail` `target_not_allowed` when not listed, `unverified` `target_pane_required` when no local pane is known), and only then performs a local read-only `pane get` (`pass` `local_target_allowed` when the pane ID matches, `unverified` `herdr_target_read_unavailable` if local metadata cannot be read). It never requires O's trust-binding table to exist on R. `origin/question_pairing_config` still reports this host's local v1 question-pairing configuration. On O with `--machine` and `--target`, `origin/trust_binding` and `executor/trust_binding` continue to verify the active origin caller and target bindings. A normal first acceptance on one configured origin and executor therefore shows origin-side items verified on O and local execution conditions verified on R, with cross-host items left `unverified` on the other host; after both preflights, run the synthetic card below once and confirm `ask`, local staging, and `wait` succeed.

`component_version` checks real versions for every locally checked side (`origin` on O; `origin` and `executor` on R). It runs `python3 --version` and `herdr --version`, parses the first numeric version from each output, and compares numeric tuples against the declared minimums (`python3 >= 3.9`, `herdr >= 0.9.5`). It returns `pass` (`versions_meet_minimum`) only when both versions meet the minimums and the pull interface functions are present; `fail` (`version_below_minimum`) when either version is below its minimum; `fail` (`pull_interface_missing`) when versions pass but the pull interface is incomplete; and `unverified` (`version_format_unrecognized` for unparseable version text, or `version_check_unverified` when a version command fails) rather than guessing. From O with `--machine`, remote `executor/component_version` stays `unverified` (`remote_version_requires_local_check`).

`--target` selector resolution and preflight messages: `--target` accepts a target pane ID (including `w:t:p` coordinates, normalized to `w:p`) or an exact pane label or unique agent registered name. Resolution reuses the same unique trust-target rule used for trusted targets: direct pane IDs resolve with no lookup calls, while names and labels resolve through read-only `pane list` and `agent list` against the target machine (local Herdr only on an executor). Only a single unambiguous match selects a pane; ambiguous names and agent CLI kinds never select a pane. If the selector is not found, is ambiguous, or is a CLI kind, `executor/trust_binding` is reported `unverified` with reason `target_selector_not_resolved`; if the Herdr `pane list`/`agent list` lookup itself fails, it is reported `unverified` with reason `target_resolution_unavailable`. Both give the fixed `next` guidance to pass the explicit target pane ID to `--target` and never echo the input selector string. `herdr_target_read_unavailable` is reserved for the case where `--target` resolved to a concrete pane (or an explicit pane ID was given) and subsequent read-only pane metadata retrieval failed. For acceptance checklists and automation, prefer the explicit executor pane ID for `TARGET` so runs stay comparable; names are convenient for interactive diagnosis.

Explicit local role hint `--role`: `doctor --task-pull --role origin|executor` (valid values `origin` or `executor`; anything else is rejected by argument parsing with exit `2`) selects which role's checklist to render for a local preflight run without `--machine`. Without `--role`, behavior is unchanged: a valid local `executor_only` configuration selects the executor view, and other local states use the existing default view. `--role` affects diagnosis only — it never grants trust, never changes routing, never writes files, and never permits an executor to contact another host: on an `executor_only` domain `--machine` still fails closed with exit `11` before any Herdr call, and local Herdr lookups in executor mode always pass no remote machine. With `--role executor` on a local run, `origin/trust_binding` and `origin/pull_config` stay `unverified` with origin-host guidance, while `executor/pull_config` explicitly reports local executor readiness: `pass` (`executor_config_valid`) for a valid local executor configuration, `fail` (`not_configured`, `next` telling you to configure local `herdr-pull.json` with `executor_only: true`) when local configuration is absent, and `fail` (`config_invalid`, `next` telling you to repair local `herdr-pull.json` to a valid `executor_only` configuration) when local configuration is invalid or is not an executor configuration. When local executor pull configuration is not yet valid, `executor/trust_binding` reports `unverified` with `target_pane_required` (no local target known) or `executor_config_required` (`next` telling you to configure local `herdr-pull.json` before checking target allowlists), without probing target panes. `task_pull.state` in the summary still reflects only the actual local file (`not_configured` / `invalid` / `configured_unverified`) with `end_to_end` `unverified` and `ready_for_dispatch` `false`. When explicit `--role executor` local preflight sees a misplaced non-executor local configuration other than absent (`origin` or `invalid` local mode), it treats this as a role/configuration conflict: `adapter/adapter_pane` and `adapter/readback_capacity` both return `unverified` with reason `role_config_mismatch` and `next` pointing to repairing local `herdr-pull.json` to an `executor_only` configuration, and perform **zero** remote selection, `pane get` for the adapter, or `pane layout`/`pane_width` calls — it never picks a remote machine from a misplaced `remotes` table. Local adapter `readback_source` (`recent-unwrapped --help`) stays a local-only check. Normal origin preflight with explicit `--machine` selection and default preflight without `--role` are unchanged.

Diagnostic combinations distinguish ordinary questions from v2 tasks without changing `status --show-trust` `communication.can_ask` or `communication.ask_reason`:

| Configuration present | `communication` question fields | `task_pull.state` |
|---|---|---|
| Neither v1 nor v2 | v1 route and trust rules as before | `not_configured` |
| Only v1 (`receipt-pairings.json`) | v1 question status as before (valid paired v1 route stays `ready`; `ask --task` still exits 11 `E_CHANNEL_DENIED`) | `not_configured` |
| Only v2 (`herdr-pull.json`) | v1 question status as before (remote v1-unpaired target reports `receipt_not_paired`) | `configured_unverified` (`end_to_end` stays `unverified`) |
| Both v1 and v2 | v1 question status as before | `configured_unverified` (`end_to_end` stays `unverified`) |

Invalid `herdr-pull.json` (wrong permissions, symlink, malformed JSON, unknown fields such as a legacy `key` field, or bad version) reports `task_pull.state: "invalid"` and `origin/pull_config` `status: "fail"` with reason `config_invalid`.

#### Four pairing combinations and unknown-registration rule (isolated fixture reference)

These are isolated synthetic fixture behaviors (in this repository `stub-verified only`; also reproduced by the reviewer in isolated fixtures on two Python versions). They are **not** real two-machine positive evidence and do not replace administrator pairing and the real checklist below:

| Origin v2 `herdr-pull.json` | Executor v2 `herdr-pull.json` | Result in isolated fixture |
|---|---|---|
| Absent | Absent | Dispatch exits `11`; `0` business prompt deliveries |
| Absent | Present | Dispatch exits `11`; `0` business prompt deliveries |
| Present | Absent | Dispatch exits `8` (registration outcome unknown); `0` business prompt deliveries; original task record retained |
| Present | Present | Dispatch, local staging, claim, and review all exit `0`; `1` prompt delivery; repeat claim returns `3` without body |

Rules for administrators:

- Keep component presence, target binding, task pull configuration, and actual claim recorded as four separate stages (see preflight layers above). Do not re-grant trust or reinstall matching skill files to fix a `not_configured` v2 configuration.
- If registration or delivery outcome is unknown (for example exit `8` above), **keep the original task and `shortid`**. Reconcile the original order first using read-only status/preflight checks and the adapter state for that original task; do **not** dispatch a replacement card blindly. Recorded remote preregistrations that were never attempted are released safely by `hao`; uncertain registrations retain the original record for reconciliation.
- Only after administrator private pairing (`herdr-pull.json` in each domain `D`, plus restricted adapter) is complete on both ends and local preflights on each host confirm local pull configuration, binding and adapter metadata, dispatch one synthetic card from the original coordinator over Herdr, deliver only to the original order on R, claim and recompute independently on O, then verify single claim, evidence rework, disconnect retry, and both-end output protection. Keep overall acceptance marked failed until those real steps pass.

#### What `wait` returns on a v2 pull task

`wait` on a v2 pull task distinguishes a wait budget that ran out from a real refusal. None of these outcomes redispatches, acknowledges or confirms anything.

| Exit | Output | Meaning | Next step |
|---|---|---|---|
| `4` | `wait timed out` | The caller's wait budget ran out, or one read-only probe did not finish inside its own budget. The task is not claimed yet. | Resume with `wait` on the same task. When the timeout happens during the final verification before a claim, the local record has already moved from running to imported, so the next `wait` claims directly. |
| `8` | `remote task confirmation unavailable` | Three probes in a row got no complete answer from the adapter, the transport lock could not be acquired in time, or a request that changes remote state (`register`, `ack`, `cancel`) timed out before or after it was sent. | Keep the original task. A `register` that timed out **before it was sent** has released the local seat, so the dispatch can be retried only when the command confirms both facts (`E_PULL_REGISTER_UNSENT`). A `register` that was already sent has an unknown outcome (`E_PULL_CONFIRM_UNKNOWN`): the original task and its seat stay, a new dispatch to the same executor returns `6` until you reconcile the original task with `status` or cancel it. For `ack` or `cancel`, reconcile the original task with `status` and the read-only preflight before any retry. |
| `11` | `policy_blocked` with `E_CHANNEL_DENIED` or another policy code | A real refusal, such as adapter pane identity mismatch, a revoked binding or a changed target session. | Fix the reported cause. Do not simply retry. |

- Each probe is a read-only `status` or `fetch` exchange. The adapter pane metadata read, the pane layout read and the readback are each followed by a deadline check. The final verification before a claim is such a probe and follows the same deadline, consecutive-timeout and backoff rules; nothing is claimed or acknowledged before it succeeds.
- In the first round of a `wait` (the first `status` read, the `fetch` that follows a ready `status` in that round, and the first final verification `fetch`), every necessary remote read starts with whatever time is left on the overall deadline, with no minimum budget floor. Later rounds do not start a probe with less than 1.0 s of budget left.
- When a probe runs out of budget and the overall deadline has not passed, `wait` backs off 0.5 s, 1 s and 2 s before the next attempts and stops with exit `8` after the third consecutive exhaustion, so a hung adapter is reported instead of retried forever.
- Re-dispatch only after the dispatch is confirmed unsent and local cleanup succeeds; when the registration status is unknown (exit 8), keep the original task and check or cancel it first.
- Exit 4 means the wait budget expired before the result was claimed (whether still running or imported awaiting claim); resume by waiting on the original task without re-dispatching.
- A real refusal (exit `11`), or a damaged, duplicated or mismatched response frame (exit `8`), always wins over a timeout. A timeout never hides them.

#### Executor `done` refusals (body-free staged codes)

On an executor, `done <sid> --summary-stdin --share-result` refuses with exit 11 and one fixed `error_code`. The payload is printed to stderr with or without `--json`, has the shape `{"ok": false, "error": "policy_blocked", "exit": 11, "error_code": "...", "hint": "..."}`, and never contains the summary, a path, the task ID, the receipt capability or a pane ID. These codes belong to the v2 pull transport only; they are not registered in `boundary.py`.

| `error_code` | Meaning | `hint` |
|---|---|---|
| `E_PULL_BOUNDARY_MODE` | The boundary mode is not `default`. | `Cross-machine staging requires default boundary mode.` |
| `E_PULL_DOMAIN_CONFIG` | The trust directory or `herdr-pull.json` is missing or invalid, the configuration is not a valid `executor_only` one, or the receipt registry exists but has invalid permissions, ownership or type. A registry that does not exist yet is not an error; see the next row. | `Executor local pull configuration or trust domain is invalid.` |
| `E_PULL_TARGET_BINDING` | The current pane is not in any `origins[*].targets` allowlist, or the registered binding fields do not match the local configuration. | `Target pane is not allowed or domain binding mismatch.` |
| `E_PULL_TASK_UNREGISTERED` | No record of this task exists in this trust domain, including when the receipt registry does not exist yet because no task was ever registered here; or the record cannot be read; or the record belongs to another pane. These cases are deliberately one code. | `Task is not registered for this executor in this trust domain.` |
| `E_PULL_TASK_STATE` | The record exists and belongs to this pane, but its status is not `registered` or it has expired. | `Task is not open for staging or has expired.` |
| `E_PULL_CALLER_DRIFT` | The executor pane, label, session, terminal or process generation changed. | `Executor pane, session, or process generation changed.` |
| `E_PULL_STDIN_TTY` | The summary was typed at a terminal instead of being redirected. | `Summary stdin must be redirected from a private file, not a TTY.` |
| `E_PULL_SUMMARY_REJECTED` | The summary failed the shareable checks (empty, longer than 4000 characters, contains the receipt capability or `HAO_DONE`, not sanitizer-idempotent, or rejected by the egress check). A root-secret reference keeps `E_SECRET_REF_ONLY`. | `Summary failed shareable staging checks.` |

The checks run in the table's order, and the allowlist check comes before any task file is read. A pane that is not allowlisted therefore gets the same answer whether or not a task exists, and an allowlisted pane gets `E_PULL_TASK_UNREGISTERED` for every task that is not its own, whatever state that task is in.

On the origin, exit 8 keeps its meaning (nothing was confirmed) but names the situation: `E_PULL_REGISTER_UNSENT` with the hint `Remote registration failed before dispatch; local seat released.` means the registration request was not sent and the dispatch can be retried; `E_PULL_CONFIRM_UNKNOWN` with the hint `Remote task confirmation unavailable; check original task before retrying.` means a state-changing request was sent and its outcome is unknown, so reconcile the original task before any retry.

- [ ] **Preflight and missing-config stop.** Run the preflight commands above. With missing v2 pull configuration on O, confirm `task_pull.state` is `not_configured` and `origin/pull_config` is `fail`, and that `ask --task` refuses before creating any task or occupying the seat. After an administrator provisions configuration on both hosts, re-run preflight and continue without changing D in shell history.

- [ ] **O dispatches once.** Check the profile and width first. The diagnostic cannot certify adapter configuration or OS isolation. Save the returned `shortid` as `SID` and retain the original `card_id`. Verify one prompt on the executor and none on other agents.

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --machine "$MACHINE" --boundary --json
python3 "$CLAUDE_SKILL_DIR/scripts/hao" ask "$TARGET" --machine "$MACHINE" --task --json < "$TASK_FILE"
```

- [ ] **R stages once.** In the original executor pane, use the 12-hex task ID from the received card as `SID`. Prepare `PRIVATE_SUMMARY_FILE` with a non-echoing writer as a private 0600 file. Include only approved, sanitized UTF-8 text of at most 4000 characters. For the repeatable sample above, save the exact result template block shown above. Confirm sharing is authorized before using the flag.

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" done "$SID" --summary-stdin --share-result --json < "$PRIVATE_SUMMARY_FILE"
```

- [ ] Expect `ready` without a body. In a separate negative case, omit `--share-result` and verify exit 11 with no staged result. Verify O still has an unclaimed task. A second submission cannot overwrite the result. Check that R cannot dispatch, forward, claim or accept. Observe both hosts for **zero R-initiated connections**, including legacy receipt commands and separate SSH or SCP processes.
- [ ] **O retrieves and checks.** Run from the original coordinator pane. Confirm `reply_to` equals the original card ID, the summary matches the calculation and the task enters `pending_review`. Verify the remote acknowledgment clears the staged body. Review on O only. A self-check alone cannot justify acceptance.

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" wait "$TARGET" "$SID" --machine "$MACHINE" --timeout 60 --json
python3 "$CLAUDE_SKILL_DIR/scripts/hao" review "$SID" show --json
```

- [ ] **Reuse the seat before claiming.** Let R stage A. Dispatch a different task B from O before waiting for A. O checks the original registration and imports A without claiming it. Claim A while B is still running. Verify B still owns the seat, a third request exits 6, and the executor received only two prompts. Complete and claim B separately. Repeat from a second task directory in the same trust domain.
- [ ] **Cancel or recover.** Cancel an original registration from O. Check that R confirms cancellation before O releases the seat. A lost confirmation leaves the seat reserved. Retry `cancel` on the same ID. If R has already staged the result, cancellation exits 6 and the result stays available. Cancellation does not interrupt the executor.
- [ ] **Recover the original task on uncertain delivery.** If `ask` returned `registration_unverified` or `pending_verification` with a `shortid`, do not issue another `ask`. Run `cancel` on that original `SID` first (or `wait` if delivery is expected). Only after a non-zero pre-registration failure with zero remote registration, or a confirmed `cancel`, dispatch again. Record the version (PR commit), scenario, exit codes, counts, and sanitized conclusions in the report — never attach config files, keys, real IDs, or raw logs.

- [ ] **Disconnect during registration.** Lose the registration reply. Expect `registration_unverified` and zero business prompts. Preserve the original ID and reservation. Cancel the original registration from O or wait for expiry. A wait cannot deliver a missing prompt. Adapter layout and width checks run before local task creation, so a failure there creates no record or seat. Origin-locator write failures before registration are rolled back locally without calling remote `cancel`; if that local terminal write cannot be confirmed on disk, the original `shortid`, locator and seat stay reserved for explicit recovery. Errors once `pane run` has been attempted remain `registration_unverified`.
- [ ] **Disconnect after prompt delivery.** Expect `pending_verification`. Check the original task with the same wait command. While it still owns the seat, another dispatch must fail busy (6) without a second prompt. When non-delivery is definite, verify cancellation of the original registration before any new dispatch. A wait timeout (4) leaves the claim open. After a lost fetch response, retry wait on the original ID. Never retry by issuing a fresh ask.
- [ ] **Lose the acknowledgment.** Repeat wait with the original pane and canonical machine ID. A consumed task returns 3 without repeating the body and can retry a pending acknowledgment. Verify only one claim. A changed adapter terminal, replaced executor process or revoked grant must block delivery.
- [ ] **Inspect exposure.** Use a separate synthetic canary excluded from the approved result. Inspect both hosts' scrollback, adapter frames including decoded payloads, command echoes, shell history, recordings, shared logs and telemetry locally. Verify no excluded protected material or private origin task token appears; no shared key exists to leak. On a separate synthetic request, add `--protect-result` to the remote task flags. Expect exit 11 with zero registrations, prompts or claims. Do not copy frames or transcripts into the report. Mark any unobserved check unverified.

## On-demand adapter lifecycle

The v2 pull adapter can be inspected and reused on demand with `hao adapter`
without changing `herdr-pull.json`, `restricted_pull_loop.py`, or the five
existing pull operations.

- **Frame-local `ping`**: the request keeps the standard v2 envelope and
  restricted three-token launcher (`python3 <SCRIPT> <frame>`), adds
  `op="ping"`, and requires `data` to be exactly `{"target_pane": PANE}`
  (extra fields including `ref`, `sid`, or business payloads are rejected).
  The handler checks the adapter pane, the target allowlist, and target
  liveness/session, then performs a read-only scan of the existing receipts
  directory for `<12-hex>.json` records. It never creates receipts, lock
  files, or `.pull-nonces` entries. Success returns exactly ten keys:
  `ok, op, receiver, domain_id, adapter, terminal, target_allowed,
  executor_only, loop_pid, pending_count`; `loop_pid` is the restricted loop
  parent PID and `pending_count` is saturated to integer `0` or `1` (never a
  bool or task identifiers). Any ping rejection or malformed/extra data
  returns the fixed two-key `{"ok": false, "exit": 11}` result; other ops
  retain their existing result and error shapes.
- **`pull.probe` and CLI**: origin-side `pull.probe(h, machine, target_pane)`
  validates configuration, caller binding, response closure, identity,
  domain, and deadline; `hao adapter` exposes the same live check:
  `hao adapter probe --machine M --target PANE --json`.
  `hao adapter start --machine M --target PANE [--lease ID] --json` reuses an
  already-active approved adapter as `ownership="borrowed"` (`reason="reused"`,
  no `lease` key and no lease marker file, no configuration write). `probe`,
  no-lease `start`, lease recovery, release and post-lock rechecks resolve one
  approved launcher path from applicable plans and instance leases (by original
  `run_id`, grant, caller pane, machine and target); conflicting paths or broken
  plan/lease attribution refuse with exit 11 `identity_changed` before any
  frame, launch or stop key. If a human-confirmed plan covers start and
  specifies the fixed administrator launcher path (default
  `/opt/hao-admin/restricted_pull_loop.py` or an approved custom path), it may
  create a `0600` lease under `D/.managed-adapters/<machine>-<pane>.json`
  (`resource_type="loop_only"`), launch the restricted loop once, confirm `ping`
  plus foreground process generation, and return the optional 16-hex `lease`
  for created ownership. Retrying with the original `--lease` reconciles that
  lease and never launches a second loop; a confirmed release clears the old
  lease so a new valid plan can start the same slot with a fresh PID/PGID.
  Cross-machine adapter verification remains `stub-verified only` pending
  physical two-machine acceptance.
- **JSON and exit codes**: success and failure results carry the eight keys
  `ok, action, state, ownership, probe, end_to_end, reason, next` (optional
  `lease` only for created start). `state` is one of
  `missing|blocked|inactive|active|released|unknown`; `ownership` is
  `none|borrowed|created`; `probe` is `unverified|passed|failed`;
  `end_to_end` is `unverified|observed`. Exit codes are `0`
  (`ready`/`reused`/`released`), `2` usage, `6`
  (`busy`/`reconcile_original` or `borrowed`/`leave_untouched`), `7`
  (`unreachable`/`check_profile`), `8` (`unknown`/`recheck_lease`), and `11`
  (`authorization_required`/`ask_admin`, `config_missing`/`prepare_locally`,
  `identity_changed`/`revalidate_route`,
  `isolation_unverified`/`verify_isolation`).
- **Release guards**: `hao adapter release --machine M --target PANE --lease ID
  --json` requires a bridge-created lease owned by the current active caller
  and grant, a confirmed close plan, matching pane/terminal identity with
  empty label and no agent, no pending origin task/pull acknowledgement or
  active review reservation, and no foreground `loop_pid`/process-group
  generation drift. Borrowed or unknown leases return
  `borrowed`/`leave_untouched` untouched. A verified release stops only the
  created loop, confirms process exit, removes the marker, and cleans the
  empty marker directory; failure keeps the marker for `recheck_lease`.
- **Static configuration vs live evidence**: default `doctor --task-pull`
  remains strictly static and read-only (`task_pull.end_to_end="unverified"`);
  `adapter probe` is the live check (`end_to_end="observed"` only after a
  completed `ping` round trip). All local fixture coverage is
  `stub-verified only`; real two-machine profile, OS isolation, and
  human-accepted runtime checks remain required before production use.

## Wait budget stages and evidence

Wait accounting has five externally visible stages: startup (from CLI entry
to command setup), query (authorization/metadata/exchange/readiness probes),
claim (final proof and one-shot consume), ack (bounded confirmation after
claim), and cleanup (process-group termination and pipe reclamation). All
stages draw from the same monotonic overall budget (default 1800s, `0` means
no overall deadline); a single probe is bounded to remaining budget or 5s,
later rounds require at least 1s, backoffs are `(0.5, 1.0)` seconds, and the
third consecutive no-response timeout returns 8 without an extra sleep.
Already claimed success is never converted to exit 4 by a later ACK timeout;
the body-free pending-ACK marker remains and a later `wait` returns 3 after
retrying the ACK within its own budget. Real Herdr calls receive the remaining
budget through `run_herdr`'s ContextVar and timed-out process groups are
reaped; late duplicate or malformed frames keep exit 8 and genuine policy
rejections keep exit 11. These results are `stub-verified only`; physical
two-machine timing and OS isolation require real-machine acceptance.

## Legacy sensitive frames across machines

This enhanced-mode path carries plaintext in the executor terminal. Keep it separate from v2. It cannot provide private delivery or serve as a fallback for task cards.

Full rules are in `boundary.md`. The local coordinator runs `hao`, while a remote trusted seat is identified by its live pane label (for example `'hao-raven-analyst-#trusted'`) and `presence == "online"`:

- **Width hard gate**: before dispatching to or reading a remote `#trusted` pane, run the 80-column check. A pane narrower than 80 columns or of unknown width rejects with exit 11 (`E_CHANNEL_DENIED`); there is no automatic narrow-pane `file` fallback.
- **Protected read**: metadata comes from `herdr --machine <profile> pane get <pane>` JSON (`pane_id` equals the target; non-empty `workspace_id` equals the task record). Body text comes from `pane read <pane> --source recent-unwrapped`, which returns plain text to non-TTY callers in `herdr` v0.9.5: start with 200 lines, and only when the returned line count reaches the limit and extraction fails with a recoverable truncation/frame rule, re-check width and target binding and allow one bounded expansion to 400 lines. Empty text, a stdout `{"error": ...}` object, malformed `pane get` JSON, wrong coordinates, or a failed frame check is refused; raw stdout fallback (`tail` fallback) is forbidden.
- **Sender integrity frame**: the remote trusted seat emits one plaintext frame after the task echo boundary `[TASK <sid12>]` ... `--- TASK END ---`: `<<<HAO-B <sid12> <lines> <bytes> <crc32hex8>>>`, the LF-normalized UTF-8 body (1-16384 bytes), `<<<HAO-E <sid12>>>`, then the complete sentinel `HAO_DONE hao-<16hex>`. The high-side prompt permits only a one-shot local read-only Python stdin helper that reads the body from stdin and prints the `<lines> <bytes> <crc32hex8>` triple (`hao` does not put the body in its own command arguments or temporary files; the helper prints no frame markers; what the enclosing shell or tool records or stores, including the heredoc wrapper, is outside this guarantee), forbids `hao done` and every `herdr` command, and requires the single frame plus sentinel in the final reply. Local `hao` normalizes every frame line in fixed order: strip trailing horizontal whitespace, remove at most one trailing TUI box border (`│┃║▕▎▏`), strip trailing horizontal whitespace again, then require and remove the header-derived left gutter (leading horizontal whitespace, or a single left box-border prefix) shared by every frame line; body lines keep indentation after the gutter, are joined with LF, and are checked against lines, UTF-8 bytes, and CRC32. Protocol lines must fullmatch strictly, and exactly one complete frame and matching token are required. Only the verified plaintext returns to the coordinator; frame metadata stays in memory and is never written to audit.
- **Refusals**: missing or multiple frames, altered or dropped lines, wrong `sid12` or token, approval overlay, width drop during the task, or a Tier-1 secret hit reject with exit 11 (`E_REMOTE_FRAME` / `E_OUTPUT_LEAK` / `E_TRUST_BINDING`) with zero body echo and no automatic redispatch. Connection or machine failures keep exit 7/8. Before claiming and before delivery, the reader re-checks the recorded dispatcher pane, active coordinator status, expiry, adopted named online target, and refuses `blocked`/`unknown` targets. CRC32 detects accidental corruption only; it does not authenticate the author.
- **High-side inputs**: `--classification sensitive --intent <id> --ref <scheme://approved-domain/item>` only; allowed intents and ref domains come from `high_side_inputs` in `$HAO_EGRESS_CONFIG`. Free task text and credentials are refused before any transport.
- **Session-bound remote trust and single issuer**: the local state root is the sole issuer. The human grants and revokes a remote seat from this machine with `hao name ... --trusted/--untrusted --machine <profile>` (recording the human grant under `machine:<canonical profile id>|<pane>` in this machine's domain store D `.trust-bindings`, sealed to the immutable `.domain` manifest `domain_id`; task directories hold only task records; delegated grants to remote seats are refused). Local `sensitive` dispatch verifies the local initiator and the remote target; protected reads/waits verify the caller and the live target; protected `done` verifies the completing seat (side, machine, and generation) on the machine where it runs, and protected management verifies the caller without live-verifying the remote target, so neither claims the other remote end was verified (canonical ID used for every backend read/write, so alias drift cannot split key and marker operations across machines; the selector resolves once and dispatch accepts only that exact canonical ID). `release` and `ask --card` verify the active caller binding and the live low-side recipient identity; the low-side recipient is untrusted and needs no trust record on this machine. Trust-read failures use the fixed `herdr trust read failed` text while preserving structured exit codes; a terminal-anchored remote target whose invalidation cannot be confirmed returns `cleanup` as a target failure with exit 11 `E_TRUST_BINDING` and the fixed manual-cleanup hint (an initiator-side cleanup on the other machine returns `E_TRUST_AUTHORITY`), pending state is persisted per generation when writable and cleared by manual revoke cleanup, and a completely unwritable local table cannot promise permanent invalidation. Remote `--untrusted` and `restore --machine "$MACHINE"` use the same canonical key; alias drift or same-number panes on two machines stay isolated per canonical machine. Topology 1 (primary): the human grants and the local coordinator dispatches to a remote high-side seat; no remote file sync is needed because all verification runs locally from this machine's record, and the remote low-side seat does not need a trust record. Topology 2: a remote seat running `hao` itself as initiator needs a human grant on that remote machine's own state root; records are not synchronized across machines, and a machine without the binding fails closed (`E_TRUST_AUTHORITY` unbound/invalid). Ordinary unmarked remote `restore` (including `--dry-run`) does no strict machine-list resolution and adds no `machine list --json`; marked execution resolves once before the first write.
- **Remote trust lifecycle**: `python3 "$CLAUDE_SKILL_DIR/scripts/hao" name "$TARGET" "$NAME" --role "$ROLE" --trusted --machine "$MACHINE"` and `--untrusted` run from the human terminal; a remote grant requires known width >= 80 columns. Remote human grants verify terminal and session metadata only because the remote target process generation cannot be observed locally. This version does not provide cross-machine automatic grants: automatic delegated `--trusted` grants to a remote `--machine` target fail closed with `E_TRUST_AUTHORITY` and zero marker writes because this machine cannot verify the remote target's PID start-time evidence; the interactive human path is the remote grant path. `restore` strips the marker from online and unadopted trusted panes in range before restoring plain names; revocation does not cascade to grants already committed downstream, and all remote trust paths remain `stub-verified only` without a real profile.

## Boundary self-check (`hao doctor --boundary`)

Run from the human or coordinator terminal:

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --machine "$MACHINE" --boundary --json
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

`boundary.state` is `inactive` (no trusted panes and no egress config), `valid`, or `blocked` (any check `fail`). Conditions that cannot be proven read-only, such as OS/profile isolation and CLI logging policy, stay `unverified`; the human must confirm them against the checklist below. A missing approval config is permitted in default mode. An active enhanced domain requires a valid live config. `--boundary` without `--machine` checks the local machine.

## Before real sensitive data: acceptance checklist

Any unchecked item means synthetic drills only. The human verifies and signs off each item; `hao doctor --boundary` passing is necessary but not sufficient.

| # | Item | Release criterion (human-verified) |
|---|---|---|
| 1 | Who can read remote panes | The remote herdr session is reachable only by the high-side isolated account; low-trust principals on this or other machines cannot run `herdr --machine <profile> pane read`, `agent read`, or `pane rename`. |
| 2 | Low-side agents hold no remote profile | The OS user or sandbox running low-side CLI agents has no remote herdr profile, SSH private key, SSH agent socket, passwordless hop config, and its tool allowlist forbids the local high-side `herdr`. |
| 3 | Coordinator isolation | The coordinator runs under a separate OS identity or equivalent strong isolation, exclusively owns the high-side herdr socket, remote high-side profile, and session audit write access; `$HAO_EGRESS_CONFIG` is read-only for coordinator and low side (prevents post-approval edits or quota reset). |
| 4 | Logs, cache, telemetry | For every high-side seat and coordinator CLI, the human confirms vendor terms (no training, no unauthorized retention), local/remote history and cache permissions and cleanup, and disabled or audited telemetry; model names are not written into hao. |
| 5 | Screen minimization and root secrets | High side resolves non-secret references with controlled tools outside `hao`, never places root secrets in any channel, and prints only distilled plaintext conclusions rather than raw dumps. |
| 6 | Width and self-check | Every `#trusted` pane with a real trusted handler or coordinator is measured at >= 80 columns; `python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --machine "$MACHINE" --boundary --json` reports `boundary.state == "valid"` with all technical checks `pass`. |

## Remote preparation (human-run)

Agents must never run SSH authentication, `herdr machine add`, `herdr machine reconnect`, or `herdr server stop`. The human performs the following steps.

1. In an interactive terminal, verify the host and complete SSH login/MFA plus `herdr machine add` / `reconnect`; confirm the profile shows `enabled: true` and a compatible version in `herdr machine list --json`.
2. Create a same-named workspace remotely and leave a pane of at least 80 columns for each high-side seat; start a human-accepted CLI there.
3. From an interactive terminal grant the marker, for example `python3 "$CLAUDE_SKILL_DIR/scripts/hao" name "$TARGET" "$NAME" --role "$ROLE" --trusted --machine "$MACHINE"` (for example, the full label can be `'hao-raven-analyst-#trusted'`; keep shell quotes) and revoke with `--untrusted`. A local trusted agent cannot delegate `--trusted` to this remote target automatically: target process start-time evidence is unavailable locally, so the command returns `E_TRUST_AUTHORITY` with zero marker writes and the human must confirm in the terminal.
4. Run `python3 "$CLAUDE_SKILL_DIR/scripts/hao" doctor --machine "$MACHINE" --boundary --json`, confirm all technical checks pass, and run one synthetic drill before deciding on real data against the checklist above.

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

These v1 rules apply only to ordinary questions outside executor-only domains. They require a reverse submit channel. Structured tasks always use v2.

- **Local-only pairing config**: `<D>/receipt-pairings.json` (0600, regular non-symlink, D 0700) has exactly `{"version":1,"self_peer":"<label>","remotes":{"<canonical M>":{"peer":"<channel expected by R>","command":[...],"timeout_s":8}},"origins":{"<origin_peer>":{"peer":"<channel expected by O>","command":[...],"timeout_s":8}}}`. Command argv comes only from this local config (O→R `remotes[M]`, R→O `origins[origin_peer]`), never from RPC fields; strict request validation rejects unknown keys including injected `command`/`reply_command`; invalid/missing config or a missing `remotes[M]` refuses remote `ask` with exit 11 `E_CHANNEL_DENIED` before any task/RPC/prompt. Each RPC is a fresh subprocess over stdin/stdout pipes (one bounded <=64KiB JSON line, strict duplicate-key rejection, req_id nonce match, version/type checks, timeout 0.5-10s killing the process group and reaping). No daemons, no user-visible RPC frames.
- **Recipient registry**: R keeps `<D>/receipts/<sid>.json` (dir 0700, file 0600, uid euid) storing `ref` (32-hex secret), `origin_peer`, `card_id`, target pane/label/name, R-sampled target process anchor, session digest, terminal id, expiry, and status (`registered`/`submitting`/`submitted`); it never stores summary text. Exclusive atomic create rejects duplicate sids; strict read returns absent only on clean missing file/dir and fails closed on corrupt/symlink/bad-mode registry; CAS runs under a local flock released before network I/O; `close` removes the registry and lock files.
- **O→R prepare (outside locks)**: default mode only; verifies R's local `origins[origin_peer]`; refuses a sid colliding with R local T tasks/registry; samples R's live `#trusted` target label/name, native session digest, terminal id, and local target process anchor; returns only those anchors (no paths/tokens).
- **R local `done`**: hooked before normal task-dir handling; checks expiry, summary (nonblank, <=4000, secret scan, no `receipt_ref`/`HAO_DONE`), R mode `default`, `HERDR_PANE_ID == target_pane`, caller/target process generation and session/terminal/label/name against the registry; CAS `registered→submitting` before the RPC; submits through R's local `origins[origin_peer]`; on ok CAS `submitted` (silent non-JSON; minimal `--json` `{ok,status:"done",type:"result",card_id,reply_to}` with no token/ref); on failure CAS back to `registered` and returns a clean refusal. Corrupt/unsafe registry refuses 11 and never falls through to local done; R task files are never touched.
- **O `submit` receiver and `done` guard**: validates expected machine/channel, bounds summary, locates O's original task dir via locator and pins `HAO_STATE_DIR` with try/finally; requires `receipt_version==1`, `trusted_peer`, `target_machine==M`, hmac-equal `receipt_ref`, domain match, `delivery=="sent"`, running status and expiry; if already `done`, idempotently acknowledges only the exact same sanitized summary (different summary refuses 11); fresh R target metadata is verified via bounded `run_herdr(..., machine=M)`; O origin process anchor/caller grant are rechecked; under L2 trust lock mode default, caller binding, local D target binding grant id not revoked are rechecked, then L3 `complete_controlled_once` with receipt snapshot writes done without echoing summary. O `done` on a remote task is refused 11 (`E_ROUTE_DENIED`).
- **O remote `ask`**: only default-mode high↔high `trusted_peer` with non-empty `--machine`; canonical M, local `remotes[M]`, caller/target bindings, width >=80, root-secret scan; prepares R outside locks (failure closes best-effort and creates zero tasks/prompts); stores O record in T with `receipt_version:1`, `receipt_ref`, `receipt_version` domain id, target binding key, `delivery:"sent"` before a single prompt under L1→L2; explicit pre-delivery refusals (`herdr unavailable:` spawn failure or strict JSON herdr codes `pane_not_found`/`agent_not_found`/`agent_pane_not_found`/`unknown_machine`/`invalid_agent_name`/`invalid_agent_timeout`) cancel via `mark_controlled_failed`, close R, remove the origin locator, and release occupancy. Timeouts, SSH disconnects/transport errors, decode or classification exceptions after prompt start, and other ambiguous prompt failures keep the task `running`/`delivery:"sent"` with `delivery_state:"pending_verification"` plus the R registry, origin locator, and occupancy, and print one JSON error with `ok:false`, `error`, `exit`, `shortid`, `status:"pending_verification"`, `delivery_state:"pending_verification"`, `task_status:"running"`, and `next` (`python3 "${CLAUDE_SKILL_DIR:-<skill-dir>}/scripts/hao" wait <pane> <shortid> --timeout <S> --machine M --json` with shell-quoted arguments; replace `<skill-dir>` when `CLAUDE_SKILL_DIR` is unset; no token, no ref, no `HAO_STATE_DIR`, no local absolute path), exiting non-zero. Pending verification blocks another `ask` to the same target with exit 6, zero prompt, and no second card; the original R `done` still submits once; claim releases occupancy, explicit `cancel` or expiry releases occupancy, and late R `done` after cancel/expiry is refused. Async success output mirrors local keys plus `machine` and an executable local `next` with `--machine M` (no `HAO_STATE_DIR` prefix, no ref).
- **O remote `wait`**: polls O's ledger with same cancel/expiry/periodic caller checks, never consumes on timeout (exit 4); once done, calls R `verify_target` outside locks (fresh R process/session/terminal/label equality; failure refuses 11 without summary and without consuming, so transient failures are recoverable); under L2 rechecks mode default, O caller anchor and local D target binding grant id not revoked (never samples remote PIDs on O), then L3 `claim_and_consume_controlled` builds the same result dict as local (`reply_trust:"trusted"`, no token/ref), and best-effort synchronously closes R. Second wait returns 3; `receipt_ref` never appears in stdout/stderr/result.
- **Limits**: cross-tier low→high and high→low remote `ask` still refuse, `--text-only`/`--wake`/`--feedback` remain refused on remote high-trust ask, enhanced mode refuses the default free path (contract rules apply), and all real cross-machine paths (SSH/wrappers/remote profile isolation) are **`stub-verified only`**.
