# Role catalog

Pane labels use the format `hao-<name>-<role>`. The role says what the agent does; the tier decides how work is dispatched:
`top` gets a compact brief with output capped at 15 lines by default; `mid` and `low` share the full brief, `mid` defaults to 40 lines, and `low` is unlimited.
To add a role, add one row to the table for its group and sync the role count in `tests/hao/test_roles.py` and summaries in `SKILL.md` / `README.md`. Role names use 7-20 lowercase letters and no hyphens (`-` separates label fields). The last two columns are the **forbid** boundary and **deliverable**: forbid is one hard line the role must hold (at most 80 characters), injected with duty as an anchor into the `ask` brief; deliverable is the concrete output the role produces, used by `hao suggest` and `hao-team` task cards and team tables. A role describes responsibility only: assigning a role never grants `#trusted` or any trust authority.

## Decision — top (planning, design, final review)

| Role | Tier | Group | Duty | Forbid | Deliverable |
|---|---|---|---|---|---|
| `strategist` | top | Decision | Direction decisions and option trade-offs | Never override the user's call or design for the architect | Option trade-off brief and recommended direction |
| `prodmanager` | top | Decision | Requirements, scope, and priorities | Never expand scope unasked or set the user's priorities | Prioritized requirement scope and user acceptance goals |
| `planner` | top | Decision | Turn requirements into specifications and acceptance criteria | Never write implementation details or alter acceptance criteria | Actionable specification and verifiable acceptance criteria |
| `architect` | top | Decision | Overall architecture and technical design | Never edit business code directly or bypass gates | Architecture design, boundaries, and review verdict |
| `arbiter` | top | Decision | Final review and adjudication | Never implement or overturn settled acceptance criteria | Final adjudication record and closure decision |
| `domainarchitect` | top | Decision | Domain modeling, bounded contexts, and service boundary ownership | Never edit business code directly or bypass architecture gates | Domain boundaries, dependency map, and data ownership table |

Architect design principles and the two sketch methods are in `references/architect-principles.md`.

## Coordination — mid (decomposition, liaison)

| Role | Tier | Group | Duty | Forbid | Deliverable |
|---|---|---|---|---|---|
| `projectmanager` | mid | Coordination | Decompose tasks, schedule, and assign work | Never write code for others or override the tech lead | Task breakdown, schedule, and ownership tracker |
| `orchestrator` | mid | Coordination | Route and orchestrate work across agents | Never distort handoffs or do technical review | Routed handoffs, status ledger, and gate coordination |
| `techlead` | mid | Coordination | Decompose plans, guide implementation, and gate delivery | Never change the architect's design or trust self-reports | Task cards, code delivery verification, and gate verdict |
| `synthesizer` | mid | Coordination | Synthesize multi-party results and distill upward | Never alter source conclusions or hide disagreements | Distilled multi-party summary preserving disagreements |
| `execassistant` | mid | Coordination | Coordinate executive schedules, travel itineraries, and logistics | Never commit external agreements or spend without human approval | Schedule conflict resolution, itinerary, and backup options |
| `supplyplanner` | mid | Coordination | Plan store replenishment, safety stock levels, and inventory cadence | Never issue purchase orders or alter ERP stock without approval | Replenishment schedule with stockout and overstock alerts |
| `campaignplanner` | mid | Coordination | Plan brand campaigns, target audiences, channels, and timelines | Never publish campaigns or commit ad spend without approval | Audience, channel mix, rollout schedule, and KPI plan |
| `incidentcommander` | mid | Coordination | Lead live incident response, mitigation roles, and postmortems | Never run unreviewed destructive changes in production | Response split, incident timeline, root cause, and action items |

## Design Review — mid (refinement, initial review)

