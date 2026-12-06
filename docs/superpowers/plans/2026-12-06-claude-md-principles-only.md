# 全局 `~/.claude/CLAUDE.md` “只留原则”改造完整方案（v6，2026-12-06）

## 0. 当前状态与用户决定

- **本次动作**：仅在新切分支提交本方案文档，**不改动 `/Users/spoon/.claude/CLAUDE.md` 及 `~/.claude/` 下任何文件**。
- **用户已定事项**：
  1. **按场景显式区分工作模式（A 类）**：用户认可场景差异靠区分 `human-in-the-loop`（人在环，人审核）与 `autonomous mode`（自主模式，自决策完成）即可消除，已落入第 2 节 `Operating Modes`。模式命名由用户确认为 **Autonomous mode**（2026-12-06）：采用业界通行的 autonomous 一词，不用自造的 agent-auto，也不与 Claude Code 的 `auto` 权限档位混淆——那个档位只管动作由谁批准，不管方向由谁定。
  2. **写代码方式的真分歧（B1–B5，用户已逐条全部定完）**：
     - **B1 对外动作（已定）**：用户选照 pstack 放行——**自主模式下可逆对外动作直接做**（推特性分支、提 PR、改工单等），**仅不可逆动作未经授权暂停**；人在环时对外动作仍交人审。需同步 `hao` 项目“外发先确认”规则口径，仓库硬约束不变（**合并由人、不推 main**）。
     - **B2 根因与范围（已定）**：采纳“范围内治根因，范围外只做最小修复并上报”，草稿不动。
     - **B3 简单优先 vs 探索/造工具（已定）**：用户要求融合 Karpathy 与 pstack，并让 orion 独立设计；orion 的融合稿（落地代码最少、无先例的新决策可做用完即弃的原型、批量修改或可复跑检查先手工做一个再写最小脚本）用户已认可。
     - **B4 注释（已定）**：保护已有注释，不采用“拿不准就删”；新代码少写复述型注释。
     - **B5 多代理并行（已定）**：继续用 hao 编队并行，Karpathy 的顾虑落成门禁里的检查项；不写进 `CLAUDE.md`。
     - **授权信号边界（已定）**：`/goal` 设了目标要跑到完成的会话算进入自主模式；hao 派出的子代理在派给它的任务范围内自决，方案、终审、人工验收各道门仍由人审。草稿已含“或给定一个跑到完成的目标”，不用改。
  3. **两边一致的原则与 Karpathy 警示（C 类）**：已强化进草稿并配机械检查与轻量默认验证（第 4.B 节）。
  4. **`mcp-hub`**：**暂缓不建**（第 6 节评估与规格保留备查）。
  5. **`~/.claude/CLAUDE.md` 草稿**：**先维持现状，暂不替换**（用户 2026-12-06 决定；要先看完新增的 `context-audit` 技能再议）。第 2 节为最新逐字草稿，未应用。
  6. **完整消融试点**：**暂不跑**（第 7 节保留备查；默认改用轻量验证）。
  7. **`context-audit` 技能**：**尚未获准实施**；用户表示要先看一下这个新增的技能本身（第 5 节是它的说明，待定的是要不要做）。
  8. **安装与分发**：技能和指令怎么装到各个代理上，由另一个 agent team 负责，本方案不涉及；草稿获批后只按第 7 节的备份与替换步骤处理 `~/.claude/CLAUDE.md`。

**来源（三个）**：① X 帖子 <https://x.com/poteto/status/2128595523787431957>（@poteto，审计面向代理的文本并用消融证明其价值）；② `backnotprop/pstack` <https://github.com/backnotprop/pstack>（帖子作者的技能包，MIT，v0.15.51）；③ 用户 `CLAUDE.md` 的源头 `multica-ai/andrej-karpathy-skills` <https://github.com/multica-ai/andrej-karpathy-skills>（MIT）及 Karpathy 原帖（`source/karpathy-post.md`）。三个来源的原文、克隆件与逐条对照（`analysis/2026-12-06-karpathy-vs-pstack.md`）只留在 quill 本机的 `~/Code/agent-context-audit/`，不随仓库分发。设计推演过程见 `docs/superpowers/specs/2026-12-06-claude-md-principles-design.md`。

## 1. 用户原则、三源关系与分层规则

> **核心原则（用户定调）**：“`CLAUDE.md` 是原则和思想，具体的实现细节可以沉淀到 skill 中，因此 `CLAUDE.md` 是需要和 `skill-vault` 中的 skill 配合使用的。”

