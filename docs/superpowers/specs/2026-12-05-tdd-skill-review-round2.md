# tdd-playbook 方案二轮审核与结构建议（2026-12-05）

> 审核范围：`research-test-design.md`、`research-oss-tdd-skills.md`、`2026-12-05-tdd-skill-design.md` 及 plan 中的用户拍板（D1/D3/D4/D5/D6）。本文只出审核结论与修订建议，不改 spec/plan。

## A. 两份调研审核与两处分歧裁定

### 1. 用例设计调研（`research-test-design.md`）
- **可靠可采纳**：8 项经典用例设计技术（等价类、边界值、判定表、状态迁移、场景法、性质测试、两两组合、Example Mapping）均属公开通用方法且语言无关；`design-testing-strategy`（已抽查 758 行）的决策门思路和 `microsoft/testfx`（已抽查 383 行）“每条路径独立断言、禁止参数化 happy path 顶替”可执行度高。
- **存疑/不值得吸收**：① ISTQB 官方 syllabus 与 Hypothesis 正文未直接打开，落地时仅采纳业界无争议的通用定义，不引用细粒度条文；② `FEW HICCUPPS` / `SFDIPOT` / `test tours` 属人工探索式 QA 框架、BMAD V4 属文档流水线、`pypict`/LCOV/固定目录属工具绑定，均不吸收；③ “错误推测”无系统来源，不单列技术。

### 2. 开源 TDD 技能普查（`research-oss-tdd-skills.md`）
- **可靠可采纳**：quill 抽查的 3 份核心来源高度扎实——`mattpocock/skills`（先确认 seam + 抓/漏分析、垂直切片、边界 mock）、`anthropics/claude-plugins-official` 的 `test-engineer`（遗留特征测试 6 步法）、`rohitg00/pro-workflow`（红在断言上、测试难写 = 设计信号、spike/纯 UI 例外）；另有 `plinth`（test list + 收尾报风险）、`lattice`（preservation boundaries + 结构/行为分离）与时间/异步确定性（无 sleep/fake timers）具通用迁移价值。
- **存疑/不值得吸收**：① `stagentic` 仅 5 star 且为模型纠偏文档，“同类型失败 stub”未实测验证，不作硬规则；② `wshobson`、`shipyard`、`cc-sdd`、`superplan` 大量属于特定插件/多 agent 脚手架，剥离后仅留“先发现仓库验证命令”；③ `TDD as if you meant it` 与 TPP 未读原文，本轮不吸收。

### 3. 两处关键分歧裁定
1. **`mattpocock` 将 refactor 移出红绿循环归到 review vs 本方案“红-绿-重构”三步**：
   - **裁定：保留“红 → 绿 → 重构”三步主循环，以“两层重构”调和分歧**。
   - **理由与做法**：彻底移出循环内重构会让经典学派失去“绿后消重、逐步浮现设计”的短反馈优势；但 `mattpocock` 担忧“边写新行为边大改结构导致失控”同样成立。调和为：① **循环内微重构**（每次绿灯后快速自查，只做局部命名/消重/提取方法，已干净则零开销跳过）；② **跨切片结构重构**（跨模块调整、重构到模式、大粒度转小粒度，留到一组垂直切片完成后的收尾/review 阶段独立进行，严格不与新增行为混合）。
2. **课程自创词换通用说法后，TDD-4 机检关键词如何改写**：
   - **裁定：将自创词（`功能上下文`、`驱动极限`）迁入 TDD-2 禁项防倒流，TDD-4 改为“按能力概念组（OR 匹配）”机检**。
   - **做法**：不再绑定单一课程词，而是校验每个方法论能力是否以业界通用术语出现——如边界拆分检 `公共边界|seam`，粒界控制检 `先拆解再驱动|内部复杂.*先拆`，配合其余核心能力组（铁律、两道验证门、垂直切片、测试诚实性、黑盒/性质用例设计、特征测试、双学派、两层重构、全量套件回归），既彻底脱敏又锁死方法不丢。

## B. 建议吸收清单（合并去重）

> 注：本表留档可列仓库名；写进 `tdd-playbook/` 时遵守 D3 出处规则——公开书/方法可标出处，GitHub 仓库与作者名不写入技能（仅 `superpowers/test-driven-development` 例外）。

