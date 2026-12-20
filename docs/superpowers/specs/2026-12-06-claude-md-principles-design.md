# Three-source merge (post + pstack + karpathy-skills) global CLAUDE.md optimization design (v3, 2026-12-06)

> Status: **design reasoning archive (v3)**. For the complete review-ready proposal (including the full `CLAUDE.md` draft and sentence-by-sentence mapping), see `docs/superpowers/plans/2026-12-06-claude-md-principles-only.md`. Original status: v3 awaiting the user's decision (merging the @poteto post, `backnotprop/pstack` v0.15.51, and the upstream repo `multica-ai/andrej-karpathy-skills`; this round changed no `~/.claude/` or any other file, and did not commit/push).

> **Addendum (2026-12-06, after proposal v8 was finalized)**: this document is the v3 reasoning archive; the final authority is `docs/superpowers/plans/2026-12-06-claude-md-principles-only.md` (v9). Decided since: skill named `rule-diet`, scope expanded to `no-prose` + `correct` + measurement verification + `reflect` durability filter (three on-demand references); all 60 pstack skills evaluated (merged per the user's three principles after independent dual review by reviewer and architect), creating only this 1 new skill and adding four references to `hao`, without changing upstream-synced skills; the `attack-the-premise` line is in the draft, and wording revisions D1–D3 were approved and applied (3303 B / 53 lines); `create-verification-skill` and `typescript-best-practices` deferred.

## A. Goals and constraints

- **Methodology core**: unstructured text aimed at agents is a **liability** that pays ongoing context rent and can degrade quality. Governance order: **① code/types are self-evident → ② push machine-checkable rules into lint/types/tests/hooks, then delete the prose → ③ for judgment calls that cannot become checks, sharpen the rule and attach 1 real failure counterexample → ④ for remaining text, prove net benefit through blind-evaluation ablation; delete below threshold**.
- **Three-source positioning and ownership**: lines 1–64 and L84 of the user's `~/.claude/CLAUDE.md` (3283B) come from `andrej-karpathy-skills` (MIT; body frozen since January, upstream mostly inactive); section 5 MCP (1119B) was added by the user. Upstream inactivity means **zero sync burden: the user fully owns this file and can freely tailor and evolve it for their personal workflow**.
- **Core constraints**: no prose piling (do not stuff long audit streams or external anti-planning modes into global instructions); uphold the user's "review the proposal first, human merges the PR" workflow; audits default to dry-run, are reversible, and must never delete symlink-shared skills.

## B. Form split, skill selection, and three-source trade-offs

### 1. Three-layer split and evaluation of upstream skill forms
- **Global `~/.claude/CLAUDE.md`**: keep only very short resident behavior guardrails (condensed sections 1–3 + section 5 MCP pointer + section 6 text-liability principle). **Do not move sections 1–4 into the upstream on-demand skill `karpathy-guidelines`**: behavior guardrails must be in place before writing the first line of code; on-demand loading risks delay (remembering to load only after making a mistake) and broad-description false/missed triggers; after condensing it is only ~1KB, far higher value resident than on demand.
- **Do not reference upstream `EXAMPLES.md` (14.8 KB)**: `encode-lessons-in-structure` calls for 1–2 lines of real high-frequency failure counterexample next to the rule, not a 14.8KB general Python teaching example set; keeping a pointer in global instructions either wastes bytes unread forever or floods 3500+ tokens at once when `Read`, directly violating the no-prose-piling principle.
- **On-demand skill `rule-diet`**: carries the low-frequency 4-step heavy process of inventory / three-way classification / convert to checks / blind-evaluation ablation / reporting.
- **Tests / CI / Hook**: push machine-checkable rules down into unit tests, lint, or an optional `PreToolUse` hook, then delete duplicate prose.

### 2. Audit skill route (reuse vs adapt vs build)
| Dimension | Install pstack `no-prose` directly | Adapt into `skill-vault` as `rule-diet` (recommended) | Build from scratch |
|---|---|---|---|
| Dependencies and adaptation | Heavy dependency on external anti-planning modes/`eval.md`/`arena` and editor-specific mapping; lacks dry-run and symlink guardrails | **Zero external dependencies**, native Claude Code/generic style, adds 5 safety guardrails | Zero dependencies, but misses `eval.md`'s blind-evaluation bias-prevention details |
| License and maintenance | MIT, affected by upstream rolling updates | MIT with attribution `backnotprop/pstack` in `sources.md`, maintained with `skill-vault` | Same as left |

### 3. Three-source philosophical conflict rulings and remaining pstack component trade-offs
- **Conflict ① (Karpathy section 1 "stop and ask when unclear" vs pstack `never-block-on-the-human` "do reversible steps directly")**: draw by phase — **requirements and design phase** follows Karpathy (stop and confirm ambiguity and proposal trade-offs first); **execution phase after direction is settled or explicitly authorized** adopts pstack's restrained core (complete reversible steps directly and report; resolve irreversible actions and new design ambiguity still pause). **Put this sentence at the end of section 1, not section 6**, keeping title and content consistent.
- **Conflict ② (Karpathy section 4 "plan first for multi-step" vs pstack "don't trust planning")**: uphold the user's "review the proposal first" workflow and reject pstack's anti-planning claim; but Karpathy section 4's 3 introductory examples and plan template overlap modern model defaults and `tdd-playbook`/`writing-plans`, so **list it as the first candidate for pilot ablation** to test deleting vs keeping.
- **24 pstack `principle-*` items**: 8 high-increment ones can serve as reference or 2–3 installed individually on demand (`encode-lessons-in-structure`, `attack-the-premise`, `explain-the-number`, `model-the-domain`, `boundary-discipline`, `type-system-discipline`, `make-operations-idempotent`, `separate-before-serializing-shared-state`); 11 overlap `CLAUDE.md`/`tdd-playbook`/`superpowers`/`hao` and are not installed; 5 conflict and are not installed (`outcome-oriented-execution`, `migrate-callers-then-delete-legacy-apis`, `redesign-from-first-principles`, `exhaust-the-design-space`, `build-the-lever`).
- **Two external mode skills**: neither installed (the former is anti-planning and collides across the ecosystem; the latter routes back to `pstack` by default and adds another `-mode`, violating the no-prose-piling rule).
- **Installation and `~/.claude/rules/` verification**: `npx skills add backnotprop/pstack` only interactively installs selected skills into `.claude/skills/` (`-g` means `~/.claude/skills/`), **does not touch `CLAUDE.md`**; but `setup-pstack` writes `~/.claude/rules/pstack-models.md` without `paths:` — confirmed via official `code.claude.com` that rules without `paths:` frontmatter load automatically in every session, so do not use `setup-pstack` either.

## C. Draft verbatim changes to `~/.claude/CLAUDE.md`

### 1. Add section 6 (pure text governance, 7 lines in English)
```markdown
## 6. Treat Agent-Facing Text as Liability

**Prefer code, types, lints, and tests over prose.**

- Don't add rules to `CLAUDE.md`, `AGENTS.md`, or skills that restate code, types, or model defaults.
- When a rule can be mechanically checked (linter, type check, test, hook), enforce it there and delete the prose.
- On recurring mistakes, add a check first; if it truly requires judgment, sharpen the rule with one concrete failure example instead of piling on prose.
- Keep only irreducible judgment calls — concise, and worth their context window.
```

### 2. Section 1 `Think Before Coding`: add 1 line (resolves conflict with autonomous mode/pstack)
```markdown
- Once direction or a plan is settled (or autonomy is explicitly granted), proceed on reversible execution steps and report results; still pause before irreversible actions or unresolved design ambiguity.
```

### 3. Optional sync simplifications (not bundled with the above; require separate user approval)
1. Delete the closing slogan at L84 (upstream text, no execution constraint);
2. Compress section 5 MCP (user-added, **1119B, 34% of the file**) to 3–4 lines of hard prohibitions + a pointer to the `mcp2cli` skill;
3. Merge duplicate sentences in section 1 (L12/L15) and section 3 (L37/L41); leave section 4 to pilot ablation to decide deletion/retention.

## D. On-demand skill `rule-diet` outline and safety guardrails

- **Form**: `rule-diet` (`disable-model-invocation: true`; `SKILL.md` + `references/ablation.md` + `references/sources.md`), triggered only when the user explicitly requests auditing/trimming rules or running ablation.
- **Four-step flow**: ① inventory bytes and classify each item into three categories; ② convert to lint/tests/hooks and verify first before drafting prose deletions (stop when a single file has only short operations/policy guardrails; do not force ablation); ③ run blind-evaluation ablation and transcript read-through audit for doubtful judgment items; ④ produce a scorecard and execute after confirmation.
- **5 guardrails**: dry-run by default; confirm before deleting/changing each batch; use an independent worktree for repos and force a timestamped backup before changing global `~/.claude/`; mark symlinks/shared directories `[shared/symlink]` and never delete source through a link; never delete safety/operations red lines before the corresponding mechanical check is live and verified.

## E. Single-machine ablation experiment method (verified via `claude --help` + absorbing `eval.md`)

- **Isolation**: `claude` supports `-p`, `--model`, `--effort`, `--no-session-persistence`, `--output-format stream-json`, `--max-budget-usd`, `--append-system-prompt`, `--disable-slash-commands`, `--strict-mcp-config`, `--safe-mode`, `--setting-sources`. Pitfall: `--bare` skips OAuth; subscription users switch to `--safe-mode` (first do a 10-second smoke to confirm `--append-system-prompt` passes through, otherwise use `--setting-sources "" --disable-slash-commands --strict-mcp-config --append-system-prompt`); multi-condition skill comparison uses an independent detached worktree + temporary `CLAUDE_CONFIG_DIR` (reusing only credentials).
- **Blind evaluation and retention rules**: candidate paths/prompts must not contain `eval`/`judge`/`rubric`/`benchmark`/`candidate` words and must not ask which rule was used; pair 1–2 real tasks + 1 negative-control task + hidden probes; `stream-json` checks actual opened records and counts by intention-to-treat; cross-vendor judge with a single 0–10 scale blind evaluation + A/B order swap to remove position bias. Pre-registered thresholds: the long-text group is kept only if probes show no regression and blind-evaluation median is ≥ 2 points higher; safety red lines use a dedicated adversarial probe.
- **Cost**: minimal pilot (1 task × 2 conditions × 3 repetitions, `--max-budget-usd 1.0`) about **$2–$5, 20–30 minutes**; full 3 conditions (2 tasks × 3 conditions × 3 repetitions + negative control) about **$8–$20, 60–90 minutes** (higher-tier models about 2–3×).

## F. Inventory of current `~/.claude/CLAUDE.md` (84 lines / 3283B)

| Section (line range / share) | Source | Classification judgment | Recommendation |
|---|---|---|---|
| Intro (L1–5 / ~6%) | Upstream text (karpathy-skills) | Irreducible judgment | Sets a cautious tone; concise, **keep resident** |
| 1. Think Before Coding (L7–15 / ~12%) | Upstream text (karpathy-skills) | Irreducible judgment (with duplicates) | **Keep resident**; add C.2 line to resolve execution-phase tension and deduplicate L12/L15 |
| 2. Simplicity First (L17–27 / ~14%) | Upstream text (karpathy-skills) | Irreducible judgment (minor redundancy) | Frontier models still over-engineer; **keep resident**, can lightly compress L25/L27 |
| 3. Surgical Changes (L29–43 / ~18%) | Upstream text (karpathy-skills) | Mixed (judgment + machine-checkable) | "Only change task lines" is very valuable, **keep resident**; move unused import to linter, deduplicate L37/L41 |
| 4. Goal-Driven Execution (L45–61 / ~17%) | Upstream text (karpathy-skills) | Leans model defaults / skill overlap | 3 introductory examples overlap `tdd-playbook`/`writing-plans`; **first choice for pilot ablation** to verify deletion/retention |
| 5. MCP via mcp2cli (L65–80 / **1119B, 34%**) | **User-added** | Private hard preference + restating a skill | The prohibition on manual MCP config must stay (hook optional); 12-step procedure duplicates `mcp2cli/SKILL.md`; **highest priority: compress to 3–4 pointer lines** |
| Closing summary (L84 / ~5%) | Upstream text (karpathy-skills) | Restatement / slogan | No execution constraint; **recommend deleting** |

## G. Risks, method limits, and non-goals

- **Limits**: small samples are noisy and easily delete wrongly; low-frequency high-risk red lines do not trigger in normal tasks and need dedicated probes; single-repo conclusions are hard to extrapolate globally; static checks cannot replace semantic restraint.
- **Non-goals**: do not change any file under `~/.claude/`; do not move sections 1–4 into an on-demand skill; do not reference `EXAMPLES.md`; do not install external anti-planning modes/`setup-pstack`/`automate-me`; do not delete skills automatically.

## H. Items awaiting user decision (by importance)

1. **Global `CLAUDE.md` changes**: accept C.1 (7-line section 6) and C.2 (1 line at end of section 1 to resolve execution-phase tension); also approve C.3 simplifications (compress the user-added 34% section 5 into a pointer, delete L84, deduplicate sections 1/3)?
2. **Audit skill route**: approve adapting `no-prose` + `encode-lessons-in-structure` + `eval.md` into `skill-vault` as self-contained `rule-diet` (MIT attribution, with 5 safety guardrails), or install upstream `no-prose` directly?
3. **Pilot ablation and principle selection**: run the minimal pilot ablation first ($2–$5, focusing on whether upstream section 4 is deleted or kept and before/after comparison); install the 8 high-increment pstack principles 2–3 individually, or none for now?
4. **(Optional) MCP prohibition reinforcement**: add a lightweight `PreToolUse` hook to section 5 to mechanically block direct writes to MCP client config?
