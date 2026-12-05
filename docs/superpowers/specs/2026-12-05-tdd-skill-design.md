# tdd-playbook 设计：语言无关、通用、脱敏的完整 TDD 技能

> 状态：**按用户拍板修订（待最终确认后拆卡实施）**（2026-12-05）。本文件含最终修订后的方案与验收标准；吸收明细与两份调研见 `2026-12-05-tdd-skill-review-round2.md`、`2026-12-05-tdd-skill-research-test-design.md`、`2026-12-05-tdd-skill-research-oss-tdd-skills.md`。
> 硬约束：语言无关、纯抽象、课程内容脱敏、开源参考实名列于来源页。

## 方案与验收标准

### 1. 技能定位、命名与文档语言

- **目录与技能名**：新建顶层纯文档技能 `tdd-playbook/`（`name: tdd-playbook`，零脚本、零第三方依赖）。
- **定位**：**可独立使用的完整、语言无关 TDD 技能**。融合课程通用方法论、`superpowers/test-driven-development` 8 条执行精华、经典用例设计技术及开源 TDD 实践；覆盖“任务分解 → 用例设计 → 测试结构与诚实性 → 双学派与边界替身 → 垂直切片红绿微重构 → 跨切片结构重构”全链路。
- **与 `superpowers/test-driven-development` 的关系**：本技能自包含，用户与模型**二选一**即可，无需叠加调用；入口 `description` 需明示独立可用性及与对方的关系，避免双装时抢触发。
- **文档语言**：frontmatter 的 `description` 用**英文**（与同仓技能同语种便于路由且省字符），正文一律用**中文**（核心业界术语可括号附英文原词）。

### 2. 技能结构（1 入口 + 7 份工作流参考 + 1 份来源页）

| 文件 | 行数上限 | 职责与必含要点 | 加载时机 |
|---|---|---|---|
| `SKILL.md` | ≤ 170 | 英文 `description`（含自包含定位与二选一说明）与 `compatibility`；第 0 步探测项目既有测试约定、术语表与架构决策记录（测试命名与接口用词与之对齐）；主流程（确认公共边界与测试清单 → 选学派 → 垂直切片红/绿/循环内微重构 → 全量回归与跨切片结构重构）；TDD 铁律带后果（先写实现就删掉重来）、验红/验绿两道强制验证门、“写不出测试即未理解需求”；7 份工作流参考路由表与 `sources.md` 索引 | 技能触发即加载 |
| `references/discipline.md` | ≤ 100 | 垂直切片（禁横切批量写测）、绿灯最小实现与核实每次红绿转换；反借口清单与踩线信号；测试难写是设计信号；修 bug 先写复现失败测试；不稳定测试立即修复；适用范围与例外（一次性原型、生成代码、配置文件、探索性 spike/纯布局 UI 需先问人）；卡住止损与完成前核对清单（全量项目套件回归 + 如实报告失败/跳过/遗留风险） | 遇阻、想跳过、修 bug、卡住或收尾自检 |
| `references/tasking.md` | ≤ 90 | 需求 → 可验证功能点 → 先确认公共边界（`seam`，每条写清“能抓什么/漏什么”）→ 拆可测试增量、维护测试清单并在编码前请用户确认；**先拆解再驱动**（测试只驱动当前单元外在契约，内部复杂逻辑先拆子单元再驱动） | 写第一个测试前 |
| `references/test-design.md` | ≤ 110 | 8 项用例设计技术（等价类划分、边界值分析、判定表、状态迁移、场景法、基于性质的测试、两两组合、Example Mapping）与选技决策表、风险排序；每条状态/边界/错误路径单独断言（不用一条参数化正常路径顶替）；无测试遗留代码的**特征测试** 6 步法（旧实现即 oracle、字面量输入输出、全分支覆盖、新旧双跑、跑不了算失败不算跳过、主动破坏证明会红） | 设计测试输入或改造遗留代码时 |
| `references/test-strategy.md` | ≤ 90 | 测试四阶段（初始化 → 执行 → 验证结果 → 复原）与 Arrange-Act-Assert（AAA）的对应关系（验证结果是核心）；状态验证优先（对“做什么”敏感而非“怎么做”）；只在公共边界测试；活规格命名（好测试即规格说明）与一次只测一件事 | 构思测试结构与命名时 |
| `references/test-honesty.md` | ≤ 90 | 写测试前先说出能抓什么错；期望值独立手算推导；红必须红在断言上（先修 setup/编译错误）；拒绝变更探测器；变异自查；测行为不测文本；测自己在公共边界上的契约、不测上游框架；只写能抓到真实破坏的测试、琐碎代码不配测试 | 起草或审查测试断言时 |
| `references/schools.md` | ≤ 110 | 经典学派（真实协作者、状态验证、三角测量）vs 伦敦学派（自外向内端到端双循环、交互验证、测试替身）二维决策表；Dummy/Stub/Fake/Spy/Mock 五类替身边界；mock 纪律（仅在系统边界、不 mock 自有模块、查询优先 stub）；时间与异步确定性（假时钟、无 sleep、无外部网络、真机行为归端到端） | 多协作者、时间/异步边界或决定是否用替身时 |
| `references/refactoring.md` | ≤ 100 | **两层重构**（保留红/绿/重构三步）：循环内微重构（每次绿灯后局部消重/命名/提取，已干净即跳过）+ 跨切片结构重构（一组切片完成后跨模块调整、重构到模式、大粒度测试拆小）；行为变更与结构变更分离（先定行为保持边界）；四类原子重构（提取方法、内联方法、引入参数、引入字段）；重构到模式与克制原则；每次重构即刻全量回归 | 绿灯后清理代码或收尾做结构重构时 |
| `references/sources.md` | ≤ 80 | **来源页**（不计入工作流参考文档）：集中列出所有参考过的开源项目（仓库名 + 借用了什么方法）与公开出版书籍/行业方法出处；严禁出现课程任何标识 | 溯源或审阅时查阅 |

