# hao-team design: automatic team formation and remote management (standalone thin skill)

> Status: **proposal under review, not implemented** (2026-12-05). This file contains only orion's proposal and acceptance criteria for user review; after approval, split into cards for implementation.
> This is a thin skill independent of hao: no changes to hao/, documentation only, zero code, zero residue.

## Proposal and acceptance criteria

### 1. Skill form and naming

- **Skill name and directory**: create a top-level thin skill `hao-team/` with only 2 documents (zero resident processes, zero code coupling, zero residue):
  - `hao-team/SKILL.md` (≤ 150 lines): trigger conditions, 4-question wizard, Plan-then-Apply confirmation gate, local/remote landing sequence, and stop-on-failure.
  - `hao-team/references/cli-launch.md` (≤ 60 lines): runtime probing of CLI/model arguments and native `-- <args>` pass-through mode (3 common forms; do not hard-code 24 CLIs).
- **Form choice (pure documentation guidance; no CLI wrapper, no `hao` subcommand)**:
  1. Team formation centers on natural-language follow-up questions, scenario trade-offs, live CLI argument probing, and human approval — strengths of the calling agent's orchestration, not a deterministic one-shot CLI;
  2. Avoid violating `hao` boundaries (do not record models, do not build pipeline commands, do not create panes/start processes on behalf of `herdr`);
  3. At runtime call `hao formation --json`, `hao suggest`, and `herdr agent start --help` to read real values directly, with zero duplicated data and zero drift from `hao`.

### 2. Automatic team formation (4 questions → confirmation table → landing)

1. **4-question wizard**: ① project name (the cross-machine `workspace name`, defaulting to the current workspace name) and local-only or including remotes; ② problem and scale (single task / needs task-card decomposition and gates / involves special domains such as security, interaction, or performance); ③ choose formation shape — first run `hao formation --json` to read current formations, recommend per the decision table in `hao/references/workflow.md` (lightweight / `compact` 3-pane / `standard` 4-pane / extended with `projectmanager`+`reviewer` / +special gate), and pick names with `hao suggest "<task>" --json`; ④ CLI kind and model for each slot.
2. **Anti-rot model/CLI abstraction (do not hard-code 24 CLIs)**: a three-layer separation of **"tier capability profile × runtime probing × native pass-through"**:
   - At runtime run `herdr agent start --help` to see supported `--kind` values and `command -v <kind>` to verify the target machine has it installed;
   - Describe only capability requirements by `top`/`mid`/`low`; the user selects the CLI and model;
   - At runtime run `<kind> --help` to confirm that CLI's model argument syntax (`cli-launch.md` lists only 3 generic patterns: CLI flag such as `--model`, environment variable `pane split --env`, UI/config switch such as `agy` where a human switches after launch), passed through verbatim via `herdr agent start <name> --kind <kind> --pane <pane> -- <native-args>`.
3. **Plan-then-Apply landing**: first output the full team plan table (project, machine, workspace, pane reuse/create, role/name/CLI/args), and **only after user confirmation** run in order `herdr pane split --no-focus` → `herdr agent start` → `hao formation` (optionally `hao name --role` tweak) → `hao list --status --json` liveness check; stop on any failure and report resources already created.

### 3. Remote management (strong confirmation gate)

- **Hard red lines**: never install/start/restart remote `herdr server` automatically, never run `herdr machine add` / `reconnect` on the user's behalf (SSH authentication must be done by a human).
- **Steps**: ① read-only precheck `herdr machine list --json` (confirm `enabled: true`) and `hao doctor --machine <m>`; ② read-only check `herdr --machine <m> workspace list` and `pane list` for an existing same-named project workspace and reusable empty shell panes; ③ list to the user the resources to be created on remote `<m>`, and **after explicit confirmation** run: `herdr --machine <m> workspace create --label <project> --no-focus` (if absent) → `pane split` → `agent start` → `hao formation`/`name --machine <m>`; ④ run `hao list --all-machines --project <project> --status --json` to verify cross-machine project aggregation, and remind the user that cross-machine `ask`/`wait` only support `--text-only` (see `hao/references/remote.md`).

