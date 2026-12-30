# A 阶段报告 —— 抓你游戏里"射击闭环"的真问题

在云主机上做完的（本地机离线，最新文件我从同源代码副本读：`<同源副本>`，
关键常量与本地 12-23 版已核对的 `rayHit` / `COOL_BASE` 一致）。

做法换了：这次**不写实现**，只写"必须成立的性质"。
每个函数返回 `1 = 性质被违反`，契约统一 `ensures = "result == 0"`——`deed gate` 报 FAIL 的那一刻，
它给出的 witness 就是现场证据。

新增 `tankdemo/src/balance.rs`（6 个性质函数）+ `tankdemo/examples/audit.rs`（把真实常量代进去打印结论）。

## 三条结论（都是数值级、可复算的）

### K1 瞄准预测半径 ≠ 炮弹判定半径 → 打 boss 时准星骗你

* 预测（`rayHit`，HTML:4344）：`< 2.2 * (e.s || 1)`
* 判定（`updateShells`）：`< 2.1`（固定，不随尺寸缩放）

| s | 预测半径 | 实际半径 | 差 | 后果 |
|---|---|---|---|---|
| 0.88（普通兵） | 1.936 | 2.100 | −0.164 | 预测**保守**：准星显示打不中，其实能中 |
| 1.12（boss） | 2.464 | 2.100 | **+0.364** | 预测**乐观**：准星显示能中，实际打空 |

boss 的 0.364 就是"看着必中、结果穿过去了"的那一圈。修正：判定半径改成 `2.2 * s`，两侧统一（`k1_preview_is_sound_fixed` 已 PASS）。

### K2 敌人 34 以内就开火，但炮弹只能飞 16.28

* 开火条件（`updateEnemy`）：`d < 34`
* 敌弹速度 `v = 7.4`，`life > 2.2` 自毁（`updateShells`）→ 射程 `7.4 × 2.2 = 16.28`

**16.28 ~ 34 这 17.72 个单位的窗口里，敌人一直在开火，但每一发都在半空自毁。**
你看到的"远处敌人疯狂开炮却打不着"不是错觉，是射程和开火距离没对齐。
修正二选一：开火距离收进射程，或把 `v` 提到 `34 / 2.2 ≈ 15.5`（顺便也让子弹看起来更像炮弹）。

### K3 贴身死区：敌人离得越近越打不中你

敌弹出生点在**它自己前方** `4.2 * s`（`updateEnemy` 的 `spawnShell(e.x + 4.2*s*f, ...)`），
之后只朝这个方向飞；而命中判定要求 `hypot(玩家 − 弹) < 2.1`。
玩家若在 `dist + 2.1 < 4.2*s` 处，弹的出生点已经在玩家**身后**，这一发永远追不上。

| s | 出生点 | 死区 |
|---|---|---|
| 0.88 | 3.696 | `dist < 1.596` |
| 1.12 | 4.704 | `dist < 2.604` |

玩家自己没这个问题——`fire()` 里有 `hypot < 3.4` 的 pointBlank 直接判命中。
**敌人没有这个兜底，所以贴身是玩家的绝对安全区**，还能白嫖 3.4 内的必中。
修正：给敌人也补一条贴身直接判命中（`k3_point_blank_gap_fixed` 在真实尺寸域内已 PASS）。

## 门禁现场

```
TRUST REPORT (P1 / Rust)   tankdemo
13 个函数 · proved 0 / tested 8 / assumed 0 / unproven 5
  unproven ✗ k1_preview_is_sound            违约：后置条件
  unproven ✗ k2_fire_range_is_covered       违约：后置条件
  unproven ✗ k3_point_blank_gap             违约：后置条件
  tested   ✓ k1_preview_is_sound_fixed
  tested   ✓ k2_fire_range_is_covered_fixed
  tested   ✓ k3_point_blank_gap_fixed
  tested   ✓ ray_hit_distance / cooldown_after / lead_x / spawn_gap / hp_after / walk_mult
GATE: FAIL（三条真问题）
```

witness（fuzz 现场）：

```
k1_preview_is_sound(s=1)                        → 后置条件破
k2_fire_range_is_covered(fire_range=77.75)      → 后置条件破
k3_point_blank_gap(dist=1, s=1)                 → 后置条件破
```

## 审计表（`cargo run --release --example audit`）

```
K1  s=0.88  预测 1.936  实际 2.100  差 -0.164  → 预测保守
    s=1.12  预测 2.464  实际 2.100  差 +0.364  → 预测乐观：显示能中，实际打空
K2  敌弹射程 16.28   开火距离 34.0   空响区间 16.28~34.0（长 17.72）
K3  s=0.88 出生点 3.696 死区 dist<1.596    s=1.12 出生点 4.704 死区 dist<2.604
```

## 顺手发现的 mutate 假阳（C 任务的证据）

对三个"修正版"做变异测试，还剩 3 个幸存者，全是这种：

```
if (preview - actual).abs() > 1.0e-4   ⇒  >=
let covered = dist <= point_blank || …  ⇒  dist < point_blank
let effective = if fire_range < reach   ⇒  <=
```

浮点连续取值下 `>` 与 `>=` 只在单点上不同，测度为零——**这是等价变异体，不是契约松**。
mutate 现在认不出，会虚报三条"偏松"。这就是 C 任务要处理的：给变异加"等价类判定"
（同值域上抽样对比变异前后输出，全等则判等价、不计入存活）。

## 一个踩到的工具短板（已记录）

`deed fuzz` 生成测试时按 `tankdemo::函数名` 找符号，不认模块路径 `tankdemo::balance::k1_…`。
这次靠 `pub use balance::*;` 在 crate 根重导出绕过。正式的修法在 scan 里记 `module_path`，
那是 P1 的一个小项，不影响结论。

## 这轮说明什么

1. **A 做成了**：契约不写实现、只写性质，也能在真实游戏数值上抓到三个具体缺陷，且都带可复算的数字。
2. 三个问题都不是"崩了"，都是**能玩但不对**——这种 bug 靠玩是感觉不到的，靠类型系统也查不出来，
   它们正好落在"契约该管、测试写不出来"的那一层。
3. 边界情况：K1/K3 的 s 只取 0.88/1.12 两个值，我把 `requires` 收到 `[0.8, 1.2]` 才让修正版成立——
   **契约的适用域必须自己写清楚**，写宽了它会告诉你"还有缝"。
