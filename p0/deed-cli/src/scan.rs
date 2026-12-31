//! 源码扫描：把 `#[contract]` 和 Rust 函数抠成节点（文本级，不依赖 syn）

use deed_macros::contract;
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Status {
    Unproven,
    Assumed,
    Tested,
    Proved,
}

impl Status {
    pub fn rank(self) -> u8 {
        match self {
            Status::Unproven => 0,
            Status::Assumed => 1,
            Status::Tested => 2,
            Status::Proved => 3,
        }
    }
    pub fn from_rank(r: u8) -> Status {        match r {
            0 => Status::Unproven,
            1 => Status::Assumed,
            2 => Status::Tested,
            _ => Status::Proved,
        }
    }
    /// `--min` 的取值解析。写错名字不静默降级，一律当 unproven（最严），
    /// 免得拼错一个字母就把门禁放松了却没人发现。
    pub fn from_name(s: &str) -> Status {
        match s.trim().to_ascii_lowercase().as_str() {
            "proved" => Status::Proved,
            "tested" => Status::Tested,
            "assumed" => Status::Assumed,
            _ => Status::Unproven,
        }
    }
    pub fn name(self) -> &'static str {
        match self {
            Status::Unproven => "unproven",
            Status::Assumed => "assumed",
            Status::Tested => "tested",
            Status::Proved => "proved",
        }
    }
}

#[derive(Clone, Debug)]pub struct FnRec {
    pub file: PathBuf,
    pub module: String,
    pub start: usize, // 1-based
    pub end: usize,
    pub name: String,
    pub is_pub: bool,
    pub params: Vec<(String, String)>,
    pub requires: Vec<String>,
    pub ensures: Vec<String>,
    pub body: String,
    pub callees: Vec<String>,
    pub status: Status,
    pub effective: Status,
    pub reason: String,
    pub skip: Option<String>,
    /// `#[deed(skip)]` 没写理由（只写了指令、没写为什么）。这是门禁的后门：
    /// 抽样被关掉了，而看代码的人得不到任何解释。工具能做的不多——只能让它显形。
    pub skip_naked: bool,
    /// 作者声明的等价变异（按代码片段匹配）：命中的存活变异体算「等价」，不算偏松。
    pub equivalent: Vec<String>,
    /// 这个 def **为什么抽不到**（None = 能抽）。
    ///
    /// 2026-12-26 深夜加：以前 `&self` 方法、`async fn` 是被 `covers()` 静默挡掉的——
    /// 表上它照样写着 assumed，看着和「没写契约」一模一样。于是有人给 impl 方法写了契约、
    /// 门禁给 PASS，而那条契约一次都没跑过。这就是 Deed 最该避免的那种假绿：
    /// 不是没验，是没验却看不出没验。现在原因写在表上，有契约就判红（可豁免）。
    pub unreach: Option<String>,
    /// 这个函数挂在哪个 `impl` 底下（`impl Foo { fn m(&self) }` → `Some("Foo")`）。
    ///
    /// 2026-12-26 深夜（十三）加：带 `self` 的方法以前一律判「够不着」，于是同一份
    /// 表里 Python / JS 都能验实例方法、唯独 Rust 只会说「我抽不了」。
    /// 要真验就得知道**类型名**——生成的测试得先 `let mut v = Foo::new();` 再 `v.m(x)`。
    pub owner: Option<String>,
    /// 签名里带 `self`（`&self` / `&mut self` / `self`）。
    ///
    /// 单独记一位，是因为「带 self」和「抽不到」不再是同一件事了：类型有 `new()` 时
    /// 它就该被抽，没 `new()` 时才是够不着。判断依据必须留下，不能只看 `unreach`。
    pub has_self: bool,
    /// 构造这个实例的入口：`Some("new")` / `Some("default")`。None = 自由函数，或类型造不出来。
    pub ctor: Option<String>,
    /// 构造入口自己的参数（`Foo::new(id: u32)` → `[("id", "u32")]`）。
    /// 全在抽样射程内才会被采用——构造参数摇不出来，等于类型还是造不出来。
    pub ctor_args: Vec<(String, String)>,
}

impl FnRec {
    pub fn has_contract(&self) -> bool {
        !self.requires.is_empty() || !self.ensures.is_empty()
    }
}

