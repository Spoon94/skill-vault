# Cross-machine adapter lifecycle

A dedicated remote adapter pane lets the origin coordinator run the bounded
v2 pull exchange without opening a general shell. Preparation and reuse are
separate from task dispatch: `hao` exposes the primitives, and `hao-team`
orchestrates them only after the human confirms the scope.

## 1. Inventory and existing authorization

- Locate the installed `hao` skill directory dynamically; never assume a
  fixed checkout path. Read `<hao-skill-dir>/references/remote.md` before
  changing any pairing or launcher setup.
- Inventory enabled Herdr machine profiles and existing `#trusted` target
  bindings first. The minimum first-time authorization is: an enabled human
  Herdr profile, an active `#trusted` target binding, an administrator
  installed `hao` with a valid trust domain on the remote side, and a human
  confirmed plan before creating or starting any adapter resource.
- `"create resources only after user confirmation"` and `"close resources
  only after user confirmation"` are mandatory. `"humans handle SSH
  authentication"` and `"never install or start the remote server
  automatically"` remain hard boundaries; `hao-team` never runs SSH or
  creates arbitrary remote shells.

## 2. Confirm scope and static checks

- Present the exact machine, target pane, adapter pane, adapter terminal,
  and the planned action before asking for confirmation. Do not infer
  permission from a role, task text, or an existing route alone.
- Run the static, read-only task-pull preflight on both sides first. Default
  `doctor --task-pull` never sends a live frame and reports
  `end_to_end=unverified`; it is a configuration check, not a probe.

```bash
python3 <hao-skill-dir>/scripts/hao doctor --task-pull --machine <m> --target <pane> --json
python3 <hao-skill-dir>/scripts/hao doctor --task-pull --role executor --json
```

## 3. Live probe and borrowed reuse

- Probe the remote adapter only after the static checks pass. `adapter probe`
  sends the bounded read-only `ping` frame inside the existing adapter
  launcher, verifies route, domain, target allowlist, pane identity, and
  `pending_count`, and reports `probe=passed` / `end_to_end=observed` without
  writing a lease marker.
- If the adapter is already active, `adapter start` reuses the existing
  instance as `ownership=borrowed` (`reason=reused`, no `lease` field, no
  lease file, no configuration rewrite). Consecutive task cards reuse that
  same adapter; the human is not interrupted again.

```bash
python3 <hao-skill-dir>/scripts/hao adapter probe --machine <m> --target <pane> --json
python3 <hao-skill-dir>/scripts/hao adapter start --machine <m> --target <pane> --json
```

## 4. Plan-authorized start and two-card reuse

- A missing or inactive adapter needs a human-confirmed plan covering start,
  the caller pane/grant, machine, target, and fixed administrator launcher
  path; non-interactive calls without a valid plan return
  `authorization_required` with `next=ask_admin` and create nothing.
- After confirmation, `adapter start` writes a 0600 `created` lease, launches
  the fixed restricted loop once through `pane run`, confirms `ping` and the
  foreground process identity, and returns the optional `lease` handle.
  Retrying with the same `--lease` reconciles the original lease and never
  launches a second loop.
- After the adapter is active, dispatch two cards to the target using the
  same configuration bytes. Each card only performs the normal task flow;
  reuse never adds panes, changes `herdr-pull.json`, or re-grants trust.

```bash
python3 <hao-skill-dir>/scripts/hao adapter start --machine <m> --target <pane> --json
python3 <hao-skill-dir>/scripts/hao ask <pane> --task --machine <m> --json
```

## 5. Restart recheck

- A same-terminal loop restart keeps `pane_id` and `terminal_id` but changes
  the foreground process group and loop PID. Before reusing the adapter,
  recheck `pane process-info`, `pane get` identity, domain/route fields from
  a fresh `ping`, and `loop_pid`; discard any stale observation and never
  carry an old `active` verdict across a generation change. If the observed
  generations differ, treat the state as unknown and revalidate the route.

## 6. Release after confirmation

- Read the planned close scope and confirm with the human before stopping a
  loop. `adapter release --machine <m> --target <pane> --lease <id> --json`
  applies the six release guards in order: valid created lease, caller pane
  and grant match, close permission, remote pane identity, instance
  generation, and no pending task/pull/review state. Borrowed or unknown
  leases stay untouched (`borrowed` / `leave_untouched`).
- A verified release stops only the loop created by this lease, confirms the
  process exited, deletes the lease marker, and removes the empty marker
  directory. Any timeout or uncertain state returns `unknown` /
  `recheck_lease` and preserves the lease rather than touching another
  user's pane or terminal.

```bash
python3 <hao-skill-dir>/scripts/hao adapter release --machine <m> --target <pane> --lease <id> --json
```

## 7. Evidence boundary

- `stub-verified only`: synthetic tests and the local Herdr fixture cover the
  frame contract, borrowed reuse, lease handling, release guards, and
  generation checks; they do not prove a real two-machine deployment or OS
  isolation. Real-machine verification requires the documented administrator
  preparation and explicit human acceptance.
