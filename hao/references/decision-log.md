# Decision ledger (autonomous mode / long tasks)

Use an append-only ledger to keep a reviewable decision trail for autonomous-mode work or long tasks that span multiple phases. Small human-in-the-loop tasks do not need extra bookkeeping.

## Format

- One TSV file, one decision per row; keep each cell on a single line.
- Six fixed columns: `ts / phase / decision / why / evidence / result`.
- Use ISO8601 for `ts`. `evidence` must contain only durable pointers: commit SHA, PR number, file in the worktree. hao task result files are deleted when consumed and cannot serve as evidence. To cite a result file, copy its content into the state file or save it elsewhere first. If that is impossible, mark it "consumed" and write how to reconstruct it.
- If a cell from generated content or user input starts with `=`, `+`, `-`, or `@`, prefix it with a single quote to prevent formula injection.

## What to record

- Key forks: the option chosen, the option rejected, and why.
- Unit acceptance: a unit completed, what verification ran, and its result.
- Rollbacks and redirections: the trigger and the state after the redirection.
- Blocks, gate fixes, and items that need a human decision.
- Skip trivial actions and self-evident steps; record one row per iteration of a loop task.

## Storage and appending

- Default to a local file in the working directory, for example `decisions.tsv`, not committed with code. Commit it on the feature branch only when a reviewer needs the trail to build trust.
- By default, add the ledger filename to `.git/info/exclude` so `git add -A` does not commit it by accident. If it really should be committed with the feature branch, add it explicitly.
- The ledger is append-only. For a wrong decision, append a superseding row; never edit or delete history.
- When a new session takes over, first write a `phase=start` row. In evidence, name a durable identifier (for example a hao task short id, or branch name plus timestamp) and the time range of the work it continues; do not guess a session id.

## Two verification steps before handoff

1. **Check against real run records**: verify each row's evidence actually exists. Add missing key forks. Append superseding rows for false claims. Do not edit old rows.
2. **Independent review**: have a reviewer from another vendor or an independent review role spot-check weak evidence and skipped verification. Without an independent review role, write "no independent review" in the Attention section. End the report with an `Attention` section naming the review role/result. If there are no issues, write `No risk flags`.

Sources: backnotprop/pstack (MIT) - show-me-your-work
