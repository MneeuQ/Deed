//! deed 的内核。
//!
//! 拆出 lib target 是为了让 deed 能用自己验收自己：`tests/deed_fuzz.rs` 只能
//! `use` 一个库，bin-only 的 crate 生成的契约测试连编译都过不去。

pub mod cli;
pub mod equivalent;
pub mod fuzz;
pub mod graph;
pub mod i18n;
pub mod mutate;
pub mod report;
pub mod scan;
