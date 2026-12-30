# check_backlog.ps1 —— 补契约清单（contract_backlog）的自检
#
# 这份脚本只回答一个问题：清单**指的方向对不对**。
# 它最容易犯两种错，都会让人白干一天：
#   1. 把「抽样器够不着」的函数排到前面 —— 写了也不会被验，等于写给空气
#   2. 把「已经有契约」的函数排进去 —— 那不是待办，是已完成
# Python 侧另有一条最关键的：**认得出「值域契约只是护栏」的那个真实样本**（hls.py），
# 否则这份清单会怂恿人给每个函数都写一条域约束然后自我感觉良好。
#
# JS 侧没有 ast，只能按文本给信号，所以断言只钉「它确实认出了那个软光混合」——
# 认不出来就少给分，这是设计，不是 bug。
#
# 用法：.\check_backlog.ps1
# 退出码：0 全部符合 / 1 有不符合

param([switch]$Show)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$tool = Join-Path $root 'contract_backlog.py'
$env:PYTHONIOENCODING = 'utf-8'
$tmp = Join-Path $env:TEMP ("deed_backlog_" + [guid]::NewGuid().ToString('N').Substring(0, 8))

$cases = New-Object System.Collections.ArrayList
function Add-Case($name, $ok, $detail) {
    [void]$cases.Add(@{ name = $name; ok = $ok; detail = $detail })
}

function Run-Backlog($argList) {
    $out = & python $tool @argList 2>&1 | Out-String
    return @{ Code = $LASTEXITCODE; Out = $out }
}

try {
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null

    # ---------------------------------------------------------------- JS：真实样本
    $r = Run-Backlog @('--file', (Join-Path $root 'js'), '--top', '5')
    Add-Case 'JS 目录能扫出函数，不是空手而归' `
        (($r.Code -eq 0) -and ($r.Out -match '顶层同步函数 18 个')) `
        "抬头：$(($r.Out -split "`n") | Where-Object { $_ -match '顶层同步函数' } | Select-Object -First 1)"

    Add-Case '认得出软光混合（参数与字面量比大小），并排到前面' `
        ($r.Out -match 'softLight') `
        "首条：$(($r.Out -split "`n") | Where-Object { $_ -match 'softLight' } | Select-Object -First 1)"

    Add-Case 'JS 侧明确说清「跑得动」的口径（@param 类型注解）' `
        ($r.Out -match '抽样器够得着') `
        "统计行：$(($r.Out -split "`n") | Where-Object { $_ -match '值得先写' } | Select-Object -First 1)"

    # ---------------------------------------------------------------- --lang js 撞上纯 Python 目录
    $r = Run-Backlog @('--file', (Join-Path $root 'backlog_demo'), '--lang', 'js')
    Add-Case '纯 Python 目录按 --lang js 扫：如实说沒有，不许静默给空表' `
        (($r.Code -eq 1) -and ($r.Out -match '没有可扫的')) `
        "exit $($r.Code)｜$($r.Out.Trim() -split "`n" | Select-Object -First 1)"

    # ---------------------------------------------------------------- Python：已写契约的不进清单
    $r = Run-Backlog @('--file', (Join-Path $root 'backlog_demo'), '--all')
    Add-Case 'Python 侧 --all 会列出已有契约的函数（2 个）' `
        (($r.Code -eq 0) -and ($r.Out -match 'hls_lightness')) `
        "抬头：$(($r.Out -split "`n") | Where-Object { $_ -match '顶层同步函数' } | Select-Object -First 1)"

    $r = Run-Backlog @('--file', (Join-Path $root 'backlog_demo'))
    Add-Case 'Python 默认口径下，已写契约的不进待办清单' `
        (($r.Code -eq 0) -and ($r.Out -match '待补 0') -and ($r.Out -notmatch '1\. \[.*hls_lightness')) `
        "抬头：$(($r.Out -split "`n") | Where-Object { $_ -match '待补' } | Select-Object -First 1)"

    # ---------------------------------------------------------------- 方法要扣分，且说明原因
    $srcdir = Join-Path $tmp 'cls'
    New-Item -ItemType Directory -Force -Path $srcdir | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $srcdir 'box.py'), @'
class Box:
    def __init__(self, w):
        self.w = w

    def scaled(self, k):
        if k < 0:
            return 0.0
        return self.w * k
'@, (New-Object System.Text.UTF8Encoding $false))
    $r = Run-Backlog @('--file', $srcdir, '--all')
    Add-Case '方法被「顶层」口径挡在外面（不会因为写了方法就多出一条待办）' `
        (($r.Code -eq 1) -or ($r.Out -notmatch 'scaled')) `
        "exit $($r.Code)｜$($r.Out.Trim() -replace "`r?`n", ' / ')"

    # ---------------------------------------------------------------- --md 能出可贴的表
    $md = Join-Path $tmp 'list.md'
    $r = Run-Backlog @('--file', (Join-Path $root 'js'), '--top', '3', '--md', $md)
    $mdText = ''
    if (Test-Path $md) { $mdText = [System.IO.File]::ReadAllText($md) }
    Add-Case '--md 出的清单带表头与条目（能直接贴 issue）' `
        (($r.Code -eq 0) -and ($mdText -match '\| # \| 分数 \| 位置 \| 函数 \|') -and ($mdText -match 'softLight')) `
        "首行：$(($mdText -split "`n") | Select-Object -First 1)"

    # ---------------------------------------------------------------- 输出
    $bad = @($cases | Where-Object { -not $_.ok })
    foreach ($c in $cases) {
        if ($c.ok) { Write-Host ("OK    " + $c.name) }
        else { Write-Host ("FAIL  " + $c.name + "   <- " + $c.detail) -ForegroundColor Red }
        if ($Show -or -not $c.ok) { Write-Host ("      " + $c.detail) }
    }
    if ($bad.Count -eq 0) {
        Write-Host ""
        Write-Host ("补契约清单：" + $cases.Count + " 项全部符合")
    } else {
        Write-Host ""
        Write-Host ("补契约清单：" + $bad.Count + "/" + $cases.Count + " 项不符合") -ForegroundColor Red
    }
}
finally {
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
}

if (@($cases | Where-Object { -not $_.ok }).Count -gt 0) { exit 1 } else { exit 0 }
