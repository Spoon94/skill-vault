# hao P1: scenario guidance and role anchoring (2026-12-05)

> Branch `feat/hao-p1-team-guidance` (cut from main `e8271af`, already includes #20), worktree `/Users/spoon/Code/.worktrees/skill-vault-p1`. Never push to main, never merge PRs; a human decides merges.

## Requirements

- **Goal**: P1 four parts — ① scenario → formation decision table; ② role anchor injection; ③ compact 3-pane formation; ④ role forbidden areas. Let users be guided to form teams by scenario, and keep agents mindful of roles and within authority in long sessions.
- **In scope**: `hao/references/workflow.md`, `hao/SKILL.md`, `hao/references/roles.md`, `hao/scripts/hao` (`build_prompt`), `hao/scripts/names.py` (if needed), corresponding tests and docs.
- **Out of scope**: P2 (snapshots, status --machine, cross-machine management), P3 (standalone thin skill), P4 (event subscription, rejected).
- **Constraints**: stdlib only; do not record agent models; no pipeline commands; no automatic history stitching by task id; zero runtime residue; behavior byte-identical when no role is given.
- **Decided items**:
  - The role anchor is **injected once per `hao ask` dispatch by `build_prompt`** (~30 tokens), not per dialogue turn; mitigates role forgetting in long sessions, not a cure.
  - compact formation has 3 slots: `coordinator` (coordinator also tech lead, role `techlead`), `architect` (role `architect`), `worker` (role `developer`), solving the "`hao formation` rejects duplicate panes when coordinator and tech lead share a pane" problem.
  - Role forbidden areas are written into `roles.md` for each role ("what it never does"), used by anchor injection and the delivery gate.
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-p1`, branch `feat/hao-p1-team-guidance`. Use absolute paths for all reads/writes. **Never touch the main checkout, do not push, do not merge.**

## Collaboration rules

(Do not change after kickoff)

hao invocation: `python3 /Users/spoon/.claude/skills/hao/scripts/hao <command>`. Usage in `/Users/spoon/.claude/skills/hao/SKILL.md`, workflow in `references/workflow.md` in the same directory. Tech lead also coordinator, communicates directly with human.

| Position | Name | Pane |
|---|---|---|
| Architect | orion | `w2:pFC` |
| Tech lead and coordinator | quill | `w2:p1` |
| Developer | verse | `w2:p9` |

**Waiting (applies to roles that wait on others)**

1. Dispatch: `python3 /Users/spoon/.claude/skills/hao/scripts/hao ask <peer pane> "<task>" --mode file --max-lines <N> --timeout <T> --json`, record the returned `shortid`.
2. Immediately use Bash tool **background execution** (`run_in_background: true`) to run: `python3 /Users/spoon/.claude/skills/hao/scripts/hao wait <peer pane> --token <shortid> --mode file --timeout <T> --json`, then end this turn; continue when the background command returns.
3. When the returned `status` is `done`, the peer's reply is in `tail` (or `summary`). `exit 4` is timeout: use `herdr pane read <peer pane>` to inspect the peer screen, then decide the next step; **do not immediately redispatch**.
4. Do not wait in the foreground for more than 100 seconds. Do not use `--wake`.

**To the developer**: accept only task cards from the tech lead; change only files listed in the task card; every change starts with a failing test before code; delivery sheet states what changed, commands and output run, commit hash, unfinished items, and uncertainties.

**To the architect**: all replies ≤15 lines, conclusion first. Write the proposal in the "Proposal and acceptance criteria" section of this file (≤80 lines). Reply gives only the file path and a summary.

## Proposal and acceptance criteria

### 1. Scenario → formation decision table (detailed table in `workflow.md` + 2-line entry in `SKILL.md`)

- **Placement**: the full "3-question wizard + decision table" goes at the top of `hao/references/workflow.md` after the scale table; `hao/SKILL.md`'s "formation workflow" gets only a 2-line entry pointer, avoiding context bloat on every load and ensuring callers know to guide the user as soon as triggered.
- **3 questions before forming** (caller asks the user in order): ① is this a small task finished in one step, or split into multiple cards? ② how many panes are available (1 / 3 / 4+)? ③ does it involve security, interaction, performance, or pure docs/troubleshooting?
- **Draft decision table**:

| Scenario feature | Recommended shape / formation | Role assignment | Special gate |
|---|---|---|---|
| Single task finishable in tens of minutes | Lightweight (no formation) | Dispatch directly to 1 `low` role (`developer`/`debugger`/`docwriter`/`researcher`) | None |
| Multi-task goal, 3 panes (coordinator also tech lead) | Compact formation `compact` | `coordinator`=`techlead`, `architect`, `worker` (swappable by specialty) | As needed |
| Multi-task goal, 4 panes (fully separated duties) | Standard formation `standard` | `coordinator`=`orchestrator`, `architect`, `techlead`, `worker` | As needed |
| More than 12 cards or ≥3 parallel workers | Extended standard formation | Split tech lead into `projectmanager` + `reviewer`; each parallel worker gets 1 pane | As needed |
| Involves auth/permissions/boundaries · UI · performance · scoring | Add on top of the formation above | Add an independent `auditor` / `uxdesigner` / `analyst` / `evaluator` between G2 and G3 | Corresponding specialized gate |

### 2. Role forbidden areas (column 5 of `hao/references/roles.md` + `names.py` parsing)

- **Wording**: add a 5th column `Forbid` to the 5 role tables in `roles.md` (`| Role | Tier | Function group | Duty | Forbid |`); each of the 28 roles gets 1 hard red line ≤16 characters (e.g. `architect`: `never directly edit production code, never bypass gates`; `developer`: `never edit files outside the task card, never merge branches yourself`; `techlead`: `never change the architect's design, never trust self-reports`; `orchestrator`: `never distort handoffs in retelling, never do technical review yourself`).
- **Parsing and compatibility**: `hao/scripts/names.py:65–86` extends `_ROLE_ROW` to accept an optional 5th column (`(?:\|\s*([^|]+?)\s*)?`), writing into `ROLES[role]["forbid"]` (default `""`); existing 4-column test tables remain compatible, and `test_roles.py` enforces non-empty `forbid` for the 28 real roles.
- **Reuse in two places**: ① `build_prompt` anchor reads `ROLES[role]["forbid"]` directly; ② the `workflow.md` G2 delivery gate checklist adds "check diff and behavior against the target role's forbidden area in `roles.md`".

### 3. Role anchor injection (`hao/scripts/hao` `build_prompt` and `cmd_ask`)

- **Signature and location**: `build_prompt(task, token, result_path=None, text_only=False, tier=None, max_lines=None, role=None)` adds optional `role=None`; `cmd_ask` (around line 847) passes the parsed `role`.
- **Injection format**: when `role` is in `ROLES`, insert **exactly 1 line** (~30 tokens) after `[TASK <shortid>]` and before `--- TASK START ---`:
  `[ROLE <role> | duty: <duty>; forbid: <forbid>]` (if `forbid` is empty, omit `; forbid: ...`).
- **Compatibility**: when `role` is `None`, unknown, or an old hyphenated label (not in `ROLES`), no line is inserted; existing no-role behavior and `prompt_*.golden` stay byte-identical.
- **`top` tier also injects**: `top` tiers (such as `architect`/`arbiter`) are most at risk of overstepping into code during long sessions; 1 line is only ~30 tokens, far below rework cost, and all three tiers follow one rule with no exceptions.

### 4. `compact` 3-pane formation (`hao/references/roles.md` formation table)

- **Change**: directly add 3 rows to the formation table at `roles.md:64–69`: `| compact | coordinator also tech lead | techlead |`, `| compact | architect | architect |`, `| compact | worker | developer |` (key names keep backticks).
- **Automatic loading and duplicate panes**: `compact` (7 letters) and the 3 position names all satisfy `NAME_KEY_RE` (`^[a-z]{4,20}$`), so `names.py:105–142` **loads them automatically, with no need to change `names.py` or `cmd_formation`**. When calling `hao formation compact coordinator=<p1> architect=<p2> worker=<p3> --names a,b,c`, the 3 slots map to 3 distinct panes and naturally pass the `seen_panes` check; `standard` filling two slots with the same pane still exits 2 (one pane, one label).

### Acceptance criteria

1. **P1-1 role catalog and `compact` loading (machine-checked)**: all 28 roles in `names.ROLES` have non-empty `duty` and `forbid`; `names.FORMATIONS["compact"]` is `[("coordinator","techlead"),("architect","architect"),("worker","developer")]`; `hao formation compact ...` runs normally as a 3-pane formation without relaxing the duplicate-pane check.
   Command: `cd /Users/spoon/Code/.worktrees/skill-vault-p1/tests/hao && python3 -m unittest test_roles test_formation_cmd -v`
2. **P1-2 role anchor injection and byte-identical no-role output (machine-checked)**: a known `role` (including `top`/`mid`/`low`) injects 1 `[ROLE ...]` line after `[TASK ...]` in both `build_prompt` and `cmd_ask`, without affecting echo protection (`token not in prompt`) or `tail` extraction; `role=None`/unknown roles produce byte-identical output to `prompt_*.golden`.
   Command: `cd /Users/spoon/Code/.worktrees/skill-vault-p1/tests/hao && python3 -m unittest test_phase_roles_ask -v`
3. **P1-3 full regression and doc guards (machine-checked)**: full unit tests, offline `PATH` unit tests, doc command guards, and `hao/README.md` ≤ 200 lines all pass.
   Command: `cd /Users/spoon/Code/.worktrees/skill-vault-p1/tests/hao && python3 -m unittest discover -s . -p 'test_*.py' < /dev/null && wc -l /Users/spoon/Code/.worktrees/skill-vault-p1/hao/README.md`
4. **P1-4 doc readability and consistency (manual)**: `workflow.md` contains the 3-question wizard, scenario → formation decision table, and G2 forbidden-area check item; `SKILL.md` has a concise entry; the 28 forbidden lines are concise and non-contradictory, without old hyphenated role names.

### Risks

1. **The anchor is injected only once per `hao ask`**: it cannot constrain internal drift within one peer turn containing multiple tool calls; it needs to work together with state files, periodic session clearing, and G2 diff machine checks.
2. **Custom 4-column `roles.md` and the `hao/README.md` 200-line cap**: `_ROLE_ROW` must keep the 5th column optional so 4-column test fixtures are not broken; `hao/README.md` is currently exactly 200 lines, so mentioning `compact`/the anchor requires compressing lines to stay ≤ 200.

### Non-goals

- No per-turn conversation injection or always-on context sync, and no automatic history stitching by task id;
- Do not change `cmd_formation` to allow one pane to hold two roles (keep one pane, one label);
- No CLI interactive Q&A command, do not record models, and do not touch P2/P3/P4 scope.

## Task list

By dependency order T1 → T2 → T3 (the anchor depends on the forbidden-area field). T1 and T2 change code; T3 is docs only.

| ID | Goal | Scope | Acceptance reference | Status | Branch | Rejections |
|---|---|---|---|---|---|---|
| T1 | Role forbidden areas + compact formation (data + parsing) | `roles.md`, `names.py`, `tests/hao/test_roles.py`, `test_formation_cmd.py` | P1-1 | done | feat/hao-p1-team-guidance | 0 |
| T2 | Role anchor injection | `hao/scripts/hao`'s `build_prompt`, `cmd_ask`, `tests/hao/test_phase_roles_ask.py` | P1-2 | done | feat/hao-p1-team-guidance | 0 |
| T3 | Scenario decision table and docs | `workflow.md`, `SKILL.md`, `roles.md` forbidden-area wording notes, `hao/README.md` (≤200 lines) | P1-3, P1-4 | done | feat/hao-p1-team-guidance | 0 |

### Task card T1 — role forbidden areas + compact formation

- **Goal**: ① add the 5th column `Forbid` to all five role tables in `roles.md`; each of the 28 roles gets 1 hard red line ≤16 characters (orion's proposal gave four examples for architect/developer/techlead/orchestrator; fill the other 24 by duty); extend `names.py`'s `_ROLE_ROW` to accept an optional 5th column, writing into `ROLES[role]["forbid"]` (default `""`). ② add compact's three rows to the `roles.md` formation table (coordinator=techlead, architect, worker); loaded automatically.
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-p1`, branch `feat/hao-p1-team-guidance`. Use absolute paths for all reads/writes.
- **Change scope**: `hao/references/roles.md`, `hao/scripts/names.py`, `tests/hao/test_roles.py`, `tests/hao/test_formation_cmd.py`. Do not change `build_prompt`.
- **Steps (test first)**: ① write tests first: `test_roles` asserts non-empty `forbid` for 28 roles and compatibility with old 4-column tables (`forbid` is `""`); `names.FORMATIONS["compact"]` is `[("coordinator","techlead"),("architect","architect"),("worker","developer")]`; `test_formation_cmd` adds compact 3-pane dry-run works and standard with two same-pane slots still exits 2. ② run FAIL. ③ change roles.md and names.py. ④ run PASS.
- **Acceptance (P1-1)**: `cd tests/hao && python3 -m unittest test_roles test_formation_cmd -v` passes; `python3 -c '...names.FORMATIONS["compact"]...'` structure is correct.
- **Commit**: one commit, first line `feat(hao): role forbid list and the compact formation`, ending with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- **Timeout**: 900 seconds. **Delivery sheet** (≤20 lines): whether all 28 forbidden lines are present, how regex compatibility was done, compact structure, test count, commit hash, uncertainties.

### Task card T2 — role anchor injection

- **Goal**: `build_prompt(..., role=None)` adds optional `role`; when `role` is in `ROLES`, insert exactly 1 line `[ROLE <role> | duty: <duty>; forbid: <forbid>]` after `[TASK <shortid>]` and before `--- TASK START ---` (omit the forbid part if empty). `cmd_ask` passes the parsed `role`. When `role` is None/unknown/old hyphenated label, output is byte-identical. All three tiers top/mid/low inject.
- **Work directory and branch**: same as T1.
- **Change scope**: `hao/scripts/hao` (only `build_prompt` and the line in `cmd_ask` that passes role), `tests/hao/test_phase_roles_ask.py`. Change nothing else.
- **Steps (test first)**: ① write tests first: known role (including top/mid/low) injects 1 line at the right position, empty `forbid` omits the forbid part, `role=None`/unknown role byte-identical to `prompt_*.golden`, echo protection (`token not in prompt`). ② run FAIL. ③ change code. ④ run PASS.
- **Acceptance (P1-2)**: `cd tests/hao && python3 -m unittest test_phase_roles_ask -v` passes; golden tests have zero regression.
- **Commit**: one commit, first line `feat(hao): inject a one-line role anchor into the task brief`, ending as in T1.
- **Timeout**: 900 seconds. **Delivery sheet** (≤20 lines): injection format, three-tier behavior, no-role compatibility, test count, commit hash, uncertainties.

### Task card T3 — scenario decision table and docs

- **Goal**: ① add "3 questions before forming + scenario → formation decision table" (orion's 5-level table) to the top of `workflow.md`, and add "check diff and behavior against the target role's forbidden area in `roles.md`" to the G2 delivery gate checklist. ② add a 2-line entry pointer to `SKILL.md`'s formation workflow. ③ add the meaning and wording of the "Forbid column" to the `roles.md` intro. ④ mention compact and the anchor in `hao/README.md` (compress elsewhere first to stay ≤200 lines).
- **Work directory and branch**: same as T1.
- **Change scope**: `hao/references/workflow.md`, `hao/SKILL.md`, `hao/references/roles.md`, `hao/README.md`. Do not change code.
- **Acceptance (P1-3, P1-4)**: `cd tests/hao && python3 -m unittest test_doc_commands test_phase_d9` passes; `wc -l hao/README.md` ≤ 200; full unit tests pass in both modes; decision table has 3 questions and 5 levels, 28 forbidden lines have no old hyphenated role names.
- **Commit**: one commit, first line `docs(hao): scenario decision table and role forbid docs`, ending as in T1.
- **Timeout**: 600 seconds. **Delivery sheet** (≤20 lines): what changed in each doc, README line count, acceptance output, commit hash, uncertainties.

## Execution record

| Time | Gate | Conclusion | Reason |
|---|---|---|---|
| 2026-12-05 | G0 requirements confirmation | Confirmed | User decided to proceed with P1; #20 already merged |
| 2026-12-05 | G1 proposal gate (P1) | Pass | orion: proposal fully covered, machine-checkable, reasonable dependency order, no scope expansion. Also note T2 acceptance adds two assertions: the prompt actually sent by cmd_ask contains the anchor, and tail extraction does not include the anchor |
| 2026-12-05 | G2 delivery gate T1 | Pass | quill rerun: all 28 role forbid values non-empty and ≤16 characters; 4-column old tables compatible (forbid is `""`); compact's three tuples correct; compact dry-run works, standard with two same-pane slots still exits 2; all 595 tests pass in both modes. Commit deac20a. verse corrected the card's typo that FORMATIONS should be a dict not a list; correct |
| 2026-12-05 | G2 delivery gate T2 | Pass | quill rerun: anchor is exactly 1 line after [TASK] and before --- TASK START ---; all three tiers consistent; role=None/unknown/old tech-lead byte-identical, golden untouched; all 600 tests pass in both modes; coverage 93.6%. Commit c5e69bb. The two assertions orion requested (actual sent prompt contains anchor, tail does not contain anchor) were added by verse and pass |
| 2026-12-05 | G2 delivery gate T3 | Pass | quill rerun: workflow.md contains 3 questions before forming and 5-level decision table, G2 forbidden-area check item; SKILL.md entry 2 lines; README exactly 200 lines; doc guards pass; all 600 tests pass in both modes; no old hyphenated role names. Commit a65d9e6 |
| 2026-12-05 | G3 final review (P1) | Pass | orion: 28 forbidden lines complete and reasonable, _ROLE_ROW 5th-column compatibility holds, anchor position and no-role byte-identical behavior hold, compact does not relax duplicate-pane check, docs consistent and README exactly 200 lines, no scope expansion. The whole PR (11 files) is deliverable |
| 2026-12-05 | G4 acceptance | Waiting for human | quill pushes and converts #21 to a regular PR, waiting for the user to merge; then start the P2 proposal |
