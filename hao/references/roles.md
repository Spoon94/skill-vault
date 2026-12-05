# 角色目录

pane label 的格式是 `hao-<name>-<role>`。角色说明「做什么」，档位决定「怎么派活」：
`top` 精简简报、默认输出不超过 15 行；`mid` 与 `low` 用同一份完整简报，`mid` 默认输出不超过 40 行，`low` 不限。
要新增角色，在对应小组的表里加一行即可。角色名 7–20 个小写字母，不含连字符（`-` 是 label 分隔符）。

## 决策 — top（规划、设计、终审）

| 角色 | 档位 | 职能组 | 职责 |
|---|---|---|---|
| `strategist` | top | 决策 | 方向判断、方案取舍 |
| `prodmanager` | top | 决策 | 需求与范围、优先级 |
| `planner` | top | 决策 | 把需求展开为规格与验收标准 |
| `architect` | top | 决策 | 整体架构与技术设计 |
| `arbiter` | top | 决策 | 最终审核与裁决 |

## 协调 — mid（拆解、衔接）

| 角色 | 档位 | 职能组 | 职责 |
|---|---|---|---|
| `projectmanager` | mid | 协调 | 拆解任务、排期、派活 |
| `orchestrator` | mid | 协调 | 多 agent 之间的路由与编排 |
| `techlead` | mid | 协调 | 拆解方案、指导实施、交付门禁 |
| `synthesizer` | mid | 协调 | 汇总多方结果，向上浓缩 |

## 设计评审 — mid（细化、初审）

| 角色 | 档位 | 职能组 | 职责 |
|---|---|---|---|
| `designer` | mid | 设计评审 | 细化设计、接口与数据结构 |
| `uxdesigner` | mid | 设计评审 | 交互与体验设计 |
| `reviewer` | mid | 设计评审 | 初审、代码评审 |
| `evaluator` | mid | 设计评审 | 评估产出质量、给出评分与依据 |
| `analyst` | mid | 设计评审 | 调研分析、定位问题 |
| `auditor` | mid | 设计评审 | 安全与合规审计 |

## 实施 — low（实现、优化）

| 角色 | 档位 | 职能组 | 职责 |
|---|---|---|---|
| `developer` | low | 实施 | 实现功能 |
| `frontenddeveloper` | low | 实施 | 前端实现 |
| `backenddeveloper` | low | 实施 | 后端实现 |
| `debugger` | low | 实施 | 定位并修复缺陷 |
| `refactorer` | low | 实施 | 重构与优化 |
| `testengineer` | low | 实施 | 编写测试、验证 |

## 支撑 — low（信息与基础设施）

| 角色 | 档位 | 职能组 | 职责 |
|---|---|---|---|
| `explorer` | low | 支撑 | 检索代码库 |
| `researcher` | low | 支撑 | 检索资料、调研 |
| `docwriter` | low | 支撑 | 文档、说明、示例 |
| `devopsengineer` | low | 支撑 | 部署、运维、基础设施 |
| `dataengineer` | low | 支撑 | 数据管道、存储 |
| `promptengineer` | low | 支撑 | 提示词设计与优化 |
| `memorycurator` | low | 支撑 | 知识与记忆的整理 |

## 默认编队

角色是目录里的条目；**编队**是为一个目标挑出的几个位置，每个位置填一个角色。默认编队有四个位置，其余角色作为同档位的替换。完整的流程、门禁和交接格式见 `workflow.md`。

| 编队 | 位置 | 角色 |
|---|---|---|
| `standard` | 协调者 `coordinator` | `orchestrator` |
| `standard` | 架构师 `architect` | `architect` |
| `standard` | 技术负责人 `techlead` | `techlead` |
| `standard` | 工作者 `worker` | `developer` |

- 工作者可以换成 `frontenddeveloper`、`backenddeveloper`、`testengineer`、`debugger`（返工）、`docwriter`（纯文档）。
- 目标大时，技术负责人一分为二：`projectmanager` 负责拆解与派活，`reviewer` 负责交付门禁。
- 需要专项门禁时加一个评审角色：`auditor`（安全）、`uxdesigner`（交互）、`analyst`（性能）、`evaluator`（质量评分）。
- 编队名和位置名只用小写字母（4–20 个），不含连字符：`-` 是 label 协议 `hao-<name>-<role>` 的分隔符，角色名、agent 名、编队名、位置名里都不能出现；在数据表里写了带连字符的键，hao 启动时会直接报错。
- 位置可以合并，门禁不能合并：定验收标准的人不能同时按它把关，写代码的人不能同时审这段代码。
