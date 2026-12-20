# hao: tiered-role collaboration skill design (v3)

> Status: v3 authorized by the user, implementation starts 2026-11-26 (branch `feat/hao-skill`). Earlier design is `2026-11-22-herdr-agent-ops-design.md` (v33, implemented and merged).
> v2: roles changed to a tiered catalog, naming decoupled from role. v3: role catalog expanded from 11 to 27 (selected after online research into industry divisions).

## 1. Goal

Rename `herdr-agent-ops` to **`hao`**; reposition from "herdr agent ops" to "tiered multi-agent collaboration" — herdr is only the transport. Centered on three things: **roles, collaboration, workflow**.

Background (user request): three-tier model collaboration —

| Tier | Duty | token |
|---|---|---|
| Top | Overall planning, design, final review | Most limited; spend only on the hardest parts |
| Middle | Decomposition planning, design refinement, initial review | More ample |
| Bottom | Implementation, optimization | Almost unlimited |

The skill's job is to make "expensive models spend only on the hardest parts": input to expensive models should be short, and output constrained short; mechanical glue is done by cheaper models or the caller.

## 2. Rename (hard break, no compatibility layer)

- Directory `herdr-agent-ops/` → `hao/`; `tests/herdr-agent-ops/` → `tests/hao/`
- `SKILL.md` `name: hao`; `description` centered on "tiered multi-agent collaboration (plan / decompose / implement / review)", with herdr as a prerequisite
- Root `README.md` index, embedded paths and explanatory text in scripts (`hao_command()`, help text), `references/*.md`
- CLI name unchanged (still `hao`); historical design docs (5 already-merged docs under `docs/superpowers/`) stay untouched
- Outside the repo: installed copies are synced by the user (`hao` enters the skill library; remove old name `herdr-agent-ops`)

## 3. Roles: one tiered catalog

### 3.1 Labeling — naming decoupled from role

Pane label format is **`hao-<name>-<role>`**:

- `name` is the agent codename, chosen independently of role (`hao suggest "<task>"` stays as-is, picking from the glossary by task keywords).
- `role` is an independent field from the role catalog. `hao name <target> <name> --role <role>`; the value must be a catalog role, otherwise returns 2 and lists available roles.
- After restart, `hao restore` restores the role too; rerunning `hao name` without `--role` preserves the existing role.
- `hao list` / `hao status` show role and tier.
- Existing non-role scopes (such as `hao-verse-ops`) still parse, treated as "no role".
- Role segment length limit in labels widened from 12 characters to 20 (to fit role names such as `frontend-developer`).

### 3.2 Role catalog (initial 27, extensible)

All role names are at least 7 characters, so they cannot be confused with agent names (4–6 characters).

**Decision — top `top`** (planning, design, final review)

| Role | Duty |
|---|---|
| `strategist` | Direction decisions, option trade-offs |
| `product-manager` | Requirements and scope, priorities |
| `planner` | Expand requirements into specifications and acceptance criteria |
| `architect` | Overall architecture and technical design |
| `arbiter` | Final review and adjudication |

**Coordination — middle `mid`** (decomposition, liaison)

| Role | Duty |
|---|---|
| `project-manager` | Decompose tasks, schedule, dispatch |
| `orchestrator` | Routing and orchestration across agents |
| `synthesizer` | Synthesize multi-party results, condense upward |

**Design review — middle `mid`** (refinement, initial review)

| Role | Duty |
|---|---|
| `designer` | Refine design, interfaces, and data structures |
| `ux-designer` | Interaction and experience design |
| `reviewer` | Initial review, code review |
| `evaluator` | Assess output quality, give scores and evidence |
| `analyst` | Research and analysis, locate problems |
| `auditor` | Security and compliance audit |

**Implementation — bottom `low`** (build, optimize)

| Role | Duty |
|---|---|
| `developer` | Implement features |
| `frontend-developer` | Frontend implementation |
| `backend-developer` | Backend implementation |
| `debugger` | Locate and fix defects |
| `refactorer` | Refactoring and optimization |
| `test-engineer` | Write tests and verify |

**Support — bottom `low`** (information and infrastructure)

| Role | Duty |
|---|---|
| `explorer` | Search the codebase |
| `researcher` | Search materials and research |
| `doc-writer` | Docs, explanations, examples |
| `devops-engineer` | Deployment, ops, infrastructure |
| `data-engineer` | Data pipelines, storage |
| `prompt-engineer` | Prompt design and optimization |
| `memory-curator` | Organize knowledge and memory |

The catalog is data, stored in `references/roles.md` (one table: role, tier, function group, duty). Adding a role requires only one row in the table; tiers are only `top` / `mid` / `low`.