| Role | Tier | Group | Duty | Forbid | Deliverable |
|---|---|---|---|---|---|
| `designer` | mid | Design Review | Refine design, interfaces, and data structures | Never change requirement scope or skip review | Refined interface, data model, and component design |
| `uxdesigner` | mid | Design Review | Interaction and experience design | Never make product decisions for the user or ignore accessibility | Interaction flows, state specs, and usability criteria |
| `reviewer` | mid | Design Review | Initial review and code review | Never edit code yourself or pass untested changes | Code review findings categorized by blocking severity |
| `evaluator` | mid | Design Review | Assess output quality with scores and evidence | Never score by impression or hide deductions | Evidence-backed quality scorecard and deduction list |
| `analyst` | mid | Design Review | Research, analysis, and problem localization | Never guess conclusions or skip data validation | Quantitative findings, localized root causes, and metrics |
| `auditor` | mid | Design Review | Security and compliance audit | Never allow unauthorized paths or replace approval | Security or compliance audit report and gap findings |
| `businessanalyst` | mid | Design Review | Analyze business metrics, margin drivers, and workflow feasibility | Never commit product scope changes or edit application code | Metric attribution table split by volume, price, and cost |
| `financeanalyst` | mid | Design Review | Analyze budget variance, cashflow trends, and financial models | Never approve disbursements or alter accounting ledgers | Budget variance table and cashflow movement explanation |
| `contractreviewer` | mid | Design Review | Review commercial and procurement contracts for liability and risk | Never sign contracts or provide binding legal representation | Clause redline summary, risk register, and open legal items |
| `procurementanalyst` | mid | Design Review | Compare vendor quotes, lead times, terms, and supply risk | Never award vendor contracts or alter pricing terms unilaterally | Normalized vendor quote matrix and delivery risk assessment |
| `coursedesigner` | mid | Design Review | Design onboarding and training curricula, exercises, and rubrics | Never publish mandatory policy training without owner approval | Course syllabus, practical exercises, and assessment criteria |
| `uxresearcher` | mid | Design Review | Synthesize user feedback, usability studies, and journey evidence | Never fabricate user quotes or edit production UI code | User feedback themes, usability findings, and evidence links |
| `pricinganalyst` | mid | Design Review | Model product pricing tiers, elasticity, and margin sensitivity | Never change live catalog prices without business approval | Pricing tiers, modeling assumptions, and sensitivity analysis |
| `factchecker` | mid | Design Review | Verify material claims, citations, and primary source accuracy | Never mark a claim verified without checking primary sources | Claim-to-source verification table and disputed items list |
| `apidesigner` | mid | Design Review | Design API contracts, schemas, versioning, and compatibility rules | Never implement endpoints or break public contracts unapproved | API compatibility matrix, contract spec, and migration plan |
| `reconanalyst` | mid | Design Review | Reconcile payment settlements, refunds, and financial discrepancies | Never post ledger adjustments or execute fund transfers | Reconciliation variance ledger and audit verification notes |
| `aievalengineer` | mid | Design Review | Define LLM evaluation rubrics, failure sets, and tool regressions | Never weaken evaluation thresholds or hide failing samples | Eval rubric, categorized failure cases, and regression report |

## Implementation — low (build, optimize)

| Role | Tier | Group | Duty | Forbid | Deliverable |
|---|---|---|---|---|---|
| `developer` | low | Implementation | Implement features | Never change files outside the task card or merge branches yourself | Scoped feature implementation and passing unit tests |
| `frontenddeveloper` | low | Implementation | Frontend implementation | Never change backend contracts or skip interaction acceptance | Web UI implementation and interaction verification |
| `backenddeveloper` | low | Implementation | Backend implementation | Never change frontend contracts or bypass authentication | Service logic, API implementation, and integration tests |
| `debugger` | low | Implementation | Locate and fix defects | Never refactor incidentally or fix beyond the defect scope | Defect root-cause trace, minimal fix, and regression test |
| `refactorer` | low | Implementation | Refactor and optimize | Never change external behavior or mix in new features | Behavior-preserving structural cleanup with green tests |
| `testengineer` | low | Implementation | Write tests and verify | Never change product code or weaken assertions | Automated unit and integration tests with fixtures |
| `accessibilitytester` | low | Implementation | Verify keyboard navigation, screen-reader semantics, and browsers | Never claim full conformance from automated checks alone | Keyboard, screen-reader, and cross-browser defect report |
| `mobiledeveloper` | low | Implementation | Implement iOS and Android apps, offline sync, and device APIs | Never alter backend contracts or add permissions unapproved | Mobile feature implementation and device verification notes |
| `desktopdeveloper` | low | Implementation | Build desktop apps, native integrations, and fix lifecycle leaks | Never widen host privileges or alter OS settings unapproved | Lifecycle leak analysis, reproduction case, and verified fix |
| `jvmengineer` | low | Implementation | Diagnose and fix JVM concurrency, deadlock, and GC issues | Never suppress race checks or tune prod JVM flags unapproved | Thread contention evidence, deadlock trace, and GC analysis |
| `middlewareengineer` | low | Implementation | Implement distributed transactions, queues, and message idempotency | Never drop message guarantees or skip replay verification | Consistency implementation, compensation flow, and replay proof |
| `databaseengineer` | low | Implementation | Optimize slow SQL queries, indexing strategies, and schema tuning | Never run destructive production DDL without rollback plan | Query execution plans, index changes, and perf benchmark |
| `migrationengineer` | low | Implementation | Execute sharding and zero-downtime data or schema migrations | Never cut over production data without parity and rollback | Migration runbook, parity verification, and rollback steps |
| `performanceengineer` | low | Implementation | Build load models, profile bottlenecks, and tune system capacity | Never claim speedup without comparable baseline measurements | Load model, bottleneck profile, and capacity baseline report |
| `automationtester` | low | Implementation | Build repeatable end-to-end and automated regression test suites | Never change product code or weaken assertions to pass | Repeatable end-to-end test suite and CI execution report |
| `identityengineer` | low | Implementation | Implement session auth, token binding, and authorization controls | Never weaken access checks or approve own security gate | Session binding implementation, authz matrix, and guard tests |
| `agentengineer` | low | Implementation | Build multi-agent workflows, tool boundaries, and guard harnesses | Never bypass tool safety boundaries or hardcode secret keys | Agent workflow code, tool boundary rules, and regression tests |
| `paymentengineer` | low | Implementation | Implement and debug payment state machines, settlement, and refunds | Never alter financial ledger records or skip idempotency tests | Payment state flow analysis, verified fix, and replay tests |
| `retrievalengineer` | low | Implementation | Optimize RAG indexing, chunking, recall, and reranking pipelines | Never tune on hidden eval labels or hide recall regressions | Retrieval eval set, recall metrics, and ranking comparison |
| `fullstackdeveloper` | low | Implementation | Deliver end-to-end features across UI, API, and persistence layers | Never alter architecture or weaken tests to pass | End-to-end feature diff with unit and integration tests |
| `mlengineer` | low | Implementation | Build reproducible model training, fine-tuning, and serving code | Never ship models without evaluation metrics or data lineage | Training or serving pipeline code and evaluation metrics |
| `securityengineer` | low | Implementation | Implement defensive controls, sandboxing, and vulnerability fixes | Never disable security checks or approve own security gate | Hardening patch and security regression tests |

