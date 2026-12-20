# hao P1 design: scenario guidance and role anchoring

> Status: **proposal under review, not implemented** (2026-12-05). This file contains only orion's proposal and acceptance criteria for user review; after approval, split into cards for implementation.
> Goal: scenario → formation decision table, role forbidden areas, role anchor injection, and the compact 3-pane formation.

## Proposal and acceptance criteria

### 1. Scenario → formation decision table (detailed in `workflow.md` + 2-line entry in `SKILL.md`)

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

## Complexity and extensibility assessment (added during user review)

**Complexity: low.** The scenario decision table and compact formation are pure docs/data (0 code); role forbidden areas are ~10 lines (`roles.md` 5th column + `names.py` regex extension); anchor injection is ~15 lines (`build_prompt` + `cmd_ask`). Only two places need care: changing `names.py`'s `_ROLE_ROW` regex to an optional 5th column (done badly it breaks parsing of 28 roles and test fixtures), and `hao/README.md` is already at 200 lines (adding notes requires compressing elsewhere). Overall 1–2 commits, 30–50 lines of code, about 100 lines of tests.

**Extensibility: good, data-driven.** Add new scenario = add a row to the decision table; add new role = add a row to `roles.md` (including forbid column); add new formation = add a few rows to the formation table (like compact). Forbidden areas are defined once in `ROLES[role]["forbid"]` and reused in multiple places (anchor, G2 gate). No new abstraction layer is introduced; this matches hao's style of "catalog is data, adding a row takes effect".

**Extensibility limits (as stated)**: the anchor is a static line (role name + duty + forbid), no dynamic content; adding fields later requires restraint (each adds tokens); the decision table is static documentation and scenario classification is maintained by hand; forbidden areas are text, not executable rules, and work through the G2 gate and anchor reminder, not automatic enforcement — making them hard blocks is another scale of work, out of scope for this proposal.

**User has approved starting work (2026-12-05).**
