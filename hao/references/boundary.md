# hao information boundary

Authoritative specification for the `#trusted` marker, boundary routing, fused egress, integrity frames, audit, and honest limits. Commands below use `hao` as shorthand for `python3 <skill-dir>/scripts/hao`.

## Labels, trust, and authorization

- A trusted pane carries a third label segment: `hao-<name>-<role>-#trusted` (agent name stays `<name>`). Without `-#trusted`, a pane is untrusted. Always single-quote a complete label in shell commands, for example `'hao-raven-analyst-#trusted'`; in Python use a string literal.
- Dual-branch parsing is the only entry point: no `#` uses the historical `^hao-([a-z]{4,6})(?:-([a-z0-9][a-z0-9-]{0,19}))?$`; with `#` requires strict `hao-([a-z]{4,6})-([a-z]{7,20})-#trusted` and a role from `references/roles.md`.
- `trust_marker` is `"trusted"` only when parsing succeeds and live `presence == "online"`; otherwise the pane fails closed as untrusted. `trust_state` is one of `active`, `absent`, `unadopted`, `stale`, `invalid`. Trust is recomputed from live pane data on every protected operation (no cache). `$HAO_EGRESS_CONFIG` and the audit file never grant trust.
- Only a trusted pane with role `techlead` or `orchestrator` is a coordinator. Any other valid role with `-#trusted` is a trusted handler; it gains no coordinator permissions and its tier does not change.
- Grant or revoke only through `hao name`: `hao name <pane> <name> --role <role> --trusted [--machine <profile>]`, `hao name <pane> <name> --untrusted [--machine <profile>]`. The flags are mutually exclusive (exit 2). Granting requires an unlabeled interactive human terminal (no managed agent pane, TTY stdin/stderr, confirmation at `/dev/tty`); a remote grant also requires pane width >= 80 columns. Agents must never grant `--trusted` or rename a pane to inject `-#trusted`.
- An active trusted pane cannot be renamed, re-roled, cleared, or included in a formation batch until `--untrusted`. `formation` never grants trust and rejects the whole batch on any `#` label. `restore` strips the marker first from every trusted pane in range (online and unadopted) and never restores trust; humans re-verify and re-grant explicitly.
- The gate prevents mistakes and non-interactive impersonation only. Humans audit labels with `hao list --all-machines --status --show-trust --json` and `hao status <pane> --show-trust --json`.

## Route matrix

| Caller \ receiver | Untrusted pane | Trusted coordinator | Trusted handler |
|---|---|---|---|
| Untrusted pane | ordinary `ask`/`say`/`wait` unchanged | ordinary `say`/`ask` request only; no protected reads | denied (`E_ROUTE_DENIED`), `--as-human` included |
| Trusted coordinator | boundary session: plain `ask`/`say`/`--wake` and `sensitive` denied; only `release` or `ask --card` | peer coordinator `sensitive` `ask`/`wait`; no `say`/`--wake` | approved `sensitive` `ask`/`wait` only |
| Trusted handler | denied (`E_ROUTE_DENIED`) | protected completion channel only; no proactive `say` | denied (`E_ROUTE_DENIED`) |
| Unlabeled terminal | ordinary compatibility | ordinary request; `sensitive` needs `--as-human --wait` on a real TTY | denied by default; only explicit `--as-human --wait` on a real TTY |

- `--classification ordinary|sensitive` is required when a dispatch involves a `#trusted` pane; otherwise exit 11 (`E_CLASSIFICATION_REQUIRED`).
- Every `ask`/`say` checks both endpoints. A trusted coordinator or trusted handler sending a bare dispatch (no `--classification`) to an untrusted pane exits 11 (`E_CARD_REQUIRED` for a coordinator `ask`; `E_ROUTE_DENIED` for coordinator `say` and any trusted-handler dispatch) with zero send, zero cancellation of an existing task, and no result file. In an ordinary session (no `$HAO_EGRESS_CONFIG` and no protected ledger), endpoint metadata failures keep baseline handling: local pane-label or agent-name targets reuse the local `pane list` response, a direct pane id keeps its existing target `pane get` (`ask`) and one caller `pane get <HERDR_PANE_ID>` when set (`ask`/`say`), and direct pane-id `say` without `HERDR_PANE_ID` performs no target read. In a boundary session (config or protected ledger, including remote `--machine` targets), missing, malformed, or unverified caller metadata fails closed (`E_CALLER_UNKNOWN`) and missing, malformed, or unverified target metadata fails closed (`E_TRUST_BINDING`); a direct pane-id `ask`/`say` without a caller pane reads the target label once, and a `#trusted` target is routed or rejected (bare `say` included; `sensitive` requires `--as-human --wait`). One caller `pane get <HERDR_PANE_ID>` is performed when the caller label is not in a local pane-list result (direct target, remote target, or missing caller row).
- `sensitive` dispatch accepts no free text: only an approved `--intent` and a non-secret `--ref` from `high_side_inputs` in `$HAO_EGRESS_CONFIG`. Root secrets (keys, tokens, private keys, credentials, credential URLs) never enter any channel, including high-side replies and egress cards.
- `--as-human --wait` is only for an unlabeled interactive terminal; a labeled agent cannot escalate with it. Standalone `wait --as-human` is refused. `--as-human` does not bypass any scan or policy check, and no flag or environment variable disables scanning.
- Management commands (`cancel`, `abort`, `stop`, `clean`, `status`, `list`) hide or refuse protected tasks for untrusted callers; `done --summary` and arbitrary `result --file` reads are refused for protected tasks.
- Ordinary `result` files, legacy ledger summaries, and screen tails are scanned for Tier-1 root secrets before any text or JSON output; a hit exits 11 (`E_OUTPUT_LEAK`) with no content echo and no result consumption.

