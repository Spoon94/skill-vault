# Diagram Skill Family

7 个独立 Agent Skills，按输出格式分工，覆盖产品/技术画图的全场景需求。

前 4 个为本家族原生成员；`diagram-graphviz` / `diagram-infocard` / `diagram-infographic` 来自 markdown-viewer/skills 集合（上游裸名 graphviz / infocard / infographic），本地已统一改为 `diagram-*` 前缀（见根 README 不变式 I7）。

> 上游 `markdown-viewer/skills` 已于 2026-10 把这 3 个子技能（连同 archimate/bpmn 等）合并为单个 `documd-visuals` skill，原目录已删除。本仓库保留合并前的独立版本（内容冻结），不迁移到需要 Node 18+ 与 Chrome 导出的新包。

| Skill | 输出形态 | 主用途 | 必需依赖 |
|---|---|---|---|
| [`diagram-mermaid`](diagram-mermaid/) | Mermaid 代码块（内联 Markdown） | GitHub README/issue/PR 嵌入，零依赖 | 无 |
| [`diagram-plantuml`](diagram-plantuml/) | PlantUML 代码块（内联 Markdown） | UML/云架构/网络拓扑/安全/ArchiMate/BPMN/数据管道/IoT 等专业图 | 无（Java + plantuml.jar 可选） |
| [`diagram-html`](diagram-html/) | 独立 HTML 文件 | 可分享的成品图/一页讲解（10 种图 + explainer），双主题切换 + 浏览器导出 | 无（Node.js 可选） |
| [`diagram-image`](diagram-image/) | SVG + PNG + 离线 HTML + GIF | 命令行直接产出图片/动图，适合 CI/批处理/嵌入不支持 SVG 的环境 | Python 3（PNG/GIF 需可选渲染器） |
| [`diagram-graphviz`](diagram-graphviz/) | DOT 代码块（内联 Markdown） | 依赖树/调用图/包层级/模块关系，需细粒度边路由的图 | 无（Graphviz 可选） |
| [`diagram-infocard`](diagram-infocard/) | HTML/CSS 卡片（直接内嵌 Markdown） | 编辑风信息卡片：知识摘要/数据高亮/公告，杂志级排版 | 无 |
| [`diagram-infographic`](diagram-infographic/) | 模板化信息图（空格分隔 KV 语法，非 YAML） | KPI 看板/时间线/路线图/SWOT/漏斗/对比/组织树 | 无 |

## 选用决策树

```
用户说"画个图" →
├─ 看输出场景
│   ├─ 在 Markdown/README/issue 里嵌入（要源码可读、可 diff） → 代码块路线
│   │   ├─ 基础图（流程/时序/状态/ER/思维导图/Gantt/饼图/时间线/git图/用户旅程）
│   │   │   → diagram-mermaid（零依赖，GitHub 直接渲染）
│   │   ├─ UML/云架构/网络拓扑/安全/ArchiMate/BPMN/数据管道/IoT
│   │   │   → diagram-plantuml（专业图标库 9500+）
│   │   └─ 依赖树/调用图/包层级（需要细粒度边路由）
│   │       → diagram-graphviz（DOT 自动布局）
│   │
│   └─ 要独立文件分享 → 文件路线
│       ├─ 要可交互的成品（10 种图 / 一页讲解、双主题切换、点按钮导出、可分享给非技术同事）
│       │   → diagram-html（archify，HTML 文件 + 浏览器导出菜单）
│       └─ 要命令行直接产出图片文件（CI/批处理/嵌入不支持 SVG 的环境）
│           → diagram-image（fireworks，SVG + PNG 文件）
│
├─ 要内容向视觉（非结构图）
│   ├─ 单主题信息卡片（知识摘要/数据高亮/公告，编辑风排版）
│   │   → diagram-infocard（HTML/CSS 直接内嵌）
│   └─ 模板化信息图（KPI 看板/时间线/路线图/SWOT/漏斗/对比）
│       → diagram-infographic（KV 语法 + 58 个内置模板）
│
└─ 用户明确指定格式 → 直接走对应 skill
```

### 默认推荐（用户没明说时）

