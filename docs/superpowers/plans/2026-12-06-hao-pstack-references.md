# hao adopts four engineering references and the B1 outward-action policy (2026-12-06)

> Branch `feat/rule-diet-and-hao-references`, cut from `origin/main`; shares one PR with the `rule-diet` skill and the `CLAUDE.md` proposal; never push to main.
> Basis: the architect implementation card (working notes are not distributed with the repository) and the pstack adoption decision; upstream is read-only, and its scripts and instructions are not executed.
> Process: architect writes the implementation card → developer implements → reviewer initial review → architect final review.

## Delivery scope

- Added: `hao/references/evidence-review.md`, `decision-log.md`, `handoff-brief.md`, `architect-principles.md`.
- Added: `tests/hao/test_pstack_references.py` and this implementation record.
- Changed: `hao/SKILL.md` (index pointer), `hao/references/workflow.md` (G3/G4, handoff and state files, parallel and isolation B1 policy), `hao/references/roles.md` (architect pointer), `hao/README.md` (directory tree), `hao/CHANGELOG.md`, and root `CHANGELOG.md`.
- Unchanged: `hao/scripts/*`, `~/.claude/`, upstream-synced skills, and the hao row in the root README.

## Key decisions

- All four references load on demand and do not enter the always-on entry point; `SKILL.md` only appends pointers to its index line.
- G3 uses a 5-level proof ladder and "the single fact that security depends on"; G4 uses the decision-brief and recovery-capsule formats.
- Autonomous mode uses an append-only TSV decision ledger; the architect role adds six design principles.
- The B1 policy is replaced word for word per the implementation card: human-in-the-loop sends actions to a human for review; autonomous mode executes reversible outward actions directly; irreversible actions pause without explicit authorization; never push to main and a human merges PRs remain unchanged.
- The 28-row role table and forbidden-area column in `roles.md` are unchanged; only one pointer row is added after the decision table.

## Tests and acceptance

```bash
cd tests/hao && python3 -m unittest discover -s . -p 'test_*.py'
cd tests/hao && PATH=/usr/bin:/bin "$(which python3)" -m unittest discover -s . -p 'test_*.py'
cd tests/tdd_playbook && python3 -m unittest discover -s . -p 'test_*.py'
```

- Added `test_pstack_references.py`: file presence and line limits, pstack/MIT/upstream skill terms, no external paths, entry-point and doc pointers, and the core B1 clauses in workflow.
- Run the baseline first, then make changes; all three suites (including offline mode) pass afterward.
- `tests/rule_diet` in the same PR is run as well.

## Execution record

| Time | Action | Result |
|---|---|---|
| 2026-12-06 | Created the worktree and ran the hao baseline | Baseline all green |
| 2026-12-06 | Wrote the four references and guard tests | Line counts within card limits |
| 2026-12-06 | Wired in the entry point, workflow, roles, and directory tree | Pointers complete; role table untouched |
| 2026-12-06 | Ran the three acceptance suites | `tests/hao` passed 634 tests online and 634 offline |
| 2026-12-06 | Two revision rounds: falsification and controlled language | 12 fixes such as two classes of defect threshold, durable-pointer-only evidence, and scope limits on design principles; self-check and re-review after rewriting |
