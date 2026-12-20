# AGENTS.md

This repository is a **collection of Agent Skills** (`skill-vault`). Each skill is a self-contained directory. Anyone who clones the repository can install, modify, and test skills. This file documents the repository structure and development rules for both humans and AI coding agents.

## Repository structure

- **Top-level directory = one skill**: `<skill>/SKILL.md` (required, with frontmatter) plus the scripts, templates, and reference docs the skill uses (`references/`).
- **Directories grouped by source/topic**: `anthropics/skills/<skill>/`, and each subdirectory of `diagram/`, `obsidian/`, and `superpowers/` is also a skill with its own `SKILL.md` (`anthropics/template/` is a scaffold, not a skill).
- **Documentation**: `README.md` (English, default) and `README.zh.md` are the repository index; `INSTALL.md` / `INSTALL.zh.md` are the install guide. `docs/superpowers/{specs,plans}/` holds designs and implementation plans.
- **Tests**: `tests/<skill>/` (e.g. `tests/hao/`, `tests/hao_team/`).
- **`agents/`**: the maintained global instruction files, `CLAUDE.md` and `AGENTS.md` (same content, different titles). This directory is not a skill.
- **`hao/` and `herdr/`**: skills tied to the herdr terminal multiplexer, with extra hard constraints (below).

## Skill structure conventions

- Every skill directory must contain `SKILL.md`, whose frontmatter includes at least `name` (matching the directory name, kebab-case), `description` (a valid YAML string: quote it or use a block scalar when it contains YAML special characters such as `: `, quotes, or backticks), and `compatibility` (required when the skill has prerequisites — OS, CLI, or environment variables, e.g. `HERDR_ENV=1` when required).
- Skills are self-contained: everything they need at runtime lives inside the directory, never outside the repository.
- Skill docs are written in each skill's own language (Chinese for `hao/` and `hao-team/`, English for `herdr/`). Commands, flags, and field names stay verbatim. Command examples must actually work.

## Adding a skill

1. Create the directory and write `SKILL.md` (valid frontmatter) plus its resources.
2. Add one row for it in the matching category table of both `README.md` and `README.zh.md`, **keeping the counts in sync**.
3. Add tests under `tests/<skill>/` (at least frontmatter validity and key behavior).
4. Submit using the process below.

## Modifying a skill

- **Docs must match the implementation**: behavior changes require updating `SKILL.md`, `README.md`, and `references/`; CLI surface changes require updating the command table and examples.
- **Sync the root docs too**: when you change a skill, also update the root `README.md` / `README.zh.md` (skill index), `INSTALL.md` / `INSTALL.zh.md` (when its prerequisites change), and `CHANGELOG.md` (record the change). A skill change is not done until the root index, install notes, and changelog reflect it.
- **Role names, formation names, agent names, and position names use lowercase letters only, no hyphen** (`-` is the separator in hao's label protocol `hao-<name>-<role>`).
- Where guard tests exist (e.g. `tests/hao/test_doc_commands.py`, `test_phase_d9.py`), they must pass; never relax an assertion just to get green.

## Tests

- Prefer the Python standard library only; do not add third-party dependencies.
- Run one skill's tests: `cd tests/<skill> && python3 -m unittest discover -s . -p 'test_*.py'`.
- For `hao`, also run **offline mode** (herdr absent from PATH): `PATH=/usr/bin:/bin "$(which python3)" -m unittest discover -s . -p 'test_*.py'`.
- Features that can only be verified with stubs (herdr-related, cross-machine) must be documented as "stub-verified only".

## Hard constraints (do not violate)

- **Never dirty the main checkout**: do new work in a separate worktree and branch, not in the main checkout.
- **No pipeline commands, no recording which model an agent uses, no summary-length tiering** (hao's established boundaries).
- **Zero runtime residue**: task records, result files, and locks are deleted once consumed; no long-lived processes, and nothing written to the home or XDG state directories (unless the skill itself requires it).
- **Remote resources need human confirmation first**: do not create or install resources on a user's remote machine automatically; SSH authentication is done by a human, and agents never run `herdr machine add` / `reconnect` / `server stop` on their own.
- **No invented capabilities**: paths that were not verified (cross-machine, remote) must be labeled as such.

## Submitting changes

1. `git worktree add ../.worktrees/<repo>-<topic> -b <type>/<topic> origin/main` and make all changes there.
2. Commit in **conventional commit** form (`feat:` / `fix:` / `docs:` / `test:` / `perf:` / `chore:`).
3. `git push -u origin <branch>` and open a PR with `gh pr create --base main`; design-only changes start as a **Draft PR** for human review.
4. **PRs are merged by a human**, never by an agent; never push to main.
5. Design and plan documents go to `docs/superpowers/{specs,plans}/`; execution records go into the corresponding plan file.

## For AI agents

- Read the target skill's `SKILL.md` and its `references/` before changing anything; read `hao/references/workflow.md` before working on `hao`.
- For team collaboration, role and formation definitions belong to `hao/`; this file only states repository-wide rules.
- Verify facts before writing them (test counts, command behavior, directory layout); do not rely on memory.