- **三源关系**：`andrej-karpathy-skills` 面向**人在环**场景；`pstack` 的自主原则面向**自主模式**场景；`@poteto` 推文的文本治理（第 6 节）与前两者**正交**；写代码风格上的 5 处真分歧见第 4.A 节。
- **三层分工**：① **常驻原则层（`~/.claude/CLAUDE.md`）**仅留模式边界、行为护栏、硬政策与文本负债元原则；② **按需执行层（`skill-vault` 技能）**承接多步流程、命令清单、模板与反例；③ **机检层（代码/类型/lint/测试/门禁）**接管可机检规则并删散文。
- **指针硬约束**：只能指向本机 `~/.claude/skills` **已安装**的技能（已装：`mcp2cli`、`writing-plans`、`brainstorming`、`executing-plans`、`hao`、`hao-team`、`tdd-playbook`——`tdd-playbook` 已随 #26 合并并装好；未建：`mcp-hub`，不得写入指针）；且只写硬政策路由（第 5 节 `mcp2cli`）与多步计划承接位（第 4 节 `writing-plans`/`executing-plans`）。

## 2. 新版 `~/.claude/CLAUDE.md` 整份逐字草稿（待批准，未应用）

> 体积核算：本版在 v5（2508 B / 50 行）基础上落实 B1（`Operating Modes` 改写为 **729 B**，3 条正文 709 B，净增 +221 B）与 B3 融合（第 2 节新增 2 行 **247 B** + 核心句补 `shipped` +8 B，净增 +255 B），整份草稿实测 **2986 字节**（含末尾换行；不含末尾换行 2985 字节；52 行），仍较原版 3283 字节（84 行）净减 **9.0%**。

```markdown
# CLAUDE.md

Coding principles. Merge with project rules; use judgment on trivial tasks.

## Operating Modes

- **Human-in-the-loop (default):** Present assumptions and approach before non-trivial edits; external actions and deliverables go to human review; humans decide merges/releases.
- **Autonomous mode (explicit opt-in):** Only when told "auto", "unattended", "decide yourself", or given a run-to-completion goal. Decide direction and finish end-to-end; plans are self-tools, not gates; reversible external actions (feature branch pushes, PRs, ticket updates) proceed without asking; report decisions and results when done.
- **Both modes:** Pause before irreversible actions (merging/pushing to shared branches, force-pushing, deploying/publishing, deleting data, messaging people) unless explicitly authorized.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

- State assumptions, interpretations, and simpler options; push back on flawed premises (candor over sycophancy; "no" is fine).
- When unclear, stop, name what's confusing, and ask (human-in-the-loop), or decide and log (autonomous mode).

## 2. Simplicity First

**Minimum shipped code that solves the problem. Nothing speculative.**

- No unrequested features, flexibility, or configurability; no single-use abstractions or impossible-case error handling.
- Subtract before adding; if 200 lines could be 50, rewrite it.
- Novel choices without codebase precedent: throwaway prototypes are fine, discard before shipping.
- Bulk edits or rerunnable checks: do one unit by hand, then write the smallest script (never a framework); commit only if it outlives the session.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

- Don't "improve" adjacent code/comments/formatting or refactor unbroken code; match existing style.
- Fix root causes in scope; if outside scope, land the minimal fix and flag it.
- Every changed line must trace to the request; remove imports/variables/functions YOUR changes make unused, and mention (don't delete) pre-existing dead code.

## 4. Goal-Driven Execution

**Define verifiable success criteria. Loop until verified.**

- Use checkable goals: write a failing behavior test first for new work/fixes, confirm tests pass before/after refactors, and show real test output.
- Multi-step work: align a plan first in human-in-the-loop (`writing-plans`/`executing-plans` if non-trivial); self-plan in autonomous mode.

## 5. MCP Lazy Loading

**Lazy-load MCPs on demand; never register them in client configs or install MCP packages directly.** Use `mcp2cli` skill first.

## 6. Agent-Facing Text as Liability

**Prefer code, types, lints, and tests over prose.**

- Don't restate code, types, or model defaults in agent docs/skills.
- Move checkable rules to lints, types, tests, or hooks, then delete prose.
- On recurring mistakes, add a check first; for judgment calls, keep one short rule with a failure example.
```

> 备查：若未来决定启用并安装 `mcp-hub`，仅将第 5 节 ``Use `mcp2cli` skill first.`` 改为 ``Use `mcp-hub` skill first.``（仍为 2986 B）。

