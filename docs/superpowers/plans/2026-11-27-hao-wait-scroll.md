# hao wait causes the commanded agent's UI to scroll: fix plan

> Division: the tech lead designs and verifies; the developer implements. The feature branch (based on main 00da06b, after PR #10 merged).
> Requirement (user's words): **keep all existing functionality working while fixing this pi bug.**

## Problem

After dispatching work with hao, the commanded agent's herdr pane (pi and other TUI agents) keeps scrolling up and down until `hao wait` ends. User captured the scene: a `hao wait` that forgot `--timeout` (default 1800s) polls and reads the peer pane every second, making the peer's UI jump continuously.

## Reproduction evidence (the tech lead, live test, 2026-11-27)

One-shot pi instance: first finish a short task (leaving an old `HAO_DONE` on screen), then asynchronously dispatch `sleep 120` to keep it working, followed by `hao wait <pane> --token <B>` (without `--timeout`):

- Sampled pi's visible viewport 90 times at 0.5s intervals (45s): **89 times** the top body line changed to different historical content (continuous scrolling).
- Control without wait: 6 samples, only 1 change.
- **done-state pi**: reads with any `--lines` (15/30/45/80/200) do not flip the screen (0 changes).
- **working but static pi (during sleep, no output)**: `agent get`, `agent wait`, `read --lines 200/30`, and `wait-output` do not flip the screen (0 changes).
- Conclusion: **scrolling happens while the peer is actively outputting (TUI rendering)**; herdr's `pane read` / `pane wait-output` interfere with TUI rendering as they collect content and flip the viewport to different positions; done/static states do not scroll.

## Mechanism: high-frequency pane content reads in the wait loop

`_wait_sentinel` in `hao/scripts/hao`:

- **fast path (first ~30s)**: each round runs `agent get` + `pane wait-output --regex … --timeout 1000`; after the W2 fix, if wait-output matches a **different task's** sentinel (stale), the same round re-scans with `pane read --lines 200`. While working with an old sentinel on screen, every second does wait-output + read 200.
- **backstop (>30s)**: when the peer is idle/done, `agent wait` returns immediately, followed by `pane read --lines 200` + `sleep 0.5`, i.e. a large read every 0.5s.

`pane read` / `pane wait-output` flip the screen while the peer is actively outputting, so the peer's UI scrolls continuously. `_wait_lifecycle`'s backstop has the same read 200.

## Fix

Principle: **while the peer is working (actively outputting), reduce pane content reads to a low-frequency fallback and rely on state changes through `agent get` / `agent wait` (which do not read pane content); after the peer state stabilizes, resume normal scanning.** Do not change the sentinel matcher, completion judgment semantics, or JSON/exit-code contracts.

### Changes

1. **Route the fast path by state** (`_wait_sentinel`):
   - `last_status == "working"`: this round does **not** run `pane wait-output` or the stale `read 200`. Instead use `agent wait --until idle --until done --until blocked --timeout 2000` to wait for a state change (no pane content read, no screen flip), keeping each round's ledger/heartbeat checks. Only when at least `WORKING_SCAN_INTERVAL` (default **10s**) has passed since the last pane scan, do one fallback pane scan (wait-output; if stale, then read 200), preventing missed detection when the peer stays working but already printed the sentinel.
   - `last_status != "working"` (idle/done/blocked/unknown): keep current behavior (wait-output + stale rescan), ensuring the sentinel is read immediately after the peer settles.
   - Record a `last_pane_scan` timestamp for fallback throttling; `_confirm_sentinel`, `_finish_sentinel`, W1's herdr timeout handling, and W2's stale determination logic are unchanged.
2. **Backstop throttling**: in `_wait_sentinel` and `_wait_lifecycle`, when the peer has settled (idle/done), change `time.sleep(0.5)` after `pane read --lines 200` to `time.sleep(2)` (the gap after a read with no hit), avoiding large reads every 0.5s even after settling.
3. Centralize constants: add `WORKING_SCAN_INTERVAL = 10` and `SETTLED_SCAN_INTERVAL = 2` for easy tuning and testing.

### Why this fixes scrolling while preserving functionality

- While the peer is actively outputting, `agent wait` (no screen flip) occupies nearly all wait time, and pane scans drop to once per 10s → scrolling drops from every 0.5s to every 10s, essentially invisible to the eye.
- After the peer prints the sentinel, its state turns idle/done, routing to the non-working branch with immediate normal scanning, so sentinel detection is not delayed; even if the peer stays working, the 10s fallback scan still detects it within ~10s.
- The sentinel matcher, `tail` extraction, ledger/wakeup, exit codes, and JSON fields are all unchanged.

## Acceptance

1. **Unit tests**: pass in both normal and herdr-unreachable modes (a herdr stub on PATH that does `exit 1`); integration smoke test passes. Added/adjusted tests: while working, fast path does not call `pane wait-output` (stub counting), fallback scan triggers per `WORKING_SCAN_INTERVAL`; non-working branch behavior unchanged. All test modules keep the offline guard.
2. **Live (the tech lead)**: one-shot pi, first complete a short task leaving an old sentinel, then dispatch `sleep 120` to make it working, run `hao wait` without `--timeout`; viewport scroll changes in 45s sampling **< 5** (89 before the fix).
3. **Functional regression (the tech lead)**: on a live machine dispatch one ordinary task (short) and one long task (sleep 75), both complete normally and return results (sentinel or ledger); with two consecutive `--text-only` tasks, the second still returns promptly.
4. After acceptance, the tech lead opens the PR and **does not merge** (the user merges).

## Constraints

- Do not change `_token_matches`, `_join_wrapped_sentinels`, `_confirm_sentinel`, `SENTINEL_RE`, `_PREFIX_LINE_RE`, `_HEX_CONT_RE`.
- Tests do not start real agents or send keystrokes (use stubs and a temporary `HAO_STATE_DIR`); the tech lead runs live acceptance with one-shot instances.
- `pkill -f` / `killall` are forbidden; hao stays inside the skill directory; do not change other projects.
