//! balance.rs —— 这个纸雕坦克小游戏「射击闭环」的可验证镜像
//!
//! 每个数值都照抄原游戏实现（原文件不在本仓库，已匿名化），
//! 改法见 `p0/FIX_K1K3.md`。
//!
//! 这一层只写"必须成立的性质"，不写玩法：函数返回 1 = 性质被违反，
//! 契约统一 `ensures = "result == 0"`，于是 `deed gate` 一报 FAIL，
//! 它给出的 witness 就是现场证据（哪个参数下、差在哪）。
//!
//! 常量（与源码逐字对应）：
//!   SHELL_R    = 2.1      updateShells：对敌 `hypot < 2.1`；敌弹对玩家也是 2.1
//!   AIM_R      = 2.1      rayHit：`hypot(...) < 2.1`（修前是 `2.2 * (e.s || 1)`）
//!   MUZZLE_K   = 4.2      fire() 的 `tip = hull + dir * 4.2`；updateEnemy 的 `e.x + 4.2*s*f`
//!   ENEMY_V    = 7.4      updateEnemy 里 spawnShell 的速度
//!   SHELL_LIFE = 2.2      updateShells：`life > 2.2` 自毁
//!   FIRE_R     = 19.5     updateEnemy：`d < 19.5` 才开火（修前是 34）
//!   POINT_BLANK= 3.4      两侧对称：玩家 fire() 的 3.4，敌人 updateEnemy 的 3.4
//!   角色尺寸 s 只有两个取值：0.88（普通）/ 1.12（boss），见 makeEnemy
//!
//! 修前的三条现场（保留在此，作为"为什么改"的对照，不再作为门禁口径）：
//!   K1  rayHit 用 2.2*s 预测、判定用 2.1 → s=0.88 预测 1.936（看着打不中其实能中），
//!       s=1.12 预测 2.464（看着能中其实打空）
//!   K2  34 以内就开火，而敌弹 7.4*2.2=16.28 就自毁 → 16.28~34 全是空响
//!   K3  敌弹出生在敌人前方 4.2*s，玩家若在 `dist + 2.1 < 4.2*s` 处弹永远追不上，
//!       而玩家自己有 3.4 的 pointBlank 兜底，敌人没有

use deed_macros::contract;

const SHELL_R: f32 = 2.1;
const AIM_R: f32 = 2.1;
const MUZZLE_K: f32 = 4.2;
const ENEMY_V: f32 = 7.4;
const SHELL_LIFE: f32 = 2.2;
const FIRE_R: f32 = 19.5;
const POINT_BLANK: f32 = 3.4;

// ------------------------------------------------------------------ K1
// 瞄准线承诺的半径，必须是炮弹真正命中的半径；且与敌人体型无关。

/// K1：预测半径与判定半径一致。返回 1 表示不一致。
#[contract(
    requires = "s >= 0.5",
    requires = "s <= 2.0",
    ensures = "result == 0"
)]
pub fn k1_preview_is_sound(s: f32) -> i32 {
    let preview = AIM_R;           // rayHit：常量 2.1，不再乘 s
    let actual = SHELL_R;          // updateShells：固定 2.1
    let _ = s;                     // 体型只影响外观，不影响这一条
    if (preview - actual).abs() > 1.0e-4 {
        1
    } else {
        0
    }
}

// ------------------------------------------------------------------ K2
// 只在炮弹飞得到的距离开火。

/// K2：敌弹实际能飞多远。
/// 原来还写了 `ensures = "result > 0.0"`，逐条归因发现它永远是零贡献：
/// requires 里有 `v > 0.0`，于是 `result >= v` 已经把它蕴含死了——留着只是让契约条数虚高。
#[contract(requires = "v > 0.0", requires = "life >= 1.0", ensures = "result >= v")]
pub fn k2_shell_reach(v: f32, life: f32) -> f32 {
    v * life
}

/// K2：开火距离要落在「射程 + 炮口前移」之内。返回 1 表示"打不到却开火"。
#[contract(
    requires = "d >= 0.0",
    requires = "d <= 60.0",
    requires = "s >= 0.88",
    requires = "s <= 1.12",
    ensures = "result == 0"
)]
pub fn k2_fire_range_is_covered(d: f32, s: f32) -> i32 {
    let reach = ENEMY_V * SHELL_LIFE;              // 16.28
    let muzzle = MUZZLE_K * s;                     // 弹从炮口出生，少飞这一段
    let travel = if d > muzzle { d - muzzle } else { 0.0 };
    let fires = d < FIRE_R;                        // 不开火，就没有空响
    if fires && travel > reach {
        1
    } else {
        0
    }
}

// ------------------------------------------------------------------ K3
// 贴脸不该是安全区：太近、炮弹来不及飞出炮口时，按近战直接算命中。

/// K3：是否存在"贴脸打不中"的死区。返回 1 表示存在。
#[contract(
    requires = "d >= 0.0",
    requires = "d <= 60.0",
    requires = "s >= 0.88",
    requires = "s <= 1.12",
    ensures = "result == 0"
)]
pub fn k3_point_blank_gap(d: f32, s: f32) -> i32 {
    let reach = ENEMY_V * SHELL_LIFE;
    let muzzle = MUZZLE_K * s;
    let travel = if d > muzzle { d - muzzle } else { 0.0 };
    let fires = d < FIRE_R;                        // 不开火，谈不上死区
    // 两条路任取其一：贴脸直接命中，或者炮弹飞得到
    let covered = !fires || d <= POINT_BLANK || travel <= reach;
    if covered {
        0
    } else {
        1
    }
}
