//! 增量门禁的语义测试（手写，不是生成的）
//!
//! `deed diff --base` 承诺两件事：
//!   1. 改动波及面 = 被改函数 + 它们的**所有调用方祖先**（改了底层，上层也要重验）
//!   2. 波及面之外的未兑现契约只算「存量债务」，不判本次失败
//! 这两条一旦退化，增量门禁就会变成「只验我改的那行」——那等于没验。

use deed_cli::graph;
use deed_cli::scan::{FnRec, Status};
use std::collections::HashSet;
use std::path::PathBuf;

fn rec(name: &str, callees: &[&str], status: Status) -> FnRec {
    FnRec {
        file: PathBuf::from("src/lib.rs"),
        module: String::new(),
        start: 1,
        end: 1,
        name: name.to_string(),
        is_pub: true,
        params: vec![("x".to_string(), "i32".to_string())],
        requires: vec!["true".to_string()],
        ensures: vec!["true".to_string()],
        body: "x".to_string(),
        callees: callees.iter().map(|c| c.to_string()).collect(),
        status,
        effective: status,
        reason: String::new(),
        skip: None,
        skip_naked: false,
        equivalent: Vec::new(),
        unreach: None,
        owner: None,
        has_self: false,
        ctor: None,
        ctor_args: Vec::new(),
    }
}

#[test]
fn 改动底层时所有调用方祖先都进波及面() {
    // leaf ← mid ← top ← root：改 leaf，四个都得重验
    let mut recs = vec![
        rec("root", &["top"], Status::Tested),
        rec("top", &["mid"], Status::Tested),
        rec("mid", &["leaf"], Status::Tested),
        rec("leaf", &[], Status::Tested),
    ];
    graph::propagate(&mut recs);
    let touched: HashSet<String> = ["leaf".to_string()].into_iter().collect();
    let affected = graph::ancestors(&recs, &touched);
    for n in ["leaf", "mid", "top", "root"] {
        assert!(affected.contains(n), "{n} 应该在波及面里，实际 {affected:?}");
    }
    assert_eq!(affected.len(), 4, "不该多算：{affected:?}");
}

#[test]
fn 改上层不牵连下层() {
    let mut recs = vec![
        rec("top", &["leaf"], Status::Tested),
        rec("leaf", &[], Status::Tested),
        rec("other", &[], Status::Tested),
    ];
    graph::propagate(&mut recs);
    let touched: HashSet<String> = ["top".to_string()].into_iter().collect();
    let affected = graph::ancestors(&recs, &touched);
    assert!(affected.contains("top"));
    assert!(!affected.contains("leaf"), "被调者不该被牵连：{affected:?}");
    assert!(!affected.contains("other"), "无关函数不该进波及面：{affected:?}");
}

#[test]
fn 信任只会被被调者拉低_不会被抬高() {
    // caller 自己 tested，但调了 unproven → effective 必须是 unproven
    let mut recs = vec![
        rec("caller", &["bad"], Status::Tested),
        rec("bad", &[], Status::Unproven),
    ];
    graph::propagate(&mut recs);
    let caller = recs.iter().find(|r| r.name == "caller").unwrap();
    assert_eq!(caller.effective, Status::Unproven);
    assert_eq!(caller.status, Status::Tested, "自身状态不该被改写");
}

#[test]
fn 没人调的函数_effective等于自身() {
    let mut recs = vec![
        rec("lonely", &[], Status::Tested),
        rec("bad", &[], Status::Unproven),
    ];
    graph::propagate(&mut recs);
    let lonely = recs.iter().find(|r| r.name == "lonely").unwrap();
    assert_eq!(lonely.effective, Status::Tested);
}

#[test]
fn 调到不存在的函数名时不会凭空造节点() {
    let mut recs = vec![rec("a", &["ghost"], Status::Tested)];
    graph::propagate(&mut recs);
    assert_eq!(recs.len(), 1, "propagate 不许往 recs 里加东西");
    let a = recs.iter().find(|r| r.name == "a").unwrap();
    assert_eq!(a.effective, Status::Tested, "调不到的函数不参与 min");
}

#[test]
fn 环形调用不会死循环() {
    let mut recs = vec![
        rec("p", &["q"], Status::Tested),
        rec("q", &["p"], Status::Unproven),
    ];
    graph::propagate(&mut recs);
    // 环里有一个 unproven，两个都得降下来；重点是函数能返回
    assert_eq!(recs.iter().find(|r| r.name == "p").unwrap().effective, Status::Unproven);
    assert_eq!(recs.iter().find(|r| r.name == "q").unwrap().effective, Status::Unproven);
}
