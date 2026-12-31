//! deed —— P1 命令行
//!
//!   deed scan   只扫描，不出门禁结论
//!   deed fuzz   生成契约模糊测试（tests/deed_fuzz.rs）
//!   deed gate   cargo test + 跨函数信任传播 + 门禁（默认）
//!   deed diff   只算被 git diff 波及的子图（增量模式）
//!   deed doctor 环境与工程自检（换机器、换路径第一件事）
//!   deed export 导出契约清单（md/json，给 AI 改代码前读）
//!
//! 退出码：0 PASS / 1 FAIL（有未兑现契约）/ 2 用法或环境错误

// 内核在 lib.rs 里，bin 只是薄壳——同一个 crate 既要能跑，也要能被自己的契约测试导入。
use deed_cli::{cli, fuzz, graph, mutate, report, scan};

use scan::{FnRec, Status};
use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Instant;

/// 门禁判死的统一入口：有 `--waive` 就按台账分堆，没有就回到原判定。
///
/// 为什么不直接改 `cli::verdict_fail`：那个函数挂着自己的契约、也是自验收对象，
/// 它的语义就该只有「有没有 unproven」这一件事。豁免是它上面的一层策略，
/// 策略会变（团队要求、排期、债主），底线不该跟着变。
/// 把「够不着」变成看得见的东西。
///
/// 两条口径，和 Python / JS 后端对齐：
///   - 没写契约的够不着函数：只报原因，不算违约（本来也没承诺什么）；
///   - **写了契约却抽不到**：判红（`Unproven`），原因写进 reason。
///     理由：契约没跑过就是没验，和跑挂了在「能不能信」上是同一件事；
///     把它悄悄记成 assumed，等于让「写了契约」本身变成一张免检通行证。
///     不想现在管就给 `--waive`，让它在台账上留下痕迹，而不是肉眼看不见。
fn mark_unreach(recs: &mut [FnRec], fail: bool) {
    for r in recs.iter_mut() {
        if let Some(why) = r.unreach.clone() {
            // 无条件覆盖：`run_tests` 会把所有没跑的函数都记成「参数类型不支持抽样」，
            // 而 `&self` / async / unsafe 的参数类型可能完全正常——不覆盖就会把真原因埋掉。
            r.reason = if r.has_contract() {
                if deed_cli::i18n::is_en() {
                    format!("unreachable: {why}")
                } else {
                    format!("抽不到：{why}")
                }
            } else if deed_cli::i18n::is_en() {
                format!("unreachable (no contract): {why}")
            } else {
                format!("抽不到（未写契约）：{why}")
            };
            if fail && r.has_contract() {
                r.status = Status::Unproven;
                r.effective = Status::Unproven;
            }
        }
    }
}

fn gate_fail_with_waivers(args: &[String], recs: &[FnRec]) -> (bool, Vec<String>) {
    let Some(path) = cli::arg_value(args, "--waive") else {
        return (cli::verdict_fail(recs), Vec::new());
    };
    let mut ws = match cli::load_waivers(std::path::Path::new(&path)) {
        Ok(w) => w,
        Err(e) => {
            eprintln!("deed: {e}");
            std::process::exit(2);
        }
    };
    if ws.is_empty() {
        if deed_cli::i18n::is_en() {
            println!("WAIVE: the list has no entries ({path}); treating as no waivers");
        } else {
            println!("{}", deed_cli::i18n::line(
                format!("WAIVE: 清单里没有任何条目（{path}），按无豁免处理"),
                format!("WAIVE: ledger has no entries ({path}); treating as no waivers"),
            ));
        }
    }
    let (fails, waived) = cli::split_fails(recs, &mut ws);
    if !waived.is_empty() {
        if deed_cli::i18n::is_en() {
            println!(
                "WAIVED: {} violation(s) claimed and excluded from the gate: {}",
                waived.len(),
                waived.join(", ")
            );
        } else {
            println!("{}", deed_cli::i18n::line(
                format!("WAIVED: {} 处违约已认领，不计入门禁：{}", waived.len(), waived.join(", ")),
                format!("WAIVED: {} violations claimed, not counted in the gate: {}", waived.len(), waived.join(", ")),
            ));
        }
    }
    // 两条「账要对得上」的提示：到期不生效、没用到的条目点名。
    // 少了它们，豁免清单就会变成一张只增不减的废纸。
    for w in ws.iter().filter(|w| w.expired) {
        if deed_cli::i18n::is_en() {
            println!("NOTE waiver `{}` has expired and does not apply this run (time to pay up)", w.name);
        } else {
            println!("NOTE 豁免 `{}` 已到期，本次不生效（该还了）", w.name);
        }
    }
    let stale: Vec<&str> = ws
        .iter()
        .filter(|w| !w.used && !w.expired)
        .map(|w| w.name.as_str())
        .collect();
    if !stale.is_empty() {
        if deed_cli::i18n::is_en() {
            println!(
                "NOTE these waivers matched no violation — probably fixed, consider deleting: {}",
                stale.join(", ")
            );
        } else {
            println!(
                "NOTE 以下豁免没命中任何违约——可能已修好，建议删掉：{}",
                stale.join(", ")
            );
        }
    }
    if !fails.is_empty() {
        if deed_cli::i18n::is_en() {
            println!("GATE failures: {}", fails.join(", "));
        } else {
            println!("GATE 失败项：{}", fails.join(", "));
        }
    }
    (!fails.is_empty(), waived)
}

