---
name: hao-team
description: "Plan-then-apply team formation for herdr agents. Use when the user asks to build or reshape an agent team, start agents in panes, choose a CLI or model per role, or manage a team across machines. It asks four questions, reads hao's live formation and name data, probes each CLI at runtime, and creates resources only after the user confirms the plan. Requires HERDR_ENV=1 and the hao skill."
license: MIT
compatibility: "Requires herdr >= 0.9.5 with HERDR_ENV=1, python3 >= 3.9, POSIX (macOS/Linux), and the hao skill."
---

# hao-team

**`hao` is the base capability; `hao-team` is the agent team orchestration layer on top of `hao`.** In one sentence: `hao` provides "what can be done", `hao-team` decides "what should be done this time and how", and `herdr` does "actually do it".

This skill is documentation only: it writes no Python pipeline scripts, stores no team configuration or model preferences, and does not copy `hao`'s formation or role data.

## Triggers

- The user says "form a team / build a team / hire several agents / assign roles / choose a CLI or model for each role".
- The user wants to expand an existing team to multiple panes or machines, or asks "should this task use lightweight or a team?"
- The user already has a task goal but no pane, role, name, or model plan yet.
- The user wants to dissolve a team / wrap up / move one member to a new pane / expand or shrink.

## Decide first: should this be a team?

Do not form a team by default. Before running `hao doctor` or the 4-question wizard, go from lightest to heaviest:

1. **Single agent**: fits one window, few steps, backed by mechanical checks. Do it directly in the current session; no team.
2. **Single agent + subagents**: only need to offload heavy reading, run parallel read-only exploration, or do one lightweight review, and do not need cross-CLI, cross-machine, multi-day, or human monitoring of the process. Stay in the current session with subagents; no team.
3. **Team**: needs independent review from different models, separate writing and review with an audit trail, human visibility into every pane and ability to take over at any time, or multi-day/multi-machine work. Continue; choose team size and shape from `<hao-skill-dir>/references/workflow.md` (locate the installed hao skill directory first; default sibling `../hao`).

See `references/mode-selection.md` for dimension-by-dimension comparison, measured numbers, and pitfalls.

## Before starting

**Locating the hao skill**: first locate the installed hao skill directory; default to the sibling `../hao` (relative to this skill directory). Below, `<hao-skill-dir>` means that directory.

`hao` must be installed and available. Below, `hao` means `python3 <hao-skill-dir>/scripts/hao`. Confirm the base capability first:

```bash
hao doctor
```

If `hao` cannot be probed, stop: install `hao` first; do not rebuild role or formation data inside this skill.

**Boundary Gate**: when the task involves sensitive data or any `#trusted` seat, read `references/boundary-gate.md` first. The human approves the pre-formation boundary plan (planned trusted seats, isolation evidence, permission level, release-card and slot-contract preview), and after startup the human/coordinator runs `hao doctor --machine <profile> --boundary --json` to confirm the technical checks. Any unverified isolation item keeps the team on synthetic data only.

Then run a full-machine inventory to confirm there are no reusable existing members:

```bash
herdr machine list --json
hao list --all-machines --project <project> --status --json
```

If `unreachable` is non-empty, stop and report to the human; reuse same-role `online` members directly instead of creating new ones. Write the inventory result into the confirmation table.

## 4-question wizard

Ask in order, one at a time; proceed to the next question only after the user answers. **Do not create any resources before the questions are finished and the plan is confirmed.**

