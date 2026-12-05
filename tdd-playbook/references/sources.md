# 来源与出处

本技能只列实际借用过方法的来源。仓库名是出处，不是运行依赖。

## 开源项目

| 仓库或路径 | 借用了什么 | 落点 |
|---|---|---|
| superpowers/test-driven-development | 铁律带后果、验红与验绿、最小实现、反借口、完成前核对 | SKILL.md、discipline.md |
| mattpocock/skills · skills/engineering/tdd | 预确认 seam、抓与漏说明、垂直切片、mock 纪律、活规格 | tasking.md、discipline.md、test-strategy.md |
| anthropics/claude-plugins-official · plugins/code-modernization/agents/test-engineer.md | 遗留代码特征测试六步、新旧双跑、防跳过、主动破坏 | test-design.md |
| rohitg00/pro-workflow · skills/tdd | 红在断言、测试难写是设计信号、展示红绿转换 | test-honesty.md、discipline.md |
| jabrena/plinth · skills/054-design-tdd | 测试清单、选下一行为、报告跳过与风险 | tasking.md、discipline.md |
| techygarg/lattice · skills/refactor-safely | 行为保持边界、先批准目标与迁移、特征测试先行 | refactoring.md |
| pproenca/dot-skills · skills/.curated/tdd | 查询优先 stub、替身边界、不稳定测试立即修 | schools.md、discipline.md |
| gotalab/cc-sdd · kiro-impl | 一子任务一轮、先发现验证命令、实现后评审 | tasking.md |
| NativeScript/NativeScript · .agent/skills/unit-testing | 时间敏感断言用假时钟、真机行为归端到端 | schools.md |
| PostHog/posthog · ingestion-pipeline-doctor-nodejs | 异步用假时钟、结果断言要具体 | schools.md |
| NeoLabHQ/context-engineering-kit · design-testing-strategy | 等价类、边界值、判定表、状态迁移、性质测试决策 | test-design.md |
| microsoft/testfx · code-testing | 每条状态、边界、错误路径独立断言；禁止参数化正常路径顶替 | test-design.md |
| mfranzon/tdd | 铁律、红绿重构节奏、测试清单 | SKILL.md、tasking.md |
| lgbarn/shipyard · skills/shipyard-tdd | 任务标记触发、测试前代码删除、例外问人 | discipline.md |
| codeaholicguy/ai-devkit · skills/dev-testing | 收集要避开的 flaky、覆盖缺口、测试暴露设计问题 | discipline.md、test-honesty.md |

## 公开书与方法

| 出处 | 借用了什么 | 落点 |
|---|---|---|
| Kent Beck《Test-Driven Development by Example》 | 红绿重构、三角测量、测试清单 | SKILL.md、schools.md、tasking.md |
| Kent Beck《Tidy First?》 | 结构变更与行为变更分离、先整理再改行为 | refactoring.md |
| Freeman 与 Pryce《Growing Object-Oriented Software, Guided by Tests》 | 伦敦学派、自外向内双循环、交互验证 | schools.md |
| Gerard Meszaros《xUnit Test Patterns》 | Dummy、Stub、Fake、Spy、Mock 五类替身 | schools.md |
| Arrange-Act-Assert（行业通行写法） | 测试三段结构 | test-strategy.md |
| ISTQB 黑盒测试技术 | 等价类、边界值、判定表、状态迁移 | test-design.md |
| Joshua Kerievsky《Refactoring to Patterns》 | 重构到模式与克制 | refactoring.md |
| Cucumber Example Mapping | 故事、规则、例子、问题；例子转测试 | test-design.md |
| Hypothesis 基于性质的测试文档 | 不变量、生成与收缩；无库时手挑代表例子 | test-design.md |
