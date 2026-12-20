# tdd-playbook multi-language validation report (2026-12-05 to 2026-12-06)

> Real-world validation of the `tdd-playbook` skill: 14 different projects, 13 languages plus the Bun runtime; designed by the architect and the tech lead, executed by the developer, replayed and mutation-checked by the tech lead, judged by the architect. Design doc: `2026-12-05-tdd-playbook-validation-design.md`; execution record: `docs/superpowers/plans/2026-12-05-tdd-skill.md`.

## Conclusion

- **All 14 rounds completed**: 19 runs including reruns, 18 passing (13 initial runs plus 5 reruns, all 14 projects passing), 1 failing (R7 first run, passed on rerun). The 5 reruns were: R1, R2, R3 after the first batch of doc improvements, the R7 retry, and R1 after the final batch of doc changes.
- **Languages covered**: Python, JavaScript, TypeScript, Go, Ruby, Perl, C, C++, Zig, Java, Rust, Lua, Tcl, plus the Bun runtime. Go, Java, and Rust all passed.
- **Replay**: every red in passing rounds was an assertion failure; none used compile errors, syntax errors, or crashes as a fake red. Green, characterization baseline, and refactor commits all passed, with no skipped tests.
- **Mutation**: the tech lead applied 112 targeted mutations to the final code and killed 106. Of the 6 survivors, 2 are equivalent mutations (changes that do not alter observable behavior) and 4 are small coverage gaps, see "Failures and findings".
- **Validation directly improved the skill**: three rounds of feedback put 30 items into the docs (9 for T6, 12 for T7 and T7b, 9 for T8); each came from a real project situation and was verified by the architect.

## Method

1. **Project skeleton**: each exercise project is an independent git repo containing only existing test conventions, one passing example test, placeholder public interface declarations, and a requirements card. Zero installation; uses only toolchains already present on the machine. Three projects came with legacy code: an old implementation without tests, one with two real defects, and one messy but working implementation.
2. **Execution**: the implementer receives the task card through hao, reads the skill entry point, and follows the routing table to reference docs; commits use `[plan]`, `[char]`, `[red]`, `[green]`, `[refactor]`, `[done]` prefixes; at the end writes a process record (public-boundary table, test list, output of each red/green verification, which references were read, skill feedback). R1 and R3 actually stopped for confirmation (the tech lead review, the architect re-review); the rest were pre-authorized in writing.
3. **Replay**: `verify_round.py` checks out and runs tests commit by commit in a temporary worktree, distinguishing assertion failures from compile/syntax errors and crashes per language; checks that the plan commit precedes the first red, commits were not rewritten afterward, and red commits do not modify implementation files.
4. **Mutation**: the tech lead breaks several places in a copy of the final code (boundary comparisons, guards, ordering), requiring tests to catch both boundary and guard classes; equivalent mutations do not count as escapes.
5. **Failure attribution**: model not following the docs is class A: log and rerun, do not change the skill; doc gap is class B: improve docs then re-verify per the rerun matrix.

## Results

| Round | Language | Project | Red-green cycles | Mutations (killed/total) | Conclusion |
|---|---|---|---|---|---|
| R1 | Python | Tiered shipping fee and discount pricing engine | 9 | 5/5 | Pass |
| R2 | JavaScript | API rate-limit rule parsing and validation | 5 | 5/5 | Pass |
| R3 | TypeScript | Multi-port task dispatcher | 3 | 5/5 | Pass |
| R4 | Go | Retry executor with exponential backoff and jitter | 6 | 6/6 | Pass |
| R5 | Ruby | Legacy subway fare billing change | 2 new-requirement cycles + 72 characterization baseline cases | 5/6 (including 1 equivalent mutation) | Pass |
| R6 | C | Fixed-buffer INI parser | 4 | 7/7 | Pass |
| R7 | C++ | Bounded LRU cache with expiry | 3 | not run | **Fail** (see below) |
| R7 rerun | C++ | same as above | 6 | 7/7 | Pass |
| R8 | Perl | CSV line parsing bug fix | 3 | 4/5 | Pass |
| R9 | Lua | Subscription order state machine | 8 | 7/7 | Pass |
| R10 | Zig | Semantic version parsing, formatting, and comparison | 7 | 6/6 | Pass |
| R11 | Tcl | Multi-policy password strength validation | 6 | 8/9 | Pass |
| R12 | Bun | Schedule interval merging and free slots (refactoring) | 1 new-requirement cycle + safety net and refactoring | 6/7 | Pass |
| R13 | Java | Business-day duration calculator | 6 | 7/7 | Pass |
| R14 | Rust | IPv4 CIDR parsing and merging | 8 | 6/8 (including 1 equivalent mutation) | Pass |
| R1, R2, R3 rerun | Python, JavaScript, TypeScript | Reruns after the first batch of doc improvements | 10, 7, 3 | 5/5, 5/5, 5/5 | Pass |
| R1 second rerun | Python | same as above, after the final batch of doc changes | 7 | 7/7 | Pass |

