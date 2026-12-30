# 统一编码：GBK/UTF-8 混用会让中文断言静默失配（曾导致整片 check 假红）
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
# 源码契约引擎（deedjs sites）的自检 —— 六种情况逐个真跑，断言退出码
#
# 为什么要这一层：一个"永远 PASS"的检查器，和没有检查器长得一模一样。
# 这里每一种错误用法都必须给出**它该有的**退出码，不能糊成 0。
#
#   0  通过
#   1  契约不成立 / 取数失败（0 处、多处）/ 找不到结构
#   2  用法或 spec 本身写错（语法、白名单之外的东西、空 spec）
#
# 退出码：0 六项都符合 / 1 有不符合

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$tmp = Join-Path ([System.IO.Path]::GetTempPath()) "deed_sites_self_$PID"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

$cases = @()

# 1 好夹具 → 0
$cases += @{ Name = '修好的夹具'; Want = 0; Args = @('sites', '--file', 'js\fixtures\tank_good.html', '--spec', 'js\tank.deedn') }

# 2 坏夹具 → 1（三条缺陷必须报出来）
$cases += @{ Name = '修前的夹具'; Want = 1; Args = @('sites', '--file', 'js\fixtures\tank_bad.html', '--spec', 'js\tank.deedn') }

# 3 正则命中 0 处 → 1（源码结构变了，不能算通过）
$s = Join-Path $tmp 'zero.spec'
@'
site ghost : THIS_PATTERN_DOES_NOT_EXIST_([0-9.]+)
assert ghost == 1
'@ | Set-Content -LiteralPath $s -Encoding utf8
$cases += @{ Name = 'pattern 命中 0 处'; Want = 1; Args = @('sites', '--file', 'js\fixtures\tank_good.html', '--spec', $s) }

# 4 正则命中多处 → 1（不知道该信哪一处）
$s = Join-Path $tmp 'many.spec'
@'
site many : < ([0-9.]+)
assert many > 0
'@ | Set-Content -LiteralPath $s -Encoding utf8
$cases += @{ Name = 'pattern 命中多处'; Want = 1; Args = @('sites', '--file', 'js\fixtures\tank_good.html', '--spec', $s) }

# 5 spec 语法错 → 2
$s = Join-Path $tmp 'syntax.spec'
@'
site x = 2.1
assert x == 2.1
'@ | Set-Content -LiteralPath $s -Encoding utf8
$cases += @{ Name = 'spec 语法错'; Want = 2; Args = @('sites', '--file', 'js\fixtures\tank_good.html', '--spec', $s) }

# 6 判定里出现白名单之外的东西（这里是下标访问）→ 2，不许当表达式执行
$s = Join-Path $tmp 'escape.spec'
@'
site a : < ([0-9.]+)
assert a[0] == 2.1
'@ | Set-Content -LiteralPath $s -Encoding utf8
$cases += @{ Name = '判定越界（下标/属性）'; Want = 2; Args = @('sites', '--file', 'js\fixtures\tank_good.html', '--spec', $s) }

# 7 只有 site 没有 assert → 2（取数却不判定等于没查）
$s = Join-Path $tmp 'norule.spec'
@'
site a : < ([0-9.]+)
'@ | Set-Content -LiteralPath $s -Encoding utf8
$cases += @{ Name = '取数但不判定'; Want = 2; Args = @('sites', '--file', 'js\fixtures\tank_good.html', '--spec', $s) }

$bad = 0
foreach ($c in $cases) {
    & python deedjs.py @($c.Args) *> $null
    $got = $LASTEXITCODE
    $ok = ($got -eq $c.Want)
    if (-not $ok) { $bad++ }
    "{0} {1,-24} 期望 {2}  实际 {3}" -f $(if ($ok) { 'OK  ' } else { 'BAD ' }), $c.Name, $c.Want, $got
}
# 8 经 deedpy 透传调用时，抬头必须标明入口（否则读者以为敲错了语种）
#   这条不校验退出码，校验的是"谁在说话"——一个混在 Python 门禁里的 DEEDJS 抬头，
#   会让人以为 Python 侧的 sites 是另一套实现。
$out = & python deedpy.py sites --file js\fixtures\tank_good.html --spec js\tank.deedn 2>&1 | Out-String
$ok8 = ($LASTEXITCODE -eq 0) -and ($out -match '经 deedpy sites 调用')
$tag = if ($out -match '经 .+ 调用') { $matches[0] } else { '无' }
"$($(if ($ok8) { 'OK  ' } else { 'BAD ' })) 透传抬头标明入口         期望 经 deedpy sites 调用  实际 $tag"
if (-not $ok8) { $bad++ }

Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue

if ($bad -gt 0) {
    "源码契约引擎：$bad 项退出码与预期不一致"
    exit 1
}
"源码契约引擎：八项全部符合"
exit 0

