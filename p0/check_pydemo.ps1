# check_pydemo.ps1 —— Python 镜像（py_demo/balance.py）的自检
#
# 这个文件存在的意义只有一条：证明**同一批真 bug 在第三个语种上也会被同一个口径抓住**。
# 所以自检的核心不是"它能跑绿"，而是"改前版本必须红"——一个只会绿的检查器等于没有。
#
# 四项：
#   1. 当前源码 fuzz 绿
#   2. 把 K1 改回 2.2*s（即 `preview = AIM_R * s`）→ 必须红，且点名 k1_preview_is_sound
#   3. 把 FIRE_R 改回 34 → 必须红（K2/K3 的开火距离性质）
#   4. scan 的契约条数固定（12 需 / 4 诺 / 4 函数），防止契约被悄悄删掉还说绿
#
# 用法：.\check_pydemo.ps1
# 退出码：0 全部符合 / 1 有不符合

param([switch]$Show)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$py = Join-Path $root 'deedpy.py'
$demo = Join-Path $root 'py_demo'
$tmp = Join-Path $env:TEMP ("deed_pydemo_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$utf8 = New-Object System.Text.UTF8Encoding $false
$env:PYTHONIOENCODING = 'utf-8'

$cases = New-Object System.Collections.ArrayList
function Add-Case($name, $ok, $detail) {
    [void]$cases.Add(@{ name = $name; ok = $ok; detail = $detail })
}

function Run-Py($argList) {
    $out = & python $py @argList 2>&1 | Out-String
    return @{ Code = $LASTEXITCODE; Out = $out }
}

try {
    $srcPath = Join-Path $demo 'balance.py'
    if (-not (Test-Path $srcPath)) { throw "缺少夹具 py_demo/balance.py" }
    $src = [System.IO.File]::ReadAllText($srcPath)

    # 1 当前源码
    $r = Run-Py @('fuzz', '--file', $demo, '--samples', '300')
    Add-Case '当前源码：Python 镜像全绿' (($r.Code -eq 0) -and ($r.Out -match 'VIOLATIONS 0')) `
        "退出码 $($r.Code)｜$($r.Out.Trim().Split("`n")[-1])"

    # 2 K1 改回 2.2*s —— 替换必须真的发生，否则这条断言会永远绿
    $k1 = $src.Replace("    preview = AIM_R`n", "    preview = AIM_R * s`n")
    Add-Case 'K1 改前版本可构造（替换真的发生了）' ($k1 -ne $src) '替换锚点变了：这条反向断言会失效，必须先修脚本'
    if ($k1 -ne $src) {
        New-Item -ItemType Directory -Force -Path "$tmp\k1" | Out-Null
        [System.IO.File]::WriteAllText("$tmp\k1\balance.py", $k1, $utf8)
        $r2 = Run-Py @('fuzz', '--file', "$tmp\k1", '--samples', '300')
        Add-Case 'K1 改前版本必须红，并点名 k1_preview_is_sound' `
            (($r2.Code -eq 1) -and ($r2.Out -match 'VIOLATION\s+k1_preview_is_sound')) `
            "退出码 $($r2.Code)｜$(($r2.Out -split "`n") | Where-Object { $_ -match 'VIOLATION' })"
    }

    # 3 FIRE_R 改回 34
    $k2 = $src.Replace("FIRE_R = 19.5", "FIRE_R = 34.0")
    Add-Case 'K2 改前版本可构造（替换真的发生了）' ($k2 -ne $src) '替换锚点变了：这条反向断言会失效'
    if ($k2 -ne $src) {
        New-Item -ItemType Directory -Force -Path "$tmp\k2" | Out-Null
        [System.IO.File]::WriteAllText("$tmp\k2\balance.py", $k2, $utf8)
        $r3 = Run-Py @('fuzz', '--file', "$tmp\k2", '--samples', '300')
        Add-Case 'K2 改前版本必须红（开火距离性质被违反）' `
            (($r3.Code -eq 1) -and ($r3.Out -match 'VIOLATION')) `
            "退出码 $($r3.Code)｜$(($r3.Out -split "`n") | Where-Object { $_ -match 'VIOLATION' })"
    }

    # 4 契约条数固定：契约被删掉之后照样能绿，所以条数本身要断言
    $r4 = Run-Py @('scan', '--file', $demo)
    Add-Case '契约条数固定：4 函数 / 12 需 / 4 诺' `
        (($r4.Code -eq 0) -and ($r4.Out -match '4 · 契约 12需/4诺')) `
        "扫描结果：$(($r4.Out -split "`n") | Where-Object { $_ -match '契约' } | Select-Object -First 1)"

    # ---------------------------------------------------------------- 清单落地的样例（backlog_demo）
    #
    # backlog_demo/hls.py 是从「补契约清单」第 7 名（CPython colorsys._v）落地的一条真契约。
    # 三条断言对应三件事：值域契约能跑绿、域写宽了会当场被证伪、以及它只是护栏不是规格。
    $hlsDir = Join-Path $root 'backlog_demo'
    $hlsPath = Join-Path $hlsDir 'hls.py'
    if (-not (Test-Path $hlsPath)) { throw "缺少夹具 backlog_demo/hls.py" }
    $hls = [System.IO.File]::ReadAllText($hlsPath)

    $r5 = Run-Py @('fuzz', '--file', $hlsDir, '--samples', '300')
    $mRan = [regex]::Match($r5.Out, 'RUN (\d+) SAMPLES')
    $ran = if ($mRan.Success) { [int]$mRan.Groups[1].Value } else { -1 }
    Add-Case '清单样例：值域契约跑绿，且有效样本够多（>200）' `
        (($r5.Code -eq 0) -and ($r5.Out -match 'VIOLATIONS 0') -and ($ran -gt 200)) `
        "退出码 $($r5.Code)｜ran=$ran｜$($r5.Out.Trim().Split("`n")[-1])"

    # 把域写宽（去掉 l + s <= 1，只剩各自 [0,1]）→ 必须被证伪。
    # 这一条守的是「契约比实现更诚实」：l=0.46/s=0.93 时 m2=1.397，值域当场破。
    $wide = $hls.Replace("# @requires l + s <= 1.0`n", "")
    Add-Case '清单样例：域写宽可构造（替换真的发生了）' ($wide -ne $hls) '替换锚点变了：反向断言会失效'
    if ($wide -ne $hls) {
        New-Item -ItemType Directory -Force -Path "$tmp\hls" | Out-Null
        [System.IO.File]::WriteAllText("$tmp\hls\hls.py", $wide, $utf8)
        $r6 = Run-Py @('fuzz', '--file', "$tmp\hls", '--samples', '300')
        Add-Case '清单样例：域写宽必须红，并点名 hls_lightness' `
            (($r6.Code -eq 1) -and ($r6.Out -match 'VIOLATION\s+hls_lightness')) `
            "退出码 $($r6.Code)｜$(($r6.Out -split "`n") | Where-Object { $_ -match 'VIOLATION' })"
    }

    # mutate 必须**如实说它只是护栏**：值域性质拦得住越界，拦不住 `*6.0 → /6.0` 这种
    # 「算法改了但值域没变」的变异。目录模式把偏松算失败，所以这里期望退出码 1，
    # 而且要点名那个变异——重点不是让它变绿，是不许它默默当成 strong。
    $r7 = Run-Py @('mutate', '--file', $hlsDir)
    Add-Case '清单样例：mutate 如实判定「值域契约偏松」并点名变异' `
        (($r7.Code -eq 1) -and ($r7.Out -match '偏松|⚠') -and ($r7.Out -match 'hue\s*/\s*6\.0')) `
        "退出码 $($r7.Code)｜$(($r7.Out -split "`n") | Where-Object { $_ -match '⚠|偏松' } | Select-Object -First 1)"
}
finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}

$fail = 0
foreach ($c in $cases) {
    if ($c.ok) { "OK   {0}" -f $c.name }
    else { $fail++; "FAIL {0}   ← {1}" -f $c.name, $c.detail }
}
""
if ($fail -eq 0) { "Python 镜像：{0} 项全部符合" -f $cases.Count; exit 0 }
"Python 镜像：{0}/{1} 项不符合" -f $fail, $cases.Count
exit 1
