//! 模糊测试生成：给契约定个输入源（也供 mutate 复用）
//!
//! 采样策略（P2 之前改的）：不能对全域均匀抽。
//!   * i32：2/3 概率落在 [-4, 4]——枚举/开关型参数（0/1、计数）才抽得到
//!   * f32/f64：1/4 落小整数域，1/4 落常见常量表（0/±1/2.2/46/0.5/0.92/3.4），其余全域
//!     常量表是为了让 `<= 46.0` vs `< 46.0` 这类边界变异体有东西可咬

use deed_macros::{contract, deed};

use crate::scan::FnRec;
use std::fs;
use std::path::Path;

/// 这个函数能不能被自动抽样？（参数全在射程内，且不超过 6 个）
/// 门禁靠它区分「抽样过没违约」和「压根没抽样」——后者不许算 tested。
#[contract(
    // 参数个数只取一次，别在每条子句里重算：P3 之前这三条里 `r.params.len()` 出现四次，
    // 想加一条边界就得再抄一遍，抄到第三条就没人愿意加了。
    ensures = "let n = r.params.len()",
    ensures = "!result || n > 0",
    ensures = "!result || n <= 6",
    // 反向钉住边界：6 个参数、其余条件都满足时必须接受。
    // 没有这条，`<= 6` 被改成 `< 6` 也照样满足前两条 —— 边界值成了没人管的荒地。
    ensures = "result || n != 6 || !r.has_contract() || r.skip.is_some() || effectful(&r.body) || !r.params.iter().all(|(_, t)| sampleable(t))"
)]
pub fn covers(r: &FnRec) -> bool {
    r.has_contract() && sampleable_rec(r)
}

/// 「这个入口能不能真被抽到」——**不看有没有契约**。
///
/// 从 `covers` 里拆出来，是因为要回答的是两个不同问题：
///   - `covers`：该不该为它生成抽样（要有契约才有意义）；
///   - 可达覆盖率：整个仓库里有多少函数够得着（没写契约的也算，那是「还没写」不是「验不了」）。
/// 合成一个函数的话，信任表里的「可达」会被契约数量污染，看着像抽样器变窄了。
#[contract(
    ensures = "!result || r.params.len() <= 6",
    ensures = "!result || r.unreach.is_none()"
)]
pub fn sampleable_rec(r: &FnRec) -> bool {
    reach_reason(r).is_none()
}

/// 「抽不到」的**唯一**一句解释（None = 抽得到）。
///
/// 信任表抬头、JSON 的 `reachable`、`unreach` 文案全从这里出。
/// 以前 `covers`（要不要生成）和 `scan --json`（可不可达）各算一套，
/// 出现过「表上说可达 67/73、门禁实际只抽到 38」这种自相矛盾——
/// 两个数一旦各写一套，迟早会有人照着表上的数去排期。
/// 两条文案挑一条。返回 `String` 而不是 `&str`，因为多数分支带插值。
fn l(zh: &str, en: &str) -> String {
    crate::i18n::line(zh.to_string(), en.to_string())
}

pub fn reach_reason(r: &FnRec) -> Option<String> {
    if let Some(w) = &r.unreach {
        return Some(w.clone());
    }
    if r.skip.is_some() {
        return Some(l(
            "#[deed(skip)]：作者声明不抽样",
            "#[deed(skip)]: author declared it unsampleable",
        ));
    }
    if r.params.is_empty() {
        return Some(l(
            "没有参数：抽样器至少要一个能摇的参数",
            "no parameters: the sampler needs at least one it can vary",
        ));
    }
    if r.params.len() > 6 {
        return Some(l(
            &format!("参数 {} 个，超过抽样器上限 6 个", r.params.len()),
            &format!("{} parameters, above the sampler's limit of 6", r.params.len()),
        ));
    }
    let bad: Vec<&str> = r
        .params
        .iter()
        .filter(|(_, t)| !sampleable(t))
        .map(|(n, _)| n.as_str())
        .collect();
    if !bad.is_empty() {
        return Some(l(
            &format!("参数在射程外：{}", bad.join(", ")),
            &format!("parameters outside the sampler's range: {}", bad.join(", ")),
        ));
    }
    if effectful(&r.body) {
        return Some(l(
            "函数体带副作用（写盘 / 删目录 / 起进程），不替作者动手",
            "body has side effects (writes disk / removes dirs / spawns processes); the tool will not do that on the author's behalf",
        ));
    }
    None
}

