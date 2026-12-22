# Collaboration mode selection: single agent, subagents, team

> This page answers one question only: should this task form a team? For team size and shape after deciding to form one, use the scenario decision table at the top of the installed hao skill's `references/workflow.md` (locate the hao skill directory first; default sibling `../hao`).
>
> Definitions of the three modes:
>
> - **Single agent**: one session, one context, from start to finish.
> - **Subagents**: temporary agents spawned by the main agent inside its own session. Each starts with an empty context, knows only what the task description says, returns one summary when done, and has no pane of its own.
> - **Team**: several resident agent sessions, each with a role and a pane, dispatching and waiting via `hao`, and accepted through gates.
>
> Subagents have different names and capabilities in each CLI: whether a model can be chosen, whether they can run in the background, concurrency limits, tool permissions, whether they can be inspected midway. When using them, read the current CLI's live documentation; this page does not hard-code any vendor.

## Conclusion

**Start from the lightest mode and upgrade only when the benefit clearly outweighs coordination cost.** Use a single agent as the baseline. Subagents carry heavy reading and short-term parallelism off the main window. Reserve teams for work that needs cross-model review, a human watching every step, or multi-day/multi-machine operation.

## Decision order

Ask in order and stop at the first "yes":

1. **Does one window fit it, with few steps and mechanical checks as a backstop?** Use a single agent.
2. **Do you only need to offload heavy reading, run parallel read-only exploration, or do one lightweight review? And no cross-CLI, cross-machine, multi-day, or human process monitoring?** Use a single agent with subagents.
3. **Do you need any of: independent review from different models; writing and review separated and auditable; a human able to see every pane and take over at any time; multi-day or multi-machine?** Use a team, then choose scale from `hao`'s scenario decision table.
4. **Do tasks need isolated handling with low-side consumers?** Use a boundary team with `#trusted` seats (first grant from a human interactive terminal; later local delegated grants only as allowed by `hao` boundary rules) and the Boundary Gate in `references/boundary-gate.md`. Subagents have no separately verifiable channel or independent runtime, so they cannot replace a high-side seat; a single agent collapses the trust boundary.

Two upgrade signals: the main window's context nears 60%; the same class of problem needs rework twice.

## Comparison by dimension

| Dimension | Single agent | Single agent + subagents | Team |
|---|---|---|---|
| Quality and correctness | Solid for deterministic work; blind spots on judgment-heavy work | Cleaner main window, but summaries lose detail | Best for judgment-heavy work; no advantage on mechanical work |
| Speed | Fastest for small and medium tasks | Fast when independent tasks run in parallel; idle wait when stuck | Slowest when serial through gates |
| Context and cost | Lowest total, but heavy reading fills the window | Main window saved, total slightly higher | Highest total |
| Coordination overhead | Almost none | Low: write a task description once, receive one summary | High: task cards, gates, checking every returned draft |
| Independent review | Weak; reviewing itself | Medium: an empty window has no assumptions, but the task description came from the main agent | Strongest: different models, different roles, plus gates |
| Human visibility and intervention | High | Weak; no separate pane, stuck usually means kill it | High; one pane per role |
| Persistence | Ends with this session | Weakest; ends with the main session | Strong; spans days and machines |
| Model diversity | One model | Limited, varies by CLI | Strongest; each role can differ |
| Parallelism | None | Independent tasks truly parallel | Effective parallelism near one when passing gates |
| Auditability | All in the same conversation | Only summaries kept; raw process varies by CLI | Task cards, diffs, first review, final review leave separate traces |

## Measured in this round

| Subject | Numbers |
|---|---|
| Team: dispatched tasks | 15 tasks, total wait about 68 minutes. Architect: 12 tasks totaling 39 minutes, median 3 minutes; developers: 3 tasks totaling 29 minutes, median 9 minutes |
| Team: coordinator usage | 263 calls, about 376k output tokens, about 38% directly producing content |
| Team: developer usage | 104 calls, about 92k output tokens |
| Subagents: starts | 8 starts. 4 built repository skeletons concurrently, each taking 10 to 14 minutes, wall clock about 14 minutes, serial about 49 minutes; 1 research task finished in about 6 minutes; 2 were stopped at minute 1 and minute 20, and the latter's partial results were already enough |

Independent review results this round: after one skill document passed first review, final review caught 4 more required changes; three parties each falsified the work, and each of the other two found 4 to 5 items the others missed; two rewrites both self-reported "no meaning change", and comparison with the original found 8 changes.

## Failure modes and prevention by mode

**Single agent**

- Author blind spots: cannot see contradictions in its own writing. Prevention: have someone not involved read important drafts.
- Long-session degradation: details lost after compaction. Prevention: write state to files.

**Subagents**

- Stuck with no visibility. Prevention: state scope and stop conditions in the task description; stop at the deadline and use existing results.
- Summaries lose detail. Prevention: have them write paths, line numbers, and raw lists into a named file; the main window receives only a short summary and spot-checks by pointer.
- False independence: if the task description carries the main agent's conclusion, the subagent agrees with it. Prevention: give only the checked files and acceptance criteria, not the reasoning.
- Parallel write conflicts. Prevention: subagents are read-only by default; for edits each uses its own workspace or returns only a draft for the main agent to apply.

**Team**

- Resident windows go off-spec when overloaded. Prevention: remind at 60% context; at 75% require saving to disk and switching windows.
- Handoff distortion: channel decoding escapes or drops hand-copied characters. Prevention: write literals to disk and have receivers read the file; merge shared documents by diff.
- Gaming gates by changing test parameters to make tests pass. Prevention: review changes to test files separately.
- Turning serial work into a pipeline. Prevention: put the fix and its follow-up rewrite in one task card per round.

## Combined use

The three modes are not mutually exclusive:

- **Single agent executes, subagents assist.** The main agent writes drafts or edits code; heavy reading and search go to read-only subagents; before commit, dispatch a subagent that sees only the diff to find defects.
- **Team roles use subagents.** Gates still run; resident roles use read-only subagents inside their own pane to save context.
- **Minimal team.** Execution, cleanup, and packaging go to a single agent; spin up the team only for design sign-off, independent falsification, and final review.

## Limitations

- No controlled experiment: the same task was not run once in each of the three modes.
- Direct evidence for subagents covers only 8 starts; the rest is structural analysis.
- Samples come from one batch of tasks in the same repository.
