# Root README overview/combining sections and image update plan (the architect, 2026-12-05)

> Status: review version of the plan before the user approved implementation. Branch: the feature branch (merged into #25).

## 1. Skill overview (README.md:27 / README.zh.md:27)

Keep the three content tracks "explain → render → polish" and add an orthogonal **multi-agent collaboration and orchestration track** alongside them:
`herdr` (pane/process primitives) → `hao` (role catalog, formations, G0–G4 gates, cross-machine status and project aggregation) → `hao-team` (thin Plan-then-Apply orchestration layer).
The content tracks govern "how to make a single deliverable well"; the collaboration track governs "how multiple agents divide work and accept results across panes and machines"; any member of a formation may invoke the other skills.

## 2. Combining skills (README.md:33-40 / README.zh.md:33-40)

After line 33, add the multi-agent formation path:
- Team formation and orchestration (hao-team 4-question wizard and confirmation → herdr creates panes/starts agents → hao formation attaches the formation) → G0–G4 gated delivery (G0 scope setting → G1 plan gate → G2 task-card acceptance → G3 final review → G4 human merge; cross-machine members are aggregated with hao list --all-machines).
Key points adds one item: single-skill combination polishes one deliverable serially inside one agent; multi-agent formation assigns complex tasks to multiple panes by role and gate. Small tasks stay lightweight without a team; after forming a team, any role can still use show-me / diagram-* / falsify / clarify to polish its own output.

## 3. Four SVG edits (sync English and Chinese skill-map.{svg,zh.svg} and skill-pipeline.{svg,zh.svg})

### A. skill-map.svg / skill-map.zh.svg
- Canvas height 1050 → 1210 (viewBox="0 0 1000 1210"); subtitle becomes "Top: three content tracks + multi-agent collaboration/orchestration track · Bottom: tool skills".
- The original three columns stay; below them insert a full-width "collaboration/orchestration band" (x=40,y=516,w=920,h=136,fill="#ede9fe"), title `Multi-agent collaboration · team up, gate & aggregate` / `Multi-agent collaboration and orchestration · team formation, gates, and cross-machine aggregation`.
- In the band, lay out 3 cards + 2 right arrows horizontally:
  - Card 1 `herdr` | Panes & agents · local + SSH / Terminal and processes · local/remote SSH
  - Card 2 `hao` | Roles · formations · G0–G4 · cross-machine / Roles · formations · G0–G4 gates · cross-machine aggregation
  - Card 3 `hao-team` | 4-step wizard · runtime probe · confirm / 4-question wizard · live probe · confirm and apply
  - Footnote: orthogonal to the three content tracks; any formation member may invoke the skills above.
- Move the original separator and all tool categories below down by +160px; fill in hao · hao-team in the Ops & tools row.

### B. skill-pipeline.svg / skill-pipeline.zh.svg
- Canvas height 460 → 700 (viewBox="0 0 1000 700"); update title/subtitle to cover "single-agent deliverable pipeline + multi-agent G0–G4 collaboration".
- The original 4 steps stay; at top-left add the track label `Track A · Single-agent deliverable` / `Track A · single-agent deliverable polishing`.
- Add a horizontal separator and `Track B · Multi-agent gated collaboration (G0–G4)` / `Track B · multi-agent formation collaboration (G0–G4 gates)`.
- Place 4 nodes + 3 right arrows: Form team (hao-team → herdr / team formation) → G0 scope / G0 scope setting → G1 Plan gate (hao formation / G1 plan gate) → ask/wait/dispatch wait → G2 Build & verify (hao ask · status · --all-machines / G2 implementation acceptance) → G3 review / G3 final review → G3–G4 Ship (human merge / G3–G4 human merge).
- Note: any role on Track B may invoke Track A skills to polish its own output.

## 4. Number checks

- Title count 63 → **64**: the 65 SKILL.md files include 1 scaffold, anthropics/template (not listed in the index), leaving 64 actual skills, matching the README index 14+19+5+6+8+12=64.
- Change skill-map's `anthropics (18)` / `anthropics 18` to **17** (matching the actual 17 items under anthropics/skills/*).