## Exit 11 and fixed error codes

Policy refusals exit `11` and print one fixed JSON object: `{"ok":false,"error":"policy_blocked","exit":11,"error_code":"E_..."}`. Card rejections may add safe `field` and `rule_id` tokens. Output never echoes raw input, matched fragments, secrets, paths, or scanner details. Connection and machine failures keep exit `7`/`8`; busy conflicts keep exit `6`; pure usage errors keep exit `2` and never echo extra arguments.

Error codes: `E_ROUTE_DENIED`, `E_CALLER_UNKNOWN`, `E_TRUST_AUTHORITY`, `E_TRUST_BINDING`, `E_CLASSIFICATION_REQUIRED`, `E_CHANNEL_DENIED`, `E_REMOTE_FRAME`, `E_SECRET_REF_ONLY`, `E_OUTPUT_LEAK`, `E_AUDIT_UNAVAILABLE`, `E_RELEASE_POLICY`, `E_RELEASE_CHOICE`, `E_RELEASE_SCAN`, `E_RELEASE_STATE`, `E_CARD_REQUIRED`, `E_CONTRACT_INVALID`, `E_CARD_SCHEMA`, `E_CONTRACT_SCOPE`, `E_CARD_LIMIT`, `E_BAD_CHARS`, `E_CONTRACT_DENY_TERM`, `E_RAW_VALUE_DENIED`, `E_BUDGET_EXHAUSTED`.

## Fused egress: shared foundation

- The session-temporary JSON file at `$HAO_EGRESS_CONFIG` must be a regular file with mode 0600 in a mode 0700 directory, strict UTF-8 JSON, not expired, with `schema_version`, `revision`, `contract_id`, `expires_at`, `allowed_recipients`, `deny_terms`, `high_side_inputs`, `release_tickets`, and `slot_contract` (including `recipient_scopes`). Missing, malformed, expired, or wrong-permission config rejects `E_CONTRACT_INVALID`.
- After activation, a revision may only shorten `expires_at` and withdraw release tickets (leaving slot tombstones); it cannot add or edit tickets or change other fields. Session quota never resets across exits, threads, or revisions.
- Both exits use the same final payload guard `check_final_egress_payload` at the last point before delivery: Tier-1 root secrets, Tier-2 PII, and shared `deny_terms` under NFKC lowercase plus whitespace/punctuation-compacted views. Any hit exits 11 with zero transport and zero echo. `deny_terms` is scanned only on the actual card body; the fixed prompt wrapper and random `[TASK <sid12>]`/token get structural checks plus a Tier-1 root-secret scan with no skip, while PII and deny terms are scanned only on the card body.
- An approved recipient name must resolve to exactly one low-side seat across the local machine and every enabled profile; same-name seats on multiple machines reject (`exit 6`) instead of picking the first match.

## Exit A: `hao release <ticket> [choice] [--json]`

- Delivers a pre-approved fixed body or one approved branch verbatim. Bodies are 1-768 ASCII bytes, 1-8 lines, printable ASCII plus LF only; protocol markers, URLs, absolute paths, code fences, CR, tabs, and padding reject.
- Tickets bind `id`, `recipient` (in `allowed_recipients`), `group`, and sequential per-recipient `slot` (1-32). Each group allows at most one branch card across all low-side members; its branch quota is consumed once per session. Missing or wrong choice rejects `E_RELEASE_CHOICE`.
- A `fcntl` critical section atomically reserves the ticket and group quota. A busy recipient never has its old task auto-cancelled (exit 6). A transport timeout or failure marks delivery `unknown` and keeps quota occupied; never resend automatically.
- A guide ticket (`guide_for` pointing to the prior same-recipient, same-group ticket in the directly adjacent slot, no chaining) opens only when the original task's exact normalized reply is the single line `NEED_PUBLIC_GUIDE`. Any other reply skips the guide slot.
- Success JSON includes `token`, `shortid`, `next`, `role`, `tier`, `max_lines`, and `mode`.