### 3.3 Research basis

Roles are a merge and selection of the following sources (roles with the same name or near-synonyms merged into one):

- MetaGPT's "software company" five roles: product manager, architect, project manager, engineer, QA engineer (arxiv.org/html/2308.00352v6)
- BMAD Method: analyst, product manager, architect, UX designer, Scrum Master, developer, QA, orchestrator (docs.bmad-method.org/start/how-bmad-works)
- Anthropic's Planner / Generator / Evaluator three roles (shiplight.ai/blog/planner-generator-evaluator-multi-agent-qa)
- Orchestration patterns: orchestrator / worker, researcher, coder, reviewer, synthesizer, memory curator (explainx.ai/blog/multi-agent-orchestration-patterns-guide-2026)
- Built-in subagents of Claude Code and Codex: Explore, Plan, General-purpose; worker, explorer, reviewer, docs researcher
- awesome-claude-code-subagents: 10 categories, 173 expert roles total (github.com/VoltAgent/awesome-claude-code-subagents)

Excluded are experts split by language, framework, or cloud platform (such as `typescript-pro`, `terraform-engineer`) and business roles (such as `legal-advisor`, `content-marketer`) — they are domain specialization, not collaboration function; add them to the catalog as needed.

## 4. Collaboration: choose brief by tier

**Role says "what to do"; tier decides "how to dispatch".** `hao ask` reads the role from the target label, looks up the tier, and selects brief verbosity and output limit accordingly; `--max-lines N` overrides the output limit.

| Target tier | Brief | Default output limit |
|---|---|---|
| `top` | Compact: task body + one completion rule sentence | Conclusion first, no more than 15 lines |
| `mid` | Standard | No more than 40 lines |
| `low` or no role | Full protocol (current) | Unlimited |

- Completion signal protocol unchanged (print sentinel first, then call `hao done` as appropriate; approval-type peers use `--text-only`), only wording varies with brief verbosity. The compact template also follows "sentinel first".
- **Implementation correction (2026-11-26, noted at acceptance)**: `mid` and `low` (and no-role targets) share the same full brief, differing only in default output limit — `mid` adds one line "output requirement: ... no more than 40 lines". Only `top` uses the compact brief. The middle tier is not separately condensed: the protocol explanation in the full brief is exactly what middle models rely on to report reliably, and saving one hundred-odd tokens is not worth the non-compliance risk. Read "Standard" in the table accordingly.
- Other commands (`wait` / `done` / `cancel` / `abort` / `stop` / `clean`, etc.) unchanged.

## 5. Workflow (written in docs, no pipeline commands added)

`SKILL.md` uses the tiered flow as the main workflow, details in `references/workflow.md`:

```
1 Plan      strategist / product-manager / planner / architect   produce proposal and acceptance criteria
2 Decompose project-manager                                    split proposal into task list
3 Implement developer etc.                                   multiple in parallel; project-manager dispatches and waits
4 Initial review reviewer / evaluator / auditor            if rejected, assign debugger to fix then return to 4
5 Final review arbiter                                     only look at conclusions and must-fix items
```

Each step states: who dispatches, what command, how artifacts reach the next step (`summary` or report path), how to handle failure (peer blocked by approval → hand to user; timeout → `cancel` or `abort`).
Orchestration is done by the caller (usually project-manager); top roles appear only in step 1 and step 5.

## 6. Non-goals

- No "automatic context stitching by task id", no pipeline commands, no summary-length tiering — the user explicitly said "mainly roles, collaboration, workflow, not that complex".
- No naming constrained by role (user requires naming decoupled from role).
- Do not record which model an agent uses.

## 7. Acceptance criteria

1. After rename, no live reference to `herdr-agent-ops` remains in the repo (historical docs excepted); root README index and doc guard tests all pass.
2. `hao name w2:p9 moth --role frontend-developer` yields label `hao-moth-frontend-developer`; `--role foo` returns 2 and lists available roles; role persists after `hao restore`; rerun without `--role` preserves role.
3. All 27 roles usable via `--role`, each choosing brief by tier; adding a custom role row to `roles.md` makes it usable immediately.
4. Dispatch the same task to `top` / `mid` / `low` roles respectively; prompt length and output limit match the section 4 table; `--max-lines` overrides defaults.
5. `hao list` / `hao status` correctly show role, function group, and tier.
6. Live: one-shot instances named with roles of each of the three tiers can complete dispatched tasks; prompts dispatched to `top` are noticeably shorter than to `low`.
7. Unit tests pass in all three run modes (normal, herdr unreachable, integration smoke).
