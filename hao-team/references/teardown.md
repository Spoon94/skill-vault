# Dissolve, adjust, and worktree cleanup

This page is read-only inventory; no resources are changed by default. **Close resources only after user confirmation**; without explicit consent, stop at the list.

## Conservative ownership with zero snapshots

- Panes are recognized only by the `hao-` protocol label. Three vetoes: an ordinary pane without a `hao-` label, the caller's own `$HERDR_PANE_ID`, or a pane that is `working`/`blocked` or has an in-flight task without permission to interrupt.
- The tab must not be the caller's own tab, and `pane list` must verify 0 ordinary panes mixed in.
- The workspace must be verified empty by `tab list`, with a second confirmation.
- If full-machine inventory reports `unreachable`, stop and restore connectivity before deciding ownership.
- Never add `workspace close --group`; it must not appear inside the fence either.

## Dissolve list template

| Machine/type | workspace/path | tab/branch and checks | pane | name/role | status/in-flight/clean and pushed | Planned action |
|---|---|---|---|---|---|---|
| `local` / pane | `w1` | `w1:t1` / no mixed panes | `w1:p1` | `<name>` / `developer` | `idle` / none / clean and pushed | `hao clear <pane>` + `pane close` |
| `local` / tab | `w1` | `w1:t1` / managed only | — | — | empty | `tab close` |
| `local` / worktree | `<path>` | `<branch>` / PR merged | — | — | clean, nothing unpushed | `worktree remove` + `branch -d` |

## 7-step teardown

1. **Read-only inventory**: `hao list --all-machines --project <project> --status --json` (when tab fields are needed also run local `hao list --tabs --json`), `herdr tab list`, `herdr pane list`, `hao status <pane> --json`, `git worktree list --porcelain`, `git status --porcelain`, and check for unpushed commits. Criterion: every row in the list has a real source.
2. **Produce list and wait for consent**: list per the table above and wait for explicit user consent. Criterion: rows without consent are not touched.
3. **Stop in-flight work**: `hao abort <shortid> --interrupt`, `hao stop <pane> --waits`; optional next step `hao stop <pane> --orphans`, record skipped on exit 6; run `hao clean --dry-run --json`, then `hao clean` only after human consent (without `--all`). Criterion: nothing running or skip reason recorded.
4. **Graceful agent exit**: preferably hand to the human to exit in the UI; do not guess exit keys. Criterion: `herdr agent list` lacks that name, and `herdr pane get <pane>` has `agent_status` `unknown`.
5. **Strip identity**: `hao clear <pane>`. Criterion: the pane label is no longer a `hao-` protocol label.
6. **Close from inside out**: close panes first, skipping your own; re-check and close tabs; re-check and close workspaces; clean approved worktrees in order. If the caller is in the team, clear its own label first, then hand the last pane to the human to close. Criterion: each step passes re-check before the next.
7. **Final re-verification**: `hao list --all-machines --project <project> --status --json` and `herdr tab list` confirm 0 leftovers; the worktree list is restored. Criterion: list matches reality.

## Stop on failure midway

- Stop on any non-zero; never retry destructive `close` / `remove`.
- Re-inspect read-only reality and report fixed 4 items: cleared/closed, failed command and error, what remains, optional next step.
- Do not guess the failure cause; do not hide it with a rerun.

## Evict / remove a single member (real cleanup, never stop + clear alone)

**Never do only `hao stop <pane>` + `hao clear <pane>`; together they are not removal either.** Removal is complete only when the process has exited (or exited with the pane), the `hao-` label is cleared, the pane is closed (unless the human explicitly leaves an empty shell), and full-machine re-verification shows no leftovers. Distinguish from moving a pane: moving keeps the pane and label and restarts in place.

