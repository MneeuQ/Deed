//! `deed mutate` —— 契约强度检测（P2 的第一件事）
//!
//! 做法：把实现里的运算符换掉，看契约还咬不咬得住。
//!   咬住（测试失败）→ mutant 被 kill，说明这段契约有牙齿
//!   咬不住（测试通过）→ mutant 存活，说明契约在这条路径上是空的

use deed_macros::contract;
use crate::scan::{self, FnRec};
use std::fs;
use std::path::Path;
use std::process::Command;

pub struct Report {
    pub name: String,
    pub requires: usize,
    pub ensures: usize,
    pub total: usize,
    pub killed: usize,
    pub invalid: usize,
    pub survived: Vec<String>,
    pub equivalent: usize,
    pub eq_notes: Vec<String>,
    /// 逐条 ensures 的归因：第 i 条 ensures 被多少个变异体踩到。
    /// 为 0 说明这条 ensures 从来没单独咬住过任何东西 —— 它等于写成 `true`。
    pub clause_hits: Vec<usize>,
    pub clause_text: Vec<String>,
    pub killed_no_mask: usize,
}

impl Report {
    /// 真正「被契约咬死」的数量：带位掩码的才算；崩溃/其它 panic 不算证据。
    fn contract_kills(&self) -> usize {
        self.killed.saturating_sub(self.killed_no_mask)
    }

    /// 有证据说「这条 ensures 是空的」：有变异体被契约咬死，但这条从没被踩到。
    fn dead_clauses(&self) -> Vec<usize> {
        if self.contract_kills() == 0 {
            return vec![];
        }
        self.clause_hits
            .iter()
            .enumerate()
            .filter(|(_, h)| **h == 0)
            .map(|(i, _)| i)
            .collect()
    }

    /// 没有任何变异体被契约咬到 → 这条的强弱本轮无从判断（不是「空」，是「没测到」）。
    fn unproven_clauses(&self) -> Vec<usize> {
        if self.contract_kills() > 0 {
            return vec![];
        }
        (0..self.clause_hits.len()).collect()
    }
}

/// 常量取负：`0.55` → `-0.55`。
/// 为什么要这一手：运算符互换永远造不出「负的结果」，
/// 于是 `result > 0.0`、`result >= 1.5` 这类下界契约在旧算子集下永远是零贡献——
/// 分不清它是「被兄弟条款蕴含」还是「根本没用」。取负能把它们逼出来。
#[contract(
    ensures = "result.len() <= line.len()",
    ensures = "result.iter().all(|(a, b)| a < b && *b <= line.len())",
    ensures = "result.windows(2).all(|w| w[0].1 <= w[1].0)"
)]
pub fn literal_spans(line: &str) -> Vec<(usize, usize)> {
    let b = line.as_bytes();
    let n = b.len();
    let mut out = Vec::new();
    let mut i = 0;
    while i < n {
        if !b[i].is_ascii_digit() {
            i += 1;
            continue;
        }
        // 跟在标识符或小数点后面的不算新字面量（x1、.5 的尾巴）
        if i > 0 && (b[i - 1].is_ascii_alphanumeric() || b[i - 1] == b'_' || b[i - 1] == b'.') {
            i += 1;
            continue;
        }
        let mut j = i;
        while j < n && (b[j].is_ascii_digit() || b[j] == b'.' || b[j] == b'_') {
            j += 1;
        }
        // 指数部分一起吃掉：1e-3 / 1E3
        if j < n && (b[j] == b'e' || b[j] == b'E') {
            let mut k = j + 1;
            if k < n && (b[k] == b'+' || b[k] == b'-') {
                k += 1;
            }
            let d0 = k;
            while k < n && b[k].is_ascii_digit() {
                k += 1;
            }
            if k > d0 {
                j = k;
            }
        }
        out.push((i, j));
        i = j;
    }
    out
}