### 3. 吸收范围与出处规则

- **吸收清单**：按 `2026-12-05-tdd-skill-review-round2.md` B 节的 17 项核心方法，叠加 plan「quill 复核意见」6 点补漏（每条路径独立断言、测试诚实性 3 条、术语表/ADR 对齐、修 bug/例外/不稳定测试、位置微调、术语定死）。
- **明确不吸收**：人工探索式测试框架（FEW HICCUPPS/SFDIPOT/test tours）、BMAD 文档流水线、工具/格式绑定技能（pypict CLI/LCOV/aqe/固定模板）、多 agent 插件脚手架、未读原文或未验证规则（TDD as if you meant it、TPP、stagentic 同类型失败 stub）、无系统来源的“错误推测”，以及彻底移出循环内重构的做法。
- **出处规则**：参考过的开源项目**必须在 `references/sources.md` 实名列出**（仓库名 + 借用内容）；公开出版书籍与行业方法（Kent Beck、GOOS、AAA、Test Doubles、ISTQB、Example Mapping、Property-Based Testing、Tidy First、Refactoring to Patterns）可在正文与来源页标出处；`SKILL.md` 仅在说明定位关系时提及 `superpowers/test-driven-development`。

### 4. 脱敏保证与语言无关机制

- **课程脱敏硬禁项**（`tdd-playbook/` 全目录含 `sources.md` 正则扫描必须 0 命中；开源 GitHub 仓库名不再禁用）：
  - 课程与讲师标识：`徐昊`、`70讲`、`极客时间`、`极客邦`、`geektime`、`geekbang`、`TDD项目实战`（不区分大小写）；
  - 课程项目与专有类名：`DI_Container`、`di-container`、`RESTful_API`、`restful-api`、`ContextConfig`、`InjectionProvider`、`ResourceRouter`（不区分大小写），以及**区分大小写**的独立 `\bArgs\b`；
  - 课程自创词：`功能上下文`、`驱动极限`（已全部替换为“公共边界 / `seam`”“先拆解再驱动”）。
- **纯抽象示例规范**：仅用自然语言契约、表格或无语言伪代码，场景限于极简中性例子（计算订单总价与折扣、解析并校验输入文本、按上限重试失败操作、状态流转校验），不附带任何编程语言示例集。
- **语言无关落实**：第 0 步先探测并遵循目标项目既有测试框架、断言风格、运行命令与术语表/ADR（空仓库未定技术栈时先问用户）；禁用带语言标识的代码围栏（`python`/`java`/`typescript`/`javascript`/`go`/`rust`/`csharp`/`cpp`/`ruby` 等）；工作流文档不绑定具体框架、命令或工具词（`JUnit`/`Mockito`/`pytest`/`Jest`/`Vitest`/`Mocha`/`RSpec`/`npm test`/`mvn test`/`gradle test`/`cargo test`/`PICT`/`pypict`/`LCOV`/`aqe`），统一以 `<项目测试命令>` 占位。

