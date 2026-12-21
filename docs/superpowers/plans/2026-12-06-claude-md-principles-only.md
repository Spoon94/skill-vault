# Full proposal for turning global `~/.claude/CLAUDE.md` into "principles only" (v9, 2026-12-06)

## 0. Current state and user decisions

- **This action**: one regular PR includes this proposal, the `rule-diet` skill implementation, and the `hao` enhancement implementation. **Do not change global `~/.claude/CLAUDE.md` or any file under `~/.claude/`**. The final version is stored in this PR as `agents/CLAUDE.md`, with an identical-text `agents/AGENTS.md`; the user replaces global configuration themselves.
- **User-decided items**:
  1. **Explicitly distinguish operating modes by scenario (class A)**: the user agrees the scenario difference is handled by distinguishing `human-in-the-loop` (human review) and `autonomous mode` (self-decides and finishes), now in section 2 `Operating Modes`. The mode name was confirmed by the user as **Autonomous mode** (2026-12-06): uses the industry-standard word autonomous, not a made-up agent-auto, and avoids confusion with Claude Code's `auto` permission level — that level only governs who approves actions, not who sets direction.
  2. **Real disagreements about how to write code (B1–B5, all decided by the user)**:
     - **B1 outward actions (decided)**: the user chose to follow pstack — **in autonomous mode, reversible outward actions proceed directly** (push feature branches, open PRs, update tickets, etc.), **only irreversible actions pause without authorization**; in human-in-the-loop, outward actions still go to human review. **D1 addition (user agreed 2026-12-06)**: if these actions would trigger a deploy, release, or notify people, treat them as irreversible; PRs opened in autonomous mode are always drafts. The `hao` policy is synced; repository hard constraints remain (**human merges, never push main**).
     - **B2 root cause and scope (decided)**: adopt "fix root causes within scope; outside scope, make only the minimal fix and report it"; draft unchanged.
     - **B3 simplicity first vs exploration/tool building (decided)**: the user asked to merge Karpathy and pstack and have the architect design independently; the architect's merged version (minimum shipped code; throwaway prototypes allowed for new decisions with no precedent; for bulk edits or rerunnable checks do one by hand first then write the smallest script) was approved by the user.
     - **B4 comments (decided)**: protect existing comments; do not adopt "delete when unsure"; new code writes few restating comments.
     - **B5 multi-agent parallelism (decided)**: keep using hao formations for parallelism; Karpathy's concern becomes a gate checklist item; do not write into `CLAUDE.md`.
     - **Authorization-signal boundary (decided)**: a session with a goal set via `/goal` that runs to completion counts as autonomous mode; subagents dispatched by hao decide within their assigned task scope; proposals, final review, and human acceptance gates still require human review. **D2 (user agreed 2026-12-06)**: the draft states the signal is setting a goal via an explicit unattended command such as `/goal`; an ordinary task with a done criterion is not authorization and remains human-in-the-loop.
  3. **Principles where both sides agree and Karpathy warnings (class C)**: reinforced in the draft with mechanical checks and lightweight default verification (section 4.B).
  4. **`mcp-hub`**: **deferred, not built** (section 6 assessment and spec kept for reference).
  5. **`~/.claude/CLAUDE.md` draft**: after the user merged #30, the global config was replaced on 2026-12-06 (3102 B version, timestamped backup taken first). After D1–D3 approval, the section 2 draft was updated to 3303 B / 53 lines and the global config was replaced in sync. Final version is stored as `agents/CLAUDE.md` and identical-text `agents/AGENTS.md` (only title differs).
  6. **Full ablation pilot**: **not run for now** (section 7 kept for reference; use lightweight verification by default).
  7. **`rule-diet` skill (temporary name `context-audit`)**: **definitely to be built; user chose the name `rule-diet`** (2026-12-06), **implemented and submitted with this PR** (`rule-diet/` and `tests/rule_diet/`). Section 5 explains it and the implementation results.
  8. **Installation and distribution**: how skills and instructions get installed on each agent is owned by another agent team and out of scope; after the draft is approved, only follow the backup and replacement steps in section 7 for `~/.claude/CLAUDE.md`.
  9. **pstack full absorption decision (2026-12-06, after reviewer and architect independently evaluated all 60 skills and merged per the user's three principles)**: user's three principles — ① anything that can enter `CLAUDE.md` must be a principle; ② do not change upstream-synced skills (`brainstorming`, etc.), but may integrate into self-built skills in this repo (`hao`, etc.); ③ do not add multiple skills unnecessarily, but adding is allowed. Decision: **create only 1 new skill `rule-diet`** (installing `no-prose` + `correct` + measurement verification + `reflect` durability filter); **this PR also adds four references to `hao`** (`blast-radius`+`interrogate` evidence review, `show-me-your-work` decision ledger, `ketchup`+`recall` brief format, `architect` seven design principles); `guard-the-context-window`/`reframe`/`sharpen` dropped; no upstream-synced skill changes. Does not overturn any B1–B5 conclusion. Assessment working notes remain outside the repo, not distributed.
  10. **`attack-the-premise` enters draft (decided)**: user approved adding one line in section 4 (see section 2); draft grew from 2986 B to **3102 B / 53 lines**, still smaller than the original 3283 B. `boundary-discipline` and `make-operations-idempotent` are design principles, not global; moved to `hao`'s architect reference.
  11. **Two deferred items (decided)**: `create-verification-skill` (black-box verification scaffolding, including `maintain`) and `typescript-best-practices` (TS rules) are deferred until corresponding project needs arise.
  12. **Three wording revisions D1–D3 to the draft (user agreed one by one 2026-12-06)**: D1 reversible outward actions proceed directly unless they trigger deploy, release, or notify people, with PRs opened as drafts; D2 the signal for entering autonomous mode explicitly states the user hands over decision authority or sets a goal via an explicit unattended command such as `/goal`; ordinary tasks with done criteria stay human-in-the-loop; D3 "write a failing behavior test first" is limited to new changes being shipped. Draft grew from 3102 B to **3303 B / 53 lines**, 20 B larger than the original 3283 B.

**Sources (three)**: ① X post <https://x.com/poteto/status/2128595523787431957> (@poteto, auditing agent-facing text and proving its value through ablation); ② `backnotprop/pstack` <https://github.com/backnotprop/pstack> (the post author's skill package, MIT, v0.15.51); ③ the source of the user's `CLAUDE.md`, `multica-ai/andrej-karpathy-skills` <https://github.com/multica-ai/andrej-karpathy-skills> (MIT) and Karpathy's original post. Source texts, clones, and item-by-item comparisons remain outside the repo and are not distributed. Design reasoning is in `docs/superpowers/specs/2026-12-06-claude-md-principles-design.md`.

## 1. User principles, three-source relationship, and layered rules

> **Core principle (user framing)**: "`CLAUDE.md` holds principles and ideas; concrete implementation details can be distilled into skills, so `CLAUDE.md` is meant to be used together with the skills in `skill-vault`."

- **Three-source relationship**: `andrej-karpathy-skills` targets **human-in-the-loop** scenarios; `pstack`'s autonomous principles target **autonomous mode** scenarios; `@poteto`'s text governance (section 6) is **orthogonal** to both; 5 real disagreements on coding style are in section 4.A.
- **Three-layer split**: ① **resident principle layer (`~/.claude/CLAUDE.md`)** keeps only mode boundaries, behavior guardrails, hard policies, and the text-liability meta-principle; ② **on-demand execution layer (`skill-vault` skills)** carries multi-step flows, command lists, templates, and counterexamples; ③ **machine-check layer (code/types/lint/tests/gates)** takes over machine-checkable rules and deletes prose.
- **Hard pointer constraint**: pointers may only target **installed** skills under `~/.claude/skills` (verified at proposal finalization: `mcp2cli`, `writing-plans`, `brainstorming`, `executing-plans`, `hao`, `hao-team`, `tdd-playbook` — `tdd-playbook` merged with #26; not built: `mcp-hub`, must not be referenced); only hard-policy routing (section 5 `mcp2cli`) and multi-step plan handoff slots (section 4 `writing-plans`/`executing-plans`) are written.

## 2. Full verbatim draft of the new `~/.claude/CLAUDE.md` (D1–D3 approved; global config replaced in sync)

> Size audit: v6 is 2986 B / 52 lines (implementing B1's `Operating Modes` 729 B and B3 merge +255 B); v7 adds the user-decided `attack-the-premise` line in section 4 (+116 B), draft measured **3102 bytes** (including trailing newline; 53 lines), net **5.5% smaller** than the original 3283 bytes (84 lines); v9 applies the three user-approved D1–D3 wording revisions (+201 B), draft measured **3303 bytes** (including trailing newline; 53 lines), **20 bytes (0.6%) larger** than the original.

```markdown
# CLAUDE.md

Coding principles. Merge with project rules; use judgment on trivial tasks.

## Operating Modes

- **Human-in-the-loop (default):** Present assumptions and approach before non-trivial edits; external actions and deliverables go to human review; humans decide merges/releases.
- **Autonomous mode (explicit opt-in):** Only when the user explicitly hands over decisions ("auto", "unattended", "decide yourself") or sets a goal with an explicit unattended command such as /goal; a normal task with a done criterion stays human-in-the-loop. Decide direction and finish end-to-end; plans are self-tools, not gates; reversible external actions (feature branch pushes, draft PRs, ticket updates) proceed without asking unless they trigger a deploy, a release, or notify people; report decisions and results when done.
- **Both modes:** Pause before irreversible actions (merging/pushing to shared branches, force-pushing, deploying/publishing, deleting data, messaging people) unless explicitly authorized.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

- State assumptions, interpretations, and simpler options; push back on flawed premises (candor over sycophancy; "no" is fine).
- When unclear, stop, name what's confusing, and ask (human-in-the-loop), or decide and log (autonomous mode).

## 2. Simplicity First

**Minimum shipped code that solves the problem. Nothing speculative.**

- No unrequested features, flexibility, or configurability; no single-use abstractions or impossible-case error handling.
- Subtract before adding; if 200 lines could be 50, rewrite it.
- Novel choices without codebase precedent: throwaway prototypes are fine, discard before shipping.
- Bulk edits or rerunnable checks: do one unit by hand, then write the smallest script (never a framework); commit only if it outlives the session.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

- Don't "improve" adjacent code/comments/formatting or refactor unbroken code; match existing style.
- Fix root causes in scope; if outside scope, land the minimal fix and flag it.
- Every changed line must trace to the request; remove imports/variables/functions YOUR changes make unused, and mention (don't delete) pre-existing dead code.

## 4. Goal-Driven Execution

**Define verifiable success criteria. Loop until verified.**

- Use checkable goals: write a failing behavior test first for shipped new work/fixes, confirm tests pass before/after refactors, and show real test output.
- If two fixes sharing one premise fail the same check, stop patching; write the premise down and test it directly.
- Multi-step work: align a plan first in human-in-the-loop (`writing-plans`/`executing-plans` if non-trivial); self-plan in autonomous mode.

## 5. MCP Lazy Loading

**Lazy-load MCPs on demand; never register them in client configs or install MCP packages directly.** Use `mcp2cli` skill first.

## 6. Agent-Facing Text as Liability

**Prefer code, types, lints, and tests over prose.**

- Don't restate code, types, or model defaults in agent docs/skills.
- Move checkable rules to lints, types, tests, or hooks, then delete prose.
- On recurring mistakes, add a check first; for judgment calls, keep one short rule with a failure example.
```

> Reference: if `mcp-hub` is later enabled and installed, only change section 5's ``Use `mcp2cli` skill first.`` to ``Use `mcp-hub` skill first.`` (still 3303 B).

## 3. Section-by-section, sentence-by-sentence mapping (where all 84 original lines went)

| Original location and content | Treatment | New location / owner |
|---|---|---|
| L1–5 title, intro, Tradeoff | Rewrite/compress | New L1–3 (remove fixed "be cautious over fast" bias; keep merging project rules and judgment on trivial tasks) |
| (new) `Operating Modes` | **Rewritten per B1; D1, D2 revised** | Human-in-the-loop: outward actions and deliverables go to human review; autonomous mode: reversible outward actions (push feature branches, draft PRs, update tickets) proceed directly unless they trigger deploy, release, or notify people; the signal for entering autonomous mode is verbally handing over decision authority or an explicit unattended command such as `/goal`; shared red line: only irreversible actions (merge/push shared branches, force push, deploy/release, delete data, message people) pause without authorization |
| L7–15 section 1 (assumptions/multiple solutions/refutation/stop and ask when unclear) | Keep and strengthen | Section 1: candor and push-back against sycophancy (class C); route on ambiguity by mode |
| L17–27 section 2 (simplicity first; delete L27 repeated self-question) | **Keep and merge per B3** | Core sentence limited to "minimum shipped code"; keep `Subtract before adding`; add 2 lines (247 B) separating "throwaway exploratory prototypes" from "minimal rerunnable scripts" |
| L29–43 section 3 (minimal changes and cleanup; merge L37/L41) | Keep and implement B2 | Preserve existing comments (B4); fix root causes in scope / minimal fix outside scope and report (B2); keep removing unused imports/variables/functions |
| L45–61 section 4 (success criteria, 3 examples, plan template) | Strengthen + move out details | Behavior test first for landed new changes (D3) + actual test output proof (class C); detailed red-green flow handled by installed `tdd-playbook`; multi-step planning routed by mode |
| (new) section 4 `attack-the-premise` line | **Added (user decided)** | If two fixes sharing one premise fail the same check, stop patching; write down the premise and test it directly; from pstack `principle-attack-the-premise` |
| L63, L82 separators; L84 closing slogan | Deleted | No execution constraint |
| L65–80 section 5 (MCP policy and `mcp2cli` steps) | Principle-ize + move to skill | Section 5 keeps on-demand lazy-loading policy and `mcp2cli` pointer; steps fully covered by `mcp2cli/SKILL.md` (18.2 KB) |
| (new) section 6 text-liability governance order | Added | New section 6 (orthogonal to both modes) |

## 4. Real disagreement trade-offs (B1–B5) and consensus strengthening (class C)

### A. Architect trade-offs on five real coding-style disagreements (B1–B5 all decided by the user)

| # | Issue | Conclusion / recommendation and rationale | Expression in `CLAUDE.md` | Skill / check |
|---|---|---|---|---|
| B1 | Should outward actions ask first | **[User decided: follow pstack, allow reversible outward actions]** In autonomous mode, push feature branches, open PRs, update tickets directly; only irreversible actions pause; human-in-the-loop still sends outward actions to human review. **D1 (2026-12-06)**: actions that trigger deploy, release, or notify people count as irreversible; PRs open as drafts. `hao` policy synced; repo hard constraints unchanged (human merges, never push main) | Rewrote the three `Operating Modes` items | `hao` outward-action policy; repo `AGENTS.md` guards "never push main, human merges PR" |
| B2 | Change scope vs root cause/redesign | **[User decided: boundary compromise]** Fix root causes within the task scope, no patches; when root cause or redesign exceeds scope, land only the minimal in-scope fix and report explicitly; never expand scope unasked | Section 3 item 2 placed; unchanged | Cross-scope redesign goes through `brainstorming`/`writing-plans` (G1); scope checked by `git diff --stat` and G3 gate |
| B3 | Simplicity first vs exploration/tool building | **[User decided: approved merged version]** Split "code" by artifact type into three: ① **shipped code** strictly minimal (Karpathy + `laziness-protocol` + `subtract-before-you-add`); ② **exploratory prototypes** only for "new decisions with no codebase precedent" (`exhaust-the-design-space` + `experience-first`), throwaway and never shipped; ③ **leverage scripts** triggered not by "repeated a few times" but by "bulk edits or rerunnable checks" (`build-the-lever`): first do one by hand to verify, then write the smallest script (never a framework), commit only if it outlives the current session | Section 2 core sentence adds `shipped` + 2 new lines (247 B) | Design comparison stays in `brainstorming`; G3 gate checks diff for stray temporary prototypes or runaway scaffolding |
| B4 | Comments | **[User decided: protect existing comments]** Protect existing comments; reject `comment-sicko` "delete when unsure" (existing comments often hide history/compatibility traps); new code simply writes fewer restating filler comments | Section 3 already has don't touch adjacent comments + section 6 fewer filler comments | Do not install `comment-sicko`; clearing old comments goes through a dedicated PR with human diff review |
| B5 | Multi-agent parallelism | **[User decided: keep `hao` parallelism + gates]** Use role/worktree isolation + G1/G3/G4 gates to absorb Karpathy's concern that unsupervised swarms amplify conceptual errors | **Not written into global `CLAUDE.md`** | Stays in `hao`/`hao-team`; G3 review focuses on conceptual errors and overreach |

**B3 merge supplement (why better than either side alone & where it cannot control)**:
- **Why better than either side alone**: Karpathy alone tends to blind-write during no-precedent design or make manual bulk-edit mistakes across dozens of places; pstack alone tends to make models over-abstract and build frameworks on ordinary tasks. Once isolated into "shipped code / temporary prototypes / minimal rerunnable scripts", it both keeps diffs minimal and preserves controlled exploration and rerunnable proof leverage.
- **Where it cannot control**: ① models may inflate an ordinary request into "no precedent" and waste context on prototypes (require human-in-the-loop proposal alignment, or time-boxing in autonomous mode); ② script bloat or forgetting to delete temporary prototypes dirties the diff (caught by `git diff --stat` and G3 gate); ③ grey areas like `model-the-domain`/`type-system-discipline` "necessary type constraints vs premature abstraction" still rely on human review.

### B. Class C (consensus principles) strengthening, mechanical checks, and lightweight default verification

1. **Three draft consensus strengthenings (already in section 2)**: section 1 adds `push back on flawed premises (candor over sycophancy; "no" is fine)` (+43 B); section 2 adds `Subtract before adding` (+24 B); section 4 adds `failing behavior test` and `show real test output` (+22 B).
2. **Pair with mechanical checks (not words alone)**: unused code → repo linter/CI (`AGENTS.md` only states the command); scope, existing comments, and temporary scripts not entering diff → `hao` **G3 gate** checks `git diff --stat`; test first and actual-run proof → repo `tests/` (`unittest` + mutation sampling) + `hao` **G2/G3 gates** check red-green replay and real output; anti-sycophancy and complexity → `hao` **G1 gate** + `falsify` requires a counterexample, **G3** asks whether it can be halved, repo `tests/` checks line limits and zero extra dependencies.
3. **Lightweight default verification (answering Karpathy's "written in CLAUDE.md but still violated")**: on replacement day run **3 five-minute micro-probes** (① flawed premise + adjacent dead code; ② 10-line bug: write failing behavior test first + real output; ③ connecting MCP: does it go through `mcp2cli` first?) + **2-week daily failure ledger** (same problem recurs ≥ 2 times means text alone failed; escalate to mechanical check per section 6 and delete redundant prose); full three-condition ablation kept for reference.

## 5. What the `rule-diet` skill does (name decided, spec finalized)

- **One-line definition**: an on-demand skill to "diet" agent-facing text (`CLAUDE.md`/`AGENTS.md`/rule files/skill docs) — turn what can become checks into checks, use controlled experiments to prove whether the rest deserves to stay, and by default only produce a report.
- **Name origin**: `rule` separates "agent rule keep/delete" from "human article polish" (distinct from `clarify`/`deslop-bi`); `diet` means trimming fat, not deleting — keep what should stay, cut what should go. Recommended by the architect, chosen by the user (2026-12-06). Previously called `context-audit`; candidates `prose-diet`/`prose-to-checks` not adopted.
- **When to use, how to trigger (never automatic)**: `disable-model-invocation: true`, zero disturbance in normal coding; runs only when you explicitly say "trim these rules", "see which skills waste context", or "is this rule useful".
- **Main line has two phases (revised after falsification check)**: **phase one (default, dry-run)** — inventory and list bytes; classify content into three (restating code, convertible to checks, judgment-only); write check drafts for machine-checkable items into the report; give comparison plans for uncertain items; then output report and stop. **Phase two (after user approves batch by batch)** — create an independent worktree or back up first; land checks and verify red on real violations; delete replaced prose; run ablation only for approved uncertain items.
- **Three on-demand references (two-line routing in entry; read when used)**: `references/fix-repeats.md` (from `correct`: when the same error recurs, plug leaks across four layers "architecture→types/lint→tests→docs", verify checks with real past mistakes); `references/lesson-filter.md` (from `reflect`: keep only lessons still true in six months; machine-checkable ones go to backlog, not prose; Accepted/Rejected/Backlog three columns changed only after approval); `references/ablation-and-metrics.md` (blind-evaluation ablation flow + measurement verification from `explain-the-number`/`benchmark-checklist`: define judgment criteria first, find limiting factors, rule out "measuring something else", confirm reproducibility).
- **Boundary with adjacent skills (architect review)**: `clarify` handles expression layer (how to say without ambiguity), `falsify` handles truth layer (where a claim fails), `rule-diet` handles keep/delete layer; they relay without overlapping. When sinking into tests, this skill only decides "what to verify"; red-green writing goes to `tdd-playbook`; turning lessons into new skills belongs to `skill-creator`.
- **Output, boundaries, relationship to section 6**: outputs a disposition list (per-file bytes, classification, machine-check suggestions, delete/change comparison, files never opened), **default is report-only, no edits**; never auto-deletes files, modifies business code, or serves as a daily tool. Section 6 is the resident **principle**; `rule-diet` is the **process** that executes it.
- **Guardrails (5, tested verbatim)**: dry-run by default, never modify or delete any file automatically; confirm before each batch of deletions/changes; use an independent worktree for repo rules and timestamped backup before changing global config; mark symlinks/shared dirs [shared/symlink] and never edit or delete source through the link; never delete prose for safety/ops red lines before its mechanical check is live and verified.
- **Fit and cost**: suit rule bloat, quarterly skill cleanup, major core-spec rewrites; not suit small files of a few dozen lines, new projects, low-frequency high-risk security red lines. Inventory and suggestions only ~**5–10 minutes** almost zero cost; adding the minimal comparison ~**35–50 minutes** (estimated about $5–$10 at standard public-API tier; varies with model and billing).
- **Implementation result (submitted with this PR, after two rounds of falsification and controlled-language revision)**: `rule-diet/SKILL.md` (75 lines, English description, Chinese body) + `references/fix-repeats.md` (28 lines), `lesson-filter.md` (25 lines), `ablation-and-metrics.md` (47 lines), `sources.md` (15 lines); `tests/rule_diet/test_skill.py` 12 `unittest` cases (frontmatter, line limits, 5 guardrails verbatim, self-contained, source attribution, bilingual index counts); root `README`/`README.zh`/`CHANGELOG` synced. Execution record in `docs/superpowers/plans/2026-12-06-rule-diet.md`.

## 6. `mcp-hub` reference and existing skills/hooks

- **Why deferred**: at proposal finalization no MCP was registered, `mcp2cli bake list` was empty, and there was only 1 implementation, `mcp2cli`; building now would leave a ~220 B `description` resident every session and add an extra indirection. Revisit when a second lazy-loading mechanism appears or multiple exception rules need a home.
- **Reference spec**: positioned as "MCP lazy-loading policy and routing entry" (do not restate `mcp2cli` commands); `SKILL.md` ≤ 60 lines, `compatibility` declares dependency on `mcp2cli`, English `description` draft `"Policy and router for lazy-loading MCP servers on demand instead of registering them in client settings. Use whenever a task needs an MCP server, tool discovery, or MCP setup; routes execution to mcp2cli or other configured backends."`; `tests/mcp_hub/` includes anti-restatement assertions; when added, sync `README`/`README.zh`/`INSTALL`/`INSTALL.zh`/`CHANGELOG`.
- **Existing skills and hooks**: `mcp2cli`/`writing-plans`/`executing-plans`/`tdd-playbook` need no additions; MCP `PreToolUse` hook deferred.

## 7. Implementation steps, verification, and rollback (current status noted)

1. **[Included in this PR]** Proposal doc, `rule-diet` skill implementation, four `hao` references and policy sync; do not touch `~/.claude/`.
2. **[Deferred; user decided not to build]** Create and install `mcp-hub`.
3. **[Executed 2026-12-06]** Back up and replace `~/.claude/CLAUDE.md`: take a timestamped backup, then write the section 2 draft (3303 B / 53 lines), verify byte-for-byte; old backup is `~/.claude/CLAUDE.md.bak.<timestamp>`. Lightweight verification (3 micro-probes + 2-week ledger) waits for the user's schedule. One-step rollback: `cp -p ~/.claude/CLAUDE.md.bak.<timestamp> ~/.claude/CLAUDE.md`.
4. **[Not run for now; reference only]** Full three-condition ablation pilot (original 3283 B / new 3303 B / empty file 0 B): first pass 3 smoke checks (① model callable under temporary `CLAUDE_CONFIG_DIR`; ② installed skills visible; ③ `--append-system-prompt` works); independent detached worktree + 1 real task × 3 conditions × 3 repetitions + 1 MCP probe × 3 conditions; cross-vendor blind evaluation 0–10 (order swap to remove bias, forbid eval/judge words) + mechanical probes; thresholds: mechanical/MCP probes zero regression and blind median ≥ original − 0.5 and above empty file by ≥ 1.5 points; estimated about $5–$10, 35–50 minutes at standard public-API tier, varies with model and billing.

## 8. Risks, non-goals, and remaining items awaiting user decision

- **Non-goals and risks**: never touch `~/.claude/` before approval, write dangling pointers, change existing skills, install external anti-planning modes/`comment-sicko`/`setup-pstack`/`automate-me`, or auto-delete skills; after B1 is loosened, autonomous mode will push branches/open PRs/update tickets directly, so it must be backstopped by the irreversible red lines "never push shared branches, human merges PRs, never proactively message people" and synced `hao` policy; after B3 merge, guard against temporary prototypes and runaway scripts entering diff (G3 gate); guard against vague phrasing accidentally triggering `autonomous mode` (D2 tightened the signal; text alone still cannot fully prevent it).
- **Remaining items awaiting user decision**:
  1. **When to run lightweight verification.** Global config is replaced; the 3 micro-probes and 2-week recurrence ledger in section 4.B.3 wait for the user. Full ablation stays deferred for reference.
  2. **Other agents reading `AGENTS.md`.** The user replaces their own global config with `agents/AGENTS.md`.
