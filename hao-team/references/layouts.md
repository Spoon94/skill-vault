# 布局预设与测宽

本页只回答“pane 怎么切、每格多大”。所有命令里的 `<dir>` 由确认表给出；每个 pane 的切分都带 `--cwd <dir>`，让新 pane 一开就在工作目录。

## 比例原则

- 默认等分，不偏向哪一格。
- 只有用户明确要求某一格更大时，才用非等分。
- `--ratio R` 是**原 pane 保留的比例**：向右切留左边，向下切留上边。`0.5` 表示原 pane 保留一半。

## 三套预设

### 1. 主从左右（3 pane，推荐 `compact`）

```text
| 协调/设计 w1:p1 | 实施 A w1:p2 |
|                  | 实施 B w1:p3 |
```

```bash
herdr pane split w1:p1 --direction right --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p2 --direction down --ratio 0.5 --cwd <dir> --no-focus
```

角色落位：`w1:p1` 协调/设计，`w1:p2` 实施 A，`w1:p3` 实施 B。左右 50/50，右侧上下 50/50。

### 2. 田字四格（4 pane，推荐 `standard`）

```text
| A w1:p1 | B w1:p2 |
| C w1:p3 | D w1:p4 |
```

```bash
herdr pane split w1:p1 --direction right --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p1 --direction down --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p2 --direction down --ratio 0.5 --cwd <dir> --no-focus
```

角色落位：协调/设计放 A，实施与专项评审放 B、C、D。2×2 各 50/50。

### 3. 一主多工（4–5 pane）

4 pane：左 1 右 3。

```text
| 协调/设计 w1:p1 | 实施 A w1:p2 |
|                  | B w1:p3     |
|                  | 评审 w1:p4  |
```

```bash
herdr pane split w1:p1 --direction right --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p2 --direction down --ratio 0.33 --cwd <dir> --no-focus
herdr pane split w1:p3 --direction down --ratio 0.5 --cwd <dir> --no-focus
```

5 pane：左 2 右 3。

```text
| 协调 w1:p1 | 实施 A w1:p2 |
| 设计 w1:p3 | B / 评审 w1:p4/p5 |
```

```bash
herdr pane split w1:p1 --direction right --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p1 --direction down --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p2 --direction down --ratio 0.33 --cwd <dir> --no-focus
herdr pane split w1:p4 --direction down --ratio 0.5 --cwd <dir> --no-focus
```

5 pane 时，左列放核心协调与设计/把关角色，右列放实施与专项评审角色。

## 不预设与复用

- 不预设 pane 数量或固定角色落位；按本次人数和角色选预设。
- 已有空 shell pane 可以复用：跳过对应的 `split`，直接记下它的 pane id。
- tab 名不唯一；创建后记 `tab_id` 与 `root_pane.pane_id`，不靠名字反查。

## 超人数与小终端

- `>5` pane：先提示拆双 tab，等用户同意；不强制。
- tab 宽度 `<160` 列：提示换布局；绝不连续切 3 个竖列。
- 建队后运行 `herdr pane layout --pane w1:p1`，读每格 `rect.width` 与 `rect.height`。
- 任一格 `<40` 列或 `<20` 行：提示换布局或拆 tab。
- 微调宽窄与 zoom 留给人做；agent 不猜用户偏好。
