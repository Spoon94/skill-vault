# hao README rewrite

> Division: the tech lead writes the spec and accepts; the developer implements. The feature branch, stacked on the feature branch (PR #13) — merge PR #13 first, then merge this branch. Only `hao/README.md` changes.

## Why rewrite

The user noted "the README has not been optimized". The current state is a patched old operations manual:

- **Positioning is still old**: the opening talks about "missing task-level wait, names lost on restart, hard to pick short names", without mentioning tiered collaboration, roles, or workflows.
- **The directory tree is wrong**: it says `scripts/hao` is a single file and omits `scripts/waiting.py`.
- **Structure follows old tools**: the role catalog table is wedged between the command table and "short aliases"; the "short aliases" and "wait modes" rows hang under the "role catalog" heading.
- **"30-second quick start" teaches the old flow**: name → dispatch → restore, with no example of dispatching by role or tier.
- **None of the pitfalls from this round made it into the README** (they are scattered in SKILL.md, workflow.md, protocol.md).
- **"Key conventions" is a long stretch of old operational detail**, not reorganized for new users.

Goal: a newcomer or agent can start tiered collaboration after reading the README; every sentence matches the CLI and code.

## New structure (in this order)

1. **Title and positioning** (one paragraph, 3–5 sentences). `hao` is a CLI for tiered multi-agent collaboration on herdr; herdr is only transport. Three things: role catalog (27 tiered roles), tier-based dispatch (brief and default output limit tighten with tier; expensive models are used only for the hardest work), and task-level waiting (waiting for "this task to finish", not "the peer to be idle"). Briefly cover naming/role naming and restore as secondary capabilities.
2. **Prerequisites**. Keep the existing 6 items, tightened wording.
3. **30-second quick start: dispatch by role**.
   - `doctor` self-check → `name <pane> <name> --role reviewer` → `ask <pane> "…" --wait`; note the returned `role` / `tier` / `max_lines` in the comment.
   - Long tasks: `--wake "$HERDR_PANE_ID"`; after waking, fetch the result with the command in the notification.
   - After restart, `restore --dry-run` / `restore`.
   - A minimal three-tier collaboration example (plan → decompose → implement → initial review → final review, one command per step), pointing to `references/workflow.md`.
4. **Command surface**. Keep the table and list all arguments for every command. Put the short-alias line after the table.
5. **Role catalog**. Five group tables; role names 7–20 characters; naming decoupled from role; adding a role requires only one row in `references/roles.md`.
6. **Dispatch by tier**. One table: `top` gets a compact brief, default output ≤15 lines; `mid` and `low` share the full brief, `mid` ≤40 lines, `low` unlimited; a target with no role behaves as `low`. `--max-lines` overrides (`0` unlimited, negative exits 2).
7. **Waiting and results**.
   - Completion evidence: ledger `done`, or the sentinel `HAO_DONE <token>` on the peer's screen.
   - Reply payload priority: `summary` (peer ran `hao done --summary`) → result file (file mode, read into `tail` and deleted) → `tail` (extracted from peer screen).
   - Small table of `wait` return fields: `status`, `summary`, `tail`, `last_line`, `tail_note`, `matched_line`, `result_path`, `result_consumed`, `role`, `tier`, `max_lines`, `target_cols`.
   - One line per mode, stating when to use it: `sentinel` (default); `lifecycle` (activity gate based on the peer's state sequence; waits up to 10 seconds for the peer to settle before dispatch); `file` (peer writes the result to a file; returned inline in `tail`, then the file is deleted).
   - Timeout: default 1800 seconds; the exit 4 error includes `agent_status` and a next-step hint.
8. **Things to know before dispatching**. One to two lines each:
   - The peer's input box must be empty; otherwise unsubmitted text is submitted together or discarded.
   - Give low-tier roles a short `--timeout`; when the peer finishes work but sends no completion signal, `wait` returns only on timeout.
   - Weak models may not call `hao done`; `summary` may be empty, in which case use `tail` / `last_line`.
   - Use `--text-only` for peers that need approval or cannot access hao.
   - When `ask --wait` returns, the peer may still be working for a second or two; dispatching the next task in default mode immediately is fine.
   - Do not omit `--timeout` when polling for a long time.
9. **Naming and restore**. Name rules, label format `hao-<name>-<role>`, zero registry, `--role ""` clears role, non-role segments of old labels are preserved verbatim, `restore`.
10. **Control commands**. Difference between `cancel` / `abort` / `stop`, one line each.
11. **Output contract and exit codes**. Keep existing content.
12. **Directory layout**. Fix: list `scripts/waiting.py`, explain it is the wait kernel merged into `hao`'s namespace at load time, not a separate module; also list each of the five files under `references/` with one sentence.
13. **Tests**. Keep existing content (numbers match current state).
14. **Upgrading from older versions**. Keep, move later.
15. **Design docs and sources**. Keep.

Now in "Key conventions", keep one conclusion each for ledger details (when cancelled records are reclaimed, how stale running records are judged), pointing details to `references/protocol.md`; keep the ledger location item (check against `ledger.py`'s `state_dir()`: `HAO_STATE_DIR` overrides; on Linux use `XDG_RUNTIME_DIR` if set; otherwise `hao-<uid>/tasks` under the system temp directory). Fold the "wait modes" line into section 7.

## Hard requirements

- **Match the real CLI surface**: every public flag and optional positional argument of `build_parser()` must appear in the README **on the line for its command** (`tests/hao/test_phase_d9.py` doc guard checks all flags; the tech lead also checks each command's own line during acceptance). Check every fact against code, not memory.
- Every command in README code blocks must be accepted by the parser (the tech lead checks each with `build_parser().parse_args()`).
- Do not repeat content already in `SKILL.md` and `references/`; link to it.
- Change only `hao/README.md`; do not change code, tests, or other docs.
- All-Chinese body; commands, flags, and field names stay verbatim; keep total length within 200 lines.
- Commit message: `docs(hao): rewrite the README around tiered collaboration`.

## Acceptance (the tech lead)

- Documentation guard passes; check flags and optional positional arguments line by line per command; verify every code-block command with the parser.
- Read through once against the 15 sections above; spot-check 10 facts against code.
- Unit tests in both modes and the integration smoke test are unaffected (README only).
