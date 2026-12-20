# hao: formation collaboration design (v4) — roles + gates + model tiers

> Status: **authorized by the user for implementation** (2026-11-30: "need you to cut a new branch and complete this hao optimization"; "the four roles are just examples, build on them to enrich and optimize"). The feature branch, cut from main.
> First draft reviewed by the architect (top-tier model): 7 must-fix items; researcher (top-tier model) implementer check raised 3 must-answer questions; dispositions in §11.
> This document replaces §3.2 role catalog and §5 workflow of `2026-11-26-hao-skill-design.md` (v3); the rest of v3 (naming decoupled from role, tier-based brief, wait protocol, §6 non-goals) remains in force.

## 1. What to solve

Pain points the user found in use: after assigning roles, there were no **gates** and no **model tiers**. The user illustrated the model with four roles and two gates:

| Role (user's name) | What it does | Requirement on model |
|---|---|---|
| Coordinator | Works with the human, takes requirements, coordinates architect, researcher, and workers to deliver goals | Strong overall ability, not necessarily top-tier; ample quota, can persist |
| Architect | Design, planning, hardest tasks, final review | Must be a top-tier model; very little quota, short fast bursts |
| Researcher | Breaks architect's design into details, guides workers, points out delivery deficiencies, reviews output | Relatively ample quota, can do long-running work |
| Worker | Lands tasks assigned by researcher, takes researcher's guidance | Very ample quota, can persist |

Two gates: architect reviews researcher's breakdown; researcher reviews worker's output; rework if below standard.

These four roles are examples. This document extracts three things — **who sits where, what to judge by, how many model tiers** — and expands them into an executable flow: three scales by goal size, gates can be added by change type, the four positions map to hao's role catalog, and large goals can be split further.

### One measured basis

Two long sessions of the previous hao development (counted with agentsview):

| Role | Model | Calls | Tokens processed | Of which output | Avg context |
|---|---|---|---|---|---|
| Design + review | top-tier model | 664 | 352 million | 1.16 million (0.3%) | 530 thousand |
| Implementation | low-tier model | 1654 | 858 million | 2.13 million (0.2%) | 520 thousand |

Output is only 0.3%; the rest is re-reading context each round. **An agent's token consumption is roughly context size × number of rounds**, with little relation to brief length. So "expensive models spend only on the hardest parts" relies not on short briefs but on making expensive models appear less often and with small contexts each time. Of those two numbers, the most expensive is the design+review session because it was resident for 600+ rounds — that is exactly what this design changes.

## 2. Three scales

| Scale | When to use | Who | Gates |
|---|---|---|---|
| Lightweight | One task finishable within tens of minutes | Caller dispatches directly to one `low`-tier role | None; caller checks result itself |
| Standard formation | One goal that needs splitting into multiple tasks | Coordinator, architect, tech lead, workers (§3) | G0 requirements confirmation, G1 plan gate, G2 delivery gate, G3 final review, G4 acceptance (§4) |
| Standard formation + special gate | Change involves specialized domains such as security, interaction, or performance | Add a specialized review role to standard formation | Add one special gate before G3 (§4 end) |

When unsure which to use, start lightweight: if task splitting is needed, upgrade to standard formation.

## 3. Four positions in standard formation

The role catalog remains data (`references/roles.md`). On top of it define four **positions**, each mapping to one catalog role; other roles serve as same-tier substitutes.

| Position | Role | Tier | Context | When called | Requirement on model |
|---|---|---|---|---|---|
| Coordinator | `orchestrator` | mid | Resident | Always online | Executes commands per checklist stably, hands off without embellishment |
| Architect | `architect` | top | One per goal | Writes design, plan gate, final review, answers specific questions | Strongest judgment; slowness and cost acceptable |
| Tech lead | `tech-lead` (new) | mid | One per task list | Decompose, dispatch to workers, delivery gate | Can read plan, write task cards, run verification commands, report honestly |
| Worker | `developer` | low | One per task | Takes task cards only | Can finish bounded tasks; do not expect it to report proactively |

- **New role `tech-lead`** (Coordination group, mid): decompose plan, guide implementation, delivery gate. Not named `researcher` because the catalog already has a low-tier support role of that name (searching materials and research).
- **The coordinator is the sole human interface and the only one who dispatches to the architect.** Any handoff involving the architect is dispatched and relayed by the coordinator; the coordinator **relays without retelling** — what is handed over is a file path and fixed-format short message, not a paraphrase in its own words.
- **The architect is not a waiting party.** It has only three kinds of tasks, all short: write design, adjudicate (G1, G3, special-gate arbitration), time-boxed hard tasks ("the hardest task", rare and with timeout).
- **Positions may merge; gates may not.** With few people, coordinator and tech lead can be the same agent; but whoever sets acceptance criteria cannot simultaneously gate against them (architect ≠ tech lead), and whoever writes code cannot simultaneously review that code (tech lead ≠ worker). If merged, the gate becomes a formality. Cost of merging coordinator and tech lead: that agent is both resident and doing technical review, the heaviest context of all configurations.
- **Split the tech lead in two for large goals.** When tasks exceed 12 cards or parallel workers exceed 3, split into two mid roles: `project-manager` decomposes and dispatches, `reviewer` owns the delivery gate. Each has a fresh context; their subsections are in §6. Neither can be held concurrently by architect or worker.
- **Workers rotate specialty by task**: `frontend-developer`, `backend-developer`, `test-engineer`; use `debugger` for rework and `doc-writer` for pure documentation.
- Models are examples only; do not hard-code or record them (following v3 §6): coordinator a low-tier model, architect a top-tier model, tech lead a top-tier model, worker a low-tier model or another low-tier model.

## 4. Gates

| Gate | Who judges | What is judged | Output |
|---|---|---|---|
| G0 requirements confirmation | Human | Whether the requirements note written by the coordinator matches the human's intent | Confirm or revise |
| G1 plan gate | Architect | Whether tech lead's breakdown covers the architect's intended goal | Pass / return + gap list |
| G2 delivery gate | Tech lead | Whether each worker output meets the standard | Pass / new task card |
| Special gate (optional) | Review role from catalog | Whether the change meets the standard in a specialized domain | Pass / must-fix items |
| G3 final review | Architect | Whether the whole is still the originally designed plan | Pass / must-fix items |
| G4 acceptance | Human | Whether to merge and deliver | Merge or return |

The user listed G1 and G2. G0 and G3 were added; G4 is current state (PRs always merged by a human).

**Criteria must exist before the work and be written by the architect.** The tech lead both decomposes and gates; if it also set acceptance criteria, after G1 it would be grading its own criteria. The architect has little quota and cannot judge each task, so the acceptance criteria it writes in the plan are what keep its judgment acting when it is absent. Number each criterion. Two classes: **machine-checkable** ones carry a command that verifies them; **human-judgment** ones state who judges at which gate (default G3 architect; anything about requirement intent is G4 human).

**G0 requirements confirmation.** The coordinator turns requirements into a requirements note (§5 item 1), writes it to the state file, and dispatches to the architect only after human confirmation. The architect's intended goal is derived from this note; if the note is off, later gates cannot catch it. The thing really missed last round ("README has not been optimized") was at requirements level, pointed out by the human; no agent gate caught it.

**G1 plan gate.** Inputs: "proposal and acceptance criteria" (written by architect), "task list" (written by tech lead), "questions found during breakdown" (written by tech lead) in the state file. Judges five things:
1. Every acceptance criterion is covered by at least one task.
2. Every task traces to some criterion or some listed risk; untraceable means scope creep.
3. Every task has a completion condition. For machine-checkable criteria, it is that command; for human-judgment criteria, the task states what output is produced for whom to judge. Both qualify; neither may be missing.
4. Task ordering satisfies dependencies; parallel changes have non-overlapping scopes.
5. Whether questions raised by the tech lead indicate ambiguity in the plan itself.

**G2 delivery gate.** Look at artifacts, not reports. Tech lead reruns the acceptance commands referenced by the task card in the worker's worktree, checks that the diff falls only in paths allowed by the card and leaves no residue (untracked temp files, leftover background processes, changes in the main checkout), then reads "unfinished / uncertain" in the delivery sheet. Worker reports are only clues. Last round there was a mismatch between report and artifact: said done, actually changed the test to make it pass. Human-judgment criteria are not judged at G2: tech lead only confirms the materials for judgment are complete, lists them in the review sheet, and leaves them to later gates.

**Special gate (optional).** The architect writes a "gate plan" in the proposal: which special gates this change needs and who judges each. One role per gate, all after G2 and before G3, independent and can run in parallel:

| Change involves | Review role | Looks at |
|---|---|---|
| Authentication, authorization, input handling, dependencies | `auditor` | Security and compliance |
| User-visible interface and flows | `ux-designer` | Interaction and experience |
| Performance-sensitive paths | `analyst` | Performance and bottlenecks |
| Delivery quality needs scoring | `evaluator` | Quality score and evidence |

Input is the review sheet plus diff; output is "pass" or "must-fix items" (≤15 lines). Do not set a gate when no change involves that domain.

**G3 final review.** Every task has passed G2; the architect looks only at what tech lead cannot judge: whether the whole is still the designed plan, whether tasks are consistent, whether risks are handled, and pending judgment items listed in the review sheet. Inputs are acceptance criteria, review sheet (§5 item 5), and output of the full acceptance command suite on the merged branch.

## 5. Rework and escalation

- **If the same artifact is returned twice at the same gate, the problem is upstream.** G2 fails twice → tech lead reports to coordinator with two task cards and failure record; coordinator relays verbatim to architect; architect's reply is relayed verbatim by coordinator back to tech lead. G1 fails twice → architect revises the plan. Special gate fails twice → hand to architect for ruling. G3 fails twice → hand to human.
- **A return must name which criterion failed.** The worker receives a new task card stating observed vs expected, not a paragraph of commentary.
- **When stuck, stop and ask.** Exceeding own timeout, blocked by approval, or ambiguous task: report upward; do not improvise or expand scope. Last round "review PR 7" made a pi really review an already-merged PR and even register a worktree in the repo.
- **Requirements changes can only be raised to the human by the coordinator.** After human confirmation return to G0; affected parts restart from G1.

## 6. Handoff formats and state file

Gate inputs are handoff artifacts; fixed formats keep gates cheap. All handoff artifacts have line caps, enforced at dispatch via `--max-lines`; caps for text written in the state file (proposal, task card) are written in the file.

| # | Handoff artifact | From → to | Fixed fields | Cap |
|---|---|---|---|---|
| 1 | Requirements note | Coordinator → human; after confirmation coordinator gives to architect | Goal / in scope / out of scope / constraints / decided items / work directory and branch | 10 lines |
| 2 | Proposal | Architect → coordinator relays to tech lead | Written in state file: design / acceptance criteria (numbered; machine-checkable with command, human-judgment states who judges) / risks / non-goals / gate plan. Reply gives only file path and summary | body 150 lines; reply 15 lines |
| 3 | Task card | Tech lead → worker | Goal / work directory and branch / change scope / acceptance (reference criterion number and command, or state who judges) / prohibitions / timeout | 20 lines each; one list ≤12 cards, batch if more |
| 4 | Delivery sheet | Worker → tech lead | What changed / evidence (commands and output) / unfinished / uncertain | 20 lines |
| 5 | Review sheet | Tech lead → coordinator relays to architect and special review roles | Conclusion / evidence / risks / uncertain | 12 lines |
| 6 | Ruling | Architect or special review role → coordinator relays to tech lead | Pass, or return + gap list (citing criterion numbers) | 15 lines |
| 7 | Report | Coordinator → human | Conclusion / evidence / items needing your decision | 15 lines |

If the proposal exceeds 150 lines, the goal is too large: split by module into several goals, each running its own formation.

Long-running work does not rely on one session's memory; state lives in files. **One goal, one state file**, following the repo's `docs/superpowers/plans/YYYY-MM-DD-<slug>.md`, placed in the **feature-branch worktree**, on the same branch as the code being changed, committed with the feature; not in the main checkout. Each role's session may be in another working directory, so the requirements note writes the state file's absolute path, and all roles read/write by absolute path. Template in `references/workflow.md`.

| Section | Who writes | Content |
|---|---|---|
| Requirements note | Coordinator, human confirms | Handoff 1 |
| Collaboration rules | Coordinator writes at kickoff, unchanged after | Team roster, wait method, line caps |
| Proposal and acceptance criteria | Architect | Handoff 2 |
| Task list | Tech lead (when split: `project-manager`) | Table: ID, goal, scope, acceptance reference, status, branch, rejection count |
| Execution record | **Whoever rules appends one line** | Time, gate, conclusion, reason. G0/G4 recorded by coordinator, G1/G3 and special gates by the reviewing role, G2 by tech lead |

Each role writes only its own handoff artifact; the execution record is the only section appended by multiple people. After the coordinator's context is cleared, this file restores it. Before final review, tech lead commits the state file once together with the merged task branches.

**Context lifespan** (one line per position):

| Position | One context used for | Actual practice |
|---|---|---|
| Coordinator | One goal | State in file; can clear and rebuild anytime |
| Architect | One goal | Called rarely, each brief short; clear when switching goals |
| Tech lead | One task list | For very long lists clear in batches by task group; state lives in task table |
| Worker | One task | Slows after several consecutive tasks; swap to new instance when tasks are many |

Evidence: the developer's 99-hour session slowed markedly; after `/clear`, the same work dropped from 25–50 minutes to 8 minutes; longer context makes each round more expensive too.

## 7. Liveness and waiting

Gates govern quality; nobody inherently owns "does work arrive". Every task must have a timeout and an owner. Timeouts are set by **task type**, not by tier, and explicitly passed as `--timeout` on every dispatch:

| Sent to | What it does | Timeout | Who waits |
|---|---|---|---|
| Architect | Write proposal | 900 seconds | Coordinator |
| Architect | Gate ruling, final review, answer questions | 300 seconds | Coordinator |
| Tech lead | Decompose | 900 seconds | Coordinator |
| Tech lead | Execute whole task list | estimated from list, not shorter than 3600 seconds | Coordinator |
| Review role | Special gate | 600 seconds | Coordinator |
| Worker | One task card | Written on card: docs 300 seconds, code 900 seconds | Tech lead |

- **Inside a formation always use `--mode file`.** Peer writes reply to result file; file stable means done: does not depend on peer calling `hao done`, does not read screen, unaffected by pane width; full reply returned via `tail`, file deleted immediately. Evidence in §11: low-tier workers only print text sentinel, do not call `hao done`; narrow panes wrap text sentinel onto two lines; top models write descriptions such as "I have given..." into `summary` rather than the content.
- **Waiting inside an agent must be asynchronous, and must not depend on the peer calling `hao done`.** In Claude Code, foreground commands are subject to tool timeout (default 120s, max 10 minutes), so `hao ask --wait --timeout 1800` in foreground gets cut off. Reliable: after dispatch, put `hao wait` in background using the harness's background execution capability (in Claude Code, Bash tool `run_in_background`), and continue when it returns. `--wake` triggered by peer's `hao done` is only a supplement when the peer is a model that calls it.
- **After timeout, follow existing behavior**: on exit 4 with `agent_status=done`, read peer screen first, then decide redispatch or escalate; do not blindly retry.
- **Under the default formation the coordinator does not make technical judgments for the tech lead.** It is resident and easily slips into reviewing every diff; that is tech lead's job and also the most expensive way.

## 8. Parallelism and isolation

- Parallel workers get one worktree and branch each, path written in task card; created by coordinator before dispatch.
- Nobody merges branches into main, nobody merges PRs, nobody pushes to main. After a task branch passes G2, tech lead **merges it locally into the feature branch**, reruns all acceptance commands on the merged branch, then sends to special gates and G3; the feature branch enters main only when a human merges the PR (G4).
- Workers do not touch the main checkout. The G2 checklist includes "main checkout clean"; the state file is not in main checkout, so it is not exempt.

## 9. Changes landing in hao

Mostly documentation; wait kernel unchanged. This branch is cut from main and independent of PR #16 (bilingual README at repo root).

1. **`references/roles.md`**: add `tech-lead` (Coordination group, mid); add a "default formation" section (table and rules in §3).
2. **`references/workflow.md`**: rewrite per §2–§8. Start with the three scales, then formation overview, five gates and special gates, rework and escalation, seven handoff artifacts, state-file template (including collaboration rules section), timeout table, parallel rules, **coordinator startup brief**; keep "peer finishes work without sending completion signal" at the end.
3. **`SKILL.md`**: replace "three-tier collaboration flow" with "formation collaboration flow", pointing to `workflow.md`; add `tech-lead` to role catalog; add formation dispatch/wait rules to conventions.
4. **`README.md`**: positioning paragraph, role count (27 → 28), role catalog table, replace three-tier example with formation example, directory tree, things to know before dispatching.
5. **`tests/hao/test_roles.py`**: role count 27 → 28; `tech-lead` tier is mid.
6. **Small wait-kernel changes** (user requested performance and usability optimization together; each has probe evidence):
   - **Immediate wrapped-aware tail scan for already-settled peers.** Currently the first 30 seconds of `hao wait` use only single-line regex for the sentinel; a sentinel wrapped onto two lines is only recognized when the backstop scan starts after 30s; for an already-finished peer, any wait shorter than 30s must time out (probe A3b, confirmed against `_wait_unified` in `waiting.py`). PR #11 fixed screen flipping when reading an **actively outputting** pane; reading a settled pane has no such problem.
   - **No pane-width check or narrow-pane warning in file mode**: file mode does not read the screen; the warning is misleading and costs an extra herdr call.
   - **Add to `--summary` description in top-tier brief**: "write the conclusion itself, not a description like 'I have given...'". In probe A1 and design review, the top-tier model twice wrote `summary` as a description, leaving the waiter's payload empty.
   - **Completion channel no longer depends on peer retelling task id** (conclusion of validation rounds V3, V4, V4b): when `hao done` omits token, look up the caller's own `HERDR_PANE_ID` to find the latest running task; file-mode result file is named by target pane (`results/<pane>.md`), old file cleared before dispatch and deleted on consume; file mode also recognizes on-screen sentinel, return uses `via` to state source. Reason in §11 "root cause".
   - **Missing completion signal can be detected**: `hao status` marks peers "settled but task still running" with `suspected_missing_done` and gives `next`; `hao wait` timeout JSON also includes this field in that situation. Only hint, never auto-complete.
   - **Narrow panes auto-use file mode**: when `--mode` omitted and width < 40 columns, use file; when `hao wait` omits `--mode`, use the mode from the task record.
   - **File-mode wait pacing**: while the peer is working, block in `agent wait` (one herdr call every 2s, previously every second); after the peer settles keep 1s cadence.
   - **One pane has only one in-flight task at a time** (must-fix item from V7 special gate): before dispatching, `ask` cancels the old running task on the target pane and marks `superseded_by`; the old waiter gets exit 10 and learns which task replaced it; token-less `done` is refused only when a record replaced by the current task exists; file-mode wait does not treat a stale write from the old task as completion evidence.
7. **Usability**: `hao ask` `next` and wait commands in wake notifications carry `--token <shortid> --mode … --timeout … --json`, executable by copy (currently `next` uses a 16-char full token, no mode/timeout; weak models copying the full token drop characters).
8. **Extensibility**: formation becomes a data table in `roles.md` (`names.FORMATIONS`), the new command `hao formation` attaches a formation to a set of panes at once; doc command guard tests ensure every command in README, SKILL, workflow parses.

Implementation plan: `docs/superpowers/plans/2026-11-30-hao-formation.md`. Division: the tech lead writes the plan, reviews, runs live validation rounds; the developer implements.

## 10. Non-goals

Everything in v3 §6: no automatic context stitching by task id, no pipeline commands, no summary-length tiering, no naming constrained by role, do not record which model an agent uses.

Also: hao does not store gate state or provide gate commands; does not auto-clear or restart other agents' sessions; does not set default timeouts by tier (timeouts vary by task type; one tier has multiple values, so tier cannot express §7's table). Gates require judgment; give judgment to roles, not commands.

