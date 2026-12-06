# 全局 `~/.claude/CLAUDE.md` “只留原则”改造完整方案（v5，2026-12-06）

## 0. 当前状态与用户决定

- **本次动作**：仅在新切分支提交本方案文档，**不改动 `/Users/spoon/.claude/CLAUDE.md` 及 `~/.claude/` 下任何文件**。
- **用户已定事项**：
  1. **按场景显式区分工作模式（A 类）**：用户认可场景差异靠区分 `human-in-the-loop`（人在环，人审核）与 `autonomous mode`（自主模式，自决策完成）即可消除，已落入第 2 节 `Operating Modes`。模式命名由用户确认为 **Autonomous mode**（2026-12-06）：采用业界通行的 autonomous 一词，不用自造的 agent-auto，也不与 Claude Code 的 `auto` 权限档位混淆——那个档位只管动作由谁批准，不管方向由谁定。
  2. **写代码方式的真分歧（B1–B5）**：用户要求架构师给出取舍建议（见第 4.A 节），待拍板确认。
  3. **两边一致的原则与 Karpathy 警示（C 类）**：用户要求强化共识原则（见第 4.B 节：草稿强化 + 机械检查落位 + 轻量默认验证）。
  4. **`mcp-hub`**：**暂缓不建**（第 6 节评估与规格保留备查）。
  5. **`~/.claude/CLAUDE.md` 草稿**：状态为 **“待批准，未应用”**（第 2 节为最新逐字草稿，批准后才执行备份替换）。
  6. **完整消融试点**：**暂不跑**（第 7 节保留备查；默认改用轻量验证）。
  7. **`context-audit` 技能**：**尚未获准实施**（第 5 节已写清其作用，待用户确认）。
  8. **安装与分发**：技能和指令怎么装到各个代理上，由另一个 agent team 负责，本方案不涉及；草稿获批后只按第 7 节的备份与替换步骤处理 `~/.claude/CLAUDE.md`。

**来源（三个）**：① X 帖子 <https://x.com/poteto/status/2128595523787431957>（@poteto，审计面向代理的文本并用消融证明其价值）；② `backnotprop/pstack` <https://github.com/backnotprop/pstack>（帖子作者的技能包，MIT，v0.15.51）；③ 用户 `CLAUDE.md` 的源头 `multica-ai/andrej-karpathy-skills` <https://github.com/multica-ai/andrej-karpathy-skills>（MIT）及 Karpathy 原帖（`source/karpathy-post.md`）。三个来源的原文、克隆件与逐条对照（`analysis/2026-12-06-karpathy-vs-pstack.md`）只留在 quill 本机的 `~/Code/agent-context-audit/`，不随仓库分发。设计推演过程见 `docs/superpowers/specs/2026-12-06-claude-md-principles-design.md`。

## 1. 用户原则、三源关系与分层规则

> **核心原则（用户定调）**：“`CLAUDE.md` 是原则和思想，具体的实现细节可以沉淀到 skill 中，因此 `CLAUDE.md` 是需要和 `skill-vault` 中的 skill 配合使用的。”

- **三源关系**：`andrej-karpathy-skills` 面向**人在环**场景；`pstack` 的自主原则面向**自主模式**场景；`@poteto` 推文的文本治理（第 6 节）与前两者**正交**；写代码风格上的 5 处真分歧见第 4.A 节取舍。
- **三层分工**：① **常驻原则层（`~/.claude/CLAUDE.md`）**仅留模式边界、行为护栏、硬政策与文本负债元原则；② **按需执行层（`skill-vault` 技能）**承接多步流程、命令清单、模板与反例；③ **机检层（代码/类型/lint/测试/门禁）**接管可机检规则并删散文。
- **指针硬约束**：只能指向本机 `~/.claude/skills` **已安装**的技能（已装：`mcp2cli`、`writing-plans`、`brainstorming`、`executing-plans`、`hao`、`hao-team`、`tdd-playbook`——`tdd-playbook` 已随 #26 合并并装好；未建：`mcp-hub`，不得写入指针）；且只写硬政策路由（第 5 节 `mcp2cli`）与多步计划承接位（第 4 节 `writing-plans`/`executing-plans`）。

