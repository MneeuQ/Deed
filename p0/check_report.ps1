# check_report.ps1 —— 项目级信任表（deedreport）的自检
#
# 信任表最容易犯的错不是"算错数"，而是"把没有证据的地方显示成绿的"：
#   1. 0 契约的文件不进表 —— 覆盖率被算成 100%，最该被看见的一行反而消失
#   2. 0 函数的层显示 PASS —— 那是"没东西可判"，不是"判过且通过"
#   3. 判定式自己跑不起来（NameError）被记成 tested —— 最坏的一种假绿：
#      它长得和"抽样过了、没违约"一模一样
# 这三条各有一条断言。另有 0 函数时 GATE 必须是 NONE、--py 只收目录、
# --json 的 gate 字段三种取值，一并断言。
#
# 用法：.\check_report.ps1
# 退出码：0 全部符合 / 1 有不符合

param([switch]$Show)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$rep = Join-Path $root 'deedreport.py'
$tmp = Join-Path $env:TEMP ("deed_report_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$utf8 = New-Object System.Text.UTF8Encoding $false
$env:PYTHONIOENCODING = 'utf-8'

# 夹具一律现造在临时目录：仓库里不留 .py 夹具，就没有"夹具被人改绿"这条路
function Write-Text($path, $text) {
    $dir = Split-Path -Parent $path
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    [System.IO.File]::WriteAllText($path, $text, $utf8)
}

$cases = New-Object System.Collections.ArrayList
function Add-Case($name, $ok, $detail) {
    [void]$cases.Add(@{ name = $name; ok = $ok; detail = $detail })
}

function Invoke-Rep($argList) {
    $out = & python $rep @argList 2>&1 | Out-String
    return @{ Code = $LASTEXITCODE; Out = $out }
}

try {
    # ---------------------------------------------------------------- 夹具
    # mix：一个有契约、一个完全没有 —— 后者必须出现在表里
    Write-Text "$tmp\mix\a.py" @'
# @requires x >= 0
# @ensures result >= 0
def half(x):
    return x / 2
'@
    Write-Text "$tmp\mix\b.py" @'
def plain(a, b):
    return a + b
'@

    # bad：契约成立不了
    Write-Text "$tmp\bad\bad.py" @'
# @ensures result >= x
def bad(x):
    return x - 100
'@

    # knack：契约里引用了不存在的名字，判定式一跑就炸
    Write-Text "$tmp\knack\k.py" @'
# @ensures result >= undefined_name
def k(x):
    return x
'@

    New-Item -ItemType Directory -Force -Path "$tmp\empty" | Out-Null

    # unreach：一个顶层无契约函数 + 一个「构造有副作用所以够不着」的类方法（带契约）。
    # 全量口径下是 1/3 = 33%（"半个仓库有承诺"），可达口径下是 0/1 = 0%
    # （"能被验的那一个，一条承诺都没写"）。两个数说的不是一件事，所以都要在。
    # __init__ 用 max() 是刻意的：右值里有 Call 就不许抽样构造（门禁不替用户跑副作用），
    # 于是这个类回到「够不着」——而带参纯赋值的类（needarg.py）是可构造的，两条路都得有人钉。
    Write-Text "$tmp\unreach\u.py" @'
def plain(a, b):
    return a + b


class Box:
    def __init__(self, w):
        self.w = max(w, 0)

    # @ensures result >= 0
    def scaled(self, k):
        return self.w * k
'@

    # ---------------------------------------------------------------- 断言
    $r = Invoke-Rep @('--py', "$tmp\mix")
    Add-Case '0 契约的模块也进表（覆盖率不被算成 100%）' `
        (($r.Code -eq 0) -and $r.Out.Contains('2 个函数') -and `
         ($r.Out -match '有契约\s+50%') -and $r.Out.Contains('1 个函数没有任何契约')) `
        "退出码 $($r.Code)｜$((($r.Out -split "`n") | Where-Object { $_ -match '有契约|没有任何契约' }) -join ' / ')"

    Add-Case '浅表口径不冒充结论（GATE: UNKNOWN 而不是 PASS）' `
        ($r.Out.Contains('GATE: UNKNOWN') -and -not $r.Out.Contains('GATE: PASS')) `
        '浅表输出里出现了 PASS 或没有 UNKNOWN'

    $r = Invoke-Rep @('--py', "$tmp\bad", '--deep', '--samples', '30')
    Add-Case '深度：违约进表并判红（exit 1，点名函数与条数）' `
        (($r.Code -eq 1) -and $r.Out.Contains('GATE: FAIL') -and `
         $r.Out.Contains('bad') -and ($r.Out -match '违约 \d+ 例')) `
        "退出码 $($r.Code)｜$((($r.Out -split "`n") | Where-Object { $_ -match '✗|GATE' }) -join ' / ')"

    $r = Invoke-Rep @('--py', "$tmp\knack", '--deep', '--samples', '30')
    Add-Case '判定式跑不起来不算 tested（记 unproven 并判红）' `
        (($r.Code -eq 1) -and $r.Out.Contains('GATE: FAIL') -and `
         $r.Out.Contains('判定式跑不起来') -and -not $r.Out.Contains('未违约')) `
        "退出码 $($r.Code)｜$((($r.Out -split "`n") | Where-Object { $_ -match '✗|GATE|未违约' }) -join ' / ')"

    $r = Invoke-Rep @('--py', "$tmp\empty", '--deep')
    Add-Case '0 函数的层显示 NONE（不是 PASS）' `
        (($r.Code -eq 0) -and $r.Out.Contains('GATE: NONE') -and $r.Out.Contains('→ NONE') -and `
         -not $r.Out.Contains('GATE: PASS')) `
        "退出码 $($r.Code)｜$((($r.Out -split "`n") | Where-Object { $_ -match 'NONE|PASS' }) -join ' / ')"

    $r = Invoke-Rep @('--py', "$tmp\mix\a.py")
    Add-Case '--py 只收目录：传单文件要明确拒绝，不能静默 0 函数' `
        (($r.Code -ne 0) -and ($r.Out.Contains('要的是目录') -or $r.Out.Contains('目录'))) `
        "退出码 $($r.Code)｜$($r.Out.Trim())"

    $jp = Join-Path $tmp 'e.json'
    $r = Invoke-Rep @('--py', "$tmp\empty", '--deep', '--json', $jp)
    $ej = if (Test-Path $jp) { Get-Content $jp -Raw | ConvertFrom-Json } else { $null }
    Add-Case '--json：0 函数时 gate 是 none，不是 pass' `
        (($r.Code -eq 0) -and $ej -and ($ej.gate -eq 'none')) `
        "退出码 $($r.Code)｜gate=$($ej.gate)"

    $jp2 = Join-Path $tmp 'b.json'
    $r = Invoke-Rep @('--py', "$tmp\bad", '--deep', '--samples', '30', '--json', $jp2)
    $bj = if (Test-Path $jp2) { Get-Content $jp2 -Raw | ConvertFrom-Json } else { $null }
    Add-Case '--json：有未兑现时 gate 是 fail，且层内 unproven 计数对得上' `
        (($r.Code -eq 1) -and $bj -and ($bj.gate -eq 'fail') -and `
         ($bj.layers[0].counts.unproven -ge 1)) `
        "退出码 $($r.Code)｜gate=$($bj.gate)｜unproven=$($bj.layers[0].counts.unproven)"

    $r = Invoke-Rep @('--py', "$tmp\mix")
    Add-Case '表格抬头按实际层语言署名（Python）' `
        ($r.Out.Contains('Python') -and $r.Out.Contains('TRUST REPORT')) `
        "抬头：$(($r.Out -split "`n") | Where-Object { $_ -match 'TRUST REPORT' })"

    # ---------------------------------------------------------------- 可达性（reachable）
    #
    # 这一列守的是一件比覆盖率更重要的事：**「有契约」和「有契约且能被验」不是同一件事**。
    # 方法 / 嵌套 / async 写了契约，抽样器也碰不到；表上不标出来，读者会把它们当成已验证。
    Write-Text "$tmp\reach\top.py" @'