- **"画个流程图/时序图"** → `diagram-mermaid`（最轻量，零依赖，GitHub 渲染）
- **"画个 AWS 云架构"** → `diagram-plantuml`（云图标库）
- **"画个 SaaS 架构图，能分享出去"** → `diagram-html`（HTML 可分享）
- **"出个 SVG/PNG 文件给我"** → `diagram-image`（命令行出文件）
- **"画个依赖图/调用图"** → `diagram-graphviz`（DOT 自动布局，边路由最细）
- **"做张信息卡片"** → `diagram-infocard`（编辑风 HTML 卡片）
- **"做个信息图/看板/路线图"** → `diagram-infographic`（模板化 KV 语法）

## 各 skill 详细说明

### diagram-mermaid

11 种 Mermaid 图类型：flowchart / sequence / class / state / ER / Gantt / pie / mindmap / timeline / gitGraph / journey。

- **零依赖**：生成的代码块直接在 GitHub/Obsidian/VS Code 渲染
- **结构**：`SKILL.md` + `references/` (3 个深度文档) + `examples/` (11 个标准示例)
- **来源**：全新创建

### diagram-plantuml

9 大专业图领域：UML / Cloud (AWS/Azure/GCP/Alibaba/IBM/OpenStack/K8s) / Network / Security / ArchiMate / BPMN / Data Analytics / IoT / Mindmap。

- **9500+ mxgraph 图标**：覆盖 AWS/Azure/GCP/Cisco 等主流云厂商和网络设备
- **结构**：`SKILL.md` + `references/` (9 个领域文档) + `stencils/` (61 个图标索引) + `examples/` (9 个领域子目录)
- **来源**：合并自 markdown-viewer/skills 的 9 个 PlantUML 子技能

### diagram-html

10 种图类型：architecture / workflow / sequence / dataflow / lifecycle / erd / class / tree / timeline / waterfall；另支持把回答做成一页 **explainer**。

- **双主题切换**：暗/亮主题，按 T 键切换，跟随系统 prefers-color-scheme
- **导出菜单**：按 E 键打开，复制 PNG 到剪贴板，下载 PNG/JPEG/WebP/SVG，或导出 WebM 动图
- **校验闭环**：`bin/archify.mjs finalize` 串起 schema 校验、严格 check、真实浏览器 browser-check
- **结构**：`SKILL.md` + `bin/`（7 个）+ `renderers/`（10 种图渲染器 + 共享库）+ `explainer/` + `references/`（9 篇）+ `schemas/`（13 个 JSON schema）+ `examples/` + `assets/`
- **来源**：导入自 archify v3.4.0（基于 Cocoon-AI/architecture-diagram-generator v1.0 演化）

### diagram-image

**12 种视觉风格**：1–7 通用（flat-icon / dark-terminal / blueprint / notion-clean / glassmorphism / claude-official / openai）、8 dark-luxury（AI 手写 SVG）、9–12 工程专用（C4 Review Canvas / Cloud Fabric / Event Transit / Ops Pulse，各带可执行语义契约）。

- **命令行产出**：`scripts/fireworks.py`（`validate` / `render` / `check` / `export-png` / `export-html` / `animate`）
- **输出形态**：SVG（权威产物）、PNG、离线 HTML（pan/zoom + 下载）、GIF 动图
- **结构**：`SKILL.md` + `scripts/`（20 个）+ `templates/`（10 个 SVG 模板）+ `references/`（20 个）+ `schemas/`（输入契约）+ `assets/samples/` + `fixtures/`
- **来源**：导入自 fireworks-tech-graph v1.2.0

### diagram-graphviz

DOT 语言有向/无向图，自动布局。

- **结构**：`SKILL.md` + `references/syntax.md`
- **来源**：导入自 markdown-viewer/skills

### diagram-infocard

编辑风信息卡片，HTML/CSS 直接内嵌 Markdown（不用代码块包裹）。

- **结构**：`SKILL.md` + `layouts/`（36 个）+ `styles/`（29 个）
- **来源**：导入自 markdown-viewer/skills

### diagram-infographic

模板化信息图，空格分隔 KV 语法（非 YAML），58 个内置模板覆盖 KPI/时间线/路线图/SWOT/漏斗/对比/组织树/图表。

- **结构**：`SKILL.md` + `references/`（syntax / templates / examples）
- **来源**：导入自 markdown-viewer/skills