## Exit B: `hao ask <target> --classification ordinary --card <task|explain>`

- Required slots are `task`: `scope`, `goal`, `target_files`, `constraints`, `fixture`; and `explain`: `scope`, `symptom`, `root_cause_class`, `mechanism`, `expected_fix`. `scope` is mandatory. Fields come from repeated `-f key=value` or `--card-stdin` (`key: value` lines); `--thread <id>` continues an earlier release. Positional text in card mode is exit 2 and is never echoed.
- Validation runs eight layers: recipient binding; exact template/key schema (no duplicate/unknown/missing keys); `scope` in `allowed_scopes`, disjoint from release groups, and the pair in `recipient_scopes[target]`; root-cause enum, normalized relative `target_files` under `allowed_paths`, and `SYNTHETIC:` fixture; length/character limits (NFKC, no controls, zero-width, or bidi); no raw numbers/URLs/IPs/domains/emails/paths unless whitelisted; follow-up budget; canonical rerender from validated values only; then the shared final payload guard.
- Rendered header: `[EGRESS CARD | type=<task|explain> | scope=<scope> | release=<id> | contract=<id> | followups_left=<n>]`. Raw input is discarded after validation. Success JSON adds `card_type`, `scope`, `release_id`, `contract_id`, `followups_used`, and `followups_left`.
- Follow-up and release counts are held in the session ledger and never reset by switching exit, switching `--thread`, or updating config revision. Exhausted budget rejects `E_BUDGET_EXHAUSTED`.

## Remote frames, audit, and self-check