/// `cargo install` 之后，人的第一个动作一定是敲这两个开关。
///
/// 不做的话它们会被当成子命令走过去读 Cargo.toml，报「没找到 [package] name」——
/// 明明装成功了，看起来像装坏了。这种第一印象比缺功能贵得多。
const USAGE: &str = "\
deed —— 契约门禁：把「谁验过、谁没验」算成一个可比较的数

用法：
  deed [子命令] [选项]

子命令（缺省 gate）：
  gate    跑测试 + 跨函数信任传播 + 出门禁结论
  scan    只扫描契约与调用图，不下结论
  fuzz    按契约生成抽样测试 tests/deed_fuzz.rs
  diff    只算本次改动波及的子图（配 --base）
  doctor  环境与工程自检（换机器、换路径第一件事）
  export  导出契约清单（--format md|json，给 AI 改代码前读）
  mutate  用变异检验「契约到底有没有牙齿」

常用选项：
  --crate <dir>       目标 crate 目录（缺省 .）
  --json              只输出 JSON，报告正文不上屏（脚本用）
  --min <level>       门禁下限：proved | tested | assumed
  --waive <file>      豁免台账（函数名 | 到期日 | 理由）
  --samples <n>       每函数抽样次数（缺省 120000）
  --time-budget <s>   按秒给预算，自动折算抽样数
  --release           release 档也真查契约（默认只在 debug 断言里求值）
  --lang <zh|en>      报告语言（也可用 DEED_LANG，缺省 zh）

  -h, --help          这份说明
  -V, --version       版本号

退出码：0 PASS ／ 1 FAIL（有未兑现的契约）／ 2 用法或环境错误
";

const USAGE_EN: &str = "\
deed — contract gate: turns \"who verified what\" into a number a CI job can gate on

Usage:
  deed [subcommand] [options]

Subcommands (default: gate):
  gate    run tests + cross-function trust propagation + print the gate verdict
  scan    scan contracts and the call graph only, no verdict
  fuzz    generate sampling tests (tests/deed_fuzz.rs) from the contracts
  diff    only the subgraph touched by the current change (with --base)
  doctor  environment and project self-check (first thing to run on a new machine)
  export  export the contract list (--format md|json) to feed an AI before editing
  mutate  check whether the contracts actually have teeth

Common options:
  --crate <dir>       target crate directory (default .)
  --json              print JSON only, no human report (for scripts; always English)
  --min <level>       gate floor: proved | tested | assumed
  --waive <file>      waiver ledger (function name | due date | reason)
  --samples <n>       samples per function (default 120000)
  --time-budget <s>   give a per-second budget instead, converted into sample count
  --release           evaluate contracts in release too (by default only debug asserts)
  --lang <zh|en>      report language (also DEED_LANG; default zh)

  -h, --help          this text
  -V, --version       version

