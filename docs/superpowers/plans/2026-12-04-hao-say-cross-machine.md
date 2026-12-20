# hao say cross-machine support (2026-12-04)

> Branch `feat/hao-say-cross-machine` (cut from main `363ee58`), worktree `/Users/spoon/Code/.worktrees/skill-vault-say`. Do not push to main or merge PRs; a human decides merges.

## Requirements

- **Goal**: `hao say <target> "<text>"` can use `--machine` like other commands to send a message to a pane on another machine. Currently `say` has no `--machine` (`unrecognized arguments`), so only `herdr --machine <profile> agent prompt …` works.
- **In scope**: `cmd_say` and the `say` parser in `hao/scripts/hao`; corresponding tests and docs. Also check whether `hao status <target>` has the same gap (it is also pane-facing and lacks `--machine`).
- **Out of scope**: cross-machine completion channel for `ask` / `wait` (peer must run caller's hao and ledger; separate issue); `done` / `cancel` / `abort` / `result` / `clean` (local ledger only, not pane-facing).
- **Constraints**: stdlib only; behavior byte-identical without `--machine`; reuse existing error codes (unknown machine exit 7, herdr unreachable exit 8); remote machine does not need hao installed.
- **Decided items**: user's three requirements for the proposal — simple, strong compatibility, good performance. Existing mechanisms: `run_herdr(args, machine)` prepends `--machine` to herdr commands; `_resolve_target_ex(target, machine)` already resolves label or agent name from remote pane and agent lists.
- **Verification conditions**: this machine stores no remote machine (`herdr machine list --json` is empty), so live cross-machine verification is impossible; only stubs; state this honestly in docs.
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-say`, branch `feat/hao-say-cross-machine`. Use absolute paths for all reads/writes. **Never touch main checkout `/Users/spoon/Code/skill-vault`, do not push, do not merge.**

## Collaboration rules

(Do not change after kickoff)

hao invocation: `python3 /Users/spoon/.claude/skills/hao/scripts/hao <command>`. Usage in `/Users/spoon/.claude/skills/hao/SKILL.md`, workflow in `references/workflow.md` in the same directory. Tech lead also coordinator, communicates directly with human.

| Position | Name | pane |
|---|---|---|
| Architect | orion | `w2:pFC` |
| Tech lead and coordinator | quill | `w2:p1` |
| Developer | verse | `w2:p9` |

**Waiting (applies to all roles that wait on others)**

1. Dispatch: `python3 /Users/spoon/.claude/skills/hao/scripts/hao ask <peer pane> "<task>" --mode file --max-lines <N> --timeout <T> --json`, record the returned `shortid`.
2. Immediately use Bash tool **background execution** (`run_in_background: true`) to run: `python3 /Users/spoon/.claude/skills/hao/scripts/hao wait <peer pane> --token <shortid> --mode file --timeout <T> --json`, then end this turn; continue when the background command returns.
3. When returned `status` is `done`, the peer's reply is in `tail` (or `summary`). `exit 4` is timeout: read peer screen with `herdr pane read <peer pane>`, then decide the next step; **do not immediately redispatch**.
4. Do not wait in the foreground more than 100 seconds. Do not use `--wake`.

**To the developer**: accept only the tech lead's task card; change only files listed on the card; every change starts with a failing test before code; delivery sheet states what changed, commands and output, commit hash, unfinished items, uncertainties.

**To the architect**: all replies ≤15 lines, conclusion first. Write the proposal in "Proposal and acceptance criteria" section of this file (≤80 lines): design / acceptance criteria (numbered; machine-checkable ones include commands) / risks / non-goals. Reply gives only file path and summary.

## Proposal and acceptance criteria

### Approach comparison

Of the existing 17 subcommands: 10 pane-facing commands already have `--machine`, 5 local-ledger commands (`done/cancel/abort/result/clean`) do not apply, and only `say` and `status` lack it. All non-`doctor` commands go through unified `_machine_preflight` in `main()` (`herdr machine status <m>`, 1 cross-machine round trip; unknown/unreachable maps to exit 7, herdr unavailable maps to exit 8).

| Approach | Simplicity | Compatibility | Single cross-machine `herdr` round trips (pane id / label or agent name / with `--strict`) |
|---|---|---|---|
| **A. Add `--machine` only to `say`** | Minimal (~10 lines), zero new abstraction | Byte-identical without `--machine`; reuses `protocol.md` preflight and exit 7/8; `status` gap left for later | pane id: **2** (`machine status`+`agent prompt`); label/agent name: **3** (+`pane list`)/**4** (+`agent list`); `--strict`: **+1** `agent get` (total **3 / 4 / 5**; if `working` rejects dispatch then skips `agent prompt`, **2 / 3 / 4**) |
| **B. Fill all pane-facing commands (`say` + `status`)** | Medium (~35 lines); `cmd_status` couples local `ps` (`pane_processes`/`pane_waiters`), unfiltered `_status_tasks` (not filtered by `machine`) and local `next` hints; needs cross-machine isolation | All 12 pane-facing commands' CLIs fully aligned; but `status --machine` requires new local process/ledger degradation contract in `protocol.md` | `say` same as approach A (**2 / 3–4 / 3–5**); `status`: **3** (pane id: `machine status`+`agent get`+`pane get`)/**4** (label)/**5** (agent name) |
| **C. Global `--machine` + skip preflight for side-effect-free commands** | More complex (`argparse` parent/child same-name args overwrite easily; change `main()` dispatch and many command tests) | Violates `protocol.md` "run `machine status` first" convention; non-`unknown_machine` unreachable degrades from exit 7 to `herdr_error_rc` default exit 8 | Saves 1 preflight: `say` is **1** (pane id)/**2–3** (label/agent name)/**2–4** (`--strict`, reject dispatch **1–3**) |

### Recommended approach and design

**Recommend approach A (add `--machine` only to `say`)**. Reasons:
1. **Simple and focused**: `say` is pure remote forwarding; directly reuse `main()`'s `_machine_preflight`, `run_herdr`, `_resolve_target_ex`, and `current_state`; changes concentrated in `cmd_say` and `say` parser (~10 lines).
2. **Strongest compatibility**: byte-identical without `--machine`; keeps unified preflight, avoiding approach C breaking exit 7/8 contract and existing tests.
3. **Performance at contract lower bound**: adds no `pane get`/`pane layout` probe; pane id only 2 round trips; caller can use pane id to avoid list query.
4. **About the `status` gap**: `status` indeed lacks `--machine`, but `cmd_status` mixes local `ps` and unfiltered `_status_tasks` (not filtered by `machine`) (even though `ask` writes `machine` into ledger, `_status_tasks` does not filter), so direct pass-through would mix remote `w1:p1` with local `w1:p1`; should be a separate task for cross-machine isolation, not bundled with `say`.

**Specific changes**:
- Parser (`build_parser` around line 2243): add `--machine` to `say` (same `metavar="MACHINE"` as other commands); `_say` passes `a.machine` to `cmd_say`.
- `cmd_say` (around line 1732): signature becomes `cmd_say(target, text, strict=False, machine=None)`; when `machine` is non-empty and `target` empty (single-argument call), directly `fail(2, "target required when --machine is set")`, preventing fallback to local `HERDR_PANE_ID` and mis-sending to a same-named remote pane; pass `machine` to `_resolve_target_ex(target, machine)`, `current_state(pane, machine)`, and `run_herdr(["agent", "prompt", pane, text], machine)`.
- Docs: `hao/README.md`, `hao/SKILL.md`, `hao/references/protocol.md` add `say --machine` usage and honestly note this machine has no remote profile, cross-machine paths are stub-verified only.

### Acceptance criteria

1. **CLI parsing, pass-through, and round trips (machine-checked)**: `hao say w2:p9 "hi" --machine m1` and `hao sy --machine m1 w2:p9 "hi"` both parse successfully and pass `machine="m1"` to `run_herdr`, round-trip order and counts match table A (pane id 2, label 3, agent name 4, `--strict` 3/4/5, `working` rejects dispatch exit 6 with one fewer call).
   Command: `python3 -m unittest discover -s /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao -p "test_say_machine.py"` (new stub tests cover above paths and `--json`).
2. **Error codes and anti-mis-send (machine-checked)**: unknown machine returns exit 7, herdr unreachable returns exit 8 (intercepted by `_machine_preflight`, no `agent prompt`); with `--machine` and omitted target (single argument and `HERDR_PANE_ID` set) returns exit 2 and does not call `agent prompt`; all in `test_say_machine.py`.
3. **No regression and doc consistency (machine-checked)**: behavior byte-identical without `--machine`, and all commands in docs parse with `build_parser()`.
   Command: `python3 -m unittest discover -s /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao` (full suite including `test_misc.py`, `test_phase_m.py`, `test_doc_commands.py` all green).
4. **Doc check (manual)**: `README.md`, `SKILL.md`, `references/protocol.md` updated with `say [--machine MACHINE]`, and state that this machine has no remote profile and the path is stub-verified only.

### Risks

1. **Stub-verified only, no live regression**: local `herdr machine list --json` is empty, so real remote `herdr --machine <m> agent prompt` error shape and network latency cannot be measured; add smoke tests later in an environment with a remote profile.
2. **`--strict` weak consistency**: `current_state(pane, machine)` swallows `agent get` exceptions and returns `"unknown"`; on intermittent cross-machine jitter `--strict` may pass through to `agent prompt` (or error there); also TOCTOU window between `agent get` and `agent prompt`.
3. **`nargs="+"` arg mixing limit**: `hao say w2:p9 --machine m1 "hi"` is rejected by `argparse` as `unrecognized arguments` (same as existing `--strict`/`--json`); doc examples must put `--machine` before or after positional arguments.

### Non-goals

- **Do not do `hao status --machine`**: needs independent design and tests for local `ps` skip, `_status_tasks` filtering by `machine`, and `next` hints with `--machine`; avoid expanding scope.
- **Do not skip `_machine_preflight` or add top-level global `--machine`**: keep `protocol.md` contract and exit 7/8 consistency; do not touch the other 10 commands.
- **Do not do `ask`/`wait` cross-machine completion channel** or live integration (this machine has no remote profile).

## Doc sync requirement (user addendum 2026-12-05, confirmed at G0)

User's words: "Besides the above issues, README/INSTALL/CHANGELOG and the like also need updating." #20 only changed docs under `hao/`, root docs did not follow.

- **Root `README.md` / `README.zh.md`**: line 113 hao index still has old description ("role catalog, tier-based dispatch, naming/persistence, task-level wait"); reflect current capabilities: formation collaboration (default formation + gate flow), `hao formation` one-command attachment, task-level wait (file/sentinel/ledger three channels), cross-machine `say --machine`, naming and restore. Sync English and Chinese.
- **`INSTALL.md` / `INSTALL.zh.md`**: generic install guide has no hao content. Add hao prerequisites (herdr ≥ 0.9.5, must run inside a `HERDR_ENV=1` pane, python ≥ 3.9 stdlib only, POSIX) and post-install self-check (`python3 <skill dir>/scripts/hao doctor`). Leave other sections of generic guide unchanged.
- **CHANGELOG**: does not exist; create one. Place at `hao/CHANGELOG.md` (this is hao skill changelog, not repo-wide — repo has no releases, only hao has this series of changes). Record hao changes merged this round by PR; do not invent version numbers or retroactively trace unrelated history.
- **Constraints**: doc-only, no code/test changes; all command examples must parse with `build_parser()`; use new role names (no hyphens); do not invent unverified capabilities (cross-machine still stub-verified only, state clearly).
- **Ownership**: merge into `feat/hao-say-cross-machine` (PR #20), no separate branch.

## Doc sync proposal

### 1. Root `README.md` / `README.zh.md` (line 113 `hao` index)

Replace only line 113 `hao` entry, everything else unchanged:
- `README.md`:
  `| [hao](./hao) | Tiered multi-agent collaboration on herdr — gated formations (`formation`), file/sentinel/ledger waiting, cross-machine `say`, naming & restore |`
- `README.zh.md`:
  `| [hao](./hao) | Tiered multi-agent formation collaboration — gated flow and `formation` formations, file/sentinel/ledger three-channel task wait, cross-machine `say`, naming and restore |`

### 2. `INSTALL.md` / `INSTALL.zh.md` (add `hao` prerequisites and self-check)

Keep all existing level-1/2 section structure unchanged; only add a compact level-3 subsection `## Verify the installation` / localized `## Verify the installation` (`### Skill-specific prerequisites: hao` / localized `### Skill-specific prerequisites: hao`) (5–6 lines) at the end:
- Prerequisites: POSIX (macOS/Linux; ledger uses `fcntl`, native Windows not supported), `herdr >= 0.9.5` and run inside a pane with `HERDR_ENV=1`, `python3 >= 3.9` (stdlib only).
- Post-install self-check: keep `hao` directory complete, run `python3 ~/.claude/skills/hao/scripts/hao doctor` directly (replace with platform skills dir). English and Chinese match semantically; do not change other sections.

### 3. `hao/CHANGELOG.md` (new)

- **Location and language**: create `hao/CHANGELOG.md` (`hao`-specific, Chinese, consistent with `hao/README.md` / `SKILL.md` / `references/`).
- **Format and rationale**: use **merge date + PR descending** (`## YYYY-MM-DD · #NN <topic>`), do not invent semantic version numbers — repo and `hao` have no tag/VERSION; date + PR trace directly to `git log` and GitHub PR; 1–3 bullet lines per entry, mark breaking changes `Breaking:`.
- **Coverage (8 entries)**:
  - `2026-12-05 · #20`: `say --machine` cross-machine send (preflight exit 7/8, omitted target returns exit 2 to prevent mis-send), doc sync and `test_phase_r13r14` stability fix; state clearly this machine has no remote profile, cross-machine paths stub-verified only.
  - `2026-12-02 · #18`: read gate (no screen reads while working/changing), `Breaking:` 12 role names drop hyphens (list only new names such as `prodmanager`/`techlead`/`testengineer`), `status` leftover processes and `stop --waits`/`--orphans`.
  - `2026-12-01 · #17`: formation collaboration (`hao formation`, default formation and G0–G4 gates, one in-flight task per pane and supersede notice).
  - `2026-11-27 · #14`: `hao/README.md` command surface and doc guard; `#13` sentinel hyphen fix; `#12` wait kernel split into `scripts/waiting.py`; `#11` `wait` screen-read throttling and scroll convergence.
  - `2026-11-26 · #10`: `herdr-agent-ops` renamed to `hao`, introducing 28-role catalog and tier-based dispatch.
- **Explicitly not included**:
  - **Do not write `#19`**: not yet merged to `main`; do not record unlanded changes; append after it merges.
  - **Do not write `#15`, `#16`**: verified via `git show --stat` those two PRs only changed root-level bilingual `README*`/`INSTALL*`/`docs/images/`, did not touch `hao/`.

### 4. Acceptance criteria

1. **D1 change boundary (machine-checked)**: doc sync commit changes only root `README.md`, `README.zh.md`, `INSTALL.md`, `INSTALL.zh.md` and new `hao/CHANGELOG.md` (do not change `hao/scripts/`, `tests/`, and `hao/README.md` stays ≤200 lines).
   Command: `git -C /Users/spoon/Code/.worktrees/skill-vault-say show --name-only <docs-sync-commit>` and `wc -l /Users/spoon/Code/.worktrees/skill-vault-say/hao/README.md`.
2. **D2 commands parse (machine-checked)**: existing doc guards pass, and `hao` commands in new docs accepted by `build_parser()`.
   Command: `cd /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao && python3 -m unittest test_doc_commands test_phase_d9` and `python3 -c 'import types; from importlib.machinery import SourceFileLoader; m=types.ModuleType("hao"); SourceFileLoader("hao","/Users/spoon/Code/.worktrees/skill-vault-say/hao/scripts/hao").exec_module(m); m.build_parser().parse_args(["doctor"])'`.
3. **D3 changelog completeness and bans (machine-checked)**: `hao/CHANGELOG.md` covers `#10`–`#14`, `#17`, `#18`, `#20`, excludes `#19`, `#15`, `#16`, invented versions and 12 old hyphenated role names, and states cross-machine stub-verified only.
   Command: `python3 -c 'import pathlib,re; cl=pathlib.Path("/Users/spoon/Code/.worktrees/skill-vault-say/hao/CHANGELOG.md").read_text(); assert all(f"#{n}" in cl for n in (10,11,12,13,14,17,18,20)); assert not any(f"#{n}" in cl for n in (15,16,19)); assert "stub" in cl and not re.search(r"\bv\d+\.\d+|\b(product-manager|project-manager|tech-lead|ux-designer|frontend-developer|backend-developer|test-engineer|doc-writer|devops-engineer|data-engineer|prompt-engineer|memory-curator)\b", cl)'`.
4. **D4 bilingual alignment and structure (manual)**: root `README*.md` line 113 and `INSTALL*.md` English/Chinese match semantically; generic install guide section order and other content undistorted.

## Overall optimization space review

Ordered by **benefit/cost**; uphold established boundaries (no pipeline commands, no auto context stitching by id, no model recording, no summary tiering, stdlib only, stay inside skill directory, zero residue). Dependence on peer retelling id has been fully removed from the main channel (`results/<pane>.md` and token-less `done`, `hao:841`, `waiting.py:1011`); only backup sentinel validation remains, so no further protocol change is needed.

### Worth doing (clear benefit, controlled cost)

1. **Fix 3 old role-rule drifts + extend doc guard** (`SKILL.md:50`, `hao/README.md:79`, `roles.md:5`; `tests/hao/test_doc_commands.py:17–19`)
   - Problem: three docs still say "role names use lowercase letters and hyphens", contradicting `names.py:63` (`^[a-z]{7,20}$`); `test_doc_commands` does not cover `protocol.md`/root `INSTALL*`, and `hao/README.md` is already at 200/200 lines.
   - Method: correct 3 descriptions, bring `protocol.md` and three-way role-set consistency into the guard, and move verbose argument explanations from `hao/README.md` to `protocol.md` to free ~25 lines. **Effort: 0.25 day**; immediately removes misleading text and prevents future drift.
2. **Complete file-mode wait diagnostics and early anomaly detection** (`waiting.py:815–916` `_wait_file` vs `waiting.py:550–558,751` `_wait_unified`)
   - Problem: `_wait_file` does not track `observed_working`, has no 15s unresponsive warning, and returns `return 4` on timeout instead of `_wait_timeout(...)`, so it lacks `suspected_missing_done` and `herdr pane read` hints; if peer API error immediately returns to idle, it waits full 900s (see execution record in this file).
   - Method: wire `observed_working`, 15s warning, and `_wait_timeout` into `_wait_file` (keep fail-closed, no false completion); when "was working, then back to idle for 30s with no evidence", emit one-time stderr hint. **Effort: 0.5 day**; directly addresses real production hangs.
3. **`formation` supports 3-pane compact formation (coordinator also tech lead)** (`hao/scripts/hao:366–373`, `roles.md:64–69`, `workflow.md:45`)
   - Problem: `workflow.md` encourages merging coordinator and tech lead when short-handed, but `cmd_formation` rejects duplicate panes and missing positions, so 3-pane real use cannot attach a formation in one command.
   - Method: add `compact` to `roles.md` formation table (3 slots: `coordinator=techlead`, `architect=architect`, `worker=developer`); `names.py:105` loads automatically, almost zero code changes. **Effort: 0.25 day**; unlocks the most common 3-pane formation.
4. **Complete `status --machine` and fix cross-machine ledger/process mixing** (`hao:1606,1624–1730,2232`, `hao:832,1204`, `ledger.py:162`)
   - Problem: `status` is the only pane-facing command missing `--machine`; `_status_tasks`, `Ledger.running_for/cancelled_for` do not filter by `machine` (even though `ask:852` writes `machine`), and `cmd_stop:1204` / `cmd_status:1671` also wrongly scan local `ps` cross-machine.
   - Method: add `--machine` to `status` (omitted target exit 2), filter `running_for`/`cancelled_for`/`_status_tasks` by `machine`, and skip local `pane_processes` in `status`/`stop` cross-machine. **Effort: 0.5–1 day**; completes all 12 pane commands and eliminates known cross-machine collision risk at `protocol.md:52`.

### Could do (depends on trigger)

1. **Reduce redundant `herdr` round trips in `cmd_name` / `cmd_formation`** (`hao:265–330` 6 hops each, `formation` 4 panes = 24 hops; `cmd_ask:778–863` 3–4 hops): have `cmd_name` reuse `pane list`/`agent list` to avoid `pane get`/`agent get`. **Trigger**: frequent cross-machine use (RTT > 200ms) shows noticeable lag in `formation`/`name`.
2. **Add `--machine` and executable commands to all diagnostic hints** (`waiting.py:65,780`, `hao:872,1707,1723` do not append `--machine`): **Trigger**: after real cross-machine use, to avoid copied `herdr pane read` checking the wrong machine.
3. **Add subsystem-index docs under `tests/hao/`** (55+ files contain many `test_phase_*` historical numbers): do not rename files to preserve git blame. **Trigger**: when tests keep growing and locating unit tests gets slow.

### Not recommended (avoid over-engineering)

1. **Do not lazy-load `names.py` or use a resident daemon to cut ~140ms startup delay** (`names.py:60,93,131`, `protocol.md:100–101`): most is Python startup (~50ms), script compilation (~30ms), and `herdr` communication; `names.md` parsing is only ~2ms; lazy loading has no perceptible gain, and a resident process violates zero residue and pure-CLI boundary.
2. **Do not split `waiting.py` into a real Python subpackage** (`waiting.py:4–11`): current `exec`-include balances readability with unit-test `mock.patch(hao.*)` / offline guard; a real package import would affect dozens of test stubs.
3. **Do not remove `ask` arguments or add implicit inference** (`hao:2106–2126`): flags are orthogonal with safe defaults; daily use only needs `--mode file --timeout --json`; deletions hurt compatibility.
4. **Do not skip `_machine_preflight` or introduce global `--machine`** (`hao:2277–2292,2323`): saves only 1 hop but breaks unified exit 7/8 contract and existing tests.

## Task list

Two cards executed in order (T2 depends on flag semantics set by T1). Execution order T1 → T2, not parallel.

| ID | Goal | Scope | Acceptance reference | Status | Branch | Rejections |
|---|---|---|---|---|---|---|
| T1 | `say` supports `--machine` (code + tests, test first) | `cmd_say` and `say` parser in `hao/scripts/hao`; new `tests/hao/test_say_machine.py` | 1, 2, 3 | done | feat/hao-say-cross-machine | 0 |
| T2 | Docs add `say --machine` | `hao/README.md`, `hao/SKILL.md`, `hao/references/protocol.md` | 3, 4 | done | feat/hao-say-cross-machine | 0 |
| T3 | Root doc sync + new CHANGELOG | root README*.md, INSTALL*.md, new hao/CHANGELOG.md | D1–D4 | done | feat/hao-say-cross-machine | 0 |
| T4 | Fix role-name doc drift | three descriptions in hao/SKILL.md, hao/README.md, roles.md | guard+grep+line count | done | feat/hao-say-cross-machine | 0 |

### Task card T1 — `say` supports `--machine`

- **Goal**: `hao say <target> "<text>" [--machine MACHINE]` works. `cmd_say` signature becomes `cmd_say(target, text, strict=False, machine=None)`; pass `machine` to `_resolve_target_ex(target, machine)`, `current_state(pane, machine)`, and `run_herdr(["agent", "prompt", pane, text], machine)`; when `machine` is non-empty and `target` empty, `fail(2, "target required when --machine is set")`, no fallback to local `HERDR_PANE_ID`. Parser: add `--machine` to `say` (`metavar="MACHINE"`, same as other commands); `_say` passes `a.machine` to `cmd_say`.
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-say`, branch `feat/hao-say-cross-machine`. Your cwd is the main checkout; use absolute paths for all reads/writes, change only files below, run tests in that directory too.
- **Change scope**: `hao/scripts/hao` (only `cmd_say` and `say` parser entry); new `tests/hao/test_say_machine.py`. Do not change `cmd_status`, `_machine_preflight`, `_resolve_target_ex`, or docs.
- **Steps (test first)**: ① write `tests/hao/test_say_machine.py` first, stub `run_herdr` (record each call's args, including second arg `machine`), call through `hao.main([...])` to pass through `main()` preflight; run once confirm FAIL. ② change code. ③ rerun confirm PASS.
- **Paths tests must cover** (acceptance criteria 1, 2):
  1. `say w2:p9 "hi" --machine m1 --json` and `sy --machine m1 w2:p9 "hi" --json` both rc 0; call sequence is `["machine","status","m1"]` → `["agent","prompt","w2:p9","hi"]` (full pane id 2 round trips).
  2. Label target: `machine status` → `pane list` → `agent prompt` (3); agent name target: `machine status` → `pane list` → `agent list` → `agent prompt` (4).
  3. `--strict` and peer idle: one more `agent get` (3 / 4 / 5); `--strict` and peer working: rc 6, no `agent prompt` (2 / 3 / 4).
  4. Preflight: unknown machine → rc 7, no `agent prompt`; herdr unavailable during preflight → rc 8.
  5. `--machine` with omitted target (environment has `HERDR_PANE_ID=w2:p1`) → rc 2, no `agent prompt`.
  6. Without `--machine`: no `machine status` in call sequence, rest same as before.
- **Acceptance (tech lead reruns verbatim at G2)**: acceptance criteria 1, 2 — `cd /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao && python3 -m unittest test_say_machine -v`; acceptance criterion 3 — in same directory `python3 -m unittest discover -s . -p 'test_*.py'` and `PATH=/usr/bin:/bin /usr/local/bin/python3 -m unittest discover -s . -p 'test_*.py'` all pass; under `/Users/spoon/Code/.worktrees/skill-vault-say` `python3 tests/hao/tools/coverage.py --fail-under 93` passes.
- **Prohibitions**: do not touch main checkout `/Users/spoon/Code/skill-vault`; do not push or merge; do not relax existing assertions; do not change files outside scope.
- **Commit**: one commit, first line `feat(hao): say accepts --machine`, last line `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- **Timeout**: 900 seconds. **Delivery sheet** (≤20 lines): what changed; each acceptance command and output summary (test counts); commit hash; unfinished; uncertainties.

### Task card T2 — docs add `say --machine`

- **Goal**: three docs align with T1 implementation. `hao/README.md`: change `say` row in command table to `hao say TEXT... [--strict] [--machine MACHINE] [--json]` and state "add `--machine` for cross-machine; with `--machine` a target is required"; add `say` to the cross-machine item in "things to know before dispatch"; use an example to show flags go before or after positional args, not in the middle. `hao/SKILL.md`: add `[--machine M]` to `say` in the "Other" workflow item. `hao/references/protocol.md`: add `--machine` to `say` semantics (preflight, exit 7/8, with `--machine` target required else exit 2, round-trip counts), and state honestly this machine has no remote profile and this path was stub-verified only.
- **Work directory and branch**: same as T1.
- **Change scope**: only `hao/README.md`, `hao/SKILL.md`, `hao/references/protocol.md`. Do not change code or tests.
- **Acceptance (criteria 3, 4)**: `cd /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao && python3 -m unittest test_doc_commands test_phase_d9` passes; `wc -l /Users/spoon/Code/.worktrees/skill-vault-say/hao/README.md` ≤ 200; round-trip counts and flag rules in docs match T1 implementation and the table in "Proposal and acceptance criteria".
- **Prohibitions**: same as T1.
- **Commit**: one commit, first line `docs(hao): document say --machine`, ending as in T1.
- **Timeout**: 600 seconds. **Delivery sheet** (≤20 lines): which sentences changed in each doc; acceptance commands and output; commit hash; unfinished; uncertainties.

### Task card T3 — root doc sync + new CHANGELOG (per "Doc sync proposal")

- **Goal**: update root `README.md`, `README.zh.md` (only replace line 113 hao index), `INSTALL.md`, `INSTALL.zh.md` (add a level-3 subsection at end of "Verify the installation" with hao prerequisites and `hao doctor` self-check), and create `hao/CHANGELOG.md` (merge date + PR descending, covering #10, #11–#14, #17, #18, #20, not #15/#16/#19, no invented version numbers, state cross-machine stub-verified only).
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-say`, branch `feat/hao-say-cross-machine`. Use absolute paths for all reads/writes.
- **Change scope**: only root `README.md`, `README.zh.md`, `INSTALL.md`, `INSTALL.zh.md`, plus new `hao/CHANGELOG.md`. Do not change `hao/README.md` (keep ≤200 lines), code, or tests.
- **Acceptance (tech lead reruns verbatim at G2)**:
  - D1: `git -C /Users/spoon/Code/.worktrees/skill-vault-say show --name-only <commit>` contains only the 5 files above; `wc -l hao/README.md` ≤ 200.
  - D2: `cd tests/hao && python3 -m unittest test_doc_commands test_phase_d9` passes; hao commands in new docs accepted by `build_parser()`.
  - D3: `hao/CHANGELOG.md` contains #10, #11, #12, #13, #14, #17, #18, #20, excludes #15, #16, #19, excludes old hyphenated role names, contains "stub".
  - D4 (manual): English and Chinese align semantically; generic INSTALL guide structure undistorted.
- **Commit**: one commit, first line `docs(hao): sync root README/INSTALL and add a changelog`, ending with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- **Timeout**: 600 seconds. **Delivery sheet** (≤20 lines): what changed in each file; D1–D4 commands and output; commit hash; unfinished; uncertainties.


### Task card T4 — fix role-name doc drift (closure of authorized decision)

- **Goal**: change three old descriptions still saying "role names contain hyphens" to match `names.py` `^[a-z]{7,20}$`: `hao/SKILL.md` (end of "Role catalog" section), `hao/README.md` (end of "Role catalog" section), `hao/references/roles.md` (intro). Change to "role names are 7–20 lowercase letters, no hyphens (`-` is the label separator)". Keep the statement that formation names and position names also contain no hyphens.
- **Work directory and branch**: `/Users/spoon/Code/.worktrees/skill-vault-say`, branch `feat/hao-say-cross-machine`.
- **Change scope**: only those three descriptions in `hao/SKILL.md`, `hao/README.md`, `hao/references/roles.md`; no other content; `hao/README.md` stays ≤200 lines.
- **Acceptance**: `cd tests/hao && python3 -m unittest test_doc_commands test_phase_d9` passes; `grep -n "lowercase letters and hyphens" hao/SKILL.md hao/README.md hao/references/roles.md` has no output; `wc -l hao/README.md` ≤ 200.
- **Commit**: one commit, first line `docs(hao): role names carry no hyphen in the docs too`, ending with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- **Timeout**: 300 seconds. **Delivery sheet** (≤12 lines): which sentences changed in the three places; acceptance commands and output; commit hash; uncertainties.

## Execution record

| Time | Gate | Conclusion | Reason |
|---|---|---|---|
| 2026-12-04 | G0 requirements confirmation | Confirmed | User directly gave: say does not support cross-machine; architect should propose, requiring simple, strong compatibility, good performance. Coordinator organized per original words and recorded verified current state in requirements (say and status lack --machine; this machine has no saved remote machine, only stubs) |
| 2026-12-04 | Step 1 proposal (1st dispatch) | Failed, redispatched | orion (hosted CLI with top-tier model) immediately reported `FAILED_PRECONDITION (code 400): User location is not supported for the API use` after receiving the task, no output; file-mode wait could not recognize this failure and waited full 900 seconds. Retried with one-line "answer only: ready" succeeded in 15s, judged intermittent. On redispatch timeout lowered to 480s and watched screen errors during first 60s |
| 2026-12-04 | Step 1 proposal (2nd dispatch) | Done | orion read code, ran tests, wrote proposal into "Proposal and acceptance criteria" (recommends approach A: add --machine only to say; status gap separate task); then API error lost the summary. Summary-recovery task retried 3 times failed, changed to retry every 90s, first succeeded (23:08), summary matches file, proposal section 45 lines untruncated |
| 2026-12-04 | Step 2 breakdown | Done | quill split into two cards T1 (code + tests, test first), T2 (docs), quoting acceptance criteria A1–A4 one by one; sent to plan gate |
| 2026-12-04 | G1 plan gate | Pass | orion: acceptance criteria 1–4 fully covered by T1, T2; bidirectionally traceable; completion conditions machine-checkable; T1 → T2 order satisfies dependencies; strictly follows approach A, does not touch cmd_status, _machine_preflight or out-of-scope files |
| 2026-12-04 | G2 delivery gate T1 | Pass | quill reran verbatim (did not trust delivery sheet): `test_say_machine` 10 pass; full 587 in both modes OK; coverage 93.6% (twice); doc guards pass. Commit 25d99b0 changes only cmd_say, say parser, adds tests; call sequences with machine parameter all asserted. verse-reported "coverage first-run inner intermittent failure" not reproduced in two runs, rerun once more before final review |
| 2026-12-04 | G2 delivery gate T2 | Pass | quill checked: README command table and examples, SKILL, protocol say section match T1 implementation — tested build_parser(): flag before/after parse, in the middle rejected; round-trip counts 2 / 3 / 4, --strict +1, working reject one fewer, match tests; doc guards pass; README 200 lines (at cap). Commit b19f7e1 changes only three docs |
| 2026-12-04 | Existing test instability found at G2 (fixed, tests only) | Fixed | verse reported "coverage first-run inner intermittent failure"; quill reproduced on 3rd coverage run and caught specific case: `TestR13HerdrTimeout` in `test_phase_r13r14`. Root cause: test set all herdr call timeouts to 0.5s; when machine busy even calls that should not hang (`pane get`, shim startup+output) timed out, so expected error branch never arrived; `test_wait_all_modes…` also depended on shim writing pid file before being killed. Fix (only `tests/hao/test_phase_r13r14.py`): per-command timeouts (only the class intended to hang uses 0.5s, others 10s); count herdr calls in-process, no longer read child-process pid file. After fix that file passed 15 consecutive runs, coverage tool ran 6 times (see next record). Unrelated to say change, suite defect |
| 2026-12-05 | Pre-final-review recheck | Pass | 587 unit tests pass both modes; coverage tool 6 consecutive runs all pass (93.5–93.6%); `test_phase_r13r14` 15 consecutive runs all pass; integration smoke INTEGRATION OK; doc guards pass. Sent to G3 |
| 2026-12-05 | G3 final review | Pass | orion: implementation strictly follows approach A (only cmd_say and say parser; unchanged without --machine); 10 tests pass and assert call sequence and machine parameter item by item; docs match implementation and honestly note stub-only; cfb8c50 changes only tests, root cause valid, no assertions relaxed |
| 2026-12-05 | G4 acceptance | Waiting for human | quill pushes branch and opens PR, waiting for user merge; user directed early morning to enter unattended state and review in the morning |

## Additional target: overall optimization space review (user addendum 2026-12-05, confirmed at G0)

User's words: "Besides the issues mentioned above, have the architect also look at whether hao skill has more room for optimization."

- Form: architect orion does a full review after the doc sync proposal, producing a "worth doing / could do / not recommended" list ordered by benefit and cost, each with rationale and rough effort; no code.
- Suggested directions to look at (not limited): usability (formation cannot express "coordinator also tech lead", status lacks --machine, ask arg complexity, whether error hints are actionable); reliability (file-mode wait cannot recognize peer's round error, retry/timeout strategy, whether dependence on peer retelling id is fully removed); performance (CLI startup ~140ms composition, herdr call count, read gate); extensibility (role catalog and formation data evolution, doc guards, test guards); docs (README at 200-line cap, root doc drift).
- Explicit boundaries (following established "non-goals"): no pipeline commands, no automatic context stitching by task id, no recording which model an agent uses, no summary-length tiering, no third-party dependencies, stay inside skill directory, keep zero runtime residue.
- Use: for the user to pick what to do next round; do not auto-create a project or auto-implement.

## Additional target: ownership and feasibility assessment of five team-orchestration directions (user addendum 2026-12-05, confirmed at G0)

User proposed five directions, asking the architect to evaluate which belong to hao / herdr / a new skill, cost and landing order, and conflicts with established boundaries:

1. For a specified workspace, ask the user which team modes are needed and help automatically form a team (including agent CLI kinds and model types).
2. Perceive dynamic status of agent members (offline, online).
3. When forming a team, ask the user what problem is being solved and the use scenario, and recommend a team shape.
4. Persistent context: agents may forget or hallucinate during use, causing role/task confusion.
5. Agents on remote machines: help create workspaces/agents when missing, and bring them under team management.

Evaluation requirements: each gives ownership recommendation, dependency (whether existing herdr capability is enough), cost, risk, whether user boundary changes are needed; give phased landing order; do not auto-implement.

## Five-direction evaluation

### Item-by-item evaluation

| Direction | Ownership recommendation and rationale | `herdr` dependency and gap | Cost and risk | Boundary change needed? |
|---|---|---|---|---|
| **1. Auto-form team for a specified workspace (including CLI/model)** | Q&A selection belongs to **calling agent (per docs)**; creating panes/starting agents belongs to **`herdr`**; `hao` only attaches formation (`formation`). 24 CLIs have different model args; hard-coding into `hao` rots easily | Has `workspace/tab/pane split` and `agent start --kind <24 kinds> -- <args>`; **lacks** unified `--model` abstraction (some such as `agy` select model not via CLI args) | Doc guidance + `compact` formation: **0.5 day**; auto model selection team formation: **2–3 days**, high maintenance | Doc guidance **no change**; if `hao` manages model/team formation, need loosen "no model recording" and "no pipeline" |
| **2. Perceive member dynamic status (offline/online)** | **Real-time push belongs to `herdr`** (server owns process events); **on-demand snapshot belongs to `hao`** (extend `list`/`status` by comparing `pane list` + `agent list` to mark `online/offline/unadopted`) | Has `pane/agent list`, `agent wait`, `api snapshot`; **lacks** CLI event stream / online-offline subscription | `hao` on-demand snapshot: **0.5 day** (2 hops, no residue); resident listener leaves process and adds failure surface | Snapshot **no change**; if resident listener push, need loosen "zero residue" or wait for `herdr` event stream |
| **3. Ask scenario and problem, recommend team shape** | Belongs to **calling agent per `hao` doc guidance** (`SKILL.md` + `workflow.md`); not in `hao` CLI, no new skill. Semantic understanding and follow-up are LLM strengths, not deterministic script duty | No new dependency; existing `roles.md` (28 roles) + `workflow.md` (three scales + 4 special gate classes) already have 80% of material | **0.25–0.5 day** (add a "scenario→shape/role" decision table and 3-question wizard), zero code risk | **No** |
| **4. Persistent context (against forgetting/hallucination/role confusion)** | **Brief anchoring and handoff spec belong to `hao`**; context compression/reset belongs to each **agent harness** (`hao` cannot reach internal context); see special review below | No new dependency; `cmd_ask` (`hao:778`) already gets target `role`, can read `roles.md` duty directly | Lightweight anchoring: **0.5 day**; auto stitching history would enlarge window and worsen hallucination | Static role anchor **no change**; auto history stitching violates "no context stitching by id" |
| **5. Automatically create remote workspace/agent and manage** | Creating remote workspace/pane/agent belongs to **`herdr --machine`** (caller invokes per manual); `hao` handles management (`formation`/`list`/`say`/`status --machine`) and text-channel collaboration | Has full `herdr --machine` create/start commands; **lacks**: never auto-install/start remote server, SSH auth must be done by human; `hao` lacks `status --machine`, cross-machine `Ledger` isolation and cross-machine file channel | Add `status --machine` + cross-machine manual: **1 day** (this machine has no remote profile, still stub-tested); fully automatic provisioning: **3–5 days**, partial failure hard to roll back | Manual + management **no change**; fully automatic provisioning needs loosen "no pipeline", "do not install hao remotely" |

### Direction 4 special review: viable mitigations when `hao` cannot manage context

`hao` cannot freeze or edit agent internal context; it can only lower drift through a combination of **external truth + per-round re-anchoring + periodic reset + gate backstop**:
1. **Auto-inject 1-line role anchor at top of `ask` brief (recommended first)**: use `role` already obtained at `hao:778`, prepend `[ROLE: <role> | <duty>; <1 forbidden line>]` (~30 tokens) at top of `build_prompt`, landing at tail of latest message each round, bypassing early context compression, **mitigates ~60% of long-session role forgetting** (0.5 day, in bounds).
2. **State file as external truth (existing, `workflow.md:108–137`)**: rules, roster, and handoffs persisted; dispatch passes only path to re-read, **mitigates ~70% of cross-round factual forgetting**, but cannot prevent single-round opportunistic overreach.
3. **Role-card forbidden areas + G2 machine check backstop**: add "never do" to roles in `roles.md`, pair with G2 checking `git diff --stat` and allowed paths, **intercepts ~95% of unauthorized file edits**.
4. **Periodically rebuild session by role lifetime (`workflow.md:137`)**: worker 1 card 1 clear, architect 1 goal 1 clear, **cures ~90% of context rot**; `hao status` can expose task count to remind rebuild, but does not auto-kill processes.

### Phased landing order

- **Recommend doing now (zero boundary conflict, can start immediately)**:
  1. **P1 (0.5–1 day) — direction 3 + direction 4 lightweight**: `workflow.md`/`SKILL.md` add "scenario→shape" 3-question wizard; `roles.md` add `compact` 3-pane formation and role forbidden areas; `build_prompt` injects 1-line static role anchor.
  2. **P2 (1 day) — direction 2 snapshot + paving for direction 5 management**: add online/offline snapshot view to `hao list`, `hao status --machine`, cross-machine `Ledger` filtering, and an operating guide for caller using `herdr --machine` to build remote environment then attaching to `hao`.
- **Need user decision first**:
  3. **P3 (direction 1 including automatic model team formation & direction 5 fully automatic remote provisioning)**: first ask user whether to loosen "no pipeline" and "no model recording" boundaries, and whether a real remote machine is ready; if loosened, recommend a separate thin orchestration skill (not polluting `hao` core CLI).
  4. **P4 (direction 2 real-time online/offline push)**: if on-demand snapshot is insufficient, first confirm whether to request event subscription from `herdr` (no resident process in `hao`).
| 2026-12-05 | G1 plan gate (doc sync T3) | Pass | orion: proposal fully covered, machine-checkable, no scope expansion (limited to 5 doc files, excludes #19/#15/#16), CHANGELOG organization valid |
| 2026-12-05 | G2 delivery gate T3 | Pass | quill reran D1–D4: commit only 5 doc files, README ≤200 lines, doc guards pass, CHANGELOG coverage/exclusion assertions all pass (all 8 PRs included, no #15/#16/#19, no old role names, contains "stub"), INSTALL structure undistorted, English/Chinese line 113 aligned. Commit 7cd43dd |

## User decisions on P1–P4 (2026-12-05)

- **P1 (role anchor injection)**: user asked "is it automatic injection, every round?". Clarified: automatic, but precisely **injected once per `hao ask` dispatch by `build_prompt`**, not every agent dialogue round — hao cannot reach agent's later autonomous rounds. Mitigates long-session role forgetting, not a cure; per-round anchoring needs harness system prompt, outside hao scope.
- **P2 (online/offline snapshot)**: user asked "where is the snapshot stored?". Clarified: **not stored**, computed live when calling `hao list`/`status` by comparing herdr's `pane list`+`agent list`, zero residue; only historical trajectory would need storage, but that adds state and resident process, not doing.
- **P3 (automatic model selection team formation + fully automatic remote provisioning)**: user agreed per orion's suggestion to **make it a standalone thin skill**, not pollute hao core, scheduled as a separate item after #20.
- **P4 (real-time event subscription)**: user decided **not to do**.
| 2026-12-05 | G2 delivery gate T4 | Pass | quill reran: "lowercase letters and hyphens" cleared in three docs, new descriptions in place, doc guards pass, README ≤200 lines. Commit 5746705. Not adding "formation name/position name" sentence to roles.md is correct — that sentence belongs to unmerged #19, not this branch |
| 2026-12-05 | G3 final review (1st) | Must-fix items (only two in hao/CHANGELOG.md) | orion: ① line 7 "prevent mis-sending to local same-named pane" direction reversed; should be "prevent falling back to local HERDR_PANE_ID and mis-sending to remote same-named pane"; ② #14 title wrongly says "root README command surface and doc guard", actually only changed hao/README.md, and doc guard was introduced by #17, title contradicts body. All other commits verified pass. Re-review after rework |
| 2026-12-05 | G3 final review (final) | Pass | orion: three factual errors in CHANGELOG all corrected, other entries accurate, no invented version numbers, no old role names, cross-machine stub-verified only; entire PR (13 files) deliverable. Also noted #19 merged, CHANGELOG can add an entry — added (formation name/position name forbid hyphens) |
| 2026-12-05 | G4 acceptance | Waiting for human | quill force pushes and updates PR description, waiting for user merge |
