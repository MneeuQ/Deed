#!/usr/bin/env bash
# Linux / CI 版一键门禁。与 run_gates.ps1 **同期望**，但不是逐项等价：
#
#   - 这里只跑「能在 Linux 上原样复现」的那几项：4 个 crate 的 gate、JS 层、Python 层、
#     文档漂移、以及三条跨语种的关键口径（可达/够不着、豁免、退出码）。
#   - 细粒度的 check_*.ps1（几十项断言）仍然只在 pwsh 环境里跑；所以本脚本会明说
#     「细断言未覆盖」，不假装和 Windows 版一模一样。
#     —— 一个声称「全绿」但少跑了一半断言的脚本，比没有脚本更坏。
#
#   ./run_gates.sh            默认抽样数
#   ./run_gates.sh --quick    抽样降到 1/4，改完代码冒烟用
#
# 退出码：0 全部符合预期 / 1 有不符合 / 2 环境错误

set -uo pipefail
cd "$(dirname "$0")"

QUICK=0
[ "${1:-}" = "--quick" ] && QUICK=1

DEED=./target/debug/deed
PY=python3
NODE_OK=1
command -v node >/dev/null || NODE_OK=0

# deed gate 内部会调 cargo test，PATH 里没有 cargo 会直接 exit 2 —— 那个报错很难看出原因，先自检
command -v cargo >/dev/null || { echo "环境错误：PATH 里没有 cargo（export PATH=\"\$HOME/.cargo/bin:\$PATH\"）"; exit 2; }

# 先显式重建 deed 自己：pull 完源码是新的、target 里还是旧二进制时，
# 让 cargo 在 gate 里临时重编会把「自己踩自己」伪装成被测代码编译失败。
# 这跟 run_gates.ps1 开头那一步是同一个理由，两边都做，免得只有一个平台不踩坑。
if ! cargo build --quiet --bin deed --manifest-path Cargo.toml >/dev/null 2>&1; then
    echo "环境错误：deed 自身编译失败，下面的门禁无从谈起"
    cargo build --bin deed --manifest-path Cargo.toml 2>&1 | tail -20
    exit 2
fi
if [ ! -x "$DEED" ]; then
    echo "deed: 编译后仍找不到 $DEED"
    exit 2
fi

fails=0
start=$(date +%s)
bad() { fails=$((fails + 1)); echo "  - $1"; }

# 1. 四个 crate：期望写死，不靠人肉判读（同 run_gates.ps1 的 $expect 表）
gate_case() {
    local crate=$1 expect=$2 samples=$3 why=$4
    [ "$QUICK" = "1" ] && samples=$(( samples / 4 )) && [ "$samples" -lt 200 ] && samples=200
    local t0 t1 out verdict
    t0=$(date +%s)
    out=$("$DEED" gate --crate "$crate" --samples "$samples" 2>&1)
    t1=$(date +%s)
    verdict=$(printf '%s' "$out" | grep -oE 'GATE: (PASS|FAIL)' | head -1 | awk '{print $2}')
    printf '%-4s %-16s %-5s (期望 %s) %4ss\n' \
        "$([ "$verdict" = "$expect" ] && echo OK || echo BAD)" "$crate" "${verdict:-NONE}" "$expect" "$((t1 - t0))"
    [ "$verdict" = "$expect" ] || bad "$crate：拿到 ${verdict:-NONE}，期望 $expect（$why）"
}

gate_case deed-cli      PASS 6000 "自带契约必须全部兑现，unproven 0"
gate_case tankdemo      PASS 6000 "游戏源码 K1/K2/K3 已修，镜像必须全 tested"
gate_case silence_guard FAIL 1000 "参数类型不可抽样 → 必须 unproven，不许算通过"
gate_case bench10k      PASS 2000 "1200 个函数，快照仓库不许有未兑现契约"

# 2. JS 层：契约挂在注释里，跑 Node 抽样，期望 0 违约
if [ "$NODE_OK" = "1" ] && [ -f js/game_pure.js ]; then
    s=$([ "$QUICK" = "1" ] && echo 5000 || echo 20000)
    out=$("$PY" deedjs.py fuzz --file js/game_pure.js --samples "$s" 2>&1)
    v=$(printf '%s' "$out" | grep -oE 'VIOLATIONS [0-9]+' | awk '{print $2}')
    printf '%-4s %-16s %s 违约 (期望 0)\n' "$([ "${v:-x}" = "0" ] && echo OK || echo BAD)" deedjs "${v:-?}"
    [ "${v:-x}" = "0" ] || bad "JS 层：${v:-?} 违约"
else
    echo "SKIP deedjs            没找到 js/game_pure.js 或 node"
fi

# 3. Python 层：三语种同一批真 bug 的镜像
out=$("$PY" deedpy.py fuzz --file py_demo --samples "$([ "$QUICK" = "1" ] && echo 60 || echo 300)" 2>&1)
ok=$(printf '%s' "$out" | grep -cE 'DEEDPY FUZZ: PASS')
printf '%-4s %-16s %s\n' "$([ "$ok" -ge 1 ] && echo OK || echo BAD)" python "$([ "$ok" -ge 1 ] && echo 'py_demo 全绿' || echo '未通过')"
[ "$ok" -ge 1 ] || bad "Python 层：py_demo 未全绿"