/// 把一个数字字面量原地取负/取正，**只动符号，不动其余任何一个字节**。
/// 参数从 `(usize, usize)` 元组改成两个 i32，是为了让它进得了抽样器射程
/// （元组和 usize 都抽不了），自验收才有得谈。
#[contract(
    requires = "i >= 0 && i < j && (j as usize) <= line.len()",
    ensures = "result.len() as isize - line.len() as isize == 1 || line.len() as isize - result.len() as isize == 1"
)]
pub fn negate_at(line: &str, i: i32, j: i32) -> String {
    let (i, _j) = (i as usize, j as usize);
    let b = line.as_bytes();
    let mut s = String::new();
    // 前面本来就是负号 → 取反就变成正号
    if i > 0 && b[i - 1] == b'-' && !(i > 1 && b[i - 2].is_ascii_digit()) {
        s.push_str(&line[..i - 1]);
        s.push_str(&line[i..]);
    } else {
        s.push_str(&line[..i]);
        s.push('-');
        s.push_str(&line[i..]);
    }
    s
}

/// 从 cargo test 输出里抠出 `mask=N` 的位掩码。
/// 契约是「不许凭空造出数字」，而且「报的是最早那个 mask=」。
/// 第一版我写的方向反了（"有 mask= 就必须 Some"），自验收当场把它咬住：
/// 输入 `mask=` 后面一个数字都没有，正确结果就是 None——合同写错了，不是实现错了。
#[contract(
    ensures = "result.is_none() || out.contains(\"mask=\")",
    ensures = "!(out == \"mask=5 mask=7\") || result == Some(5)"
)]
pub fn parse_mask(out: &str) -> Option<u32> {
    let pos = out.find("mask=")?;
    let rest = &out[pos + 5..];
    let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
    digits.parse::<u32>().ok()
}

const OPS: &[(&str, &str)] = &[
    (" <= ", " < "),
    (" >= ", " > "),
    (" < ", " <= "),
    (" > ", " >= "),
    (" == ", " != "),
    (" != ", " == "),
    (" && ", " || "),
    (" || ", " && "),
    (" + ", " - "),
    (" - ", " + "),
    (" * ", " / "),
    (" / ", " * "),
    // 方向翻转：不翻方向就永远造不出「min 大于 max」这种输入，
    // 于是 `x0 <= x1` 这类有序性条款会被误判成零贡献
    (" <= ", " >= "),
    (" >= ", " <= "),
    (" < ", " > "),
    (" > ", " < "),
];