1. **Project and scope**: project name (the cross-machine workspace name, default current workspace name); local only or including remote machines (which `<m>`), and the isolation boundary (which seats are high side and which are low side). Run full-machine inventory first: reuse existing same-role `online` members in the same project; if `unreachable` is non-empty, stop and report. Then ask two sub-items: **Where**: default to splitting sibling panes in the current tab without renaming the user's tab; for a team >=4 panes, or when any cell under the chosen layout is <80 columns, ask whether to open a new dedicated semantic tab (user decides; do not open automatically; may reuse an existing empty tab). **Working directory and branch**: for coding members recommend a separate worktree by default (not mandatory; the confirmation table may change to the same directory; read-only roles may stay in the main checkout).
2. **Problem and scale**: What problem are we solving now? A small job done in one step, work to split into multiple cards and gates, or does it touch specialized areas like security, interaction, or performance? If sensitive handling is involved, ask whether the team needs pre-approved release cards or a slot contract, what the approved envelopes are, and which assets are forbidden (root secrets never enter any channel); these contract questions apply in enhanced security mode, while default mode does not require an approval contract.
3. **Team shape**: first run `hao formation --json` to read current formations and the live `roles` catalog (with `duty`/`forbid`/`deliverable`), then recommend from the scenario decision table at the top of `<hao-skill-dir>/references/workflow.md`: lightweight (no team), `compact` (3 panes), `standard` (4 panes), extended (`projectmanager` + `reviewer`), stacking special gates as needed. Use `hao suggest "<task>" --json` to get both names and recommended cross-domain roles (deliverable-based; fits non-R&D work and single roles as well as R&D teams without forcing software slots; pass `--offset` to fetch another batch of names). Mark which seats need `#trusted` labels: the first grant comes from a human interactive terminal, then an active trusted seat that passes the `hao` local process-binding checks may delegate `--trusted` to another online local pane (untrusted agents never grant; revocation stays human-only). After choosing the headcount, offer the three equal-split presets from `references/layouts.md` (default equal; for `>5` panes ask before splitting into two tabs). Do not copy formation or role tables inside this skill.
4. **CLI and model per slot**: ask CLI kind for each position (from the `--kind` list of `herdr agent start --help`) and model parameters (probe on the spot per `references/cli-launch.md`; the user may choose "switch in the UI after startup"). For `#trusted` seats, also complete the human verification list in `references/cli-launch.md` (endpoint, account/tenant, tool permissions, shell, mounts, logs, cache, telemetry, retention policy) and re-verify after any UI model switch.

State the recommendation rationale and alternatives together; if the user changes their mind, return to the corresponding question and do not silently change the plan.

## Confirmation gate: present a table first, then apply

Put the plan into one table and ask the user to confirm it; **create resources only after user confirmation**, and **close resources only after user confirmation**. The table must include at least:

| Item | Machine | workspace | tab (current/new+name) | Layout | pane (reuse/new) | Role | Name | CLI kind | Model parameters/switch method | Working directory/branch | Deliverable | Reuse basis / Reviewer |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `<project>` | `local` / `<m>` | reuse/new | current / new `<name>` | `<preset>` | `<p1>` new | `<role>` | `<name>` | `<kind>` | `--model <value>` or switch manually after start | `<dir>` / `<branch>` | `<deliverable>` | `<reuse or new rationale> / <reviewer pane>` |

For every seat, the table also states its concrete deliverable, why an existing online member is reused (or why a new pane is needed), and the independent acceptance owner (executor and verifier are separate). For sensitive handling in **enhanced security mode**, add columns for **planned `#trusted`** (yes/no), **isolation evidence / unverified items**, and **permission level** (synthetic drill / real data), and attach the previewed release cards and slot contract. In default mode no approval contract or release cards are required for ordinary checked collaboration, but `#trusted` grants and revocations still follow human-first / delegated rules and never come from a role name alone. Boundary Gate rules are in `references/boundary-gate.md` (human approval before creating any resource; first `--trusted` grant and revocation by a human at an interactive terminal).

Actions before confirmation may only be read-only: `hao formation --json`, `hao suggest "<task>" --json`, `hao doctor`, `herdr ... list`, `command -v`, `--help`. Only after confirmation may `workspace create`, `pane split`, `agent start` run. If the user has not said "confirm / start / go ahead", keep waiting; do not treat silence as consent.

## Local apply sequence

```bash
# 1. Create a new tab when needed; record tab_id and root pane id
herdr tab create --workspace <ws> --cwd <dir> --label <name> --no-focus

# 2. Split panes per references/layouts.md; pass --cwd on every step
herdr pane split <root> --direction right --ratio 0.5 --cwd <dir> --no-focus

# 3. Start the agent; after -- come runtime-probed native args, passed through verbatim
herdr agent start <name> --kind <kind> --pane <pane> -- <native-args>

# 4. Attach formation (compact 3 panes; use four positions for standard)
hao formation compact coordinator=<p1> architect=<p2> worker=<p3> --names <a>,<b>,<c>

# 5. Adjust role or name when needed
hao name <pane> <name> --role <role>

# 6. Verify alive: tab fields + width/height self-check
hao list --tabs --json
herdr pane layout --pane <p1>

# 7. Boundary teams only: post-start self-check (first #trusted grant human; later local delegated grants per hao boundary rules)
hao doctor --machine <profile> --boundary --json
```

If any cell is <40 columns or <20 rows, suggest a layout change or a tab split. A `#trusted` seat has a hard floor of 80 columns in both local and remote layouts.

**Fail and stop**: on any non-zero step, stop and do not retry blindly. Report which panes/agents have been created, where it stopped, and what the user must decide next. If `agent start` is blocked by a login/trust dialog, stop and hand it to the human per `references/cli-launch.md`.

## Remote apply

