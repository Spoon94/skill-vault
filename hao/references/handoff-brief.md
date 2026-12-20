# Handoff report and recovery brief (G4)

The coordinator reads this page when reporting to the human or taking over a long task. The target reader must be able to decide or continue from the reply alone.

## Decision brief

- In the first sentence, state whether anything needs a human decision. If not, say so.
- Summarize progress in plain language as changes the user cares about; do not pile on hashes, logs, and internal steps.
- List every item that needs a human decision. Each item includes its options, benefits/costs, evidence, risks, and recommendation.
- The decision list does not count toward the 15-line limit for reports in the `workflow.md` handoff table. That limit covers only the progress summary. List all decision items; do not cut them to fit the line count.
- Never mark an unapproved item as done. Mark waiting items separately.
- The reader must be able to decide from the reply alone, without opening files or logs.

## Recovery brief

When taking over or resuming a long task, first check the local record against the live authoritative state of `git` / `gh`. Then output four sections:

1. **Summary**: at most 5 lines on what the work is and where it stands overall.
2. **Threads**: one per line, each with one and only one status tag: `[merged #N]`, `[open PR #N]`, `[in flight <branch>]`, `[verified, uncommitted]`, `[reverted #N]`, `[planned]`.
3. **Recurring problems**: at most 5 items, each with the symptom and where it failed last time.
4. **Next step**: exactly one concrete action; do not list alternatives.

`git` / `gh` decide only threads that already have a branch or PR. `[planned]` threads follow the local record. Override with live state only when live state directly contradicts the specific state claimed by the local record, and explain the conflict in the summary.

Sources: backnotprop/pstack (MIT) - ketchup, recall
