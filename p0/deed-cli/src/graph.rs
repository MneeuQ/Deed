//! 调用图与信任格：propagation 是 Deed 的护城河，逻辑必须一眼能看懂

use deed_macros::{contract, deed};

use crate::scan::{FnRec, Status};
use std::collections::{HashMap, HashSet};

/// 名字 → 下标。同名的后者覆盖前者，所以 size 只会比 recs 少，不会多。
#[contract(
    ensures = "result.len() <= recs.len()",
    ensures = "result.iter().all(|(k, i)| *i < recs.len() && recs[*i].name == **k)"
)]
pub fn index(recs: &[FnRec]) -> HashMap<String, usize> {
    recs.iter()
        .enumerate()
        .map(|(i, r)| (r.name.clone(), i))
        // 宏把函数体包成 `let __deed_result = { ... };`，`collect()` 的类型推断链
        // 在那层 block 里断了，所以这里显式标一次（否则 E0282）。
        .collect::<HashMap<String, usize>>()
}

/// 不动点求 effective：trust(f) = min(自身, 所有被调者)
///
/// 契约只咬一条铁律：**信任只会下降，不会被调用图抬高**。
#[contract(
    ensures = "recs.iter().all(|r| r.effective.rank() <= r.status.rank())",
    ensures = "recs.iter().all(|r| !r.callees.is_empty() || r.effective == r.status)"
)]
// `rank[j] < m` 改成 `<= m` 是等价变异：两个分支都是把同一个 rank[j] 赋给 m，
// 等号那一路只是重复赋一次同值。等价判定器只认 i32/f32/f64 参数，遇到
// `&mut [FnRec]` 只能答「不知道」，所以这条由作者声明，别再算成契约偏松。
#[deed(equivalent = "rank[j] < m")]
pub fn propagate(recs: &mut [FnRec]) {
    let idx = index(recs);
    let mut rank: Vec<u8> = recs.iter().map(|r| r.status.rank()).collect();
    loop {
        let mut changed = false;
        for i in 0..recs.len() {
            let mut m = recs[i].status.rank();
            for c in &recs[i].callees {
                if let Some(&j) = idx.get(c) {
                    if rank[j] < m {
                        m = rank[j];
                    }
                }
            }
            if m != rank[i] {
                rank[i] = m;
                changed = true;
            }
        }
        if !changed {
            break;
        }
    }

    // 先在不可变借用下算好结论，再统一写回（避免借用冲突）
    let mut out: Vec<(Status, String)> = Vec::with_capacity(recs.len());
    for (i, r) in recs.iter().enumerate() {
        let eff = Status::from_rank(rank[i]);
        let reason = if rank[i] < r.status.rank() {
            match lowest_path(recs, &rank, &r.name) {
                Some(p) => {
                    if crate::i18n::is_en() {
                        format!("dependency decay: {}", p.join(" → "))
                    } else {
                        format!("依赖衰减: {}", p.join(" → "))
                    }
                }
                None => crate::i18n::t("依赖衰减", "dependency decay").to_string(),
            }
        } else if !r.has_contract() {
            crate::i18n::t("无契约（视为 assumed）", "no contract (counted as assumed)").to_string()
        } else {
            r.reason.clone() // 保留 run_tests 写入的结论（违约 / 抽样未违约）
        };
        out.push((eff, reason));
    }
    for (r, (eff, reason)) in recs.iter_mut().zip(out) {
        r.effective = eff;
        r.reason = reason;
    }
}