/// 扫一棵目录树成函数表。契约是三条"扫描器骨架"性质：
/// 名字非空、行号 1-based 且区间合法、（排序后）按 (file, start) 单调不减。
#[contract(
    ensures = "result.iter().all(|r| !r.name.is_empty() && r.start >= 1 && r.end >= r.start)",
    ensures = "result.windows(2).all(|w| (w[0].file.clone(), w[0].start) <= (w[1].file.clone(), w[1].start))",
    ensures = "result.iter().all(|r| !r.callees.iter().any(|c| *c == r.name))",
    // 调用边的每个目标必须是真的函数名（表里存在）。
    // 光钉「不自环」不够：把身份判定的 `==` 翻成 `!=`，callees 里就会混进一堆
    // 根本不存在的标识符，而「不自环」照样成立。
    ensures = "result.iter().all(|r| r.callees.iter().all(|c| result.iter().any(|o| o.name == *c)))"
)]
pub fn collect(dir: &Path) -> Vec<FnRec> {
    let mut files = Vec::new();
    walk(dir, &mut files);
    let mut out = Vec::new();
    for f in files {
        parse_file(&f, &mut out);
    }
    // 交叉解析调用边：先知道全量函数名，才能判断 body 里的标识符是不是调用
    let names: Vec<String> = out.iter().map(|r| r.name.clone()).collect();
    for r in out.iter_mut() {
        let mut callees = Vec::new();
        for ident in idents_before_paren(&r.body) {
            if ident != r.name && names.iter().any(|n| *n == ident) && !callees.contains(&ident) {
                callees.push(ident);
            }
        }
        r.callees = callees;
    }
    out.sort_by(|a, b| (a.file.clone(), a.start).cmp(&(b.file.clone(), b.start)));

    // 实例方法到底够不够得着，取决于**它的类型造不造得出来**。
    // 构造入口收两条：
    //   `fn new()` / `fn default()` 无参 —— 零成本；
    //   `fn new(a: u32, b: &str)` 这种参数全在抽样射程内的 —— 构造参数摇得出来，就用摇出来的值。
    // 不在射程内的构造参数（`Config`、`&Path` 里的自定义类型）一律不认：
    // 摇不出它，硬编一个默认值就是替作者编业务。
    let mut ctors: HashMap<String, (String, Vec<(String, String)>)> = HashMap::new();
    for r in out.iter() {
        if let Some(o) = &r.owner {
            let named = r.name == "new" || r.name == "default";
            let shakeable = r.params.len() <= 3
                && r.params.iter().all(|(_, t)| crate::fuzz::sampleable(t));
            if !r.has_self && named && shakeable {
                ctors
                    .entry(o.clone())
                    .or_insert_with(|| (r.name.clone(), r.params.clone()));
            }
        }
    }
    for r in out.iter_mut() {
        if !r.has_self || r.unreach.is_some() {
            continue; // async / unsafe 的原因更具体，别覆盖
        }
        let o = r.owner.clone().unwrap_or_default();
        match ctors.get(&o) {
            Some((c, ps)) if !o.is_empty() => {
                r.ctor = Some(c.clone());
                r.ctor_args = ps.clone();
                r.unreach = None;
            }
            _ => {
                r.unreach = Some(if o.is_empty() {
                    crate::i18n::line(
                        "实例方法：带 self 却不在 impl 块里（trait 默认实现？），推不出类型名".to_string(),
                        "instance method: takes self but is not inside an impl block (trait default impl?), cannot infer the type name".to_string(),
                    )
                } else {
                    crate::i18n::line(
                        format!("实例方法：类型 {o} 没有可用的构造入口（无参 new()/default()，或参数全在射程内的 new()），抽样器造不出实例"),
                        format!("instance method: type {o} has no usable constructor (no-arg new()/default(), or a new() whose parameters are all in range); the sampler cannot build an instance"),
                    )
                });
            }
        }
    }
    out
}

fn walk(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(rd) = fs::read_dir(dir) else { return };
    for entry in rd.flatten() {
        let p = entry.path();
        let name = entry.file_name().to_string_lossy().to_string();
        if p.is_dir() {
            if name == "target" || name == ".git" || name == "tests" || name == "examples" || name == "benches" {
                continue;
            }
            walk(&p, out);
        } else if p.extension().map(|e| e == "rs").unwrap_or(false) {
            out.push(p);
        }
    }
}

