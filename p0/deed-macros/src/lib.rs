//! deed-macros —— P0 的契约属性宏
//!
//! ```ignore
//! #[contract(requires = "lo <= hi", ensures = "result >= lo")]
//! pub fn clamp(x: i32, lo: i32, hi: i32) -> i32 { ... }
//! ```
//!
//! 展开后：
//! ```ignore
//! pub fn clamp(x: i32, lo: i32, hi: i32) -> i32 {
//!     { debug_assert!(lo <= hi, "deed: precondition failed in clamp"); }
//!     let __deed_result = { 原函数体 };
//!     debug_assert!(__deed_result >= lo, "deed: postcondition failed in clamp");
//!     __deed_result
//! }
//! ```
//!
//! 三个刻意的限制（写在编译错误里，而不是文档里）：
//!   * 函数体内不允许 `return`（会绕过后置条件），检测到直接编译报错
//!   * 契约表达式里的 `result` 会被改写成内部变量名，别在别处用这个标识符
//!   * 只做运行时断言（debug/test 生效），不做静态证明——那是 P2
//!
//! P3 补充：子句写成 `let 名 = 表达式` 时是**绑定**而非断言，按书写顺序先执行，
//! 后面的子句可以直接用这个名字（例：`ensures = "let t = norm_ty(ty)"`）。

use proc_macro::{Delimiter, Group, Ident, TokenStream, TokenTree};

fn ts(s: &str) -> TokenStream {
    s.parse().expect("deed-macros: 内部 token 拼接失败")
}

fn compile_error(msg: &str) -> TokenStream {
    ts(&format!("compile_error!({msg:?});"))
}

#[proc_macro_attribute]
/// `#[deed(skip = "理由")]`：给扫描器看的元数据，编译期原样放行。
///
/// 语义只有一条：**别拿随机参数抽这个函数**。用于一被调用就会改世界的函数
/// （写盘、起进程）。抽样器给的是随机实参，对着这种函数就是在让它动手——最坏
/// 的情况是它把正在运行的那份生成测试覆盖掉，于是测试自己把自己写死，
/// 之后所有变异体都「存活」。
pub fn deed(_attr: TokenStream, item: TokenStream) -> TokenStream {
    item
}

