//! 报告文本的语言选择。
//!
//! 口径（先定死，再动手）：
//!
//! 1. **默认中文，不跟随系统 `LANG`。** 中文用户的环境变量一变、输出就变，
//!    CI 日志里比对文本的人会以为工具坏了。要英文就显式说。
//! 2. `DEED_LANG=en` 或 `--lang en` 切英文；`--lang` 优先于环境变量。
//! 3. 非法值**报错退出 2**，不静默回退——静默回退会让人以为切换生效了，
//!    这正好是这套工具反对的那种假绿。
//! 4. 与机器对接的部分（退出码、`--json` 键名、witness 行格式）不随语言变化。
use std::sync::OnceLock;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Lang {
    Zh,
    En,
}

static LANG: OnceLock<Lang> = OnceLock::new();

pub fn parse(name: &str) -> Option<Lang> {
    match name.trim() {
        "zh" | "zh-cn" | "zh-CN" | "zh_CN" => Some(Lang::Zh),
        "en" | "en-us" | "en-US" | "en_US" => Some(Lang::En),
        _ => None,
    }
}

/// 初始化语言。只生效一次（进程内），重复调用不再改。
///
/// `machine = true`（`--json`）时**强制英文**，且优先于 `--lang`：
/// JSON 是给机器/agent 读的接口，同一个仓库在中文机器和英文机器上必须产出
/// 逐字相同的 JSON，否则下游 diff、缓存、比对全会永远对不上。
pub fn init(explicit: Option<&str>, machine: bool) -> Result<(), String> {
    let picked = if machine {
        Lang::En
    } else {
        match explicit {
            Some(v) => parse(v).ok_or_else(|| {
                format!("deed: 未知语言 `{v}`（可选 zh / en） / unknown language `{v}` (use zh or en)")
            })?,
            None => match std::env::var("DEED_LANG") {
                Ok(v) => parse(&v).ok_or_else(|| {
                    format!(
                        "deed: DEED_LANG=`{v}` 无法识别（可选 zh / en） / unrecognized DEED_LANG `{v}` (use zh or en)"
                    )
                })?,
                Err(_) => Lang::Zh,
            },
        }
    };
    let _ = LANG.set(picked);
    Ok(())
}

pub fn lang() -> Lang {
    *LANG.get().unwrap_or(&Lang::Zh)
}

pub fn is_en() -> bool {
    lang() == Lang::En
}

/// 无插值的文案：两条并排写，编译器强制两边都给。
pub fn t(zh: &'static str, en: &'static str) -> &'static str {
    if is_en() {
        en
    } else {
        zh
    }
}

/// 有插值的文案走 `if is_en() { format!(英文) } else { format!(中文) }`，
/// 不用模板替换：`format!` 的补位与对齐语法（`{name:<18}`）在运行时替换会丢，
/// 而丢了对齐，表格就歪了。
///
/// `line()` 是上面那件事的收口：两条都求值、挑一条返回。
/// 报告类工具的文案量不大，多格式化一次字符串不值一提，
/// 换来的是调用点只占一行、不会有人漏掉某个分支。
pub fn line(zh: String, en: String) -> String {
    if is_en() {
        en
    } else {
        zh
    }
}
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_accepts_both_spellings() {
        assert_eq!(parse("zh"), Some(Lang::Zh));
        assert_eq!(parse("en-US"), Some(Lang::En));
        assert_eq!(parse(" en "), Some(Lang::En));
        assert_eq!(parse("fr"), None);
    }

    #[test]
    fn default_is_chinese() {
        // 未调用 init 时必须是中文：所有既有用户的输出不能因为这次改动变形。
        assert_eq!(lang(), Lang::Zh);
        assert_eq!(t("中文", "English"), "中文");
    }
}
