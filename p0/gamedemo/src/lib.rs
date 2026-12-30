//! gamedemo —— 一个「像游戏代码」的小 crate，用来当 P2 的真实代码替身
//!
//! 全部用整数网格坐标（塔防/坦克类的常见做法），所以 `deed fuzz` 能自动喂输入。
//! 里面埋了一个很典型的 bug，还有一个**故意写得太松的契约**，
//! 后者是 `deed mutate` 唯一能抓出来的东西。

use deed_macros::contract;

/// 减速：每次 tick 掉 20，最低到 0。
/// BUG：速度小于 20 时会变成负数——人力测试常常只测大速度。
#[contract(
    requires = "speed >= 0",
    ensures = "result >= 0",
    ensures = "result <= speed"
)]
pub fn decel(speed: i32) -> i32 {
    speed - 20
}

/// 血量夹取：写对了。
#[contract(
    requires = "max_hp >= 0",
    ensures = "result >= 0",
    ensures = "result <= max_hp",
    ensures = "!(hp >= 0 && hp <= max_hp) || result == hp"
)]
pub fn clamp_hp(hp: i32, max_hp: i32) -> i32 {
    if hp < 0 {
        0
    } else if hp > max_hp {
        max_hp
    } else {
        hp
    }
}

/// 曼哈顿距离：写对了。
#[contract(
    requires = "true",
    ensures = "result >= 0",
    ensures = "result >= ax - bx || result >= bx - ax"
)]
pub fn manhattan(ax: i32, ay: i32, bx: i32, by: i32) -> i32 {
    let dx = (ax as i64 - bx as i64).abs();
    let dy = (ay as i64 - by as i64).abs();
    (dx + dy).min(i32::MAX as i64) as i32
}

/// 追击一步：每 tick 向目标挪 1 格。
/// 契约**故意写得很松**（只卡了个 ±2000 的范围），实现也打了个同样的夹子——
/// 于是把 1 改成 2 之类的变异，契约完全感知不到。这就是 mutate 要抓的。
#[contract(
    requires = "true",
    ensures = "result >= -2000",
    ensures = "result <= 2000"
)]
pub fn chase_step(pos: i32, target: i32) -> i32 {
    let next = if target > pos { pos + 1 } else { pos - 1 };
    next.clamp(-2000, 2000)
}

/// 伤害结算：写对了。
#[contract(
    requires = "armor >= 0",
    requires = "atk >= 0",
    ensures = "result >= 0",
    ensures = "result <= armor"
)]
pub fn damage_after(armor: i32, atk: i32) -> i32 {
    (armor.saturating_sub(atk)).max(0)
}