Exit codes: 0 PASS / 1 FAIL (a contract was not honored) / 2 usage or environment error
";

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();

    // 语言要在任何输出之前定下来：`--help` / `--version` 自己也是要翻译的输出。
    // `--json` 强制英文（machine = true）：机器接口不能随机器语言变。
    let machine = args.iter().any(|a| a == "--json");
    let lang_arg = cli::arg_value(&args, "--lang");
    if let Err(e) = deed_cli::i18n::init(lang_arg.as_deref(), machine) {
        eprintln!("{e}");
        std::process::exit(2);
    }

    if args.iter().any(|a| a == "-h" || a == "--help") {
        print!("{}", deed_cli::i18n::t(USAGE, USAGE_EN));
        return;
    }
    if args.iter().any(|a| a == "-V" || a == "--version") {
        if deed_cli::i18n::is_en() {
            println!(
                "deed {} — contract gate  {}",
                env!("CARGO_PKG_VERSION"),
                env!("CARGO_PKG_REPOSITORY")
            );
        } else {
            println!("{}", deed_cli::i18n::line(
                format!("deed {} — 契约门禁  {}", env!("CARGO_PKG_VERSION"), env!("CARGO_PKG_REPOSITORY")),
                format!("deed {} — contract gate  {}", env!("CARGO_PKG_VERSION"), env!("CARGO_PKG_REPOSITORY")),
            ));
        }
        return;
    }
    let cmd = args
        .iter()
        .find(|a| !a.starts_with('-'))
        .map(|s| s.as_str())
        .unwrap_or("gate")
        .to_string();
    let crate_dir = cli::arg_value(&args, "--crate").unwrap_or_else(|| ".".to_string());
    let json = args.iter().any(|a| a == "--json");
    let base = cli::arg_value(&args, "--base").unwrap_or_else(|| "HEAD".to_string());
    // --md <path>：把信任表写成 Markdown；配 --check 只比对不写，用于 CI 抓「文档漂移」。
    let md: Option<String> = cli::arg_value(&args, "--md");
    let check = args.iter().any(|a| a == "--check");
    let min_level: Option<String> = cli::arg_value(&args, "--min");
    let min_samples: Option<u64> = cli::arg_value(&args, "--min-samples").and_then(|s| s.parse().ok());
    // --release：让门禁在 release 档也真的查契约。契约默认只在 debug 断言里求值，
    // release 下被折叠掉——那种情况跑出来的「PASS」是假的（什么都没查）。
    let release = args.iter().any(|a| a == "--release");
    let samples: usize = cli::arg_value(&args, "--samples")
        .and_then(|s| s.parse().ok())
        .unwrap_or(120_000);
    // 按秒给预算：域变宽后单次调用更贵，靠减抽样数凑时间会把小工程验得太糙。
    let time_budget: Option<u64> = cli::arg_value(&args, "--time-budget").and_then(|s| s.parse().ok());
    let dir = PathBuf::from(&crate_dir);

    let crate_name = match cli::read_crate_name(&dir) {
        Some(n) => n,
        None => {
            eprintln!("{}", deed_cli::i18n::line(
                format!("deed: {} 里没找到 Cargo.toml 的 [package] name", dir.display()),
                format!("deed: no [package] name in Cargo.toml under {}", dir.display()),
            ));
            std::process::exit(2);
        }
    };

    let t0 = Instant::now();
    let mut recs = scan::collect(&dir);
    let scan_ms = t0.elapsed().as_millis();
    if recs.is_empty() {
        println!("{}", deed_cli::i18n::line(
            format!("deed: {} 里没有找到任何函数", dir.display()),
            format!("deed: no functions found in {}", dir.display()),
        ));
        return;
    }

    // --time-budget：把秒数换成每函数抽样数。
    // 以前按固定系数 2µs/次估，实测 debug 构建下约 0.85ms/次——错了约 400 倍，
    // `--time-budget 20` 实际要跑二十分钟。固定系数换台机器、换个构建档位还会再偏，
    // 所以改成先真跑一小批粗测单样本成本，再折算总抽样数（见 P1_6_VERIFY.md §3 方案 B）。
    let samples = match time_budget {
        Some(secs) => match cmd.as_str() {
            // scan 不跑测试，给秒数没有意义，按默认抽样数走。
            "gate" | "diff" | "fuzz" => calibrate(&dir, &crate_name, &recs, secs, samples),
            _ => samples,
        },
        None => samples,
    };

    match cmd.as_str() {
        // export：把契约原文导出成「给读代码的东西看」的清单。
        // 为什么单开一个命令：`gate` 的输出是给人扫一眼的宽表，塞进 AI 的上下文里
        // 一半是空格和省略号；而 AI 改代码时真正需要的只有「这个函数答应了什么」。
        "export" => {
            let fmt = cli::arg_value(&args, "--format").unwrap_or_else(|| "md".to_string());
            let text = if fmt == "json" {
                report::export_json(&crate_name, &dir, &recs)
            } else {
                report::export_md(&crate_name, &dir, &recs)
            };
            // --out 落盘、--check 只比对：契约清单是**喂给 AI 的输入**，
            // 它一旦和代码里的契约不一致，AI 就会照着过期的承诺改代码——比文档过期更贵。
            match &md {
                Some(p) => {
                    if !write_or_check(p, &text, check) {
                        std::process::exit(1);
                    }
                }
                None => print!("{text}"),
            }
            return;
        }
        "scan" => {
            // 不跑测试：全部按「有契约=tested 待验证 / 无契约=assumed」展示结构
            for r in recs.iter_mut() {
                r.status = if r.has_contract() {
                    Status::Assumed
                } else {
                    Status::Assumed
                };
            }
            graph::propagate(&mut recs);
            mark_unreach(&mut recs, false);
            if json {
                println!("{}", report::json(&crate_name, &dir, &recs, true, None));
            } else {
                report::table(&crate_name, &dir, &recs, scan_ms, None);
            }
        }
        "fuzz" => {
            let n = write_fuzz(&dir, &crate_name, &recs, samples);
            println!("{}", deed_cli::i18n::line(
                format!("deed: 已生成 {} 个函数的模糊测试 -> tests/deed_fuzz.rs", n),
                format!("deed: generated fuzz tests for {} functions -> tests/deed_fuzz.rs", n),
            ));
            for r in recs.iter_mut() {
                r.status = Status::Assumed;
            }
            graph::propagate(&mut recs);
            mark_unreach(&mut recs, true);
            let unreach_n = recs.iter().filter(|r| r.unreach.is_some()).count();
            let unreach_c = recs
                .iter()
                .filter(|r| r.unreach.is_some() && r.has_contract())
                .count();
            if unreach_n > 0 {
                println!("{}", deed_cli::i18n::line(
                    format!("deed: {unreach_n} 个函数抽不到（其中 {unreach_c} 个写了契约，门禁会判红）"),
                    format!("deed: {unreach_n} functions cannot be sampled ({unreach_c} of them carry contracts; the gate will fail)"),
                ));
            }
            report::table(&crate_name, &dir, &recs, scan_ms, None);
        }
        "gate" => {
            // 门禁自己保证「测试存在且是最新的」：以前靠人先跑 `deed fuzz`，
            // 没人跑就只剩一个空 cargo test，全员被冤枉成 tested。
            write_fuzz(&dir, &crate_name, &recs, samples);
            run_tests(&dir, &mut recs, release, json);
            graph::propagate(&mut recs);
            mark_unreach(&mut recs, true);
            let (fail, waived) = gate_fail_with_waivers(&args, &recs);
            let mut policy_fail = false;
            if json {
                println!("{}", report::json(&crate_name, &dir, &recs, !fail, None));
            } else {
                report::table_ex(&crate_name, &dir, &recs, scan_ms, None, &waived);
                // 每条 `tested` 背后的证据是「每函数抽了多少次」。300 次的通过和
                // 8000 次的通过不是一回事，但报表上都写 tested，看的人无从分辨。
                if deed_cli::i18n::is_en() {
                    println!(
                        "evidence strength: {samples} samples per contract function (--min-samples sets a floor)"
                    );
                } else {
                    println!("{}", deed_cli::i18n::line(
                        format!("证据强度：每个契约函数 {samples} 次抽样（--min-samples 可对它设底）"),
                        format!("evidence strength: {samples} samples per contracted function (--min-samples sets a floor)"),
                    ));
                }
            }
            // --min-samples：给「证据够不够」设底。和 --min 的区别是：
            // --min 管结论等级（这函数算不算可信），--min-samples 管这个等级是怎么来的。
            if let Some(floor) = min_samples {
                if (samples as u64) < floor {
                    policy_fail = true;
                    println!("{}", deed_cli::i18n::line(
                        format!("POLICY: FAIL（每函数只抽了 {samples} 次，低于要求的 {floor} 次）"),
                        format!("POLICY: FAIL (only {samples} samples per function, below the required {floor})"),
                    ));
                } else {
                    println!("{}", deed_cli::i18n::line(
                        format!("POLICY: PASS（证据强度 {samples} 次/函数，要求 >= {floor}）"),
                        format!("POLICY: PASS ({samples} samples per function, required >= {floor})"),
                    ));
                }
            }
            if let Some(p) = &md {
                if !emit_md(p, &crate_name, &dir, &recs, scan_ms, check) {
                    std::process::exit(1);
                }
            }
            // --min <proved|tested|assumed>：把「最低可信等级」当策略开关。
            // 为什么需要它：GATE 只问「有没有 unproven」，那是底线；一个团队完全可以
            // 要求「公开 API 不许停在 assumed」——这层要求是策略，不是缺陷，所以单列 POLICY。
            if let Some(lv) = &min_level {
                let floor = Status::from_name(lv);
                let low: Vec<(&str, Status)> = recs
                    .iter()
                    .map(|r| (r.name.as_str(), r.effective))
                    .filter(|(_, s)| s.rank() < floor.rank())
                    .collect();
                if low.is_empty() {
                    println!("{}", deed_cli::i18n::line(
                        format!("POLICY: PASS（全部函数 >= {}）", floor.name()),
                        format!("POLICY: PASS (all functions >= {})", floor.name()),
                    ));
                } else {
                    policy_fail = true;
                    println!("{}", deed_cli::i18n::line(
                        format!("POLICY: FAIL（{} 个函数低于 {}）", low.len(), floor.name()),
                        format!("POLICY: FAIL ({} functions below {})", low.len(), floor.name()),
                    ));
                    for (n, s) in low.iter().take(12) {
                        println!("{}", deed_cli::i18n::line(
                            format!("  `{n}` 只有 {}", s.name()),
                            format!("  `{n}` is only {}", s.name()),
                        ));
                    }
                    if low.len() > 12 {
                        println!("{}", deed_cli::i18n::line(
                            format!("  ……另有 {} 个", low.len() - 12),
                            format!("  …and {} more", low.len() - 12),
                        ));
                    }
                }
            }
            // 后门清单：`#[deed(skip)]` 没写理由。它不会让门禁变红（作者有权这么做），
            // 但必须每次都被念一遍——不然「关掉抽样」就成了没人看得见的一行代码。
            let naked: Vec<&str> = recs
                .iter()
                .filter(|r| r.skip_naked)
                .map(|r| r.name.as_str())
                .collect();
            if !naked.is_empty() {
                println!("{}", deed_cli::i18n::line(
                    format!("BACKDOOR: {} 处 `#[deed(skip)]` 没写理由：{}", naked.len(), naked.join(", ")),
                    format!("BACKDOOR: {} `#[deed(skip)]` without a reason: {}", naked.len(), naked.join(", ")),
                ));
            }
            std::process::exit(if fail || policy_fail { 1 } else { 0 });
        }
        "diff" => {
            let changed = match git_changed(&dir, &base) {
                Some(c) => c,
                None => {
                    eprintln!("{}", deed_cli::i18n::line(
                        "deed: git diff 失败（不是 git 仓库，或 --base 不存在），改用全量门禁。".to_string(),
                        "deed: git diff failed (not a git repo, or --base missing); falling back to a full gate.".to_string(),
                    ));
                    write_fuzz(&dir, &crate_name, &recs, samples);
                    run_tests(&dir, &mut recs, release, json);
                    graph::propagate(&mut recs);
                    mark_unreach(&mut recs, true);
                    let (fail, waived) = gate_fail_with_waivers(&args, &recs);
                    if json {
                        println!("{}", report::json(&crate_name, &dir, &recs, !fail, None));
                    } else {
                        report::table_ex(&crate_name, &dir, &recs, scan_ms, None, &waived);
                    }
                    std::process::exit(if fail { 1 } else { 0 });
                }
            };
            let touched: HashSet<String> = recs
                .iter()
                .filter(|r| changed.iter().any(|(f, a, b)| cli::same_file(&r.file, f) && r.start <= *b && r.end >= *a))
                .map(|r| r.name.clone())
                .collect();
            let affected = graph::ancestors(&recs, &touched);
            let skipped = recs.len() - affected.len();

            write_fuzz(&dir, &crate_name, &recs, samples);
            run_tests(&dir, &mut recs, release, json);
            graph::propagate(&mut recs);
            mark_unreach(&mut recs, true);
            let affected_recs: Vec<FnRec> = recs
                .iter()
                .filter(|r| affected.contains(&r.name))
                .cloned()
                .collect();
            // 增量门禁只看本次波及面；存量债务单独提示，避免"改了别人的锅"
            let (fail, waived) = gate_fail_with_waivers(&args, &affected_recs);
            let debt = recs
                .iter()
                .filter(|r| !affected.contains(&r.name) && r.effective == Status::Unproven)
                .count();
            if json {
                println!(
                    "{}",
                    report::json(&crate_name, &dir, &affected_recs, !fail, Some((touched.len(), skipped)))
                );
            } else {
                report::table_ex(
                    &crate_name,
                    &dir,
                    &affected_recs,
                    scan_ms,
                    Some((touched.len(), skipped)),
                    &waived,
                );
                if debt > 0 {
                    println!("{}", deed_cli::i18n::line(
                        format!("  注意：改动面之外还有 {debt} 个未兑现契约（存量债务，不计入本次门禁）"),
                        format!("  note: {debt} unfulfilled contracts outside the changed area (existing debt, not counted in this gate)"),
                    ));
                    println!();
                }
            }
            std::process::exit(if fail { 1 } else { 0 });
        }
        "mutate" => {
            let max_per_fn = cli::arg_value(&args, "--max-per-fn")
                .and_then(|v| v.parse().ok())
                .unwrap_or(6usize);
            let budget = cli::arg_value(&args, "--budget")
                .and_then(|v| v.parse().ok())
                .unwrap_or(30usize);
            // 变异测试要问的是「这个变异体会不会被咬住」，不是「抽样多密」。
            // 默认 2 万次/函数就够了，比门禁的 12 万省一个数量级——
            // 否则每个变异体都要重跑一遍重抽样，几十个变异体就是几小时。
            let samples = cli::arg_value(&args, "--samples")
                .and_then(|v| v.parse().ok())
                .unwrap_or(20_000usize);
            let only = cli::arg_value(&args, "--only");
            let reports = mutate::run(&dir, max_per_fn, budget, samples, only);
            if reports.is_empty() {
                eprintln!("{}", deed_cli::i18n::line(
                    "deed mutate: 没有产出结论（基线没过或没有可测函数），门禁不通过。".to_string(),
                    "deed mutate: produced no verdict (baseline failed, or nothing testable); the gate does not pass.".to_string(),
                ));
                std::process::exit(2);
            }
            // `--json` 时 stdout 只留一份机器可读的 JSON，人类报告不打印——
            // 混在一起的话 CI 里 json.load() 会直接撞上报告正文（踩过：注释说支持 JSON，
            // 实际文件第一行是 "MUTATE REPORT"，python 解析在第 1 行第 1 列就崩）
            if json {
                println!("{}", mutate::json(&reports));
            } else {
                mutate::print(&reports);
            }
            let weak = reports.iter().any(|r| !r.survived.is_empty());
            std::process::exit(if weak { 1 } else { 0 });
        }
        "doctor" => {
            let bad = doctor(&dir);
            std::process::exit(if bad { 1 } else { 0 });
        }
        other => {
            eprintln!("{}", deed_cli::i18n::line(
                format!("deed: 未知命令 `{other}`。可用: scan | fuzz | gate | diff"),
                format!("deed: unknown command `{other}`. Available: scan | fuzz | gate | diff"),
            ));
            std::process::exit(2);
        }
    }
}


