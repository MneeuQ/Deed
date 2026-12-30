# tankdemo 契约清单

改这个 crate 的代码之前，先看这些「已经答应出去的性质」。
每条的兑现状态见信任表（`deed gate --md`）。

## `k1_preview_is_sound`

src/balance.rs:46

- 前提：`s >= 0.5`
- 前提：`s <= 2.0`
- 承诺：`result == 0`

## `k2_shell_reach`

src/balance.rs:64

- 前提：`v > 0.0`
- 前提：`life >= 1.0`
- 承诺：`result >= v`

## `k2_fire_range_is_covered`

src/balance.rs:76

- 前提：`d >= 0.0`
- 前提：`d <= 60.0`
- 前提：`s >= 0.88`
- 前提：`s <= 1.12`
- 承诺：`result == 0`

## `k3_point_blank_gap`

src/balance.rs:99

- 前提：`d >= 0.0`
- 前提：`d <= 60.0`
- 前提：`s >= 0.88`
- 前提：`s <= 1.12`
- 承诺：`result == 0`

## `ray_hit_distance`

src/lib.rs:23

- 前提：`radius >= 0.0`
- 承诺：`result == -1.0 || (result >= 1.0 && result <= 46.0)`
- 承诺：`result == -1.0 || result == rx * dx + rz * dz`
- 承诺：`result == -1.0 || ((rx - dx * result) * (rx - dx * result) + (rz - dz * result) * (rz - dz * result)).sqrt() < radius`

## `cooldown_after`

src/lib.rs:49

- 前提：`stacks >= 0`
- 前提：`stacks <= 6`
- 前提：`squad_full == 0 || squad_full == 1`
- 承诺：`result > 0.0`
- 承诺：`result <= 0.55`
- 承诺：`squad_full == 0 || result < 0.55 * 0.78_f32.powi(stacks)`

## `lead_x`

src/lib.rs:74

- 前提：`dist > 0.0`
- 前提：`shv > 0.0`
- 前提：`spd >= 0.0`
- 前提：`(hx - ex).abs() <= dist`
- 承诺：`result >= ex - (spd * (dist / shv) * 0.92 + 1.0e-3)`
- 承诺：`result <= ex + (spd * (dist / shv) * 0.92 + 1.0e-3)`
- 承诺：`(result - ex) * (hx - ex) >= 0.0`

## `spawn_gap`

src/lib.rs:88

- 前提：`kills >= 0`
- 承诺：`result >= 1.5`
- 承诺：`result <= 3.2`
- 承诺：`kills >= 15 || result > 1.5`

## `hp_after`

src/lib.rs:94

- 前提：`hits >= 0`
- 承诺：`result == hp - hits`

## `walk_mult`

src/lib.rs:109

- 前提：`stacks >= 0`
- 前提：`stacks <= 3`
- 承诺：`result >= 1.0`
- 承诺：`stacks != 3 || (result - 1.78).abs() < 1.0e-6`

