# restore algorithm

## Label parsing

Managed labels have the form `hao-<name>[-<role>]`, regex `^hao-([a-z]{4,6})(?:-([a-z0-9][a-z0-9-]{0,19}))?$`. `name` is the agent name (4-6 lowercase letters); `role` is a role from `references/roles.md`, at most 20 characters. The `hao-` prefix is the persistence carrier; herdr `session.json` stores the label. `hao restore` handles only labels matching this regex and leaves other labels (such as `yaml`, `atcl`) untouched. A non-role segment in an old label is preserved as-is, reported as `role`, with tier `null`.

## Persistence semantics

- herdr `session.json` stores both `label` and `agent_name`; `[session] resume_agents_on_restore=true` resumes sessions for supported agents (such as Claude) after a server restart. So "names are always lost on restart" is inaccurate: the label is the name slot we control, decoupled from the agent lifecycle; herdr's agent_name/resume is best effort and not a contract.
- Real fallback to the label is needed when an agent exits or is replaced, for unsupported kinds, when `resume_agents_on_restore=false`, or when resume fails.

## pre-flight

1. **Workspace scope only decides which labels to restore**: default is the current `HERDR_WORKSPACE_ID`; `--workspace W` / `--all` widen it. Never default to global (this machine has 8 workspaces; avoid collateral damage).
2. **Name occupancy check scans the whole machine**: all live agents + the label name segment in all workspaces (unique per machine). Same name across workspaces -> exit 6.
3. Resolve label -> name/role -> pane -> current agent; detect name conflicts (multiple panes with the same name), live name already occupied, pending startup, stale label (no agent), and invalid labels.

## No automatic winner

Multiple panes with the same name all report ambiguity exit 6 plus a candidate list, requiring `--pick <pane>` or a different name/workspace scope. Natural ordering of workspace/tab/pane is used for display only, never to decide identity (`pane_id` is opaque; string sorting is unreliable).

## Default adopt

For `hao-` panes in the workspace scope, rename a non-empty, non-equivalent agent name to the label's name segment (resolves the conflict between "agent start requires NAME" and "restore skips agents started under an alias"); `--no-adopt` goes back to filling only nameless agents (note: agent start always has a name, so in practice this only covers manually started nameless agents). `--dry-run` previews. Role does not participate in rename; it stays with the label.

## Idempotence and partial failures

List success/failure/skip; never leave a silent half-restored state. Handle `agent name cannot change while startup is pending` by waiting/retrying/reporting. `--dry-run` prints only the renames it would perform.

## Trusted labels and `restore`

- A trusted pane label is `'hao-<name>-<role>-#trusted'` (strict regex `hao-([a-z]{4,6})-([a-z]{7,20})-#trusted` with a valid role; full rules in `boundary.md`). Complete labels in shell commands are always single-quoted.
- When `restore` actually executes, every `#trusted` pane in the selected workspace scope, including `online` and `unadopted` panes, first has the marker stripped to the ordinary `hao-<name>[-<role>]` label; only then is a plain name restored. Restoring names never restores trust; a human must re-verify and run `hao name ... --trusted` again from an interactive terminal. If the strip leaves no active trusted pane, the team returns to the initial state where only a human interactive terminal can perform the first grant; `restore` never carries delegated trust forward.
- `--dry-run` only previews the planned strip and restore and writes nothing. If stripping the marker fails, `restore` must not report success (the pane is counted in `failed` and the command returns exit 6 while other panes may already be restored).
- A pane with an active trusted marker cannot be renamed, re-roled, or cleared by `hao name`/`hao clear` until `hao name ... --untrusted` revokes the marker; `hao formation` rejects a whole batch that touches a `#` label.

## orphan / TTL cleanup

- **Live waiter**: `hao wait`'s short loop refreshes `updated` every round (heartbeat); running liveness is judged by updated freshness (not waiter_pid, avoiding PID reuse/staleness).
- **Orphan running**: no live waiter and updated past TTL (for example async ask with no waiter + peer without hao) -> cleaned by doctor/TTL; active running (with waiter heartbeat) is not cleaned.
- **terminal/stale**: status=done/cancelled and updated past TTL -> cleaned by doctor/TTL.
- **Write failure degradation**: done/heartbeat write failure (unwritable/lock contention) -> retry next round + warning; while the ledger stays unwritable, doctor conservatively skips orphan cleanup (avoid misjudging active waits).
- **Unreadable ledger**: `result` requires `--target/--pane` or `--file` to derive the pane (no shortid->target mapping), otherwise exit 3 + warning; `status`/`wait` can derive the pane through target resolution.