/// 从 start 沿「等级不变」的调用边走到某个自身等级更低的函数，返回链路。
/// 调用图里有环（main → run → is_equivalent → main），必须记走过谁，
/// 否则会把同一条边绕成上百个名字，reason 字段直接膨胀到几 MB。
fn lowest_path(recs: &[FnRec], ranks: &[u8], start: &str) -> Option<Vec<String>> {
    let idx = index(recs);
    let si = *idx.get(start)?;
    let target = ranks[si];
    let mut path = vec![recs[si].name.clone()];
    let mut seen: HashSet<usize> = HashSet::new();
    seen.insert(si);
    let mut cur = si;
    loop {
        if recs[cur].status.rank() == target {
            return Some(path);
        }
        let mut next = None;
        for c in &recs[cur].callees {
            if let Some(&j) = idx.get(c) {
                if ranks[j] == target && !seen.contains(&j) {
                    next = Some(j);
                    break;
                }
            }
        }
        match next {
            Some(j) => {
                if path.len() >= 8 {
                    path.push("…".to_string());
                    return Some(path);
                }
                path.push(recs[j].name.clone());
                seen.insert(j);
                cur = j;
            }
            // 走到环上或者断头路：链就到这（本条边不再有新信息）
            None => return Some(path),
        }
    }
}

/// callee -> callers
#[contract(
    ensures = "result.values().map(|v| v.len()).sum::<usize>() == recs.iter().map(|r| r.callees.len()).sum::<usize>()",
    ensures = "result.keys().all(|k| recs.iter().any(|r| r.callees.contains(k)))"
)]
pub fn reverse(recs: &[FnRec]) -> HashMap<String, Vec<String>> {
    let mut rev: HashMap<String, Vec<String>> = HashMap::new();
    for r in recs {
        for c in &r.callees {
            rev.entry(c.clone()).or_default().push(r.name.clone());
        }
    }
    rev
}

/// 从给定集合向上游扩散（谁会被波及）
#[contract(
    ensures = "changed.iter().all(|c| result.contains(c))",
    ensures = "result.len() >= changed.len()"
)]
pub fn ancestors(_recs: &[FnRec], changed: &HashSet<String>) -> HashSet<String> {
    ancestors_with(&reverse(_recs), changed)
}

/// 从给定集合向上游扩散（谁会被波及）。两头都咬：种子一定在结果里；
/// 结果里每个名字要么是种子，要么真的在反图里当过谁的被调者。
#[contract(
    ensures = "changed.iter().all(|c| result.contains(c))",
    ensures = "result.iter().all(|n| changed.contains(n) || rev.values().any(|v| v.contains(n)))"
)]
pub fn ancestors_with(rev: &HashMap<String, Vec<String>>, changed: &HashSet<String>) -> HashSet<String> {
    let mut out = changed.clone();
    let mut frontier: Vec<String> = changed.iter().cloned().collect();
    while let Some(n) = frontier.pop() {
        if let Some(callers) = rev.get(&n) {
            for c in callers {
                if out.insert(c.clone()) {
                    frontier.push(c.clone());
                }
            }
        }
    }
    out
}

/// 公开 API 上还没兑现的函数：(函数名, 依赖链)
#[contract(
    ensures = "result.len() == recs.iter().filter(|r| r.is_pub && r.effective == Status::Unproven).count()",
    ensures = "result.iter().all(|(n, _)| recs.iter().any(|r| r.is_pub && r.effective == Status::Unproven && r.name == *n))"
)]
pub fn public_failures(recs: &[FnRec]) -> Vec<(String, Vec<String>)> {
    let ranks: Vec<u8> = recs.iter().map(|r| r.effective.rank()).collect();
    let mut out = Vec::new();
    for r in recs.iter().filter(|r| r.is_pub) {
        if r.effective == Status::Unproven {
            let path = lowest_path(recs, &ranks, &r.name).unwrap_or_else(|| vec![r.name.clone()]);
            out.push((r.name.clone(), path));
        }
    }
    out
}

#[contract(
    ensures = "result.0 + result.1 + result.2 + result.3 == recs.len()",
    ensures = "result.3 == recs.iter().filter(|r| r.effective == Status::Unproven).count()"
)]
pub fn counts(recs: &[FnRec]) -> (usize, usize, usize, usize) {
    let mut c = (0, 0, 0, 0); // proved, tested, assumed, unproven
    for r in recs {
        match r.effective {
            Status::Proved => c.0 += 1,
            Status::Tested => c.1 += 1,
            Status::Assumed => c.2 += 1,
            Status::Unproven => c.3 += 1,
        }
    }
    c
}