/// 这个函数的函数体里有没有「改世界」的动作（写盘、删目录、起子进程）？
///
/// 抽样器给的是**随机参数**。一旦被抽的函数会照着参数写盘，探针就不是在观察它，
/// 而是在让它动手——最坏的情况是它把自己所在的那份生成测试覆盖掉：测试写完自己
/// 就空了，之后所有变异体都「存活」，门禁照样 PASS。
/// 这不是理论风险，`generate` 被抽样时**真的发生了**：它在 `lib.rs/`、`src/tests/`
/// 这些地方造出垃圾目录，还把 `tests/deed_fuzz.rs` 写成「0 个函数 · 3 次抽样」。
/// 所以：有副作用的函数一律不抽，宁可老实说「没测」。
#[contract(
    ensures = "!result || !body.trim().is_empty()",
    ensures = "!result || body.len() >= 6"
)]
pub fn effectful(body: &str) -> bool {
    // 先剥掉字符串字面量：只有「真的在调用」才算副作用。
    // 这条不是洁癖——判别器自己的函数体里就摆着 "fs::write" 这些字面量，
    // 不剥的话它会把自己判成有副作用，然后 `covers` 依赖它、跟着衰减成 unproven，
    // 一个检测器把整条链拖下水。
    let code = without_string_literals(body);
    const MARKS: &[&str] = &[
        "fs::write",
        "fs::copy",
        "fs::remove",
        "fs::create_dir",
        "fs::rename",
        "File::create",
        "OpenOptions",
        "Command::new",
        "std::process",
        "set_hook",
    ];
    MARKS.iter().any(|m| code.contains(m))
}

/// 把字符串字面量替换成空串，只留下像代码的那部分。
fn without_string_literals(body: &str) -> String {
    let mut out = String::with_capacity(body.len());
    let mut it = body.chars().peekable();
    while let Some(c) = it.next() {
        if c == '"' {
            // 扫到闭合引号为止；`\"` 是转义，不算闭合。
            let mut esc = false;
            for d in it.by_ref() {
                if esc {
                    esc = false;
                } else if d == '\\' {
                    esc = true;
                } else if d == '"' {
                    break;
                }
            }
        } else {
            out.push(c);
        }
    }
    out
}

/// 去掉类型串里的所有空白：`&mut [FnRec]` 和 `&mut[FnRec]` 是同一个东西。
#[contract(
    ensures = "result.len() <= t.len()",
    ensures = "!result.chars().any(|c| c.is_whitespace())"
)]
pub fn norm_ty(t: &str) -> String {
    t.chars().filter(|c| !c.is_whitespace()).collect::<String>()
}

/// 抽样域清单。加一个域，就多一批函数从「沉默」变成「有话说」。
#[contract(
    // `norm_ty(ty)` 只算一次：它被后面每条子句用到，以前写四遍。
    ensures = "let t = norm_ty(ty)",
    ensures = "!result || !t.trim().is_empty()",
    ensures = "!result || t.chars().count() >= 2",
    // 抽样器只会造两种引用：`&...Path`，或者下面这张白名单里的。
    // 没有这两条，把 `&&` 改成 `||` 就能让 `Path`（不带 &）或任意 `&Foo` 混进来，
    // 而契约一声不吭 —— 射程表悄悄变大，门禁以为它在抽，其实抽不到。
    ensures = "!result || !t.ends_with(\"Path\") || t.starts_with('&')",
    ensures = "!result || !t.starts_with('&') || t.ends_with(\"Path\") || matches!(t.as_str(), \"&str\" | \"&[i32]\" | \"&[u8]\" | \"&[String]\" | \"&[FnRec]\" | \"&FnRec\" | \"&mut[FnRec]\" | \"&HashMap<String,Vec<String>>\" | \"&HashSet<String>\")"
)]
pub fn sampleable(ty: &str) -> bool {
    let t = norm_ty(ty);
    (t.starts_with('&') && t.ends_with("Path"))
        || matches!(
            t.as_str(),
            "i32"
                | "f32"
                | "f64"
                | "usize"
                | "u8"
                // 2026-12-26 深夜：整数族与 bool / String / &[u8] 补齐。
                // 起因是量自己的可达率：35 个够不着的函数里，「参数在射程外」是最大的一桶，
                // 而真实代码里的 id / 长度 / 计数几乎不用 `i32`，用的是 `u32` / `u64` / `usize`。
                // 域表窄不是保守，是让门禁在自己写的库里也瞎了一半。
                | "u16"
                | "u32"
                | "u64"
                | "i8"
                | "i16"
                | "i64"
                | "isize"
                | "bool"
                | "String"
                | "&[u8]"
                | "&str"
                | "Option<i32>"
                | "(i32,i32)"
                | "Vec<i32>"
                | "&[i32]"
                | "&[String]"
                | "Vec<String>"
                | "&[FnRec]"
                | "&FnRec"
                | "&mut[FnRec]"
                | "&HashMap<String,Vec<String>>"
                | "&HashSet<String>"
        )
}

