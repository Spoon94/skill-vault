# herdr-agent-ops cross-agent generalization proposal

> Background: this skill is not only for Claude Code, but also for other CLI agents (25 kinds supported by herdr: pi, Codex, and other CLI agents…).
> Roles: Claude reviews/designs + cross-agent live testing; forge implements. Branch: the feature branch (PR #8).

## Evidence: current code's behavior with generic agents (baseline failure)

Live-tested with a one-shot pi instance (pane `<pane>`, cwd `<tmp>/hao-xagent` — outside this repo, skill not installed, `hao` not on PATH):

```
hao ask <pane> "answer only pi-ok" --wait --timeout 180   → rc=4 (timeout)
pi's exact words: "Let me just answer "pi-ok" and print the backup signal."
```

| # | Finding | Evidence | Impact |
|---|---|---|---|
| 1 | **The prompt tells the peer to "call hao done" without a path** | `build_prompt` outputs `call hao done --token …`; earlier tests passed only because forge's cwd happened to be this repo | Any agent with a different cwd, no skill installed, or not on PATH cannot call the main channel and falls back to the fragile text sentinel |
| 2 | **Matcher tail decoration lacks pi's border glyph** | Real pi pane sample: content lines end with `│`, last block ends with `┃` (U+2503); `SENTINEL_RE` tail class includes `│` but not `┃` | Even when pi prints `HAO_DONE hao-… ┃` at normal width, it does not match |
| 3 | Decoration character sets copied in three places | `SENTINEL_RE` / `_PREFIX_LINE_RE` / `_HEX_CONT_RE` each inline their own character class | Adapting to a new agent TUI requires editing three places, easy to miss |
| 4 | Docs contain Claude Code-specific references | SKILL.md `${CLAUDE_SKILL_DIR}`; README alias `~/.claude/skills/…`; protocol.md "Bash tool stdout does not enter pane snapshot" | Other agents reading entry docs cannot resolve paths |
| 5 | No guidance for unknown-status agents | herdr cannot detect agent status → `agent_status=unknown` → wait defaults to exit 9 | Generic agents fail on first use without knowing to add `--accept-unknown` |
| 6 | Platform limits undocumented | Ledger uses `fcntl` (POSIX) | Native Windows unsupported; docs do not mention it |

Real pi glyphs (sampled from <pane>): `│ ┃ ─ └` (borders), `● ·` (bullets), `✓ ↺ █ …` (status).

## Fixes

### G1 (P1) Main channel usable for any agent: embed hao's absolute command in the prompt
- Add `hao_command()`: if `shutil.which("hao")` hits → `hao`; otherwise `"<sys.executable or python3> "<script realpath>""` (when `__file__` is unavailable, fall back to `co_filename`, same existing pattern as `_load_module`).
- The preferred report in `build_prompt` changes to a **complete executable command**: `execute: <HAO_CMD> done --token <full token> --summary "<key conclusion>"`; add a sentence: if that command cannot be executed (e.g. cross-machine), print only the backup signal. Echo-protection constraint unchanged.
- **Acceptance**: one-shot pi instance with `/tmp` cwd completes via ledger with summary on `hao ask … --wait` (live-tested by Claude, also true in hostile narrow panes — main channel does not depend on rendering).
- Tests: prompt contains an absolute path (or bare `hao` when PATH hits).

### G2 (P1) Remove Claude Code specifics from docs
- SKILL.md: `${CLAUDE_SKILL_DIR}/scripts/hao` → generic wording: `scripts/hao` (same directory as this file, resolved from the path that loaded this skill; in shell `python3 <skill directory>/scripts/hao`), plus a note on PATH/alias approaches.
- README: change alias example to generic path `/path/to/herdr-agent-ops/scripts/hao`, noting each agent platform's skill directory is in repo `INSTALL.md`.
- protocol.md: "Bash tool stdout does not enter pane snapshot" → "tool stdout from some agents (such as Claude Code) does not enter pane snapshots".

### G3 (P1) Sentinel matcher adapts to other agent TUIs
- Consolidate decoration characters into **one shared constant** (prefix class + tail class), referenced by all three regexes.
- Add border and status glyphs to the tail/prefix classes: `┃ ┆ ┇ ┊ ┄ ┈` (vertical line variants), `─ ━` (horizontal), `└ ┘` (corners), `✓ ✔`. Keep all r8–r14 protections (standalone anchoring, <12-hex fragments, total length ≤32, strict recomposed-line validation) unchanged.
- Test fixtures (normal-width synthetic lines, token constructed at runtime): `HAO_DONE hao-<tok> ┃`, `… │`, `│ HAO_DONE hao-<tok> │`, `● HAO_DONE hao-<tok>`, `… ┃ ✓`; keep the negative case "prompt echo line is not joined".
- protocol.md: state that the decoration character set is a single data-driven constant, and how to sample for a new agent (`herdr pane read <pane> --source recent-unwrapped`).

### G4 (P2) Guidance for unknown status/no agent
- SKILL.md and README: add `--accept-unknown` for agents with `agent_status=unknown`; for panes without agents, use `--no-agent` or `file` mode.
- Verify that exit 9 / exit 3 (agent-less pane without `--no-agent`) stderr text already directly hints the corresponding flag.

### G5 (P2) Platform and scope notes
- README prerequisites: POSIX (macOS/Linux, ledger depends on `fcntl`), python3 ≥ 3.9, works with any agent supported by herdr (`herdr agent start --help` lists kinds).

## Constraints

1. G3 changes only decoration constants and fixtures, not join/validation logic.
2. Each item has tests; all green + integration smoke test; docs protected by D9/D10 guards.
3. One conventional commit: `feat(hao): cross-agent portability (G1-G5)`; after push, brief ≤20 lines and then `hao done`.

---

# Second round (H1–H5): align with official spec and repository conventions

## Research conclusions (inside repo + external official docs)

| Source | Convention |
|---|---|
| Agent Skills official spec (agentskills.io/skill-creation/using-scripts) | Reference scripts by **path relative to the skill root** (`python3 scripts/x.py`), agents resolve automatically; **list available scripts** in SKILL.md; put prerequisites in SKILL.md, put runtime environment requirements in the `compatibility` frontmatter field (≤500 characters) |
| Another CLI agent's official docs | "Paths written inside the skill are relative to the directory containing `SKILL.md`" |
| Codex / pi / VS Code / other CLI agents | All implement Agent Skills spec, relative paths; pi distinguishes "directly executable (shebang + executable bit)" from "run via interpreter" scripts |
| Another CLI agent's official docs | Directly support `SKILL.md` (`~/.<cli>/skills/` or `.<cli>/skills/`); after activation the model can access the whole skill directory. **No `<CLI>.md` needed** |
| Repo `superpowers/writing-skills` | **Invoke scripts via interpreter, never run directly** — some harness packagers strip the executable bit |
| Repo `diagram/diagram-image` | `SKILL_ROOT="${CLAUDE_SKILL_DIR:-<absolute path from Codex skill metadata>}"; python3 "$SKILL_ROOT/scripts/…"`; "do not assume cwd or the previous command's shell variables still exist" |
| Repo INSTALL.md | Per-platform skill directory table; however the third-party CLI row says "see its CLI-specific instruction file" — none of the 0 skills in the repo has that file; outdated convention |

**Conclusion**: current SKILL.md's `python3 <skill directory>/scripts/hao` direction is right, but misses three things — the spec-required "available scripts" list, per-harness path resolution notes (`SKILL_ROOT` idiom), and the explicit interpreter invocation constraint; frontmatter lacks `license`/`compatibility`. Also the peer side still depends on a long absolute-path command — installing into PATH is the shortest and most stable form for any agent.

## Fixes

### H1 (P1) SKILL.md aligns with official spec and repository conventions
- Unify invocation form as `python3 scripts/hao …` (relative to the SKILL.md directory).
- Add a "locate the script" subsection (borrowing diagram-image style): resolve per platform from the SKILL.md directory; Claude Code uses `${CLAUDE_SKILL_DIR}`; when shell cwd is not the skill directory, use `SKILL_ROOT="${CLAUDE_SKILL_DIR:-<directory containing this SKILL.md>}"; python3 "$SKILL_ROOT/scripts/hao" …`; state not to assume cwd or previous shell variables persist.
- Add an "available scripts" list: `scripts/hao`.
- Put prerequisites into the body: herdr ≥ 0.9.5, `HERDR_ENV=1`, python3 ≥ 3.9, POSIX.
- State clearly "always invoke via interpreter, never run directly"; alias/wrappers also use `python3`.
- Add `license: MIT` and `compatibility: "Requires herdr >= 0.9.5 with HERDR_ENV=1, python3 >= 3.9, POSIX (macOS/Linux)."` to frontmatter.

### H2 ~~`hao install`~~ — cancelled (user hard constraint)
**User requirement: hao lives inside the skill; installing outside the skill is forbidden.** This item originally planned to write a wrapper into a PATH directory and has been cancelled and reverted entirely:
- Do not provide `install` / `uninstall` / `--print-alias`, create wrappers or symlinks, or write any file outside the skill directory.
- `hao_command()` **always** outputs an absolute path invocation of the in-skill script (`"<python>" "<skill directory>/scripts/hao"`), and does not trust a same-named program on PATH (a same-named `hao` outside the skill has an untrusted source).
- Docs do not recommend alias/PATH installation; the entry states "`hao` always lives inside the skill; never copy, link, or install elsewhere".
- Constraints recorded in SKILL.md and README.

### H3 (P2) README
- Change the 30-second quick-start step 0 to `python3 <skill directory>/scripts/hao doctor`; delete alias suggestions; in the command table, mark `hao` clearly as shorthand for that command; one sentence states the relative-path convention and points to INSTALL.md.

### H4 (P2) Peer prompt and wake notification
- Prompt embeds the full invocation command from `hao_command()` (via interpreter, in-skill absolute path); wake notifications embed the full command too, so the receiver executes it verbatim. Neither form depends on PATH.


### H5 (P3) INSTALL.md third-party CLI row fix
- Change to: `~/.<cli>/skills/` or in-project `.<cli>/skills/` (official support for `SKILL.md`). Only change this line.

## Acceptance (Claude)
- SKILL.md: no `${CLAUDE_SKILL_DIR}`-only invocation form; includes relative-path form, location notes, available scripts list, and prerequisites.
- Hard constraints: code has no install-like command; `hao` is not on PATH and no files exist outside the skill directory; `hao_command()` always outputs the in-skill absolute script path; docs contain no alias/PATH installation wording.
- Cross-agent retest: one-shot pi (cwd in /tmp, skill not installed, hao not on PATH) executes the full command embedded in the prompt, and the task completes via ledger with summary.
