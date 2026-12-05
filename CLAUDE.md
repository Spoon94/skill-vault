# CLAUDE.md

The development rules for this repository live in **[AGENTS.md](./AGENTS.md)** (Chinese: **[AGENTS.zh.md](./AGENTS.zh.md)**).

Read `AGENTS.md` before making any change. It defines:

- The repository structure and how skills are organized (each skill is a self-contained directory with `SKILL.md`).
- Rules for adding and modifying skills (both index files stay in sync, docs match the implementation, role/formation/agent names carry no hyphen).
- Testing requirements (standard library first, per-skill test commands, offline mode for `hao`, stub-only verification must be labeled).
- Hard constraints (never dirty the main checkout, no pipeline commands, no recording which model an agent uses, zero runtime residue, remote resources need human confirmation first, no invented capabilities).
- The submission process (worktree + branch → conventional commit → push → PR, designs start as a Draft PR, **PRs are merged by a human**).

**This file is only an entry pointer and does not repeat those rules; `AGENTS.md` is the single source of truth — change rules there, not here.**
