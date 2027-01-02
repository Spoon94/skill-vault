[English](./README.md) | [中文](./README.zh.md)

# skill-vault

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)
[![GitHub Stars](https://img.shields.io/github/stars/Spoon94/skill-vault?style=social)](https://github.com/Spoon94/skill-vault)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Spec-blue)](https://agentskills.io/specification)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](#贡献)

> 个人收藏并整理的 AI 编程助手 **Agent Skills** 集合，按来源/主题分类组织，开箱即用。

每个 skill 都是一个独立目录。目录里有 `SKILL.md` 与它用到的资源（脚本、模板、参考文档）。每个 skill 都遵循 [Agent Skills 规范](https://agentskills.io/specification)。Claude Code、Codex CLI、Copilot CLI、Gemini CLI、OpenCode 等任何兼容 skills 的 AI 编程助手都能加载和调用它。

## 快速开始

```bash
git clone https://github.com/Spoon94/skill-vault.git
cp -r skill-vault/git-commit ~/.claude/skills/     # 以 Claude Code + git-commit 为例
```

**完整安装步骤见 [INSTALL.md](./INSTALL.zh.md)**（含各平台目录、软链方式、批量安装、嵌套路径）。

## 技能全景

![技能全景](docs/images/skill-map.zh.svg)

核心三条线：**讲解编排**（eli5 · show-me 让人懂）→ **渲染产出**（7 个 diagram-\* 画图）→ **打磨交付**（falsify 验伪 · clarify 精确 · deslop-bi 自然）。与它们正交的是**多 agent 协作与编排线**：`herdr`（pane/进程原语）→ `hao`（角色目录、编队、G0–G4 门禁、跨机状态与项目聚合）→ `hao-team`（Plan-then-Apply 薄编排层）。内容线管“单份产物怎么做好”，协作线管“多 agent 如何跨 pane/跨机分工与验收”；编队内任意成员均可调用上方技能。其余工具技能归入检索、流程、记忆、操作四类，见下方索引。

## 组合使用

![组合流程](docs/images/skill-pipeline.zh.svg)

流水线：**编排**（show-me / eli5 选讲解形式）→ **渲染**（diagram-\* 按需补图）→ **质量**（falsify 验伪）→ **语言**（clarify / deslop-bi 定风格）。独立工具技能（gh、tavily、tmux 等）按需穿插到任意环节。

**多 agent 路径**：建队编排（`hao-team` 4 问向导与确认 → `herdr` 建 pane/启 agent → `hao formation` 挂编队）→ G0–G4 门禁交付（G0 定范围 → G1 方案门禁 → G2 拆卡验收 → G3 终审 → G4 人工合并；跨机成员用 `hao list --all-machines` 聚合）。

**关键点**：

- `show-me` 自带内联 Mermaid 与聚焦 HTML。自带图够用时，你不要再叠 `diagram-*`。只有要 UML/云架构/DOT 边路由/成品文件时，你才升级到对应 `diagram-*`。
- `eli5` 的产物不要再过 `clarify`。eli5 要生动，clarify 要平实，两者方向冲突。`clarify` 与 `deslop-bi` 互斥：前者压平人味，后者恢复人味。
- `falsify` 的对象是论断/讲解/计划，不是纯渲染产物。`diagram-*` 只是按描述画图，没有可证伪的论断。
- 单技能组合是在一个 agent 内串行打磨一份产物；多 agent 编队是把复杂任务按角色与门禁拆给多个 pane 协作。小活走轻量、不建队；建队后任一角色仍可用 show-me / diagram-\* / falsify / clarify 打磨自身产物。
- `decision-replay` 只在用户点名、用新事实或受众变化复判一个旧决定时使用：给出旧决定、变化和准备执行的动作，它把原话证据与推断分开，列出可继续与须暂停的动作，并给出责任人和唯一恢复条件，不授予发送权；只改错字、查参数或首次构思不触发。

## 技能索引（55 个 · 按场景）

### 讲解与绘图（核心 14 个）

| 技能 | 用途 |
|------|------|
| [eli5](./eli5) | 给完全不懂的人：HTML 大图少字 |
| [show-me](./show-me) | 给技术人：编排图 + 短文讲清话题 |
| [diagram-mermaid](./diagram/diagram-mermaid) | 嵌入基础图（流程/时序/状态/ER 等 11 种） |
| [diagram-plantuml](./diagram/diagram-plantuml) | 专业图：UML/云架构/网络/安全/BPMN（图标库 9500+） |
| [diagram-graphviz](./diagram/diagram-graphviz) | 依赖树/调用图/包层级，细粒度边路由 |
| [diagram-html](./diagram/diagram-html) | 可分享的 HTML 成品图/一页讲解，双主题 + 一键导出 |
| [diagram-image](./diagram/diagram-image) | 产 SVG / PNG / 离线 HTML / GIF 动图，命令行适合 CI/批处理 |
| [diagram-infocard](./diagram/diagram-infocard) | 单主题信息卡片，杂志级排版 |
| [diagram-infographic](./diagram/diagram-infographic) | KPI 看板/时间线/SWOT/漏斗/对比 |
| [falsify](./falsify) | 验伪：给产物强制加反例 + 失效机制 + 边界 |
| [clarify](./clarify) | 精确交付：中英均按 ASD-STE100 受控语言重写 |
| [deslop-bi](./deslop-bi) | 自然交付：去 AI 味，恢复人味 |
| [obsidian/defuddle](./obsidian/defuddle) | 从网页提取干净 Markdown，省 token |
| [obsidian/knap](./obsidian/knap) | 用模板 + 结构化数据批渲染 Markdown 笔记 |

### 开发流程（18 个）

| 技能 | 用途 |
|------|------|
| [superpowers/brainstorming](./superpowers/brainstorming) | 动手前：设计探索与需求澄清 |
| [superpowers/writing-plans](./superpowers/writing-plans) | 有规格后：写多步实施计划 |
| [superpowers/executing-plans](./superpowers/executing-plans) | 执行实施计划 |
| [superpowers/subagent-driven-development](./superpowers/subagent-driven-development) | 用子代理并行执行独立任务 |
| [superpowers/dispatching-parallel-agents](./superpowers/dispatching-parallel-agents) | 分发 2+ 个独立任务给并行代理 |
| [tdd-playbook](./tdd-playbook) | 独立、语言无关的 TDD 技能：公共边界、用例设计、测试诚实性、双学派与两层重构 |
| [rule-diet](./rule-diet) | 审计代理规则与技能：能转检查的转检查，拿不准的做消融，默认只输出报告 |
| [superpowers/systematic-debugging](./superpowers/systematic-debugging) | 遇 bug/测试失败：系统化调试 |
| [superpowers/verification-before-completion](./superpowers/verification-before-completion) | 声称完工前：先验证 |
| [superpowers/requesting-code-review](./superpowers/requesting-code-review) | 合并前：请求代码审查 |
| [superpowers/receiving-code-review](./superpowers/receiving-code-review) | 收到审查意见后：先评估再改 |
| [superpowers/finishing-a-development-branch](./superpowers/finishing-a-development-branch) | 实现完成：收尾开发分支 |
| [superpowers/using-superpowers](./superpowers/using-superpowers) | 会话开始：如何发现和使用 skills |
| [git-commit](./git-commit) | 规范提交信息（Conventional Commits） |
| [worktrunk](./worktrunk) | Worktrunk（`wt`）worktree 管理、hooks、配置 |
| [hunk-review](./hunk-review) | 与 Hunk 交互式 diff 审阅会话协作 |
| [decision-replay](./decision-replay) | 用新事实复判旧决定（沿用、局部修订、撤回或先核）；可选离线评审快照差异比较 |
| [anthropics/skills/skill-creator](./anthropics/skills/skill-creator) | 创建/改进 skill，度量 skill 性能 |

### 检索与信息（5 个）

| 技能 | 用途 |
|------|------|
| [semble](./semble) | 代码语义检索，替代 grep+read，省 ~98% token |
| [tavily](./tavily) | 网页搜索/提取/爬取/研究，带引用 |
| [gh](./gh) | GitHub CLI 工作流：issue/PR、JSON 输出、分页、搜索、`gh api`、附件、discussion、issue artifact、读远程文件、事件流、认证、worktree |
| [obsidian/obsidian-cli](./obsidian/obsidian-cli) | 通过 Obsidian CLI 读/建/搜 vault |
| [agentsview-cli](./agentsview-cli) | 本地 AI 会话历史：同步/搜索/成本报告 |

### 笔记与记忆（5 个）

| 技能 | 用途 |
|------|------|
| [engram-mem](./engram-mem) | 跨会话持久记忆（本地 SQLite，工作与生活通用） |
| [obsidian/obsidian-markdown](./obsidian/obsidian-markdown) | Obsidian Markdown：wikilinks/嵌入/callouts/properties |
| [obsidian/obsidian-bases](./obsidian/obsidian-bases) | Obsidian Bases（`.base`）：视图/过滤器/公式/汇总 |
| [obsidian/json-canvas](./obsidian/json-canvas) | JSON Canvas（`.canvas`）：节点/连线/分组 |
| [anthropics/skills/doc-coauthoring](./anthropics/skills/doc-coauthoring) | 结构化协同写作 |

### 操作与集成（7 个）

| 技能 | 用途 |
|------|------|
| [tmux](./tmux) | 脚本化驱动 tmux：后台会话/send-keys/capture-pane |
| [herdr](./herdr) | Herdr CLI 控制终端多路复用器，协调 agent |
| [hao](./hao) | 分档多 agent 编队协作——门禁流程与 `formation` 编队、文件/哨兵/台账三通道任务等待、跨机 `say`、命名与恢复、`#trusted` 敏感信息边界（首次人工授信、活跃高可信 Agent 经本机进程校验逐级授信、仅人工撤销；`release` / `ask --card`、会话审计、`doctor --boundary`）；角色目录扩至 76 个（含非研发岗位与交付物）、2,000 词名池与禁表清理、`suggest` 名称与角色同推、信任通信默认/增强双模式、按域隔离的信任存储（`HAO_TRUST_DIR`/`HAO_TRUST_DOMAIN`，含吊销墓碑与人工门禁修复）、只读 `status --show-trust`/`doctor --boundary` 诊断；低↔低成员消息/问询统一标准卡片并通过 `card_id`/`reply_to` 关联结果，增强 `ask --card`/`release` 输出通用 `card_id` 元数据；[任务卡](./hao/references/task-cards.md)支持 `ask --task` 字段校验、信任域内占用检查、`review` 验收和关联返工；本机私密交付只返回句柄，跨机任务由本机经 Herdr 取回获准分享的脱敏成果，跨机路径仅经模拟验证（`stub-verified only`）；跨机适配器按需准备、复用、重启与安全回收（`adapter probe/start/release`、默认或已批准自定义启动器解析、带租约创建与六守卫释放；跨机路径仅经模拟验证）；只读 `status --tasks` 五态任务列表与统一等待预算传播 |
| [hao-team](./hao-team) | 在 herdr 上编排 agent 团队：4 问向导、读取 hao 实时编队数据、现场探测 CLI/模型、用户确认后才创建资源、单代理/子代理/编队选型、敏感团队的边界门禁、tab 与预设布局、解散与 worktree 清理、跨机适配器生命周期（探测、复用、重启复核与安全回收）、显式上下文等待与任务列表视图 |
| [opencli](./opencli) | 把网站/Electron 应用/外部 CLI 变成统一操作面 |
| [mcp2cli](./mcp2cli) | 把 MCP/OpenAPI/GraphQL 变成 CLI |
| [anthropics/skills/mcp-builder](./anthropics/skills/mcp-builder) | 构建高质量 MCP 服务器 |

### 文档与设计（6 个）

| 技能 | 用途 |
|------|------|
| [anthropics/skills/docx](./anthropics/skills/docx) | Word 文档创建/编辑 |
| [anthropics/skills/pdf](./anthropics/skills/pdf) | PDF 处理 |
| [anthropics/skills/pptx](./anthropics/skills/pptx) | PowerPoint 创建/编辑 |
| [anthropics/skills/xlsx](./anthropics/skills/xlsx) | Excel 表格创建/编辑 |
| [anthropics/skills/frontend-design](./anthropics/skills/frontend-design) | 前端视觉设计指引 |
| [anthropics/skills/theme-factory](./anthropics/skills/theme-factory) | 给 artifact（幻灯片/文档/网页）套主题 |

> `anthropics/template`（脚手架模板）未列入索引 —— 它是新建 skill 的起点，不是可用技能。

## 安装方式

**agent 读 [INSTALL.md](./INSTALL.zh.md)** —— 里面有按平台分步的安装指令。
人只需知道：把 skill 目录拷到平台的 skills 目录，或用 `npx skills add <repo-url>` 批量装。

## 与上游项目的差异

为保证开箱可用，本仓库对 vendored 内容维护以下本地不变式。任何上游同步都必须保住它们：

| # | 不变式 | 原因 | 影响范围 |
|---|--------|------|----------|
| I1 | `description` ≤ 1024 字符，超长时存裁剪版 | pi harness 硬限制，超出报 `description exceeds 1024 characters` | `diagram/diagram-{html,mermaid,plantuml}`：`diagram-html` v3.4.0 上游 588 字符（未超限，无需裁剪）；`diagram-mermaid` 与 `diagram-plantuml` 由 1159/1452 字符本地裁剪至 850/837 字符 |
| I2 | `description` 含 `:` / 引号等 YAML 特殊字符时必须加引号 | 否则 YAML 解析报 `Nested mappings are not allowed in compact mappings` | `semble/SKILL.md`（本地自建，已加引号），`gh/SKILL.md` 与 `worktrunk/SKILL.md`（上游未加引号，本地加了） |
| I3 | ~~引用仓库内相对路径扁平化~~ **已由上游修复** | 上游 2026-10 起改用扁平路径，本地无需再打补丁 | —（原 `superpowers/brainstorming/SKILL.md`） |
| I4 | opencli 结构不同：上游 `OpenCLI/skills/` 下 5 个子技能（opencli-usage / opencli-browser / opencli-adapter-author / opencli-autofix / smart-search）合并为单个 `opencli/SKILL.md` + `opencli/references/` | 统一入口，按任务类型路由，避免 5 个 skill 全部进上下文 | `opencli/` 全目录：去掉子技能 frontmatter，`references/` 路径前缀重写为本地布局（`adapter/`、`search/`） |
| I5 | opencli 的 strategy 术语有两套（references 的上游文档层大写术语 vs 运行时的小写 tag），`SKILL.md` 需维护映射表 | 上游文档与自家 CLI 输出脱节；本地需要让 agent 能把 references 术语和 `list -f json` 实际输出对上 | `opencli/SKILL.md`「术语对照」表 |
| I6 | `diagram/` 家族汇集多个来源：`diagram-mermaid` 为自建；`diagram-plantuml` 合并自 `markdown-viewer/skills` 的 9 个 PlantUML 子技能；`diagram-html` 来自 `archify`；`diagram-image` 来自 `fireworks-tech-graph`；`diagram-graphviz` / `diagram-infocard` / `diagram-infographic`（上游裸名 graphviz / infocard / infographic）来自 `markdown-viewer/skills` | 同属绘图技能集中放置便于路由与发现 | `diagram/diagram-{plantuml,graphviz,infocard,infographic}/` |
| I7 | diagram 家族统一用 `diagram-*` 前缀命名，不沿用上游名：`diagram-html`（上游 `archify`）、`diagram-image`（上游 `fireworks-tech-graph`），以及 `diagram-graphviz` / `diagram-infocard` / `diagram-infographic`（上游 `markdown-viewer/skills` 的裸名 graphviz / infocard / infographic） | 家族内命名一致性优先于上游保真；便于按名字定位 | `diagram/diagram-{html,image,graphviz,infocard,infographic}/`；同步这些上游时需重做改名 + 改 `name` 字段补丁 |
| I8 | `worktrunk/reference/claude-code.md` 中关于 `wt-switch-create` 的描述保留上游原文，但加了「本仓库未收录」标注 | 该 skill 已删除（用户不需要），上游文本仍提及它；标注避免 agent 误以为可用 | `worktrunk/reference/claude-code.md` |
| I9 | `diagram-{graphviz,infocard,infographic}` 冻结在 markdown-viewer/skills 合并前的版本 | 上游 2026-10 已把这 3 个（及同仓库其他子技能）合并为单个 `documd-visuals`，原目录删除且新包要求 Node 18+ 与 Chrome；本地保留无需构建的旧版 | `diagram/diagram-{graphviz,infocard,infographic}/`；下次同步跳过这 3 个 |

除上述不变式外，其余内容与各上游项目保持一致。

## 贡献

欢迎 PR 和 Issue：

- 新增 skill：请放在对应分类目录下。在本 README 表格中追加一行。
- 修复/改进现有 skill：建议先在 Issue 中讨论，再提 PR。
- 提交规范：遵循 [Conventional Commits](./git-commit)。
- 开发规则见 [AGENTS.md](./AGENTS.md)（中文 [AGENTS.zh.md](./AGENTS.zh.md)），CLAUDE.md 是其入口指针。

## License

[MIT](./LICENSE)
