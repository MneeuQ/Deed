//! demo_fixed：与 demo 的契约**逐字相同**，只把实现改对。
//!
//! P1 的验收动作：契约一行没改，门禁从 FAIL 翻成 PASS，
//! 而且通过调用链传播，bucket 也跟着从 unproven 变回 tested。

use deed_macros::contract;

#[contract(
    requires = "lo <= hi",
    ensures = "result >= lo",
    ensures = "result <= hi",
    ensures = "!(x >= lo && x <= hi) || result == x"
)]
pub fn clamp(x: i32, lo: i32, hi: i32) -> i32 {
    if x < lo {
        lo
    } else if x > hi {
        hi
    } else {
        x
    }
}

/// 真正的三数中位数：两次比较就能算出来，不需要排序。
#[contract(
    requires = "true",
    ensures = "result >= a.min(b).min(c)",
    ensures = "result <= a.max(b).max(c)",
    ensures = "result == a || result == b || result == c"
)]
pub fn median(a: i32, b: i32, c: i32) -> i32 {
    a.max(b).min(a.min(b).max(c))
}

/// 同一个调用方：median 一修好，它的等级自动跟着回升。
#[contract(requires = "true", ensures = "result >= a.min(b).min(c)")]
pub fn bucket(a: i32, b: i32, c: i32) -> i32 {
    median(a, b, c)
}

/// 没有契约的中间层：与 demo 一样，仍会把下游拖成 assumed。
pub fn scale(x: i32) -> i32 {
    x.saturating_mul(3)
}

#[contract(requires = "true", ensures = "true")]
pub fn scaled_pass(x: i32) -> i32 {
    scale(x).saturating_add(1)
}