/// 按值传参会 move、而 witness 行还要再把值打印一次的类型。
///
/// 只列「我们会生成的、非 Copy 的」那几种；引用类型天然 Copy，放进来的话
/// 只是多一次无意义的 `.clone()`（对 `&mut` 甚至借不过去）。
fn needs_clone(ty: &str) -> bool {
    matches!(norm_ty(ty).as_str(), "String" | "Vec<i32>" | "Vec<String>")
}

/// 生成一个参数的赋值语句（可能不止一行：`&[i32]` 得先造个 Vec 再借用）。
fn decls_for(v: &str, ty: &str, sh: usize, sh2: usize) -> String {
    let t = norm_ty(ty);
    if t.starts_with('&') && t.ends_with("Path") {
        return format!(
            "        let {v}: &std::path::Path = std::path::Path::new(\
PATH_CORPUS[((s >> {sh2}) % PATH_CORPUS.len() as u64) as usize]);\n"
        );
    }
    match t.as_str() {
        // &str / &[String] 走语料表：随机字节能造出的有意义输入太少了。这张表是按
        // deed 自己那几个文本算子踩过的边界攒的——空串、纯符号、指数、下划线、
        // 多个小数点、mask= 前缀、带反斜杠的路径。
        "&str" => format!(
            "        let {v}: &str = STR_CORPUS[((s >> {sh2}) % STR_CORPUS.len() as u64) as usize];\n"
        ),
        "usize" => format!(
            "        let {v}: usize = ((s >> {sh2}) % 9) as usize;\n"
        ),
        "u8" => format!(
            "        let {v}: u8 = ((s >> {sh2}) % 7) as u8;\n"
        ),
        "Option<i32>" => format!(
            "        let {v}: Option<i32> = match (s >> {sh}) % 5 {{ \
0 => None, _ => Some(((s >> {sh2}) % 9) as i32 - 4) }};\n"
        ),
        "(i32,i32)" => format!(
            "        let {v}: (i32, i32) = ( \
(((s >> {sh}) % 9) as i32) - 4, (((s >> {sh2}) % 201) as i32) - 100);\n"
        ),
        "Vec<i32>" => format!(
            "        let {v}: Vec<i32> = (0..(((s >> {sh2}) % 6) as usize))\
.map(|k| ((s >> ({sh} + k)) % 9) as i32 - 4).collect();\n"
        ),
        "&[i32]" => format!(
            "        let {v}__own: Vec<i32> = (0..(((s >> {sh2}) % 6) as usize))\
.map(|k| ((s >> ({sh} + k)) % 9) as i32 - 4).collect();\n\
        let {v}: &[i32] = &{v}__own;\n"
        ),
        "Vec<String>" => format!(
            "        let {v}: Vec<String> = (0..(((s >> {sh2}) % 5) as usize))\
.map(|k| STR_CORPUS[((s >> ({sh} + k)) % STR_CORPUS.len() as u64) as usize].to_string())\
.collect();\n"
        ),
        "&[String]" => format!(
            "        let {v}__own: Vec<String> = (0..(((s >> {sh2}) % 5) as usize))\
.map(|k| STR_CORPUS[((s >> ({sh} + k)) % STR_CORPUS.len() as u64) as usize].to_string())\
.collect();\n\
        let {v}: &[String] = &{v}__own;\n"
        ),
        // 记录级输入：graph.rs 那一层全在 `&[FnRec]` 上做文章。先把结构造出来，
        // 再按种子挑名字、状态、被调者——这样 counts/reverse/ancestors 才有东西可算。
        "&[FnRec]" => format!(
            "        let {v}__own: Vec<FnRec> = mk_recs(s ^ (s >> {sh2}));\n\
        let {v}: &[FnRec] = &{v}__own;\n"
        ),
        "&FnRec" => format!(
            "        let {v}__own: FnRec = mk_recs(s ^ (s >> {sh2})).swap_remove(0);\n\
        let {v}: &FnRec = &{v}__own;\n"
        ),
        "&mut[FnRec]" => format!(
            "        let mut {v}__own: Vec<FnRec> = mk_recs(s ^ (s >> {sh2}));\n\
        let {v}: &mut [FnRec] = &mut {v}__own;\n"
        ),
        "&HashSet<String>" => format!(
            "        let {v}__own: HashSet<String> = (0..(((s >> {sh2}) % 4) as usize))\
.map(|k| STR_CORPUS[((s >> ({sh} + k)) % STR_CORPUS.len() as u64) as usize].to_string())\
.collect();\n\
        let {v}: &HashSet<String> = &{v}__own;\n"
        ),
        "&HashMap<String,Vec<String>>" => format!(
            "        let mut {v}__own: HashMap<String, Vec<String>> = HashMap::new();\n\
        for k in 0..(((s >> {sh2}) % 3) as usize) {{\n\
            let key = STR_CORPUS[((s >> ({sh} + k)) % STR_CORPUS.len() as u64) as usize].to_string();\n\
            let val = STR_CORPUS[((s >> ({sh} + k + 5)) % STR_CORPUS.len() as u64) as usize].to_string();\n\
            {v}__own.entry(key).or_default().push(val);\n\
        }}\n\
        let {v}: &HashMap<String, Vec<String>> = &{v}__own;\n"
        ),
        // 整数族：真实代码里的 id / 长度 / 计数几乎不用 `i32`。有符号给「小负数 + 偶尔大值」，
        // 无符号只给非负——`x as u64 - 4` 在 0..3 上会 panic，那会把「抽样」变成「制造崩溃」。
        // `i8` 单独一档，两个坑都是它专有的：
        //   ① 字面量 `- 1000` 放不进 i8，rustc 直接 deny overflowing_literals；
        //   ② 先 `as i8` 再减也会溢出——`(200 as i8)` 是 -56，`-56 - 100` 在 debug 下 panic，
        //      于是抽样器自己在制造崩溃，且报错位置在 tests/deed_fuzz.rs 里，看着像用户代码的错。
        // 解法：用 i16 中转，算完再收窄。
        "i8" => format!(
            "        let {v}: i8 = match (s >> {sh}) % 3 {{ \
0 | 1 => ((s >> {sh2}) % 9) as i8 - 4, \
_ => (((s >> {sh}) % 201) as i16 - 100) as i8 }};\n"
        ),
        "i16" | "i64" | "isize" => {
            let t = ty.trim();
            format!(
                "        let {v}: {t} = match (s >> {sh}) % 3 {{ \
0 | 1 => ((s >> {sh2}) % 9) as {t} - 4, \
_ => ((s >> {sh}) % 2001) as {t} - 1000 }};\n"
            )
        }
        "u16" | "u32" | "u64" => {
            let t = ty.trim();
            format!(
                "        let {v}: {t} = match (s >> {sh}) % 3 {{ \
0 | 1 => ((s >> {sh2}) % 9) as {t}, \
_ => ((s >> {sh}) % 2001) as {t} }};\n"
            )
        }
        "bool" => format!("        let {v}: bool = ((s >> {sh}) % 4) != 0;\n"),
        "String" => format!(
            "        let {v}: String = STR_CORPUS[((s >> {sh2}) % STR_CORPUS.len() as u64) as usize].to_string();\n"
        ),
        "&[u8]" => format!(
            "        let {v}__own: Vec<u8> = (0..(((s >> {sh2}) % 6) as usize))\
.map(|k| ((s >> ({sh} + k)) % 256) as u8).collect();\n\
        let {v}: &[u8] = &{v}__own;\n"
        ),
        "f32" | "f64" => {
            let t = ty.trim();
            format!(
                "        let {v}: {t} = match (s >> {sh}) % 4 {{ \
0 => ((s >> {sh2}) % 9) as {t} - 4.0, \
1 => [0.0{t}, 1.0, -1.0, 2.2, 46.0, -46.0, 0.5, 0.92, 3.4][(((s >> {sh2}) % 9) as usize)], \
_ => (((s >> {sh}) % 2001) as {t}) / 8.0 - 125.0 }};\n"
            )
        }
        _ => format!(
            "        let {v}: i32 = match (s >> {sh}) % 3 {{ \
0 | 1 => ((s >> {sh2}) % 9) as i32 - 4, \
_ => ((s >> {sh}) % 2001) as i32 - 1000 }};\n"
        ),
    }
}

