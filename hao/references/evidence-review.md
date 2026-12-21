# Evidence review (G3)

The architect reads this page during the G3 final review. First find the one fact the safety conclusion depends on, then prove it with the ladder below. If it cannot be proven, mark it `unproven`; do not substitute text that sounds true for evidence.

## 5-level proof ladder

1. **Verbal claim**: only "I think it will not break", with no evidence; this level is invalid.
2. **Point to a real location**: give a checkable `file:line` or the dependency source location.
3. **Argue unreachability**: walk the failure path step by step and explain why the bad case cannot be reached.
4. **Run real code**: write a minimal script or test that calls the real code; failures must report errors explicitly. Include the command and output.
5. **Reproduce in a running system**: reproduce the target behavior in a real running program.

For each key fact, state which level it stops at. If it can run, it must run. If it cannot run, state why.

## Find the one fact

- A change is usually safe because of one fact, for example "this call only cleans up dead cache entries and does nothing else". Find it first. Then check the remaining risks.
- Prove it with a minimal script or test that calls the real code. Do not replace running code with long analysis.
- If it cannot be proven, write `unproven`; do not downgrade it to "looks fine".

## Spot blind spots grep cannot see

- Serialization boundaries: JSON fields, database columns, wire formats, another language reading the same bytes.
- Multi-hop downstream calls and dependency source, including pinned versions and local patches.
- Lifecycle and ordering: microtasks, unmount/destruction, initialization order.
- Switches and environment variables, feature flags, config defaults.
- When no caller is found, record "no caller found" as evidence too.

## Defect threshold

- **Code defects and adversarial review**: keep only defects reproduced with a real command that violate intent. For each defect, give the command, actual output, and expected output.
- **Consistency across plan, design, and tasks**: for interface and contract findings, "two `file:line` locations plus a reasoning chain" may count as evidence. If a probe or prototype can verify it on the current code, verify before reporting.
- Drop only style, naming, and structure issues unrelated to intent, plus guesses that were never run.
- Merge findings with the same root cause; keep one row per root cause.
- No confirmed defects is a valid result: write "no confirmed defects"; do not invent issues to fill the report.

## Output

- **Intent**: restate in one or two sentences what this change must achieve.
- **Safety facts**: fact, proof level, command and output; if unprovable, write `unproven`.
- **Risks**: for each, state the failure mode, location, likelihood, cost, and review method.
- **Ruled out**: items checked and confirmed fine, with evidence.
- **Suggestion**: the cheapest single test or reproduction that would catch a real defect before merge.

Sources: backnotprop/pstack (MIT) - blast-radius, interrogate
