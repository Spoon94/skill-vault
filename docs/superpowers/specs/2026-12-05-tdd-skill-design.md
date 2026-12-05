# TDD skill 设计：语言无关、通用、脱敏的测试驱动开发技能

> 状态：**方案评审中，未实施**（2026-12-05）。本文件只含 orion 的方案与验收标准，供用户审核；批准后再拆卡实施。
> 硬约束：语言无关、通用、脱敏（不出现课程具体内容）。

## 方案与验收标准

### 1. 技能定位与命名

- **目录与技能名**：新建顶层技能 `tdd/`（`name: tdd`，纯文档、零脚本、零第三方依赖）。
- **定位**：**语言无关、通用的系统化 TDD 方法论技能**，用于指导任何技术栈项目按测试驱动方式拆任务、定边界、选学派、写验证与安全重构。
- **与 `superpowers/test-driven-development` 的区分**：
  - `superpowers/test-driven-development` 偏**流程纪律**（铁律、红/绿/重构节奏、反借口清单，示例偏 TypeScript/npm）；
  - `tdd` 偏**系统方法论与工程决策**——除铁律与红绿重构外，完整提供任务分解法、公共边界（seam）与驱动极限、状态验证策略、经典/伦敦双学派选型、微重构与重构到模式、测试粒度演进，且全程语言无关。二者互补不冲突（防跳过测试的强纪律可配合前者，系统拆解与测试设计用本技能）。

### 2. 技能结构（渐进披露：1 入口 + 4 份高内聚参考文档）

- **`tdd/SKILL.md`（≤ 160 行）**：主工作流入口。含合规 frontmatter（`name: tdd`、引号包裹 `description` ≤ 1024 字符且明确触发分工：任务分解/测试策略/学派选型/重构演进用本技能，逐步红绿纪律配合 `superpowers/test-driven-development`；`compatibility` 声明语言无关）、触发条件、与 `superpowers/test-driven-development` 的边界、项目测试约定探测步骤、核心端到端流程（先确认 seams 与任务清单 → 选学派 → 红/绿/重构循环，严格不混合新增行为与重构 → 全量回归与文档化复查）、铁律与“写不出测试 = 未理解需求”止损规则，以及按需加载 4 份 `references/` 的路由表。
- **`tdd/references/tasking.md`（≤ 90 行）**：**任务分解法 + 功能上下文与驱动极限**。需求 → 可验证功能点（里程碑）→ 先确认公共边界（seams/功能上下文），再拆为可测试任务增量并在编码前请用户确认；覆盖正常/边界/异常三类用例；明确驱动极限（测试只驱动当前单元外在契约，遇内部复杂逻辑先继续拆解再驱动）。
- **`tdd/references/test-strategy.md`（≤ 100 行）**：**测试策略与四阶段 + 测试粒度与文档化**。Arrange-Act-Assert（准备 → 执行 → 断言）与测试四阶段（初始化 → 执行 → 验证结果 → 复原）的对应关系（验证结果是核心）；状态验证优先（对“做什么”敏感而非“怎么做”，只在公共边界测试）；好测试即活规格文档（命名直述契约、一次只测一件事）；大粒度测试在结构清晰后重构为等效小粒度测试的时机与做法。
- **`tdd/references/schools.md`（≤ 90 行）**：**经典学派 vs 伦敦学派**。按“架构清晰度 × 协作者稳定性”给出对照决策表：经典学派用真实协作者、状态验证与三角测量（架构不明时先实现再重构提取架构）；伦敦学派采用自外向内端到端双循环 + 交互验证与测试替身（架构与职责清晰时按角色推进）；明确 Dummy/Stub/Fake/Spy/Mock 边界与防过度 mock 护栏。
- **`tdd/references/refactoring.md`（≤ 90 行）**：**重构方法与重构到模式**。绿灯保护下的原子重构清单（提取方法、内联方法、引入参数、引入字段、消除重复），严守“新增行为”与“重构”两步分离；“坏味道 → 模式”的重构到模式路径与克制原则（不为假设的未来引入模式）；小步重构后即刻重跑全量测试保绿。

### 2.5 吸收的开源内容（仅提炼通用方法，不复制原文）

| 来源 | 吸收的方法（脱敏提炼） | 落点文档 |
|---|---|---|
| Kent Beck《Test-Driven Development by Example》 | 红/绿/重构分步（不混合新增行为与重构）；测试对“做什么”敏感而非“怎么做”；一次只测一件事；三角测量 | `SKILL.md`、`test-strategy.md`、`schools.md`、`refactoring.md` |
| GOOS（Freeman & Pryce） | 伦敦学派自外向内端到端双循环、交互验证与测试替身；与经典学派（状态验证、三角测量）的适用场景对照 | `schools.md` |
| Arrange-Act-Assert（AAA）模式 | 准备 → 执行 → 断言自然结构，及其与测试四阶段（初始化 → 执行 → 验证 → 复原）的对应关系 | `test-strategy.md` |
| 测试替身模式（Test Doubles） | Dummy / Stub / Fake / Spy / Mock 五类替身边界，以及防过度 mock 锁死实现的护栏 | `schools.md` |
| GitHub 开源技能（`mfranzon/tdd`、`mattpocock/skills`、`superpowers/test-driven-development`） | 拆可测试增量并向用户确认；先确认 seams、只在公共边界测试、好测试即活规格；铁律与红绿重构节奏（`tdd/` 文档本身不含外部仓库名） | `SKILL.md`、`tasking.md`、`test-strategy.md` |