/// 生成 `tests/deed_fuzz.rs`，返回**真正被抽样**的函数个数。
/// 契约咬住上限：不可能比参数合法的函数还多。
///
/// 这个函数会写盘，所以绝不能进抽样池：探针拿随机 `dir` 一调，就等于让它把正在跑的
/// 那份测试覆盖成「0 个函数」，测试自己把自己写死，之后万物皆「存活」。
#[deed(skip = "会写盘：抽样等于让它覆盖正在运行的测试")]
#[contract(
    ensures = "result <= recs.len()",
    ensures = "result <= recs.iter().filter(|r| covers(r)).count()"
)]
pub fn generate(dir: &Path, crate_name: &str, recs: &[FnRec], skip: &[String], samples: usize) -> usize {
    let mut body = String::new();
    let mut calls = String::new();
    let mut count = 0;
    // 有函数用到记录型参数（`FnRec` 那一族）才需要引入 Deed 自己的 scan 模块和 mk_recs。
    let mut needs_recs = false;
    // crate 名可以是 `deed-cli`，但 Rust 里的标识符只能是 `deed_cli`。
    // 它得在循环外：生成文件头的 use 也要用它。
    let crate_ident = crate_name.replace('-', "_");
    for r in recs {
        if !covers(r) {
            continue;
        }
        if skip.iter().any(|s| *s == r.name) {
            continue;
        }
        let call_path = if r.module.is_empty() {
            format!("{crate_ident}::{}", r.name)
        } else {
            format!("{crate_ident}::{}::{}", r.module, r.name)
        };
        // 实例方法：调用点不是 `crate::m(x)` 而是 `recv.m(x)`，得先造一台接收者。
        // 用固定名 `recv__`（每个 probe 是独立函数，不会撞），且用 `let mut`——
        // `&mut self` 的方法要有可变绑定才调得动，而多一个 `mut` 对 `&self` 无害。
        // 构造入口自己带参数时（`Foo::new(id: u32)`），参数也得摇：先用 decls_for 造值，
        // 再把值喂进去。摇不出来的构造参数根本不会走到这儿——scan 那一步就把它筛掉了。
        let recv = match (&r.owner, &r.ctor) {
            (Some(o), Some(c)) => {
                let mut decl = String::new();
                let mut names = Vec::new();
                for (k, (n, t)) in r.ctor_args.iter().enumerate() {
                    // 位移必须留在 u64 内：`s >> 91` 会直接编译失败（deny(arithmetic_overflow)），
                    // 报错位置在生成物里，看着像用户代码的错。主参数用到 3+k*7（k<=6 → 45），
                    // 这里从 40 起、每档 +3，sh2 = sh+11 最大 57，全在 63 以内。
                    let v = format!("c__{n}");
                    let sh = 40 + k * 3;
                    decl.push_str(&decls_for(&v, t, sh, sh + 11));
                    names.push(v);
                }
                format!(
                    "{decl}        let mut recv__ = {crate_ident}::{o}::{c}({});\n",
                    names.join(", ")
                )
            }
            _ => String::new(),
        };
        let call_path = match (&r.owner, &r.ctor) {
            (Some(_), Some(_)) => format!("recv__.{}", r.name),
            _ => call_path,
        };
        let vars: Vec<&str> = r.params.iter().map(|(n, _)| n.as_str()).collect();
        // `args` 只用于**打印**（witness 行），所以永远写变量名；
        // `call_args` 才是真正传进去的表达式：对非 Copy 的按值类型要先 clone。
        // 不 clone 会怎样：`f(a, b)` 把 a/b move 进闭包，紧接着的 witness 打印再借用一次 →
        // E0382（borrow of moved value）。这是扩 `String` 域时真撞上的，不是假想。
        let args = vars.join(", ");
        let call_args = vars
            .iter()
            .zip(r.params.iter())
            .map(|(v, (_, t))| {
                if needs_clone(t) {
                    format!("{v}.clone()")
                } else {
                    (*v).to_string()
                }
            })
            .collect::<Vec<_>>()
            .join(", ");
        // 一律用 `{:?}`：`&[String]`/`&Path`/`Vec<i32>` 都没有 Display，
        // 一条 `{}` 就能把整个生成的测试卡在编译期（射程扩张时踩过）。
        let fmt_witness = vars
            .iter()
            .map(|v| format!("{v}={{:?}}"))
            .collect::<Vec<_>>()
            .join(", ");
        let mut decls = recv;
        for (k, v) in vars.iter().enumerate() {
            if r.params[k].1.contains("FnRec") {
                needs_recs = true;
            }
            let sh = 3 + k * 7;
            let sh2 = sh + 11;
            decls.push_str(&decls_for(v, &r.params[k].1, sh, sh2));
        }
        // 每个函数单独出一个 probe fn：全塞进一个 #[test] 里，rustc 的 MIR 优化器
        // 会在上千个内嵌闭包上栈溢出（实测 STATUS_STACK_OVERFLOW）。
        let probe = format!("probe_{count}");
        body.push_str(&format!(
            r#"
// ---- {name} ----
// 分块跑：每个样本都套 catch_unwind 的话，光展开/清理栈帧就吃掉九成时间（实测
// 3.3µs/次）。改成 256 个一组，组内直接调用，只有整组崩了才回到组起点逐样本复现，
// 定位真正踩雷的那个——语义不变，开销降两个数量级。
fn {probe}(buf: &Arc<Mutex<String>>) -> usize {{
    let mut violations = 0usize;
    let mut s: u64 = 0x9E37_79B9_7F4A_7C15;
    let mut done = 0usize;
    let mut chunk_start = s;
    while done < {samples} {{
        let chunk = 256usize.min({samples} - done);
        let r = std::panic::catch_unwind(move || {{
            let mut s = s;
            for _ in 0..chunk {{
                s = s.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
{decls}                {call_path}({call_args});
            }}
            s
        }});
        match r {{
            Ok(ns) => {{ s = ns; done += chunk; chunk_start = s; }}
            Err(_) => {{
                s = chunk_start;
                let mut real = false;
                for _ in 0..chunk {{
                    s = s.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
{decls}                    if std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {call_path}({call_args}))).is_err() {{
                        let msg = buf.lock().unwrap().clone();
                        if msg.contains("precondition failed") {{
                            continue;
                        }}
                        println!("deed witness: {witness_name}({fmt_witness}) :: {{}}", {args}, msg.replace('\n', " | "));
                        real = true;
                        break;
                    }}
                }}
                if real {{ violations += 1; break; }}
                done += chunk;
                chunk_start = s;
            }}
        }}
    }}
    violations
}}
"#,
            // witness 里带上类型名：`Shift::add`。只写 `add` 的话，同一个 crate 里
            // 几个 `add` 一起违约时，报出来的几行长得一模一样，等于没点名。
            witness_name = match &r.owner {
                Some(o) if r.ctor.is_some() => format!("{o}::{}", r.name),
                _ => r.name.clone(),
            },
            name = r.name,
            decls = decls,
            call_path = call_path,
            args = args,
            call_args = call_args,
            fmt_witness = fmt_witness,
        ));
        calls.push_str(&format!("    violations += {probe}(&buf);\n"));
        count += 1;
    }

    // crate 名必须从这里注入（`deed-cli` 要变成 `deed_cli`，别的 crate 也各有各的名字），
    // 所以 `FnRec`/`Status` 的 use 不能写死在 header 字面量里。
    // 而且只有真用上记录型参数时才引入——`deed-cli::scan` 是 Deed 自己的模块，
    // tankdemo/bench10k 里没有它，无条件 import 会让它们的测试编译失败。
    // `#![allow]` 是内层属性，必须占住文件头，因此拼在 header 之前单独成段。
    let top = if needs_recs {
        format!(
            "// Generated by `deed fuzz`. Do not edit by hand. / 由 `deed fuzz` 自动生成，请勿手改。\n\
#![allow(unused_imports, dead_code, unused_mut, clippy::all)]\n\n\
use {crate_ident}::scan::{{FnRec, Status}};\n\n"
        )
    } else {
        "// Generated by `deed fuzz`. Do not edit by hand. / 由 `deed fuzz` 自动生成，请勿手改。\n\
#![allow(unused_imports, dead_code, unused_mut, clippy::all)]\n\n"
            .to_string()
    };
    let header = r#"use std::collections::{HashMap, HashSet};
