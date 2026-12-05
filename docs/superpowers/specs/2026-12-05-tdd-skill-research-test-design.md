# TDD skill 调研留档：测试用例设计（2026-12-05）

> 调研：quill 派出的子代理，用 `gh` 搜 GitHub 技能并用 tavily 查公开资料。
> quill 抽查了表中标“已抽查”的两个来源（文件存在、行数与标题结构相符）。其余条目按调研报告原样保留，未逐条复核，存疑处见第 4 节。
> 本文件只做留档，不是方案；吸收哪些由方案文档决定。

## 1. 来源对照

| 来源 | 讲的用例设计方法 | 质量与适用性一句话 | 吸收 |
|---|---|---|---|
| [NeoLabHQ/context-engineering-kit · design-testing-strategy](https://github.com/NeoLabHQ/context-engineering-kit/blob/main/skills/design-testing-strategy/SKILL.md)（已抽查：758 行，仓库 1872 star） | ISTQB 等价类、边界值、判定表、状态迁移；表驱动；property-based 决策门 | 14 个来源、带决策算法与完整示例；概念语言无关（示例为 TS），这批里最接近可直接用的素材 | 是 |
| [omkamal/pypict-claude-skill](https://github.com/omkamal/pypict-claude-skill/blob/main/SKILL.md) | 两两组合（PICT），先做等价类/边界值再生成组合模型 | 模型设计语言无关，但执行依赖 PICT/pypict 与约束语法；概念可借、工具不必绑 | 部分 |
| [rainoftime/pl-skills · property-based-tester](https://github.com/rainoftime/pl-skills/blob/main/property-based-tester/SKILL.md) | 生成器、收缩、性质、分布覆盖 | 概念正确但很薄，还声明了 type-inference-engine 等疑似虚构依赖；只能当提纲 | 部分 |
| [obra/superpowers · writing-good-tests](https://github.com/obra/superpowers/blob/main/skills/test-driven-development/writing-good-tests.md) | 测试命名断点、期望独立推导、拒绝变更探测器 | 测试诚实性很强，但用例设计只有边界一句；与已覆盖部分高度重叠 | 部分 |
| [microsoft/testfx · code-testing](https://github.com/microsoft/testfx/blob/main/.agents/skills/code-testing/SKILL.md)（已抽查：383 行） | 需求矩阵；每个状态/边界/错误路径独立断言；禁止参数化 happy path 顶替 | 微软官方 agent 执行契约，语言/框架无关性较好；绑定其 test-engineer 流程，可借检查表 | 部分 |
| [proffesor-for-testing/agentic-qe · 探索式测试清单](https://github.com/proffesor-for-testing/agentic-qe/blob/main/.claude/skills/exploratory-testing-advanced/references/heuristic-cheatsheet.md) | SFDIPOT（测什么）、FEW HICCUPPS（怎么判问题）、test tours、session charter | 清单完整，但面向人工探索式 QA 与自有 aqe CLI；同仓 qe-test-generation 的 durable-first/变异当 oracle 有参考价值 | 部分 |
| [alirezarezvani/claude-code-skill-factory · tdd-guide](https://github.com/alirezarezvani/claude-code-skill-factory/blob/main/generated-skills/tdd-guide/SKILL.md) | 覆盖率报告解析、多框架适配、BVA 一句话 | 偏工具和报告生成，用例设计深度不足，且绑定具体框架/覆盖率格式 | 否 |
| [Ngo-The-Dat/testing · Boundary Value Analysis](https://github.com/Ngo-The-Dat/testing/blob/main/.agents/skills/Boundary%20Value%20Analysis/SKILL.md) | 3 点边界值（MINM/MIN/MINP/MAXM/MAX/MAXP） | 单一技术、越南语、固定模板与输出目录，是项目内专用技能 | 否 |
| [bmad-code-org/BMAD-METHOD V4 · test-design](https://github.com/bmad-code-org/BMAD-METHOD/blob/V4/bmad-core/tasks/test-design.md) | AC 拆场景、测试层级选择、P0-P3 优先级、风险缓解核对 | 流程清楚，但产出是 test-design 文档，不与红绿循环同步；仅存在于 V4 分支 | 部分 |
| [nWave · nw-bdd-requirements](https://github.com/nWave-ai/nWave/blob/main/nWave/skills/nw-bdd-requirements/SKILL.md) | Example Mapping、Three Amigos、Given-When-Then、领域提问表 | Example Mapping 讲得细，但本质是人工协作/需求发现流程，且 disable-model-invocation | 部分 |
| [Cucumber · Introducing Example Mapping](https://cucumber.io/blog/bdd/example-mapping-introduction) | 故事-规则-例子-问题四色卡，例子转验收测试 | 原始出处，权威且语言无关；是工作坊方法，不是自动化技术 | 是 |
| [Hypothesis · What is Property-Based Testing](https://hypothesis.works/articles/what-is-property-based-testing/) | 性质测试 = 对测试做 fuzzing + 构造性质的库 | 权威定义，语言无关；只读开头定义段 | 是 |
| [DevelopSense · FEW HICCUPPS](https://developsense.com/blog/2012/07/few-hiccupps) | 一致性 oracle：History/Image/Claims/Comparable/Users/Product/Purpose/Standards | 原始出处，但讲人工判断“是否为问题”，不是用例生成 | 部分 |
| [Sundream · ISTQB 黑盒技术](https://blog.sundreamsoftware.pl/blog/istqb/2025-10-26-test-design-black-box) | EP、BVA、判定表、状态迁移、用例测试五技 | 清晰的 ISTQB 二手总结，适合做术语底稿；官方 syllabus 未读 | 是（概念） |

## 2. 值得吸收的用例设计方法

1. **等价类划分**：按行为把输入域分成若干区，每区取一个代表；在任务分解后、写第一个失败测试前列分区，保证一个行为只测一次。
2. **边界值分析**：每个边界取 `B-1 / B / B+1`（浮点取相邻可表示值）；RED 阶段优先写边界用例，通常合并成参数化表。
3. **判定表**：条件组合映射到动作，合并 don't care 列；需求含 2 个以上交织条件时，RED 前按规则逐条落测，防漏组合。
4. **状态迁移**：列出状态×事件，覆盖每条合法迁移和至少一条禁止迁移；行为依赖历史时，在 RED 设计序列用例。
5. **场景法（基本流/备选流/异常流）**：每条 AC 至少一条主成功流，再补备选与异常流；用于拆任务和验收测试设计。
6. **基于性质的测试**：声明对所有合法输入成立的不变量（round-trip、幂等、单调、守恒），用生成器造输入、用收缩找最小反例；GREEN 后加固，或先写不变量失败测试。
7. **两两组合**：参数多时只保证任意两参数的值对都被覆盖；RED 前选组合，替代笛卡尔积，控制用例数量。
8. **Example Mapping**：故事下挂规则，每条规则配具体例子，未决问题单独记；例子直接变成测试名或 Given-When-Then，在澄清 AC 与拆任务时用。

风险优先（criticality、P0-P3）不单列为技术，用作以上用例的排序与取舍；错误推测未找到可靠公开来源，暂不写入。

## 3. 不适合吸收的及原因

- **FEW HICCUPPS / SFDIPOT / test tours**：人工探索式测试的 oracle 和会话框架，产出是缺陷报告而非可执行断言；最多做写用例前的提问清单，不进 TDD 核心。
- **BMAD V4 test-design**：文档/流水线工作流，服务其 story 流程，与红绿循环不同步；且当前 main 与 V6.12 均无此文件。
- **工具绑定类**：pypict 需 PICT 模型与 CLI；agentic-qe 绑 aqe CLI 与自有 schema；alirezarezvani tdd-guide 绑 LCOV 与框架适配器；Ngo-The-Dat BVA 绑固定模板和输出路径。概念可借，技能不能直接搬。
- **无测试设计内容**：anthropics/skills 只有 webapp-testing（浏览器操作）；ComposioHQ/awesome-claude-skills 是链接目录（仅检索 README 的 testing 条目，未通读）。

## 4. 存疑与未查清

- ISTQB 官方 syllabus 未打开，技术分类来自二手博客与 context-engineering-kit 的引用，术语边界待核。
- BMAD 的 “testarch” 在 main、V6.12、V4 都未找到，只在 V4 找到 `bmad-core/tasks/test-design.md`；是否改名或移除不确定。
- Hypothesis 只读了定义段；生成器/收缩的细节转引自 pl-skills 的二手总结，未读 Hypothesis 文档正文。
- 覆盖率/变异得分作为反馈：只确认 agentic-qe 提到“测试要能杀死种子变异体”，未打开 mutation-testing 技能核对实现与语言支持。
- 错误推测（error guessing）在已打开来源中无系统讲法，未验证。
- Example Mapping 只读了 Cucumber 介绍页；Specification by Example 原书未读。