// ---------------------------------------------------------------- 跑测试

/// 写 Markdown 信任表；`check` 时只比对。返回 false 表示「文档已过期」。
fn emit_md(path: &str, crate_name: &str, dir: &Path, recs: &[FnRec], scan_ms: u128, check: bool) -> bool {
    let text = report::markdown(crate_name, dir, recs, scan_ms);
    write_or_check(path, &text, check)
}

/// 落盘或比对。两者共用一个函数，是因为「生成物」和「喂给 AI 的契约清单」
/// 的失效方式完全一样：没人重跑就悄悄过期，而过期的东西不会报错。
fn write_or_check(path: &str, text: &str, check: bool) -> bool {
    if check {
        match std::fs::read_to_string(path) {
            Ok(old) if old == text => {
                println!("{}", deed_cli::i18n::line(
                    format!("deed: {path} 与代码一致"),
                    format!("deed: {path} matches the code"),
                ));
                true
            }
            Ok(_) => {
                eprintln!("{}", deed_cli::i18n::line(
                    format!("deed: {path} 与代码不一致（内容漂移），重新生成一次覆盖它"),
                    format!("deed: {path} is out of sync with the code; regenerate once to overwrite it"),
                ));
                false
            }
            Err(_) => {
                eprintln!("{}", deed_cli::i18n::line(
                    format!("deed: {path} 不存在，先跑一次不带 --check 的生成"),
                    format!("deed: {path} does not exist; run generation once without --check"),
                ));
                false
            }
        }
    } else {
        match std::fs::write(path, text) {
            Ok(_) => {
                println!("{}", deed_cli::i18n::line(
                    format!("deed: -> {path}（{} 行）", text.lines().count()),
                    format!("deed: -> {path} ({} lines)", text.lines().count()),
                ));
                true
            }
            Err(e) => {
                eprintln!("{}", deed_cli::i18n::line(
                    format!("deed: 写不了 {path}（{e}）"),
                    format!("deed: cannot write {path} ({e})"),
                ));
                false
            }
        }
    }
}

