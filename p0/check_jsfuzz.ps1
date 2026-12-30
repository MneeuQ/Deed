# check_jsfuzz.ps1 —— JS 后端（deedjs fuzz）驱动生成的六项断言
#
# 这一组守三件事，每一件都是真实踩到的：
#   1. **参数名不能把 PRNG 状态遮住**。驱动里 PRNG 状态原本叫 `s`，参数也叫 `s` 时生成的是
#      `const s = ((s >>> 3) % 2001) - 1000) / 4;` —— TDZ 直接 ReferenceError，整份驱动崩掉。
#      Rust 与 Python 侧没有这个问题（Python 用 `_s`），只有 JS 侧，而且只有参数真正叫 `s` 时才炸。
#   2. **区间抽样**：业务区间窄（体型 0.88~1.12）时，默认 ±250 的空间 300 次抽样一次都落不进去。
#   3. **一次都没跑不许判绿**：上面那种情况的输出是 `RUN 0 SAMPLES, VIOLATIONS 0`，与「跑完了没问题」逐字相同。
#
# 用法：.\check_jsfuzz.ps1
# 退出码：0 全部符合 / 1 有不符合

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$js = Join-Path $root 'deedjs.py'
$tmp = Join-Path $env:TEMP ("deed_jsfuzz_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$utf8 = New-Object System.Text.UTF8Encoding $false
$env:PYTHONIOENCODING = 'utf-8'

$cases = New-Object System.Collections.ArrayList
function Add-Case($name, $ok, $detail) {
    [void]$cases.Add(@{ name = $name; ok = $ok; detail = $detail })
}
function Run-Js($argList) {
    $out = & python $js @argList 2>&1 | Out-String
    return @{ Code = $LASTEXITCODE; Out = $out }
}
function Write-Text($path, $text) {
    $dir = Split-Path -Parent $path
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    [System.IO.File]::WriteAllText($path, $text, $utf8)
}

try {
    # 1 参数名就叫 s：曾经 TDZ 崩（ReferenceError: Cannot access 's' before initialization）
    Write-Text "$tmp\s_name.js" @'
// @param s range 0.88 1.12
// @requires s >= 0.88
// @requires s <= 1.12
// @ensures result == 0
function inBand(s) {
  return 0;
}
'@
    $r = Run-Js @('fuzz', '--file', "$tmp\s_name.js", '--samples', '300')
    $mRan = [regex]::Match($r.Out, 'RUN (\d+) SAMPLES')
    $ran = if ($mRan.Success) { [int]$mRan.Groups[1].Value } else { -1 }
    Add-Case '参数名叫 s 不再 TDZ 崩，且 range 抽样 300 次全部有效' `
        (($r.Code -eq 0) -and ($r.Out -notmatch 'ReferenceError') -and ($ran -eq 300)) `
        "exit=$($r.Code)｜ran=$ran｜$(($r.Out -split "`n") | Select-Object -First 1)"

    # 2 普通类型（number + v3）仍正常：别为了修 s 把老路弄断
    Write-Text "$tmp\plain.js" @'
// @param x number
// @param rgb v3
// @requires x >= 0
// @ensures result >= 0
function plain(x, rgb) {
  return Math.abs(x) + rgb.length;
}
'@
    $r = Run-Js @('fuzz', '--file', "$tmp\plain.js", '--samples', '200')
    $m2 = [regex]::Match($r.Out, 'RUN (\d+) SAMPLES')
    $ran2 = if ($m2.Success) { [int]$m2.Groups[1].Value } else { -1 }
    Add-Case 'number / v3 抽样照旧可用（有样本真跑过）' `
        (($r.Code -eq 0) -and ($ran2 -gt 50)) `
        "exit=$($r.Code)｜ran=$ran2"

    # 3 requires 窄但没写 range → 一次都跑不到 → 必须判「没验」，不是通过
    Write-Text "$tmp\narrow.js" @'
// @requires s >= 0.99900
// @requires s <= 0.99910
// @ensures result == 0
function neverRuns(s) {
  return 0;
}
'@
    $r = Run-Js @('fuzz', '--file', "$tmp\narrow.js", '--samples', '300')
    Add-Case 'requires 窄到抽不进：判「没验」而不是通过（exit 1 + 点名）' `
        (($r.Code -eq 1) -and ($r.Out -match '一次有效样本都没跑') -and ($r.Out -match 'neverRuns')) `
        "exit=$($r.Code)｜$(($r.Out -split "`n") | Where-Object { $_ -match '没跑' })"

    # 4 真违约仍要红：修 0 样本判定不许把「真违约」也吞掉
    Write-Text "$tmp\bad.js" @'
// @param x number
// @ensures result >= 0
function negative(x) {
  return -1;
}
'@
    $r = Run-Js @('fuzz', '--file', "$tmp\bad.js", '--samples', '100')
    Add-Case '真违约仍然红，并点名函数' `
        (($r.Code -eq 1) -and ($r.Out -match 'VIOLATION negative')) `
        "exit=$($r.Code)｜$(($r.Out -split "`n") | Where-Object { $_ -match 'VIOLATION' })"

    # 5 仓库自带夹具回归：js/game_pure.js 必须 0 违约、且每个函数都真跑过
    $game = Join-Path $root 'js\game_pure.js'
    if (-not (Test-Path $game)) { throw "缺少夹具 js/game_pure.js" }
    $r = Run-Js @('fuzz', '--file', $game, '--samples', '300')
    $counts = [regex]::Matches($r.Out, 'COUNT (\S+) (\d+)')
    $zero = @($counts | Where-Object { [int]$_.Groups[2].Value -eq 0 })
    Add-Case 'js/game_pure.js 回归：0 违约，且没有函数是 0 样本' `
        (($r.Code -eq 0) -and ($r.Out -match 'VIOLATIONS 0') -and ($counts.Count -gt 0) -and ($zero.Count -eq 0)) `
        "exit=$($r.Code)｜函数数=$($counts.Count)｜0样本=$($zero.Count)｜$(($r.Out -split "`n") | Select-Object -Last 1)"

    # ---------------------------------------------------------------- 三态：类方法与箭头函数
    #
    # 2026-12-26 深夜之前，deedjs **只认 `function f(){}`**：类方法与箭头函数连表都进不去，
    # 读者根本不知道它们存在（现代 JS 里这两类恰恰是多数）。这一组守四件事：
    #   1 它们进得来表，而且真被抽样（不是列进表就算覆盖）
    #   2 违约要点名（Cls.m 的形态）
    #   3 getter / constructor 判「不该验」，不算缺口、也不进「未挂契约」
    #   4 constructor 有副作用时不许 new（不替用户执行），并判红
    Write-Text "$tmp\kinds.js" @'
class Vec {
  // @param x number
  // @ensures result >= 0
  norm(x) {
    return Math.abs(x);
  }

  // @param x number
  // @ensures result >= 0
  get len() {
    return 1;
  }
}

// @param x number
// @ensures result >= 0
const arrow = (x) => Math.abs(x);

// @param x number
// @ensures result >= 0
function plain(x) {
  return Math.abs(x);
}
'@
    $r = Run-Js @('fuzz', '--file', "$tmp\kinds.js", '--samples', '150')
    Add-Case '类方法与顶层箭头真抽到样本（Cls.m 与箭头都 COUNT 满）' `
        (($r.Code -eq 0) -and ($r.Out -match 'COUNT Vec\.norm 150') -and `
         ($r.Out -match 'COUNT arrow 150') -and ($r.Out -match 'COUNT plain 150')) `
        "exit=$($r.Code)｜$(($r.Out -split "`n") | Select-Object -Last 1)"

    Write-Text "$tmp\badmethod.js" @'
class Bad {
  // @param x number
  // @ensures result >= 0
  norm(x) {
    return -1;
  }
}
'@
    $r = Run-Js @('fuzz', '--file', "$tmp\badmethod.js", '--samples', '50')
    Add-Case '类方法真违约：点名 Cls.m 且退出 1' `
        (($r.Code -eq 1) -and ($r.Out -match 'VIOLATION Bad\.norm\(')) `
        "exit=$($r.Code)｜$(($r.Out -split "`n") | Where-Object { $_ -match 'VIOLATION' })"

    $r = Run-Js @('scan', '--file', "$tmp\kinds.js")
    Add-Case 'scan 把 getter 判「本来就不该验」，不当缺口也不进未挂契约' `
        (($r.Code -eq 0) -and ($r.Out -match '本来就不该验：1 个') -and `
         ($r.Out -notmatch 'UNREACH Vec\.len')) `
        "exit=$($r.Code)｜$(($r.Out -split "`n") | Where-Object { $_ -match '不该验|未挂契约' })"

    Write-Text "$tmp\sidefx.js" @'
class Opener {
  constructor(path) {
    this.fh = require("fs").openSync(path, "w");
  }

  // @param x number
  // @ensures result >= 0
  size(x) {
    return Math.abs(x);
  }
}
'@
    $r = Run-Js @('fuzz', '--file', "$tmp\sidefx.js", '--samples', '50')
    Add-Case 'constructor 有副作用：UNREACH 点名并退出 1（不替用户 new）' `
        (($r.Code -eq 1) -and ($r.Out -match 'UNREACH Opener\.size') -and `
         ($r.Out -match '真实副作用')) `
        "exit=$($r.Code)｜$(($r.Out -split "`n") | Where-Object { $_ -match 'UNREACH' })"

    Write-Text "$tmp\nested.js" @'
function outer(x) {
  // @param y number
  // @ensures result >= 0
  function inner(y) {
    return y;
  }
  return inner(x);
}
'@
    $r = Run-Js @('scan', '--file', "$tmp\nested.js", '--json')
    $nj = if ($r.Out -match '^\{') { $r.Out | ConvertFrom-Json } else { $null }
    $inner = if ($nj) { $nj.functions | Where-Object { $_.name -eq 'inner' } } else { $null }
    Add-Case '嵌套 function 不算可达（模块作用域里取不到），原因写清' `
        ($inner -and ($inner.reachable -eq $false) -and ($inner.unreach -match '函数体内')) `
        "inner=$($inner | ConvertTo-Json -Compress)"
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
if ($fail -eq 0) { "JS 驱动：{0} 项全部符合" -f $cases.Count; exit 0 }
"JS 驱动：{0}/{1} 项不符合" -f $fail, $cases.Count
exit 1
