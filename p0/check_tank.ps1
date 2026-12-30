# 直审一个真实的大文件（不进 run_gates）
#
# run_gates 里的 sites-self 用的是仓库内的最小夹具，所以在任何机器上都能跑；
# 这一支是对着一个**仓库外的真实文件**跑同一套契约，并可额外做反向验证：
# 同一份 spec 打在"修之前"的备份上必须 FAIL —— 两边都不成立才叫没牙。
#
#   .\check_tank.ps1 -Game <你的文件>                 只跑正向
#   .\check_tank.ps1 -Game <新文件> -Before <旧备份>   正向 + 反向验证
#
# 退出码：0 符合 / 1 有不符合 / 2 文件不在

param(
    [Parameter(Mandatory = $true)][string]$Game,
    [string]$Before = ''
)
# 统一编码：GBK/UTF-8 混用会让中文断言静默失配（曾导致整片 check 假红）
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

if (-not (Test-Path -LiteralPath $Game)) {
    "找不到游戏文件：$Game"
    exit 2
}

$spec = 'js\tank.deedn'
$fails = @()

# 方向一：当前游戏文件必须全部成立
$sw = [Diagnostics.Stopwatch]::StartNew()
$out = & python deedjs.py sites --file $Game --spec $spec 2>&1 | Out-String
$v = $LASTEXITCODE
$sw.Stop()
$n = if ($out -match 'SITES:\s*PASS\s+(\d+) 条') { $matches[1] } else { '?' }
"{0} {1,-14} {2,-6} {3,5}ms  {4} 条契约" -f $(if ($v -eq 0) { 'OK  ' } else { 'BAD ' }), '当前游戏', $(if ($v -eq 0) { 'PASS' } else { 'FAIL' }), [int]$sw.Elapsed.TotalMilliseconds, $n
if ($v -ne 0) { $fails += "当前游戏文件没通过源码契约（exit $v）"; $out.Trim().Split("`n") | Select-Object -Last 6 }

# 方向二：修之前的备份必须 FAIL（否则说明契约是空转的）
if (Test-Path -LiteralPath $Before) {
    $out2 = & python deedjs.py sites --file $Before --spec $spec 2>&1 | Out-String
    $v2 = $LASTEXITCODE
    $why = ($out2 -split "`n" | Where-Object { $_ -match 'SITES: FAIL' } | Select-Object -First 1)
    "{0} {1,-14} {2,-6}  {3}" -f $(if ($v2 -eq 1) { 'OK  ' } else { 'BAD ' }), '修前备份', $(if ($v2 -eq 1) { 'FAIL' } else { "exit $v2" }), $why.Trim()
    if ($v2 -ne 1) { $fails += "修之前的备份没有 FAIL —— 契约对缺陷无感，等于空转" }
} elseif ($Before) {
    "SKIP 修前备份      找不到 $Before（无法做反向验证）"
    $fails += "指定的修前备份不存在，反向验证没做"
} else {
    "SKIP 修前备份      未提供 -Before（只跑了正向）"
}

""
if ($fails.Count -gt 0) {
    "不符合预期："
    $fails | ForEach-Object { "  - $_" }
    exit 1
}
if ($Before) { "两个方向都符合：当前文件 PASS，修前文件 FAIL" } else { "正向通过：当前文件 PASS（未做反向验证）" }
exit 0