use std::panic;
use std::sync::{Arc, Mutex};

fn capture_panics() -> Arc<Mutex<String>> {
    let buf = Arc::new(Mutex::new(String::new()));
    let b2 = buf.clone();
    panic::set_hook(Box::new(move |info| {
        *b2.lock().unwrap() = info.to_string();
    }));
    buf
}
"#;
    let header_recs = r#"
/// 造几条像样的 `FnRec`：名字取自小集合，被调者互相指（含自指/成环），
/// 状态按 rank 轮转。`&[FnRec]` 那一族的函数全靠这个入口才有输入。
#[allow(dead_code)]
fn mk_recs(seed: u64) -> Vec<FnRec> {
    const NAMES: &[&str] = &["f0", "f1", "f2", "g", "main"];
    // 条数上限 8：曾经是 5，于是「第 6 个参数」这条边界在样本里根本不存在，
    // covers 的 `<= 6` 被改成 `< 6` 也没人管——语料上限比契约边界还低。
    let n = (seed % 8) as usize + 1;
    let mut out = Vec::new();
    for i in 0..n {
        let st = match (seed >> (i + 2)) % 4 {
            0 => Status::Proved,
            1 => Status::Tested,
            2 => Status::Assumed,
            _ => Status::Unproven,
        };
        let callees: Vec<String> = (0..(((seed >> (i + 7)) % 3) as usize))
            .map(|k| NAMES[((seed as usize >> (i + 3 + k)) + k) % NAMES.len()].to_string())
            .collect();
        out.push(FnRec {
            file: std::path::PathBuf::from("src/lib.rs"),
            module: if i % 3 == 0 { String::new() } else { "m".to_string() },
            start: i + 1,
            end: i + 9,
            name: NAMES[i % NAMES.len()].to_string(),
            is_pub: i % 2 == 0,
            // 参数个数按 0..=7 轮转，且类型全取射程内的值。
            // `params: Vec::new()` 曾让 covers 的「第 6 个参数」边界永远抽不到，
            // 于是 `<= 6` 被改成 `< 6` 也能活 —— 语料够不着，契约再对也白搭。
            params: (0..(i % 8)).map(|k| (format!("p{k}"), TYPES[k % TYPES.len()].to_string())).collect(),
            // 一部分记录要带契约：`covers` 的第一关就是 `has_contract()`，
            // 如果样本里全是无契约记录，参数个数这条边界永远走不到。
            requires: if i % 3 == 0 { vec!["true".to_string()] } else { Vec::new() },
            ensures: Vec::new(),
            body: String::new(),
            callees,
            status: st,
            effective: st,
            reason: String::new(),
            skip: None,
            skip_naked: false,
            equivalent: Vec::new(),
            unreach: None,
            // mk_recs 造的是自由函数记录：没有 impl 归属，也就谈不上实例方法。
            owner: None,
            has_self: false,
            ctor: None,
            ctor_args: Vec::new(),
        });
    }
    // 按种子把结果轮转一圈：单条记录的抽样（`&FnRec`）只会 `swap_remove(0)`，
    // 不轮转的话永远拿同一条（0 个参数），`covers` 的「第 6 个参数」边界就永远抽不到。
    if !out.is_empty() {
        let k = (seed % out.len() as u64) as usize;
        out.rotate_left(k);
    }
    out
}
"#;

    let header_corpora = r#"
