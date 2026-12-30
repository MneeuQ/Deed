# check_ledger.ps1 —— sites 台账通道（豁免 / 增量）的退出码与语义自检
#
# 为什么要有这个脚本：豁免和增量是「把门禁接进别人仓库」的两把钥匙，
# 它们一旦静默失效（比如基线悄悄错配、豁免悄悄过期还算数），门禁就变成装饰。
# 所以七种情形逐个断言退出码 + 关键标记，全部在临时目录里现造现测，不依赖工作区状态。
#
# 用法：.\\check_ledger.ps1        全跑
#       .\\check_ledger.ps1 -Show  失败时把完整输出也打出来

param([switch]$Show)

# 统一编码：GBK/UTF-8 混用会让中文断言静默失配（曾导致整片 check 假红）
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py   = Join-Path $root 'deedjs.py'
$tmp  = Join-Path $env:TEMP ("deed_ledger_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$utf8 = New-Object System.Text.UTF8Encoding $false

function Write-Text($path, $text) {
    $dir = Split-Path -Parent $path
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    [System.IO.File]::WriteAllText($path, $text, $utf8)
}

function Run-Sites([string[]]$argv) {
    $out = & python $py sites @argv 2>&1 | Out-String
    return @{ out = $out; code = $LASTEXITCODE }
}

$cases = New-Object System.Collections.ArrayList
function Check($name, $expectCode, $expectText, $r) {
    $problems = @()
    if ($r.code -ne $expectCode) { $problems += "退出码 $($r.code)≠$expectCode" }
    foreach ($t in $expectText) {
        if ($r.out -notmatch [regex]::Escape($t)) { $problems += "输出缺「$t」" }
    }
    $ok = ($problems.Count -eq 0)
    [void]$cases.Add(@{ name = $name; ok = $ok; detail = ($problems -join '；'); out = $r.out })
}

try {
    # ---------------- 夹具：3 个合规/违规文件 + 一份 spec
    Write-Text "$tmp\a\Order.java"  "class Order { void f(java.math.BigDecimal t){ t.setScale(2, java.math.RoundingMode.HALF_UP); } }"
    Write-Text "$tmp\b\Refund.java" "class Refund { void f(java.math.BigDecimal t){ t.setScale(2); } }"
    Write-Text "$tmp\c\Settle.java" "class Settle { void f(java.math.BigDecimal t){ t.setScale(1, java.math.RoundingMode.HALF_UP); } }"
    $spec = @"
each scale_no_round : setScale\(\s*(\d+)\s*\)\s*;
each scale_any      : setScale\(\s*(\d+)

assert count(scale_no_round) == 0
forall v in @scale_any : v <= 2
"@
    Write-Text "$tmp\demo.deedn" $spec
    $base = "$tmp\demo.base.json"
    $wv   = "$tmp\waivers.json"

    # 1 全量：b/Refund 这一处无舍入 → 必须红
    Check '全量：存量违规必须红' 1 @('SITES: FAIL') (Run-Sites @('--file', $tmp, '--spec', "$tmp\demo.deedn"))

    # 2 豁免：同一处登记为已知，转为绿，且要点出豁免了几处
    Write-Text $wv '{"version":1,"waivers":[{"rule":"scale_no_round","file":"b/Refund.java","match":"setScale(2)","reason":"排期修","until":"2099-12-31"}]}'
    Check '豁免：登记后转绿并计入台账' 0 @('SITES: PASS', '豁免 1 处') (Run-Sites @('--file', $tmp, '--spec', "$tmp\demo.deedn", '--waive', $wv))

    # 3 录基线：接受现状，退出码必须是 0（否则 CI 首次接入就卡死）
    $r3 = Run-Sites @('--file', $tmp, '--spec', "$tmp\demo.deedn", '--write-base', $base)
    Check '录基线：接受现状且退出 0' 0 @('SITES: BASE') $r3
    if (-not (Test-Path $base)) { [void]$cases.Add(@{ name='录基线：文件确实落盘'; ok=$false; detail='基线文件没生成'; out='' }) }
    else { [void]$cases.Add(@{ name='录基线：文件确实落盘'; ok=$true; detail=''; out='' }) }

    # 4 增量无改动：存量放行、聚合判定 SKIP，不能假通过也不能吵
    Check '增量：无改动不吵（存量放行）' 0 @('SITES: PASS', '存量', 'SKIP') (Run-Sites @('--file', $tmp, '--spec', "$tmp\demo.deedn", '--base', $base))

    # 5 增量有新增：新引入的一处 4 位小数必须被拦住
    Write-Text "$tmp\d\Tax.java" "class Tax { void f(java.math.BigDecimal t){ t.setScale(4); } }"
    Check '增量：新增违规必须红' 1 @('SITES: FAIL', '新增 1', '反例 v=4') (Run-Sites @('--file', $tmp, '--spec', "$tmp\demo.deedn", '--base', $base))

    # 6 基线错配：spec 改过就不能拿旧基线判「新增」
    Write-Text "$tmp\demo_v2.deedn" ($spec -replace 'v <= 2', 'v <= 3')
    Check '基线：spec 变了必须拒绝' 2 @('另一份 spec') (Run-Sites @('--file', $tmp, '--spec', "$tmp\demo_v2.deedn", '--base', $base))

    # 7 过期豁免：必须自动失效，并说明原因
    Write-Text "$tmp\wv_expired.json" '{"version":1,"waivers":[{"rule":"scale_no_round","file":"b/Refund.java","until":"2020-01-01"}]}'
    Check '豁免：到期自动失效' 1 @('到期', 'SITES: FAIL') (Run-Sites @('--file', $tmp, '--spec', "$tmp\demo.deedn", '--waive', "$tmp\wv_expired.json"))
}
finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}

$fail = 0
foreach ($c in $cases) {
    if ($c.ok) {
        "OK   {0}" -f $c.name
    } else {
        $fail++
        "FAIL {0}   ← {1}" -f $c.name, $c.detail
        if ($Show -and $c.out) { $c.out.TrimEnd() -split "`n" | ForEach-Object { "       | $_" } }
    }
}
""
if ($fail -eq 0) {
    "台账通道：{0} 项全部符合" -f $cases.Count
    exit 0
}
"台账通道：{0}/{1} 项不符合" -f $fail, $cases.Count
exit 1