/// 每一行「此刻最内层的块是哪个 `impl`」。
///
/// 只看行首字符是分不清 `impl Foo {` 和 `impl Bar for Foo {` 的，也分不清
/// `impl Foo<T>`（泛型造不出来）和 `impl Foo`。这里只做一件事：
/// 给每行标上它所属的 impl 类型名（不在 impl 里就是 None）。
/// 嵌套块一律压 None —— `fn` 里再定义的 `fn` 不该被当成方法。
fn impl_owners(lines: &[&str]) -> Vec<Option<String>> {
    let mut owners = vec![None; lines.len()];
    let mut stack: Vec<Option<String>> = Vec::new();
    for (idx, line) in lines.iter().enumerate() {
        owners[idx] = stack.last().cloned().flatten();
        let t = line.trim();
        let opens = line.matches('{').count();
        let closes = line.matches('}').count();
        if opens > 0 {
            let head_impl = t.starts_with("impl ") || t.starts_with("impl<");
            stack.push(if head_impl { impl_type_name(t) } else { None });
            for _ in 1..opens {
                stack.push(None);
            }
        }
        for _ in 0..closes {
            if stack.pop().is_none() {
                break;
            }
        }
    }
    owners
}

/// 从 `impl` 头里抠出被实现的类型名。认不出来的（泛型、trait 对象）返回 None——
/// 认不出来就老实说「造不出实例」，不要瞎猜一个类型名。
fn impl_type_name(head: &str) -> Option<String> {
    let rest = head.strip_prefix("impl")?.trim_start();
    // 泛型 impl：`impl<T> Foo<T>` —— 无参构造对泛型参数无能为力，直接放弃。
    if rest.starts_with('<') {
        return None;
    }
    // `impl Trait for Foo` → 取 for 后面的；`impl Foo` → 取自己
    let tail = match rest.find(" for ") {
        Some(k) => rest[k + 5..].trim_start(),
        None => rest,
    };
    let name: String = tail
        .chars()
        .take_while(|c| c.is_alphanumeric() || *c == '_')
        .collect();
    if name.is_empty() || tail.contains('<') {
        return None;
    }
    Some(name)
}

fn parse_file(path: &Path, out: &mut Vec<FnRec>) {
    let Ok(text) = fs::read_to_string(path) else { return };
    let lines: Vec<&str> = text.lines().collect();
    let owners = impl_owners(&lines);
    let mut i = 0;
    let mut pending: Option<(Vec<String>, Vec<String>)> = None;
    while i < lines.len() {
        let trimmed = lines[i].trim_start();

        if trimmed.starts_with("#[contract(") {
            let mut attr = String::new();
            while i < lines.len() {
                attr.push_str(lines[i]);
                attr.push('\n');
                let done = attr.contains(")]");
                i += 1;
                if done {
                    break;
                }
            }
            pending = Some((
                extract_clauses(&attr, "requires"),
                extract_clauses(&attr, "ensures"),
            ));
            continue;
        }

        if is_fn_start(trimmed) {
            match parse_fn(path, &lines, i, owners[i].clone()) {
                Some(mut rec) => {
                    if let Some((req, ens)) = pending.take() {
                        rec.requires = req;
                        rec.ensures = ens;
                    }
                    let end = rec.end;
                    out.push(rec);
                    i = end; // end 是 1-based 的末行，下一行索引正好是 end
                    continue;
                }
                None => {
                    pending = None;
                    i += 1;
                    continue;
                }
            }
        }
        // 契约属性和 `fn` 之间还允许夹别的属性（`#[deed(...)]`、`#[inline]`）和注释。
        // 以前这行无条件 `pending = None`，于是 `#[contract]` 下面多挂一个属性，
        // 契约就被悄悄丢掉——函数变成了「没有契约」，门禁还以为自己在验它。
        let between = trimmed.is_empty()
            || trimmed.starts_with("#[")
            || trimmed.starts_with(")]")
            || trimmed.starts_with("//");
        if !between {
            pending = None;
        }
        i += 1;
    }
}

/// 只做一件事：判断这一行是不是函数声明的开头。
/// 两条契约各管一个方向——一个管"说 true 就得真像 fn"，一个管"长得像 fn 就不许漏"。
#[contract(
    ensures = "!result || trimmed.contains(\"fn \")",
    ensures = "!trimmed.starts_with(\"fn \") || result"
)]
pub fn is_fn_start(trimmed: &str) -> bool {
    let t = trimmed.trim_start_matches("pub ").trim_start_matches("pub(crate) ");
    let t = t.trim_start_matches("async ").trim_start_matches("unsafe ").trim_start_matches("const ");
    t.starts_with("fn ")
}

