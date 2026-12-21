# herdr-agent-ops zero-residue ledger (Z1–Z6)

> User requirement (2026-11-24): "It needs cleanup after use; this needs changing — can it avoid files?"
> Design conclusion: avoiding files entirely is infeasible (`ask` / peer `done` / `wait` are three independent short-lived processes, often across agents), but **zero residue** is achievable — do not create until needed, delete after use, reclaim when empty, and never write to the user's home directory.

## Current problems

- Ledger is fixed at `~/.local/state/hao/tasks/`, left in the user's home directory
- After all tasks are cleared, the directory and `.cleanup.lock` still exist
- Read-only commands such as `doctor` create `.cleanup.lock`
- Terminal records are kept for 24h by default even after results have already been consumed

## Design

### Z1 Location: system temp directory
- Use `HAO_STATE_DIR` if set (also used for test isolation, replacing the existing `XDG_STATE_HOME`).
- Otherwise: on Linux with `XDG_RUNTIME_DIR` set → `$XDG_RUNTIME_DIR/hao/tasks` (tmpfs, disappears with the login session); all other cases → `tempfile.gettempdir()/hao-<uid>/tasks` (on macOS, the per-user `$TMPDIR`, cleaned periodically by the system; fallback `/tmp`).
- Directory permissions 0700. The ledger is runtime state; disappearing after restart/logout is expected (tasks themselves do not survive a herdr restart either).

### Z2 Do not create until needed
- `status` / `list` / `doctor` / `restore` / `suggest` / `name` / `clear` / `clean --dry-run`, and `wait` / `cancel` / `result` / `done` for a nonexistent task: **create no files or directories**.
- Only `ask` dispatch and heartbeats/writes to existing records touch disk.

### Z3 Delete after use
- When `wait` receives done (sentinel / lifecycle): the return body already carries `summary` / `matched_line`, and its record and lock file are deleted immediately.
- When `wait` receives cancelled (rc=10): delete that tombstone and its lock file (the waiter already knows).
- File-mode done: keep the record and result file until `hao result <sid>` finishes reading (then delete record, lock, and result directory).
- `cancel` / `abort` leave a tombstone until observed by a `wait` (→ deleted) or cleaned by TTL; a late `hao done` during this window still returns rc=6.
- Two waiters waiting on the same task: the first to consume deletes the record, and the second gets rc=3 "task record already consumed". Document this as a limitation.

### Z4 Reclaim when empty
- After any deletion, run tidy: reclaim orphan lock files and orphan result directories; if `tasks/` has no records, delete `.cleanup.lock`, `tasks/`, and its empty parent directory `hao/`. **No directory remains after all tasks finish.**
- Cleanup no longer uses a `.cleanup.lock` file: lock the `tasks` directory itself with `open` + `fcntl.flock`.
- Per-record lock `<sid>.json.lock` is deleted together with the record.

### Z5 TTL backstop
- Unclaimed terminal records and orphan running records are still cleaned by TTL (default 24h, tunable via `hao clean --ttl`); periodic system cleanup of temp directories is the final backstop.
- `doctor` also runs TTL cleanup and tidy, and **creates no** directory when there is no state at all.

### Z6 Peer does not take a wrong path
- Commands embedded in the prompt for the peer carry the caller's ledger directory: `HAO_STATE_DIR="<dir>" "<python>" "<skill>/scripts/hao" done …`, so even with different environment variables, the peer writes to the same place the caller reads.

## Docs and tests

- README / SKILL.md / protocol.md: remove statements about `~/.local/state/hao/tasks/`; replace with "runtime temporary state: exists in the system temp directory only while tasks exist; deleted on consume and the directory disappears with it; override with `HAO_STATE_DIR`".
- Tests: switch all to `HAO_STATE_DIR` isolation. Add: read-only commands create nothing (no new entries under the parent directory after running); consume deletes immediately; cancelled record deleted after observation; file mode deleted by `result`; empty directory disappears together with parent; orphan lock reclamation; the three fallbacks of location resolution; peer commands carry `HAO_STATE_DIR`.
- Integration smoke test also isolates with `HAO_STATE_DIR`.

## Acceptance (Claude)

1. In a fresh environment, run `doctor` / `status` / `list` / `restore --dry-run` / `suggest` in sequence → no `hao*` exists under the temp directory.
2. A real task `ask --wait` completes → record and directory all disappear.
3. Async task + `wait` consumes result → same as above; after `cancel`, a `wait` observes rc=10 → disappears.
4. `~/.local/state/hao/` is no longer created.

---

# Addendum (C1–C2): cancel tells the peer the truth about still running

## Symptom

`hao cancel` only voids the ledger and does not touch the peer (by design), but its output does not say so. In a live test, the caller cancelled and assumed the peer stopped, while the peer (forge) continued and finished two long tasks. Worse, Z3 deleted the tombstone as soon as a waiter observed cancelled, so following the hint to run `abort --interrupt` returned rc=3 and could no longer stop the peer.

## Fix

### C1 cancel / abort output tells the truth
- `hao cancel <sid>` and `hao abort <sid>` without `--interrupt`: JSON output adds `peer_running` (whether the target agent is working at cancel time); when true, adds `next`: `"<HAO_CMD> abort <sid> --interrupt"` (same convention as `ask`'s `next` field), and stderr prints one line with the same hint. Text mode prints the same hint.
- Docs (README command surface, protocol.md) state clearly: `cancel` only stops waiting for the result; the peer keeps running; to stop the peer use `abort --interrupt`.

### C2 Retention rule for cancelled records
- A cancelled tombstone is **no longer** deleted immediately when a waiter observes cancelled. Retain until any of:
  (a) `abort --interrupt` finishes → delete;
  (b) a later tidy finds the target agent is no longer working → delete;
  (c) more than 1 hour after cancellation → delete;
  (d) `hao clean`.
- tidy runs only in state-changing commands plus `doctor` / `clean`; read-only commands do not delete.
- The "delete on consume" rule for done records is unchanged; the directory still disappears when no records remain.

## Tests
- cancel: target working → `peer_running: true` and `next` contains `abort … --interrupt`, stderr has the hint; target idle → `peer_running: false` with no `next`; no target → no `next`.
- Retention rule: cancel → waiter gets rc=10 → tombstone remains → `abort --interrupt` succeeds → tombstone and directory disappear; after cancel, target no longer working → next tidy deletes; cancellation over 1 hour ago → `clean` deletes.

## Process constraints (for implementers)
- Tests that need a "working agent" always use a stub; never dispatch long tasks to any real agent.
- **Never use `pkill -f`, `killall`, or similar name/pattern process termination** (on 2026-11-24, `pkill -f 'herdr-agent-ops/scripts/hao'` killed background `hao wait` processes of other sessions); only kill processes you started, by PID.