## 11. Validation record

Validated with four real models in `<tab>`, roles and models per §3 examples:

| pane | name | role | model |
|---|---|---|---|
| `<pane>` | heron | coordinator `orchestrator` | low-tier model |
| `<pane>` | falcon | architect `architect` | top-tier model |
| `<pane>` | osprey | tech lead (temporarily `project-manager`; installed copy does not yet have `tech-lead`) | top-tier model |
| `<pane>` | wren | worker `developer` | low-tier model |

Four panes in one tab; width varied between 16–141 columns; the table notes the width when each probe was sent.

### Probes (2026-11-30)

Self-contained small tasks that do not write disk; observe whether each model can complete the protocol.

| Probe | Subject | Width at send | Result | Time |
|---|---|---|---|---|
| A1 | Architect | 25 columns | Completed, called `hao done` | 92 seconds |
| A2 | Tech lead | 26 columns | Completed, called `hao done` | 170 seconds |
| A3 | Coordinator → worker nested chain | 26 columns | **Chain broken**, 480s timeout | — |
| A3b | Coordinator fallback instruction | 26 columns | Followed instruction and reported; last step took 7.7 minutes | — |
| A4 | Worker (task itself requires running a command) | 25 columns | **Answered but no signal**, 300s timeout | answered in 22s |
| R1 | Tech lead reviews design draft (implementer check) | 26 columns | Completed, 3 must-answer questions | 308 seconds |
| R2 | Architect reviews design draft (proposal review) | 25 columns | Completed, 7 must-fix items | 203 seconds |