1. **Inspect and confirm**: `hao status <pane> --json` + `herdr pane list`, confirm it is not your own `$HERDR_PANE_ID`, whether it occupies a separate worktree; present the one-line removal item and close resources only after user confirmation. When the user asks on the spot to undo a just-created member, follow this flow directly per the explicit instruction.
2. **Stop in-flight work**: if a running task exists, first `hao abort <shortid> --interrupt`, then `hao stop <pane> --waits`; optional `hao stop <pane> --orphans`, record skipped on exit 6 in the report.
3. **Exit the agent process**: preferably let the human exit gracefully in the UI; do not guess exit keys; or with explicit user authorization, end it together with step 5's `pane close`. Criterion: `herdr agent list` lacks that name, and `herdr pane get <pane>` has `agent_status` `unknown`.
4. **Clear identity**: `hao clear <pane>`. Criterion: the pane label is no longer a `hao-` protocol label.
5. **Close pane and re-verify**: `herdr pane close <pane>`, never closing your own pane or harming other members in the same tab; a worktree built specifically for it is cleaned with human confirmation after the above three conditions and three protections. Finally run `hao list --all-machines --project <project> --status --json`, `herdr agent list`, `herdr pane list`, and confirm zero residual panes, processes, and team names.

**Remote member**: add `--machine <m>` to every `hao`/`herdr` command, in order `status` -> `stop --waits` -> hand to human for graceful exit or confirmed force close -> `clear` -> `herdr --machine <m> pane close <pane>` -> `list --all-machines` re-verification. `status --machine` does not report the remote process tree, and `stop --machine` does not kill remote local child processes; before closing a pane, ask the human to confirm there is no unsaved remote work. Remote removal is stub-verified only; the first real-machine run needs a human watching.

## Remote dissolve

- Add `--machine <m>` to all commands.
- `status --machine` does not report the remote process tree; `stop --machine` does not kill remote processes.
- Remote dissolve is stub-verified only; the first real-machine run needs a human watching.

## `#trusted` teams: dissolve, model switch, or shrink

When dissolving, switching the UI model, or shrinking a team that has `#trusted` seats, in addition to the normal 7 steps:

1. **Stop dispatch**: finish or cancel in-flight work; do not start new high-side tasks.
2. **Revoke markers first**: from a human interactive terminal run `hao name <pane> <name> --untrusted` (add `--machine <profile>` for remote seats) for every trusted pane; delegated grants cannot revoke, and revocation does not cascade to grants already committed downstream, so revoke every trusted pane individually. `restore` also strips markers before restoring plain names, but never restores trust; when every marker is removed the team returns to requiring a human first grant.
3. **Verify no residue**: confirm high-side results, remote scratch material, and the session temporary audit are zero-residue or cleared after human review, and re-run `hao list --all-machines --project <project> --status --show-trust --json`.
4. **Continue with teardown**: follow the 7-step teardown above and the Boundary Gate checklist in `references/boundary-gate.md`.
5. **Hard rule**: never reuse a session that held high-side context for a low-side role. Start a fresh agent session and re-verify the environment before any low-side work.

## Single-member move pane, expand/shrink, and worktree

- **Move pane (context >=75%)**: `hao status <pane> --json` confirm no in-flight task -> gracefully exit old agent without closing pane or clearing label -> `herdr agent start` -> `hao restore`.
- **Expand**: split pane with `--cwd` -> `herdr agent start` -> `hao name <pane> <name> --role <role>`.
- **Shrink**: removed member follows the 5 steps of "real cleanup"; keep the other panes.
- **Worktree cleanup**: two occasions - the same dissolve table, or once per goal after its PR merges without dissolving the team; confirm the member has switched out of the directory before cleaning.
- **List for deletion only when all three conditions hold**: PR merged or user explicitly says not wanted; no uncommitted changes, no untracked files; no unpushed commits. If any is missing, keep it and state why.
- **Three protections**: delete only what this team created and a human confirmed owns; delete only after the list is approved; run `git worktree remove` first, then `git branch -d`, do not touch the remote.
- **Never auto-clean**: deleting worktrees and branches always requires human confirmation.