/// 环境与工程自检。换机器、换路径、换人接手时，先把这七件事查一遍：
/// 它们各自都能让门禁「跑得不对但看起来正常」，比报错更难查。
fn doctor(dir: &Path) -> bool {
    let mut bad = false;
    println!("{}", deed_cli::i18n::line(
        "DEED DOCTOR —— 环境与工程自检".to_string(),
        "DEED DOCTOR —— environment and project self-check".to_string(),
    ));
    println!("{}", "-".repeat(72));

    // 1. cargo 能不能跑（最常见：PATH 里没有 Rust 的 bin）
    match Command::new("cargo").arg("--version").output() {
        Ok(o) if o.status.success() => {
            let v = String::from_utf8_lossy(&o.stdout).trim().to_string();
            println!("  [OK]   cargo: {v}");
        }
        _ => {
            bad = true;
            println!("{}", deed_cli::i18n::line(
                "  [FAIL] 跑不了 cargo —— 把 Rust 的 bin 目录放进 PATH".to_string(),
                "  [FAIL] cannot run cargo —— put Rust's bin directory on PATH".to_string(),
            ));
        }
    }

    // 2. 是不是一个能认出来的 crate
    match cli::read_crate_name(dir) {
        Some(n) => println!("  [OK]   crate: {n}  ({})", dir.display()),
        None => {
            bad = true;
            println!("{}", deed_cli::i18n::line(
                format!("  [FAIL] {} 下没有 Cargo.toml 的 [package] name —— 这不是一个 crate 目录", dir.display()),
                format!("  [FAIL] no [package] name in Cargo.toml under {} —— this is not a crate directory", dir.display()),
            ));
        }
    }

    // 3. 契约宏是不是可以从这个 crate 里用到
    let manifest = dir.join("Cargo.toml");
    let has_macros = std::fs::read_to_string(&manifest)
        .map(|s| s.contains("deed-macros") || s.contains("deed_macros"))
        .unwrap_or(false);
    if has_macros {
        println!("{}", deed_cli::i18n::line(
            "  [OK]   依赖里有 deed-macros".to_string(),
            "  [OK]   deed-macros is a dependency".to_string(),
        ));
    } else {
        bad = true;
        println!("{}", deed_cli::i18n::line(
            "  [FAIL] Cargo.toml 里没有 deed-macros —— `#[contract]` 根本编译不过".to_string(),
            "  [FAIL] no deed-macros in Cargo.toml —— `#[contract]` will not compile at all".to_string(),
        ));
    }

    // 4. 契约测试是生成物：没有也能跑（gate 会现生成），过旧才是问题
    let t = dir.join("tests").join("deed_fuzz.rs");
    match std::fs::metadata(&t) {
        Ok(m) => {
            let probes = std::fs::read_to_string(&t)
                .map(|s| s.matches("fn probe_").count())
                .unwrap_or(0);
            println!("{}", deed_cli::i18n::line(
                format!("  [OK]   tests/deed_fuzz.rs 存在：{probes} 个探针 / {} 字节（gate 每次重写）", m.len()),
                format!("  [OK]   tests/deed_fuzz.rs exists: {probes} probes / {} bytes (rewritten by every gate)", m.len()),
            ));
        }
        Err(_) => println!("{}", deed_cli::i18n::line(
            "  [NOTE] tests/deed_fuzz.rs 还没生成 —— 第一次 `deed gate` 会自动写".to_string(),
            "  [NOTE] tests/deed_fuzz.rs not generated yet —— the first `deed gate` writes it".to_string(),
        )),
    }

    // 5. 增量门禁（--base）要靠 git；不是仓库就只能退化成全量
    match Command::new("git")
        .args(["rev-parse", "--is-inside-work-tree"])
        .current_dir(dir)
        .output()
    {
        Ok(o) if o.status.success() => println!("{}", deed_cli::i18n::line(
            "  [OK]   是 git 工作区（`deed diff --base` 可用）".to_string(),
            "  [OK]   inside a git work tree (`deed diff --base` available)".to_string(),
        )),
        _ => println!("{}", deed_cli::i18n::line(
            "  [NOTE] 不在 git 工作区：`deed diff` 会退化成全量门禁".to_string(),
            "  [NOTE] not a git work tree: `deed diff` degrades to a full gate".to_string(),
        )),
    }

    // 6. 抽样射程：有多少函数真能被观测到。这个数字决定门禁的含金量，
    //    比「有多少个函数」重要得多。
    let recs = scan::collect(dir);
    let contract = recs.iter().filter(|r| r.has_contract()).count();
    let covered = recs.iter().filter(|r| fuzz::covers(r)).count();
    println!("{}", deed_cli::i18n::line(
        format!("  [OK]   函数 {} 个，带契约 {contract} 个，真正能被抽样 {covered} 个", recs.len()),
        format!("  [OK]   {} functions, {contract} contracted, {covered} actually samplable", recs.len()),
    ));
    if covered == 0 && contract > 0 {
        bad = true;
        println!("{}", deed_cli::i18n::line(
            "  [FAIL] 有契约但一个都抽不到 —— 门禁会全部算 unproven，先查参数类型".to_string(),
            "  [FAIL] contracts exist but none is samplable —— all will count as unproven; check parameter types first".to_string(),
        ));
    }

    // 7b. 后门：`#[deed(skip)]` 没写理由。它不 FAIL（作者有权关抽样），
    //     但要让接手的人一眼看见有几处是自己人关掉的，而不是「抽样怎么没跑到这」。
    let naked: Vec<&str> = recs.iter().filter(|r| r.skip_naked).map(|r| r.name.as_str()).collect();
    if naked.is_empty() {
        println!("{}", deed_cli::i18n::line(
            "  [OK]   没有没写理由的 #[deed(skip)]".to_string(),
            "  [OK]   no #[deed(skip)] without a reason".to_string(),
        ));
    } else {
        println!("{}", deed_cli::i18n::line(
            format!("  [NOTE] {} 处 #[deed(skip)] 没写理由：{}", naked.len(), naked.join(", ")),
            format!("  [NOTE] {} #[deed(skip)] without a reason: {}", naked.len(), naked.join(", ")),
        ));
    }

    // 7. 最容易忘的一条：契约只在 debug 断言里求值
    println!("{}", deed_cli::i18n::line(
        "  [NOTE] 契约断言只在 debug_assertions 下求值；release 构建里它们被折叠掉".to_string(),
        "  [NOTE] contract assertions only evaluate under debug_assertions; release builds fold them away".to_string(),
    ));

    println!("{}", "-".repeat(72));
    println!("{}", if bad { "DOCTOR: FAIL" } else { "DOCTOR: OK" });
    bad
}

