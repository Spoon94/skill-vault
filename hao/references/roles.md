# Role catalog

Pane labels use the format `hao-<name>-<role>`. The role says what the agent does; the tier decides how work is dispatched:
`top` gets a compact brief with output capped at 15 lines by default; `mid` and `low` share the full brief, `mid` defaults to 40 lines, and `low` is unlimited.
To add a role, add one row to the table for its group. Role names use 7-20 lowercase letters and no hyphens (`-` separates label fields). The last column of each table is the **forbid** boundary: one hard line the role must hold (at most 80 characters). `ask` injects it with the duty as an anchor into the brief, and the delivery gate checks against it too.

## Decision — top (planning, design, final review)

| Role | Tier | Group | Duty | Forbid |
|---|---|---|---|---|
| `strategist` | top | Decision | Direction decisions and option trade-offs | Never override the user's call or design for the architect |
| `prodmanager` | top | Decision | Requirements, scope, and priorities | Never expand scope unasked or set the user's priorities |
| `planner` | top | Decision | Turn requirements into specifications and acceptance criteria | Never write implementation details or alter acceptance criteria |
| `architect` | top | Decision | Overall architecture and technical design | Never edit business code directly or bypass gates |
| `arbiter` | top | Decision | Final review and adjudication | Never implement or overturn settled acceptance criteria |

Architect design principles and the two sketch methods are in `references/architect-principles.md`.

## Coordination — mid (decomposition, liaison)

| Role | Tier | Group | Duty | Forbid |
|---|---|---|---|---|
| `projectmanager` | mid | Coordination | Decompose tasks, schedule, and assign work | Never write code for others or override the tech lead |
| `orchestrator` | mid | Coordination | Route and orchestrate work across agents | Never distort handoffs or do technical review |
| `techlead` | mid | Coordination | Decompose plans, guide implementation, and gate delivery | Never change the architect's design or trust self-reports |
| `synthesizer` | mid | Coordination | Synthesize multi-party results and distill upward | Never alter source conclusions or hide disagreements |

## Design Review — mid (refinement, initial review)

| Role | Tier | Group | Duty | Forbid |
|---|---|---|---|---|
| `designer` | mid | Design Review | Refine design, interfaces, and data structures | Never change requirement scope or skip review |
| `uxdesigner` | mid | Design Review | Interaction and experience design | Never make product decisions for the user or ignore accessibility |
| `reviewer` | mid | Design Review | Initial review and code review | Never edit code yourself or pass untested changes |
| `evaluator` | mid | Design Review | Assess output quality with scores and evidence | Never score by impression or hide deductions |
| `analyst` | mid | Design Review | Research, analysis, and problem localization | Never guess conclusions or skip data validation |
| `auditor` | mid | Design Review | Security and compliance audit | Never allow unauthorized paths or replace approval |

## Implementation — low (build, optimize)

| Role | Tier | Group | Duty | Forbid |
|---|---|---|---|---|
| `developer` | low | Implementation | Implement features | Never change files outside the task card or merge branches yourself |
| `frontenddeveloper` | low | Implementation | Frontend implementation | Never change backend contracts or skip interaction acceptance |
| `backenddeveloper` | low | Implementation | Backend implementation | Never change frontend contracts or bypass authentication |
| `debugger` | low | Implementation | Locate and fix defects | Never refactor incidentally or fix beyond the defect scope |
| `refactorer` | low | Implementation | Refactor and optimize | Never change external behavior or mix in new features |
| `testengineer` | low | Implementation | Write tests and verify | Never change product code or weaken assertions |

## Support — low (information and infrastructure)

| Role | Tier | Group | Duty | Forbid |
|---|---|---|---|---|
| `explorer` | low | Support | Search the codebase | Never edit any file or guess implementation |
| `researcher` | low | Support | Search references and research | Never fabricate sources or present guesses as fact |
| `docwriter` | low | Support | Write docs, explanations, and examples | Never change code behavior or delete existing docs |
| `devopsengineer` | low | Support | Deploy, operate, and maintain infrastructure | Never touch production unapproved or bypass rollback |
| `dataengineer` | low | Support | Data pipelines and storage | Never change data without backup or skip migration checks |
| `promptengineer` | low | Support | Design and optimize prompts | Never change evaluation criteria or hide failed samples |
| `memorycurator` | low | Support | Organize knowledge and memory | Never delete unconfirmed memories or alter sources |

## Default formations

Roles are entries in the catalog; a **formation** chooses a few positions for a goal, and each position names a role. The default formation has four positions; the other roles are substitutes at the same tier. See `workflow.md` for the full workflow, gates, and handoff formats.

| Formation | Position | Role |
|---|---|---|
| `standard` | coordinator `coordinator` | `orchestrator` |
| `standard` | architect `architect` | `architect` |
| `standard` | techlead `techlead` | `techlead` |
| `standard` | worker `worker` | `developer` |
| `compact` | coordinator and techlead `coordinator` | `techlead` |
| `compact` | architect `architect` | `architect` |
| `compact` | worker `worker` | `developer` |

- The worker can be replaced by `frontenddeveloper`, `backenddeveloper`, `testengineer`, `debugger` (rework), or `docwriter` (docs only).
- For large goals, split the tech lead role in two: `projectmanager` decomposes and assigns work, and `reviewer` owns the delivery gate.
- Add a specialist reviewer for a targeted gate: `auditor` (security), `uxdesigner` (interaction), `analyst` (performance), or `evaluator` (quality scoring).
- Formation names and position names use lowercase letters only (4-20 characters) with no hyphens: `-` is the separator in the label protocol `hao-<name>-<role>`, so role names, agent names, formation names, and position names must not contain one. A hyphenated key in the data table makes hao fail immediately at startup.
- Positions may overlap; gates may not: whoever sets acceptance criteria must not gate against them, and whoever writes code must not review that code.
