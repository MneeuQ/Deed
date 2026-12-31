#!/usr/bin/env bash
# smoke.sh —— 「5 分钟跑通」的可执行定义。
#
# 为什么需要它：gate 在本仓库上绿，说明不了多少事。本仓库有自己的 workspace、
# 自己的 path 依赖、自己编好的 target/。陌生人拿到的是 crates.io 上的包、一个空
# 目录、没有任何 .cargo 配置。两者之间最容易坏的东西，恰好是本源最不会碰到的东西。
#
# 这条脚本只走外面那一套：
#   装（可选）→ 建 crate → scan → gate → gate --json → mutate
# 每一步都断言「拿到结论」，并给整程计时；超过 300 秒就红。
#
# 用法：
#   ./smoke.sh                 用本仓库的 release 二进制（快，适合每次改完都跑）
#   ./smoke.sh --from-crates   真的从 crates.io 装一遍（发版前跑，验发布包）
#   ./smoke.sh --keep          保留临时目录，便于事后翻看
#
# 依赖：cargo 在 PATH 上。--from-crates 还需要网络。
set -uo pipefail

FROM_CRATES=0
KEEP=0
for a in "$@"; do
    case "$a" in
        --from-crates) FROM_CRATES=1 ;;
        --keep) KEEP=1 ;;
        *) echo "未知参数：$a" >&2; exit 2 ;;
    esac
done

HERE="$(cd "$(dirname "$0")" && pwd)"
BUDGET=300
START=$(date +%s)
FAILS=0

say() { printf '%s\n' "$*"; }
ok() { printf 'OK    %s\n' "$*"; }
bad() { printf 'FAIL  %s\n' "$*"; FAILS=$((FAILS + 1)); }
elapsed() { echo $(( $(date +%s) - START )); }

TMP=$(mktemp -d)
cleanup() {
    [ "$KEEP" -eq 1 ] && say "临时目录保留在 $TMP" || rm -rf "$TMP"
}
trap cleanup EXIT

say "== 第 2 期验收：陌生人从零到结论 =="

# ---- 1. 拿到一个 deed 二进制 ------------------------------------------------
if [ "$FROM_CRATES" -eq 1 ]; then
    ROOT="$TMP/bin"
    T0=$(date +%s)
    if cargo install deed-cli --root "$ROOT" >"$TMP/install.log" 2>&1; then
        ok "从 crates.io 装完（$(( $(date +%s) - T0 ))s）"
    else
        bad "从 crates.io 装不上，见 $TMP/install.log"
        tail -20 "$TMP/install.log"
        exit 1
    fi
    DEED="$ROOT/bin/deed"
    MACROS_VERSION=""
    MACROS_DEP="deed-macros"
else
    DEED="$HERE/target/release/deed"
    if [ ! -x "$DEED" ]; then
        cargo build --release -p deed-cli --manifest-path "$HERE/Cargo.toml" >/dev/null 2>&1 || {
            bad "本地二进制编不出来"; exit 1; }
    fi
    ok "用本仓库二进制：$DEED"
    # 本地模式仍走 crates.io 的 deed-macros：陌生人的 crate 不会用 path 依赖
    MACROS_DEP="deed-macros"
fi

# ---- 2. 建一个陌生 crate ----------------------------------------------------
CRATE="$TMP/mylib"
mkdir -p "$CRATE/src"
cat >"$CRATE/Cargo.toml" <<EOF
[package]
name = "mylib"
version = "0.1.0"
edition = "2021"

[dependencies]
$MACROS_DEP = "0.1"

[workspace]
EOF
cat >"$CRATE/src/lib.rs" <<'EOF'
use deed_macros::contract;

/// 正的：把值夹在 [lo, hi] 里。
#[contract(
    requires = "lo <= hi",
    ensures = "result >= lo",
    ensures = "result <= hi"
)]
pub fn clamp(x: f32, lo: f32, hi: f32) -> f32 {
    if x < lo { lo } else if x > hi { hi } else { x }
}

/// 反的：故意把上下界写反，契约必须咬住它。
#[contract(
    ensures = "result >= 0.0"
)]
pub fn abs_broken(v: f32) -> f32 {
    v
}
EOF
ok "crate 建好（2 个函数，1 正 1 反）"

cd "$CRATE"

# ---- 3. scan：不跑代码就给地形 ----------------------------------------------
OUT=$("$DEED" scan 2>&1)
CODE=$?
[ "$CODE" -eq 0 ] && ok "scan 退出 0" || bad "scan 退出 $CODE"
echo "$OUT" | grep -q "2 个函数" && ok "scan 认出 2 个函数" || bad "scan 函数数不对"
echo "$OUT" | grep -q "可达 2/2" && ok "scan 可达 2/2" || bad "scan 可达数不对"

# ---- 4. gate：跑测试 + 结论 -------------------------------------------------
T0=$(date +%s)
OUT=$(timeout 180 "$DEED" gate 2>&1)
CODE=$?
GATE_S=$(( $(date +%s) - T0 ))
echo "$OUT" | grep -q "GATE: FAIL" && ok "gate 判红（有违约，正确）$GATE_S s" || bad "gate 应该判红却绿了"
[ "$CODE" -eq 1 ] && ok "gate 退出 1" || bad "gate 退出 $CODE（应该是 1）"
echo "$OUT" | grep -q "abs_broken" && ok "违约明细点名了 abs_broken" || bad "违约明细没点名"

# ---- 5. --json：stdout 必须从第一个字符起就是 JSON ---------------------------
"$DEED" gate --json >"$TMP/gate.json" 2>"$TMP/gate.err"
head -c 1 "$TMP/gate.json" | grep -q '{' && ok "gate --json 的 stdout 是纯 JSON" || {
    bad "gate --json 的 stdout 前面挂着非 JSON"; head -3 "$TMP/gate.json"; }
python3 -c "import json,sys; d=json.load(open('$TMP/gate.json')); sys.exit(0 if d['gate']=='fail' else 1)" 2>/dev/null \
    && ok "JSON 能被解析且 gate=fail" || bad "JSON 解析不了或 gate 值不对"

# ---- 6. mutate：契约到底有没有牙齿 ------------------------------------------
T0=$(date +%s)
OUT=$(timeout 200 "$DEED" mutate --samples 2000 2>&1)
MUT_S=$(( $(date +%s) - T0 ))
echo "$OUT" | grep -q "MUTATE REPORT" && ok "mutate 出了报告表 $MUT_S s" || {
    bad "mutate 没出报告表"; echo "$OUT" | tail -5; }
echo "$OUT" | grep -q "没有产出结论" && bad "mutate 没有产出结论（基线没过？）" || true

# ---- 7. 整程预算 ------------------------------------------------------------
TOTAL=$(elapsed)
if [ "$TOTAL" -le "$BUDGET" ]; then
    ok "整程 $TOTAL s（预算 $BUDGET s）"
else
    bad "整程 $TOTAL s，超出 $BUDGET s 预算——「5 分钟跑通」已经名不副实"
fi

say "----------------------------------------"
if [ "$FAILS" -eq 0 ]; then
    say "SMOKE: OK（$TOTAL s）"
    exit 0
else
    say "SMOKE: FAIL（$FAILS 项）"
    exit 1
fi
