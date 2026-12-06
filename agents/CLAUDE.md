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