/// &str 参数的语料。随 gate 一起生成，不是随机字节——文本算子的边界靠字节能撞上的概率太低。
/// mk_recs 用的类型表：全部在抽样射程内，保证 covers/mk_recs 的边界能被抽到。
const TYPES: &[&str] = &[
    "i32",
    "f64",
    "usize",
    "u8",
    "&str",
    "&[i32]",
    "&FnRec",
    "&Path",
    // 新扩的域也要进语料表：`sampleable` 加了类型而 `TYPES` 没加，等于「域表写在注释里」——
    // 生成的记录永远只用老的八种，新分支一行都跑不到。
    "u64",
    "i64",
    "bool",
    "String",
    "&[u8]",
];

const STR_CORPUS: &[&str] = &[
    "",
    " ",
    "0",
    "1",
    "42",
    "007",
    "3.14",
    "-0.55",
    "x",
    "x1",
    "_1",
    "a_1",
    "1e-3",
    "1E3",
    "1e",
    "0.5.6",
    "5.",
    ".5",
    "1_000",
    "--1",
    "-1",
    "a-b",
    "mask=5",
    "mask=",
    "mask=abc",
    "mask=5 mask=7",
    "let x = 1.5 * -0.55;",
    "if a <= b { c = d; }",
    "src/lib.rs",
    "a::b::c",
    "  y = x.saturating_add(1);",
    "deed witness: f(1) :: postcondition failed in f mask=3",
    // 下面这些是**类型串**，专门喂给 sampleable：射程表的判定只能在射程表自己的语料上被证伪。
    // 少了它们，`&&` 翻成 `||` 也照样活：语料里没有一个「长得像 Path 但没带 &」的值。
    "Path",
    "&Path",
    "&mut Path",
    "&Foo",
    "&[FnRec]",
    "HashMap<String,Vec<String>>",
    "&HashMap<String,Vec<String>>",
    "i32",
    "&str",
];

