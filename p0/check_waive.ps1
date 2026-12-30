# check_waive.ps1 —— Rust 门禁豁免（--waive）的五项断言
#
# 豁免最容易坏在「两种说法不一致」：退出码说 PASS，屏幕上还写着 GATE: FAIL。
# 读日志的人第一反应是「豁免没生效」，第二轮就把豁免删了——门禁就废了。
# 所以这里逐项断言：退出码、屏幕上的 GATE 行、到期提示、僵尸条目提示、配置错退出码。
#
# 用 silence_guard 当靶子：它本来就该 FAIL（参数类型在抽样器射程外），是现成的 unproven。
#
# 用法：.\check_waive.ps1 [-Show]

param([switch]$Show)

# 统一编码：GBK/UTF-8 混用会让中文断言静默失配（曾导致整片 check 假红）
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$deed = Join-Path $root 'deed.cmd'
$tmp  = Join-Path $env:TEMP ("deed_waive_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$utf8 = New-Object System.Text.UTF8Encoding $false
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

function Write-Text($path, $text) { [System.IO.File]::WriteAllText($path, $text, $utf8) }

$cases = New-Object System.Collections.ArrayList
function Check($name, $expectCode, $expectText, $r) {
    $problems = @()
    if ($r.code -ne $expectCode) { $problems += "退出码 $($r.code)≠$expectCode" }
    foreach ($t in $expectText) {
        if ($r.out -notmatch [regex]::Escape($t)) { $problems += "输出缺「$t」" }
    }
    [void]$cases.Add(@{ name = $name; ok = ($problems.Count -eq 0); detail = ($problems -join '；'); out = $r.out })
}

function Run-Gate([string[]]$argv) {
    $out = & $deed gate --crate silence_guard --samples 50 @argv 2>&1 | Out-String
    return @{ out = $out; code = $LASTEXITCODE }
}

try {
    Push-Location $root

    # 1 基线：没有豁免就该红
    Check '无豁免：仍然必须红' 1 @('GATE: FAIL') (Run-Gate @())

    # 2 有效豁免：转绿，且屏幕上要写明「已认领」——不能出现 PASS 与 FAIL 并存
    Write-Text "$tmp\ok.txt" "# 已知：抽样器还不认识这个参数类型`nunsamplable | 2099-12-31 | 抽样器射程外，排期补域"
    $r2 = Run-Gate @('--waive', "$tmp\ok.txt")
    Check '有效豁免：退出 0 且屏幕写「已认领」' 0 @('GATE: PASS（其中 1 处违约已认领豁免）', 'WAIVED: 1 处') $r2
    if ($r2.out -match 'GATE: FAIL') {
        [void]$cases.Add(@{ name = '有效豁免：屏幕不得同时出现 GATE: FAIL'; ok = $false; detail = '退出码与屏幕自相矛盾'; out = '' })
    } else {
        [void]$cases.Add(@{ name = '有效豁免：屏幕不得同时出现 GATE: FAIL'; ok = $true; detail = ''; out = '' })
    }

    # 3 过期：自动失效，并说清为什么
    Write-Text "$tmp\expired.txt" "unsamplable | 2020-01-01 | 早该还了"
    Check '过期豁免：自动失效并提示' 1 @('已到期', 'GATE: FAIL') (Run-Gate @('--waive', "$tmp\expired.txt"))

    # 4 僵尸条目：没命中任何违约的点名（防豁免清单只增不减）
    Write-Text "$tmp\stale.txt" "no_such_fn | 2099-12-31 | 写错了"
    Check '僵尸豁免：点名建议删除' 1 @('没命中任何违约') (Run-Gate @('--waive', "$tmp\stale.txt"))

    # 5 配置错（文件不存在）与代码错要分开：exit 2
    Check '清单缺失：配置错退出 2' 2 @('豁免清单读不了') (Run-Gate @('--waive', "$tmp\missing.txt"))
}
finally {
    Pop-Location
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}

$fail = 0
foreach ($c in $cases) {
    if ($c.ok) { "OK   {0}" -f $c.name }
    else {
        $fail++
        "FAIL {0}   ← {1}" -f $c.name, $c.detail
        if ($Show -and $c.out) { $c.out.TrimEnd() -split "`n" | Select-Object -Last 12 | ForEach-Object { "       | $_" } }
    }
}
""
if ($fail -eq 0) { "Rust 豁免：{0} 项全部符合" -f $cases.Count; exit 0 }
"Rust 豁免：{0}/{1} 项不符合" -f $fail, $cases.Count
exit 1