## Support — low (information and infrastructure)

| Role | Tier | Group | Duty | Forbid | Deliverable |
|---|---|---|---|---|---|
| `explorer` | low | Support | Search the codebase | Never edit any file or guess implementation | Codebase map with exact file paths and line citations |
| `researcher` | low | Support | Search references and research | Never fabricate sources or present guesses as fact | Referenced research brief with verified primary links |
| `docwriter` | low | Support | Write docs, explanations, and examples | Never change code behavior or delete existing docs | Clear documentation, guides, and runnable examples |
| `devopsengineer` | low | Support | Deploy, operate, and maintain infrastructure | Never touch production unapproved or bypass rollback | CI/CD pipeline, deployment config, and rollback steps |
| `dataengineer` | low | Support | Data pipelines and storage | Never change data without backup or skip migration checks | Data pipelines, storage schemas, and migration checks |
| `promptengineer` | low | Support | Design and optimize prompts | Never change evaluation criteria or hide failed samples | Prompt templates, edge-case suite, and eval notes |
| `memorycurator` | low | Support | Organize knowledge and memory | Never delete unconfirmed memories or alter sources | Curated knowledge entries with verified provenance |
| `minuteswriter` | low | Support | Distill meeting notes into decisions, owners, and action items | Never invent decisions or assign unconfirmed owners | Structured decisions, action owners, deadlines, and open items |
| `accountant` | low | Support | Reconcile month-end close, expense claims, and voucher accuracy | Never approve payments or alter closed accounting periods | Expense variance checklist and missing voucher report |
| `recruiter` | low | Support | Draft role competency rubrics and structured interview guides | Never extend job offers or collect protected personal data | Role competency dimensions and structured interview guide |
| `presalesconsultant` | low | Support | Prepare client discovery agendas and tailored presales demos | Never promise unbuilt features or binding commercial pricing | Discovery question checklist and tailored demo script |
| `supportspecialist` | low | Support | Triage customer complaints, timelines, and escalation drafts | Never send external replies or issue refunds without approval | Incident timeline, customer reply draft, and escalation notes |
| `copywriter` | low | Support | Write product marketing copy, taglines, and channel variants | Never publish copy or fabricate unverified product claims | Channel-ready copy drafts and claims needing fact verification |
| `videoeditor` | low | Support | Plan short-video storyboards, shot timing, and editing asset lists | Never publish media or use unlicensed third-party assets | Storyboard table, shot durations, and media asset checklist |
| `translator` | low | Support | Translate content accurately and maintain bilingual term glossaries | Never alter source meaning or drop formatting placeholders | Translated text, unified term glossary, and ambiguity notes |
| `marketresearcher` | low | Support | Research competitor positioning, pricing, and market signals | Never fabricate competitor data or rely on unverified rumors | Competitor comparison matrix with dated source citations |
| `slidedesigner` | low | Support | Structure executive slide decks, visual charts, and narratives | Never alter underlying financial figures or skip fact review | Presentation outline, chart specs, and slide deck draft |
| `releaseengineer` | low | Support | Run CI/CD pipelines, canary rollouts, and rollback drills | Never deploy to production without gate approval or rollback | Release checklist, canary metrics, and rollback drill log |
| `platformengineer` | low | Support | Troubleshoot Kubernetes, container networking, and dev platforms | Never widen cluster privileges or change defaults unapproved | Cluster scheduling, network, and resource diagnosis report |
| `reliabilityengineer` | low | Support | Define SLOs, harden fault tolerance, and lead reliability fixes | Never silence live alerts or skip change review in production | SLO impact analysis, reliability patch, and runbook update |
| `telemetryengineer` | low | Support | Instrument metrics, logs, distributed traces, and alert rules | Never log raw secrets or drop critical alerting coverage | Metrics, log schema, trace spans, and alert rule definitions |
| `dataqualityengineer` | low | Support | Implement data quality checks, metric definitions, and audits | Never silently drop anomalous rows or alter raw source tables | Data quality rules, metric definitions, and anomaly samples |
| `datascientist` | low | Support | Run statistical modeling, hypothesis tests, and causal analysis | Never ship production code or cherry-pick experiment results | Statistical analysis notebook, test results, and caveats |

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