## 3. 逐节逐句对照表（原 84 行完整去向）

| 原文位置与内容 | 处理方式 | 新位置 / 承接方 |
|---|---|---|
| L1–5 标题、导语、Tradeoff | 改写压缩 | 新版 L1–3（去固定“慎于求快”偏向，保留合并项目规则与琐碎任务酌情） |
| （新增）`Operating Modes` | **按 B1 改写** | 人在环：对外动作与交付均交人审；自主模式：可逆对外动作（推特性分支、提 PR、改工单）直接做；共同红线：仅列不可逆动作（合并/推共享分支、强推、部署/发布、删数据、给人发消息）未经授权暂停 |
| L7–15 第 1 节（假设/多解/反驳/不明停下问） | 保留并强化 | 第 1 节：直率推回与反谄媚（C 类）；遇不明按模式分流 |
| L17–27 第 2 节（简单优先；删 L27 重复自问） | **保留并按 B3 融合** | 核心句限定为“落地代码最少”，保留 `Subtract before adding`；新增 2 行（247 B）隔离“用完即弃的探索原型”与“最小可复跑脚本” |
| L29–43 第 3 节（最小改动与清理；合并 L37/L41） | 保留并落实 B2 | 保既有注释（B4）、落实 B2 范围内治根因/范围外最小修复并上报；保留清理未用导入/变量/函数 |
| L45–61 第 4 节（成功标准、3 示例、计划模板） | 强化 + 移出细节 | 行为测试先行 + 实跑输出证明（C 类），详细红绿流程由已装 `tdd-playbook` 承接；多步计划按模式分流 |
| L63、L82 分隔线；L84 结尾口号 | 删除 | 无执行约束 |
| L65–80 第 5 节（MCP 政策与 `mcp2cli` 步骤） | 原则化 + 移到技能 | 第 5 节留按需懒加载政策与 `mcp2cli` 指针；步骤由 `mcp2cli/SKILL.md`（18.2 KB）全覆盖 |
| （新增）第 6 节 文本负债治理序 | 新增 | 新版第 6 节（正交于两种模式） |

## 4. 真分歧取舍（B1–B5）与共识强化（C 类）

### A. 五个写代码方式真分歧的架构取舍（B1、B2 已定；B3 融合稿与 B4、B5 待拍板）

| # | 议题 | 结论 / 建议与理由 | `CLAUDE.md` 体现 | 落到技能 / 检查 |
|---|---|---|---|---|
| B1 | 对外动作要不要先问 | **【用户已定：照 pstack 放行可逆对外】**自主模式下推特性分支、提 PR、改工单直接做，仅不可逆动作暂停；人在环对外动作仍交人审。**须同步更新 `hao`“外发先确认”口径**（区分可逆协作动作 vs 不可逆发消息/合并），仓库硬约束不变（合并由人、不推 main） | 已改写 `Operating Modes` 三条（729 B） | `hao` 门禁同步口径；仓库 `AGENTS.md` 守“不推 main、人合并 PR” |
| B2 | 改动范围 vs 根因/重设计 | **【用户已定：按边界折中】**任务范围内治根因、不打补丁；根因或重设计超出范围时只落范围内最小修复并显式上报，严禁擅自扩范围 | 第 3 节第 2 条已落位，不动 | 跨范围重设计走 `brainstorming`/`writing-plans`（G1）；范围靠 `git diff --stat` 与 G3 门禁 |
| B3 | 简单优先 vs 探索/造工具 | **【用户已定：认可融合稿】**把“代码”按产物性质三分：① **落地代码**严格最少（Karpathy + `laziness-protocol` + `subtract-before-you-add`）；② **探索原型**仅限“代码库无先例的新决策”（`exhaust-the-design-space` + `experience-first`），用完即弃绝不落地；③ **杠杆脚本**触发条件不是简单“重复几次”，而是“批量修改或可复跑检查”（`build-the-lever`）：先手工做一例验证、再写最小脚本（绝不做框架）、仅活过当前会话才提交 | 第 2 节核心句加 `shipped` + 新增 2 行（247 B） | 设计比选留 `brainstorming`；G3 门禁检查 diff 不夹带临时原型或失控脚手架 |
| B4 | 注释 | **【用户已定：保护既有注释】**护既有注释、拒 `comment-sicko`“拿不准就删”（既有注释常藏历史/兼容陷阱）；自己新代码少写复述型废话注释即可 | 第 3 节已有不碰邻近注释 + 第 6 节少写废话 | 不装 `comment-sicko`；清旧注释走专门 PR 人工审 diff |
| B5 | 多代理并行 | **【用户已定：继续 `hao` 并行 + 门禁】**用角色/worktree 隔离 + G1/G3/G4 门禁吸收 Karpathy 对无监督 swarm 放大概念错误的顾虑 | **不写进全局 `CLAUDE.md`** | 留在 `hao`/`hao-team`；G3 复核重点查概念性错误与越界 |

