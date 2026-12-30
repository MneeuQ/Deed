//! tankdemo —— 一个纸雕坦克小游戏的数值核。
//! 数值逐行移植过来，挂上契约，用 deed gate / mutate 体检。
//!
//! 每条函数上方标了它在原实现里的位置（行号），便于对照。移植原则：
//!   * 语义一字不改（同样的公式、同样的常量、同样的边界）
//!   * 只把副作用（画图、音效、全局变量）剥掉，留下纯数值部分
//!   * 原代码里的 `return` 改写成单出口（deed 的宏禁止 return，见 deed-macros 文档）

pub mod balance;

use deed_macros::contract;

/// ← HTML:4337 `rayHit()` —— 炮弹沿射线走，第一个撞上的坦克距离多远。
/// 返回命中距离；没命中返回 -1。原代码用 `Math.hypot(...) < 2.2 * (e.s || 1)`。
#[contract(
    requires = "radius >= 0.0",
    ensures = "result == -1.0 || (result >= 1.0 && result <= 46.0)",
    // 命中距离必须等于「目标向量在射线方向上的投影」——这一条才真正钉住几何
    ensures = "result == -1.0 || result == rx * dx + rz * dz",
    // 而且命中点必须真的落在命中半径内（只用外部可观测量表达，不引用内部变量）
    ensures = "result == -1.0 || ((rx - dx * result) * (rx - dx * result) + (rz - dz * result) * (rz - dz * result)).sqrt() < radius"
)]
pub fn ray_hit_distance(rx: f32, rz: f32, dx: f32, dz: f32, radius: f32) -> f32 {
    // K1 的源头：调用方传进来的是「预测半径」(AIM_K*s)，而 updateShells 的判定用的是
    // 固定 SHELL_R；两者不一致时，瞄准提示会和实际命中判定打架。契约写在 balance.rs。
    let tt = rx * dx + rz * dz;
    let px = rx - dx * tt;
    let pz = rz - dz * tt;
    let in_range = tt >= 1.0 && tt <= 46.0;
    let on_axis = (px * px + pz * pz).sqrt() < radius;
    if in_range && on_axis {
        tt
    } else {
        -1.0
    }
}

/// ← HTML:4457 `fire()` 里的射速冷却：
/// `COOL_BASE * pow(0.78, rateStacks) * (sqAlive === SQ_MAX ? 0.9 : 1)`，COOL_BASE = 0.55
#[contract(
    requires = "stacks >= 0",
    requires = "stacks <= 6",
    requires = "squad_full == 0 || squad_full == 1",
    ensures = "result > 0.0",
    ensures = "result <= 0.55",
    // 满班组一定比不满的时候更快（严格小于）——这条只描述性质，不抄公式
    ensures = "squad_full == 0 || result < 0.55 * 0.78_f32.powi(stacks)"
)]
pub fn cooldown_after(stacks: i32, squad_full: i32) -> f32 {
    let base = 0.55_f32 * 0.78_f32.powi(stacks);
    if squad_full == 1 {
        base * 0.9
    } else {
        base
    }
}

/// ← HTML:4294 `lockPoint()` 的提前量：把炮口指向「目标位置 + 目标速度 × 飞行时间 × 0.92」。
/// `ux = (hx - ex) / d`，`tf = d / SHV`，返回 x 分量。
///
/// 注意 requires 里的那一条 `(hx - ex).abs() <= dist`：原代码里 `d` 就是两点距离，
/// 所以 `ux` 天然是单位向量；移植到纯函数后这个几何前提必须自己写出来，
/// 否则 fuzz 会喂一组「hx 离 ex 很远、dist 却很小」的输入，`ux` 爆掉，契约当场破。
#[contract(
    requires = "dist > 0.0",
    requires = "shv > 0.0",
    requires = "spd >= 0.0",
    requires = "(hx - ex).abs() <= dist",
    ensures = "result >= ex - (spd * (dist / shv) * 0.92 + 1.0e-3)",
    ensures = "result <= ex + (spd * (dist / shv) * 0.92 + 1.0e-3)",
    // 提前量必须和目标的偏移同向：把符号写反了，这条会立刻炸
    ensures = "(result - ex) * (hx - ex) >= 0.0"
)]
pub fn lead_x(ex: f32, hx: f32, dist: f32, shv: f32, spd: f32) -> f32 {
    let ux = (hx - ex) / dist;
    ex + ux * spd * (dist / shv) * 0.92
}

/// ← HTML:4322 `spawnGap = Math.max(1.5, 3.2 - kills * 0.12)` —— 刷怪间隔
#[contract(
    requires = "kills >= 0",
    ensures = "result >= 1.5",
    ensures = "result <= 3.2",
    // 逐条归因补的：没有这条，把 3.2 改成 -3.2 的变异体（间隔恒为 1.5）能大摇大摆活下来——
    // 上下界都满足。这条钉住「还没触底时必须高于底」
    ensures = "kills >= 15 || result > 1.5"
)]
pub fn spawn_gap(kills: i32) -> f32 {
    (3.2 - kills as f32 * 0.12).max(1.5)
}

/// ← HTML:4317 `hitEnemy()` 的数值核：`e.hp -= 1`，hp 到 0 判死。
#[contract(requires = "hits >= 0", ensures = "result == hp - hits")]
pub fn hp_after(hp: i32, hits: i32) -> i32 {
    hp - hits
}

/// ← HTML:4267 `H.walkMul = 1 + 0.26 * speedStacks`
/// 原来还有 `ensures = "result <= 1.78"`：requires 里 `stacks <= 3`，
/// 于是 1.78 只是 1 + 0.26*3 的算术结果，永远成立——逐条归因给 0 贡献，按规矩删掉。
#[contract(
    requires = "stacks >= 0",
    requires = "stacks <= 3",
    ensures = "result >= 1.0",
    // 逐条归因补的边界锚点：光有下界时，把 `*` 改成 `/` 的变异体（1 + 0.26/stacks，
    // 最大值只有 1.26）能活下来。钉住域的右端点，它就没地方躲了。
    ensures = "stacks != 3 || (result - 1.78).abs() < 1.0e-6"
)]
pub fn walk_mult(stacks: i32) -> f32 {
    1.0 + 0.26 * stacks as f32
}