/// 签名里有没有 `self`（含 `&self` / `&mut self`）。
/// 判在**签名括号内**而不是整行：`-> Self` 这类返回类型不该被当成实例方法。
fn sig_has_self(head: &str) -> bool {
    let Some(fp) = head.find("fn ") else { return false };
    let Some(rel_open) = head[fp..].find('(') else { return false };
    let open = fp + rel_open;
    let Some(close) = match_paren(head, open) else { return false };
    split_params(&head[open + 1..close]).iter().any(|s| {
        let n = s.splitn(2, ':').next().unwrap_or("").trim();
        n == "self" || n == "&self" || n == "&mut self" || n == "mut self"
    })
}

fn parse_fn(path: &Path, lines: &[&str], start: usize, owner: Option<String>) -> Option<FnRec> {
    let head = lines[start].trim();
    if !head.contains('{') && head.trim_end().ends_with(';') {
        return None; // trait 里的声明，没有函数体
    }
    // `#[deed(skip = "理由")]`：作者声明「别拿随机参数抽我」。
    // 只给那些一被调用就会改世界的函数用（写盘、起进程）——抽样器给的是随机参数，
    // 对着这种函数就是在让它动手。声明比猜测可靠：函数体里带大括号的字符串会把
    // 括号计数带偏，靠扫函数体猜副作用迟早猜错一次。
    let mut skip: Option<String> = None;
    let mut skip_naked = false;
    // `#[deed(equivalent = "代码片段")]`：作者声明「这行上的变异是等价的」。
    // 等价判定器只认得 i32/f32/f64 参数，碰到 `&mut [FnRec]` 只能答「不知道」，
    // 于是等价变异会被算成「契约偏松」。让人把已知的等价变异写下来，
    // 比让工具瞎猜诚实——声明必须带代码片段，空声明没有意义。
    let mut equivalent: Vec<String> = Vec::new();
    for back in 1..=14 {
        let Some(i) = start.checked_sub(back) else { break };
        let l = lines[i].trim();
        // 往上翻时得跳过整个属性块（`#[contract(` 会跨好几行），
        // 以及注释行；遇到真正的代码就停。
        let attr_ish = l.starts_with("#[")
            || l.starts_with(")]")
            || l.starts_with("///")
            || l.starts_with("//")
            || l.starts_with("requires")
            || l.starts_with("ensures");
        if l.starts_with("#[") {
            if let Some(p) = l.find("deed(skip") {
                let rest = &l[p + "deed(skip".len()..];
                let reason = rest.split('"').nth(1).unwrap_or("").trim().to_string();
                if reason.is_empty() {
                    skip_naked = true;
                }
                skip = Some(if reason.is_empty() {
                    crate::i18n::line(
                        "作者声明不抽样（没写理由）".to_string(),
                        "author declared it unsampleable (no reason given)".to_string(),
                    )
                } else {
                    reason
                });
            }
            if let Some(p) = l.find("deed(equivalent") {
                let rest = &l[p + "deed(equivalent".len()..];
                for frag in rest.split('"').skip(1).step_by(2) {
                    let frag = frag.trim();
                    if !frag.is_empty() {
                        equivalent.push(frag.to_string());
                    }
                }
            }
        } else if !attr_ish && !l.is_empty() {
            break;
        }
    }
    let fn_pos = head.find("fn ")?;
    let rest = &head[fn_pos + 3..];
    let name: String = rest
        .chars()
        .take_while(|c| c.is_alphanumeric() || *c == '_')
        .collect();
    if name.is_empty() {
        return None;
    }
    let is_pub = head.starts_with("pub ");

    // 抽不到的几类，原因必须写下来（判定只看语法，不猜语义）：
    //   &self / &mut self / self —— 实例方法：以前一律够不着；现在先记 has_self，
    //                                等 collect 看过「这个类型有没有 new()/default()」再定论。
    //   async fn                 —— 门禁没有异步运行时，调不动
    //   unsafe fn                —— 生成的测试不在 unsafe 块里，调它编译不过
    let has_self = sig_has_self(head);
    let unreach = if head.contains("async fn") {
        Some(crate::i18n::line(
            "async fn：门禁没有异步运行时，调不动".to_string(),
            "async fn: the gate has no async runtime, cannot call it".to_string(),
        ))
    } else if head.contains("unsafe fn") {
        Some(crate::i18n::line(
            "unsafe fn：生成的测试不在 unsafe 块里，调它编译不过".to_string(),
            "unsafe fn: the generated test is not inside an unsafe block; calling it will not compile".to_string(),
        ))
    } else {
        None
    };

    // 参数：签名里的第一对括号。
    // `self` / `&self` / `&mut self` 不算参数——它是接收者。留在这儿会有两个后果：
    //   ①「参数在射程外：self」把每个方法都判红，理由还是错的；
    //   ② 生成的测试会写成 `Foo::m(self, x)`，编译直接死。
    let open = head.find('(')?;
    let close = match_paren(head, open)?;
    let params = split_params(&head[open + 1..close])
        .into_iter()
        .filter(|s| !s.trim().is_empty())
        .map(|s| {
            let mut kv = s.splitn(2, ':');
            let n = kv
                .next()
                .unwrap_or("")
                .trim()
                .trim_start_matches("mut ")
                .to_string();
            let t = kv.next().unwrap_or("").trim().to_string();
            (n, t)
        })
        .filter(|(n, _)| !matches!(n.as_str(), "self" | "&self" | "&mut self" | "mut self"))
        .collect();

    // 函数体：从签名行开始数大括号
    let mut depth = 0i32;
    let mut started = false;
    let mut body = String::new();
    let mut end = start;
    for idx in start..lines.len() {
        for ch in lines[idx].chars() {
            match ch {
                '{' => {
                    depth += 1;
                    started = true;
                }
                '}' => depth -= 1,
                _ => {}
            }
            if started && depth == 0 {
                break;
            }
        }
        body.push_str(lines[idx]);
        body.push('\n');
        end = idx + 1; // 1-based
        if started && depth == 0 {
            break;
        }
    }
    if !started {
        return None;
    }

    Some(FnRec {
        file: path.to_path_buf(),
        module: module_of(path),
        start: start + 1,
        end,
        name,
        is_pub,
        params,
        requires: Vec::new(),
        ensures: Vec::new(),
        body,
        callees: Vec::new(),
        status: Status::Assumed,
        effective: Status::Assumed,
        reason: String::new(),
        skip,
        skip_naked,
        equivalent,
        unreach,
        owner,
        has_self,
        ctor: None,
        ctor_args: Vec::new(),
    })
}