| 要点（脱敏通用表达） | 来源类型 | 落点文档 | 现有方案覆盖 |
|---|---|---|---|
| TDD 铁律带后果（先写实现就删掉重来）+ 两道强制验证门（验红/验绿） | 课程 + GitHub 技能（superpowers） | `SKILL.md`、`discipline.md` | 部分（缺后果与双门） |
| 绿灯只写最小实现 + 展示/核实每次红绿转换 | 课程 + GitHub 技能（superpowers、pro-workflow） | `SKILL.md`、`discipline.md` | 部分 |
| 垂直切片（一次一条 seam/一测一实现，禁横切批量写测） | GitHub 技能（mattpocock） | `SKILL.md`、`discipline.md` | 未覆盖 |
| 反借口表、踩线红旗、卡住止损、测试难写 = 设计信号、spike/纯 UI 例外 | 课程 + GitHub 技能（superpowers、pro-workflow） | `discipline.md` | 部分 |
| 完成前核对清单：跑全量项目套件 + 如实报告失败/跳过/遗留风险 | GitHub 技能（superpowers、plinth） | `SKILL.md`、`discipline.md` | 部分（缺风险报告） |
| 需求 → 可验证功能点 → 先确认 seam（各写“抓什么/漏什么”）→ test list 请人确认 | 课程 + GitHub 技能（mfranzon、mattpocock、plinth） | `tasking.md` | 部分（缺抓/漏与 test list） |
| 测试只驱动当前单元外在契约，内部复杂逻辑先拆解再驱动 | 课程（通用化改写） | `tasking.md` | 已覆盖（须换词） |
| 8 项用例设计技术（EP/BVA/判定表/状态迁移/场景法/性质测试/两两组合/Example Mapping）+ 选技决策表 + 风险排序 | 公开方法（ISTQB/Cucumber/Hypothesis）+ GitHub 技能（context-engineering-kit、testfx） | `test-design.md` | 未覆盖 |
| 遗留代码特征测试（旧实现即 oracle、字面量输入输出、全分支、双跑、禁 skip、主动破坏验红） | GitHub 技能（anthropics/test-engineer） | `test-design.md` | 未覆盖 |
| AAA ↔ 测试四阶段（初始化/执行/验证/复原）+ 状态验证优先 + 活规格命名 + 一次一件事 | 课程 + 公开方法（Kent Beck、AAA）+ GitHub 技能（mattpocock） | `test-strategy.md` | 已覆盖 |
| 测试诚实性（先说能抓什么错、期望手算、拒变更探测器、变异自查、红必须在断言上） | GitHub 技能（superpowers、pro-workflow） | `test-strategy.md` | 未覆盖 |
| 时间与异步确定性（fake timers、无 sleep、无外部网络、真机行为归端到端） | GitHub 技能（NativeScript、PostHog、mattpocock） | `test-strategy.md` | 未覆盖 |
| 大粒度测试在结构清晰后重构为等效小粒度测试 | 课程 | `test-strategy.md` | 已覆盖 |
| 经典（真实协作者/状态验证/三角测量）vs 伦敦（外向内双循环/交互验证）决策表 | 课程 + 公开方法（Kent Beck、GOOS） | `schools.md` | 已覆盖 |
| 5 类替身边界（Dummy/Stub/Fake/Spy/Mock）+ mock 纪律（仅系统边界、不 mock 自有模块、查询优先 stub） | 公开方法（Test Doubles）+ GitHub 技能（superpowers、mattpocock、dot-skills） | `schools.md` | 部分（缺边界细则） |
| 两层重构（循环内微重构 + 跨切片结构重构）+ 行为与结构变更分离（preservation boundaries） | 课程 + 公开方法（Kent Beck、Tidy First）+ GitHub 技能（mattpocock、lattice） | `refactoring.md` | 部分（缺两层与边界） |
| 四类原子重构（提取/内联方法、引入参数/字段）+ 重构到模式与克制原则 | 课程 + 公开方法（Refactoring to Patterns） | `refactoring.md` | 已覆盖 |

