---
name: tdd-playbook
description: "Standalone, language-agnostic test-driven development playbook. Use when implementing a feature or fixing a bug test-first; designing test cases; deciding whether or where to use test doubles; refactoring while the suite is green; or bringing legacy code without tests under test. It is self-contained and an alternative to superpowers/test-driven-development, not an add-on; no specific language, test framework, or tooling is required."
compatibility: "No dependency on a specific programming language, test framework, or tooling; any project that can run its own tests can use it."
license: MIT
---

# tdd-playbook

独立、语言无关的 TDD 工作流。它不绑定语言、测试框架或命令；运行测试一律用 `<项目测试命令>` 表示。

## 何时使用

- 新功能、行为变更、修 bug、重构。
- 需要把需求拆成可验证增量，或测试难以落笔、想先确认公共边界时。
- 不适用：一次性原型、生成代码、配置文件、探索性 spike、纯布局 UI。以上例外必须先问人，同意后才可跳过，并在报告里写明。

## 第 0 步：探测并遵循项目既有测试约定

- 先读项目说明、术语表与架构决策记录（ADR），让测试命名与接口用词和项目保持一致。
- **探测并遵循项目既有测试约定**：测试目录、命名风格、断言风格、运行入口与既有测试数据。
- 运行测试统一用 `<项目测试命令>`；不要猜命令，也不要替项目引入新框架。
- 空仓库尚未确定技术栈时，先问用户；不要替用户选语言或框架。

## 主流程

1. **确认公共边界与测试清单**：先把需求拆成可验证功能点，列出公共边界（`seam`），每条写清“能抓什么、漏什么”；测试清单在编码前请用户确认。先拆解再驱动。详见 `references/tasking.md`。
2. **选学派**：默认经典学派；跨进程、时间、随机、外部服务等边界再决定是否使用测试替身。详见 `references/schools.md`。
3. **垂直切片**：红 → 绿 → 循环内微重构，再做下一个切片。一次只走一条公共边界、一个测试、一个最小实现；禁止横切批量写测。写测试前按需读 `references/test-design.md`、`references/test-strategy.md`、`references/test-honesty.md`。
4. **全量回归与跨切片结构重构**：一组切片完成后跑全量回归；行为不变的前提下再做跨切片结构重构。详见 `references/refactoring.md`。

**按场景走**：新功能或修 bug 按第 1 到第 4 步走。没有测试的遗留代码先读 `references/test-design.md` 的特征测试六步，把现有行为锁住，再进第 1 到第 4 步。已有全绿代码要先整理结构时，先读 `references/refactoring.md`，重构完成后再加新行为。

## TDD 铁律

**没有失败的测试，不写生产代码。** 先写了实现？删掉重来：不要保留作参考，不要边写测试边改旧实现，也不要只看一眼再“重写”。

两道强制验证门，缺一不可：

- **验红**：先运行测试，确认它因行为缺失而失败，而不是编译、导入或初始化错误。测试没红过，就不知道它测的是不是对的东西。
- **验绿**：实现后运行同一测试确认通过；再跑相关测试，确认没有破坏既有行为。

写不出测试，说明还没理解需求。回到需求、功能点与公共边界，不要先写实现。

## 日常纪律（摘要）

- 绿灯只写最小实现，不为下一个测试预写抽象。
- 每次红绿转换都要如实展示：给出测试命令、通过数、失败数、错误数和失败测试的名字，足以让人核实即可，不必贴全部输出。
- 反借口清单与踩线信号见 `references/discipline.md`；想跳过、卡住、修 bug 或收尾时先读它。
- 测试难写是设计信号，不是写测试的技巧问题。
- 不稳定测试立即修复；不要重跑碰运气、跳过或放宽断言。

## 按场景加载参考

| 场景 | 先读 |
|---|---|
| 写第一个测试前拆需求、确认公共边界与测试清单 | `references/tasking.md` |
| 设计输入、边界、状态与遗留代码特征测试 | `references/test-design.md` |
| 构思测试结构、命名、断言与测试诚实性 | `references/test-strategy.md`、`references/test-honesty.md` |
| 多协作者、时间/异步边界、选择测试替身 | `references/schools.md` |
| 绿灯后清理、跨切片结构重构 | `references/refactoring.md` |
| 遇阻、想跳过、修 bug、卡住、完成前核对 | `references/discipline.md` |
| 查看开源参考与出处 | `references/sources.md` |

**最小阅读路径**：小任务（单个纯函数或小模块）读 `references/tasking.md` 与 `references/test-design.md`，写测试时读 `references/test-honesty.md`；有协作者、时间、随机或外部依赖时加 `references/schools.md`；改造遗留代码读 `references/test-design.md` 的特征测试；以重构为主读 `references/refactoring.md`。切片大小：一个切片推进一条规则；规则用 `references/test-design.md` 的用例设计技术列出来，具体粒度见 `references/discipline.md`。

## 完成前核对

- 跑全量回归，不是只跑新测试。
- 如实报告失败、跳过与遗留风险，不用“应该没问题”代替结果。
- 结构变更与行为变更分开；行为保持边界已写清。
- 交付前再读一遍测试清单，确认没有为了变绿而放宽断言。
