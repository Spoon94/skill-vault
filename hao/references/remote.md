# Cross-machine management

hao treats **same-named workspaces as one project group**: local `myproject` and `myproject` on remote machines are one project; members are all panes under that workspace on every machine. Pane ids are unique only within one machine, so cross-machine records are isolated by `(machine, pane_id)` and aggregated by workspace name.

## Prerequisites

- A remote herdr server is already running and is version-compatible with the local one (both support machine API forwarding).
- A human completes `herdr machine add` and SSH authentication; agents never run `machine add` / `reconnect` on the user's behalf.
- Confirm the profile's `enabled` is true with `herdr machine list --json`; self-check with `hao doctor --machine <m>`.
- hao does not need to be installed remotely: the cross-machine completion channel (`ask`/`wait`) does not exist; management and messaging use `herdr --machine`.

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

- The cross-machine `ask`/`wait` completion channel does not exist: the remote cannot run the caller's hao or ledger. Cross-machine collaboration sends tasks with `--text-only` only; results use the text channel.
- `status --machine` does not scan the remote process tree; `processes` / `waiters` are empty; `stop --machine` likewise does not end remote local processes.
- This machine stores no remote machine profile; these paths are stub-verified only and have not been tested end to end on real machines.
