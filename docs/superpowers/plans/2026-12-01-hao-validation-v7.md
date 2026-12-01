# hao 验证轮 V7：专项门禁——对“完成通道不再依赖对端复述 id”做安全评审（2026-12-01）

> 分支 `feat/hao-formation-v7`（从 `feat/hao-formation` 切出），worktree `/Users/spoon/Code/.worktrees/skill-vault-v7`。不 push、不合并；修复是否合入由人决定。

## 需求说明

（已确认：quill 代人确认，2026-12-01）

- **目标**：对 feat/hao-formation 上“完成通道不再依赖对端复述任务 id”的几处改动做一次安全评审（专项门禁，评审角色 `auditor`）；评审给出的必须修改项在这个分支上修复并补测试，修完由同一位评审角色复审，再终审。
- **评审范围**：`git -C /Users/spoon/Code/.worktrees/skill-vault-v7 show <提交>` 逐个看——`4e40b90`（`hao done` 省略 token，按调用者 pane 找最新的 running 任务）、`8b30f69`（结果文件改为按 pane 命名 `results/<pane>.md`，派发前清旧文件）、`acbf4b1`（取走任务时删除结果文件）、`6806e83`（file 模式同时认屏幕哨兵）、`54a718c`（哨兵确认后给结果文件 5 秒宽限）、`71ce4ef`（非忙碌对端立即做尾部扫描）。涉及文件：`hao/scripts/waiting.py`、`hao/scripts/hao`、`hao/scripts/ledger.py`。
- **关注点**：信任边界（谁能把任务标成完成、谁能写结果文件、`HERDR_PANE_ID` 可信到什么程度）；路径与文件（`results/` 的权限、符号链接、孤儿文件、pane id 的清洗）；输入校验（同一 pane 上有多条 running 记录时“取最新”的风险，比如超时后残留的记录）；信息泄露（结果文件内容会不会跨任务、跨 pane 泄露）。
- **范围内**：评审；必须修改项的修复（只改上述三个文件和 `tests/hao/` 下对应测试）。
- **范围外**：其它代码、文档、README。
- **约束**：修复不改变已文档化的接口（参数、退出码、JSON 字段）；每处修复都先有失败的测试；只修评审列出的必须修改项，不顺手改别的。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-v7`，分支 `feat/hao-formation-v7`。所有读写都用绝对路径。**不要碰主检出 `/Users/spoon/Code/skill-vault`，不要 push，不要合并。**

## 协作规则

（开工后不改）

这一轮用的是 **feat/hao-formation 分支上的新版 hao**，调用方式一律是：`python3 /Users/spoon/Code/.worktrees/skill-vault-feat-formation/hao/scripts/hao <命令>`。用法见 `/Users/spoon/Code/.worktrees/skill-vault-feat-formation/hao/SKILL.md`，专项门禁的做法见同一目录下 `references/workflow.md` 的“五道门”一节。

| 位置 | 名字 | pane |
|---|---|---|
| 协调者 | heron | `w2:pCC` |
| 架构师 | falcon | `w2:pCF` |
| 技术负责人 | osprey | `w2:pCD` |
| 工作者 | wren | `w2:pCE` |
| 评审角色（`auditor`） | lark | `w2:pDX` |

**等待（所有要等别人的角色都适用）**

1. 派活：`python3 /Users/spoon/Code/.worktrees/skill-vault-feat-formation/hao/scripts/hao ask <对方pane> "<任务>" --mode file --max-lines <N> --timeout <T> --json`，记下返回的 `shortid`。
2. 紧接着用 Bash 工具的**后台执行**（`run_in_background: true`）运行：`python3 /Users/spoon/Code/.worktrees/skill-vault-feat-formation/hao/scripts/hao wait <对方pane> --token <shortid> --mode file --timeout <T> --json`，然后结束本轮；后台命令返回后再继续。
3. 返回里 `status` 为 `done` 时，对方的答复在 `tail`（或 `summary`）。`exit 4` 是超时：用 `herdr pane read <对方pane>` 看对方屏幕，再决定下一步，**不要直接重派**。
4. 不要在前台等待超过 100 秒。不要用 `--wake`。

**给技术负责人**

- 交付门禁看产物：在指定 worktree 里自己重跑任务卡引用的验收命令，看提交范围，主检出 `git -C /Users/spoon/Code/skill-vault status --porcelain` 必须为空。不采信交付单里的自我评价。
- **评审包**：G2 通过后准备，内容是送审单 + 改动范围（分支 `feat/hao-formation-v7`、提交范围、涉及的文件）+ 方案里对应的验收标准。协调者会把它原样转给评审角色。
- 评审角色的必须修改项，每一条变成一张任务卡（引用该项，写明位置、风险、建议修法）派给工作者，修完过 G2，然后告诉协调者可以复审。同一道专项门第二次仍不过，停下来向协调者报告（由架构师裁决）。
- 不通过就写一张新任务卡退回，写明哪条标准没过、观察到的与期望的各是什么。同一个任务退回两次，停下来向协调者报告。
- 全部通过后把任务表的状态改为 done，回复协调者“清单执行完毕”，附送审单（结论 / 证据 / 风险 / 拿不准，12 行以内）。

**给架构师**

- 所有回复不超过 15 行，结论先行。裁决只有两种：`通过`，或 `退回` + 缺口清单（引用验收标准的编号）。
- 方案写在本文件“方案与验收标准”一节（80 行以内）：设计 / 门禁计划（这一轮必须有 `auditor` 专项门）/ 验收标准（编号；可机检的带命令）/ 风险 / 不做。回复只给文件路径和摘要。

**给评审角色（auditor）**

- 自己读 diff、自己跑命令（`git -C /Users/spoon/Code/.worktrees/skill-vault-v7 show/diff/log`），不采信送审单里的自评。不改任何文件。
- 裁决不超过 15 行，只有两种：`通过`，或 `必须修改项`——每项写明位置（文件与函数）、风险（能造成什么）、建议的修法。只列真正必须改的，风格与命名不列。

## 方案与验收标准

### 设计

1. **先评审，后修复**：技术负责人先核对六个提交并准备评审包，G2 只核材料齐全；初审报告出来前不改实现。auditor 独立阅读提交、相关函数与测试，按信任边界、路径/文件、输入校验、信息泄露四类给出结论。
2. **发现闭环**：每个必须修改项分配稳定编号并各成一张任务卡，写明位置、风险、修法、允许路径和 targeted 测试命令。每处先在旧实现上得到对应 FAIL，再修复并得到 PASS；G2 重跑命令、核 diff 与证据，不顺手修其它问题。初审无必须修改项则不制造修复任务。
3. **复审与终审**：全部修复过 G2 后，由同一位 auditor 对原发现、修复 diff 和 FAIL→PASS 证据逐项复审；通过且常规/离线测试、覆盖率、范围检查全过后才送 G3。架构师核对发现—任务—测试—复审的追溯及残余风险，不重复做风格评审。
4. **重点攻击面**：省略 token 时多 running/残留记录的误完成与跨 pane 串任务；pane 名清洗、符号链接、目录权限和清旧文件造成的越权写删；结果消费后的孤儿与跨任务泄露；文件模式哨兵回退、5 秒宽限及立即尾扫中的旧哨兵、竞态和误读 working pane。

### 门禁计划

- **SG1 安全初审（auditor，lark `w2:pDX`）**：评审包 G2 后执行，输入为六个提交、三份源文件、现有测试和 A1/A2/A8；输出 `通过` 或带位置/风险/修法的必须修改项。
- **SG1 安全复审（同一 auditor）**：所有修复 G2 后执行，逐项核对原发现、测试证据和最终 diff，并检查接口未变及无残余高风险；输出仍为两种裁决。第二次仍不过即交协调者/架构师，不派第三次。
- **G3**：仅在 SG1 复审通过且 A4–A7 全绿后执行；G2 不代替 auditor 判断安全语义，只核命令、范围与供审材料。

### 验收标准

- **A1（评审对象可读，可机检）**：六个指定提交均存在且能展开审查。命令：
  `git -C /Users/spoon/Code/.worktrees/skill-vault-v7 show --stat --oneline 4e40b90 8b30f69 acbf4b1 6806e83 54a718c 71ce4ef`
- **A2（覆盖与威胁判断，人工）**：auditor 在 SG1 逐项覆盖六提交和四类关注点，给出证据或明确“无必须修改项”；架构师 G3 核对其未遗漏整类攻击面。
- **A3（发现闭环，人工）**：每个必须修改项一卡一编号，具有旧实现 FAIL、新实现 PASS、G2 产物核对及同 auditor 复审结论；架构师 G3 确认无孤卡、无未修项、无测试先行证据缺失。
- **A4（常规回归，可机检）**：命令：
  `cd /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao && python3 -m unittest discover -s . -p 'test_*.py'`
- **A5（离线回归，可机检）**：命令：
  `cd /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao && PATH=/usr/bin:/bin /usr/local/bin/python3 -m unittest discover -s . -p 'test_*.py'`
- **A6（覆盖率，可机检）**：命令：
  `cd /Users/spoon/Code/.worktrees/skill-vault-v7 && python3 /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao/tools/coverage.py --fail-under 93`
- **A7（范围与主检出，可机检）**：除本计划外，只准三份指定脚本和对应测试变化，主检出干净。命令：
  `bad="$(git -C /Users/spoon/Code/.worktrees/skill-vault-v7 diff --name-only feat/hao-formation...HEAD | grep -Ev '^(hao/scripts/(waiting.py|hao|ledger.py)|tests/hao/.*|docs/superpowers/plans/2026-12-01-hao-validation-v7\.md)$')"; test -z "$bad" && test -z "$(git -C /Users/spoon/Code/skill-vault status --porcelain)"`
- **A8（接口与残余风险，人工）**：auditor 复审确认参数、退出码、JSON 字段未变，所有必须修改项已消除或有明确剩余风险结论；架构师 G3 只接受同一 auditor 的通过，不以测试全绿替代安全复审。

### 风险

- “最新 running”在多条或超时残留记录下可能把错误任务标完成；必须用对抗用例证明选择规则与跨 pane 隔离。
- pane 派生路径若清洗、符号链接或权限处理不当，清旧/消费可越权写删或泄露内容；测试只用合成数据，不写真实结果内容。
- 哨兵回退与宽限期可能引入旧哨兵和结果文件竞态；立即尾扫不得增加 working pane 的读取或把无任务证据当完成。
- 测试全绿不能覆盖未设计的攻击面，也不能替代 auditor 对最终 diff 的复审。

### 不做

- 不在初审前修代码，不修非必须修改项，不改其它代码、文档、README或已文档化接口。
- 不更换复审角色，不以自评或测试替代 SG1，不在第二次专项门失败后继续派发。
- 不碰主检出 `/Users/spoon/Code/skill-vault`，不 push，不合并，不记录真实敏感结果内容。

## 任务清单

本清单五张卡：**P**（技术负责人流程卡：核对六提交并准备评审包，不派发）、**S1**（SG1 安全初审卡，交协调者**原样转发** lark `w2:pDX`）、**F**（必须修改项返工卡**模板**，每项实例化一张派 wren `w2:pCE`）、**S2**（SG1 安全复审卡，交协调者转发**同一位** lark）、**C**（技术负责人收尾卡，不派发）。派工作者用新版 hao：`python3 /Users/spoon/Code/.worktrees/skill-vault-feat-formation/hao/scripts/hao ask w2:pCE "<卡全文>" --mode file --max-lines 20 --timeout <卡上秒数> --json` + 后台 wait；对 lark 的 S1/S2 不由技术负责人直接派发，评审包/复审包经协调者原样转发。**返工卡流程**：S1 输出的每个必须修改项由技术负责人分配稳定编号 `SG1-F1、SG1-F2…`，按 F 模板各实例化一张卡（引用该项原文的位置/风险/建议修法）；多卡默认**串行**派发（三个源文件可能重叠），仅当技术负责人确认两卡允许路径不相交时才并行；每张修完过 G2（技术负责人重跑该卡 targeted 命令与 A4、核 diff 只落允许路径、核 FAIL→PASS 证据）；全部过 G2 后，技术负责人**先自行重跑 A4 与 A5**（完整命令见 C 卡，含 cwd 与环境变量）取得最新输出，再组装复审包（含这两份输出，消除 S2 的复审前输入依赖），告知协调者可复审。**S2 豁免规则**：若 S1 裁决为 `通过`（无必须修改项），则免 S2、不制造复审——技术负责人在执行记录写明“无必须修改项，S2 豁免”，专项门以 S1 的 `通过` 裁决为依据，直接进入 C 卡（C 卡内重跑 A4–A7 不受影响）。**升级**：同一张返工卡在 G2 被退回两次→停下报告协调者；SG1 这道专项门第二次仍不过（S2 复审仍给必须修改项）→停下报告协调者交架构师裁决，不派第三次。**初审报告出来前不改任何实现。** 状态列由技术负责人维护。

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|
| P | 核对六个提交、准备评审包（送审单+改动范围+对应验收标准） | 技术负责人流程卡（不派发）；只读本 worktree、只写本计划文件与向协调者报告 | A1 + 设计第 1 条（G2 只核材料齐全） | done（评审包已交协调者） | feat/hao-formation-v7 | 0 |
| S1 | SG1 安全初审：按四类关注点评审六提交，输出`通过`或带编号必须修改项 | 评审卡（协调者转发 lark）；只读只跑命令，不改任何文件 | A2（并为 A3 提供编号发现） | done（裁决：必须修改项仅 SG1-F1） | feat/hao-formation-v7 | 0 |
| F | 返工卡模板：每个必须修改项一卡（SG1-Fn），测试先行修复 | 只改 `hao/scripts/waiting.py`、`hao/scripts/hao`、`hao/scripts/ledger.py` 中对应者 + `tests/hao/` 对应测试 | A3（FAIL→PASS+G2 核对）、A4 | done（SG1-F1 过 G2） | feat/hao-formation-v7 | 0 |
| S2 | SG1 安全复审：逐项核对原发现、修复 diff 与证据，确认接口未变、无残余高风险 | 复审卡（协调者转发同一 lark）；只读只跑命令，不改任何文件 | A3（复审结论）、A8 | done（第 2 轮复审`通过`，A8 与基线一致） | feat/hao-formation-v7 | 0 |
| C | 收尾核验与送审：重跑 A4–A7、任务表置 done、送审单、提交计划文件 | 技术负责人流程卡（不派发）；只写本计划文件并提交它 | A4、A5、A6、A7 | done（第二轮收尾） | feat/hao-formation-v7 | 0 |
| G3-F1 | 移除 ask 输出 `cancelled` 增量字段，SG1-F1 行为全保留（取消事实改由台账状态+旧 waiter rc10 验证） | 只改 `hao/scripts/hao` 与 `tests/hao/test_sg1f1.py` | G2：targeted FAIL→PASS、A4、A7；修正后同一 auditor 复审（A8） | done（过 G2 与第 2 轮复审） | feat/hao-formation-v7 | 0 |

### 任务卡 P —— 核对六提交并准备评审包（技术负责人流程卡，不经 ask 派发）

- 目标：确认评审对象完整可读（A1），组装评审包交协调者原样转发 lark；**初审报告出来前不改任何实现**。
- 步骤：① 运行 A1 命令并保存完整输出：`git -C /Users/spoon/Code/.worktrees/skill-vault-v7 show --stat --oneline 4e40b90 8b30f69 acbf4b1 6806e83 54a718c 71ce4ef`（六个提交必须全部存在且能展开）；② 核对现场：`git -C /Users/spoon/Code/.worktrees/skill-vault-v7 branch --show-current` 为 feat/hao-formation-v7、`git -C /Users/spoon/Code/skill-vault status --porcelain` 为空；③ 按下方固定格式组装评审包；④ 自检材料齐全（四部分一个不缺）后，把评审包全文作为一次报告交协调者，由协调者原样转发 lark（w2:pDX）；⑤ 把 A1 输出摘要与评审包发出时间写入执行记录。
- 评审包固定格式（四部分，全部用绝对路径）：**1) 送审单**——送审对象一句话；六个提交 hash+各自主题一行一个（4e40b90 done 省略 token 按 pane 找最新 running / 8b30f69 结果文件按 pane 命名 results/<pane>.md 派发前清旧 / acbf4b1 取走任务时删结果文件 / 6806e83 file 模式同时认屏幕哨兵 / 54a718c 哨兵确认后结果文件 5 秒宽限 / 71ce4ef 非忙碌对端立即尾部扫描）；涉及文件三份：/Users/spoon/Code/.worktrees/skill-vault-v7/hao/scripts/waiting.py、hao/scripts/hao、hao/scripts/ledger.py。**2) 改动范围**——分支 feat/hao-formation-v7、worktree 绝对路径、A1 命令完整输出（--stat）、现有测试目录 /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao。**3) 对应验收标准**——A1、A2、A8 三条原文（含命令）逐字附上。**4) 评审要求**——按信任边界 / 路径与文件 / 输入校验 / 信息泄露四类关注点逐项覆盖六提交；输出 ≤15 行：`通过` 或必须修改项（每项编号 SG1-Fn + 位置（文件与函数）+ 风险 + 建议修法）；只列真正必须改的，风格与命名不列；自己读 diff 自己跑命令，不采信送审单自评，不改任何文件。
- 验收引用：A1（六提交可读）；设计第 1 条（G2 只核材料齐全——本卡自检 + 协调者转发的即为该材料）。
- 禁止事项：不改任何实现与测试；不直接派发 lark（经协调者转发）；不碰主检出 /Users/spoon/Code/skill-vault；不 push、不合并。
- 超时：本卡不经 ask、无卡级超时。

### 任务卡 S1 —— SG1 安全初审（评审角色 lark，协调者原样转发）

- 目标：对评审包所列六个提交做安全初审，输出裁决：`通过`，或必须修改项清单。
- 输入：协调者转发的评审包（含六提交主题、三份源文件绝对路径、A1 输出、四类关注点、输出格式要求）；材料不足时自行读取：`git -C /Users/spoon/Code/.worktrees/skill-vault-v7 show/diff/log <提交>`、三份源文件与 /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao 下现有测试。
- 评审要求：按信任边界（谁能标完成、谁能写结果文件、HERDR_PANE_ID 可信度）、路径与文件（results/ 权限、符号链接、孤儿文件、pane id 清洗）、输入校验（同 pane 多条 running 时“取最新”的风险，含超时残留）、信息泄露（结果内容跨任务/跨 pane 泄露）四类逐项覆盖六个提交；重点攻击面见方案“设计”第 4 条；给证据或明确“无必须修改项”。
- 输出（≤15 行，结论先行）：`通过`；或必须修改项——每项一行起：编号 `SG1-Fn`、位置（文件与函数）、风险（能造成什么）、建议修法。只列真正必须改的，风格与命名不列。
- 禁止事项：不改任何文件；不采信送审单里的自评（自己读 diff、自己跑命令）；裁决不超过 15 行。
- 超时：900 秒（由协调者派发时设置）。验收引用：A2。

### 任务卡 F —— 必须修改项返工卡模板（每个 SG1-Fn 实例化一张，派 wren w2:pCE）

实例化时把 `<槽位>` 替换为该发现的实际内容；每张卡自包含，单独可执行。

- 目标：修复 SG1 初审必须修改项 `<SG1-Fn>`：`<该项原文——位置（文件与函数）、风险、建议修法，逐字引用>`。
- 工作目录与分支：/Users/spoon/Code/.worktrees/skill-vault-v7，分支 feat/hao-formation-v7。你的 cwd 是主检出；所有读写用绝对路径。
- 允许路径：`<hao/scripts/waiting.py、hao/scripts/hao、hao/scripts/ledger.py 中该项涉及者>` 与 /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao/ 下对应测试；此外任何文件不得改动。
- 步骤（测试先行）：① 针对该风险写 targeted 测试（只用合成数据，不写真实结果内容），在**旧实现**上运行确认 FAIL 并保存完整输出（失败原因必须对应该项风险，语法/导入错误不算）；② 最小修复，重跑同一命令确认 PASS；③ 跑 A4 全量：`cd /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao && python3 -m unittest discover -s . -p 'test_*.py'` 必须全过；④ 单独提交（一卡一提交，提交信息含 SG1-Fn 编号），交付单记 commit hash。
- 验收（技术负责人 G2 重跑，不采信自评）：targeted 命令 FAIL→PASS 证据齐全且 FAIL 原因对应风险；A4 全过；`git show --stat <提交>` 只落允许路径；不改已文档化接口（参数、退出码、JSON 字段均不变）。
- 禁止事项：只修该项，不顺手改别的发现或无关代码；不改接口；不碰主检出 /Users/spoon/Code/skill-vault；不 push、不合并；不把计划文件混入提交；测试不记录真实敏感结果内容；不故意制造失败。
- 超时：900 秒。交付单 ≤20 行：SG1-Fn 编号 / 改了什么 / FAIL→PASS 输出 / commit hash / A4 输出 / 未完成 / 拿不准。
- 验收引用：A3（该卡证据链）、A4。

### 任务卡 S2 —— SG1 安全复审（同一评审角色 lark，协调者原样转发）

- 目标：对全部修复做逐项复审，输出裁决：`通过`，或必须修改项（第二次仍不过即由技术负责人停下交协调者/架构师，不派第三次）。**本卡仅在 S1 给出必须修改项且全部修复过 G2 后派发；S1 为 `通过`（无必须修改项）时按前言豁免本卡。**
- 输入（复审包，技术负责人准备、协调者转发）：SG1 原发现清单（编号+原文）；每项的修复提交 hash、diff（`git -C /Users/spoon/Code/.worktrees/skill-vault-v7 show <提交>`）、FAIL→PASS 证据、技术负责人 G2 记录；**技术负责人在组装复审包前自行重跑的 A4、A5 最新输出**（完整命令同 C 卡①，修复后的分支状态下运行）；接口未变自查说明。
- 复审要求：逐项核对原发现是否消除、测试证据是否真实对应风险、最终 diff 是否只落允许路径；确认参数、退出码、JSON 字段未变（A8）；给出所有必须修改项已消除或有明确剩余风险的结论；自己重读 diff、自己跑命令，不采信自评。
- 输出（≤15 行，结论先行）：`通过`；或必须修改项（编号、位置、风险、建议修法——沿用原 SG1-Fn 编号或新增 SG1-Rn）。
- 禁止事项：不改任何文件；不换人（必须是初审同一位 auditor）；裁决不超过 15 行。
- 超时：900 秒（由协调者派发时设置）。验收引用：A3（复审结论）、A8。

### 任务卡 C —— 收尾核验与送审（技术负责人流程卡，不经 ask 派发）

- 目标：SG1 复审`通过`后（或 S1 无必须修改项、S2 按前言豁免时）完成收尾：全量核验、送审单、状态收口；任一核验不过则停下报告协调者，不送 G3。
- 步骤：① 依次重跑下面四条完整命令并记录输出与退出码（必须全绿；这也是复审包所需 A4/A5 输出的命令来源）：
  - A4：`cd /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao && python3 -m unittest discover -s . -p 'test_*.py'`
  - A5：`cd /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao && PATH=/usr/bin:/bin /usr/local/bin/python3 -m unittest discover -s . -p 'test_*.py'`
  - A6：`cd /Users/spoon/Code/.worktrees/skill-vault-v7 && python3 /Users/spoon/Code/.worktrees/skill-vault-v7/tests/hao/tools/coverage.py --fail-under 93`
  - A7：`bad="$(git -C /Users/spoon/Code/.worktrees/skill-vault-v7 diff --name-only feat/hao-formation...HEAD | grep -Ev '^(hao/scripts/(waiting.py|hao|ledger.py)|tests/hao/.*|docs/superpowers/plans/2026-12-01-hao-validation-v7\.md)$')"; test -z "$bad" && test -z "$(git -C /Users/spoon/Code/skill-vault status --porcelain)"`
  ② 核对追溯链完整：每个 SG1-Fn 有卡、有 FAIL→PASS、有 G2 记录、有复审结论（A3 材料；S2 豁免时以 S1 `通过` 裁决与豁免记录为准）；③ 任务表全部状态改 done（S2 豁免时其状态记“豁免”）；④ 送审单（结论 / 证据 / 风险 / 拿不准 ≤12 行，含发现—任务—测试—复审追溯索引与 A4–A7 输出摘要）写入执行记录之后；⑤ 单独提交本计划文件（不混入任何实现改动）；⑥ 回复协调者“清单执行完毕”。
- 验收引用：A4、A5、A6、A7；A3 追溯材料齐全供 G3 核对。
- 禁止事项：不代替工作者做实现；不在复审通过前送 G3；不碰主检出 /Users/spoon/Code/skill-vault；不 push、不合并。
- 超时：本卡不经 ask、无卡级超时。

## 执行记录

| 时间 | 门 | 结论 | 原因 |
|---|---|---|---|
| 2026-12-01 03:15 | G0 需求确认 | 确认 | quill 代人确认 |
| 2026-12-01 08:51 | 步骤1 方案编写 | 完成 | falcon 已写“方案与验收标准”（含门禁计划 SG1、A1–A8、风险、不做） |
| 2026-12-01 08:55 | 步骤2 任务清单 | 完成 | osprey 已写五卡 P/S1/F/S2/C（含评审包格式与 SG1 闭环） |
| 2026-12-01 08:57 | G1 方案门禁 | 退回 | A4/A5 复审前输入依赖倒置；C 卡缺 A4–A7 完整命令（第 1 次） |
| 2026-12-01 09:01 | G1 方案门禁 | 通过 | 第二次通过（依赖倒置与 C 卡命令已修） |
| 2026-12-01 09:10 | 步骤P 评审包 | 完成 | osprey 跑 A1：六提交（4e40b90/8b30f69/acbf4b1/6806e83/54a718c/71ce4ef）全部存在且可展开，exit 0（--stat 输出全文已入评审包第 2 部分）；现场核对：分支 feat/hao-formation-v7、主检出干净、v7 worktree 仅本计划文件未提交改动；按 P 卡四部分格式组装评审包（送审单/改动范围/A1、A2、A8 原文/评审要求）自检齐全后，全文随本次回复交协调者原样转发 lark（w2:pDX）；未改任何实现，未直接派发 lark |
| 2026-12-01 09:20 | SG1 安全初审 | 必须修改项（仅 SG1-F1） | lark 裁决（协调者转达）：其余关注点六提交均无必须修改项，证据逐类给出——信任边界：done-by-pane 以 HERDR_PANE_ID 为身份，同 uid 同信任域、与 herdr 寻址一致，列可接受残余风险；done 仍拒 cancelled（exit 6）/无记录返 3/ledger 故障返 8。路径与文件：pane_result_path 白名单清洗（非 [A-Za-z0-9._-] 转 _、".." 变字面名、无穿越），results/ 0700 且位于用户私有 TMPDIR，safe_read 为 O_NOFOLLOW dirfd 链+fstat 常规文件检查，consume 删除限 results realpath 前缀内，派发清旧文件、_clean_results 保护 running、ask 发送失败回滚 cancel；残余 ":"→"_" 理论碰撞（pane id 含下划线才触发，herdr 未见）。输入校验/哨兵：SENTINEL_RE 整行锚定、精确全 token 或 12-hex、超长需 head8+tail8 双锚、wrap 重组行只认精确全 token；echo-guard 全 token 不入 prompt；_confirm_sentinel 2s 稳定窗；5s 宽限两次采样稳定非零；71ce4ef 仅放宽扫描状态门槛仍须精确 token。信息泄露：结果文件派发即删、consume 先读后删、clean 清孤儿、wake 固定模板无 summary 注入；除 F1 串扰路径外无跨任务/跨 pane 泄露。A8 接口：--token 仍可选、退出码语义不变、wait 仅新增 via/result_consumed、ask 增 result_path 回退字段，增量不破坏。**SG1-F1**：同 pane 多条 running 记录→done/结果文件跨任务串扰（ledger.py:running_for + waiting.py:cmd_done token=None 静默取 recs[-1]；hao:cmd_ask 派发前不处理既有 running 记录；无需违反协议即可触发且无警告）；修法：cmd_ask 强制“每 pane 单在途任务”不变式（cancel 既有记录、旧 waiter 显式 exit 10）或拒绝派发提示先 cancel；备选 done-by-pane recs>1 显式失败单独不够（file 通道仍歧义）。A1 机检 exit 0 |
| 2026-12-01 09:26 | 步骤F SG1-F1 派发 | 完成 | osprey 按 F 模板实例化返工卡：修法固定为方案一“cmd_ask 派发时 cancel 目标 pane 既有 running 记录（旧 waiter rc10），与派发清旧文件设计对齐”；理由：方案二“拒绝派发”需新增拒绝类退出码、与“修复不改接口”约束冲突（技术负责人决定，如复审不认可再改）；done-by-pane recs>1 失败可作纵深防御但不得替代不变式；targeted 对抗测试 T1–T4（旧记录 cancel 且 rc10 / cancel 后迟到 done 不污染新任务 / file 模式清旧文件+旧记录防迟写误证 / 跨 pane 隔离）；F1→w2:pCE（wren）shortid=ea04fc2e1781，派发 09:26:37，file 模式、--max-lines 20、超时 900 秒；派发前 wren idle、无 running 记录、输入框空；后台等待已启动 |
| 2026-12-01 09:22 | SG1 安全初审 | 必须修改项 | lark：仅 SG1-F1（同 pane 多 running 记录 → done/结果文件跨任务串扰）；其余三类关注点无必须修改项 |
| 2026-12-01 09:50 | G2 交付门禁 SG1-F1 | 通过 | osprey 独立重跑（不采信自评）：targeted test_sg1f1 `Ran 4 tests OK`；A4 `Ran 552 tests` OK exit 0；A5 离线 `Ran 552 tests` OK exit 0；提交 d19302df71d97af7286c0503e492bdc62b7a80d1（父=3f65acc）仅 hao/scripts/hao(+16/-1)、ledger.py(+21)、waiting.py(+25/-2)、tests/hao/test_sg1f1.py(+198 新增)，既有测试文件零改动（无放宽断言）；diff 审阅与修法一致（ask 侧不变式 cancel+旧 waiter rc10、ledger 新增 cancelled_for、tokenless done 对 cancelled 前驱拒 exit 6 作纵深防御且 newest-wins 契约保留、_wait_file 按 submit_seq/state_change_seq 做旧代门控）。FAIL→PASS 经 wren 会话转录核验：旧实现 01:37 UTC `Ran 4 FAILED (failures=3)`（T1 `None != ['aaaaaaaaaaaa']` 派发未 cancel、T2 `0 != 6` LATE-SUMMARY 污染新任务、T3 `'running' != 'cancelled'`），新实现 01:42:00 `Ran 4 OK`；透明记录：01:42:43 曾有一版 done 拒绝判据与既有 test_newest_running_wins 契约冲突（A4 `6 != 0`），终版收敛为 cancelled-前驱判据且未改该测试，01:43:53 A4 恢复全绿，与我重跑结果一致。首个 900 秒等待窗超时经读屏确认仍在实施（未重派，续窗后正常返回）。工作者“拿不准”两项原样转入复审包 |
| 2026-12-01 09:52 | 步骤F 复审包备妥 | 完成 | 按 S2 卡输入清单组装复审包六部分（SG1-F1 原文、修复提交与 diff 要点及自取命令、FAIL→PASS 证据与转录时间戳、G2 记录、A4/A5 最新输出、接口未变自查说明+工作者拿不准原样转达），全文随本次回复交协调者原样转发同一 lark（w2:pDX）；未改任何实现之外的文件，主检出干净 |
| 2026-12-01 10:05 | SG1 安全复审 | 通过 | lark 裁决（同一 auditor）：SG1-F1 已消除、A8 接口无破坏——逐项核对四处实现（ask 侧 cancel 不变式 T1/T4、done cancelled-前驱拒绝 T2、_wait_file 旧代门控 T3、cancelled_for 同构无越界），四用例全合成数据且断言与旧实现 FAIL 消息一一对应，初审轮已亲读修复前代码故 FAIL 为结构性必然、证据链可信；复审机独立重跑 targeted 4/4 OK、A4/A5 各 Ran 552 OK 与包内一致；test_newest_running_wins 未触碰；diff 仅落允许路径、参数无增删、无新退出码、ask JSON 仅条件性增量 cancelled 字段。剩余风险明示（均 fail-closed 或显性可见，不构成必须修改项）：R-a tombstone 存续窗口（cancel 后最长约 24h TTL）内同 pane token-less done 被 exit 6 拒绝且 prompt 不含 token——哨兵/file 通道照常完成，仅损失 immediate-wake，可选收紧判据；R-b 并发双 ask 同 pane 仍可双 running（cancel+write_running 跨进程非原子），协议假定每 pane 单派发者；R-c running_for/cancelled_for 不过滤 machine，跨机同名 pane id 会误 supersede（显性 rc10，4e40b90 起既有语义，单机部署范围外）；R-d prompt 发送超时回滚后 token-less done 可能落到更早 running 记录（既有窄竞态） |
| 2026-12-01 10:12 | 步骤C 收尾核验 | 完成 | osprey 逐字重跑：A4 `Ran 552 tests` OK exit 0；A5 离线 `Ran 552 tests` OK exit 0；A6 覆盖率 93.7%（≥93）exit 0；A7 exit 0（bad=[]，diff 仅三脚本+tests/hao+本计划文件，主检出干净）。追溯链核对（A3 材料）：SG1-F1→返工卡（09:26 派发，shortid ea04fc2e1781）→旧实现 FAIL failures=3（转录 01:37 UTC）→新实现 PASS（01:42）→G2 通过（09:50）→SG1 复审通过（10:05），无孤卡、无未修项、无证据缺失。任务表 P/S1/F/S2/C 全部 done；送审单（含剩余风险 R-a~R-d 与追溯索引、A4–A7 输出摘要）已写入执行记录之后；本计划文件单独提交（message：docs(hao): V7 closure - SG1 passed, review sheet for G3），不 push、不合入 main；回复协调者“清单执行完毕” |
| 2026-12-01 10:15 | G3 终审 | 退回 | falcon（A8）：d19302d 在 cmd_ask 成功载荷新增 `cancelled` 字段（out["cancelled"]=superseded），与需求“JSON 字段不变”直接冲突——向后兼容的增量字段仍是接口变更；必须移除该字段，保留取消旧 running、旧 waiter exit 10 的修复行为，改由台账状态与旧 waiter 返回码验证、不得依赖新增字段验收；修正后仍须同一 auditor 复审（第 1 次退回）。注：SG1 复审与我方 G2 曾按“增量不破坏”放行该字段，架构师终审口径更严，以 G3 为准；教训已记（送审单风险①②之外的接口自查应以“字段集合与基线完全一致”为判据） |
| 2026-12-01 10:19 | 步骤G3-F1 派发 | 完成 | osprey 按裁决写返工卡 G3-F1（测试先行方向=“字段必须消失”：先改 test_sg1f1.py 断言 ask 载荷不含 cancelled 并以台账 status=cancelled+旧 waiter rc10 验证取消行为，当前实现上 FAIL→删字段→PASS；允许路径收窄为 hao/scripts/hao 与 tests/hao/test_sg1f1.py；SG1-F1 四处行为原样保留，ledger.py/waiting.py 不动）→ w2:pCE（wren）shortid=b8e73de2041c，派发 10:18:59，file 模式、--max-lines 20、超时 900 秒；派发前 wren idle、无 running、输入框空；后台等待已启动 |
| 2026-12-01 10:30 | G2 交付门禁 G3-F1 | 通过 | osprey 独立重跑（不采信自评）：targeted test_sg1f1 OK（4/4）；A4 `Ran 552 tests` OK exit 0；A5 离线 `Ran 552 tests` OK exit 0；A7 exit 0（bad=[]，主检出干净）；提交 31aac39（父=e250326）仅 hao/scripts/hao（+1/-5）与 tests/hao/test_sg1f1.py（+3/-2）：删除 `out["cancelled"]=superseded` 及仅为其服务的收集变量，cancel 循环保留（简化为 l.cancel(old["shortid"])），SG1-F1 四处行为不变——ledger.py/waiting.py 零改动、cmd_ask 821 行 SG1-F1 cancel 逻辑在位；T1/T4 断言翻转为 assertNotIn("cancelled",…)，台账 status=cancelled、新记录 running、旧 waiter rc10 断言全部保留。FAIL→PASS 经 wren 转录核验：02:19:47 UTC `FAIL test_t1_reask_cancels_old_running_and_notifies_old_waiter`（assertNotIn 失败=字段仍存在，Ran 4 failures=1）→ 移除后 `Ran 4 OK`。接口恢复：ask 成功载荷键集合与 d19302d 之前一致，无任何新增字段 |
| 2026-12-01 10:32 | 步骤G3-F1 复审包 | 备妥 | 按 S2 卡组装第 2 轮复审包（G3-F1 裁决原文、31aac39 与 diff 要点及自取命令、FAIL→PASS 证据与转录时间戳、G2 记录、A4/A5 最新输出、接口恢复一致说明），全文随本次回复交协调者原样转发同一 lark（w2:pDX）；复审通过后按 C 卡重做收尾（A4–A7 复跑、送审单更新、计划文件提交） |
| 2026-12-01 10:45 | SG1 安全复审（第 2 轮） | 通过 | lark 裁决（同一 auditor，要点）：G3 必须修改项已彻底移除——31aac39 仅落 hao/scripts/hao(+1/-5) 与 tests/hao/test_sg1f1.py(+3/-2)，ledger.py/waiting.py 自 d19302d 起零改动；cmd_ask 对基线 3f65acc 净 diff 只剩 cancel 循环本体（含 Ledger() 实例化前移），out 成功载荷键集合与基线逐字一致、无任何替代性新增字段（grep 残留仅 hao:1315 tasks["cancelled"]，系 hao clean 统计计数既有代码，与 ask 载荷无关）；SG1-F1 四处行为完整保留（821 行 cancel 循环、台账状态+rc10 验证、tokenless done 拒绝判据、_wait_file 旧代门控，后两者未动）；测试证据链真实（旧实现下四用例仅 T1 可失败，与转录 failures=1/T1 逐点吻合），移除后本机 4/4 OK；复审机独立重跑 targeted Ran 4 OK、A4/A5 各 Ran 552 OK 与包内一致；A8：参数无增删改、无新退出码、ask/wait/done JSON 与基线一致，e250326 仅计划文档；剩余风险沿用上轮 R-a~R-d、本轮零变更，均非阻断 |
| 2026-12-01 10:50 | 步骤C 收尾（第二轮） | 完成 | osprey 逐字重跑：A4 `Ran 552 tests` OK exit 0；A5 离线 `Ran 552 tests` OK exit 0；A6 覆盖率 93.7%（≥93）exit 0；A7 exit 0（bad=[]、主检出干净）。追溯链核对（A3 材料）无孤卡、无未修项、无证据缺失：SG1-F1（卡 09:26→FAIL failures=3 转录 01:37 UTC→PASS→G2 09:50→复审第 1 轮通过）与 G3-F1（卡 10:19→FAIL failures=1 转录 02:19 UTC→PASS→G2 10:30→复审第 2 轮通过）。任务表 P/S1/F/S2/C/G3-F1 全部 done；送审单 v2（含剩余风险 R-a~R-d、追溯索引、A4–A7 输出摘要）就地替换 v1（v1 原文见提交 e250326）写入执行记录之后；本计划文件单独提交（message：docs(hao): V7 closure round 2 - re-review passed, review sheet v2），不 push、不合入 main；回复协调者“清单执行完毕” |
| 2026-12-01 10:37 | G3 终审（第 2 次） | 通过 | falcon 复审通过：31aac39 已移除 cancelled 字段、SG1-F1 行为保留、A8 与基线一致；A4–A7 全绿 |

## 送审单（v2，G2 → G3 复审，2026-12-01，osprey；v1 见提交 e250326，其被 G3 退回项已修正并经同一 auditor 第 2 轮复审通过）

- 结论：清单执行完毕——V7 专项门禁闭环：SG1 初审唯一必须修改项 SG1-F1（同 pane 多 running 跨任务串扰）经返工 d19302d（测试先行）过 G2、第 1 轮复审`通过`；G3 以 A8 退回 `cancelled` 增量字段后，返工 31aac39 将其彻底移除（SG1-F1 行为全保留，验收改为台账状态+旧 waiter rc10，不依赖新增字段），过 G2、第 2 轮复审`通过`（out 载荷键集合与基线逐字一致、无替代性新增字段）。A4–A7 全绿，送 G3 复审。
- 证据：A4 `Ran 552 tests` OK exit 0；A5 离线 `Ran 552 tests` OK exit 0；A6 覆盖率 93.7%（≥93）exit 0；A7 exit 0（bad=[]、主检出干净）。追溯索引：SG1-F1→返工卡（09:26，ea04fc2e1781）→旧实现 FAIL failures=3（转录 01:37 UTC，断言对应风险）→PASS（01:42）→G2 通过（09:50）→复审第 1 轮通过（10:05）；G3 退回（10:15，A8）→G3-F1 卡（10:19，b8e73de2041c）→旧实现 FAIL failures=1（转录 02:19 UTC，T1 assertNotIn=字段仍存在）→PASS→G2 通过（10:30）→复审第 2 轮通过（10:45，复审机独立重跑与包内一致）。
- 风险（复审两轮明示、沿用上轮且本轮零变更，均 fail-closed 或显性可见、非阻断）：R-a tombstone 存续窗口（最长约 24h TTL）内同 pane token-less done 被 exit 6 拒绝且 prompt 不含 token——哨兵/file 通道照常完成，仅损失 immediate-wake，可选 seq 门控/时限收紧；R-b 并发双 ask 同 pane 仍可双 running（cancel+write_running 跨进程非原子），协议假定每 pane 单派发者；R-c running_for/cancelled_for 不过滤 machine，跨机同名 pane id 会误 supersede（显性 rc10，单机部署范围外）；R-d prompt 发送超时回滚后 token-less done 可能落到更早 running 记录（既有窄竞态）。
- 拿不准：① R-a 是否收紧、R-c 是否加 machine 过滤，交 G3/人判断（复审已定性非阻断）；② d19302d+31aac39 日后合回 feat/hao-formation 时是否压成一个提交、Co-Authored-By 尾注取舍，由人定；③ 本收尾提交产生于 A7 重跑之后（A7 允许路径含本计划文件），G3 如需可在该提交上复跑 A7 复核。
