//! 命令行里那些**纯**的小工具。
//!
//! 从 main.rs 搬出来的原因很实在：bin-only 的函数进不了 `tests/deed_fuzz.rs`
//! （测试只能 `use` 一个库），于是它们永远无法被自己的门禁验证。

use deed_macros::contract;
use std::path::Path;

use crate::scan::{FnRec, Status};

/// 命令行取值：`--key value`。
/// 契约两头都咬：说 Some 就必须在 args 里真出现过这个 key，而且值就是紧跟它的那一个。
#[contract(
    ensures = "result.is_none() || args.iter().any(|a| a == key)",
    ensures = "result.is_none() || args.windows(2).any(|w| w[0] == key && w[1] == *result.as_ref().unwrap())"
)]
pub fn arg_value(args: &[String], key: &str) -> Option<String> {
    args.iter()
        .position(|a| a == key)
        .and_then(|i| args.get(i + 1))
        .cloned()
}

/// 从 `Cargo.toml` 里抠 `name = "..."`。抠不到就是 None——不许返回空串冒充成功。
#[contract(ensures = "result.is_none() || !result.as_ref().unwrap().trim().is_empty()")]
pub fn read_crate_name(dir: &Path) -> Option<String> {
    let text = std::fs::read_to_string(dir.join("Cargo.toml")).ok()?;
    let hit = text.lines().find_map(|line| {
        let t = line.trim();
        let rest = t.strip_prefix("name")?;
        let v = rest.trim().strip_prefix('=')?;
        Some(v.trim().trim_matches('"').to_string())
    });
    hit.filter(|s| !s.is_empty())
}

/// 门禁判死的唯一条件：有公开面还是 unproven。这里写成等式，防止将来"顺手"放宽。
#[contract(
    ensures = "result == recs.iter().any(|r| r.effective == Status::Unproven)"
)]
pub fn verdict_fail(recs: &[FnRec]) -> bool {
    recs.iter().any(|r| r.effective == Status::Unproven)
}

/// `rec.file` 是相对 crate 目录的（`src/lib.rs`），`git diff` 给的是相对仓库根的
/// （`p0/tankdemo/src/lib.rs`）。逐段削掉前缀再比，别只削第一段。
///
/// 第一条契约是自验收时补的：`str::ends_with("")` 恒为真，于是改动集为空串时
/// 任何文件都"匹配"——那会把整个仓库都算成本次波及面。现在空串直接不算匹配。
#[contract(
    ensures = "!result || !changed.is_empty()",
    ensures = "result || changed.is_empty() || !rec.to_string_lossy().replace('\\\\', \"/\").ends_with(&changed.replace('\\\\', \"/\"))"
)]
pub fn same_file(rec: &Path, changed: &str) -> bool {
    let r = rec.to_string_lossy().replace('\\', "/");
    let c = changed.replace('\\', "/");
    // 单出口写法（契约宏不允许 return）：先排除空串，再判整串后缀或逐段后缀。
    !c.is_empty()
        && (r.ends_with(&c)
            || c.char_indices()
                .filter(|(_, ch)| *ch == '/')
                .any(|(i, _)| r.ends_with(&c[i + 1..])))
}






// ---------------------------------------------------------------- 豁免（台账）
//
// 契约门禁接进一个老工程，头一次跑必然是红的：存量里本来就有违约，谁也没义务
// 在一个下午把这些债还清。没有豁免，结果只有一个——有人把门禁从 CI 里删掉。
// 所以豁免必须：可登记、有主、有到期日，到期自动失效，而且没被用到的豁免会被点名。
//
// 为什么用文本而不是 JSON：这个 crate 故意不带 serde（少一个依赖就少一处供应链风险），
// 而豁免清单本来就是要人读、人改、进 code review 的东西——一行一个人最合适：
//
//   # 函数名 [| 到期 YYYY-MM-DD] [| 理由]
//   k1_preview_is_sound | 2026-12-31 | 预测半径与判定半径不一致，排期修

pub struct Waiver {
    pub name: String,
    /// 到期日的「距 1970-01-01 的天数」；None = 永不过期（不推荐，但允许）
    pub until_days: Option<i64>,
    pub reason: String,
    pub expired: bool,
    pub used: bool,
}

/// 公历 → 距 1970-01-01 的天数（Howard Hinnant 的 days_from_civil）。
/// 自己算而不是引 chrono：就为一个日期比较，多一个依赖不值。
pub fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

/// `YYYY-MM-DD` → 天数。格式不对返回 None（调用方当作「没写到期日」处理，
/// 绝不当作「今天到期」——把写错的日期当成已过期，会静默放过真违约）。
pub fn parse_ymd(s: &str) -> Option<i64> {
    let mut it = s.split('-');
    let y: i64 = it.next()?.trim().parse().ok()?;
    let m: i64 = it.next()?.trim().parse().ok()?;
    let d: i64 = it.next()?.trim().parse().ok()?;
    if it.next().is_some() || !(1..=12).contains(&m) || !(1..=31).contains(&d) || y < 1970 {
        return None;
    }
    Some(days_from_civil(y, m, d))
}

pub fn today_days() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| (d.as_secs() / 86_400) as i64)
        .unwrap_or(0)
}

pub fn parse_waivers(text: &str) -> Vec<Waiver> {
    let mut out: Vec<Waiver> = Vec::new();
    for raw in text.lines() {
        let line = raw.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let mut parts = line.split('|').map(|s| s.trim());
        let name = parts.next().unwrap_or("").to_string();
        if name.is_empty() {
            continue;
        }
        let mut until_days = None;
        let mut reason = String::new();
        for p in parts {
            if p.is_empty() {
                continue;
            }
            let bare = p
                .strip_prefix("until=")
                .or_else(|| p.strip_prefix("到期="))
                .unwrap_or(p);
            if until_days.is_none() {
                if let Some(d) = parse_ymd(bare) {
                    until_days = Some(d);
                    continue;
                }
            }
            if !reason.is_empty() {
                reason.push('；');
            }
            reason.push_str(p);
        }
        out.push(Waiver { name, until_days, reason, expired: false, used: false });
    }
    out
}

pub fn load_waivers(path: &std::path::Path) -> Result<Vec<Waiver>, String> {
    std::fs::read_to_string(path)
        .map(|t| parse_waivers(&t))
        .map_err(|e| {
            crate::i18n::line(
                format!("豁免清单读不了 {}：{e}", path.display()),
                format!("cannot read the waiver ledger {}: {e}", path.display()),
            )
        })
}

/// 把违约分成两堆：真的该红的（fails）和已认领的（waived）。
/// 顺序保持稳定（按 recs 原序），因为报告要能和人眼对得上。
pub fn split_fails(recs: &[FnRec], waivers: &mut [Waiver]) -> (Vec<String>, Vec<String>) {
    let today = today_days();
    for w in waivers.iter_mut() {
        w.expired = matches!(w.until_days, Some(d) if d < today);
    }
    let mut fails = Vec::new();
    let mut waived = Vec::new();
    for r in recs.iter().filter(|r| r.effective == Status::Unproven) {
        match waivers.iter_mut().find(|w| w.name == r.name && !w.expired) {
            Some(w) => {
                w.used = true;
                waived.push(r.name.clone());
            }
            None => fails.push(r.name.clone()),
        }
    }
    (fails, waived)
}