/// 按秒给预算时，先粗测再折算。系数是量出来的，不是猜的：
/// 写一份只抽 `probe` 次的测试，跑一遍（含编译，丢弃），再跑一遍（复用已编译产物），
/// 第二遍的耗时才算抽样成本，据此折算「预算秒数 ÷ 单样本成本 ÷ 契约函数数」。
fn calibrate(dir: &Path, name: &str, recs: &[FnRec], secs: u64, cap: usize) -> usize {
    let n = recs.iter().filter(|r| fuzz::covers(r)).count().max(1);
    let probe = cap.min(200).max(1);
    if probe >= cap {
        return cap;
    }
    write_fuzz(dir, name, recs, probe);
    let run_once = || {
        let t = Instant::now();
        let _ = Command::new("cargo")
            .args(["test", "--quiet", "--", "--nocapture"])
            .current_dir(dir)
            .output();
        t.elapsed().as_secs_f64()
    };
    let _ = run_once(); // 第一遍含编译，不能当抽样成本
    let t = run_once(); // 第二遍源码没变，cargo 不重编，剩下的就是抽样
    let per = t / (probe * n) as f64;
    let want = if per > 0.0 {
        (secs as f64 / (per * n as f64)) as usize
    } else {
        cap
    };
    let want = want.clamp(probe, cap);
    println!("{}", deed_cli::i18n::line(
        format!("deed: 时间预算 {secs}s，实测 {:.3}ms/次 × {n} 个契约函数 ⇒ 每函数 {want} 次抽样", per * 1000.0),
        format!("deed: time budget {secs}s, measured {:.3}ms per call × {n} contracted functions ⇒ {want} samples per function", per * 1000.0),
    ));
    want
}

