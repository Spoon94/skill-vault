# Open-source TDD Agent skill survey (GitHub, 2026-12-05)

> Read-only research; star counts are actual values from `gh api`. Only sources whose body was read are entered under "highlights"; those checked only by summary/README are marked. "Our checklist" means content already covered by the task card.

## 1. Repositories and skills

| Repository / skill path (URL) | Star | Point they have that we do not | Assessment | Absorb |
|---|---:|---|---|---|
| [mattpocock/skills](https://github.com/mattpocock/skills) · `skills/engineering/tdd/SKILL.md` | 340028 | confirm the seam first and write "what it catches / what it misses"; vertical slice/tracer bullet vs horizontal slicing; mock only at system boundaries; loop excludes refactor (belongs to review) | Most complete AI TDD reference, clear boundaries | Yes |
| [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) · `plugins/code-modernization/agents/test-engineer.md` | 49187 | legacy-code characterization: old code is the oracle, literal inputs/outputs, every branch, dual-run comparison, non-runnable = failure not skip, prove the test turns red | Most practical for landing on legacy systems | Yes |
| [rohitg00/pro-workflow](https://github.com/rohitg00/pro-workflow) · `skills/tdd/SKILL.md` | 2975 | distinguish assertion failures from setup/errors; hard-to-write tests = design discovery; show every red-green; spike/pure UI may be skipped | Concise, agent-execution oriented | Yes |
| [jabrena/plinth](https://github.com/jabrena/plinth) · `skills/054-design-tdd/SKILL.md` | 470 | maintain a test list; choose the next behavior; failing test clarifies the interface; report skipped/missing/remaining risks | Complete flow, Java examples heavy | Yes |
| [techygarg/lattice](https://github.com/techygarg/lattice) · `skills/refactor-safely/SKILL.md` | 219 | preservation boundaries; zero refactor rule (approve target and migration before changing); characterization tests first | Rigorous refactoring flow, heavyweight | Yes (refactoring chapter) |
| [wshobson/agents](https://github.com/wshobson/agents) · `plugins/tdd-workflows/` | 43232 | phased red/green/refactor commands and hard rules; halt-on-error; fake-it/obvious/triangulation; test categories | Hard rules, but agent descriptions contain boilerplate | Partial |
| [pproenca/dot-skills](https://github.com/pproenca/dot-skills) · `skills/.curated/tdd/SKILL.md` | 231 | 42-rule checklist: test list, no logic in tests, stubs over mocks, mystery guest, group by behavior, fix flaky immediately, avoid sleep, mutation | Checklist style, more general test hygiene than TDD | Partial |
| [gotalab/cc-sdd](https://github.com/gotalab/cc-sdd) · `tools/cc-sdd/templates/agents/claude-code-skills/skills/kiro-impl/SKILL.md` | 3792 | one implementer→review round per subtask; discover repo verification command first; git baseline; task depends/boundary; review mode | Most concrete bridge between spec-driven and TDD | Partial |
| [lgbarn/shipyard](https://github.com/lgbarn/shipyard) · `skills/shipyard-tdd/SKILL.md` | 67 | plan task must mark `tdd="true"` to trigger; delete code written before tests; exceptions require asking a human | Large plugin, TDD part is average | Partial |
| [superplan-md/superplan-plugin](https://github.com/superplan-md/superplan-plugin) · `output/skills/superplan-tdd/SKILL.md` | 74 | "test or equivalent check"; weak-test repos first define the cheapest honest proof; align with review | Short, mostly overlaps existing iron laws | Partial |
| [stagentic/stagentic-xdd](https://github.com/stagentic/stagentic-xdd) · `xdd-plugin/skills/xdd/SKILL.md` | 5 | failing stub must return a value of the same type as the assertion; Fake-It; only model correction | Tiny but has one precise rule | Partial |
| [NativeScript/NativeScript](https://github.com/NativeScript/NativeScript) · `.agent/skills/unit-testing/SKILL.md` | 25710 | time-sensitive assertions must use fake timers; real-machine behavior goes to e2e; shared mock setup | Project-specific; one transferable point | Partial |
| [PostHog/posthog](https://github.com/PostHog/posthog) · `.agents/skills/ingestion-pipeline-doctor-nodejs/SKILL.md` | 41379 | use fake timers for async; type guard for result assertions; test helper | Project-specific | Partial |
| [codeaholicguy/ai-devkit](https://github.com/codeaholicguy/ai-devkit) · `skills/dev-testing/SKILL.md` | 1674 | collect "flaky tests to avoid"; coverage gaps; return to design when tests expose design issues | Phased flow, not TDD core | Partial |

## 2. Suggested new points to absorb (≤10)

1. **Confirm the seam first and state what it catches/misses** (mattpocock): before coding, list candidate public boundaries and write one line each for "what it catches, what it misses"; write tests only after user confirmation → `tasking` / `SKILL.md`.
2. **Vertical slices, not horizontal** (mattpocock): one seam/test/minimal implementation at a time; never write a batch of tests then a batch of implementation → `discipline`.
3. **Red must fail on the assertion** (stagentic + pro-workflow): the failing stub returns a value of the same type as the assertion; fix setup/type errors before calling it red → `test-honesty`.
4. **Mock only at system boundaries** (mattpocock + dot-skills): external APIs, clocks, randomness, files/DB may be mocked; never mock your own modules; prefer stub for queries → `test-strategy`.
5. **Legacy-code characterization first** (anthropics test-engineer): old implementation is the oracle; literal input/output; cover every branch; run old and new in parallel; non-comparable run counts as failure not skip; deliberately break to prove the test turns red → new legacy section in `test-design`.
6. **Separate structural changes from behavior changes** (Tidy First + lattice): define preservation boundaries first; refactor only after green, in a separate commit; target structure and migration plan approved first → `refactoring`.
7. **Maintain a test list and report risks** (plinth): with multiple behaviors, list candidate cases and pick the next "smallest that advances the design"; report skipped/missing/remaining risks at the end → `tasking`.
8. **Hard-to-write tests are a design signal** (pro-workflow): inability to write a test means the seam/interface is wrong; report it as a finding, do not force it → `discipline`.
9. **Task-level bridge between plan and TDD** (shipyard + cc-sdd): task card marked `tdd="true"`; one subtask at a time; discover repo verification command first; independent review after implementation → `tasking`.
10. **Time and async determinism** (NativeScript + PostHog + mattpocock): fake timers for time-sensitive assertions; no network/no sleep; real-machine/browser behavior goes to e2e, written only once the behavior is available → `test-design` / `test-strategy`.

## 3. Seen but not absorbed

- forrestchang/andrej-karpathy-skills (238668): single-file CLAUDE.md, only "goal→verification" examples, no dedicated TDD content.
- bmad-code-org/BMAD-METHOD (56213): no TDD skill; `bmad-qa-generate-e2e-tests` is explicitly post-hoc E2E only (unit tests belong to build), and the SKILL is only a renderer; workflow body unread.
- anthropics/skills (204578): `webapp-testing` is Playwright UI verification, not TDD.
- ComposioHQ/awesome-claude-skills (81031): an index; its TDD entry points to superpowers.
- wshobson/agents tdd-orchestrator/agent description: much multi-agent/metrics boilerplate; the only transferable part is the phased hard rules, already counted as "Partial".
- Most dot-skills rules: general test hygiene (naming/AAA/boundaries), overlapping the existing course checklist; take only the mock/file/checklist items.
- shipyard / superplan / cc-sdd: heavy process scaffolding, TDD core overlaps existing discipline; take only task flags, equivalent checks, and review connection.
- Test-case design techniques (equivalence classes, boundary values, decision tables, state transitions, property testing) are being researched separately; this pass only incidentally saw dot-skills boundary/parameterization entries, not expanded.

## 4. Unresolved or doubtful

- "TDD as if you meant it": only videos/secondary summaries found; original rules unread, not absorbed for now.
- stagentic has only 5 stars and its docs are model-correction style; whether the "same-type failing stub" rule generalizes was not verified on real models.
- BMAD's TDD-related workflows and cc-sdd's implementer/reviewer prompt bodies were not read; the table assesses them based only on the SKILL/testing.md that was read.
- Tidy First / TPP: only summaries and secondary notes were read; TPP transformation priorities are not included in the recommendation until the original is read.

## 5. the tech lead spot-check record (2026-12-05)

- **Star counts and paths**: all 18 repos in the table were re-checked with `gh api`, and star counts match the table (a few differ by 1-2 due to fetch time); all 14 skill paths exist (`wshobson/agents`'s `plugins/tdd-workflows/` is a directory).
- **Body spot-checks for 3 sources, matching the summaries in the table**:
  - `mattpocock/skills` tdd: write down the seams to test before coding and get user confirmation, with one line per seam for "what it catches, what it misses"; three anti-patterns (coupling to implementation, tautology, horizontal slicing); rules include "one slice at a time". **It explicitly moves refactor out of the red-green loop and into the review phase**, unlike this proposal's "red-green-refactor three steps"; the proposal review must decide.
  - `anthropics/claude-plugins-official` test-engineer: characterization tests for legacy-system changes. Old code is the oracle; literal inputs/outputs; at least one case per branch; dual-run old and new comparison; non-comparable run counts as failure not skip; report actual execution count; deliberately break once to prove the test turns red.
  - `rohitg00/pro-workflow` tdd: red must fail on the assertion; fix setup first on errors; hard-to-write tests are design issues to report as findings; show each red-green transition; exploratory spikes and pure layout UI may skip.
- **Not spot-checked**: body descriptions for the remaining 11 sources are kept as in the research report.