### 4. Boundaries with `hao` / `herdr`

Positioning: **`hao` is the base capability; `hao-team` is agent-team orchestration on top of `hao`**. In one sentence: **`hao` provides "what can be done", `hao-team` decides "what to do this time and how", and `herdr` does "the actual doing"**.

| Responsibility | Owner | Notes |
|---|---|---|
| Topology and process primitives (create workspace/pane, start agent, profile status) | `herdr` | Does "the actual doing"; the sole low-level execution channel |
| Role catalog/forbidden areas, attach formation, member snapshots, gated collaboration (`ask`/`wait`/`say`/`status`) | `hao` | Provides "what can be done", base capability layer, zero changes to `hao/` |
| Interactive selection, live CLI/model argument probing, plan-table approval, chaining `herdr`+`hao` for team formation and management | `hao-team` | Decides "what to do this time and how", standalone thin orchestration layer |

**Four anti-coupling hard constraints**:
1. **Do not change `hao/`**: `hao-team` changes no code or docs in `hao/` (acceptance P3-3 machine check: `git diff --name-only origin/main..HEAD -- hao/` is empty).
2. **Do not copy data**: do not copy `hao`'s formation data or role catalog; call `hao formation --json` / `hao suggest` at runtime for real values, zero duplication, zero drift.
3. **Do not overstep**: do not create panes/start processes on behalf of `herdr`, and do not do `hao`'s task collaboration (`ask`/`wait` etc. always belong to `hao`).
4. **Orchestrate only**: only handle interactive selection, live CLI/model argument probing, plan table for user approval, and chaining `herdr` + `hao` to land changes (team formation and remote management).

### Acceptance criteria

1. **P3-1 structure and repo invariants (machine-checked)**: `hao-team/SKILL.md` and `references/cli-launch.md` exist; valid frontmatter, `name == "hao-team"`, double-quoted `description` ≤ 1024 characters (I1/I2), declared `HERDR_ENV=1`; none of the 12 old hyphenated role names.
   Command: `cd /Users/spoon/Code/.worktrees/skill-vault-p3 && python3 -m unittest tests/hao_team/test_skill.py -v` (covers P3-1 through P3-3).
2. **P3-2 command consistency and red-line guard (machine-checked)**: all `hao` commands in `hao-team/` parse with `hao.build_parser().parse_args(...)`; docs explicitly require "create resources only after user confirmation", "a human does SSH authentication", and "never install/start remote server automatically", without writing `machine add`/`reconnect`/`server` as automatic commands; included in `test_skill.py`.
3. **P3-3 no touching `hao/` and no static model table (machine-checked)**: `git diff --name-only origin/main..HEAD -- hao/` is empty; `hao-team/` contains no hard-coded 24-CLI model argument table, and states `--help` runtime probing + `-- <args>` pass-through; included in `test_skill.py`.
4. **P3-4 root index sync (machine/auto check)**: add a `hao-team` row under "Operations and integrations" in root `README.md` and `README.zh.md`, keeping counts consistent (7 → 8).
5. **P3-5 end-to-end guidance readability (manual)**: read `SKILL.md` and `cli-launch.md`; confirm the 4-question wizard is clear, reuses `hao` formation data without duplicate definitions, and remote paths honestly note stub-verification only and `--text-only` limits.

### Risks

1. **Remote paths not verified on a real machine**: this machine has no remote profile; the remote `workspace create`/`pane split`/`agent start` combination sequence and error messages can only be checked with `herdr --help` and docs; real-machine smoke tests are needed later in an environment with configured remote machines.
2. **Differences in CLI model arguments and non-CLI switches**: some agents (such as `agy`) do not select a model on the command line, and some CLIs show a login/trust prompt on first launch that blocks `agent start` (returns `agent_not_ready`); `cli-launch.md` must say to stop and ask a human when blocked.

### Non-goals

- Do not change any code or docs in `hao/`; do not write Python pipeline scripts or store team-config/model-preference files in `hao-team`;
- Do not hard-code a 24-CLI model-flag mapping table; do not do SSH authentication for the user or install/start remote `herdr server`; do not do P4 event subscription.
