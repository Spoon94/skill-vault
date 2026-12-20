# P3: standalone thin skill — automatic team formation and remote management (2026-12-05)

> Branch `feat/team-forge-skill` (cut from main `8b9bdfb`), worktree `/Users/spoon/Code/.worktrees/skill-vault-p3`. Never push to main, never merge PRs; a human decides merges.
> **Process**: orion writes proposal → submits to user for review → after approval, split into cards for implementation → acceptance → final review → open PR.
> **This is a thin skill independent of hao**, without polluting the hao core CLI.

## Requirements

- **Goal**: per orion's suggestion, make "automatic model selection for team formation + fully automatic remote provisioning" a **standalone thin skill** that helps users automatically form teams by scenario (including agent CLI kinds and model types) and, when needed, helps users create workspaces/agents on remote machines and bring them under team management.
- **In scope**: create a new skill directory in skill-vault (name chosen by orion) with `SKILL.md` and necessary scripts/reference docs; do not change `hao/`.
- **Out of scope**: P4 (event subscription, rejected); changes to the hao core CLI; remote resource creation without user confirmation.
- **Constraints**: stdlib only; **do not hard-code model arguments for 24 CLIs** (model selection must be extensible); remote provisioning creates resources on the user's remote machine, so it must **get user confirmation first**, and **a human does SSH authentication** (agents never run `machine add`/`reconnect`); do not auto-install/start a remote herdr server; keep zero residue.
- **Decided items**:
  - Project = workspace name (cross-machine); members = all agents under a same-named workspace.
  - Reuse hao's formation data for team shapes (lightweight / compact / standard / extended / special gates); do not build another copy.
  - Boundary with hao: creating panes/starting agents belongs to herdr, attaching formations belongs to hao `formation`, and this skill handles **guidance and orchestration** (ask the user, recommend by scenario, call herdr/hao to land).
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-p3`, branch `feat/team-forge-skill`. Use absolute paths for all reads/writes. **Never touch the main checkout, do not push, do not merge.**

## Collaboration rules

(Do not change after kickoff)

hao invocation: `python3 /Users/spoon/.claude/skills/hao/scripts/hao <command>`. The tech lead also acts as coordinator and communicates directly with the human.

| Position | Name | Pane |
|---|---|---|
| Architect | orion | `w2:pFC` |
| Tech lead and coordinator | quill | `w2:p1` |
| Developer | verse | `w2:p9` |

**Waiting (applies to roles that wait on others)**

1. Dispatch: `python3 /Users/spoon/.claude/skills/hao/scripts/hao ask <peer pane> "<task>" --mode file --max-lines <N> --timeout <T> --json`, record the returned `shortid`.
2. Immediately use Bash tool **background execution** (`run_in_background: true`) to run `hao wait <peer pane> --token <shortid> --mode file --timeout <T> --json`, end this turn, and continue after it returns.
3. When `status` is `done`, the reply is in `tail` (or `summary`). `exit 4` is timeout: run `herdr pane read <peer pane>` to check the screen and decide; **do not immediately redispatch**.
4. Do not wait in the foreground for more than 100 seconds. Do not use `--wake`.

**To the developer**: accept only task cards; change only files on the card; every change starts with a failing test before code; delivery sheet states changes, commands and output, commit hash, unfinished items, uncertainties.

**To the architect**: reply in ≤15 lines, conclusion first. Write the proposal in the "Proposal and acceptance criteria" section (≤80 lines); the reply gives only the file path and a summary.

## Proposal and acceptance criteria

### 1. Skill form and naming

- **Skill name and directory**: create a top-level thin skill `hao-team/` with only 2 docs (zero resident processes, zero code coupling, zero residue):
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

## Task list

By dependency T1 (skill docs) → T2 (machine checks and index) → final review.

| ID | Goal | Scope | Acceptance reference | Status | Branch | Rejections |
|---|---|---|---|---|---|---|
| T1 | Create hao-team skill docs | `hao-team/SKILL.md`, `hao-team/references/cli-launch.md` | P3-1, P3-2, P3-5 | done | feat/team-forge-skill | 0 |
| T2 | Machine-check tests and root index | `tests/hao_team/test_skill.py`, root `README.md`, `README.zh.md` | P3-1–P3-4 | done | feat/team-forge-skill | 0 |

### Task card T1 — create hao-team skill docs

- **Goal**: create `hao-team/SKILL.md` (≤150 lines) and `hao-team/references/cli-launch.md` (≤60 lines), following orion's proposal:
  - SKILL.md: frontmatter (`name: hao-team`, `description` ≤1024 chars quoted, declares `HERDR_ENV=1`); trigger conditions; **4-question wizard** (project name and whether remotes are included → problem and scale → formation shape (reusing hao formation data) → CLI and model for each slot); **Plan-then-Apply confirmation gate** (present team plan table for user confirmation before landing); local/remote landing sequence and stop-on-failure; boundaries with hao/herdr (hao is base capability, hao-team is orchestration layer, four anti-coupling constraints).
  - cli-launch.md: runtime probing of CLI/model arguments (`herdr agent start --help`, `<kind> --help`, `command -v <kind>`) and native `-- <args>` pass-through modes (3 generic forms: CLI flag, environment variable, UI/config switch); **do not hard-code a 24-CLI model argument table**; stop and ask a human when first-launch login/trust prompts block.
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-p3`, branch `feat/team-forge-skill`. Use absolute paths for all reads/writes.
- **Change scope**: create only `hao-team/SKILL.md` and `hao-team/references/cli-launch.md`. Do not change `hao/` or the root README (that is T2).
- **Acceptance (P3-1, P3-2, P3-5)**: valid frontmatter, `name == "hao-team"`; hao commands in docs accepted by `hao.build_parser().parse_args()`; explicitly say "create resources only after user confirmation", "a human does SSH authentication", "never auto-install/start remote server"; no 12 old hyphenated role names; 4-question wizard clear, reuses hao formation data without duplicate definitions, remote paths note stub-verification only and `--text-only` limits.
- **Commit**: one commit, first line `feat(hao-team): add the thin team-orchestration skill docs`, ending with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- **Timeout**: 600 seconds. **Delivery sheet** (≤20 lines): what each of the two docs covers, whether frontmatter is valid, 4 questions and confirmation gate, boundaries and anti-coupling, acceptance output, commit hash, uncertainties.

