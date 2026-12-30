//! 属性解析的回归测试（手写）
//!
//! 这两条属性都是「作者自己下的结论」，工具无法验证真伪，只能保证**记录不走样**：
//!   1. `#[deed(skip = "理由")]` —— 关掉抽样。写了理由的记录理由，没写的标记成后门。
//!   2. `#[deed(equivalent = "片段")]` —— 声明某个变异等价。多个片段要全收，不能只收第一个。
//!
//! 为什么值得单独测：这两条都在 `parse_file` 里靠字符串查找实现，任何一次
//! 无关的改动（比如调整向上翻几行）都可能让它们静默失效——而失效的后果是
//! 「抽样被悄悄打开，对着写盘函数猛抽」或者「等价声明丢了，变异审计又报一堆假偏松」。

use deed_cli::scan;
use std::fs;
use std::path::PathBuf;

fn tmp_crate(name: &str, lib: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("deed_scan_attrs_{name}_{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(dir.join("src")).unwrap();
    fs::write(dir.join("Cargo.toml"), "[package]\nname = \"x\"\nversion = \"0.1.0\"\n").unwrap();
    fs::write(dir.join("src").join("lib.rs"), lib).unwrap();
    dir
}

#[test]
fn 没写理由的_skip_会被标成后门() {
    let dir = tmp_crate(
        "naked",
        "use deed_macros::{contract, deed};\n\
         \n\
         #[deed(skip)]\n\
         pub fn wipes_disk(a: i32) -> i32 { a }\n",
    );
    let recs = scan::collect(&dir);
    let f = recs.iter().find(|r| r.name == "wipes_disk").expect("应当扫到这个函数");
    assert!(f.skip.is_some(), "skip 必须被记下来");
    assert!(f.skip_naked, "没写理由就必须标记成后门");
    assert!(f.skip.as_deref().unwrap().contains("没写理由"));
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn 写了理由的_skip_不算后门() {
    let dir = tmp_crate(
        "reasoned",
        "use deed_macros::deed;\n\
         \n\
         #[deed(skip = \"会写盘，不能拿随机参数抽\")]\n\
         pub fn wipes_disk(a: i32) -> i32 { a }\n",
    );
    let recs = scan::collect(&dir);
    let f = recs.iter().find(|r| r.name == "wipes_disk").unwrap();
    assert!(!f.skip_naked, "写了理由就不该被当成后门");
    assert_eq!(f.skip.as_deref(), Some("会写盘，不能拿随机参数抽"));
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn 多个_equivalent_片段都要收齐() {
    let dir = tmp_crate(
        "equiv",
        "use deed_macros::{contract, deed};\n\
         \n\
         #[contract(ensures = \"result >= 0\")]\n\
         #[deed(equivalent = \"a < b\", equivalent = \"b > a\")]\n\
         pub fn cmp(a: i32, b: i32) -> i32 { if a < b { 1 } else { 0 } }\n",
    );
    let recs = scan::collect(&dir);
    let f = recs.iter().find(|r| r.name == "cmp").unwrap();
    assert_eq!(f.equivalent.len(), 2, "两个片段都要收下：{:?}", f.equivalent);
    assert!(f.ensures.len() == 1, "ensures 不能被 deed 属性挤掉（历史 bug）");
    let _ = fs::remove_dir_all(&dir);
}