- Protected dispatch and reads require a live `#trusted` pane with width >= 80 columns; `< 80` or unknown width exits 11 (`E_CHANNEL_DENIED`) with no narrow-pane file fallback. Reads verify coordinates from `pane get` JSON (`pane_id` equals the target; `workspace_id` is non-empty and equals the task record) and collect body text as plain text from `pane read <pane> --source recent-unwrapped` (herdr v0.9.5 returns plain text to non-TTY callers): start with 200 lines; only when the returned line count reaches the limit and extraction fails with a recoverable truncation/frame rule, re-check width and target binding, then allow one bounded expansion to 400 lines. Empty output, a stdout `{"error": ...}` object, coordinate mismatch, or extraction failure rejects; raw stdout fallback other than the verified frame is forbidden. Before claiming a protected result and again before delivery, the reader re-checks the ledger: current caller pane equals `caller_pane` (or the same human `--as-human --wait` invocation), the caller is still an active trusted coordinator (marker removal during the wait rejects), `expires_at` has not passed, and the target is an adopted named online `#trusted` pane. `blocked` or `unknown` targets reject without reading or delivering a cached candidate.
- The trusted sender emits one integrity plaintext frame after the non-sensitive echo boundary `[TASK <sid12>]` ... `--- TASK END ---`: `<<<HAO-B <sid12> <lines> <bytes> <crc32hex8>>>`, the LF-normalized UTF-8 body (1-16384 bytes), `<<<HAO-E <sid12>>>`, then `HAO_DONE hao-<16hex>`. The reader recomputes lines, bytes, and CRC32 and requires exactly one matching frame. Every frame line (header, body, tail, sentinel) is normalized in order: strip trailing horizontal whitespace; remove one trailing `TUI_BOX_CHARS = "│┃║▕▎▏"` character if present; strip trailing horizontal whitespace again; then require and remove the shared left gutter (the header line's leading horizontal whitespace, or a single left box-border prefix). Every frame line must carry the same gutter or the frame rejects. Normalized body lines are joined with LF and checked against `lines`/`bytes`/`crc32hex8`; indentation after the gutter is preserved. Protocol lines must fullmatch strictly after normalization, so any other trailing characters reject. Missing/ambiguous frames, bad `sid12`, token mismatch, width drop, or a Tier-1 hit reject with `E_REMOTE_FRAME` / `E_OUTPUT_LEAK` / `E_TRUST_BINDING`, zero body echo, and no auto redispatch; unreachable machines remain exit 7/8. CRC32 detects accidental loss or corruption only; it does not authenticate the author.
- The high-side sensitive prompt allows only a local read-only Python stdin helper to compute `<lines> <bytes> <crc32hex8>` from the exact body. `hao` does not put the body in its own command arguments or temporary files; the helper reads stdin and prints only the triple, never `<<<HAO-B`/`<<<HAO-E` (avoiding duplicate frames in the echo region). What the enclosing shell or tool records or stores (its command history, transcript, or temporary storage, including the heredoc wrapper) is outside this guarantee. The prompt forbids `hao done` and every `herdr` command; only the final reply may contain the single complete frame and sentinel.
- The session audit is an append-only mode 0600 file in a mode 0700 session temporary state directory. Each record has exactly six fields: `ts`, `policy_version`, `route_class`, `action`, `decision`, `reason_code`. Intent is fsynced before transport; failure exits 11 (`E_AUDIT_UNAVAILABLE`) with zero send. A failed post-send record keeps the intent open and blocks retries. No body, length, hash, CRC, token, or model name is stored.
- `hao doctor [--machine <profile>] --boundary [--json]` is a read-only self-check: it reads no pane body and dispatches nothing. Its incremental `boundary` object contains `state` (`inactive`/`valid`/`blocked`), `scope` (`hao_only_remote_disk_isolated_not_pane_acl`), `trusted_pane_count`, and `checks` with status `pass`/`fail`/`unverified` for profile reachability, trusted labels and presence, width >= 80, `recent-unwrapped` support, egress config, session audit writability, and OS/profile isolation (always `unverified`). Existing `ok` and exit semantics stay unchanged.
- Cross-machine paths are `stub-verified only` until exercised on a real remote profile; see `references/remote.md` for preparation and the pre-real-data acceptance checklist.

## Ordinary round trips

Measured against `origin/main` on a local 120-column fixture in an ordinary session (no `$HAO_EGRESS_CONFIG`, no protected ledger) with `HERDR_PANE_ID` set to an untrusted low-side caller pane; successful outputs and exit codes are unchanged. Remote rows include the existing `machine status` preflight.

| Case | origin/main | current | Extra read-only `pane get` and reason |
|---|---:|---:|---|
| `ask`, direct pane id | 4 | 5 | one caller `pane get <HERDR_PANE_ID>`: a direct pane id has no local pane-list result for the sender check (the target `pane get` already existed) |
| `say`, direct pane id | 1 | 3 | target `pane get` for the target label plus caller `pane get <HERDR_PANE_ID>` for the sender check |
| `ask` / `say`, local pane label | 5 / 2 | 5 / 2 | none: caller label is reused from the same local `pane list` response |
| `ask` / `say`, local agent name | 6 / 3 | 6 / 3 | none: same local `pane list` response |
| `ask` / `say`, remote `--machine` pane label | 6 / 3 | 7 / 4 | one local caller `pane get`: the remote `pane list` cannot provide the local caller label |
| `ask` / `say`, remote `--machine` agent name | 7 / 4 | 8 / 5 | same local caller `pane get` (plus the existing remote `agent list`) |
| `wait` / `done` / `result` on a legacy record without `target_label` | 0 each | 1 each | one `pane get <target>` to read the live label and decide whether the record is protected |
| same commands on a new record with `target_label` | 0 each | 0 each | none |
| `cancel` running legacy record | 1 | 1 | none |
| `list --status` / `status <target>` | 2 / 2 | 2 / 2 | none |

With `HERDR_PANE_ID` unset (human terminal) in an ordinary session: direct pane id `ask` stays 4 (`4->4`), direct pane id `say` stays 1 (`1->1`, no target read), and label/agent-name targets stay `ask` `5->5` and `say` `2->2`. In an active boundary session (config or protected ledger), a direct pane-id `ask`/`say` without a caller pane reads the target label once (`ask` already did; `say` `1->2`) before routing.

## Honest limits

- In an ordinary session (no `$HAO_EGRESS_CONFIG` and no protected ledger), a same-user agent can reach a trusted pane with an ordinary `say` by unsetting `HERDR_PANE_ID` and using a direct pane id; `hao` does not block it. This is the same class as same-UID direct `herdr`; rely on environment isolation and Boundary Gate disclosure.
- `herdr` v0.9.5 has no per-pane access control by caller pane, role, or label. With a shared remote profile, a low-side agent can bypass `hao` and read a high-side pane directly with `herdr --machine <profile> pane read` or rename it. Remote isolation separates where data is stored, not who can read a remote pane. Real sensitive data requires the OS/profile isolation checklist in `references/remote.md`.
- Same-user local processes can bypass `hao` with direct `herdr pane rename`, forged `HERDR_PANE_ID`, a pseudo-terminal that fools `isatty()`, or by editing same-UID temporary config or audit files.
- A compromised high-side or coordinator can still use unseen synonyms, steganography, covert timing, or a direct channel outside `hao`.
- Binary release cards and limited follow-ups do not eliminate 1-2 bit inference, physical timing, absence signals, or cross-session correlation.
- `hao` does not control third-party CLI or model provider logs, local session history, caches, telemetry, terminal recordings, or old clients.
