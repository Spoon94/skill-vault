# 开源 TDD Agent 技能普查（GitHub，2026-12-05）

> 只读调研；star 为 `gh api` 实际值。已读正文的才写入“精华”；仅看摘要/README 的会标注。“我们清单”指任务卡已覆盖的内容。

## 1. 仓库与技能

| 仓库 / 技能路径（URL） | Star | 它有而我们没有的点 | 评价 | 吸收 |
|---|---:|---|---|---|
| [mattpocock/skills](https://github.com/mattpocock/skills) · `skills/engineering/tdd/SKILL.md` | 340028 | 先确认 seam 并写“能抓什么/漏什么”；vertical slice/tracer bullet 反 horizontal slicing；mock 只在系统边界；循环不含 refactor（归 review） | 最完整的 AI TDD 参考，边界清楚 | 是 |
| [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) · `plugins/code-modernization/agents/test-engineer.md` | 49187 | 遗留代码 characterization：旧代码即 oracle、literal 输入输出、每个分支、双跑对比、跑不了=失败不是 skip、证明测试会红 | 遗留系统落地最实用 | 是 |
| [rohitg00/pro-workflow](https://github.com/rohitg00/pro-workflow) · `skills/tdd/SKILL.md` | 2975 | 区分 assertion 失败与 setup/error；测试难写=设计发现；展示每次 red-green；spike/纯 UI 可跳过 | 精炼，偏代理执行 | 是 |
| [jabrena/plinth](https://github.com/jabrena/plinth) · `skills/054-design-tdd/SKILL.md` | 470 | 维护 test list；选下一个 behavior；failing test 澄清接口；报告 skipped/missing/remaining risks | 流程完整，偏 Java 示例 | 是 |
| [techygarg/lattice](https://github.com/techygarg/lattice) · `skills/refactor-safely/SKILL.md` | 219 | preservation boundaries；zero refactor rule（先批准目标与迁移再改）；characterization tests 先行 | 重构流程严谨，偏重 | 是（重构章） |
| [wshobson/agents](https://github.com/wshobson/agents) · `plugins/tdd-workflows/` | 43232 | red/green/refactor 分阶段命令与硬规则；halt-on-error；fake-it/obvious/triangulation；测试类别 | 规则硬，但 agent 描述有套话 | 部分 |
| [pproenca/dot-skills](https://github.com/pproenca/dot-skills) · `skills/.curated/tdd/SKILL.md` | 231 | 42 条规则清单：test list、no logic in tests、stubs over mocks、mystery guest、group by behavior、flaky 立即修、avoid sleep、mutation | 清单体，通用测试卫生多于 TDD | 部分 |
| [gotalab/cc-sdd](https://github.com/gotalab/cc-sdd) · `tools/cc-sdd/templates/agents/claude-code-skills/skills/kiro-impl/SKILL.md` | 3792 | 每个子任务一轮 implementer→review；先发现仓库验证命令；git baseline；任务 depends/boundary；review 模式 | spec-driven 与 TDD 衔接最具体 | 部分 |
| [lgbarn/shipyard](https://github.com/lgbarn/shipyard) · `skills/shipyard-tdd/SKILL.md` | 67 | plan task 标 `tdd="true"` 才触发；测试前写的代码删除；例外需问人 | 插件大，TDD 部分中规中矩 | 部分 |
| [superplan-md/superplan-plugin](https://github.com/superplan-md/superplan-plugin) · `output/skills/superplan-tdd/SKILL.md` | 74 | “test or equivalent check”；弱测试仓库先定义 cheapest honest proof；与 review 对齐 | 短，和现有铁律重合多 | 部分 |
| [stagentic/stagentic-xdd](https://github.com/stagentic/stagentic-xdd) · `xdd-plugin/skills/xdd/SKILL.md` | 5 | 失败 stub 必须返回断言同类型值；Fake-It；只做模型纠偏 | 极小但有一条精确规则 | 部分 |
| [NativeScript/NativeScript](https://github.com/NativeScript/NativeScript) · `.agent/skills/unit-testing/SKILL.md` | 25710 | 时间敏感断言必须 fake timers；真机行为放 e2e；共享 mock setup | 项目专用，可迁移一条 | 部分 |
| [PostHog/posthog](https://github.com/PostHog/posthog) · `.agents/skills/ingestion-pipeline-doctor-nodejs/SKILL.md` | 41379 | async 用 fake timers；result 断言用 type guard；测试 helper | 项目专用 | 部分 |
| [codeaholicguy/ai-devkit](https://github.com/codeaholicguy/ai-devkit) · `skills/dev-testing/SKILL.md` | 1674 | 收集“要避开的 flaky tests”；覆盖缺口；测试暴露设计问题就回设计 | 阶段化流程，非 TDD 核心 | 部分 |

## 2. 建议新增吸收的要点（≤10）

1. **先确认 seam，并写清抓/漏**（mattpocock）：动手前列出候选公共边界，各写一行“能抓什么、漏什么”，用户确认后才写测试 → `tasking` / `SKILL.md`。
2. **垂直切片，不横切**（mattpocock）：一次一条 seam/一个测试/最小实现；禁止先写一批测试再写一批实现 → `discipline`。
3. **红必须红在断言上**（stagentic + pro-workflow）：失败 stub 返回与断言同类型的值；先修 setup/类型错误，再谈 red → `test-honesty`。
4. **mock 只在系统边界**（mattpocock + dot-skills）：外部 API、时钟、随机、文件/DB 可 mock；绝不 mock 自己的模块；查询优先 stub → `test-strategy`。
5. **遗留代码 characterization 先行**（anthropics test-engineer）：旧实现即 oracle；literal 输入/输出；覆盖每个分支；新旧双跑；对比跑不了算失败不算 skip；主动破坏证明测试会红 → 新增 `test-design` 的 legacy 节。
6. **结构变更与行为变更分开**（Tidy First + lattice）：先定 preservation boundaries；重构只在绿后、独立提交；目标结构与迁移计划先获批 → `refactoring`。
7. **维护 test list 并报风险**（plinth）：多行为时列候选用例，选“最小且推进设计”的下一条；收尾报告 skipped/missing/remaining risks → `tasking`。
8. **测试难写是设计信号**（pro-workflow）：写不动测试说明 seam/接口有问题，把它当发现上报，不要硬写 → `discipline`。
9. **plan 与 TDD 的任务级衔接**（shipyard + cc-sdd）：任务卡标 `tdd="true"`；一次一个子任务；先发现仓库验证命令；实现后独立 review → `tasking`。
10. **时间与异步确定性**（NativeScript + PostHog + mattpocock）：时间敏感断言用 fake timers；无网络/无 sleep；真机/浏览器行为放 e2e，等行为可用后再写 → `test-design` / `test-strategy`。

## 3. 看过但不吸收

- forrestchang/andrej-karpathy-skills（238668）：单文件 CLAUDE.md，只有“目标→验证”示例，无 TDD 专门内容。
- bmad-code-org/BMAD-METHOD（56213）：无 TDD 技能；`bmad-qa-generate-e2e-tests` 明确只做事后 E2E（单元测试归 build），且 SKILL 只是 renderer，未读 workflow 正文。
- anthropics/skills（204578）：`webapp-testing` 是 Playwright UI 验证，不是 TDD。
- ComposioHQ/awesome-claude-skills（81031）：索引，TDD 条目指向 superpowers。
- wshobson/agents 的 tdd-orchestrator/agent 描述：大量多 agent/指标套话，可迁移的只有分阶段硬规则，已计入“部分”。
- dot-skills 的多数规则：通用测试卫生（命名/AAA/边界），与已有课程清单重合；只取 mock/文件/清单几条。
- shipyard / superplan / cc-sdd：流程脚手架多，TDD 核心与现有纪律重合；只取任务标记、等价检查、评审衔接。
- 测试用例设计技术（等价类、边界值、判定表、状态迁移、性质测试）另有人在查；本次只顺带看到 dot-skills 的边界/参数化条目，不展开。

## 4. 没查清或存疑

- “TDD as if you meant it”：只搜到视频/二手摘要，未读原始规则正文，暂不吸收。
- stagentic 只有 5 star、文档是模型纠偏式；那条“同类型失败 stub”是否普遍适用，未在真实模型上验证。
- BMAD 的 TDD 相关工作流、cc-sdd 的 implementer/reviewer prompt 正文未读，表内只按已读 SKILL/testing.md 评价。
- Tidy First / TPP 只读了摘要与二手总结：TPP 的转换优先级未列进建议，待读原文再定。

## 5. quill 抽查记录（2026-12-05）

- **star 数与路径**：表里 18 个仓库全部用 `gh api` 复核，star 数与表中一致（个别差 1 到 2，为抓取时间不同）；14 个技能路径全部存在（`wshobson/agents` 的 `plugins/tdd-workflows/` 是目录）。
- **正文抽查 3 个，与表中摘要相符**：
  - `mattpocock/skills` 的 tdd：动手前写下要测的 seam 并经用户确认，每个 seam 各写一行“能抓什么、漏什么”；反模式三条（与实现耦合、同义反复、横向切片）；规则含“一次一个切片”。**它明确把 refactor 移出红绿循环，归到 review 阶段**，与本方案“红绿重构三步”不同，需在方案审核时裁定。
  - `anthropics/claude-plugins-official` 的 test-engineer：面向遗留系统改造的特征测试。旧代码即 oracle；输入输出全用字面量；每个分支至少一例；新旧实现双跑对比；对比跑不了算失败、不算跳过；报告实际执行条数；主动破坏一次证明测试会红。
  - `rohitg00/pro-workflow` 的 tdd：红必须红在断言上，报错先修 setup；测试难写是设计问题，要作为发现上报；展示每一次红绿转换；探索性 spike 和纯布局 UI 可跳过。
- **未抽查**：其余 11 个来源的正文描述按调研原样保留。