### Task card T2 — machine-check tests and root index

- **Goal**: ① create `tests/hao_team/test_skill.py` machine-checking P3-1–P3-3: valid frontmatter (`name == "hao-team"`, description ≤1024 quoted, declares HERDR_ENV=1); all hao commands in `hao-team/` accepted by `hao.build_parser().parse_args()`; docs contain "create resources only after user confirmation", "a human does SSH authentication", "never auto-install/start remote server"; `git diff --name-only origin/main..HEAD -- hao/` is empty; `hao-team/` has no hard-coded 24-CLI model argument table and states `--help` runtime probing + `-- <args>` pass-through; no 12 old hyphenated role names. ② add a `hao-team` row under "Operations and integrations" in root `README.md` and `README.zh.md`, keeping counts synchronised (7 → 8).
- **Work directory and branch**: same as T1.
- **Change scope**: `tests/hao_team/test_skill.py`, root `README.md`, `README.zh.md`. Do not change `hao/`.
- **Acceptance (P3-1–P3-4)**: `cd /Users/spoon/Code/.worktrees/skill-vault-p3 && python3 -m unittest tests/hao_team/test_skill.py -v` passes; root index counts consistent.
- **Commit**: one commit, first line `test(hao-team): skill invariants and root index`, ending as in T1.
- **Timeout**: 600 seconds. **Delivery sheet** (≤20 lines): which invariants tests cover, root index changes, acceptance output, commit hash, uncertainties.

## Execution record

| Time | Gate | Conclusion | Reason |
|---|---|---|---|
| 2026-12-05 | G0 requirements confirmation | Confirmed | User decided to proceed with P3 (P1, P2 done pending merge; P3 per orion's suggestion as a standalone thin skill) |
| 2026-12-05 | G1 proposal gate (hao-team) | Pass | orion: proposal fully covered, machine-checkable, reasonable order, no scope expansion. Note: examples use generic placeholder myproject, no skill-vault; T2 machine checks also assert no auto-executed machine add/reconnect/server commands in code blocks |
| 2026-12-05 | G2 delivery gate T1 | Pass | quill rerun: valid frontmatter (name=hao-team, description quoted, declares HERDR_ENV=1); required phrases complete (user confirmation before resource creation / human SSH auth / no auto install-start remote server); no old hyphenated role names, no skill-vault; all hao commands in code blocks accepted by build_parser(); line counts 100/32 ≤ 150/60. Commit 8566a56 |
| 2026-12-05 | G2 delivery gate T2 | Pass | quill rerun: all 10 test_skill.py tests pass (frontmatter, commands parse, required phrases, code blocks have no red-line commands, does not touch hao/, no static model table, no old role names, root index count 7→8 synced). Commit f231791 |
