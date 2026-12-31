//! 输出：信任表（人看的）与 JSON（机器/Agent 看的）

use deed_macros::contract;

use crate::graph;
use crate::i18n;
use crate::scan::{FnRec, Status};
use std::path::Path;

/// 把绝对路径压成相对 crate 目录的、正斜杠的形式（报告里给人看的那一列）。
#[contract(
    ensures = "!result.contains('\\\\')",
    ensures = "result.len() <= file.to_string_lossy().len()"
)]
pub fn rel(file: &Path, dir: &Path) -> String {
    file.strip_prefix(dir)
        .unwrap_or(file)
        .display()
        .to_string()
        .replace('\\', "/")
}

/// 导出「契约清单」——给 AI 改代码前先读的那份东西。
///
/// 和 `markdown`（信任表）的分工：信任表回答「现在信不信得过」，
/// 契约清单回答「它答应了我什么」。后者是要被贴进上下文里的，
/// 所以只留签名和契约原文，不生成、不算、不评价。
pub fn export_md(crate_name: &str, dir: &Path, recs: &[FnRec]) -> String {
    let en = i18n::is_en();
    let mut s = if en {
        format!("# {crate_name} contract list\n\n")
    } else {
        format!("# {crate_name} 契约清单\n\n")
    };
    if en {
        s.push_str("Before changing code in this crate, read what it has already promised.\n");
        s.push_str("Whether each promise is honored is in the trust report (`deed gate --md`).\n\n");
    } else {
        s.push_str("改这个 crate 的代码之前，先看这些「已经答应出去的性质」。\n");
        s.push_str("每条的兑现状态见信任表（`deed gate --md`）。\n\n");
    }
    let mut any = false;
    for r in recs.iter().filter(|r| r.has_contract()) {
        any = true;
        s.push_str(&format!("## `{}`\n\n", r.name));
        s.push_str(&format!("{}:{}\n\n", rel(&r.file, dir), r.start));
        for q in &r.requires {
            if en {
                s.push_str(&format!("- requires: `{}`\n", q));
            } else {
                s.push_str(&format!("- 前提：`{}`\n", q));
            }
        }
        for e in &r.ensures {
            if en {
                s.push_str(&format!("- ensures: `{}`\n", e));
            } else {
                s.push_str(&format!("- 承诺：`{}`\n", e));
            }
        }
        s.push('\n');
    }
    if !any {
        if en {
            s.push_str("(no function in this crate carries a contract.)\n");
        } else {
            s.push_str("（这个 crate 里没有任何函数挂契约。）\n");
        }
    }
    s
}

/// 同一个东西的 JSON 版，给工具链用（字段名短，方便塞进提示词）。
pub fn export_json(crate_name: &str, dir: &Path, recs: &[FnRec]) -> String {
    // esc 只转义、不加引号（Markdown 表格里要的是裸文本），JSON 这边得自己补上引号。
    let q = |s: &str| format!("\"{}\"", esc(s));
    let mut items: Vec<String> = Vec::new();
    for r in recs.iter().filter(|r| r.has_contract()) {
        let req: Vec<String> = r.requires.iter().map(|x| q(x)).collect();
        let ens: Vec<String> = r.ensures.iter().map(|x| q(x)).collect();
        items.push(format!(
            "{{\"fn\":{},\"at\":{},\"requires\":[{}],\"ensures\":[{}]}}",
            q(&r.name),
            q(&format!("{}:{}", rel(&r.file, dir), r.start)),
            req.join(","),
            ens.join(",")
        ));
    }
    format!(
        "{{\"crate\":{},\"functions\":[{}]}}\n",
        q(crate_name),
        items.join(",")
    )
}

/// 生成 Markdown 版信任表。它存在的唯一理由是**防漂移**：
/// 手写的 TRUST.md 过两周就会和代码对不上，而没人会发现——文档不会编译失败。
/// 所以让它成为生成物，配合 `--check` 就能在 CI 里判「文档过期」。
pub fn markdown(crate_name: &str, dir: &Path, recs: &[FnRec], _scan_ms: u128) -> String {
    let mut sorted: Vec<&FnRec> = recs.iter().collect();
    sorted.sort_by_key(|r| (r.effective.rank(), r.name.clone()));
    let (p, t, a, u) = graph::counts(recs);
    let mut s = String::new();
    if i18n::is_en() {
        s.push_str(&format!("# {crate_name} trust report (generated, do not edit)\n\n"));
    } else {
        s.push_str(&format!("# {crate_name} 信任表（自动生成，勿手改）\n\n"));
    }
    // 刻意不写扫描耗时：它是波动的，写进去 `--check` 就永远判「文档过期」。
    if i18n::is_en() {
        s.push_str(&format!(
            "{} functions · proved {p} / tested {t} / assumed {a} / unproven {u}\n\n",
            recs.len()
        ));
        s.push_str("| level | function | contracts | location | basis |\n|---|---|---|---|---|\n");
    } else {
        s.push_str(&format!(
            "{} 个函数 · proved {p} / tested {t} / assumed {a} / unproven {u}\n\n",
            recs.len()
        ));
        s.push_str("| 等级 | 函数 | 契约 | 位置 | 依据 |\n|---|---|---|---|---|\n");
    }
    for r in sorted {
        if i18n::is_en() {
            s.push_str(&format!(
                "| {} | `{}` | {}req/{}ens | {}:{} | {} |\n",
                r.effective.name(),
                r.name,
                r.requires.len(),
                r.ensures.len(),
                rel(&r.file, dir),
                r.start,
                esc(&r.reason)
            ));
        } else {
            s.push_str(&format!(
                "| {} | `{}` | {}需/{}诺 | {}:{} | {} |\n",
                r.effective.name(),
                r.name,
                r.requires.len(),
                r.ensures.len(),
                rel(&r.file, dir),
                r.start,
                esc(&r.reason)
            ));
        }
    }
    s
}