#[proc_macro_attribute]
pub fn contract(attr: TokenStream, item: TokenStream) -> TokenStream {
    // ---- 1. 解析属性参数 ----------------------------------------------
    let toks: Vec<TokenTree> = attr.into_iter().collect();
    let mut requires: Vec<String> = vec![];
    let mut ensures: Vec<String> = vec![];
    let mut i = 0;
    while i < toks.len() {
        if let TokenTree::Ident(key) = &toks[i] {
            let k = key.to_string();
            if !matches!(k.as_str(), "requires" | "ensures") {
                return compile_error(&format!(
                    "deed: 未知的契约子句 `{k}`，只接受 requires / ensures"
                ));
            }
            let lit = match toks.get(i + 2) {
                Some(TokenTree::Literal(l)) => l.to_string(),
                _ => {
                    return compile_error(&format!(
                        "deed: `{k}` 后面必须跟 = \"表达式\"（表达式要写成字符串）"
                    ))
                }
            };
            let expr = unquote(&lit);
            if k == "requires" {
                requires.push(expr)
            } else {
                ensures.push(expr)
            }
            i += 3;
        } else {
            i += 1;
        }
    }
    if requires.is_empty() && ensures.is_empty() {
        return compile_error("deed: 契约是空的，至少写一条 requires / ensures");
    }

    // ---- 2. 把函数拆成「签名」和「函数体」 ------------------------------
    let items: Vec<TokenTree> = item.clone().into_iter().collect();
    let body_idx = items.iter().rposition(|t| {
        matches!(t, TokenTree::Group(g) if g.delimiter() == Delimiter::Brace)
    });
    let Some(body_idx) = body_idx else {
        return compile_error("deed: `#[contract]` 只能加在带函数体的函数上");
    };
    let sig: TokenStream = items[..body_idx].iter().cloned().collect();
    let body: TokenStream = match &items[body_idx] {
        TokenTree::Group(g) => g.stream(),
        _ => unreachable!(),
    };

    let Some(fname) = fn_name(&items[..body_idx]) else {
        return compile_error("deed: 没找到函数名，`#[contract]` 只支持普通函数");
    };

    // ---- 3. 拒绝 return（会绕过后置条件） ------------------------------
    if contains_return(&body) {
        return compile_error(&format!(
            "deed: `{fname}` 的函数体里有 `return`，它会绕过后置条件检查；\
             请改成单出口的表达式写法（这是 P0 的已知限制）"
        ));
    }

    // ---- 4. 生成新函数体 ------------------------------------------------
    // `let 名 = 表达式` 这种子句是**绑定**，不是断言：它按书写顺序先跑，后面的子句
    // 就能用这个名字。以前做不到，于是 `norm_ty(ty).starts_with('&') && ...` 这种
    // 判断被迫把同一个调用写三四遍——契约越写越长，越长越没人维护。
    let mut new_body = TokenStream::new();
    for r in &requires {
        if let Some(bind) = as_binding(r) {
            new_body.extend(bind);
            new_body.extend(ts(";"));
        } else {
            // 前置条件违约时把**那条子句本身**打出来：只知道「precondition failed in f」，
            // 面对写了五条 requires 的函数等于没说。
            new_body.extend(assert_stmt(
                replace_result(ts(r)),
                &format!("deed: precondition failed in {fname}: {}", r.trim()),
            ));
        }
    }
    new_body.extend(ts("let __deed_result ="));
    new_body.extend([TokenTree::Group(Group::new(Delimiter::Brace, body))]);
    new_body.extend(ts(";"));
    // P2：逐条 ensures 各查一次，把「哪几条被违反」压进一个位掩码。
    // 这样一次运行就能知道每条 ensures 有没有被单独踩到——用来判「空契约」。
    // 位序号只数**断言**，不数绑定：扫描器那边也只把绑定滤掉，两边下标才对得上。
    if !ensures.is_empty() {
        let mut block = TokenStream::new();
        block.extend(ts("let mut __deed_bad: u32 = 0u32;"));
        let mut bit = 0u32;
        let mut texts: Vec<String> = Vec::new();
        for e in ensures.iter() {
            if let Some(bind) = as_binding(e) {
                block.extend(bind);
                block.extend(ts(";"));
                continue;
            }
            texts.push(e.trim().to_string());
            block.extend(ts("if !"));
            block.extend([TokenTree::Group(Group::new(
                Delimiter::Parenthesis,
                replace_result(ts(e)),
            ))]);
            block.extend([TokenTree::Group(Group::new(
                Delimiter::Brace,
                ts(&format!("__deed_bad |= {}u32;", 1u32 << bit)),
            ))]);
            bit += 1;
        }
        // 违约时把每条踩到的子句原文打出来。位掩码只够机器读，
        // 人看到 `mask=5` 还得回去数第几位——数错了就会去改错的那条契约。
        if bit > 0 {
            let arr = texts.iter().map(|t| quote_str(t)).collect::<Vec<_>>().join(", ");
            block.extend(ts(&format!(
                "if __deed_bad != 0u32 {{ let __deed_txt: [&str; {bit}] = [{arr}]; \
                 let __deed_en = ::std::env::var(\"DEED_LANG\") \
                 .map(|v| v.starts_with(\"en\")).unwrap_or(false); \
                 let mut __deed_i = 0usize; \
                 while __deed_i < {bit} {{ \
                 if __deed_bad & (1u32 << __deed_i) != 0u32 {{ \
                 if __deed_en {{ \
                 eprintln!(\"deed: {fname} ensures#{{}} violated: {{}}\", __deed_i, __deed_txt[__deed_i]); \
                 }} else {{ \
                 eprintln!(\"deed: {fname} 的 ensures#{{}} 违约： {{}}\", __deed_i, __deed_txt[__deed_i]); }} \
                 }} \
                 __deed_i += 1; }} }}"
            )));
        }
        block.extend(ts(&format!(
            "debug_assert!(__deed_bad == 0u32, \"deed: postcondition failed in {fname} mask={{}}\", __deed_bad);"
        )));
        // release 档：`debug_assert!` 被整体剥掉，契约在 release 里等于不存在。
        // 门禁跑 release 时（`deed gate --release`）会注入 DEED_FORCE_CHECK，
        // 这里就换成会真的炸的 `assert!`。不注入时 option_env! 是 None，
        // 这一整块被常量折叠掉——release 依旧零开销，这是寄生式设计的前提。
        block.extend(ts(&format!(
            "if option_env!(\"DEED_FORCE_CHECK\").is_some() {{ \
             assert!(__deed_bad == 0u32, \"deed: postcondition failed in {fname} mask={{}}\", __deed_bad); }}"
        )));
        // release 下整块被常量折叠掉：契约表达式不参与求值，和原来 debug_assert 的行为一致
        block.extend(ts(""));
        new_body.extend(ts(
            "if cfg!(debug_assertions) || option_env!(\"DEED_FORCE_CHECK\").is_some()",
        ));
        new_body.extend([TokenTree::Group(Group::new(Delimiter::Brace, block))]);
    }
    new_body.extend(ts("__deed_result"));

    let mut out = sig;
    out.extend([TokenTree::Group(Group::new(Delimiter::Brace, new_body))]);
    out
}