fn run_tests(dir: &Path, recs: &mut [FnRec], release: bool, machine: bool) -> String {
    // `--json` 的 stdout 必须从第一个字节起就是 JSON。违约明细 / 反例留档是给人看的，
    // 所以机器模式一律走 stderr——照旧可见，但不再污染管道。
    macro_rules! say {
        ($($arg:tt)*) => {
            if machine { eprintln!($($arg)*) } else { println!($($arg)*) }
        };
    }
    let mut cmd = Command::new("cargo");
    // --nocapture 是为了拿到 `deed fuzz done:` 这行证据：它是「抽样真跑过」的唯一凭据。
    //
    // `--tests` 不是省时间，是修一个必然踩的坑：不带它时 `cargo test` 会连 bin 一起构建。
    // 而 deed 检查 deed-cli 时，被构建的 bin 正是**正在运行的这个 deed.exe**——
    // Windows 上文件被占用，cargo 替换不了，编译失败，于是 gate 报「门禁无法判定」。
    // 表现是「源码刚更新、二进制还是旧的」时第一次跑必假红，第二次才好。
    // 契约测试全在 tests/ 里，`--tests` 正好覆盖它们，也不去动 bin，坑就没了。
    cmd.args(["test", "--quiet", "--tests"]);
    // 把语言传给被测 crate 的契约宏：宏生成的违约消息在运行时读 DEED_LANG，
    // 不传的话 `--lang en` 只翻了报告、没翻「哪条子句违约」那一行。
    cmd.env("DEED_LANG", if deed_cli::i18n::is_en() { "en" } else { "zh" });
    if release {
        // release 下 `debug_assert!` 全被剥掉，契约一条都不会查。要让它们真的求值，
        // 宏那边认的是 DEED_FORCE_CHECK（编译期 option_env!），所以这里注入给 cargo 子进程。
        cmd.arg("--release");
        cmd.env("DEED_FORCE_CHECK", "1");
    }
    let out = cmd
        .args(["--", "--nocapture"])
        .current_dir(dir)
        .output();
    let (ok_run, output) = match out {
        Ok(o) => {
            let mut s = String::from_utf8_lossy(&o.stdout).to_string();
            s.push_str(&String::from_utf8_lossy(&o.stderr));
            (o.status.success(), s)
        }
        Err(e) => {
            eprintln!("{}", deed_cli::i18n::line(
                format!("deed: 无法执行 cargo（请确认 cargo 在 PATH 上，或用 DEED_CARGO_BIN 指向工具链目录）：{e}"),
                format!("deed: cannot execute cargo (make sure cargo is on PATH, or point DEED_CARGO_BIN at the toolchain dir): {e}"),
            ));
            std::process::exit(2);
        }
    };
    let ran = output
        .lines()
        .any(|l| l.contains("running ") && l.contains(" test"));
    if !ok_run && !ran {
        println!("{}", output.lines().take(25).collect::<Vec<_>>().join("\n"));
        eprintln!("{}", deed_cli::i18n::line(
            "deed: 测试没跑起来（编译失败？），门禁无法判定。".to_string(),
            "deed: the tests did not run (compile error?), so the gate cannot decide.".to_string(),
        ));
        std::process::exit(2);
    }

    // 关键：没有这行，就等于一条抽样都没跑。此时「没报违约」什么也不能证明，
    // 绝不能把函数判成 tested——那是门禁自己给自己盖章。
    // 只认「跑了，而且真的抽了东西」。光有 `deed fuzz done:` 这行不够：
    // 被抽的函数如果会写盘（典型是 `generate` 自己），探针能把这份测试覆盖成
    // 「0 个函数」，测试照样 exit 0 —— 那就成了门禁自己给自己盖章。
    let sampled_n = output
        .lines()
        .find(|l| l.contains("deed fuzz done"))
        .and_then(|l| {
            l.split("done:")
                .nth(1)
                .and_then(|s| s.trim().split_whitespace().next())
                .and_then(|n| n.parse::<usize>().ok())
        })
        .unwrap_or(0);
    let sampled = sampled_n > 0;
    if !sampled && recs.iter().any(|r| fuzz::covers(r)) {
        println!("{}", output.lines().take(25).collect::<Vec<_>>().join("\n"));
        eprintln!("{}", deed_cli::i18n::line(
            "deed: 契约模糊测试没跑或抽样数为 0（tests/deed_fuzz.rs 缺失/过期/被覆盖），门禁无法判定。先跑 `deed gate`（会自动生成）或 `deed fuzz`。".to_string(),
            "deed: the contract fuzz tests did not run, or sampled 0 times (tests/deed_fuzz.rs missing / stale / overwritten); the gate cannot decide. Run `deed gate` (it regenerates) or `deed fuzz` first.".to_string(),
        ));
        std::process::exit(2);
    }

    for r in recs.iter_mut() {
        if !r.has_contract() {
            r.status = Status::Assumed;
            r.reason = deed_cli::i18n::t("没有契约", "no contract").into();
            continue;
        }
        let post = format!("postcondition failed in {}", r.name);
        let pre = format!("precondition failed in {}", r.name);
        if output.contains(&post) {
            r.status = Status::Unproven;
            r.reason = deed_cli::i18n::t("违约：后置条件", "violated: postcondition").into();
        } else if output.contains(&pre) {
            r.status = Status::Unproven;
            r.reason = deed_cli::i18n::t("违约：前置条件", "violated: precondition").into();
        } else if fuzz::covers(r) {
            r.status = Status::Tested;
            r.reason = deed_cli::i18n::t("抽样未违约", "sampled, no violation").into();
        } else if let Some(why) = &r.skip {
            // 作者自己声明了「别抽我」：这既不是测过，也不该算违约，
            // 记成 someone-said-so 的 assumed，理由写清楚，别冒充证据。
            r.status = Status::Assumed;
            r.reason = if deed_cli::i18n::is_en() {
                format!("declared unsampleable: {why}")
            } else {
                format!("声明不抽样：{why}")
            };
        } else if fuzz::effectful(&r.body) {
            // 会改世界的函数不抽：随机参数下它是在动手，不是在作答。
            r.status = Status::Unproven;
            r.reason = deed_cli::i18n::t(
                "有副作用（写盘/起进程），不抽样",
                "side effects (writes disk / spawns process), not sampled",
            )
            .into();
        } else {
            // 参数类型不在抽样器射程内：没被测过，不许说「未违约」。
            r.status = Status::Unproven;
            r.reason =
                deed_cli::i18n::t("参数类型不支持抽样", "parameter type outside the sampler's range").into();
        }
    }
    // 把「哪条子句违约」和「哪组参数踩的」原样带出来。埋在 cargo test 的海量输出里
    // 等于没有——报告表只写得下「违约：后置条件」，用户还得自己跑一遍 cargo test
    // 才看得到是哪条契约、哪组输入。
    let detail: Vec<&str> = output
        .lines()
        .filter(|l| l.contains("ensures#") || l.contains("precondition failed in"))
        .take(8)
        .collect();
    let witnesses: Vec<&str> = output
        .lines()
        .filter(|l| l.contains("deed witness:"))
        .take(8)
        .collect();
    if !detail.is_empty() || !witnesses.is_empty() {
        if !detail.is_empty() {
            say!("{}", deed_cli::i18n::t("违约明细（子句原文）：", "violations (verbatim clauses):"));
            for l in detail {
                say!("  {}", l.trim());
            }
        }
        if !witnesses.is_empty() {
            say!(
                "{}",
                deed_cli::i18n::t(
                    "反例留档（照着这组参数就能复现）：",
                    "counterexamples (replay these exact arguments to reproduce):"
                )
            );
            for l in witnesses {
                say!("  {}", l.trim());
            }
        }
        say!();
    }
    output
}