- **明确不吸收及原因**：① `FEW HICCUPPS`/`SFDIPOT`/`test tours`（人工探索式 QA 框架，非可执行测试）；② BMAD V4 `test-design`（独立文档流水线，脱离红绿循环）；③ `pypict`/LCOV/aqe CLI/固定模板路径（工具与格式绑定，违背语言无关）；④ `shipyard`/`cc-sdd`/`wshobson` 插件化多 agent 脚手架与 `tdd="true"` 标记（与具体编排插件耦合）；⑤ `stagentic` 同类型失败 stub 硬规则（5 star 未验证）；⑥ `TDD as if you meant it`、TPP、错误推测（未读原文或无系统来源）；⑦ `mattpocock` 将重构彻底移出红绿循环（破坏短反馈，已按两层重构调和）。

## C. 结构方案比较与推荐

| 方案 | 组成 | 优点 | 缺点 |
|---|---|---|---|
| **1+5** | 入口 + tasking / test-design / test-strategy / schools / refactoring（纪律塞进入口，诚实性并入 strategy） | 文件最少、路由最短 | `SKILL.md` 被铁律/反借口/踩线/核对清单撑破 220+ 行，违背渐进披露 |
| **1+6（推荐）** | 入口 + `discipline` / `tasking` / `test-design` / `test-strategy`（含诚实性与确定性）/ `schools` / `refactoring` | 入口精炼（≤170 行）；6 份参考职责零重叠；写测试时策略与诚实性一次读全不拆裂 | 比 1+4 多 2 份文档，需要入口路由表清晰 |
| **1+7** | 在 1+6 上把 `test-honesty` 单独拆出 | 单文件极薄（≤90 行） | “写好测试”与“测试诚实性”每次写测总同时需要，拆两份易漏读且路由繁琐 |

**推荐 `1+6`（`tdd-playbook/`，`description` 英文、正文中文、课程自创词全清、语言无关可机检）**：
1. **`tdd-playbook/SKILL.md`（≤ 170 行）**：英文 `description`（含自包含定位与 `superpowers/test-driven-development` 二选一说明）；第 0 步探测项目测试约定；核心流程（确认 seams/任务 → 选学派 → 垂直切片红/绿/微重构循环 → 全量回归与收尾重构）；铁律带后果与两道强制验证门；6 份参考文档路由表。*加载时机*：技能触发即加载。
2. **`references/discipline.md`（≤ 100 行）**：垂直切片规则、反借口表、踩线红旗、测试难写 = 设计信号、卡住止损与例外（spike/纯 UI）、完成前核对清单（全量套件 + 风险/跳过报告）。*加载时机*：遇到阻力、想跳过测试、卡住或收尾验收时。
3. **`references/tasking.md`（≤ 100 行）**：需求 → 可验证功能点 → 先确认 seams（抓/漏各一行）→ 拆可测试增量与维护 test list（动手前请人确认）→ 先拆解再驱动（测试只驱动外在契约）。*加载时机*：写第一个测试前。
4. **`references/test-design.md`（≤ 110 行）**：8 项用例设计技术与“需求形态 → 选技”决策表、风险排序，以及遗留代码特征测试（characterization）6 步法。*加载时机*：设计具体测试输入或改造无测试遗留代码时。
5. **`references/test-strategy.md`（≤ 110 行）**：AAA ↔ 测试四阶段、状态验证优先、公共边界与活规格命名、测试诚实性（先说能抓什么错/手算期望/拒变更探测器/变异自查/红在断言上）、时间/异步确定性、大粒度转小粒度。*加载时机*：编写或审查测试断言时。
6. **`references/schools.md`（≤ 100 行）**：经典 vs 伦敦学派二维决策表（含三角测量与外向内双循环）、5 类测试替身边界、mock 纪律（仅系统边界、不 mock 自有模块、查询优先 stub）。*加载时机*：多协作者交互或决定是否引入替身时。
7. **`references/refactoring.md`（≤ 100 行）**：两层重构（循环内微重构 vs 跨切片结构重构）、行为与结构变更分离（preservation boundaries）、四类原子重构、重构到模式与克制原则、绿灯即刻回归。*加载时机*：绿灯后清理代码或跨切片结构重构时。

