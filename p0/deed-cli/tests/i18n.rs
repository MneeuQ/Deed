//! 报告语言的口径闸。
//!
//! 四条断言，分别防四种退化：
//!
//! 1. **中文输出必须与 golden 逐字相同。** 改 i18n 时最容易顺手把中文也"理顺"，
//!    中文用户的输出就悄悄变了——而这个工具的整个卖点是"判据不变"。
//! 2. **英文输出里不能有一个汉字。** 逐文件手工数漏一处，读者就会在英文报告中间
//!    撞见一行中文，第一印象直接崩。
//! 3. **`--json` 的 stdout 必须是纯 JSON**，且两种环境下逐字相同。
//!    改动前它前面还挂着"违约明细/反例留档"两段人类文本，`json.load()` 必崩。
//! 4. **`--json` 强制英文**：机器接口不能随机器语言变，否则下游 diff 永远对不上。
//!
//! 归一化只做两件事：耗时数字（`8 ms` → `<N> ms`）与路径分隔符（Windows 是 `\`）。
//! 除此之外一个字符都不许放过。

use std::process::Command;

struct Out {
    stdout: String,
    stderr: String,
    code: i32,
}

fn run(args: &[&str], lang: Option<&str>) -> Out {
    let mut c = Command::new(env!("CARGO_BIN_EXE_deed"));
    c.args(args).current_dir("..");
    if let Some(l) = lang {
        c.env("DEED_LANG", l);
    }
    let o = c.output().expect("deed 起不来");
    Out {
        stdout: String::from_utf8_lossy(&o.stdout).to_string(),
        stderr: String::from_utf8_lossy(&o.stderr).to_string(),
        code: o.status.code().unwrap_or(-1),
    }
}

/// 幂等：已经归一化过的文本再过一遍必须原样输出，否则 golden 会被二次改写。
/// 顺带把 CRLF 抹成 LF：`.gitattributes` 已把 golden 钉成 LF，但检出配置可能被覆盖，
/// 这里再挡一层——行尾差异绝不该判成"文案变了"。
fn norm(input: &str) -> String {
    const MARK: &str = "\u{0}NMS\u{0}";
    let s = input.replace("\r\n", "\n").replace('\\', "/").replace("<N> ms", MARK);
    let mut out = String::new();
    let mut rest = s.as_str();
    while let Some(pos) = rest.find(" ms") {
        let head = &rest[..pos];
        let cut = head.rfind(|c: char| !c.is_ascii_digit()).map(|i| i + 1).unwrap_or(0);
        out.push_str(&head[..cut]);
        out.push_str("<N>");
        rest = &rest[pos..];
        out.push_str(" ms");
        rest = &rest[3..];
    }
    out.push_str(rest);
    out.replace(MARK, "<N> ms")
}

fn cjk_count(s: &str) -> usize {
    s.chars().filter(|c| ('\u{4e00}'..='\u{9fa5}').contains(c)).count()
}

const GOLDEN_GATE_DEMO: &str = include_str!("golden/gate_demo.zh.txt");
const GOLDEN_GATE_TANK: &str = include_str!("golden/gate_tankdemo.zh.txt");

#[test]
fn norm_is_idempotent() {
    let once = norm("7 个函数 · 扫描 8 ms · 可达 7/7");
    assert!(once.contains("<N> ms"), "{once}");
    assert_eq!(norm(&once), once, "归一化不幂等，golden 会被二次改写");
}

#[test]
fn zh_output_is_byte_identical_to_golden() {
    let o = run(&["gate", "--crate", "demo"], None);
    assert_eq!(o.code, 1, "demo 必须判红");
    // 末尾换行不计：golden 存盘时会被编辑器/平台改写最后一个换行，那不是内容差异。
    assert_eq!(
        norm(&o.stdout).trim_end(),
        norm(GOLDEN_GATE_DEMO).trim_end(),
        "中文输出与 golden 不再逐字一致：要么 i18n 改坏了中文，要么是有意变更（那就得同步更新 golden 并说明原因）"
    );

    let o = run(&["gate", "--crate", "tankdemo"], None);
    assert_eq!(o.code, 0, "tankdemo 必须判绿");
    assert_eq!(
        norm(&o.stdout).trim_end(),
        norm(GOLDEN_GATE_TANK).trim_end(),
        "tankdemo 的中文输出变了"
    );
}

#[test]
fn en_output_has_no_chinese() {
    let o = run(&["gate", "--crate", "demo"], Some("en"));
    assert_eq!(o.code, 1, "语言不该改变判定");
    let n = cjk_count(&o.stdout) + cjk_count(&o.stderr);
    assert_eq!(
        n, 0,
        "英文输出里还有 {n} 个汉字，例如：\n{}",
        o.stdout
            .lines()
            .chain(o.stderr.lines())
            .filter(|l| cjk_count(l) > 0)
            .take(6)
            .collect::<Vec<_>>()
            .join("\n")
    );
    // 反向自检：中文那份必须含汉字，否则这条可能只是因为"两边都空"才过。
    let zh = run(&["gate", "--crate", "demo"], None);
    assert!(cjk_count(&zh.stdout) > 0, "中文输出竟然没有汉字，上一条断言失去意义");
}