### 5. 验收标准

1. **TDD-1 结构、命名与语言（机检）**：`tdd-playbook/SKILL.md` + 7 份工作流参考 + `references/sources.md` 共 9 份文件齐全，逐份满足第 2 节行数上限；frontmatter 合法、`name == "tdd-playbook"`、`description` 为英文且引号包裹、≤ 1024 字符（I1/I2）、声明 `compatibility`；正文为中文（不含其它技能改动由 G2 一次性核对 `git diff --name-only origin/main..HEAD` 并记入执行记录，不写入常驻单测）。
2. **TDD-2 课程脱敏零命中（机检）**：`tdd-playbook/` 全目录扫描第 4 节全部课程禁项（含课程标识、项目/类名、自创词；`\bArgs\b` 区分大小写，其余不区分）命中数为 0（`\bArgs\b` 的边界按 ASCII 字符判断，避免紧贴汉字时漏匹配）；`references/sources.md` 非空且列出所参考开源项目与借用说明。
3. **TDD-3 语言无关硬约束（机检）**：`tdd-playbook/` 全目录无带语言标识代码围栏；`SKILL.md` 及 7 份工作流参考不含第 4 节全部框架/命令/工具绑定词（`sources.md` 因须列仓库名豁免工具词扫描），且包含“探测并遵循项目既有测试约定”与 `<项目测试命令>` 占位。
4. **TDD-4 完整方法论与固定术语（机检）**：`tdd-playbook/` 覆盖全部必含能力，并锁定以下唯一中文术语写法供机检精确匹配（泛用词按短语匹配，如 `复现…失败测试`、`全量…回归`）：
   - 入口与纪律：`TDD 铁律`、`验红`、`验绿`、`垂直切片`、`最小实现`、`反借口`、`复现`、`全量`；
   - 拆解与用例：`公共边界`（及 `seam`）、`测试清单`、`先拆解再驱动`、`等价类划分`、`边界值分析`、`判定表`、`状态迁移`、`场景法`、`基于性质的测试`、`两两组合`、`Example Mapping`、`特征测试`；
   - 结构与诚实性：`测试四阶段`、`Arrange-Act-Assert`、`状态验证`、`活规格`、`测试诚实性`、`变更探测器`、`变异自查`、`测行为不测文本`；
   - 学派与重构：`经典学派`、`伦敦学派`、`三角测量`、`Dummy`、`Stub`、`Fake`、`Spy`、`Mock`、`假时钟`、`循环内微重构`、`跨切片结构重构`、`行为保持边界`、`提取方法`、`内联方法`、`引入参数`、`引入字段`、`重构到模式`、`大粒度测试拆小`；
   - 触发分工：`SKILL.md` 英文 `description` 明示自包含（`standalone` 或 `self-contained`）及与 `superpowers/test-driven-development` 的关系。
5. **TDD-5 根文档同步（机检）**：根 `README.md` / `README.zh.md` 的 `Development workflow` / `开发流程` 新增 `tdd-playbook` 行，分类计数与总计数（64 → 65）中英自洽；按 `AGENTS.md` 同步更新 `CHANGELOG.md`（无外部运行前置依赖，不动 `INSTALL.md`）。
   - 统一机检命令：`cd /Users/spoon/Code/.worktrees/skill-vault-tdd && python3 -m unittest tests/tdd_playbook/test_skill.py -v`（覆盖 TDD-1 ～ TDD-5）。
6. **TDD-6 脱敏、出处与可读性终审（人工）**：通读全部 9 份文档，确认无隐性课程示例改写痕迹、开源参考均实名归档于 `sources.md`、两层重构口径一致、无语言绑定、路由清晰可直接指导真实项目。

### 风险与不做

- **风险**：1+7 文档数较多，执行时可能漏读某份参考——在 `SKILL.md` 提供按场景触发的显式路由表（写前读 `tasking`/`test-design`，写测读 `test-strategy`/`test-honesty`，遇替身读 `schools`，绿后读 `refactoring`，遇阻或收尾读 `discipline`）。
- **不做**：不写语言脚本或模板生成器；不附带具体语言示例集；不收人工探索式 QA 框架与插件脚手架；不改 `superpowers/test-driven-development/` 或 `hao/`。