## D. `spec` 改动清单与验收标准调整

### 1. `2026-12-05-tdd-skill-design.md` 逐节改动
- **标题与状态头（小）**：技能名由 `tdd` 改为 `tdd-playbook`，标注已按用户拍板更新。
- **第 1 节 定位与命名（中）**：目录/名称改为 `tdd-playbook/`；定位改为“可独立使用的完整 TDD 技能”，与 `superpowers/test-driven-development` 关系由“互补配合”改为“自包含、二选一”；补充文档语言约定（`description` 英文、正文中文）。
- **第 2 节 技能结构（大）**：由 `1+4` 升级为 `1+6`（按上文 C 节写入 7 份文档职责、行数上限与加载时机），全节清除“功能上下文”“驱动极限”等课程自创词。
- **第 2.5 节 吸收来源（中）**：合并两份调研与 `superpowers` 8 条精华，按 D3 出处规则区分“公开书/方法（可写入技能）”与“GitHub 技能（仅本方案留档，不写入技能）”，并附“不吸收项”。
- **第 3 节 脱敏保证（中）**：禁项新增课程自创词（`功能上下文`、`驱动极限`）及本次调研涉及的 GitHub 仓库/作者名（`NeoLabHQ`、`omkamal`、`rainoftime`、`proffesor-for-testing`、`rohitg00`、`jabrena`、`techygarg`、`wshobson`、`pproenca`、`gotalab`、`lgbarn`、`stagentic` 等）；明列出处白名单（公开书籍/方法名及 `superpowers/test-driven-development`）。
- **第 4 节 语言无关（小）**：补充“纯抽象、不附带任何语言示例集”及“不绑定 PICT/LCOV/特定框架 CLI”。
- **第 5 节 验收标准（大）**：按下方 TDD-1～TDD-6 同步改写。
- **风险与不做（小）**：补“1+6 防漏读（靠入口路由表）”风险对策；“不做”明确不收探索式 QA、不收插件脚手架、不附语言示例集。

### 2. 验收标准 TDD-1 ～ TDD-6 调整
1. **TDD-1（结构、命名与语言）**：目录与 `name` 改为 `tdd-playbook`，测试路径改为 `tests/tdd_playbook/test_skill.py`；检查 `1+6` 共 7 份文件存在且满足新行数上限（`SKILL.md` ≤ 170，6 份参考各 ≤ 100–110）；`description` 为英文、引号包裹、≤ 1024 字符且声明自包含；正文为中文；不改其它技能目录维持 G2 一次性 `git diff` 核对。
2. **TDD-2（脱敏与出处禁项）**：扫描第 3 节扩展后的全量禁项（含 `功能上下文`、`驱动极限` 及全部非白名单 GitHub 仓库/作者名，`\bArgs\b` 区分大小写，其余不区分）必须 0 命中。
3. **TDD-3（语言无关）**：保持禁带语言标识代码围栏与具体框架/命令词，追加禁工具绑定词（`PICT`/`pypict`/`LCOV`/`aqe`），保留第 0 步探测与 `<项目测试命令>` 占位检查。
4. **TDD-4（完整方法论与自包含分工）**：以通用概念组（OR 匹配）校验全部必含能力——铁律带后果、两道验证门、垂直切片、公共边界/seam、先拆解再驱动、8 项用例设计（至少含等价类/边界值/判定表/状态迁移/性质测试）、遗留特征测试、AAA/四阶段与状态验证、测试诚实性、双学派与 5 类替身/边界 mock、两层重构与重构到模式、全量套件回归与风险报告；并校验 `description` 明确自包含定位及与 `superpowers/test-driven-development` 的关系。
5. **TDD-5（根文档同步）**：根 `README.md` / `README.zh.md` 的 `Development workflow` / `开发流程` 新增 `tdd-playbook` 行，分类计数与总计数（64 → 65）中英自洽，同步 `CHANGELOG.md`（无外部前置依赖，不动 `INSTALL.md`）。
6. **TDD-6（人工终审）**：通读全部 7 份文档，核验无隐性课程改写痕迹、出处守 D3 规则、两层重构口径一致、无语言绑定且可直接指导真实项目。