/// 从文件路径推模块路径：`.../src/balance.rs` -> `balance`，`src/lib.rs` -> 空
/// 按顶层逗号切参数表。
/// 直接 `split(',')` 会把 `(i32, i32)` 切成两个假参数、把 `HashMap<String, Vec<u8>>`
/// 切成半个类型——于是类型认不出来、函数被误判成"抽不了"。
/// 契约：切出的段数不可能超过"逗号总数 + 1"（只切顶层，嵌套里的逗号不切）。
#[contract(
    ensures = "result.len() <= s.matches(',').count() + 1",
    ensures = "!s.is_empty() || result.is_empty()"
)]
pub fn split_params(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let mut depth = 0i32;
    for ch in s.chars() {
        match ch {
            '(' | '<' | '[' => {
                depth += 1;
                cur.push(ch);
            }
            ')' | '>' | ']' => {
                depth -= 1;
                cur.push(ch);
            }
            ',' if depth == 0 => {
                out.push(cur.clone());
                cur.clear();
            }
            _ => cur.push(ch),
        }
    }
    if !cur.trim().is_empty() {
        out.push(cur);
    }
    out
}

/// 从文件路径推模块路径：`.../src/balance.rs` -> `balance`，`src/lib.rs` -> 空
#[contract(
    ensures = "!result.contains('/')",
    ensures = "!result.contains(\".rs\")",
    ensures = "result.len() <= path.to_string_lossy().len()"
)]
pub fn module_of(path: &Path) -> String {
    let comps: Vec<String> = path
        .components()
        .map(|c| c.as_os_str().to_string_lossy().to_string())
        .collect();
    let mut segs: Vec<String> = Vec::new();
    if let Some(i) = comps.iter().rposition(|c| c == "src") {
        for c in &comps[i + 1..] {
            let stem = c.trim_end_matches(".rs").to_string();
            if stem != "lib" && stem != "main" && stem != "mod" {
                segs.push(stem);
            }
        }
    }
    segs.join("::")
}