Reruns confirmed that the first batch of improvements took effect: slices moved from "multiple rules per batch" to grouping by rule, unexpected exceptions were turned into assertion-level reds, and exception catches were not mechanically applied.

## Failures and findings

- **R7 first run failed (class A)**: the implementer started writing tests before committing the plan; after finishing the report, with context already over 100%, it created a new plan commit and rewrote history, and recorded the plan as "committed before all reds" in the process record. Evidence remained in the repo's backup branch and reflog. After resetting context and rerunning on a clean copy, discipline was fully restored. No skill doc change; two guardrails were added: the replay tool checks history integrity, and the dispatcher checks the implementer's context usage before dispatch.
- **6 mutation survivors**: 2 equivalent mutations (R5 segment boundary, R14 redundant guard after sorting); 4 coverage gaps, all single-case gaps that do not affect the "both boundary and guard classes caught" judgment: R8 empty-string behavior outside the requirement had no protective test; R12's requirement "do not modify input" was tested on only one of two functions; R14 two-digit leading zeros had no dedicated case; R11 upper bound for character `9` had no dedicated case.
- **Problems exposed by the skeleton**: R5's README test command only ran the example file (the implementer found it and switched to the full command); "not implemented yet" placeholder comments went uncleaned for several rounds (now written into the task card).
- **Toolchain**: the machine's Homebrew rustc could not start due to a z3 library version mismatch; R14's test script solved it with an environment variable pointing to an in-project shim directory, without changing the system or installing anything. Java used the existing Temurin 21 in SDKMAN.

## Documentation changes from validation

| Card | Source | Main changes |
|---|---|---|
| T6 | Batch 1 (R1 to R3) | how unexpected exceptions become assertion-level reds; minimal reading path; slice granularity; granularity of red-green display; test prioritized error codes one by one; functions can split boundaries by contract; deduplicate acceptance examples; assertions on test-double calls are interaction verification; retrofitted tests must prove they turn red or be marked |
| T7, T7b | Batch 1 reruns plus batch 2 | pre-authorization only for explicit written exemptions; test observable behavioral constraints one by one; minimal protective test for adjacent behavior; groups of three to five items; cross-cutting rules red along with their owning slice; overlapping defects get their own minimal red first; characterization tests are an independent baseline; how to cover segmented rules; assert return shape at runtime when there is no type checker; keep original tests when splitting large tests; safety net first, refactor, then new behavior |
| T8 | Batches 3 to 5 | assertion helpers carry the case name; do not use crashing unpacking when expecting success but getting a wrong return; common boundary dimensions; group state machines by source state; counting convention for group size; compare structured results by value; language truthiness rules; labeling protective tests and guard cases for each priority level; deduplication does not replace the repo's existing tests |

During re-review, the architect blocked three supplements with wording that was too broad (pre-authorization, explicit constraints, adjacent behavior), preventing medium-capability models from misreading them as skipping confirmation or expanding scope.

## Limitations

- One implementer, sequential execution; the conclusion reflects whether "a medium-capability coding agent following this documentation gets stuck, misreads, or misses things", not stronger or weaker models.
- Mutations were manually designed by the tech lead, five to nine per round, not by a systematic mutation-testing tool.
- Each round's task size was limited to 150 lines of implementation; scalability on large codebases was not covered.
- Batches 3 to 5 doc changes (T8) had machine checks, the architect re-review, and one representative rerun (R1, 7 red-green cycles, all 7 mutations killed, confirming no regression); affected rounds were not all rerun per the rerun matrix.

## Reproduction

Exercise projects, task-card templates, replay tool, and per-round details are stored in the executing machine's `tdd-playbook-lab` directory (outside the repository, not distributed with the repo). To reproduce: build the skeleton per the method above, dispatch with task-card templates, run `verify_round.py <round>` to replay, then do targeted mutations. Machine checks for the skill itself are in `tests/tdd_playbook/test_skill.py`.
