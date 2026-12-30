//! 把游戏里的真实常量代进去，打印三处审计结论（给人看的那张表）。
//! 「修前」一栏是历史数值（照旧源码照抄），「现在」一栏调用的是当前游戏源码的镜像。
use tankdemo::balance::{
    k1_preview_is_sound, k2_fire_range_is_covered, k2_shell_reach, k3_point_blank_gap,
};

fn main() {
    println!("AUDIT —— 纸雕坦克 · 射击闭环");
    println!("{}", "-".repeat(70));

    println!("K1 瞄准预测半径 vs 炮弹判定半径");
    for s in [0.88_f32, 1.12] {
        let before = 2.2 * s;                 // 修前：rayHit 用 2.2 * s
        let actual = 2.1;
        let why = if before > actual { "预测乐观：显示能中，实际打空" } else { "预测保守：显示打不中，其实能中" };
        println!("   s={s:.2}  修前 {before:.3} vs 判定 {actual:.3}  → {why}");
        let now = if k1_preview_is_sound(s) == 0 { "一致" } else { "仍不一致" };
        println!("          现在（rayHit 固定 2.1）→ {now}");
    }

    println!("\nK2 敌人开火距离 vs 敌弹射程");
    let reach = k2_shell_reach(7.4, 2.2);
    println!("   敌弹射程 = 7.4 × 2.2 = {reach:.2}；炮口前移 = 4.2 × s");
    println!("   修前：开火距离 34.0 → 空响区间 {:.2} ~ 34.0（长 {:.2}）", reach, 34.0 - reach);
    for s in [0.88_f32, 1.12] {
        let edge = 19.5_f32;
        let verdict = if k2_fire_range_is_covered(edge - 0.01, s) == 0 { "覆盖" } else { "打不到却开火" };
        println!("   s={s:.2}  现在：开火距离 19.5（≤ 射程 + 炮口 {:.2}）→ {verdict}", reach + 4.2 * s);
    }

    println!("\nK3 贴身死区（敌弹出生点 = 敌人前方 4.2*s）");
    for s in [0.88_f32, 1.12] {
        let muzzle = 4.2 * s;
        let edge = muzzle - 2.1;
        println!("   s={s:.2}  出生点 {muzzle:.3}  修前死区 dist < {edge:.3}");
        let now = if k3_point_blank_gap(edge - 0.01, s) == 0 { "已覆盖（3.4 贴身命中）" } else { "仍有缝隙" };
        println!("          现在 → {now}");
    }
    println!("{}", "-".repeat(70));
}
