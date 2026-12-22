# Boundary Gate: sensitive-information teams

Use this gate when a team handles sensitive tasks or includes `#trusted` seats. This page is documentation only: it copies no role or formation table, stores no team or model configuration, builds no CLI or model trust score table, and never grants trust by itself. `hao` remains the base capability; `herdr` is the transport.

## Two-phase gate

1. **Before team formation (human approval)**: complete the boundary questions in the 4-question wizard: which seats are high side and which are low side; whether sensitive data is involved; which pre-approved release cards or slot contract apply; which assets are forbidden (root secrets never enter any `hao` channel). In the confirmation table add planned `#trusted` seats, isolation evidence and unverified items, and the permission level (`synthetic drill` or `real data`). Attach the previewed release cards and slot contract. No resource is created before explicit human confirmation.
2. **After startup (human-verified recheck)**: on the coordinator terminal run `hao doctor --machine <profile> --boundary --json` and require `boundary.state == "valid"` with every technical check `pass`. Confirm each `#trusted` pane label parses against its live role and online presence, and each `#trusted` pane is at least 80 columns wide. Record remaining `unverified` items (OS/profile isolation and CLI log/telemetry policy) for human sign-off. Re-run the check after any seat, machine, account, or UI model switch, and after any marker revocation.
3. **Grant and audit (first grant human; revocation human-only)**: the first `--trusted` grants and every `--untrusted` revocation are done by a human in an unlabeled interactive terminal with `hao name <pane> <name> --role <role> --trusted` or `hao name <pane> <name> --untrusted` (add `--machine <profile>` for remote seats). After the first grant, an active trusted agent (any valid role) may delegate `--trusted` to another online local pane when `hao` verifies the caller's local process chain and target generation evidence; missing, ambiguous, tree-outside, or remote-target evidence fails closed to human confirmation. Grants already committed downstream do not cascade when a granter is revoked, and in-flight grants recheck the caller before the marker write. Audit labels with `hao list --all-machines --project <project> --status --show-trust --json`; successful `--trusted --json` returns `granted_by` (`human` or `agent:<name>`) only after active readback, and writing a grant creates no session-audit record.

`hao doctor --boundary` is read-only: it reads no running pane body, triggers no dispatch, modifies no SSH settings, and installs nothing. Its checks cover profile reachability, trusted labels and presence, width >= 80, `recent-unwrapped` support, egress config validity and expiry, and session audit writability; unprovable isolation conditions stay `unverified`.

## Per-seat human verification

For each high-side seat and the coordinator, the human verifies and records the following; re-verify after login, account, CLI, or UI model changes:

- **Endpoint and account**: host/region, OS account or tenant, and profile ownership; low-side seats share no high-side profile.
- **CLI and terms**: installed CLI version and provider terms (no training on data, retention limits); local and remote history, cache, and log directories with permissions and cleanup policy; telemetry disabled or audited; never record provider model identifiers in `hao`.
- **Tools and shell**: allowed tools, command allowlist, shell profile, mounted directories, and forbidden paths/credentials; high side resolves non-secret references with controlled tools outside `hao`.
- **Login and approval screens**: report only the category of a blocking screen; never transcribe raw prompts, credentials, or sensitive content into team messages.
- **Low-side seats**: no remote herdr profile, SSH private key, SSH agent socket, passwordless hop configuration, or high-side herdr socket; tool allowlist forbids calling local high-side `herdr`.
- **Coordinator**: independent OS identity or equivalent strong isolation for the high-side herdr socket, remote profile, and session-audit write access; `$HAO_EGRESS_CONFIG` is read-only for coordinator and low side.

## Pre-real-data acceptance checklist

Any unchecked item means synthetic-data drills only. The human signs off each item before real sensitive data is allowed.

| # | Item | Release criterion (human-verified) |
|---|---|---|
| 1 | Who can read remote panes | The remote herdr session is accessible only from the high-side isolated account; other low-trust principals on this or other machines cannot run `herdr --machine <profile> pane read`, `agent read`, or `pane rename`. |
| 2 | Low-side agents hold no remote profile | The OS user or sandbox running low-side CLI agents has no remote herdr profile, SSH private key, SSH agent socket, passwordless hop config, and its tool allowlist forbids local high-side `herdr`. |
| 3 | Coordinator isolation | The coordinator runs under a separate OS identity or equivalent strong isolation, exclusively owns the high-side herdr socket, remote profile, and session-audit write permission; `$HAO_EGRESS_CONFIG` is read-only for coordinator and low side. |
| 4 | Logs, cache, telemetry | For every high-side seat and coordinator CLI, the human confirms vendor terms (no training, no unauthorized retention), history/cache permissions and cleanup, and disabled or audited telemetry. |
| 5 | Screen minimization and root secrets | High side resolves non-secret references with controlled tools outside `hao`, never places root secrets in any channel, and prints only distilled plaintext conclusions, not raw dumps. |
| 6 | Width and self-check | Every `#trusted` pane is measured at >= 80 columns; `hao doctor --machine <profile> --boundary --json` reports `boundary.state == "valid"` and all technical checks `pass`. |

## Remote preparation (human only)

Agents never run SSH authentication, `herdr machine add`, `herdr machine reconnect`, or `herdr server stop`. The human completes SSH login/MFA and machine setup, creates a same-named remote workspace with panes of at least 80 columns for high-side seats, grants `#trusted` from an interactive terminal, and runs the self-check. Without a real remote profile these paths are `stub-verified only`; the first real-machine run needs a human watching. Full details and the sanitized issue template are in `<hao-skill-dir>/references/remote.md` and `<hao-skill-dir>/references/boundary.md`.

## Honest isolation disclosure and prohibitions

- **`herdr` v0.9.5 has no pane-level access control**: same-UID or shared-profile low-side agents can bypass `hao` and read a high-side pane directly with `herdr --machine <profile> pane read` or rename it. Remote isolation separates where data is stored, not who can read a remote pane. `herdr` also has no server-issued caller credential or conditional rename, so delegated grants rely on local process-tree anchors and target generation rechecks, not cryptographic proof; a short client-check-to-write race window remains.
- Same-user local processes can forge `HERDR_PANE_ID`, fool `isatty()` with a pseudo-terminal, rename panes, or modify same-UID temporary config/audit files. This gate prevents mistakes and non-interactive untrusted agents, not a malicious same-UID process. Delegated grants widen who can grant: any active trusted seat that passes the local process-binding and target-generation checks (granting only to local online panes; remote targets require human confirmation) may grant later seats; audit and revoke broadly when in doubt.
- **Prohibited**: agents must never self-grant `#trusted`, untrusted agents must never grant it, no agent renames a pane directly to add `-#trusted`, agents never revoke `--untrusted`, and no agent edits approved cards/contracts, reuses a high-side session for a low-side role, or bypasses a refusal through another channel. Approved cards and slot contracts are previewed in the confirmation table and never changed silently.