Hard red line: **humans handle SSH authentication**; agents never run `herdr machine add` / `reconnect` on their behalf, and **never install or start the remote server automatically**. When such actions are needed, stop and tell the user the command and reason; the human runs them.

1. **Read-only pre-check**: `herdr machine list --json` (confirm profile `enabled: true`); `hao doctor --machine <m>`.
2. **Read-only inventory**: `herdr --machine <m> workspace list`; `herdr --machine <m> pane list --workspace <ws>`. Confirm whether a same-named project workspace exists and whether there is a reusable empty shell pane.
3. **Table again**: list resources to be created on remote `<m>`; wait for explicit user confirmation before running:
   - `herdr --machine <m> workspace create --label <project> --no-focus` (when workspace is missing)
   - `herdr --machine <m> tab create --workspace <ws> --cwd <dir> --label <name> --no-focus`
   - `herdr --machine <m> pane split <root> --direction right --ratio 0.5 --cwd <dir> --no-focus`
   - `herdr --machine <m> agent start <name> --kind <kind> --pane <pane> -- <native-args>`
   - `hao formation compact coordinator=<p1> architect=<p2> worker=<p3> --names <a>,<b>,<c> --machine <m>`, or `hao name <pane> <name> --role <role> --machine <m>` for adjustments.
4. **Verify alive**: `hao list --all-machines --project <project> --status --json`.
5. **Limitations**: cross-machine `ask`/`wait` use `--text-only` only; `status --machine` does not report remote processes; without a remote profile on this machine this path is **stub-verified only**, first real-machine operation needs a human watching.
6. **Boundary remote teams**: complete the human-run preparation and pre-real-data isolation checklist in `references/boundary-gate.md`; every high-side seat needs >=80 columns and a `#trusted` label (first grant human; later local delegated grants follow `hao` boundary rules; remote targets always require interactive human grants), then run `hao doctor --machine <profile> --boundary --json`. `herdr` v0.9.5 has no pane-level access control, so remote disk isolation is not pane read isolation.

Remote completion channel does not exist (no caller hao or ledger remotely); cross-machine collaboration follows the text-channel contract in `<hao-skill-dir>/references/remote.md`.
- Cross-machine adapter lifecycle (inventory, confirmation, probe/reuse, restart recheck, release): see `references/adapter-lifecycle.md`.

## Dissolve and adjust (move pane / expand / shrink / worktree)

- **Close resources only after user confirmation**; without explicit consent, only produce a list.
- **Never do only `hao stop <pane>` + `hao clear <pane>`**: that only unregisters logically; processes and panes remain; removing a single member goes through the real cleanup in `references/teardown.md` with full-machine re-verification.
- Active agents should preferably exit gracefully by the human in the UI; do not guess exit keys.
- Never close the caller's own pane; never automatically add `workspace close --group`.
- The 7-step teardown (inventory -> list and consent -> stop in-flight -> agent exit -> `hao clear <pane>` -> re-check pane/tab/workspace -> final re-verify) is in `references/teardown.md`.
- For `#trusted` teams, stop dispatch, revoke markers with `hao name <pane> <name> --untrusted --machine <profile>` from a human interactive terminal (delegated grants never revoke), verify zero high-side result/session-audit residue, then run the 7-step teardown; never reuse a session that held high-side context for a low-side role.
- Single-member move pane (context >=75%), expand, shrink, and worktree cleanup are also in `references/teardown.md`; worktrees are never auto-cleaned.

## Boundaries with hao / herdr (four anti-coupling constraints)

1. **Do not modify `hao/`**: read only its commands and data; do not change its code or docs.
2. **Do not copy data**: formations, roles, and names are read live via `hao formation --json` / `hao suggest "<task>" --json`; do not redefine them in this skill.
3. **Do not overstep**: do not create panes/start processes for `herdr` (except orchestration calls after confirmation), and do not do `ask`/`wait` task collaboration for `hao`.
4. **Orchestrate only**: interactive selection, live CLI/model probing, producing the plan table for user approval, and chaining `herdr` + `hao` calls to apply and manage. Boundary Gate rules stay documentation only: no copied role/formation data, no CLI/model trust score table, and no persisted model mapping.

## Do not

- No hard-coded CLI/model parameter table; do not guess a CLI's model flag.
- Do not auto-install, start, or restart a remote `herdr server`; do not handle SSH auth.
- Do not save team config, model preferences, or snapshot files; recompute from live truth each time.
- Do not do task waiting or completion confirmation for `hao`; that belongs to `hao`.
- Do not automatically open/split tabs; do not automatically clean worktrees; do not automatically pass `workspace close --group`; do not close the caller's own pane.