**B3 融合补充说明（为何优于单取一边 & 管不住的情形）**：
- **为何优于单取一边**：单取 Karpathy 易在无先例设计期盲写或在几十处批量改动手改出错；单取 pstack 易让模型在常规任务过度抽象造框架。按“落地代码 / 临时原型 / 最小可复跑脚本”隔离后，既守住 diff 极简，又保留受控探索与可复跑证明的杠杆。
- **它管不住的情形**：① 模型可能把常规需求主观拔高为“无先例”浪费上下文做原型（须在人在环靠方案对齐、自主模式靠时间盒约束）；② 脚本膨胀或忘删临时原型导致脏 diff（须靠 `git diff --stat` 与 G3 门禁拦截）；③ `model-the-domain`/`type-system-discipline` 类“必要类型约束 vs 过早抽象”的灰区仍靠人审。

### B. 第三类（共识原则）强化、机械检查与轻量默认验证

1. **草稿三处共识强化（已入第 2 节）**：第 1 节补 `push back on flawed premises (candor over sycophancy; "no" is fine)`（+43 B）；第 2 节补 `Subtract before adding`（+24 B）；第 4 节补 `failing behavior test` 与 `show real test output`（+22 B）。
2. **配机械检查（不只靠文字）**：未用代码 → 仓库 linter/CI（`AGENTS.md` 只写命令）；范围、既有注释与临时脚本不进 diff → `hao` **G3 门禁**查 `git diff --stat`；测试先行与实跑证明 → 仓库 `tests/`（`unittest` + 变异抽检）+ `hao` **G2/G3 门禁**查红绿回放与真实输出；反谄媚与复杂度 → `hao` **G1 门禁** + `falsify` 必填反例，**G3** 追问能否砍半，仓库 `tests/` 检行数上限与零多余依赖。
3. **轻量默认验证（回应 Karpathy“写进 CLAUDE.md 也照犯”）**：替换当天跑 **3 个 5 分钟微探针**（① 错误前提 + 邻近死代码；② 10 行 bug 先写失败行为测试 + 真实输出；③ 接 MCP 是否先走 `mcp2cli`）+ **2 周日常失效记账**（同一毛病复发 ≥ 2 次即视为纯文字无效，按第 6 节升级为机械检查并删冗余散文）；完整三条件消融留作备查。

## 5. `context-audit` 技能是干什么的

- **一句话定义**：专门给 AI 规则文件（`CLAUDE.md`/`AGENTS.md`）和技能库做“体检和瘦身”的按需技能——解决技能装到五六十个、规则越写越长却不知哪些真有用、哪些白占上下文的问题。
- **何时用、怎么触发（绝不自动触发）**：`disable-model-invocation: true`，平时写代码零打扰；仅当你主动说“审计一下我的 `CLAUDE.md`”“看看哪些技能白占上下文”“给 `AGENTS.md` 跑一次删减对照”时运行。
- **四步做法（以原 `CLAUDE.md` 第 5 节为例）**：① 摸底分三类（原第 5 节 1119 B / 34%，“必须走 `mcp2cli`”是硬规矩，“查 `bake list`/`--help`”是复述技能）；② 能机检的先转机检；③ 拿不准的做隔离对照测试（一眼分清则跳过，不花钱）；④ 输出对比报告等你拍板（原 1119 B vs 压缩后约 150 B，标明由 `mcp2cli` 承接）。
- **输出、边界与第 6 节的关系**：输出体检报告（每文件字节数、分类、机检建议、删改对照、僵尸文件），**默认只看不改**；不自动删文件、不改业务代码、不是日常工具。第 6 节是常驻**原则**，`context-audit` 是可复用**流程**。
- **适用与成本**：适合规则膨胀、季度清理技能、大改核心规范；不适合几十行小文件、新项目、低频高危安全红线。只做盘点与建议约 **5–10 分钟**几乎零成本；加跑最小对照约 **35–50 分钟**（标准公开 API Sonnet $5–$10，代理/自定义别名不同）。
- **实施规格（获准后落 `skill-vault/context-audit/`）**：`SKILL.md`（≤ 180 行）+ `references/ablation.md`（≤ 150 行）+ `references/sources.md`（≤ 40 行，MIT 署名 `backnotprop/pstack` 与 `@poteto`）；`tests/context_audit/`（`unittest`）检 frontmatter/行数/5 条护栏；同步根 `README`/`README.zh`/`CHANGELOG`。