/// 「可达 / 够不着」两个数：和 Python / JS 的 `reachable` 同一口径。
///
/// 只是把 `fuzz::sampleable_rec` 数一遍，不另立标准——两条口径一旦分开写，
/// 迟早会出现「表上说可达、门禁却没跑」。这里也是 `unreachable` 字段的来源：
/// 写了契约却抽不到的那批已经判红，这个数只是把它们和「本来就没契约的够不着」一起报出来，
/// 让人知道缺口有多大，而不是只在失败那一刻看见几个名字。
fn reach_split(recs: &[FnRec]) -> (usize, usize) {
    let reach = recs.iter().filter(|r| crate::fuzz::sampleable_rec(r)).count();
    (reach, recs.len() - reach)
}

pub fn table(crate_name: &str, dir: &Path, recs: &[FnRec], scan_ms: u128, diff: Option<(usize, usize)>) {
    table_ex(crate_name, dir, recs, scan_ms, diff, &[])
}

/// 带豁免台账的报表。`waived` 里的函数名视为「已认领」，不参与 GATE 判定。
///
/// 为什么不能只改退出码、报表照旧：屏幕上会出现「退出码 0 + GATE: FAIL」，
/// 读 CI 日志的人第一反应是「豁免没生效」，第二轮就把豁免删了。
pub fn table_ex(crate_name: &str, dir: &Path, recs: &[FnRec], scan_ms: u128, diff: Option<(usize, usize)>, waived: &[String]) {
    println!();
    println!("TRUST REPORT (P1 / Rust)   {crate_name}");
    let mut sorted: Vec<&FnRec> = recs.iter().collect();
    sorted.sort_by_key(|r| (r.effective.rank(), r.name.clone()));
    let (p, t, a, u) = graph::counts(recs);
    let (reach, unreach) = reach_split(recs);
    let mut head = if i18n::is_en() {
        format!(
            "{} functions · scanned {} ms · reachable {reach}/{n} · proved {p} / tested {t} / assumed {a} / unproven {u}",
            recs.len(),
            scan_ms,
            n = recs.len()
        )
    } else {
        format!(
            "{} 个函数 · 扫描 {} ms · 可达 {reach}/{n} · proved {p} / tested {t} / assumed {a} / unproven {u}",
            recs.len(),
            scan_ms,
            n = recs.len()
        )
    };
    if let Some((touched, skipped)) = diff {
        if i18n::is_en() {
            head.push_str(&format!(" · incremental: {touched} touched, {skipped} unaffected skipped"));
        } else {
            head.push_str(&format!(" · 增量: 触碰 {touched} 个，跳过 {skipped} 个未受影响"));
        }
    }
    println!("{head}");
    println!("{}", "-".repeat(86));
    for r in sorted {
        let tag = r.effective.name();
        let mark = match r.effective {
            Status::Proved | Status::Tested => "✓",
            Status::Assumed => "·",
            Status::Unproven => "✗",
        };
        let vis = if r.is_pub { "pub " } else { "    " };
        if i18n::is_en() {
            println!(
                "  {tag:<9}{mark} {vis}{name:<18}contract {req}req/{ens}ens  {file}:{line}   {reason}",
                tag = tag,
                mark = mark,
                vis = vis,
                name = r.name,
                req = r.requires.len(),
                ens = r.ensures.len(),
                file = rel(&r.file, dir),
                line = r.start,
                reason = r.reason
            );
        } else {
            println!(
                "  {tag:<9}{mark} {vis}{name:<18}契约 {req}需/{ens}诺   {file}:{line}   {reason}",
                tag = tag,
                mark = mark,
                vis = vis,
                name = r.name,
                req = r.requires.len(),
                ens = r.ensures.len(),
                file = rel(&r.file, dir),
                line = r.start,
                reason = r.reason
            );
        }
    }
    println!("{}", "-".repeat(86));

    let fails = graph::public_failures(recs);
    let live: Vec<&str> = recs
        .iter()
        .filter(|r| r.effective == Status::Unproven && !waived.iter().any(|w| w == &r.name))
        .map(|r| r.name.as_str())
        .collect();
    if live.is_empty() {
        if waived.is_empty() {
            println!("GATE: PASS");
        } else if i18n::is_en() {
            println!("GATE: PASS ({} violation(s) waived and accounted for)", waived.len());
        } else {
            println!("GATE: PASS（其中 {} 处违约已认领豁免）", waived.len());
        }
    } else {
        println!("GATE: FAIL");
        for (f, path) in fails.iter().filter(|(f, _)| !waived.iter().any(|w| w == f)) {
            if i18n::is_en() {
                println!("  public API `{f}` exposes an unhonored contract: {}", path.join(" → "));
            } else {
                println!("  公开 API `{f}` 暴露未兑现契约：{}", path.join(" → "));
            }
        }
        let private: Vec<&str> = recs
            .iter()
            .filter(|r| r.effective == Status::Unproven && !r.is_pub && !waived.iter().any(|w| w == &r.name))
            .map(|r| r.name.as_str())
            .collect();
        if !private.is_empty() {
            if i18n::is_en() {
                println!("  other unhonored (non-pub): {}", private.join(", "));
            } else {
                println!("  其余未兑现（非 pub）：{}", private.join(", "));
            }
        }
    }
    let assumed_pub: Vec<&str> = recs
        .iter()
        .filter(|r| r.is_pub && r.effective == Status::Assumed)
        .map(|r| r.name.as_str())
        .collect();
    if !assumed_pub.is_empty() {
        if i18n::is_en() {
            println!(
                "  note: these public functions are only assumed (no contract or no coverage): {}",
                assumed_pub.join(", ")
            );
        } else {
            println!("  提醒：这些公开函数只有 assumed（无契约或无覆盖）：{}", assumed_pub.join(", "));
        }
    }
    // 尾注把「足够不着」说清楚：表头那个「可达」是分子，这个数是分母的差额。
    // 不看这一句，读者只会看到一堆 assumed，分不清「还没写」和「写了也验不了」。
    if unreach > 0 {
        if i18n::is_en() {
            println!(
                "  a further {unreach} cannot be sampled (&self / async / unsafe / params out of range / side effects): with a contract they gate red, without one only the reason is shown"
            );
        } else {
            println!("  另有 {unreach} 个抽不到（&self / async / unsafe / 参数在射程外 / 带副作用）：写了契约即判红，没写只报原因");
        }
    }
    println!();
}

