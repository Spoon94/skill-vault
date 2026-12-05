# 根 README 概览/组合两节与配图更新方案（orion，2026-12-05）

> 状态：方案已获用户批准实施前的评审版本。分支 docs/agents-md（并入 #25）。

## 1. Skill overview（README.md:27 / README.zh.md:27）

保留“讲解 → 渲染 → 打磨”三条内容线，并列补充一条正交的**多 agent 协作与编排线**：
`herdr`（pane/进程原语）→ `hao`（角色目录、编队、G0–G4 门禁、跨机状态与项目聚合）→ `hao-team`（Plan-then-Apply 薄编排层）。
内容线管“单份产物怎么做好”，协作线管“多 agent 如何跨 pane/跨机分工与验收”，编队内任意成员均可调用其余技能。

## 2. Combining skills（README.md:33-40 / README.zh.md:33-40）

第 33 行后追加多 agent 编队路径：
- 建队编排（hao-team 4 问向导与确认 → herdr 建 pane/启 agent → hao formation 挂编队）→ G0–G4 门禁交付（G0 定范围 → G1 方案门禁 → G2 拆卡验收 → G3 终审 → G4 人工合并；跨机成员用 hao list --all-machines 聚合）。
Key points 追加一条：单技能组合是在单个 agent 内串行打磨一份产物；多 agent 编队是把复杂任务按角色与门禁拆给多个 pane 协作。小活走轻量不建队，建队后任一角色仍可用 show-me / diagram-* / falsify / clarify 打磨自身产物。

## 3. 四张 SVG 改法（中英 skill-map.{svg,zh.svg} 与 skill-pipeline.{svg,zh.svg} 同步）

### A. skill-map.svg / skill-map.zh.svg
- 画布高度 1050 → 1210（viewBox="0 0 1000 1210"），副标题改为“上方：内容三条线 + 多 agent 协作编排线 · 下方：工具技能”。
- 原三列不变；下方插入整宽“协作编排带”（x=40,y=516,w=920,h=136,fill="#ede9fe"），标题 `Multi-agent collaboration · team up, gate & aggregate` / `多 agent 协作与编排 · 建队、门禁与跨机聚合`。
- 带内横排 3 卡 + 2 条右箭头：
  - 卡1 `herdr`｜Panes & agents · local + SSH / 终端与进程 · 本机/远端 SSH
  - 卡2 `hao`｜Roles · formations · G0–G4 · cross-machine / 角色 · 编队 · G0–G4 门禁 · 跨机聚合
  - 卡3 `hao-team`｜4-step wizard · runtime probe · confirm / 4 问向导 · 现场探测 · 确认落地
  - 底注：与内容三条线正交，编队成员均可调用上方技能。
- 原分隔线及下方全部工具分类整体下移 +160px；Ops & tools 行补齐 hao · hao-team。

### B. skill-pipeline.svg / skill-pipeline.zh.svg
- 画布高度 460 → 700（viewBox="0 0 1000 700"）；标题/副标题更新为涵盖“单 agent 产物流水线 + 多 agent G0–G4 协作”。
- 原 4 步不变，左上加轨道标 `Track A · Single-agent deliverable` / `路径 A · 单 agent 产物打磨`。
- 加横分隔线与 `Track B · Multi-agent gated collaboration (G0–G4)` / `路径 B · 多 agent 编队协作（G0–G4 门禁）`。
- 放 4 节点 + 3 条右箭头：Form team（hao-team → herdr / 建队编排）→ G0 scope/G0 定范围 → G1 Plan gate（hao formation / G1 方案门禁）→ ask/wait/派活等待 → G2 Build & verify（hao ask · status · --all-machines / G2 实施验收）→ G3 review/G3 终审 → G3–G4 Ship（human merge / G3–G4 人工合并）。
- 注记：路径 B 任一角色均可调用路径 A 技能打磨自身产物。

## 4. 数字核对

- 标题 63 → **64**：65 个 SKILL.md 中含 1 个脚手架 anthropics/template（不列入索引），可用技能实为 64，与 README 索引 14+19+5+6+8+12=64 一致。
- skill-map 的 `anthropics (18)` / `anthropics 18 个` 改为 **17**（与 anthropics/skills/* 实际 17 个对齐）。