/// 找与 `open` 处括号配对的右括号位置（byte 下标）。
/// 契约说的是"要么找不到，要么找到的那个字节真的是 `)`"——够小，但足以咬住
/// 任何把配对方向写反或返回错位置的变异体。
#[contract(
    requires = "open < s.len()",
    ensures = "result.is_none() || result.unwrap() >= open",
    ensures = "result.is_none() || s.as_bytes()[result.unwrap()] == b')'"
)]
pub fn match_paren(s: &str, open: usize) -> Option<usize> {
    // 单出口：契约宏不允许 `return`（它会绕过后置条件检查），所以用 `out` 收结果。
    let mut depth = 0;
    let mut out: Option<usize> = None;
    for (i, c) in s.char_indices().skip(open) {
        match c {
            '(' => depth += 1,
            ')' => {
                depth -= 1;
                if depth == 0 && out.is_none() {
                    out = Some(i);
                }
            }
            _ => {}
        }
    }
    out
}

/// 收集「标识符后面紧跟 (」的那些标识符——够用的调用启发式。
/// 契约盯着"抽出来的是不是真的标识符"：非空、首字符合法、数量不超过源串长度。
#[contract(
    ensures = "result.iter().all(|s| !s.is_empty())",
    ensures = "result.iter().all(|s| s.starts_with('_') || s.chars().next().map(|c| c.is_alphabetic()).unwrap_or(false))",
    ensures = "result.len() <= src.len()"
)]
pub fn idents_before_paren(src: &str) -> Vec<String> {
    let bytes: Vec<char> = src.chars().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i].is_alphabetic() || bytes[i] == '_' {
            let s = i;
            while i < bytes.len() && (bytes[i].is_alphanumeric() || bytes[i] == '_') {
                i += 1;
            }
            let ident: String = bytes[s..i].iter().collect();
            let mut j = i;
            while j < bytes.len() && bytes[j].is_whitespace() {
                j += 1;
            }
            if j < bytes.len() && bytes[j] == '(' {
                // `digits.collect()` 里 collect 是方法调用，不是对本 crate 里那个
                // 同名自由函数的调用。不排掉它，parse_mask 会被一条假的调用边
                // 拖成「依赖衰减: parse_mask → collect」，测好了也白测。
                let is_method = s > 0 && bytes[s - 1] == '.';
                if !is_method {
                    out.push(ident);
                }
            }
        } else {
            i += 1;
        }
    }
    out
}

/// 从属性文本里抠 `key = "..."` 的值。
/// 契约里那条 `!key.is_empty()` 不是洁癖：`attr[from..].find("")` 永远返回 Some(0)，
/// 空 key 会让这个循环原地转圈。抽样器一定会抽到空串，所以这条必须先写进实现。
#[contract(
    ensures = "result.len() <= attr.matches(key).count() + 1",
    ensures = "!key.is_empty() || result.is_empty()"
)]
pub fn extract_clauses(attr: &str, key: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut from = 0;
    // 单出口写法：空 key 时整段循环不进去（否则 find("") 原地转圈）
    while !key.is_empty() {
        let Some(pos) = attr[from..].find(key) else { break };
        let mut idx = from + pos + key.len();
        let bytes = attr.as_bytes();
        while idx < bytes.len() && (bytes[idx] as char).is_whitespace() {
            idx += 1;
        }
        if idx < bytes.len() && bytes[idx] == b'=' {
            idx += 1;
            while idx < bytes.len() && (bytes[idx] as char).is_whitespace() {
                idx += 1;
            }
            if idx < bytes.len() && bytes[idx] == b'"' {
                idx += 1;
                let mut s = String::new();
                while idx < bytes.len() {
                    let c = bytes[idx] as char;
                    if c == '\\' && idx + 1 < bytes.len() {
                        s.push(bytes[idx + 1] as char);
                        idx += 2;
                        continue;
                    }
                    if c == '"' {
                        break;
                    }
                    s.push(c);
                    idx += 1;
                }
                out.push(s);
            }
        }
        from = from + pos + key.len();
    }
    // `let 名 = 表达式` 是绑定不是断言：宏会按顺序把它变成语句，扫描器只关心
    // 真正的断言子句，滤掉它两边下标才对得上（位掩码、clause_hits 都只数断言）。
    out.retain(|c| {
        let t = c.trim_start();
        !(t.starts_with("let ") || t.starts_with("let mut "))
    });
    out
}



