[English](./README.md) | [中文](./README.zh.md)

# skill-vault

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)
[![GitHub Stars](https://img.shields.io/github/stars/Spoon94/skill-vault?style=social)](https://github.com/Spoon94/skill-vault)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Spec-blue)](https://agentskills.io/specification)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](#contributing)

> A personally collected and organized collection of **Agent Skills** for AI coding assistants, grouped by source/topic and ready to use out of the box.

Each skill is a self-contained directory. The directory holds `SKILL.md` and the resources it uses (scripts, templates, reference docs). Every skill follows the [Agent Skills specification](https://agentskills.io/specification). Any AI coding assistant that is compatible with skills — Claude Code, Codex CLI, Copilot CLI, Gemini CLI, OpenCode, and others — can load and invoke it.

## Quick start

```bash
git clone https://github.com/Spoon94/skill-vault.git
cp -r skill-vault/git-commit ~/.claude/skills/     # Claude Code + git-commit as an example
```

**See [INSTALL.md](./INSTALL.md) for the complete installation steps** (per-platform directories, symlinking, bulk installation, nested paths).

## Skill overview

![Skill overview](docs/images/skill-map.svg)

Three core lines: **explaining and orchestration** (eli5 · show-me, to make people understand) → **rendering output** (7 diagram-\* skills for drawing) → **polishing delivery** (falsify for falsification · clarify for precision · deslop-bi for naturalness). Orthogonal to these, the **multi-agent collaboration and orchestration line** runs `herdr` (pane/process primitives) → `hao` (role catalog, formations, G0–G4 gates, cross-machine status and project aggregation) → `hao-team` (a thin Plan-then-Apply orchestration layer). Content lines are about making one deliverable well; the collaboration line is about how several agents split work and verify it across panes and machines. Any formation member can call the skills above. The remaining tool skills fall into four categories — retrieval, workflow, memory, and operations — see the index below.

## Combining skills

![Combination workflow](docs/images/skill-pipeline.svg)

Pipeline: **orchestration** (show-me / eli5 choose the explanation format) → **rendering** (diagram-\* adds diagrams as needed) → **quality** (falsify for falsification) → **language** (clarify / deslop-bi set the style). Standalone tool skills (gh, tavily, tmux, etc.) are woven into any stage as needed.

**Multi-agent path**: team setup (the `hao-team` four-question wizard and confirmation → `herdr` creates panes and starts agents → `hao formation` assigns the formation) → delivery through G0–G4 gates (G0 scope → G1 plan gate → G2 build and verify → G3 review → G4 human merge; cross-machine members aggregate with `hao list --all-machines`).

**Key points**:

- `show-me` comes with inline Mermaid and focused HTML. When its built-in diagrams are enough, do not stack `diagram-*` on top. Only upgrade to the matching `diagram-*` when you need UML / cloud architecture / DOT edge routing / finished files.
- Do not run the output of `eli5` through `clarify`. eli5 wants to be vivid, clarify wants to be plain; the two pull in opposite directions. `clarify` and `deslop-bi` are mutually exclusive: the former flattens the human touch, the latter restores it.
- `falsify` targets claims / explanations / plans, not pure rendering output. `diagram-*` only draws from a description and makes no falsifiable claims.
- Single-skill combination polishes one deliverable inside one agent, serially. A multi-agent formation splits a complex task across panes by role and gate. Small jobs stay lightweight with no formation; once formed, any role can still use show-me / diagram-\* / falsify / clarify to polish its own output.
- `decision-replay` is only for explicitly re-checking one old decision against new facts or a changed audience: when the user names it, paste the old decision, the change, and the planned action; it separates evidence from inference, lists what can continue and what must pause, and ends with one owner and resume condition without granting sending rights. Simple wording changes, parameter lookups, or first-time exploration skip it.

## Skill index (55 · by scenario)

### Explaining and drawing (14 core skills)

| Skill | Purpose |
|------|------|
| [eli5](./eli5) | For people who know nothing about it: HTML with big diagrams and few words |
| [show-me](./show-me) | For technical people: orchestrated diagrams + short text that explains a topic |
| [diagram-mermaid](./diagram/diagram-mermaid) | Embed basic diagrams (flow / sequence / state / ER, 11 kinds in total) |
| [diagram-plantuml](./diagram/diagram-plantuml) | Professional diagrams: UML / cloud architecture / network / security / BPMN (icon library of 9500+) |
| [diagram-graphviz](./diagram/diagram-graphviz) | Dependency trees / call graphs / package hierarchy, fine-grained edge routing |
| [diagram-html](./diagram/diagram-html) | Shareable HTML finished diagrams / one-page explainers, dual themes + one-click export |
| [diagram-image](./diagram/diagram-image) | Produces SVG / PNG / offline HTML / GIF animations; the command line suits CI / batch processing |
| [diagram-infocard](./diagram/diagram-infocard) | Single-topic info cards with magazine-quality layout |
| [diagram-infographic](./diagram/diagram-infographic) | KPI dashboards / timelines / SWOT / funnels / comparisons |
| [falsify](./falsify) | Falsification: force a counterexample + failure mechanism + boundaries into an artifact |
| [clarify](./clarify) | Precise delivery: rewrites both Chinese and English under the ASD-STE100 controlled language |
| [deslop-bi](./deslop-bi) | Natural delivery: removes the AI flavor and restores the human touch |
| [obsidian/defuddle](./obsidian/defuddle) | Extracts clean Markdown from web pages, saves tokens |
| [obsidian/knap](./obsidian/knap) | Batch-renders Markdown notes from templates + structured data |

### Development workflow (18)

| Skill | Purpose |
|------|------|
| [superpowers/brainstorming](./superpowers/brainstorming) | Before starting out: design exploration and requirements clarification |
| [superpowers/writing-plans](./superpowers/writing-plans) | Once there is a spec: write multi-step implementation plans |
| [superpowers/executing-plans](./superpowers/executing-plans) | Execute implementation plans |
| [superpowers/subagent-driven-development](./superpowers/subagent-driven-development) | Run independent tasks in parallel with subagents |
| [superpowers/dispatching-parallel-agents](./superpowers/dispatching-parallel-agents) | Dispatch 2+ independent tasks to parallel agents |
| [tdd-playbook](./tdd-playbook) | Standalone language-agnostic TDD playbook: boundaries, test design, honesty, schools and two-layer refactoring |
| [rule-diet](./rule-diet) | Audit agent-facing rules and skills: convert enforceable rules into checks, test uncertain rules by ablation, output a report only by default |
| [superpowers/systematic-debugging](./superpowers/systematic-debugging) | On a bug / test failure: systematic debugging |
| [superpowers/verification-before-completion](./superpowers/verification-before-completion) | Before claiming completion: verify first |
| [superpowers/requesting-code-review](./superpowers/requesting-code-review) | Before merging: request a code review |
| [superpowers/receiving-code-review](./superpowers/receiving-code-review) | After receiving review comments: evaluate first, then change |
| [superpowers/finishing-a-development-branch](./superpowers/finishing-a-development-branch) | Implementation done: finish up the development branch |
| [superpowers/using-superpowers](./superpowers/using-superpowers) | At the start of a session: how to discover and use skills |
| [git-commit](./git-commit) | Standardized commit messages (Conventional Commits) |
| [worktrunk](./worktrunk) | Worktrunk (`wt`) worktree management, hooks, configuration |
| [hunk-review](./hunk-review) | Work with Hunk's interactive diff review sessions |
| [decision-replay](./decision-replay) | Re-assess an earlier decision against new facts (continue, revise, withdraw, or verify first); optional offline review-snapshot diff |
| [anthropics/skills/skill-creator](./anthropics/skills/skill-creator) | Create / improve skills, measure skill performance |

### Retrieval and information (5)

| Skill | Purpose |
|------|------|
| [semble](./semble) | Semantic code retrieval, replaces grep+read, saves ~98% tokens |
| [tavily](./tavily) | Web search / extraction / crawling / research, with citations |
| [gh](./gh) | GitHub CLI workflows: issues / PRs, JSON output, pagination, search, `gh api`, attachments, discussions, issue artifacts, remote file reads, events, auth, worktrees |
| [obsidian/obsidian-cli](./obsidian/obsidian-cli) | Read / create / search vaults through the Obsidian CLI |
| [agentsview-cli](./agentsview-cli) | Local AI session history: sync / search / cost reports |

### Notes and memory (5)

| Skill | Purpose |
|------|------|
| [engram-mem](./engram-mem) | Persistent memory across sessions (local SQLite, for both work and life) |
| [obsidian/obsidian-markdown](./obsidian/obsidian-markdown) | Obsidian Markdown: wikilinks / embeds / callouts / properties |
| [obsidian/obsidian-bases](./obsidian/obsidian-bases) | Obsidian Bases (`.base`): views / filters / formulas / summaries |
| [obsidian/json-canvas](./obsidian/json-canvas) | JSON Canvas (`.canvas`): nodes / edges / groups |
| [anthropics/skills/doc-coauthoring](./anthropics/skills/doc-coauthoring) | Structured co-writing |

### Operations and integrations (7)

| Skill | Purpose |
|------|------|
| [tmux](./tmux) | Drive tmux from scripts: background sessions / send-keys / capture-pane |
| [herdr](./herdr) | Herdr CLI for controlling the terminal multiplexer and coordinating agents |
| [hao](./hao) | Tiered multi-agent collaboration on herdr — gated formations (`formation`), file/sentinel/ledger waiting, cross-machine `say`, naming & restore, and the `#trusted` information boundary (first grant from an interactive terminal, delegated grants from active trusted agents with local process checks, human-only revocation; `release` / `ask --card`, session audit, `doctor --boundary`); expanded catalog of 76 roles with deliverables across R&D and non-R&D work, curated 2,000-name pool with sensitive/CLI-kind denylist, `suggest` name+role recommendations, default/enhanced trusted communication modes, the domain-scoped trust store (`HAO_TRUST_DIR`/`HAO_TRUST_DOMAIN`) with revoked tombstones and human-gated repair, read-only `status --show-trust`/`doctor --boundary` diagnostics, unified standard cards for low↔low peer messages/questions with `card_id`/`reply_to` result linkage and generic `card_id` metadata on enhanced `ask --card`/`release`, [task cards](./hao/references/task-cards.md) with validated `ask --task`, domain-wide seat checks, `review` and linked rework, Herdr pull for approved cross-machine task results, private local delivery, and paired high-trust cross-machine questions (`stub-verified only` for cross-machine paths); on-demand cross-machine adapter lifecycle (`adapter probe/start/release`, approved default or custom launcher resolution, bounded lease lifecycle, borrowed reuse, restart, and six-guard release; `stub-verified only` for cross-machine paths); read-only `status --tasks` five-state task list and unified wait budget propagation |
| [hao-team](./hao-team) | Plan-then-apply team formation on herdr: four-question wizard, live hao formation data, CLI/model probing, confirmation before creating resources, single-vs-subagent-vs-team selection, boundary gate for sensitive teams, tab/layout orchestration, teardown and worktree cleanup, cross-machine adapter lifecycle (`probe`, reuse, restart recheck, safe release), explicit-context waiting and task-list views |
| [opencli](./opencli) | Turns websites / Electron apps / external CLIs into a unified operating surface |
| [mcp2cli](./mcp2cli) | Turns MCP / OpenAPI / GraphQL into CLIs |
| [anthropics/skills/mcp-builder](./anthropics/skills/mcp-builder) | Build high-quality MCP servers |

### Documents and design (6)

| Skill | Purpose |
|------|------|
| [anthropics/skills/docx](./anthropics/skills/docx) | Word document creation / editing |
| [anthropics/skills/pdf](./anthropics/skills/pdf) | PDF processing |
| [anthropics/skills/pptx](./anthropics/skills/pptx) | PowerPoint creation / editing |
| [anthropics/skills/xlsx](./anthropics/skills/xlsx) | Excel spreadsheet creation / editing |
| [anthropics/skills/frontend-design](./anthropics/skills/frontend-design) | Frontend visual design guidelines |
| [anthropics/skills/theme-factory](./anthropics/skills/theme-factory) | Apply themes to artifacts (slides / documents / web pages) |

> `anthropics/template` (a scaffold template) is not listed in the index — it is the starting point for a new skill, not a usable skill.

## Installation

**Agents read [INSTALL.md](./INSTALL.md)** — it contains step-by-step installation instructions per platform.
Humans only need to know: copy the skill directory into the platform's skills directory, or use `npx skills add <repo-url>` to install in bulk.

## Differences from the upstream projects

To keep everything usable out of the box, this repository maintains the following local invariants for vendored content. Any upstream sync must preserve them:

| # | Invariant | Reason | Scope |
|---|--------|------|----------|
| I1 | `description` ≤ 1024 characters; when it is too long, store a trimmed version | Hard limit of the pi harness; anything longer fails with `description exceeds 1024 characters` | `diagram/diagram-{html,mermaid,plantuml}`: `diagram-html` v3.4.0 upstream is 588 characters (within the limit, no trimming needed); `diagram-mermaid` and `diagram-plantuml` are locally trimmed from 1159/1452 to 850/837 characters |
| I2 | A `description` that contains `:` / quotes or other YAML special characters must be quoted | Otherwise YAML parsing fails with `Nested mappings are not allowed in compact mappings` | `semble/SKILL.md` (self-authored, quoted locally), `gh/SKILL.md` and `worktrunk/SKILL.md` (unquoted upstream, quoted locally) |
| I3 | ~~Flattening of relative paths referenced inside the repository~~ **fixed upstream** | Upstream switched to flat paths in 2026-10, so no local patch is needed any more | — (formerly `superpowers/brainstorming/SKILL.md`) |
| I4 | opencli has a different structure: the 5 sub-skills under upstream `OpenCLI/skills/` (opencli-usage / opencli-browser / opencli-adapter-author / opencli-autofix / smart-search) are merged into a single `opencli/SKILL.md` + `opencli/references/` | One unified entry point that routes by task type, so that 5 skills do not all end up in the context | The whole `opencli/` directory: sub-skill frontmatter removed, and the `references/` path prefixes rewritten to the local layout (`adapter/`, `search/`) |
| I5 | opencli's strategy terminology comes in two sets (the capitalized terms of the upstream documentation layer in references vs the lowercase tags at runtime), and `SKILL.md` has to maintain a mapping table | The upstream docs are out of step with their own CLI output; locally, an agent must be able to match the terminology in references to the actual output of `list -f json` | The「术语对照」(terminology mapping) table in `opencli/SKILL.md` |
| I6 | The `diagram/` family consolidates skills from several origins: `diagram-mermaid` is self-authored; `diagram-plantuml` merges 9 PlantUML sub-skills from `markdown-viewer/skills`; `diagram-html` comes from `archify`; `diagram-image` comes from `fireworks-tech-graph`; `diagram-graphviz` / `diagram-infocard` / `diagram-infographic` (upstream bare names: graphviz / infocard / infographic) come from `markdown-viewer/skills` | They are all diagram skills, so keeping them in one place eases routing and discovery | `diagram/diagram-{plantuml,graphviz,infocard,infographic}/` |
| I7 | The diagram family is uniformly named with the `diagram-*` prefix rather than the upstream names: `diagram-html` (upstream `archify`), `diagram-image` (upstream `fireworks-tech-graph`), and `diagram-graphviz` / `diagram-infocard` / `diagram-infographic` (bare names graphviz / infocard / infographic upstream in `markdown-viewer/skills`) | Naming consistency within the family takes priority over upstream fidelity; it also makes them easier to locate by name | `diagram/diagram-{html,image,graphviz,infocard,infographic}/`; reapply the rename + `name` field patch when syncing these upstreams |
| I8 | In `worktrunk/reference/claude-code.md` the description of `wt-switch-create` keeps the upstream wording but carries a「本仓库未收录」(not included in this repository) note | The skill was deleted (the user does not need it) while the upstream text still mentions it; the note keeps an agent from assuming it is available | `worktrunk/reference/claude-code.md` |
| I9 | `diagram-{graphviz,infocard,infographic}` are frozen at the version from before the markdown-viewer/skills merge | In 2026-10 upstream merged these 3 (and the other sub-skills in the same repository) into a single `documd-visuals`; the original directories were deleted and the new package requires Node 18+ and Chrome; locally the old version that needs no build is kept | `diagram/diagram-{graphviz,infocard,infographic}/`; skip these 3 on the next sync |

Apart from the invariants above, the remaining content is kept identical to the respective upstream projects.

## Contributing

PRs and issues are welcome:

- Adding a skill: put it under the matching category directory, and append a row to the table in this README.
- Fixing / improving an existing skill: discuss it in an Issue first, then open a PR.
- Commit conventions: follow [Conventional Commits](./git-commit).
- Development rules: see [AGENTS.md](./AGENTS.md) (Chinese: [AGENTS.zh.md](./AGENTS.zh.md)); CLAUDE.md is the entry pointer.

## License

[MIT](./LICENSE)