pub fn json(crate_name: &str, dir: &Path, recs: &[FnRec], pass: bool, diff: Option<(usize, usize)>) -> String {
    let (p, t, a, u) = graph::counts(recs);
    let (reach, unreach) = reach_split(recs);
    let mut s = String::new();
    s.push('{');
    s.push_str(&format!("\"crate\":\"{}\",", esc(crate_name)));
    s.push_str(&format!("\"root\":\"{}\",", esc(&dir.display().to_string())));
    s.push_str(&format!("\"gate\":\"{}\",", if pass { "pass" } else { "fail" }));
    s.push_str(&format!(
        "\"counts\":{{\"proved\":{p},\"tested\":{t},\"assumed\":{a},\"unproven\":{u}}},"
    ));
    s.push_str(&format!(
        "\"reachable\":{reach},\"unreachable\":{unreach},"
    ));
    if let Some((touched, skipped)) = diff {
        s.push_str(&format!(
            "\"diff\":{{\"touched\":{touched},\"skipped\":{skipped}}},"
        ));
    }
    s.push_str("\"functions\":[");
    for (i, r) in recs.iter().enumerate() {
        if i > 0 {
            s.push(',');
        }
        s.push_str(&format!(
            "{{\"name\":\"{}\",\"module\":\"{}\",\"file\":\"{}\",\"line\":{},\"pub\":{},\"declared\":\"{}\",\"effective\":\"{}\",\"requires\":{},\"ensures\":{},\"callees\":[{}],\"reason\":\"{}\",\"reachable\":{},\"unreach\":\"{}\"}}",
            esc(&r.name),
            esc(&r.module),
            esc(&rel(&r.file, dir)),
            r.start,
            r.is_pub,
            r.status.name(),
            r.effective.name(),
            r.requires.len(),
            r.ensures.len(),
            r.callees
                .iter()
                .map(|c| format!("\"{}\"", esc(c)))
                .collect::<Vec<_>>()
                .join(","),
            esc(&r.reason),
            crate::fuzz::sampleable_rec(r),
            esc(&crate::fuzz::reach_reason(r).unwrap_or_default())
        ));
    }
    s.push_str("]}");
    s
}

/// JSON 字符串转义。契约抓的是"转义完不该还剩真正的换行/回车"——
/// 这条看着小，但 `\n` 漏掉的那一版 JSON 依然"能生成"，只是客户端解析会炸。
#[contract(
    ensures = "!result.contains('\\n')",
    ensures = "!result.contains('\\r')",
    ensures = "result.len() <= s.len() * 2 + 1",
    ensures = "result.matches('\"').count() == s.matches('\"').count()"
)]
pub fn esc(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => {}
            '\t' => out.push_str("\\t"),
            c => out.push(c),
        }
    }
    out
}