pub fn run(crate_dir: &Path, max_per_fn: usize, budget: usize, samples: usize, only: Option<String>) -> Vec<Report> {
    let base = match crate_dir.canonicalize() {
        Ok(p) => {
            // Windows 的 canonicalize 会给 \\?\ 前缀，gcc 链接器不认，必须去掉
            let s = p.display().to_string();
            let s = s.strip_prefix(r"\\?\").unwrap_or(&s).to_string();
            std::path::PathBuf::from(s)
        }
        Err(e) => {
            say(
                format!("deed mutate: 无法解析路径 {e}"),
                format!("deed mutate: cannot resolve path: {e}"),
            );
            return vec![];
        }
    };
    let crate_name = read_crate_name(&base).unwrap_or_default();
    let recs = scan::collect(&base);
    let mut targets: Vec<FnRec> = recs.into_iter().filter(|r| r.has_contract()).collect();
    if targets.is_empty() {
        say(
            "deed mutate: 没有带契约的函数可测".to_string(),
            "deed mutate: no function carries a contract, nothing to test".to_string(),
        );
        return vec![];
    }
    // 只测**观测得到**的函数：抽样器调不到的函数（有副作用、已声明 skip、参数不在
    // 射程内、无参数），它的变异体必然「存活」——那不是契约偏松，是我们根本没在看。
    // 把这种算命结果混进强度表，等于用假证据给真结论添乱。
    let blind: Vec<String> = targets
        .iter()
        .filter(|r| !crate::fuzz::covers(r))
        .map(|r| r.name.clone())
        .collect();
    if !blind.is_empty() {
        say(
            format!(
                "deed mutate: 这些函数抽样器观测不到，本轮不算强弱：{}",
                blind.join(", ")
            ),
            format!(
                "deed mutate: sampler cannot observe these, strength not judged this round: {}",
                blind.join(", ")
            ),
        );
    }
    targets.retain(|r| crate::fuzz::covers(r));
    if targets.is_empty() {
        say(
            "deed mutate: 带契约的函数全都观测不到，没有可测对象".to_string(),
            "deed mutate: every contracted function is unobservable, nothing to test".to_string(),
        );
        return vec![];
    }

    let work = std::env::temp_dir().join("deed_mutate_work");
    let _ = fs::remove_dir_all(&work);
    if copy_crate(&base, &work).is_err() {
        say(
            format!("deed mutate: 复制 crate 到 {} 失败", work.display()),
            format!("deed mutate: failed to copy crate to {}", work.display()),
        );
        return vec![];
    }

    // ---- 基线：只跑契约测试 -------------------------------------------------
    // P2 收尾改的：以前跑整包 `cargo test`，变异体可能是被 tests/boundary.rs 咬死的，
    // 却被算到契约头上。现在只跑生成的 deed_fuzz，死亡原因唯一，逐条归因才站得住。
    let mut skipped: Vec<String> = Vec::new();
    say(
        "deed mutate: 基线构建（只跑契约测试）…".to_string(),
        "deed mutate: baseline build (contract tests only)…".to_string(),
    );
    loop {
        crate::fuzz::generate(&work, &crate_name, &targets, &skipped, samples);
        if std::env::var("DEED_MUT_DEBUG").is_ok() {
            let t = work.join("tests").join("deed_fuzz.rs");
            let n = fs::read_to_string(&t)
                .map(|s| s.matches("fn probe_").count())
                .unwrap_or(999);
            eprintln!(
                "[mut-debug] crate={} targets={} samples={} probes={} bytes={} ({})",
                crate_name,
                targets.len(),
                samples,
                n,
                fs::metadata(&t).map(|m| m.len()).unwrap_or(0),
                t.display()
            );
        }
        let (ok, out) = match cargo_fuzz(&work) {
            Ok(v) => v,
            Err(e) => {
                say(
                    format!("deed mutate: 跑不了 cargo test（{e}）"),
                    format!("deed mutate: cannot run cargo test ({e})"),
                );
                let _ = fs::remove_dir_all(&work);
                return vec![];
            }
        };
        if ok {
            break;
        }
        let failing = witness_names(&out, &targets);
        if failing.is_empty() {
            eprintln!("{}", out.lines().take(15).collect::<Vec<_>>().join("\n"));
            say(
                "deed mutate: 基线测试没过（且不是契约违约），先修好再测契约强度。".to_string(),
                "deed mutate: baseline tests fail (and not by contract violation); fix them before measuring contract strength.".to_string(),
            );
            let _ = fs::remove_dir_all(&work);
            return vec![];
        }
        say(
            format!(
                "deed mutate: 基线里这些函数本来就违约，本轮跳过：{}",
                failing.join(", ")
            ),
            format!(
                "deed mutate: these functions already violate their contracts in baseline, skipped this round: {}",
                failing.join(", ")
            ),
        );
        skipped.extend(failing);
        if skipped.len() >= targets.len() {
            say(
                "deed mutate: 所有带契约的函数 Baseline 都违约，没有可测对象。".to_string(),
                "deed mutate: every contracted function violates in baseline, nothing to test.".to_string(),
            );
            let _ = fs::remove_dir_all(&work);
            return vec![];
        }
    }
    targets.retain(|t| !skipped.contains(&t.name));
    // `--only`：只测某几个函数（排错用，比如「这条为什么报存活」）。
    if let Some(pat) = &only {
        targets.retain(|t| t.name == *pat);
        if targets.is_empty() {
            say(
                format!("deed mutate: --only {pat} 没有匹配到带契约的函数"),
                format!("deed mutate: --only {pat} matched no contracted function"),
            );
            let _ = fs::remove_dir_all(&work);
            return vec![];
        }
    }

    let mut reports = Vec::new();
    let mut spent = 0usize;

    for f in &targets {
        if spent >= budget {
            break;
        }
        let rel = match f.file.strip_prefix(&base) {
            Ok(p) => p.to_path_buf(),
            Err(_) => continue,
        };
        let src = match fs::read_to_string(&base.join(&rel)) {
            Ok(s) => s,
            Err(_) => continue,
        };
        let lines: Vec<&str> = src.lines().collect();
        let mut report = Report {
            name: f.name.clone(),
            requires: f.requires.len(),
            ensures: f.ensures.len(),
            total: 0,
            killed: 0,
            invalid: 0,
            survived: Vec::new(),
            equivalent: 0,
            eq_notes: Vec::new(),
            clause_hits: vec![0; f.ensures.len()],
            clause_text: f.ensures.clone(),
            killed_no_mask: 0,
        };

        let mut sites: Vec<(usize, String)> = Vec::new();
        for idx in (f.start - 1)..f.end.min(lines.len()) {
            let line = lines[idx];
            let trimmed = line.trim();
            if trimmed.starts_with("//") || trimmed.starts_with("///") || trimmed.starts_with("#[") {
                continue;
            }
            // 一行里每个算子都出一个变异体。
            // 以前一行只取第一个算子，于是 `let ux = (hx - ex) / dist;` 只会被测到 `-`→`+`，
            // 永远测不到 `/`→`*`——而后者才是把量级放大、该被上下界契约咬住的那个。
            for (from, to) in OPS {
                if let Some(pos) = line.find(from) {
                    let mut mutated = String::new();
                    mutated.push_str(&line[..pos]);
                    mutated.push_str(to);
                    mutated.push_str(&line[pos + from.len()..]);
                    sites.push((idx, mutated));
                }
            }
        }
        // 每个函数最多测 max_per_fn 个 mutant：先留两个位置给「常量取负」
        sites.truncate(max_per_fn.saturating_sub(2).max(1));
        let mut negs: Vec<(usize, String)> = Vec::new();
        for idx in (f.start - 1)..f.end.min(lines.len()) {
            let line = lines[idx];
            let t = line.trim();
            if t.starts_with("//") || t.starts_with("///") || t.starts_with("#[") {
                continue;
            }
            for sp in literal_spans(line) {
                negs.push((idx, negate_at(line, sp.0 as i32, sp.1 as i32)));
                if negs.len() >= 3 {
                    break;
                }
            }
            if negs.len() >= 3 {
                break;
            }
        }
        sites.extend(negs);

        for (idx, mutated) in sites {
            if spent >= budget {
                break;
            }
            spent += 1;
            report.total += 1;
            let mut new_lines: Vec<String> = lines.iter().map(|s| s.to_string()).collect();
            new_lines[idx] = mutated.clone();
            let content = new_lines.join("\n") + "\n";
            let target_file = work.join(&rel);
            let _ = fs::create_dir_all(target_file.parent().unwrap());
            if fs::write(&target_file, &content).is_err() {
                continue;
            }
            // 变异必须真的落盘：读回来核一行。落盘失败却当成"变异体存活"，
            // 会把整张契约强度表算成偏松——这是最坏的一类假阴性。
            let landed = fs::read_to_string(&target_file)
                .map(|s| s.lines().nth(idx).map(|l| l == mutated.trim_end()).unwrap_or(false))
                .unwrap_or(false);
            if !landed {
                report.invalid += 1;
                let _ = fs::write(work.join(&rel), &src);
                continue;
            }
            match cargo_fuzz(&work) {
                Ok((true, out)) => {
                    // 变异体活下来了：先问一句「它到底改没改行为」
                    let note = format!(
                        "L{}  {}   ⇒   {}",
                        idx + 1,
                        lines[idx].trim(),
                        mutated.trim()
                    );
                    if std::env::var("DEED_MUT_DEBUG").is_ok() {
                        eprintln!("[mut-survive] {} {}", f.name, note.replace('\n', " "));
                        for l in out.lines().rev().take(8) {
                            eprintln!("  | {l}");
                        }
                    }
                    let eq = crate::equivalent::is_equivalent(&base, &work, &crate_name, &f);
                    if eq == Some(true) {
                        report.equivalent += 1;
                        report.eq_notes.push(note);
                    } else if let Some(frag) = f.equivalent.iter().find(|frag| lines[idx].contains(*frag)) {
                        // 工具判不了，但作者把这条写成了等价：记账时明确标注来源，
                        // 免得「等价」和「真咬住」混成同一个数字。
                        report.equivalent += 1;
                        report
                            .eq_notes
                            .push(if crate::i18n::is_en() {
                                format!("{note}   [declared equivalent by author: {frag}]")
                            } else {
                                format!("{note}   [作者声明等价：{frag}]")
                            });
                    } else if eq.is_none() {
                        // 等价判定器只认标量参数，碰到 `&mut [FnRec]` 这类只能答「不知道」。
                        // 这种存活**不是**「契约偏松」的同义词：可能是等价变异，也可能真漏。
                        // 把话说清楚，并给出下一步动作，别让作者对着一条假报警改契约。
                        report.survived.push(if crate::i18n::is_en() {
                            format!(
                                "{note}   [judge cannot decide: non-scalar parameter; if the behaviour is truly identical, write #[deed(equivalent = \"fragment\")]]"
                            )
                        } else {
                            format!(
                                "{note}   [判定器答不上来：参数含非标量，若确认行为一致就写 #[deed(equivalent = \"片段\")]]"
                            )
                        });
                    } else {
                        report.survived.push(note);
                    }
                }
                Ok((false, out)) => {
                    if out.contains("error[E") || out.contains("could not compile") {
                        report.invalid += 1;
                    } else {
                        report.killed += 1;
                        if std::env::var("DEED_MUT_DEBUG").is_ok() {
                            let w: Vec<&str> = out
                                .lines()
                                .filter(|l| l.contains("witness") || l.contains("mask="))
                                .take(4)
                                .collect();
                            eprintln!("[mut] {} mask={:?} :: {}", f.name, parse_mask(&out), w.join(" || "));
                        }
                        // 契约是按条查的，一次违约会带上位掩码 → 逐条记账
                        match parse_mask(&out) {
                            Some(mask) => {
                                for i in 0..report.clause_hits.len().min(32) {
                                    if mask & (1u32 << i) != 0 {
                                        report.clause_hits[i] += 1;
                                    }
                                }
                            }
                            None => report.killed_no_mask += 1,
                        }
                    }
                }
                Err(_) => report.invalid += 1,
            }
            let _ = fs::write(work.join(&rel), &src);
        }

        reports.push(report);
    }

    if std::env::var("DEED_MUT_KEEP").is_err() {
        let _ = fs::remove_dir_all(&work);
    }
    reports
}

fn read_crate_name(dir: &Path) -> Option<String> {
    let text = fs::read_to_string(dir.join("Cargo.toml")).ok()?;
    for line in text.lines() {
        let t = line.trim();
        if let Some(rest) = t.strip_prefix("name") {
            if let Some(v) = rest.trim().strip_prefix('=') {
                return Some(v.trim().trim_matches('"').to_string());
            }
        }
    }
    None
}

#[allow(dead_code)]
fn cargo_test(dir: &Path) -> std::io::Result<(bool, String)> {
    let out = Command::new("cargo")
        .args(["test", "--quiet"])
        .current_dir(dir)
        .env("CARGO_TARGET_DIR", dir.join("target"))
        .output()?;
    let mut s = String::from_utf8_lossy(&out.stdout).to_string();
    s.push_str(&String::from_utf8_lossy(&out.stderr));
    Ok((out.status.success(), s))
}

/// 只跑契约测试：死亡原因唯一，才能把「谁被咬死」记到契约头上。
fn cargo_fuzz(dir: &Path) -> std::io::Result<(bool, String)> {
    let out = Command::new("cargo")
        .args(["test", "--quiet", "--test", "deed_fuzz"])
        .current_dir(dir)
        .env("CARGO_TARGET_DIR", dir.join("target"))
        .output()?;
    let mut s = String::from_utf8_lossy(&out.stdout).to_string();
    s.push_str(&String::from_utf8_lossy(&out.stderr));
    Ok((out.status.success(), s))
}

/// 从输出里认领「哪些函数给出了 witness」，也就是基线里已经违约的函数。
/// 从测试输出里捡 `deed witness: f(...)` 的函数名。契约：只会捡到 targets 里的名字，
/// 且不重复——否则一份输出能把同一个函数算成两条证据。
#[contract(
    ensures = "result.iter().all(|n| targets.iter().any(|t| t.name == *n))",
    ensures = "result.len() <= targets.len()"
)]
pub fn witness_names(out: &str, targets: &[FnRec]) -> Vec<String> {
    let mut v: Vec<String> = Vec::new();
    for line in out.lines() {
        let Some(p) = line.find("deed witness: ") else {
            continue;
        };
        let rest = &line[p + "deed witness: ".len()..];
        let Some(q) = rest.find('(') else { continue };
        let nm = &rest[..q];
        if targets.iter().any(|t| t.name == nm) && !v.iter().any(|x| x == nm) {
            v.push(nm.to_string());
        }
    }
    v
}