// ---------------------------------------------------------------- git diff

/// 返回 [(相对路径, 起始行, 结束行)]（新文件行号）
fn git_changed(dir: &Path, base: &str) -> Option<Vec<(String, usize, usize)>> {
    let out = Command::new("git")
        .args(["-C", dir.to_str()?, "diff", "-U0", base])
        .output()
        .ok()?;
    if !out.status.success() {
        return None;
    }
    let text = String::from_utf8_lossy(&out.stdout).to_string();
    let mut file = String::new();
    let mut ranges = Vec::new();
    for line in text.lines() {
        if let Some(rest) = line.strip_prefix("+++ b/") {
            file = rest.trim().to_string();
        } else if line.starts_with("@@") {
            // @@ -a,b +c,d @@
            if let Some(plus) = line.split('+').nth(1) {
                let spec: String = plus.chars().take_while(|c| c.is_ascii_digit() || *c == ',').collect();
                let mut it = spec.split(',');
                let s: usize = it.next().unwrap_or("0").parse().unwrap_or(0);
                let n: usize = it.next().unwrap_or("1").parse().unwrap_or(1);
                if s > 0 && !file.is_empty() {
                    ranges.push((file.clone(), s, s + n.max(1) - 1));
                }
            }
        }
    }
    if ranges.is_empty() {
        // git 正常但没有改动：返回空集合，区别于「git 失败」
        return Some(Vec::new());
    }
    Some(ranges)
}

// ---------------------------------------------------------------- 模糊测试

/// 造 `tests/deed_fuzz.rs` 并返回抽样到的函数数。
fn write_fuzz(dir: &Path, crate_name: &str, recs: &[FnRec], samples: usize) -> usize {
    fuzz::generate(dir, crate_name, recs, &[], samples)
}








