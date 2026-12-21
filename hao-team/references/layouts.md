# Layout presets and width measurement

This page only answers "how to split panes and how large each cell is". Every `<dir>` in the commands comes from the confirmation table; every pane split passes `--cwd <dir>` so new panes start in the working directory.

## Ratio principle

- Split equally by default; favor no cell.
- Use unequal ratios only when the user explicitly asks for a larger cell.
- `--ratio R` is the **fraction kept by the original pane**: splitting right keeps the left side, splitting down keeps the top side. `0.5` means the original pane keeps half.

## Three presets

### 1. Primary with two right panes (3 panes, recommended for `compact`)

```text
| Coordinator/design w1:p1 | Implementation A w1:p2 |
|                          | Implementation B w1:p3 |
```

```bash
herdr pane split w1:p1 --direction right --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p2 --direction down --ratio 0.5 --cwd <dir> --no-focus
```

Role placement: `w1:p1` coordinator/design, `w1:p2` implementation A, `w1:p3` implementation B. Left/right 50/50, right column top/bottom 50/50.

### 2. Four-cell grid (4 panes, recommended for `standard`)

```text
| A w1:p1 | B w1:p2 |
| C w1:p3 | D w1:p4 |
```

```bash
herdr pane split w1:p1 --direction right --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p1 --direction down --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p2 --direction down --ratio 0.5 --cwd <dir> --no-focus
```

Role placement: coordinator/design in A, implementation and special review in B, C, D. 2x2 cells are each 50/50.

### 3. One lead, many workers (4-5 panes)

4 panes: 1 left, 3 right.

```text
| Coordinator/design w1:p1 | Implementation A w1:p2 |
|                          | B w1:p3                |
|                          | Review w1:p4           |
```

```bash
herdr pane split w1:p1 --direction right --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p2 --direction down --ratio 0.33 --cwd <dir> --no-focus
herdr pane split w1:p3 --direction down --ratio 0.5 --cwd <dir> --no-focus
```

5 panes: 2 left, 3 right.

```text
| Coordinator w1:p1 | Implementation A w1:p2 |
| Design w1:p3      | B / Review w1:p4/p5    |
```

```bash
herdr pane split w1:p1 --direction right --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p1 --direction down --ratio 0.5 --cwd <dir> --no-focus
herdr pane split w1:p2 --direction down --ratio 0.33 --cwd <dir> --no-focus
herdr pane split w1:p4 --direction down --ratio 0.5 --cwd <dir> --no-focus
```

With 5 panes, put core coordination and design/gate roles in the left column, implementation and special review roles in the right column.

## No preset and reuse

- Do not preset pane count or fixed role placement; pick a preset by this run's headcount and roles.
- Existing empty shell panes can be reused: skip the matching `split` and record its pane id directly.
- Tab names are not unique; after creation record `tab_id` and `root_pane.pane_id`, do not look them up by name.

## Over headcount and small terminals

- `>5` panes: first propose splitting into two tabs and wait for user consent; not mandatory.
- Tab width `<160` columns: suggest another layout; never split 3 vertical columns in a row.
- After forming the team run `herdr pane layout --pane w1:p1` and read each cell's `rect.width` and `rect.height`.
- Any cell `<40` columns or `<20` rows: suggest another layout or tab split. A local or remote `#trusted` pane has a hard floor of `>=80` columns (narrower or unknown width is refused with exit 11); pane/tab layout only manages capacity and is never an isolation boundary.
- Fine width adjustments and zoom are left to the human; agents do not guess user preferences.