/// 把一段源码文本变成 Rust 字符串字面量（含引号）。契约原文里有 `"` 和 `\`，
/// 直接塞进 format! 会拼出语法错误。
fn quote_str(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\t' => out.push_str("\\t"),
            _ => out.push(c),
        }
    }
    out.push('"');
    out
}

/// `let 名 = 表达式` → 绑定语句（不是断言）。返回 None 表示这条是普通断言。
fn as_binding(clause: &str) -> Option<TokenStream> {
    let t = clause.trim();
    if t.starts_with("let ") || t.starts_with("let mut ") {
        Some(ts(t))
    } else {
        None
    }
}

/// 生成一条断言：debug 档是 `debug_assert!`（零成本），
/// release 档只有在 `DEED_FORCE_CHECK` 被注入时才换成人人都会炸的 `assert!`。
///
/// 为什么不是「release 也一直查」：契约层是寄生在别人工程上的，宿主选的 release
/// 就是要性能；替它改了构建语义，第一次出性能事故这层就没人敢用了。
fn assert_stmt(cond: TokenStream, msg: &str) -> TokenStream {
    let mk = |mac: &str| {
        let mut inner = cond.clone();
        inner.extend(ts(","));
        inner.extend(ts(&format!("{msg:?}")));
        let mut stmt = TokenStream::new();
        stmt.extend(ts(mac));
        stmt.extend(ts("!"));
        stmt.extend([TokenTree::Group(Group::new(Delimiter::Parenthesis, inner))]);
        stmt.extend(ts(";"));
        stmt
    };
    let mut stmt = TokenStream::new();
    stmt.extend(mk("debug_assert"));
    stmt.extend(ts(
        "if option_env!(\"DEED_FORCE_CHECK\").is_some()",
    ));
    stmt.extend([TokenTree::Group(Group::new(Delimiter::Brace, mk("assert")))]);
    stmt
}

/// 把契约表达式里的 `result` 改写成 `__deed_result`
fn replace_result(input: TokenStream) -> TokenStream {
    let mut out = TokenStream::new();
    for t in input {
        match t {
            TokenTree::Ident(id) if id.to_string() == "result" => {
                out.extend([TokenTree::Ident(Ident::new("__deed_result", id.span()))]);
            }
            TokenTree::Group(g) => {
                let mut ng = Group::new(g.delimiter(), replace_result(g.stream()));
                ng.set_span(g.span());
                out.extend([TokenTree::Group(ng)]);
            }
            other => out.extend([other]),
        }
    }
    out
}

fn contains_return(ts: &TokenStream) -> bool {
    for t in ts.clone() {
        match t {
            TokenTree::Ident(id) if id.to_string() == "return" => return true,
            TokenTree::Group(g) => {
                if contains_return(&g.stream()) {
                    return true;
                }
            }
            _ => {}
        }
    }
    false
}

fn fn_name(sig: &[TokenTree]) -> Option<String> {
    for (i, t) in sig.iter().enumerate() {
        if let TokenTree::Ident(id) = t {
            if id.to_string() == "fn" {
                if let Some(TokenTree::Ident(name)) = sig.get(i + 1) {
                    return Some(name.to_string());
                }
            }
        }
    }
    None
}

fn unquote(lit: &str) -> String {
    let s = lit.strip_prefix('"').and_then(|x| x.strip_suffix('"')).unwrap_or(lit);
    let mut out = String::with_capacity(s.len());
    let mut chars = s.chars();
    while let Some(c) = chars.next() {
        if c == '\\' {
            match chars.next() {
                Some('"') => out.push('"'),
                Some('\\') => out.push('\\'),
                Some('n') => out.push('\n'),
                Some(other) => {
                    out.push('\\');
                    out.push(other);
                }
                None => out.push('\\'),
            }
        } else {
            out.push(c);
        }
    }
    out
}