# 4. 文档漂移：信任表 / 契约清单是生成物，和代码不一致就必须报
for pair in "TRUST_tankdemo.md:gate" "CONTRACTS_tankdemo.md:export"; do
    f=${pair%%:*}; kind=${pair##*:}
    [ -f "$f" ] || continue
    if [ "$kind" = "export" ]; then
        out=$("$DEED" export --crate tankdemo --md "$f" --check 2>&1)
    else
        out=$("$DEED" gate --crate tankdemo --samples 300 --md "$f" --check 2>&1)
    fi
    ok=$(printf '%s' "$out" | grep -c '与代码一致')
    printf '%-4s %-16s %s\n' "$([ "$ok" -ge 1 ] && echo OK || echo BAD)" doc-drift "$f"
    [ "$ok" -ge 1 ] || bad "内容漂移：$f 与代码不一致"
done

# 5. 跨语种关键口径（这是本脚本真正想守的三条，不是可选项）
#    ① 有契约却抽不到 → 判红（Rust）
#    ② 没契约的够不着 → 只报原因
#    ③ 表头「可达」= JSON reachable（两套判定会漂，2026-12-26 真漂过一次）
probe=$(mktemp -d)
mkdir -p "$probe/src"
cat > "$probe/Cargo.toml" <<EOF
[package]
name = "unreach_probe"
version = "0.1.0"
edition = "2021"

[dependencies]
deed-macros = { path = "$(pwd)/deed-macros" }
EOF
cat > "$probe/src/lib.rs" <<'EOF'
use deed_macros::contract;

pub struct Vec2 { pub x: i32 }

impl Vec2 {
    // 故意不叫 new：叫 new 且参数在射程内时，scale 会真的被抽样（带参构造），
    // 这个夹具就演不成「够不着」了。两个脚本里的夹具必须同款。
    pub fn from_x(x: i32) -> Vec2 { Vec2 { x } }
    #[contract(ensures = "result == self.x * x")]
    pub fn scale(&self, x: i32) -> i32 { self.x * x }
    pub fn quiet(&self) -> i32 { self.x }
}

#[contract(ensures = "result == a + b")]
pub fn add(a: i32, b: i32) -> i32 { a + b }
EOF
out=$("$DEED" scan --crate "$probe" 2>&1)
ok=$(printf '%s' "$out" | grep -c '抽不到：实例方法')
printf '%-4s %-16s %s\n' "$([ "$ok" -ge 1 ] && echo OK || echo BAD)" reach "$([ "$ok" -ge 1 ] && echo '实例方法原因上表' || echo '没写原因')"
[ "$ok" -ge 1 ] || bad "够不着：scan 没写原因"

out=$("$DEED" gate --crate "$probe" --samples 20 2>&1); code=$?
ok=$(printf '%s' "$out" | grep -c 'unproven ✗ pub scale')
printf '%-4s %-16s %s\n' "$([ "$code" -eq 1 ] && [ "$ok" -ge 1 ] && echo OK || echo BAD)" reach-gate "$([ "$ok" -ge 1 ] && echo '有契约却抽不到 → 判红' || echo '没判红')"
{ [ "$code" -eq 1 ] && [ "$ok" -ge 1 ]; } || bad "够不着：有契约却抽不到没判红（exit $code）"

head=$(printf '%s' "$out" | grep -oE '可达 [0-9]+/[0-9]+' | head -1 | grep -oE '[0-9]+' | head -1)
j=$("$DEED" scan --crate "$probe" --json 2>&1 | grep -oE '"reachable":[0-9]+' | grep -oE '[0-9]+')
printf '%-4s %-16s %s\n' "$([ "${head:-x}" = "${j:-y}" ] && echo OK || echo BAD)" reach-one "$([ "${head:-x}" = "${j:-y}" ] && echo "表头 $head = JSON $j" || echo "表头 ${head:-?} ≠ JSON ${j:-?}")"
[ "${head:-x}" = "${j:-y}" ] || bad "可达口径两套判定（表头 ${head:-?} / JSON ${j:-?}）"
rm -rf "$probe"

# ---- smoke：把自己当成陌生人走一遍（装的是本地二进制，快） -------------------
# 为什么放在这里：上面每一项都在「我们自己家」里跑——自家 workspace、自家 path 依赖、
# 自家编好的 target/。陌生人拿到的是 crates.io 上的包和空目录，坏的往往正是这条缝。
# 这条闸有过战功：mutate 在自带 `[workspace]` 的 crate 上跑不起来，只能靠它撞出来。
smoke_out=$(./smoke.sh 2>&1); smoke_code=$?
printf '%-4s %-16s %s\n' "$([ "$smoke_code" -eq 0 ] && echo OK || echo BAD)" smoke "$([ "$smoke_code" -eq 0 ] && echo "$(printf '%s' "$smoke_out" | grep -oE '整程 [0-9]+ s')" || echo '陌生人路线断了')"
[ "$smoke_code" -eq 0 ] || { bad "smoke：陌生人从零到结论这条路断了"; printf '%s\n' "$smoke_out" | grep -E '^(FAIL|   )' | head -8; }

total=$(( $(date +%s) - start ))
echo ""
echo "总耗时 ${total}s"
echo "注意：check_*.ps1 的细粒度断言（几十项）未在本脚本内覆盖，需 pwsh 环境。"
if [ "$fails" -gt 0 ]; then
    echo ""
    echo "不符合预期："
    echo "$fails 项（见上）"
    exit 1
fi
echo "全部符合预期"
exit 0