**A1**: asked to write 3 acceptance criteria verifiable by shell commands. Answer 7 lines (cap 15), each criterion with a directly executable command, plus assumptions noted. `summary` was written as a description "gave 3 acceptance criteria", not the content itself (§9 item 6).

**A2**: asked how it would break down task cards and review delivery. Answer listed task-card fields as seven items (goal, scope, per-item checkable acceptance command and expected output, dependencies, deliverable, reporting requirement, boundaries), review in three steps (run acceptance commands and compare field by field, trace every diff line to task card, reproduce on clean baseline), consistent with §4 G2 and stricter than draft v1; `summary` was the content itself.

**A3**: coordinator received it and 58s later dispatched the task to worker (`--wake`, with timeout, instruction followed), then ended its turn waiting for wake. Worker answered in about 1.6 minutes, but **did not call `hao done`**, only printed sentinel, and the pane was narrow so sentinel wrapped onto two lines. Wake therefore never came; coordinator waited until timeout.

**A3b**: gave coordinator fallback instruction (use `hao wait … --timeout 10` to get result). It complied, got exit 4 then followed docs next step to read peer screen, and finally gave an accurate report and called `hao done` — fully correct process. Two notes: `hao wait` failed due to the kernel; a 10s wait cannot reach the 30s wrapped-sentinel rescan (§9 item 6); its last step used 25k output tokens and 7.7 minutes (pane was launched with max effort); if every coordinator step is this slow, the flow is dragged out by it.

