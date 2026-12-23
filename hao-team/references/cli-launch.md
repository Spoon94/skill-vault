# CLI and model parameters: on-the-spot probing

Do not maintain a model-parameter table for 24 CLIs. herdr's `--kind` list and each CLI's flags change, so the only reliable method is to read `--help` on the spot before starting and pass the user-selected parameters through verbatim.

## Probe order

1. `herdr agent start --help`: confirm supported `--kind` values and common options (such as `--timeout`).
2. `command -v <kind>`: confirm the executable exists on the target machine.
3. `<kind> --help`: find the CLI's model/config parameter syntax; if not found, ask the user directly.
4. When environment variables are needed, pass them when creating the pane: `herdr pane split --env KEY=VALUE` (or `workspace create --env`).

## Three common shapes

| Shape | How to identify | Apply |
|---|---|---|
| CLI flag | `<kind> --help` has an option such as `--model` | `herdr agent start <name> --kind <kind> --pane <pane> -- --model <value>` |
| Environment variable | CLI requires a variable such as `MODEL=` | Create pane with `herdr pane split ... --env MODEL=<value>`, then `agent start` |
| UI/config switch | `--help` has no model parameter (some UI-style CLIs) | Start first, then let the human switch in the UI; agents never guess parameters |

Content after `--` is passed verbatim by herdr to the CLI; this skill does not translate or rewrite it, nor freeze any CLI's parameters into a table.

## First-start blocking

First start may show interactive dialogs for login, trusted directories, API keys, and terms confirmation. `agent start` may return `agent_not_ready` or wait until timeout. Then:

- **Stop**, tell the user the prompt you see verbatim, and ask the human to complete login, trust, and authorization.
- Do not retry, bypass, modify config in the background, or write credentials.
- After the human finishes, retry from the current step; do not rerun steps that already created panes/started agents.

## `#trusted` seat verification (human only)

Before a seat is granted `#trusted`, the human verifies and records:

- **Endpoint and account**: host/region, OS account or tenant, and profile ownership; no shared profile with low-side seats.
- **CLI and runtime**: installed CLI version, provider terms (no training on data, retention limits), local and remote history/cache/log locations and permissions, cleanup policy, and disabled or audited telemetry. Never record provider model identifiers in `hao`.
- **Tools, shell, and mounts**: allowed tools and command allowlist, shell configuration, mounted directories, forbidden paths/credentials; high side resolves non-secret references with controlled tools outside `hao`.
- **Login and approval screens**: if a login/approval dialog blocks startup, report only the category to the human; never transcribe the raw prompt or any credential. Re-run this verification after any UI model switch, account change, or CLI replacement.
- The first `--trusted` grant and every `--untrusted` revocation are done by a human in an unlabeled interactive terminal with `hao name <pane> <name> --role <role> --trusted` or `hao name <pane> <name> --untrusted`; after the first grant, an active trusted agent that passes `hao`'s local process-binding and target-generation checks may delegate `--trusted` to another online local pane, while untrusted agents never grant, agents never self-grant, and remote targets always require human confirmation.

## Do not hard-code

The 24 CLIs differ widely in model parameters: some use flags, some environment variables, some only switch in the UI. This skill keeps only the three shapes above; probe concrete parameters each time, and ask the user when probing fails instead of guessing from memory.
