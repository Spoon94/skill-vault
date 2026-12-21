# TDD skill research record: test-case design (2026-12-05)

> Research: a subagent dispatched by the tech lead, searching GitHub skills with `gh` and public sources with tavily.
> the tech lead spot-checked the two sources marked "spot-checked" in the table (file exists, line count and heading structure match). Other entries are kept as in the research report without item-by-item re-verification; see section 4 for doubts.
> This file is an archival record, not a proposal; what to absorb is decided by the proposal document.

## 1. Source comparison

| Source | Test-case design methods covered | One-line quality and applicability | Absorb |
|---|---|---|---|
| [NeoLabHQ/context-engineering-kit · design-testing-strategy](https://github.com/NeoLabHQ/context-engineering-kit/blob/main/skills/design-testing-strategy/SKILL.md) (spot-checked: 758 lines, repo 1872 stars) | ISTQB equivalence classes, boundary values, decision tables, state transitions; table-driven; property-based decision gate | 14 sources, with decision algorithms and complete examples; concepts are language-agnostic (examples in TS), the closest to ready-to-use material in this batch | Yes |
| [omkamal/pypict-claude-skill](https://github.com/omkamal/pypict-claude-skill/blob/main/SKILL.md) | pairwise testing (PICT), first equivalence classes/boundary values, then generate the combination model | Model design is language-agnostic, but execution depends on PICT/pypict and constraint syntax; borrow concepts, no need to bind tools | Partial |
| [rainoftime/pl-skills · property-based-tester](https://github.com/rainoftime/pl-skills/blob/main/property-based-tester/SKILL.md) | generators, shrinking, properties, distribution coverage | Concepts are correct but thin, and it declares suspicious fictional dependencies such as type-inference-engine; use only as an outline | Partial |
| [obra/superpowers · writing-good-tests](https://github.com/obra/superpowers/blob/main/skills/test-driven-development/writing-good-tests.md) | test naming breakpoints, independent derivation of expectations, rejecting change detectors | Test honesty is strong, but case design is only one sentence on boundaries; heavily overlaps already covered material | Partial |
| [microsoft/testfx · code-testing](https://github.com/microsoft/testfx/blob/main/.agents/skills/code-testing/SKILL.md) (spot-checked: 383 lines) | requirement matrix; independent assertions for each state/boundary/error path; no parameterized happy path substitution | Microsoft's official agent execution contract, fairly language/framework agnostic; tied to its test-engineer flow, checklist can be borrowed | Partial |
| [proffesor-for-testing/agentic-qe · exploratory testing checklist](https://github.com/proffesor-for-testing/agentic-qe/blob/main/.claude/skills/exploratory-testing-advanced/references/heuristic-cheatsheet.md) | SFDIPOT (what to test), FEW HICCUPPS (how to judge a problem), test tours, session charter | Complete checklist, but aimed at human exploratory QA and its own aqe CLI; in the same repo, qe-test-generation's durable-first/mutation-as-oracle has reference value | Partial |
| [alirezarezvani/claude-code-skill-factory · tdd-guide](https://github.com/alirezarezvani/claude-code-skill-factory/blob/main/generated-skills/tdd-guide/SKILL.md) | coverage report parsing, multi-framework adaptation, one line on BVA | Tool- and report-generation-oriented, insufficient test-case design depth, and tied to specific frameworks/coverage formats | No |
| [Ngo-The-Dat/testing · Boundary Value Analysis](https://github.com/Ngo-The-Dat/testing/blob/main/.agents/skills/Boundary%20Value%20Analysis/SKILL.md) | 3-point boundary values (MINM/MIN/MINP/MAXM/MAX/MAXP) | A single technique, Vietnamese, fixed templates and output directory; a project-specific skill | No |
| [bmad-code-org/BMAD-METHOD V4 · test-design](https://github.com/bmad-code-org/BMAD-METHOD/blob/V4/bmad-core/tasks/test-design.md) | decompose ACs into scenarios, choose test levels, P0-P3 priorities, risk-mitigation checks | Flow is clear, but output is a test-design document not synchronized with the red-green loop; exists only on the V4 branch | Partial |
| [nWave · nw-bdd-requirements](https://github.com/nWave-ai/nWave/blob/main/nWave/skills/nw-bdd-requirements/SKILL.md) | Example Mapping, Three Amigos, Given-When-Then, domain question table | Example Mapping is detailed, but it is essentially a human collaboration/requirements-discovery process, and it sets disable-model-invocation | Partial |
| [Cucumber · Introducing Example Mapping](https://cucumber.io/blog/bdd/example-mapping-introduction) | four-color story-rule-example-question cards, examples into acceptance tests | Original source, authoritative and language-agnostic; it is a workshop method, not an automation technique | Yes |
| [Hypothesis · What is Property-Based Testing](https://hypothesis.works/articles/what-is-property-based-testing/) | property testing = fuzzing tests + a library for building properties | Authoritative definition, language-agnostic; read only the opening definition section | Yes |
| [DevelopSense · FEW HICCUPPS](https://developsense.com/blog/2012/07/few-hiccupps) | consistency oracle: History, Image, Claims, Comparable, Users, Product, Purpose, Standards | Original source, but about human judgment of "is this a problem", not case generation | Partial |
| [Sundream · ISTQB black-box techniques](https://blog.sundreamsoftware.pl/blog/istqb/2025-10-26-test-design-black-box) | EP, BVA, decision table, state transition, five use-case testing techniques | Clear secondary ISTQB summary, suitable as terminology source; official syllabus unread | Yes (concepts) |

## 2. Test-case design methods worth absorbing

1. **Equivalence class partitioning**: split the input domain into behavior regions, pick one representative per region; partition after task decomposition and before writing the first failing test, ensuring each behavior is tested once.
2. **Boundary value analysis**: use `B-1 / B / B+1` per boundary (adjacent representable values for floats); in RED, prefer boundary cases first, usually combined into a parameterized table.
3. **Decision tables**: map condition combinations to actions and merge don't-care columns; when a requirement has 2+ intertwined conditions, turn each rule into a test before RED to avoid missing combinations.
4. **State transition**: list state × event, cover every valid transition and at least one forbidden transition; when behavior depends on history, design sequence cases in RED.
5. **Scenario method (basic/alternative/exception flows)**: each AC gets at least one main success flow, then alternative and exception flows; use for task decomposition and acceptance test design.
6. **Property-based testing**: state invariants that hold for all valid inputs (round-trip, idempotence, monotonicity, conservation), build inputs with generators and shrink to a minimal counterexample; harden after GREEN, or write invariant failing tests first.
7. **Pairwise combination**: with many parameters, guarantee coverage of every value pair of any two parameters; choose combinations before RED instead of the Cartesian product to control test count.
8. **Example Mapping**: attach rules under a story, give each rule a concrete example, keep open questions separate; examples become test names or Given-When-Then directly; use when clarifying ACs and decomposing tasks.

Risk priority (criticality, P0-P3) is not listed separately as a technique; it is used to order and select the cases above. Error guessing has no reliable public source found, so it is not included for now.

## 3. What not to absorb and why

- **FEW HICCUPPS / SFDIPOT / test tours**: oracles and session frameworks for human exploratory testing; output is defect reports, not executable assertions; at most a question checklist before writing cases, not part of the TDD core.
- **BMAD V4 test-design**: a document/pipeline workflow serving its story flow, not synchronized with the red-green loop; the file is also absent from current main and V6.12.
- **Tool-bound entries**: pypict requires PICT models and CLI; agentic-qe binds its aqe CLI and custom schema; alirezarezvani tdd-guide binds LCOV and framework adapters; Ngo-The-Dat BVA binds fixed templates and output paths. Concepts can be borrowed, but the skill cannot be copied directly.
- **No test-design content**: anthropics/skills has only webapp-testing (browser operations); ComposioHQ/awesome-claude-skills is a link directory (only README testing entries were searched, not read through).

## 4. Doubts and unresolved items

- The official ISTQB syllabus was not opened; the technique taxonomy comes from secondary blogs and citations in context-engineering-kit, and terminology boundaries still need checking.
- BMAD's "testarch" was not found on main, V6.12, or V4; only `bmad-core/tasks/test-design.md` was found on V4; whether it was renamed or removed is uncertain.
- Only the definition section of Hypothesis was read; generator/shrinking details are paraphrased from pl-skills' secondary summary, not Hypothesis documentation itself.
- On coverage/mutation score as feedback: confirmed only that agentic-qe mentions "tests must kill seed mutants"; the mutation-testing skill was not opened to check implementation and language support.
- Error guessing has no systematic treatment in the opened sources and is unverified.
- Only the Cucumber introduction page was read for Example Mapping; the Specification by Example book was not read.
