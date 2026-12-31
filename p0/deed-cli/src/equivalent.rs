//! 等价变异体判定（C 任务）
//!
//! 变异体活下来有两种可能：
//!   a) 契约太松 —— 行为变了，契约没反应（真问题）
//!   b) 等价变异 —— 改了等于没改（`>` ↔ `>=` 在浮点连续取值下只在单点不同）
//!
//! 判法：把原函数和变异函数放进同一个差分工程，喂同一批输入，比较返回值。
//! 全部相同 → 等价，不计入"偏松"；任意一个不同 → 契约真的没管住。

use crate::scan::FnRec;
use std::fs;
use std::path::Path;
use std::process::Command;

fn dbg_why(msg: &str) {
    if std::env::var("DEED_EQ_DEBUG").is_ok() {
        eprintln!("[eq-debug] {msg}");
    }
}

const SAMPLES: usize = 2000;

pub fn is_equivalent(orig: &Path, mutant_work: &Path, crate_name: &str, f: &FnRec) -> Option<bool> {
    if f.params.is_empty() || f.params.iter().any(|(_, t)| !matches!(t.as_str(), "i32" | "f32" | "f64"))
    {
        return None;
    }
    let root = std::env::temp_dir().join("deed_eq");
    let _ = fs::remove_dir_all(&root);
    fs::create_dir_all(root.join("src")).ok()?;

    // 1) 变异版另存一份，包名加后缀，避免与原包重名
    let mut2 = std::env::temp_dir().join("deed_eq_mut2");
    let _ = fs::remove_dir_all(&mut2);
    if let Err(e) = crate::mutate::copy_crate(mutant_work, &mut2) {
        dbg_why(&format!("copy_crate failed: {e}"));
        return None;
    }
    let toml = fs::read_to_string(mut2.join("Cargo.toml")).ok()?;
    let from = format!("name = \"{crate_name}\"");
    let to = format!("name = \"{crate_name}_mut\"");
    if !toml.contains(&from) {
        dbg_why(&format!(
            "mutant Cargo.toml does not contain `{from}`; first lines: {}",
            toml.lines().take(3).collect::<Vec<_>>().join(" / ")
        ));
        return None;
    }
    // copy_crate 已经追加过 [workspace]，而源目录本身也有一份 → 去重后再补一个
    let dedup: Vec<&str> = toml.lines().filter(|l| l.trim() != "[workspace]").collect();
    let fixed = format!("{}\n[workspace]\n", dedup.join("\n")).replacen(&from, &to, 1);
    fs::write(mut2.join("Cargo.toml"), fixed).ok()?;

    // 2) 差分工程
    let path_of = |p: &Path| p.display().to_string().replace('\\', "/");
    let eq_toml = format!(
        "[package]\nname = \"deed_eq\"\nversion = \"0.0.0\"\nedition = \"2021\"\n\n\
         [dependencies]\norig = {{ path = \"{}\", package = \"{}\" }}\n\
         mut2 = {{ path = \"{}\", package = \"{}_mut\" }}\n\n\
         [workspace]\n\n[profile.release]\ndebug-assertions = false\n",
        path_of(orig),
        crate_name,
        path_of(&mut2),
        crate_name
    );
    fs::write(root.join("Cargo.toml"), eq_toml).ok()?;

    // 3) main.rs：同一批输入喂两个实现，比 Debug 串
    let mut decls = String::new();
    let mut args = Vec::new();
    for (k, (name, ty)) in f.params.iter().enumerate() {
        let sh = 3 + k * 7;
        let expr = match ty.as_str() {
            "f32" => format!("(((s >> {sh}) % 2001) as f32) / 8.0 - 125.0"),
            "f64" => format!("(((s >> {sh}) % 2001) as f64) / 8.0 - 125.0"),
            _ => format!("((s >> {sh}) % 2001) as i32 - 1000"),
        };
        decls.push_str(&format!("        let {name}: {ty} = {expr};\n"));
        args.push(name.clone());
    }
    let argl = args.join(", ");
    // P2 收尾：差分只在 requires 域内比。以前全域抽样，`MUZZLE_K * s` 与 `MUZZLE_K / s`
    // 在 s=100（域外）当然不同，于是把「域内完全等价」的变异体误判成存活。
    // requires 本来就是恰好能当 Rust 表达式用的那些子句，直接注进循环里过滤。
    let guard = if f.requires.is_empty() {
        String::new()
    } else {
        let expr = f
            .requires
            .iter()
            .map(|r| format!("({r})"))
            .collect::<Vec<_>>()
            .join(" && ");
        format!("        if !({expr}) {{ continue; }}\n")
    };
    let mod_path = if f.module.is_empty() {
        format!("{}", f.name)
    } else {
        format!("{}::{}", f.module, f.name)
    };
    let fn_name = &mod_path;
    let main_rs = format!(
        "fn main() {{\n\
         \x20   std::panic::set_hook(Box::new(|_| {{}}));\n\
         \x20   let mut s: u64 = 0x9E37_79B9_7F4A_7C15;\n\
         \x20   for _ in 0..{SAMPLES}u32 {{\n\
         \x20       s = s.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);\n\
         {decls}\
         {guard}\
         \x20       let a = std::panic::catch_unwind(|| orig::{fn_name}({argl}));\n\
         \x20       let b = std::panic::catch_unwind(|| mut2::{fn_name}({argl}));\n\
         \x20       let fa = match a {{ Ok(v) => format!(\"{{:?}}\", v), Err(_) => \"PANIC\".to_string() }};\n\
         \x20       let fb = match b {{ Ok(v) => format!(\"{{:?}}\", v), Err(_) => \"PANIC\".to_string() }};\n\
         \x20       if fa != fb {{ println!(\"DIFF {{}} {{}}\", fa, fb); return; }}\n\
         \x20   }}\n\
         \x20   println!(\"SAME\");\n\
         }}\n"
    );
    fs::write(root.join("src/main.rs"), main_rs).ok()?;

    let out = match Command::new("cargo")
        .args(["run", "--release", "--quiet"])
        .current_dir(&root)
        .output()
    {
        Ok(o) => o,
        Err(e) => {
            dbg_why(&format!("cannot start cargo: {e}"));
            return None;
        }
    };
    let mut text = String::from_utf8_lossy(&out.stdout).to_string();
    let err = String::from_utf8_lossy(&out.stderr).to_string();
    text.push_str(&err);
    if text.contains("SAME") {
        Some(true)
    } else if text.contains("DIFF") {
        Some(false)
    } else {
        if std::env::var("DEED_EQ_DEBUG").is_ok() {
            eprintln!(
        "[eq-debug] differential project did not run: {}\n{}",
        root.display(),
        text.lines().take(12).collect::<Vec<_>>().join("\n")
    );
        }
        None // 编译失败等：不敢下结论
    }
}