def top_ok(x):
    return x
'@
    Write-Text "$tmp\reach\deep.py" @'
class Box:
    def get(self, k):
        return k

    async def later(self, k):
        return k


def outer(a):
    def inner(b):
        return b
    return inner(a)
'@
    $r = Invoke-Rep @('--py', "$tmp\reach")
    $mReach = [regex]::Match($r.Out, '可达 (\d+)/(\d+)')
    $okN = if ($mReach.Success) { [int]$mReach.Groups[1].Value } else { -1 }
    $allN = if ($mReach.Success) { [int]$mReach.Groups[2].Value } else { -1 }
    # 夹具里 5 个 def：top_ok、outer 是顶层（可达）；Box.get 是方法且 Box 可无参构造（可达）；
    # Box.later 是 async（2026-12-26 深夜放行，驱动 asyncio.run 后可达）、outer.inner 是嵌套（不可达）
    # → 4/5
    Add-Case '可达列按 reachable 数：5 个里 4 个够得着（async 已放行）' `
        (($r.Code -eq 0) -and ($okN -eq 4) -and ($allN -eq 5)) `
        "可达 $okN/$allN｜$(($r.Out -split "`n") | Where-Object { $_ -match '可达' } | Select-Object -First 1)"

    Add-Case '够不着的那些要单独说一句，不许静静混进覆盖率' `
        ($r.Out -match '暂时够不着' -and $r.Out -match 'reachable=false') `
        "尾注：$(($r.Out -split "`n") | Where-Object { $_ -match '够不着' } | Select-Object -First 1)"

    # ---------------------------------------------------------------- 契约强度审计覆盖 Python
    #
    # 强度审计回答的是「契约是不是装饰」。它只覆盖 Rust/JS 时，Python 侧写了什么都是自说自话。
    # backlog_demo/hls.py 是现成的真实样本：值域契约拦得住越界、拦不住 `*6.0 → /6.0`，
    # 所以它必须被判成「偏松」，而不是「有牙齿」。
    $hlsDir = Join-Path $root 'backlog_demo'
    if (-not (Test-Path $hlsDir)) { throw "缺少夹具 backlog_demo" }
    $r = Invoke-Rep @('--audit', '--py', $hlsDir)
    Add-Case '强度审计覆盖 Python 层（抬头署名 + 函数真被判过）' `
        ($r.Out -match 'backlog_demo \(Python\)' -and $r.Out -match '_v') `
        "输出首行：$(($r.Out -split "`n") | Where-Object { $_ -match 'Python' } | Select-Object -First 1)"

    Add-Case '护栏级的值域契约被判「偏松」，不冒充有牙齿' `
        (($r.Out -match '偏松') -and ($r.Out -match 'hls_lightness')) `
        "偏松行：$(($r.Out -split "`n") | Where-Object { $_ -match 'hls_lightness' } | Select-Object -First 1)"

    # 规约级的契约不能同样被判偏松：py_demo 的 K1 只有一条 ensures，但 `preview != actual` 一改就红
    $pyDir = Join-Path $root 'py_demo'
    if (-not (Test-Path $pyDir)) { throw "缺少夹具 py_demo" }
    $r = Invoke-Rep @('--audit', '--py', $pyDir)
    Add-Case '规约级契约不被误判偏松（py_demo 的 K1 有牙齿）' `
        (($r.Out -match 'py_demo \(Python\)') -and ($r.Out -notmatch '⚠ k1_preview_is_sound')) `
        "K1 行：$(($r.Out -split "`n") | Where-Object { $_ -match 'k1_preview' } | Select-Object -First 1)"

    # ---------------------------------------------------------------- 两个覆盖率口径
    #
    # 全量口径把方法/嵌套/async 都算成"没写契约"，真实仓库的覆盖率因此永远上不去；
    # 可达口径只拿「抽得到的」当分母。两个数必须在同一张表上并存，且不能相等——
    # 相等就说明其中一个没起作用（这正是这一列最容易烂掉的方式）。
    $r = Invoke-Rep @('--py', "$tmp\unreach")
    Add-Case '两个覆盖率口径并存：全量 33%，可达口径 0%' `
        (($r.Out -match '有契约\s+33%（可达口径\s+0%）') -and ($r.Out -match '可达覆盖\s+0%')) `
        "抬头：$(($r.Out -split "`n") | Where-Object { $_ -match '有契约' } | Select-Object -First 1)"

    Add-Case '可达分母只数抽得到的（1/3，__init__ 与方法都不算）' `
        ($r.Out -match '可达 1/3') `
        "可达列：$(($r.Out -split "`n") | Where-Object { $_ -match '可达' } | Select-Object -First 1)"

    # 没有 reachable 字段的层（Rust/JS）不硬编一个"可达覆盖"出来
    $probe = & python -c "import sys; sys.path.insert(0,'.'); import deedreport; print(deedreport.coverage_reachable([{'requires':1,'ensures':0,'status':'assumed'}]))" 2>&1 | Out-String
    Add-Case '没有 reachable 字段就返回 None（不硬编数字）' `
        ($probe.Trim() -eq 'None') `
        "返回值 $($probe.Trim())"
}
finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}

$fail = 0
foreach ($c in $cases) {
    if ($c.ok) { "OK   {0}" -f $c.name }
    else { $fail++; "FAIL {0}   <- {1}" -f $c.name, $c.detail }
}
""
if ($fail -eq 0) { "信任表：{0} 项全部符合" -f $cases.Count; exit 0 }
"信任表：{0}/{1} 项不符合" -f $fail, $cases.Count
exit 1