**A4**: to rule out interference from A3's sentence "do not run other commands except completion reporting", gave worker a task that itself requires running a command (run `python3 --version` and report output). It answered in 22s, output result and sentinel, **still did not call `hao done`**; pane 25 columns, sentinel wrapped onto two lines, wait timed out. Conclusion: a low-tier model in Claude Code follows only the text-sentinel half of the protocol; for such workers file mode is the only reliable completion signal.

### Two reviews of the design draft (2026-11-30)

**R2 Architect (top-tier model) proposal review: fail, 7 must-fix items.** All valid; dispositions below; all wording issues on my side, decided by me:

| # | Problem | Disposition |
|---|---|---|
| 1 | §3 allows merging coordinator and tech lead; §7 forbids it | §7 changed to "under default formation do not do technical judgment for tech lead"; merge rule and cost stay in §3 |
| 2 | Execution record "written by whoever rules" conflicts with "each role writes only its own section"; who records G0/G4 unstated | §6 clarifies: whoever rules appends; G0/G4 coordinator, G1/G3 architect, G2 tech lead |
| 3 | Human-judgment criteria allowed, but G1 requires every task to have a machine-checkable completion condition | §4: criteria split into machine-checkable and human-judgment; G1 item 3 qualifies both; human-judgment left to later gates |
| 4 | Only coordinator can dispatch to architect, yet tech lead can directly ask architect and architect rules directly to tech lead | §3, §5, §6 unified: every handoff involving architect is relayed by coordinator |
| 5 | "Nobody merges" conflicts with "tech lead merges into feature branch" | §8: do not enter main, do not merge PR; task branches merged locally into feature branch by tech lead |
| 6 | Timeouts vary by task type; setting defaults by tier cannot express it | §9 removes candidate default timeouts by tier; §10 states non-goal; timeouts by task type, always passed explicitly |
| 7 | Says all handoff artifacts have caps, but proposal body and task cards have no numbers | §6: proposal body 150 lines, each task card 20 lines, each list 12 cards |