#[test]
fn json_stdout_is_pure_json_and_language_neutral() {
    let zh = run(&["gate", "--crate", "demo", "--json"], None);
    let en = run(&["gate", "--crate", "demo", "--json"], Some("en"));

    // 纯 JSON：从第一个字符起就是对象，没有前置的人类段落。
    assert!(
        zh.stdout.trim_start().starts_with('{'),
        "--json 的 stdout 不是纯 JSON，前面挂着别的输出：{:?}",
        &zh.stdout[..zh.stdout.len().min(120)]
    );
    // 逐字相同：--json 强制英文，中文环境也不该产出不同结果。
    assert_eq!(norm(&zh.stdout), norm(&en.stdout), "--json 的输出随环境语言变了");
    // 能把每条记录读出来（不是半截 JSON）。
    let parsed: serde_like::Skeleton = serde_like::Skeleton::parse(&en.stdout);
    assert!(parsed.functions >= 7, "JSON 里函数数不对：{}", parsed.functions);
}

/// 不引第三方依赖的最小骨架检查：确认 `functions` 数组里至少有 N 个 `"name"`。
mod serde_like {
    pub struct Skeleton {
        pub functions: usize,
    }
    impl Skeleton {
        pub fn parse(s: &str) -> Self {
            let trimmed = s.trim();
            assert!(trimmed.starts_with('{') && trimmed.ends_with('}'), "JSON 首尾不对");
            Skeleton { functions: s.matches("\"name\":").count() }
        }
    }
}

#[test]
fn help_and_version_follow_language() {
    let zh = run(&["--help"], None);
    let en = run(&["--help"], Some("en"));
    assert!(cjk_count(&zh.stdout) > 0, "中文 --help 应该是中文");
    assert_eq!(cjk_count(&en.stdout), 0, "英文 --help 里还有汉字");

    let v_en = run(&["--version"], Some("en"));
    assert!(v_en.stdout.contains("contract gate"), "英文 --version 没切过来：{}", v_en.stdout);
    let v_zh = run(&["--version"], None);
    assert!(v_zh.stdout.contains("契约门禁"), "中文 --version 变了：{}", v_zh.stdout);
}

#[test]
fn bad_language_value_exits_2() {
    let o = run(&["gate", "--crate", "demo", "--lang", "fr"], None);
    assert_eq!(o.code, 2, "非法语言必须退出 2，不能静默回退：{}", o.stdout);
    assert!(o.stderr.contains("fr"), "错误信息里没说清是哪个值不认识：{}", o.stderr);
}

/// 机器接口的名字一个都不能变：`--json` 的键名是别人 CI 里写死的约定。
/// 用结构化的方式钉住，比"看输出像不像"可靠。
#[test]
fn json_keys_do_not_follow_language() {
    let en = run(&["gate", "--crate", "demo", "--json"], Some("en"));
    for k in ["\"crate\"", "\"gate\"", "\"counts\"", "\"reachable\"", "\"functions\"", "\"name\"", "\"file\"", "\"line\""] {
        assert!(en.stdout.contains(k), "--json 少了键 {k}：前 200 字符 {:?}", &en.stdout[..en.stdout.len().min(200)]);
    }
    // 键名不能被翻译成中文：出现 `"函数"` 这类键就是契约被破坏了。
    assert!(!en.stdout.contains("\"函数\""), "--json 的键名被翻译了");
}

/// doctor 与 export 是换语言的人最先跑的两条命令：
/// 报告里留一行中文还能容忍，自检和契约清单里留汉字就直接没法用了。
#[test]
fn doctor_and_export_have_no_chinese_in_english() {
    let cases: [(&str, Vec<&str>); 2] = [
        ("doctor", vec!["doctor", "--crate", "tankdemo"]),
        ("export", vec!["export", "--crate", "demo", "--format", "md"]),
    ];
    for (name, args) in cases {
        let en = run(&args, Some("en"));
        let n = cjk_count(&en.stdout) + cjk_count(&en.stderr);
        assert_eq!(
            n, 0,
            "`{name} --lang en` 还带着 {n} 个汉字：\n{}",
            en.stdout
                .lines()
                .chain(en.stderr.lines())
                .filter(|l| cjk_count(l) > 0)
                .take(8)
                .collect::<Vec<_>>()
                .join("\n")
        );
        // 反向自检：中文那份必须有汉字，否则上一条只是因为两边都空才过。
        let zh = run(&args, Some("zh"));
        assert!(
            cjk_count(&zh.stdout) > 0,
            "`{name}` 中文版一个汉字都没有，上一条断言是空的"
        );
    }
}
