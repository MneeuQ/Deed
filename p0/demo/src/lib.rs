//! P0/P1 示例：契约写在注解里，实现是可替换的。
//!
//! 注意：clamp / scaled_pass 是写对的，median 是**故意写错的**（用平均数冒充中位数）。
//! bucket → median 这条链用来演示 P1 的信任传播：bucket 自己全过，仍然被降级。

use deed_macros::contract;

/// 写对了：抽样怎么打都过。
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

/// 写错了：`(a+b+c)/3` 是平均数，不是中位数。
/// 契约完全正确，失败的是实现——这正是要抓的东西。
#[contract(
    requires = "true",
    ensures = "result >= a.min(b).min(c)",
    ensures = "result <= a.max(b).max(c)",
    ensures = "result == a || result == b || result == c"
)]
pub fn median(a: i32, b: i32, c: i32) -> i32 {
    ((a as i64 + b as i64 + c as i64) / 3) as i32
}

/// 调用方：自己的契约很弱、抽样能过，但依赖链上有 median。
/// 传播后必须降级为 unproven —— 这是 P1 要证明的那件事。
#[contract(requires = "true", ensures = "result >= a.min(b).min(c)")]
pub fn bucket(a: i32, b: i32, c: i32) -> i32 {
    median(a, b, c)
}

/// 中间层完全没有契约：下游靠它的人会被拖成 assumed。
pub fn scale(x: i32) -> i32 {
    x.saturating_mul(3)
}

/// 自己有契约、也抽样通过，但调了没有契约的 scale——会被拖成 assumed。
/// 而且这条契约写的是 `true`，属于「太松」，只有 P2 的 mutate 才能查出来。
#[contract(requires = "true", ensures = "true")]
pub fn scaled_pass(x: i32) -> i32 {
    scale(x).saturating_add(1)
}

/// 一个没有任何契约、也没人调用的函数：deed 不假装管它。
pub fn unchecked_add(a: i32, b: i32) -> i32 {
    a.saturating_add(b)
}

/// P3：契约里可以用 `let` 先绑中间量，后面的子句直接引用它。
/// 以前同一个表达式必须在每条 ensures 里重写一遍，写三遍就没人愿意写第四条。
#[contract(
    ensures = "let lo = a.min(b)",
    ensures = "let hi = a.max(b)",
    ensures = "let span = hi - lo",
    ensures = "result >= lo",
    ensures = "result <= hi",
    ensures = "span <= 1 || (result > lo && result < hi)"
)]
pub fn mid(a: i32, b: i32) -> i32 {
    a / 2 + b / 2 + (a % 2 + b % 2) / 2
}