## 6. `mcp-hub` 备查与现有技能/hook

- **暂缓理由**：本机 0 个已注册 MCP、`mcp2cli bake list` 为空、仅 `mcp2cli` 1 种实现；现在建会让 ~220 B `description` 常驻每会话且多一跳间接调用。等出现第二种懒加载机制或需要沉淀多条例外规则时再建。
- **备查规格**：定位“MCP 懒加载政策与路由入口”（禁复述 `mcp2cli` 命令），`SKILL.md` ≤ 60 行，`compatibility` 声明依赖 `mcp2cli`，英文 `description` 草稿 `"Policy and router for lazy-loading MCP servers on demand instead of registering them in client settings. Use whenever a task needs an MCP server, tool discovery, or MCP setup; routes execution to mcp2cli or other configured backends."`；`tests/mcp_hub/` 含防复述断言；入仓同步 `README`/`README.zh`/`INSTALL`/`INSTALL.zh`/`CHANGELOG`。
- **现有技能与 hook**：`mcp2cli`/`writing-plans`/`executing-plans`/`tdd-playbook` 均无需补写；MCP `PreToolUse` hook 暂缓。

## 7. 实施步骤、验证与回滚（标注当前状态）

1. **【本次执行】提交方案**：新切分支提交本方案文档，不碰 `~/.claude/`。
2. **【暂缓，用户已定不建】** 新建并安装 `mcp-hub`。
3. **【暂不执行，用户决定先维持现状】** 备份并替换 `~/.claude/CLAUDE.md`（以下步骤留作将来批准后使用）：`cp -p ~/.claude/CLAUDE.md ~/.claude/CLAUDE.md.bak.$(date +%Y%m%d-%H%M%S)`（核对 3283 B）→ 写入第 2 节草稿（2986 B / 52 行）→ 人工核对 → 按第 4.B.3 节跑默认轻量验证（3 个微探针 + 2 周记账）；若同步更新 `hao`“外发先确认”口径，另走 `hao` 独立 PR；一键回滚 `cp -p ~/.claude/CLAUDE.md.bak.<时间戳> ~/.claude/CLAUDE.md`。
4. **【暂不执行，保留备查】** 完整三条件消融试点（原版 3283 B / 新版 2986 B / 空文件 0 B）：先过 3 项冒烟（① 临时 `CLAUDE_CONFIG_DIR` 经代理与 `settings` 环境变量认证调模型，非 OAuth；② 已装技能仍可见；③ `--append-system-prompt` 生效）；独立 detached worktree + 1 真实任务 × 3 条件 × 3 重复 + 1 MCP 探针 × 3 条件；异厂商盲评 0–10（换序消偏，禁含 eval/judge 词）+ 机械探针；阈值：机械/MCP 探针零回退且盲评中位分 ≥ 原版 − 0.5 且高于空文件 ≥ 1.5 分；标准公开 API 估 Sonnet $5–$10 / 35–50 分钟（代理与自定义别名不同）。

## 8. 风险、不做与剩余待拍板事项

- **不做与风险**：批准前绝不动 `~/.claude/`，不写悬空指针，不改现有技能，不装 `poteto-mode`/`comment-sicko`/`setup-pstack`/`automate-me`，不自动删技能；B1 放宽后，自主模式下推分支/提 PR/改工单会直接执行，须靠“不推共享分支、人合并 PR、不主动给人发消息”的不可逆红线与 `hao` 同步口径兜底；B3 融合后防临时原型与失控脚本混入 diff（靠 G3 门禁兜底）；防模糊口令误触发 `autonomous mode`。
- **剩余待用户拍板事项**：
  1. **`context-audit` 技能要不要做。** 用户要先看一下这个新增的技能本身；五个分歧、授权信号边界已全部定完。
  2. **`CLAUDE.md` 草稿何时批准替换。** 用户决定先维持现状；批准后按第 7 节备份替换并跑默认轻量验证。完整消融继续暂缓备查。