### 3. 脱敏保证（机检禁项 + 抽象示例规范）

- **硬禁项清单**（`tdd/` 全目录正则扫描必须 0 命中；除 `\bArgs\b` 单独区分大小写外，其余均不区分大小写）：
  - 课程与讲师标识：`徐昊`、`70讲`、`极客时间`、`geektime`、`TDD项目实战`；
  - 课程具体项目与专有类名：`DI_Container`、`di-container`、`RESTful_API`、`restful-api`、`ContextConfig`、`InjectionProvider`、`ResourceRouter`、以及区分大小写的独立 `\bArgs\b`（只拦大写开头项目/类名，避免误伤通用词 `args`）；
  - 外部参考作者/仓库名：`mfranzon`、`mattpocock`（仅吸收方法，不照搬原文或出处名）。
- **通用抽象示例规范**：全篇只用自然语言契约或无语言伪代码，示例限定在极简中性场景（如“计算订单总价与折扣”“解析并校验输入文本”“按上限重试失败操作”“状态流转校验”），严禁夹带课程原题、学员作业、具体框架 API 或特定行业业务。

### 4. 语言无关的落实机制

- **先探测、再遵循**：`SKILL.md` 将“探测项目既有测试约定”设为第 0 步——读取项目构建/配置文件、已有测试目录结构与命名习惯，直接沿用项目的语言、测试框架、断言风格与运行命令；空仓库未定技术栈时先问用户，不擅自指定。
- **零语言/框架绑定**：`tdd/` 中禁用带具体语言标识的代码围栏（`python`/`java`/`typescript`/`javascript`/`go`/`rust`/`csharp`/`cpp`/`ruby` 等），不推荐或写死具体测试工具与命令（`JUnit`/`Mockito`/`pytest`/`Jest`/`Vitest`/`Mocha`/`RSpec`/`npm test`/`mvn test`/`gradle test`/`cargo test`），统一用 `<项目测试命令>` 占位。

### 5. 验收标准

1. **TDD-1 结构与仓库不变式（机检）**：`tdd/SKILL.md`（≤ 160 行）与 4 份 `tdd/references/*.md`（各 ≤ 100 行）齐全；frontmatter 合法、`name == "tdd"`、`description` 加引号且 ≤ 1024 字符（I1/I2）、声明 `compatibility`（注：本 PR 不改其它技能目录由 G2 验收一次性核对 `git diff --name-only origin/main..HEAD` 并记入执行记录，不写入常驻单测）。
2. **TDD-2 脱敏禁项零命中（机检）**：`tdd/` 全目录扫描第 3 节全部禁项命中数为 0（`\bArgs\b` 区分大小写，其余不区分大小写）。
3. **TDD-3 语言无关约束（机检）**：`tdd/` 无带语言标识的代码围栏、无具体测试框架/运行命令绑定词，且包含“探测并遵循项目既有测试约定”与 `<项目测试命令>` 占位。
4. **TDD-4 核心方法论与触发分工（机检）**：`tdd/` 覆盖全部 10 项方法论要点（铁律、红绿重构、任务分解/功能点、测试四阶段、状态验证、功能上下文/驱动极限、经典/伦敦学派、四类微重构与重构到模式、大粒度转小粒度、写不出测试即未理解需求）以及与 `superpowers/test-driven-development` 的区分说明；且 `SKILL.md` 的 frontmatter `description` 明确体现触发分工（任务分解/测试策略/学派选型/重构演进）。
5. **TDD-5 根文档同步（机检）**：根 `README.md` / `README.zh.md` 的 `Development workflow` / `开发流程` 新增 `tdd` 行且分类计数与总计数（64 → 65）中英自洽；按 `AGENTS.md` 同步更新 `CHANGELOG.md`（`tdd` 无外部运行前置依赖，`INSTALL.md` 无需新增前置节）。
   - 统一机检命令：`cd /Users/spoon/Code/.worktrees/skill-vault-tdd && python3 -m unittest tests/tdd/test_skill.py -v`（覆盖 TDD-1 ～ TDD-5）。
6. **TDD-6 脱敏与可读性终审（人工）**：通读 5 份文档，确认无隐性课程示例改写痕迹、无特定业务耦合、结构渐进清晰、可直接用于任意语言项目。

### 风险与不做

- **风险**：纯抽象示例若过于空泛可能削弱指导力——通过“输入/行为/预期结果”三段式伪契约保证清晰度而不引入语言或课程依赖。
- **不做**：不写任何语言脚本或测试模板生成器；不修改 `superpowers/test-driven-development/` 或 `hao/`；不附带具体语言示例集。