**R1 Tech lead (top-tier model) implementer check: 3 must-answer questions.** All answered from project state and written into design:

| # | Question | Answer |
|---|---|---|
| 1 | Are pilots counted in the implementation plan | No. Probes and reviews finish before implementation; results enter this section; startup brief follows post-implementation confirmation (§12 item 3) |
| 2 | Where does the state file live, is it exempt from "main checkout clean" | In the feature-branch worktree, committed with the feature; all roles read/write by absolute path; not exempt because it is not in main checkout (§6, §8) |
| 3 | What does "README stacked on PR #16" mean | v1 got it wrong: PR #16 only changes repo-root README, `hao/README.md` is not in its scope. This branch is cut from main, independent of PR #16 |

### Root cause (confirmed 2026-12-01)

The shared Claude Code agent on this machine renders hex ids as `{{SECRET_…}}` placeholders, and the placeholder-to-real mapping is shared across sessions and can be rebound. So any action requiring the peer to retell an id is unreliable, independent of model strength: one low-tier model printed sentinels three times, none equal to the task token; another low-tier model, when calling `hao done`, had its token garbled and also wrote its report into another task's directory, so the coordinator got the wrong content. The changes in §9 item 6 to "completion channel no longer depends on peer retelling task id" are for this.

### Confirmation runs