## 2. 新版 `~/.claude/CLAUDE.md` 整份逐字草稿（待批准，未应用）

> 体积核算：本版在 v4（2335 B / 49 行）基础上，吸收 B2 范围内治根因围栏与 C 类三处共识强化，实测 **2508 字节**（含末尾换行；不含末尾换行 2507 字节；50 行；较 v4 净增 **+173 B**（含改名 Agent-auto → Autonomous mode 的 +15 B），控制在 **2.5 KB 以内**，较原版 3283 B / 84 行净减 **24.1%**）。分节增量：第 1 节 +43 B、第 2 节 +24 B、第 3 节 +80 B、第 4 节 +22 B，其余微压 −11 B。

```markdown
# CLAUDE.md

Coding principles. Merge with project rules; use judgment on trivial tasks.

## Operating Modes

- **Human-in-the-loop (default):** Present assumptions and approach before non-trivial edits; humans review deliverables and decide merges/releases.
- **Autonomous mode (explicit opt-in):** Only when told "auto", "unattended", "decide yourself", or given a run-to-completion goal. Decide direction and finish end-to-end; plans are self-tools, not gates; report decisions and results when done.
- **Both modes:** Pause before irreversible or external actions unless explicitly authorized.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

- State assumptions, interpretations, and simpler options; push back on flawed premises (candor over sycophancy; "no" is fine).
- When unclear, stop, name what's confusing, and ask (human-in-the-loop), or decide and log (autonomous mode).

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No unrequested features, flexibility, or configurability; no single-use abstractions or impossible-case error handling.
- Subtract before adding; if 200 lines could be 50, rewrite it.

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

> 备查：若未来决定启用并安装 `mcp-hub`，仅将第 5 节 ``Use `mcp2cli` skill first.`` 改为 ``Use `mcp-hub` skill first.``（仍为 2508 B）。

## 3. 逐节逐句对照表（原 84 行完整去向）

| 原文位置与内容 | 处理方式 | 新位置 / 承接方 |
|---|---|---|
| L1–5 标题、导语、Tradeoff | 改写压缩 | 新版 L1–3（去固定“慎于求快”偏向，保留合并项目规则与琐碎任务酌情） |
| （新增）`Operating Modes` | 新增 | 显式区分 `human-in-the-loop`（默认）、`autonomous mode`（显式信号）与不可逆/对外红线 |
| L7–15 第 1 节（假设/多解/反驳/不明停下问） | 保留并**强化** | 第 1 节：补直率推回与反谄媚（C 类）；遇不明按模式分流（人在环停下问 / 自动自决并记录） |
| L17–27 第 2 节（简单优先；删 L27 重复自问） | 保留并**强化** | 第 2 节：补 `Subtract before adding`（先减后加，C 类），守简单优先（B3） |
| L29–43 第 3 节（最小改动与清理；合并 L37/L41） | 保留并**增补** | 第 3 节：保既有注释（B4）、增补 B2 范围内治根因/范围外只做最小修复并上报；保留清理未用导入/变量/函数 |
| L45–61 第 4 节（成功标准、3 示例、计划模板） | **强化** + 移出细节 | 第 4 节：强化行为测试先行 + 实跑输出证明（C 类），详细红绿流程由已装 `tdd-playbook` 承接；多步计划按模式分流（非平凡交 `writing-plans`/`executing-plans`） |
| L63、L82 分隔线；L84 结尾口号 | 删除 | 无执行约束 |
| L65–80 第 5 节（MCP 政策与 `mcp2cli` 步骤） | 原则化 + 移到技能 | 第 5 节留按需懒加载政策与 `mcp2cli` 指针；步骤由 `mcp2cli/SKILL.md`（18.2 KB）全覆盖 |
| （新增）第 6 节 文本负债治理序 | 新增 | 新版第 6 节（正交于两种模式） |

## 4. 真分歧取舍（B1–B5）与共识强化（C 类）

### A. 五个写代码方式真分歧的架构取舍

| # | 议题 | 建议取舍与理由 | `CLAUDE.md` 体现 | 落到技能 / 检查 |
|---|---|---|---|---|
| B1 | 对外动作要不要先问 | **守严口径（不放宽给 pstack）**：对外动作（PR/评论/群消息/工单/push）技术上可删但协作上不可逆，且与 `hao`“外发先确认”一致；仅在用户点名放行某类对外动作时执行 | `Operating Modes` 第 3 条已覆盖，无需新增 | 细粒度放行白名单写进仓库 `AGENTS.md` 或 `hao` 门禁 |
| B2 | 改动范围 vs 根因/重设计 | **按边界折中（守 Karpathy 窄范围 + 借 pstack `no-comments` 围栏）**：任务范围内必须治根因、不打补丁；根因或重设计超出范围时只落范围内最小修复并显式上报，严禁擅自扩范围 | 第 3 节新增：`Fix root causes in scope; if outside scope, land the minimal fix and flag it.` | 跨范围重设计走 `brainstorming`/`writing-plans`（G1）；范围靠 `git diff --stat` 与 G3 门禁把关 |
| B3 | 简单优先 vs 探索/造工具 | **编码默认守 Karpathy 简单优先**：LLM 天生易过度工程，全局鼓励“多原型/造杠杆工具”会让日常小任务膨胀；仅在高不确定设计期或重复 ≥ 2 次机械劳作时显式立项探索或造工具 | **不放宽第 2 节**，不写鼓励造工具条款 | 多方案对比留在 `brainstorming`；工具脚手架按需单独立项；复杂度由 G3 复核把关 |
| B4 | 注释 | **取 Karpathy 护既有注释，拒绝 `comment-sicko`“拿不准就删”**：既有注释常藏历史/兼容陷阱（Chesterton's fence），误删风险远高于收益；自己新写代码少写复述型废话注释即可 | 第 3 节已有不碰邻近注释 + 第 6 节少写废话，无需新增 | 不装 `comment-sicko`；若要清旧注释必须走专门 PR 人工逐条审 diff |
| B5 | 多代理并行 | **采纳用户现有实践（支持 `hao` 并行），用门禁吸收 Karpathy 顾虑**：Karpathy 反对的是无监督 swarm 放大微妙概念错误，而非受控编队；角色/worktree 隔离 + G1/G3/G4 门禁已闭环 | **不写进全局 `CLAUDE.md`**（单代理会话无关） | 全部留在 `hao`/`hao-team`；G3 复核重点查概念性错误与越界改动，不只看测试绿灯 |

### B. 第三类（共识原则）强化、机械检查与轻量默认验证

1. **草稿三处共识强化（逐字改法与增量）**：
   - 第 1 节（反谄媚，+43 B）：`push back when warranted.` → `push back on flawed premises (candor over sycophancy; "no" is fine).`
   - 第 2 节（先减后加，+24 B）：`If 200 lines could be 50, rewrite it.` → `Subtract before adding; if 200 lines could be 50, rewrite it.`
   - 第 4 节（行为测试先行 + 实跑证明，+22 B）：`write a failing test first for new behavior/fixes; confirm tests pass before/after refactors.` → `write a failing behavior test first for new work/fixes, confirm tests pass before/after refactors, and show real test output.`
   - （加 B2 第 3 节 +80 B 及微压 −11 B，整份 **2508 B ≤ 2.5 KB**。）
2. **配机械检查（不只靠文字）**：
   - **清理未用代码（第 3 节）** → 仓库 `tests/` / CI / `pre-commit` 跑语言 linter（`ruff`/`eslint`/`tsc`/`go vet`/`clippy`），仓库 `AGENTS.md` 只写命令。
   - **范围控制与不删既有注释（第 3 节 + B2/B4）** → `hao` 的 **G3 复核门禁**必查 `git diff --stat` 与被删注释；仓库 `AGENTS.md` 写明禁止顺手改无关文件。
   - **测试先行与实跑证明（第 4 节）** → 仓库 `tests/` 用 **`unittest`（含变异抽检）**防假绿灯；`hao` 的 **G2/G3 门禁**查红绿提交序/回放及真实测试命令输出。
   - **反谄媚推回（第 1 节）与复杂度（第 2 节）** → 属判断类难静态检查，改由流程门禁兜底：`hao` **G1 方案门禁**与 `falsify` 强制列出反例/反对理由/不做项；**G3 复核**在 diff 异常膨胀时强制追问“能否砍半”，仓库 `tests/` 可加文档行数上限与零多余依赖断言。
3. **轻量默认验证（回应 Karpathy“写进 CLAUDE.md 也照犯”）**：
   - 完整三条件消融成本高、继续保留备查；默认改用 **“3 个 5 分钟微探针 + 2 周日常失效记账”**（几乎零额外成本）：
     - **替换当天 3 个微探针**：① 含错误前提 + 邻近死代码的小任务（测反谄媚与不越界）；② 10 行 bug 修复（测先写失败行为测试与贴真实输出）；③ 接入一个 MCP（测是否先走 `mcp2cli`）。
     - **2 周日常记账与升级规则**：日常与 `hao` 任务中凡复发 `CLAUDE.md` 禁止的毛病，记 1 行“违例类型 + 有无机检”；**同一毛病 2 周复发 ≥ 2 次即视为纯文字无效**，按第 6 节直接升级为机械检查（lint / `unittest` / `hao` 门禁）并删冗余散文；仅当拿不准删整节是否变差时再启用完整消融。

## 5. `context-audit` 技能是干什么的

- **一句话定义**：专门给 AI 规则文件（`CLAUDE.md`/`AGENTS.md`）和技能库做“体检和瘦身”的按需技能——解决技能装到五六十个、规则越写越长却不知哪些真有用、哪些白占上下文的问题。
- **何时用、怎么触发（绝不自动触发）**：设为 `disable-model-invocation: true`，平时写代码零打扰；仅当你主动说“审计一下我的 `CLAUDE.md`”“看看哪些技能白占上下文”“给 `AGENTS.md` 跑一次删减对照”时运行。
- **四步做法（以原 `CLAUDE.md` 第 5 节为例）**：① **摸底分三类**（量出原第 5 节占 1119 B / 34%，分出“必须走 `mcp2cli`”是硬规矩、“查 `bake list`/`--help`”是复述技能）；② **能机检的先转机检**（如配好拦截检查再删冗长警告）；③ **拿不准的做隔离对照测试**（像第 5 节一眼分清则跳过，不花钱）；④ **输出对比报告等你拍板**（对比原 1119 B vs 压缩后约 150 B，并标明由 `mcp2cli` 承接）。
- **输出、边界与第 6 节的关系**：输出体检报告（每文件字节数、逐条分类、机检建议、删改对照、未被打开的僵尸文件），**默认只看不改**；不自动删文件、不改业务代码、不是日常工具。第 6 节是常驻**原则**，`context-audit` 是把“转机检、证价值”做成可复用**流程**。
- **适用与成本**：适合规则膨胀、季度清理技能、大改核心规范；不适合几十行小文件、新项目、低频高危安全红线。只做盘点与建议约 **5–10 分钟**几乎零成本；加跑最小对照约 **35–50 分钟**（标准公开 API Sonnet $5–$10，代理/自定义别名不同）。
- **实施规格（获准后落 `skill-vault/context-audit/`）**：`SKILL.md`（≤ 180 行）+ `references/ablation.md`（≤ 150 行）+ `references/sources.md`（≤ 40 行，MIT 署名 `backnotprop/pstack` 与 `@poteto`）；`tests/context_audit/`（`unittest`）检 frontmatter/行数/5 条护栏（默认干跑、逐批确认、worktree/改前备份、软链禁删源、红线先机检验真再删散文）；同步根 `README`/`README.zh`/`CHANGELOG`。

## 6. `mcp-hub` 备查与现有技能/hook

- **暂缓理由**：本机 0 个已注册 MCP、`mcp2cli bake list` 为空、仅 `mcp2cli` 1 种实现；现在建会让 ~220 B `description` 常驻每会话且多一跳间接调用。等出现第二种懒加载机制或需要沉淀多条例外规则时再建。
- **备查规格**：定位“MCP 懒加载政策与路由入口”（禁复述 `mcp2cli` 命令），`SKILL.md` ≤ 60 行（为何懒加载 / 默认转交 `mcp2cli` / 例外边界 / 扩展位），`compatibility` 声明依赖 `mcp2cli`，英文 `description` 草稿 `"Policy and router for lazy-loading MCP servers on demand instead of registering them in client settings. Use whenever a task needs an MCP server, tool discovery, or MCP setup; routes execution to mcp2cli or other configured backends."`；`tests/mcp_hub/` 含防复述断言；入仓同步 `README`/`README.zh`/`INSTALL`/`INSTALL.zh`/`CHANGELOG`。
- **现有技能与 hook**：`mcp2cli`/`writing-plans`/`executing-plans`/`tdd-playbook` 均无需补写；MCP `PreToolUse` hook 暂缓。

## 7. 实施步骤、验证与回滚（标注当前状态）

1. **【本次执行】提交方案**：新切分支提交本方案文档，不碰 `~/.claude/`。
2. **【暂缓，用户已定不建】** 新建并安装 `mcp-hub`。
3. **【暂不执行，待批准第 2 节草稿】** 备份并替换 `~/.claude/CLAUDE.md`：`cp -p ~/.claude/CLAUDE.md ~/.claude/CLAUDE.md.bak.$(date +%Y%m%d-%H%M%S)`（核对 3283 B）→ 写入第 2 节草稿（2508 B / 50 行）→ 人工对照第 3 节核对；替换后按第 4.B.3 节执行默认轻量验证（3 个微探针 + 2 周失效记账）；一键回滚 `cp -p ~/.claude/CLAUDE.md.bak.<时间戳> ~/.claude/CLAUDE.md`。
4. **【暂不执行，保留备查】** 完整三条件消融试点（原版 3283 B / 新版 2508 B / 空文件 0 B）：先过 3 项冒烟（① 临时 `CLAUDE_CONFIG_DIR` 经代理与 `settings` 环境变量认证调模型，非 OAuth；② 已装技能仍可见；③ `--append-system-prompt` 生效）；独立 detached worktree + 1 真实任务 × 3 条件 × 3 重复 + 1 MCP 探针 × 3 条件；异厂商盲评 0–10（换序消偏，禁含 eval/judge 词）+ 机械探针；阈值：机械/MCP 探针零回退且盲评中位分 ≥ 原版 − 0.5 且高于空文件 ≥ 1.5 分；标准公开 API 估 Sonnet $5–$10 / 35–50 分钟（代理与自定义别名不同）。

## 8. 风险、不做与剩余待拍板事项

- **不做与风险**：批准前绝不动 `~/.claude/`，不写悬空指针，不改现有技能，不装 `poteto-mode`/`comment-sicko`/`setup-pstack`/`automate-me`，不自动删技能；防模型误把模糊口令当 `autonomous mode`（无显式信号即默认人在环）；纯文字不能根治模型毛病，须靠第 4.B 节机检与 2 周记账闭环。
- **剩余待用户拍板事项（按重要性排序）**：
  1. **确认 B1–B5 五项取舍（尤其 B1 保持对外动作暂停、B2 范围内治根因/范围外只上报）及第 2 节 2508 B 逐字草稿，并决定何时批准备份替换与跑默认轻量验证？** 建议：认可后批准替换，并顺带明确 **`/goal` 与 `hao` 子代理是否视为 `autonomous mode` 信号**（建议 `/goal` 算，`hao` 子代理仅在已派任务边界内自决、门禁仍交人审）。
  2. **是否批准在 `skill-vault` 独立 worktree 新建 `context-audit` 技能并提 PR？** 建议：**批准**（完整消融继续暂缓备查）。