## diagram-html vs diagram-image 的关键区别

虽然 archify（diagram-html）也能通过浏览器手动导出 PNG，但与 fireworks（diagram-image）定位不同：

| 维度 | diagram-html (archify) | diagram-image (fireworks) |
|---|---|---|
| 主输出 | HTML 文件 | SVG/PNG 文件 |
| 图片生成方式 | 浏览器打开 HTML → 点导出菜单按钮 → 下载 | 命令行脚本直接产出文件 |
| 是否需要浏览器 | 只在校验/导出阶段需要 | 不需要（脚本直接出文件） |
| 是否可自动化 | 校验可自动化；浏览器导出需人工点击 | 是（CI/CD、批处理可调用） |
| 主题/风格 | 暗+亮双主题 + 双主题 SVG | 12 种风格 |
| 图类型 | 10 种 + explainer 一页讲解 | 10 种 |
| 接受 Mermaid 输入 | 是 | 否 |

**不重叠的部分**：
- diagram-html 独有：双主题切换、HTML 内导出菜单、复制到剪贴板、Mermaid 输入转换、explainer 页面、motion / WebM 导出
- diagram-image 独有：命令行直接出文件、12 种视觉风格、ER/use-case/timeline/comparison/agent-architecture 5 种额外图类型、GIF 动图

## 安装

把 7 个 skill 目录复制到对应平台的 skills 目录：

| 平台 | 安装目录 |
|---|---|
| Claude Code | `~/.claude/skills/` |
| Codex CLI | `~/.codex/skills/` |
| Copilot CLI | `~/.agents/skills/` |
| OpenCode | `~/.opencode/skills/` |

例如，安装到 Claude Code：

```bash
cp -r diagram-mermaid diagram-plantuml diagram-html diagram-image diagram-graphviz diagram-infocard diagram-infographic ~/.claude/skills/
```

## 设计文档

完整的方案设计（原生 4 个 skill 的选型理由、对比、路由决策、错误处理、测试方案；diagram-graphviz/diagram-infocard/diagram-infographic 为后续并入，不在该文档内）见 arch-diagram 上游仓库的 `docs/specs/2026-07-05-diagram-skill-family-design.md`（本仓库未拷入该文档）。

## 来源项目

| Skill | 来源项目 | 版本 | 上游 |
|---|---|---|---|
| diagram-mermaid | —（全新创建） | — | — |
| diagram-plantuml | markdown-viewer/skills (9 个 PlantUML 子技能合并) | — | https://github.com/markdown-viewer/skills |
| diagram-html | archify | v3.4.0 | https://github.com/tt-a1i/archify (基于 Cocoon-AI/architecture-diagram-generator v1.0) |
| diagram-image | fireworks-tech-graph | v1.2.0 | https://github.com/yizhiyanhua-ai/fireworks-tech-graph |
| diagram-graphviz | markdown-viewer/skills（上游目录名 `graphviz`，已合并为 documd-visuals） | 冻结于 2026-10 前 | https://github.com/markdown-viewer/skills |
| diagram-infocard | markdown-viewer/skills（上游目录名 `infocard`，已合并为 documd-visuals） | 冻结于 2026-10 前 | https://github.com/markdown-viewer/skills |
| diagram-infographic | markdown-viewer/skills（上游目录名 `infographic`，已合并为 documd-visuals） | 冻结于 2026-10 前 | https://github.com/markdown-viewer/skills |

## License

各 skill 沿用其来源项目的 license：

- `diagram-html`：**Apache-2.0**（archify v3.4.0；其中部分文件为 MIT，完整许可与第三方声明见 `LICENSE`、`LICENSE-MIT`、`NOTICE` 与 `THIRD_PARTY_NOTICES.md`）
- `diagram-mermaid`、`diagram-plantuml`、`diagram-image`：MIT（diagram-mermaid 为新建，无 license 限制）
- `diagram-graphviz`、`diagram-infocard`、`diagram-infographic`：复制自 markdown-viewer/skills 合并前的版本。当时仓库无 LICENSE 文件，README 声明 **GPL-3.0**（该声明是唯一依据）；上游现改为 `documd-visuals` 的 CC-BY-4.0，不适用于本仓库的冻结副本。使用/再分发请按 GPL-3.0 处理