Seven live rounds (V1 protocol probe, V2 design dual review, V3 standard-formation full cycle, V4 lightweight direct dispatch, V5 rework and escalation, V6 parallel workers and merge, V7 special gate) are recorded round by round at the end of implementation plan `docs/superpowers/plans/2026-11-30-hao-formation.md` under "validation record". V7 had an independent top-tier model instance review the "completion channel no longer depends on peer retelling id" change in the `auditor` role: initial review gave only one must-fix item (multiple running records in the same pane cause `done` and result files to cross tasks), re-review passed after rework and listed four residual risks; one of them (cancelled tombstone blocking later token-less `done`) was tightened at acceptance. Startup brief, special-gate review package, and re-review process were all adjusted to what ran live.

## 12. Acceptance criteria

1. Doc guard tests pass; `len(ROLES)` is 28; `hao name <pane> <name> --role tech-lead` yields label `hao-<name>-tech-lead`, tier `mid`, default output cap 40 lines.
2. Commands in code blocks of `README.md`, `workflow.md`, `SKILL.md` are each accepted by `build_parser().parse_args()`; README quick-start example runs verbatim on a live machine with no side effects.
3. After implementation, use real models and run at least five rounds of different scenarios following coordinator startup brief in `workflow.md` (standard formation full cycle, lightweight direct dispatch, rework and escalation, parallel workers and merge, special gate), with each gate leaving one ruling line in the state file's execution record; measure each role's tokens with agentsview. — Seven rounds completed; special gate had an independent review role do initial review and two re-reviews.
4. Unit tests pass in both modes and integration smoke passes; `hao formation --dry-run` and real run each verified once on a live machine; on a narrow pane, a wrapped sentinel from an already-settled peer is recognized by `hao wait` within 2 seconds.

## 13. Approaches considered

- **Docs only (adopted)**: add one row to the role catalog; write flow, gates, handoff artifacts, and startup brief into `workflow.md`. Wait kernel unchanged, consistent with v3 non-goals; drawback is agents must follow it and weak models may deviate, so the startup brief must be validated live.
- **Make gates hao subcommands** (e.g. `hao gate <shortid> --verdict` records ruling, cannot dispatch next step without passing gate): enforceable, but they are pipeline commands, which the user explicitly rejected in v3; gate judgment itself is not something a command can do.
- **Docs plus a little code**: on top of the first, add only the two small changes listed in §9 item 6, each with evidence, on a separate branch for user decision. Keep as fallback.