pub(crate) fn copy_crate(base: &Path, work: &Path) -> std::io::Result<()> {
    fs::create_dir_all(work)?;
    let toml = fs::read_to_string(base.join("Cargo.toml"))?;
    let mut rewritten = String::new();
    for line in toml.lines() {
        if let Some(pos) = line.find("path = \"") {
            let rest = &line[pos + 8..];
            if let Some(end) = rest.find('"') {
                let rel = &rest[..end];
                let abs = base.join(rel);
                let abs = abs.canonicalize().unwrap_or(abs);
                let shown = abs.display().to_string();
                let shown = shown.strip_prefix(r"\\?\").unwrap_or(&shown).replace('\\', "/");
                rewritten.push_str(&line[..pos]);
                rewritten.push_str(&format!("path = \"{shown}\""));
                rewritten.push_str(&rest[end + 1..]);
                rewritten.push('\n');
                continue;
            }
        }
        rewritten.push_str(line);
        rewritten.push('\n');
    }
    // 让它成为独立 workspace，避免被父级 workspace 认领。
    //
    // 但源 crate 自己可能已经带了一行（`p0/demo` 就有：它不在 p0 工作区里，必须自带）。
    // 无脑再追加一次会让副本出现两个 `[workspace]`，TOML 报 duplicate key，
    // 症状是「基线构建都跑不起来」——很容易被当成环境问题，而不是我们自己写坏了。
    if !rewritten
        .lines()
        .any(|l| l.trim().trim_start_matches("# ").starts_with("[workspace"))
    {
        rewritten.push_str("\n[workspace]\n");
    }
    fs::write(work.join("Cargo.toml"), rewritten)?;

    copy_dir(&base.join("src"), &work.join("src"))?;
    if base.join("tests").exists() {
        copy_dir(&base.join("tests"), &work.join("tests"))?;
    }
    Ok(())
}

fn copy_dir(from: &Path, to: &Path) -> std::io::Result<()> {
    fs::create_dir_all(to)?;
    for e in fs::read_dir(from)?.flatten() {
        let p = e.path();
        let dest = to.join(e.file_name());
        if p.is_dir() {
            // 名字长得像源文件的目录是垃圾：`src/lib.rs/`、`src/tests/` 这一族是
            // 抽样器拿随机的 Path 参数调 `generate` 时造出来的。它们没有任何意义，
            // 复制过去只会把垃圾和过期测试一起带进变异工程。
            if e.file_name().to_string_lossy().ends_with(".rs") {
                continue;
            }
            copy_dir(&p, &dest)?;
        } else if p.extension().map(|x| x == "rs").unwrap_or(false) {
            fs::copy(&p, &dest)?;
        }
    }
    Ok(())
}

/// 进度与诊断消息：走 stderr，跟随语言。
///
/// 两条文案都先求值再挑一条。mutate 本身是重活（要反复跑 cargo test），
/// 多格式化一个字符串不影响什么，换来的是每个调用点只占一行。
fn say(zh: String, en: String) {
    eprintln!("{}", if crate::i18n::is_en() { en } else { zh });
}

pub fn print(reports: &[Report]) {
    println!();
    if crate::i18n::is_en() {
        println!("MUTATE REPORT —— contract strength (who is running naked)");
    } else {
        println!("MUTATE REPORT —— 契约强度（谁在裸奔）");
    }
    println!("{}", "-".repeat(78));
    let mut weak = 0;
    for r in reports {
        let alive = r.survived.len();
        let verdict = if r.total == 0 {
            if crate::i18n::is_en() {
                "no mutable point".to_string()
            } else {
                "无可变异点".to_string()
            }
        } else if alive == 0 {
            if crate::i18n::is_en() {
                if r.equivalent > 0 {
                    format!(
                        "contract has teeth ({} bitten, {} equivalent mutants excluded)",
                        r.killed, r.equivalent
                    )
                } else {
                    format!("contract has teeth (all {} mutants bitten)", r.killed)
                }
            } else if r.equivalent > 0 {
                format!(
                    "契约有牙齿（{} 个被咬住，{} 个等价变异体已排除）",
                    r.killed, r.equivalent
                )
            } else {
                format!("契约有牙齿（{} 个变异体全部被咬住）", r.killed)
            }
        } else {
            weak += 1;
            if crate::i18n::is_en() {
                format!(
                    "contract too loose: {}/{} mutants survived (invalid {})",
                    alive, r.total, r.invalid
                )
            } else {
                format!(
                    "契约偏松：{}/{} 个变异体存活（invalid {}）",
                    alive, r.total, r.invalid
                )
            }
        };
        // 名字超过 16 字符时 `{:<16}` 不再补位，会和结论粘在一起（`k1_preview_is_soundcontract has teeth`）。
        println!("  {:<16} {}", r.name, verdict);
        for s in &r.survived {
            println!("      ⚠ {s}");
        }
        // 逐条归因：一条 ensures 如果从没被任何变异体踩到，就等于写成 true
        for i in r.dead_clauses() {
            let t = r.clause_text.get(i).map(|s| s.as_str()).unwrap_or("");
            let t = if t.chars().count() > 58 {
                let mut s: String = t.chars().take(56).collect();
                s.push_str("…");
                s
            } else {
                t.to_string()
            };
            if crate::i18n::is_en() {
                println!("      ✗ ensures#{i} bit 0 mutants —— writing `true` would do the same: {t}");
            } else {
                println!("      ✗ ensures#{i} 咬住 0 条 —— 写成 true 也一样：{t}");
            }
        }
        if r.killed_no_mask > 0 {
            if crate::i18n::is_en() {
                println!(
                    "      ? {} mutants died without reaching a contract (crash / other panic), not counted as evidence",
                    r.killed_no_mask
                );
            } else {
                println!(
                    "      ? {} 个变异体没走契约就死了（崩溃/其它 panic），不计作证据",
                    r.killed_no_mask
                );
            }
        }
        if r.contract_kills() > 0 {
            let dist = r
                .clause_hits
                .iter()
                .enumerate()
                .map(|(i, h)| format!("#{i}={h}"))
                .collect::<Vec<_>>()
                .join(" ");
            if crate::i18n::is_en() {
                println!(
                    "      hit distribution  {dist}   (bitten by contracts: {})",
                    r.contract_kills()
                );
            } else {
                println!("      命中分布  {dist}   （被契约咬死 {} 个）", r.contract_kills());
            }
        }
        for s in &r.eq_notes {
            if crate::i18n::is_en() {
                println!("      ○ {s}   [equivalent: no behavioural diff, not counted]");
            } else {
                println!("      ○ {s}   [等价：差分无差异，不计入]");
            }
        }
    }
    let ens_total: usize = reports.iter().map(|r| r.ensures).sum();
    let dead: usize = reports.iter().map(|r| r.dead_clauses().len()).sum();
    let unproven: usize = reports.iter().map(|r| r.unproven_clauses().len()).sum();
    println!("{}", "-".repeat(78));
    if crate::i18n::is_en() {
        println!(
            "per-clause: of {ens_total} ensures, {dead} contributed nothing (some mutants were bitten, but none of them touched these)"
        );
        if unproven > 0 {
            println!(
                "            another {unproven} were not exercised this round (no mutant was bitten at all, so strength is undecidable)"
            );
        }
        if weak == 0 {
            println!("verdict: every contract hit this round has teeth.");
        } else {
            println!(
                "verdict: {weak} function(s) have loose contracts —— they are \"tested\", not \"guarded\"."
            );
        }
    } else {
        println!(
            "逐条归因：{ens_total} 条 ensures 里 {dead} 条零贡献（有变异体被契约咬死，但它们一条都没踩到）"
        );
        if unproven > 0 {
            println!("          另有 {unproven} 条本轮没测到（没有一个变异体被契约咬死，强弱无从判断）");
        }
        if weak == 0 {
            println!("结论：本轮测到的契约都能咬住变异体。");
        } else {
            println!("结论：{weak} 个函数的契约偏松——它们现在是「测过了」而不是「管住了」。");
        }
    }
    println!();
}

/// 机器可读版：给 CI / Agent / 项目级报表吃。
pub fn json(reports: &[Report]) -> String {
    let mut s = String::from("{");
    let tot: usize = reports.iter().map(|r| r.total).sum();
    let killed: usize = reports.iter().map(|r| r.killed).sum();
    let surv: usize = reports.iter().map(|r| r.survived.len()).sum();
    let eq: usize = reports.iter().map(|r| r.equivalent).sum();
    // 「空契约」= 有 ensures 但一个变异体都没咬住（killed == 0）
    let empty: Vec<&Report> = reports
        .iter()
        .filter(|r| r.ensures > 0 && r.killed == 0)
        .collect();
    let ens_total: usize = reports.iter().map(|r| r.ensures).sum();
    let ens_empty: usize = empty.iter().map(|r| r.ensures).sum();
    let ens_dead: usize = reports.iter().map(|r| r.dead_clauses().len()).sum();
    let ens_unprov: usize = reports.iter().map(|r| r.unproven_clauses().len()).sum();
    s.push_str(&format!(
        "\"summary\":{{\"functions\":{},\"mutants\":{tot},\"killed\":{killed},\"survived\":{surv},\"equivalent\":{eq},\"ensures\":{ens_total},\"ensures_empty\":{ens_empty},\"ensures_dead\":{ens_dead},\"ensures_unproven\":{ens_unprov},\"clauses_zero\":{}}},",
        reports.len(),
        reports
            .iter()
            .map(|r| r.dead_clauses().len())
            .sum::<usize>()
    ));
    s.push_str("\"functions\":[");
    for (i, r) in reports.iter().enumerate() {
        if i > 0 {
            s.push(',');
        }
        s.push_str(&format!(
            "{{\"name\":\"{}\",\"requires\":{},\"ensures\":{},\"mutants\":{},\"killed\":{},\"survived\":{},\"equivalent\":{},\"invalid\":{},\"verdict\":\"{}\",\"clause_hits\":[{}],\"alive\":[{}]}}",
            str::replace(&r.name, "\"", ""),
            r.requires,
            r.ensures,
            r.total,
            r.killed,
            r.survived.len(),
            r.equivalent,
            r.invalid,
            if r.total == 0 {
                "no-site"
            } else if r.survived.is_empty() {
                "strong"
            } else {
                "loose"
            },
            r.survived
                .iter()
                .map(|x| format!("\"{}\"", str::replace(x, "\"", "'")))
                .collect::<Vec<_>>()
                .join(","),
            r.clause_hits
                .iter()
                .map(|h| h.to_string())
                .collect::<Vec<_>>()
                .join(",")
        ));
    }
    s.push_str("]}");
    s
}