/// &Path 参数的语料。挑的是路径匹配最容易翻车的地方：相对/绝对、反斜杠、
/// 大小写、末尾斜杠、同名不同层、`..`、空串（`Path::new("")` 是真值，不是 None）。
const PATH_CORPUS: &[&str] = &[
    "",
    ".",
    "..",
    "src/lib.rs",
    "src/main.rs",
    "src\\lib.rs",
    "p0/tankdemo/src/lib.rs",
    "tankdemo/src/lib.rs",
    "src/lib.rs/",
    "/abs/src/lib.rs",
    "C:\\x\\src\\lib.rs",
    "src/balance.rs",
    "lib.rs",
    "src",
    "src/../src/lib.rs",
    "src/Lib.rs",
];

#[test]
fn deed_fuzz() {
    let buf = capture_panics();
    let mut violations = 0usize;
"#;
    let footer = format!(
        r#"
    let _ = panic::take_hook();
    // 这行是「抽样真的跑过」的证据：门禁只认它，缺了就不许判 tested。
    println!("deed fuzz done: {count} functions · {samples} samples per function");
    assert_eq!(
        violations, 0,
        "deed: {{}} 个函数违反了契约 / {{}} functions violated their contracts",
        violations,
        violations
    );
}}
"#
    );
    let recs_part = if needs_recs { header_recs } else { "" };
    let content = format!("{top}{header}{recs_part}{header_corpora}{calls}{footer}{body}");
    let tests_dir = dir.join("tests");
    let _ = fs::create_dir_all(&tests_dir);
    let dest = tests_dir.join("deed_fuzz.rs");
    // 写盘失败绝不能吞：留着上一版（可能只有探针壳、0 个函数）的测试文件，
    // 会让门禁/变异把「什么都没跑」当成「跑了且没违约」。这是最坏的一类静默通过。
    // （单出口写法：契约宏不允许 `return`。）
    // 内容没变就不落盘。理由不是省 I/O：cargo 靠 mtime 判断要不要重编，
    // 每次都重写同一个文件 = 每次门禁都白重编一遍测试（本机约 4~6 秒，
    // 而抽样本身可能只要几十毫秒）。门禁连跑两次时，第二次几乎只剩抽样。
    let unchanged = fs::read_to_string(&dest)
        .map(|old| old == content)
        .unwrap_or(false);
    let ok = if unchanged {
        true
    } else {
        match fs::write(&dest, &content) {
            Ok(()) => true,
            Err(e) => {
                eprintln!("{}", l(
                    &format!("deed: 写 {} 失败（{e}），拒绝在旧文件上继续判定", dest.display()),
                    &format!("deed: failed to write {} ({e}); refusing to judge from a stale file", dest.display()),
                ));
                false
            }
        }
    };
    if ok {
        count
    } else {
        0
    }
}






