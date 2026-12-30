# check_py.ps1 —— Python 后端（deedpy）的自检
#
# 一个"永远 PASS"的检查器和没有检查器长得一模一样，所以这里逐项断言退出码。
# Python 侧最容易静默失效的三处，正是本脚本的主力：
#   1. 没有 @ensures 也能 exit 0 —— 门禁里一条契约都没有，绿得毫无内容
#   2. 契约写错（语法 / 白名单外的语法 / @param 类型笔误）被当成"能跑"放过去 ——
#      于是抽样抽的不是契约说的那个东西
#   3. mutate 永远说"契约有牙齿" —— 那这一层就等于不存在
#
# 退出码（与 EXIT_CODES.md 的 sites 一节同一套语义）：
#   0  通过
#   1  契约不成立 / 一条 @ensures 都没有 / 判定求值失败
#   2  用法或契约写错
#
# 用法：.\check_py.ps1 [-Show]
# 退出码：0 全部符合 / 1 有不符合

param([switch]$Show)

# 统一编码：GBK/UTF-8 混用会让中文断言静默失配（曾导致整片 check 假红）
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$py   = Join-Path $root 'deedpy.py'
$tmp  = Join-Path $env:TEMP ("deed_py_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$utf8 = New-Object System.Text.UTF8Encoding $false

# 夹具一律在临时目录现造：仓库里不留 .py 夹具，就没有"夹具被人改绿"这条路
function Write-Text($path, $text) {
    $dir = Split-Path -Parent $path
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    [System.IO.File]::WriteAllText($path, $text, $utf8)
}

$cases = New-Object System.Collections.ArrayList
function Add-Case($name, $ok, $detail) {
    [void]$cases.Add(@{ name = $name; ok = $ok; detail = $detail })
}

# 单次运行：拿退出码 + 全部输出（含 stderr），供后面断言
function Invoke-Py($argList) {
    $out = & python $py @argList 2>&1 | Out-String
    return @{ Code = $LASTEXITCODE; Out = $out }
}

try {
    # ---------------------------------------------------------------- 夹具
    Write-Text "$tmp\good.py" @'
# @param a v3
# @param t unit
# @requires len(a) == 3
# @ensures result >= 0
# @ensures result <= 255
def soft_light(a, t):
    v = (a[0] + a[1] + a[2]) / 3.0
    return v * t


# @param n int
# @ensures result >= 0
# @ensures result <= 8
def clamp8(n):
    if n < 0:
        return 0
    if n > 8:
        return 8
    return n


def no_contract(x):
    return x
'@

    Write-Text "$tmp\bad.py" @'
# @param x number
# @ensures result >= 0
def discount(x):
    return -1.0
'@

    Write-Text "$tmp\loose.py" @'
# @param x number
# @ensures result >= -1000000
def scale(x):
    return x * 2 + 1
'@

    Write-Text "$tmp\noguard.py" @'
# @param x number
# @requires x > -1e9
def no_guarantee(x):
    return x * 3
'@

    Write-Text "$tmp\syntax.py" @'
# @param x number
# @ensures result >=
def broken_syntax(x):
    return x
'@

    Write-Text "$tmp\escape.py" @'
# @param x number
# @ensures result.__class__ is float
def escape(x):
    return float(x)
'@

    Write-Text "$tmp\badtype.py" @'
# @param x zzz
# @ensures result >= 0
def badtype(x):
    return x
'@

    # epydoc 风格文档注释：第二个词是自然语言，不是类型。
    # 它必须被当成"没有类型提示"而不是"类型写错"，同时函数照常被验（真违约要红）。
    Write-Text "$tmp\epydoc.py" @'
# @param host The host
# @ensures result >= 0
def epy(host):
    return -1
'@

    # 跨后端对照夹具：同一份契约，一个 JS、一个 Python，实现都故意违约。
    # 两个后端如果连抽到的参数都不一样，「同一套契约思路」就只是说法。
    Write-Text "$tmp\same.js" @'
// @param x number
// @ensures result >= 0
function f(x) { return -1; }
'@

    Write-Text "$tmp\same.py" @'
# @param x number
# @ensures result >= 0
def f(x):
    return -1
'@

    # JSON 校验器：把「输出对不对」也变成断言，而不是人眼看一眼。
    # 只认最后一行以 { 开头的内容——人读的报告在前面，机器读的 JSON 在最后。
    Write-Text "$tmp\verify.py" @'
import json, sys

mode, path = sys.argv[1], sys.argv[2]
txt = open(path, encoding="utf-8", errors="replace").read()
js = [l for l in txt.splitlines() if l.startswith("{")]
assert js, "输出里没有 JSON 行"
d = json.loads(js[-1])

if mode == "scan":
    fns = {f["name"]: f for f in d["functions"]}
    assert len(fns) == 3, "顶层函数数不对：%d" % len(fns)
    f = fns["soft_light"]
    assert f["ensures"] == ["result >= 0", "result <= 255"], f["ensures"]
    assert f["requires"] == ["len(a) == 3"], f["requires"]
    assert f["types"] == {"a": "v3", "t": "unit"}, f["types"]
    assert fns["clamp8"]["params"] == ["n"], fns["clamp8"]["params"]
    assert fns["no_contract"]["ensures"] == [], fns["no_contract"]
elif mode == "mutate-strong":
    f = {x["name"]: x for x in d["functions"]}["soft_light"]
    assert f["verdict"] == "strong", "verdict=%s" % f["verdict"]
    assert f["killed"] > 0, "killed=%d" % f["killed"]
    assert f["survived"] == 0, "survived=%d" % f["survived"]
else:
    f = d["functions"][0]
    assert f["name"] == "scale", f["name"]
    assert f["verdict"] == "loose", "verdict=%s" % f["verdict"]
    assert f["survived"] > 0, "survived=%d" % f["survived"]
print("ok")
'@

    # ---------------------------------------------------------------- 1 fuzz：契约与实现一致 → 0
    $r = Invoke-Py @('fuzz', '--file', "$tmp\good.py", '--samples', '2000')
    Add-Case '好夹具 fuzz 退出 0' ($r.Code -eq 0) "退出码 $($r.Code)"
    Add-Case '好夹具 零违约' ($r.Out -match 'VIOLATIONS\s+0\s*$') '输出里没有 VIOLATIONS 0'
    Add-Case '好夹具 真跑了样本' ($r.Out -match 'RUN\s+[1-9]\d*\s+SAMPLES') 'RUN 0 SAMPLES：抽样没跑起来'

    # ---------------------------------------------------------------- 2 fuzz：契约被证伪 → 1
    $r = Invoke-Py @('fuzz', '--file', "$tmp\bad.py", '--samples', '100')
    Add-Case '坏夹具 fuzz 退出 1' ($r.Code -eq 1) "退出码 $($r.Code)"
    Add-Case '坏夹具 witness 点名函数' ($r.Out -match 'VIOLATION\s+discount\(') '没有打印 VIOLATION discount('

    # ---------------------------------------------------------------- 3 一条 @ensures 都没有 → 1
    # 这是最要紧的一条：绿在这里等于门禁里空空如也
    $r = Invoke-Py @('fuzz', '--file', "$tmp\noguard.py", '--samples', '100')
    Add-Case '没有 @ensures 退出 1（不假装通过）' ($r.Code -eq 1) "退出码 $($r.Code)"

    # ---------------------------------------------------------------- 4-6 契约写错 → 2
    $r = Invoke-Py @('fuzz', '--file', "$tmp\syntax.py", '--samples', '100')
    Add-Case '判定语法定错 退出 2' ($r.Code -eq 2) "退出码 $($r.Code)"

    $r = Invoke-Py @('fuzz', '--file', "$tmp\escape.py", '--samples', '100')
    Add-Case '判定越界（属性访问）退出 2' ($r.Code -eq 2) "退出码 $($r.Code)"

    # @param 的口径分三种，三种都要钉住 —— 它是最容易被"顺手放松"的一处：
    #   `@param x zzz`（两 token、不是已知类型）      → 抽不到样，不许按 number 硬抽
    #   `@param host The host`（epydoc 文档注释）     → 忽略，照常按 number 验
    #   `@param x number 输入值`（类型 + 描述）        → 认得 number
    # 第一版这里一律 exit 2，结果真实仓库里一句 epydoc 注释就能让整仓扫不动；
    # 一刀切放松又会变成 deedjs 的老毛病（抽错了东西却判绿）。所以分成三条断言。
    $r = Invoke-Py @('fuzz', '--file', "$tmp\badtype.py", '--samples', '100')
    Add-Case '@param 类型笔误不再炸仓，但该函数不许判绿（exit 1 且 0 样本）' `
        (($r.Code -eq 1) -and ($r.Out -match 'COUNT badtype 0')) `
        "退出码 $($r.Code)｜$(($r.Out -split "`n") | Where-Object { $_ -match 'COUNT|WARN' } | Select-Object -First 2)"

    Add-Case '@param 类型笔误要当场提醒（WARN 点名函数与类型）' `
        (($r.Code -eq 1) -and ($r.Out -match 'WARN badtype 的 @param x 类型不认识：zzz')) `
        "输出里没有 WARN 行"

    $r = Invoke-Py @('fuzz', '--file', "$tmp\epydoc.py", '--samples', '100')
    Add-Case 'epydoc 风格 @param 描述按文档注释忽略，并照常验出违约' `
        (($r.Code -eq 1) -and ($r.Out -match 'VIOLATION epy\(') -and ($r.Out -match 'NOTE epy 的 @param host')) `
        "退出码 $($r.Code)｜$(($r.Out -split "`n") | Where-Object { $_ -match 'VIOLATION|NOTE' } | Select-Object -First 2)"

    # ---------------------------------------------------------------- 7 目录当文件 → 2
    $r = Invoke-Py @('fuzz', '--file', "$tmp\no_such_file.py", '--samples', '10')
    Add-Case '文件不存在退出 2' ($r.Code -eq 2) "退出码 $($r.Code)"

    # ---------------------------------------------------------------- 8 scan 信任表
    $r = Invoke-Py @('scan', '--file', "$tmp\good.py")
    Add-Case 'scan 退出 0' ($r.Code -eq 0) "退出码 $($r.Code)"
    Add-Case 'scan 列出挂了契约的两个函数' (($r.Out -match 'soft_light') -and ($r.Out -match 'clamp8')) '信任表里少了函数'
    Add-Case 'scan 注明需/诺条数' ($r.Out -match '1需/2诺') '没有 1需/2诺 这一列'

    # ---------------------------------------------------------------- 9 scan --json 可被机器读
    $r = Invoke-Py @('scan', '--file', "$tmp\good.py", '--json')
    Write-Text "$tmp\scan.json" $r.Out
    $v = & python "$tmp\verify.py" 'scan' "$tmp\scan.json" 2>&1 | Out-String
    Add-Case 'scan --json 可机读（字段齐全）' ($LASTEXITCODE -eq 0) "校验失败：$($v.Trim())"

    # ---------------------------------------------------------------- 10-11 extract
    $r = Invoke-Py @('extract', '--file', "$tmp\good.py", '--names', 'soft_light', '--out', "$tmp\out\one.py")
    Add-Case 'extract 退出 0' ($r.Code -eq 0) "退出码 $($r.Code)"
    Add-Case 'extract 落盘' (Test-Path "$tmp\out\one.py") '文件没生成'
    if (Test-Path "$tmp\out\one.py") {
        $txt = Get-Content "$tmp\out\one.py" -Raw
        Add-Case 'extract 带上了契约注释' ($txt -match '(?m)^#\s*@ensures') '抽出来的文件里没有 @ensures'
        & python "$tmp\out\one.py" *> $null
        Add-Case '抽出来的文件能直接 python 跑' ($LASTEXITCODE -eq 0) "退出码 $LASTEXITCODE"
    }

    $r = Invoke-Py @('extract', '--file', "$tmp\good.py", '--names', 'soft_light,ghost')
    Add-Case 'extract 名字写错 退出 2' ($r.Code -eq 2) "退出码 $($r.Code)"

    # ---------------------------------------------------------------- 12-13 mutate：契约到底有没有牙齿
    # 两条必须同时成立才算这一层可信：强的判强，松的判松。
    # 只测"强的判强"，一个永远输出 strong 的实现也能过。
    $r = Invoke-Py @('mutate', '--file', "$tmp\good.py", '--samples', '400', '--json')
    Write-Text "$tmp\mut_strong.json" $r.Out
    $v = & python "$tmp\verify.py" 'mutate-strong' "$tmp\mut_strong.json" 2>&1 | Out-String
    Add-Case 'mutate 咬得住（soft_light 判 strong）' ($LASTEXITCODE -eq 0) "校验失败：$($v.Trim())"

    $r = Invoke-Py @('mutate', '--file', "$tmp\loose.py", '--samples', '400', '--json')
    Write-Text "$tmp\mut_loose.json" $r.Out
    $v = & python "$tmp\verify.py" 'mutate-loose' "$tmp\mut_loose.json" 2>&1 | Out-String
    Add-Case 'mutate 认得松（loose 判 loose 且有存活）' ($LASTEXITCODE -eq 0) "校验失败：$($v.Trim())"

    # ---------------------------------------------------------------- 14 sites/init 透传不能坏
    # 取数层与语言无关，deedpy 只转发。转发坏掉时 fuzz/mutate 全绿也没用——
    # 真实仓库的门禁走的就是那条路。
    $r = Invoke-Py @('sites', '--file', 'js\fixtures\tank_good.html', '--spec', 'js\tank.deedn')
    Add-Case 'sites 透传可用（仓库内夹具 PASS）' ($r.Code -eq 0) "退出码 $($r.Code)"

    # ---------------------------------------------------------------- 15 跨后端：同一个 witness
    # 两个后端的 PRNG 与抽样公式逐位对齐，所以同一份契约必须抽到同一个参数。
    # 这条断言一红，说明「同一套契约在两个语种上判的是同一件事」已经不成立了。
    $jo = & python (Join-Path $root 'deedjs.py') fuzz --file "$tmp\same.js" --samples 5 2>&1 | Out-String
    $po = & python $py fuzz --file "$tmp\same.py" --samples 5 2>&1 | Out-String
    $jw = if ($jo -match 'VIOLATION\s+f\(\[([^\]\[]+)\]\)') { $matches[1] } else { '' }
    $pw = if ($po -match 'VIOLATION\s+f\(\[([^\]\[]+)\]\)') { $matches[1] } else { '' }
    Add-Case 'JS 与 Python 抽到同一个 witness' (($jw -ne '') -and ($jw -eq $pw)) "JS='$jw'  PY='$pw'"

    # ---------------------------------------------------------------- 16 目录模式
    # 门禁挂在仓库上，不挂在单个文件上。目录模式的四件事各有一条断言：
    # 汇总要能扫全、红要点到哪个文件、偏松在门禁里算红、判不了不许当绿。
    $tr = Join-Path $tmp 'tree'
    foreach ($d in @($tr, (Join-Path $tr 'sub'), (Join-Path $tmp 'tree_broken'),
                     (Join-Path $tmp 'tree_empty'), (Join-Path $tmp 'tree_dup'))) {
        New-Item -ItemType Directory -Force -Path $d | Out-Null
    }
    Copy-Item "$tmp\good.py" "$tr\good.py" -Force
    Copy-Item "$tmp\bad.py" "$tr\sub\bad.py" -Force

    $r = Invoke-Py @('scan', '--file', $tr)
    Add-Case '目录 scan 退出 0 并汇总两个模块' (($r.Code -eq 0) -and ($r.Out -match '2 个模块有契约')) "退出码 $($r.Code)：$($r.Out.Trim())"

    $r = Invoke-Py @('fuzz', '--file', $tr, '--samples', '100')
    Add-Case '目录 fuzz 判红并点名坏模块' (($r.Code -eq 1) -and ($r.Out -match 'sub/bad\.py|sub\\bad\.py')) "退出码 $($r.Code)：$($r.Out.Trim())"

    $r = Invoke-Py @('mutate', '--file', $tr, '--samples', '300')
    Add-Case '目录 mutate 把偏松算红（门禁口径）' ($r.Code -eq 1) "退出码 $($r.Code)：$($r.Out.Trim())"

    $r = Invoke-Py @('fuzz', '--file', $tr, '--samples', '100', '--json')
    Add-Case '目录模式带 --json 退出 2' ($r.Code -eq 2) "退出码 $($r.Code)"

    $r = Invoke-Py @('scan', '--file', $tr, '--json')
    $tj = if ($r.Code -eq 0) { ($r.Out | ConvertFrom-Json) } else { $null }
    Add-Case '目录 scan --json 可机读（自带 mode=tree）' `
        (($r.Code -eq 0) -and $tj -and ($tj.mode -eq 'tree') -and ($tj.totals.modules -eq 2)) `
        "退出码 $($r.Code)：$($r.Out.Trim())"

    $tb = Join-Path $tmp 'tree_broken'
    Copy-Item "$tmp\good.py" "$tb\good.py" -Force
    Copy-Item "$tmp\syntax.py" "$tb\syntax.py" -Force
    $r = Invoke-Py @('fuzz', '--file', $tb, '--samples', '100')
    Add-Case '目录里有坏模块整体退出 2（不判，不装绿）' (($r.Code -eq 2) -and ($r.Out -match 'BAD')) "退出码 $($r.Code)：$($r.Out.Trim())"

    $te = Join-Path $tmp 'tree_empty'
    Copy-Item "$tmp\noguard.py" "$te\only.py" -Force
    $r = Invoke-Py @('fuzz', '--file', $te, '--samples', '100')
    Add-Case '目录里一条 @ensures 都没有 退出 1' ($r.Code -eq 1) "退出码 $($r.Code)：$($r.Out.Trim())"

    $td = Join-Path $tmp 'tree_dup'
    Copy-Item "$tmp\bad.py" "$td\d1.py" -Force
    Copy-Item "$tmp\bad.py" "$td\d2.py" -Force
    $r = Invoke-Py @('extract', '--file', $td, '--names', 'discount')
    Add-Case '目录里同名函数 extract 退出 2（不猜）' ($r.Code -eq 2) "退出码 $($r.Code)：$($r.Out.Trim())"

    # ---------------------------------------------------------------- 17 目录 json 要能喂信任表
    # 信任表最怕的不是红，是「看不见」：只列有契约的模块，0 契约的模块就消失了，
    # 覆盖率会自己算成 100%。这里的三条断言各守一个入口。
    $tj2 = Join-Path $tmp 'tree_json'
    New-Item -ItemType Directory -Force -Path $tj2 | Out-Null
    Copy-Item "$tmp\good.py" "$tj2\good.py" -Force
    Write-Text "$tj2\plain.py" @'
def a(x):
    return x


def b(y):
    return y
'@
    Write-Text "$tj2\reqonly.py" @'
# @param x number
# @requires x > -1e9
def need(x):
    return x * 3
'@

    $r = Invoke-Py @('scan', '--file', $tj2, '--json')
    $tj = if ($r.Code -eq 0) { ($r.Out | ConvertFrom-Json) } else { $null }
    $pm = if ($tj) { $tj.modules | Where-Object { $_.file -eq 'plain.py' } } else { $null }
    $pmNames = if ($pm) { ($pm.fns | ForEach-Object { $_.name }) -join ',' } else { '' }
    $pmLines = if ($pm) { ($pm.fns | ForEach-Object { $_.line }) -join ',' } else { '' }
    Add-Case '目录 json 列出全部模块（含 0 契约的，fns 按行号全给）' `
        (($r.Code -eq 0) -and $tj -and ($tj.modules.Count -eq 3) -and $pm -and `
         ($pm.functions -eq 2) -and ($pm.ensures -eq 0) -and ($pm.no_contract -eq 2) -and `
         ($pmNames -eq 'a,b') -and ($pmLines -eq '1,5')) `
        "退出码 $($r.Code)｜modules=$(@($tj.modules).Count)｜plain.py=$($pm | ConvertTo-Json -Compress)｜fns=$pmNames@$pmLines"

    $sumFns = if ($tj) { ($tj.modules | Measure-Object -Property functions -Sum).Sum } else { -1 }
    $sumReq = if ($tj) { ($tj.modules | Measure-Object -Property requires -Sum).Sum } else { -1 }
    $sumEns = if ($tj) { ($tj.modules | Measure-Object -Property ensures -Sum).Sum } else { -1 }
    $sumNoC = if ($tj) { ($tj.modules | Measure-Object -Property no_contract -Sum).Sum } else { -1 }
    $fnsFns = if ($tj) { ($tj.modules | ForEach-Object { $_.fns } | Measure-Object).Count } else { -1 }
    # totals.modules 是「被扫到的模块总数」，必须等于 len(modules)：
    # 曾经它数的是「有契约的模块数」，于是列表 2 项、totals 写 1，读表的人当场看出自相矛盾。
    Add-Case '目录 json 的 totals.modules == modules 条数' `
        ($tj -and ($tj.totals.modules -eq @($tj.modules).Count)) `
        "totals.modules=$(if ($tj) { $tj.totals.modules })｜modules=$(@($tj.modules).Count)"
    Add-Case '目录 json 的 totals 与模块明细逐项对得上' `
        ($tj -and ($tj.totals.functions -eq $sumFns) -and ($tj.totals.requires -eq $sumReq) -and `
         ($tj.totals.ensures -eq $sumEns) -and ($tj.totals.no_contract -eq $sumNoC) -and `
         ($fnsFns -eq $sumFns)) `
        "totals=$($tj.totals | ConvertTo-Json -Compress)｜sum=$sumFns/$sumReq/$sumEns/$sumNoC｜fns条数=$fnsFns"

    $tb2 = Join-Path $tmp 'tree_syn'
    New-Item -ItemType Directory -Force -Path $tb2 | Out-Null
    Copy-Item "$tmp\good.py" "$tb2\good.py" -Force
    Write-Text "$tb2\broken.py" "def f(:
    return 1
"
    $r = Invoke-Py @('scan', '--file', $tb2, '--json')
    $tj = if ($r.Out) { try { $r.Out | ConvertFrom-Json } catch { $null } } else { $null }
    Add-Case '目录有坏模块：json 给出 broken 且退出码仍 2' `
        (($r.Code -eq 2) -and $tj -and ($tj.broken -contains 'broken.py') -and `
         (@($tj.modules).Count -eq 1)) `
        "退出码 $($r.Code)｜$($r.Out.Trim())"

    # unchecked 的口径：门禁不采样的函数（嵌套 / 构造不出实例的类方法 / 协议钩子）的个数。
    # 这数不能恒为 0——恒为 0 的字段等于没有。所以这里现造一个类 + 嵌套 + async 去钉住它。
    # 注意 Box.get 这一条：Box 没有 __init__，可无参构造，方法因此**够得着**（reachable=true）。
    # Box.later 是 async 方法：2026-12-26 深夜起驱动用 asyncio.run 取回真值，它也够得着了——
    # 所以这里钉的是「async 不再混进 unchecked」，以及「not_applicable 在本文件为 0」。
    Write-Text "$tj2\scopes.py" @'
def outer(x):
    def inner(y):
        return y

    return x


class Box:
    def get(self, v):
        return v

    async def later(self, k):
        return k
'@
    $r = Invoke-Py @('scan', '--file', $tj2, '--json')
    $tj = if ($r.Code -eq 0) { ($r.Out | ConvertFrom-Json) } else { $null }
    $sm = if ($tj) { $tj.modules | Where-Object { $_.file -eq 'scopes.py' } } else { $null }
    $smNames = if ($sm) { ($sm.fns | ForEach-Object { $_.name }) -join ',' } else { '' }
    $smReach = if ($sm) { ($sm.fns | ForEach-Object { "$($_.name)=$($_.reachable)" }) -join ',' } else { '' }
    Add-Case 'unchecked 只数真够不着的（嵌套 def）；async 方法已放为可达' `
        ($sm -and ($sm.functions -eq 4) -and ($sm.unchecked -eq 1) -and `
         ($sm.not_applicable -eq 0) -and `
         ($smNames -eq 'outer,outer.inner,Box.get,Box.later') -and `
         ($smReach -eq 'outer=True,outer.inner=False,Box.get=True,Box.later=True')) `
        "scopes.py=$($sm | ConvertTo-Json -Compress)｜fns=$smNames｜reach=$smReach"

    # ------------------------------------------------------------ 类方法：本轮新接的入口
    #
    # 真实 Python 代码里大部分 def 是方法，门禁够不着就等于没验。这一组守四件事：
    #   1 能无参构造的类，方法**真的被抽样**（不是列进表就算覆盖）
    #   2 需参数构造的类，够不着时大声说出原因，并且**不判绿**（静默跳过 = 假绿）
    #   3 @staticmethod 不靠实例，类构造不出来也照样可达
    #   4 fns[].reachable 与「驱动实际跑到的函数」是同一件事，不是一个标签
    Write-Text "$tmp\clsgreen.py" @'
class Vec:
    # @param x number
    # @ensures result >= 0
    def norm(self, x):
        return abs(x)
'@

    $r = Invoke-Py @('fuzz', '--file', "$tmp\clsgreen.py", '--samples', '300')
    Add-Case '可构造类的方法：真抽到 300 个样本并判绿' `
        (($r.Code -eq 0) -and ($r.Out -match 'COUNT\s+Vec\.norm\s+300')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    Write-Text "$tmp\clsbad.py" @'
class Light:
    # @param x number
    # @ensures result >= 0
    def shade(self, x):
        return -1.0
'@

    $r = Invoke-Py @('fuzz', '--file', "$tmp\clsbad.py", '--samples', '200')
    Add-Case '可构造类的方法真违约：点名 Cls.m 且退出 1' `
        (($r.Code -eq 1) -and ($r.Out -match 'VIOLATION\s+Light\.shade\(')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    $r = Invoke-Py @('scan', '--file', "$tmp\clsbad.py")
    Add-Case 'scan 把类方法按 Cls.m 列进信任表（0需/1诺）' `
        (($r.Code -eq 0) -and ($r.Out -match 'Light\.shade\s+契约\s+0需/1诺')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    # 带参构造：`def __init__(self, k): self.k = k` 是纯赋值，用抽样值构造它不会干任何事，
    # 所以方法**够得着**——这是本轮扩面的主力（标准库里 2878 个方法卡在这一条上）。
    Write-Text "$tmp\aio.py" @'
import asyncio


# @param x number
# @ensures result == x * 2
async def dbl(x):
    await asyncio.sleep(0)
    return x * 2


class Gauge:
    def __init__(self, k: int):
        self.k = k

    # @param x number
    # @ensures result >= -100000
    async def ascale(self, x):
        await asyncio.sleep(0)
        return x * self.k
'@

    $r = Invoke-Py @('fuzz', '--file', "$tmp\aio.py", '--samples', '300')
    Add-Case 'async 真的跑出样本：顶层 async 与 async 方法都判绿（asyncio.run 取回真值）' `
        (($r.Code -eq 0) -and ($r.Out -match 'COUNT\s+dbl\s+300') -and `
         ($r.Out -match 'COUNT\s+Gauge\.ascale\s+300')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    Write-Text "$tmp\aio_bad.py" @'
# @param x number
# @ensures result == x * 3
async def bad(x):
    return x * 2
'@

    $r = Invoke-Py @('fuzz', '--file', "$tmp\aio_bad.py", '--samples', '50')
    Add-Case 'async 的契约真违约：点名并退出 1（不是拿协程对象判）' `
        (($r.Code -eq 1) -and ($r.Out -match 'VIOLATION\s+bad\(')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    Write-Text "$tmp\needarg.py" @'
class Fade:
    def __init__(self, k: int):
        self.k = k

    # @param x number
    # @ensures result >= 0
    def apply(self, x):
        return abs(x) + self.k * 0
'@

    $r = Invoke-Py @('fuzz', '--file', "$tmp\needarg.py", '--samples', '100')
    Add-Case '带参构造的 value class：纯赋值 __init__ → 真抽到 100 个样本并判绿' `
        (($r.Code -eq 0) -and ($r.Out -match 'COUNT\s+Fade\.apply\s+100')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    # 构造函数里有 Call（open / 连库 / 起线程）时**不许**用抽样值构造：
    # 门禁不能替用户执行一次构造函数的真实副作用。这时判够不着，并说清是哪一条。
    Write-Text "$tmp\sidefx.py" @'
class Opener:
    def __init__(self, path):
        self.fh = open(path)

    # @param x number
    # @ensures result >= 0
    def size(self, x):
        return abs(x)
'@

    $r = Invoke-Py @('fuzz', '--file', "$tmp\sidefx.py", '--samples', '100')
    Add-Case '构造函数有副作用：UNREACH 点名原因且退出 1（不替用户执行 __init__）' `
        (($r.Code -eq 1) -and ($r.Out -match 'UNREACH\s+Opener\.size') -and `
         ($r.Out -match '不是纯赋值')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    $r = Invoke-Py @('scan', '--file', "$tmp\sidefx.py")
    Add-Case 'scan 也把够不着的类方法点名（信任表里不隐身）' `
        (($r.Code -eq 0) -and ($r.Out -match 'UNREACH\s+Opener\.size') -and `
         ($r.Out -match '够不着')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    Write-Text "$tmp\mixfuzz.py" @'
# @param x number
# @ensures result >= 0
def top(x):
    return abs(x)


class Good:
    # @param x number
    # @ensures result >= 0
    def norm(self, x):
        return abs(x)


class Static:
    def __init__(self, k):
        self.k = list(range(k))   # 有 Call：这个类构造不出来，但 staticmethod 不受影响

    # @param x number
    # @ensures result >= 0
    @staticmethod
    def pos(x):
        return abs(x)


class NeedArg:
    def __init__(self, k):
        self.k = list(range(k))   # 有 Call：构造会有副作用，门禁不许用抽样值构造它

    # @param x number
    # @ensures result >= 0
    def apply(self, x):
        return abs(x)
'@

    $r = Invoke-Py @('fuzz', '--file', "$tmp\mixfuzz.py", '--samples', '120')
    Add-Case '@staticmethod 不靠实例：__init__ 有副作用也照样抽到 120 个样本' `
        ($r.Out -match 'COUNT\s+Static\.pos\s+120') "exit=$($r.Code)｜$($r.Out.Trim())"
    Add-Case '同一个文件里实例方法够不着 → 整体仍判红（顶层再绿也不算通过）' `
        (($r.Code -eq 1) -and ($r.Out -match 'UNREACH\s+NeedArg\.apply')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    # reachable 必须是「能不能真抽样」同一个判断，所以拿驱动打印的 COUNT 名单去对：
    # 两边集合不相等，就说明信任表上写着可达、实际上根本没跑。
    $dj = Invoke-Py @('scan', '--file', "$tmp\mixfuzz.py", '--json')
    $sd = if ($dj.Code -eq 0) { ($dj.Out | ConvertFrom-Json) } else { $null }
    $want = if ($sd) {
        (($sd.functions | Where-Object { $_.reachable -eq $true -and @($_.ensures).Count -gt 0 } |
          ForEach-Object { $_.name }) | Sort-Object) -join ','
    } else { '?' }
    $got = (([regex]::Matches($r.Out, '(?m)^COUNT (\S+) ') |
             ForEach-Object { $_.Groups[1].Value }) | Sort-Object) -join ','
    Add-Case 'fns[].reachable 与驱动实际打印的 COUNT 名单逐个相同' `
        (($want -ne '') -and ($want -eq $got)) "json=$want｜驱动=$got"

    # 目录 json：reachable 要按「类能不能构造出来」判，且带参与否是两条不同的路
    # （纯赋值 __init__ 允许抽样构造；有 Call 的 __init__ 判够不着）。
    $tc = Join-Path $tmp 'tree_cls'
    New-Item -ItemType Directory -Force -Path $tc | Out-Null
    foreach ($f in @('clsgreen.py', 'clsbad.py', 'needarg.py', 'sidefx.py', 'mixfuzz.py')) {
        Copy-Item "$tmp\$f" "$tc\$f" -Force
    }
    $r = Invoke-Py @('scan', '--file', $tc, '--json')
    $tj = if ($r.Code -eq 0) { ($r.Out | ConvertFrom-Json) } else { $null }
    $reach = @{}
    if ($tj) {
        foreach ($m in $tj.modules) {
            foreach ($f in $m.fns) { $reach["$($m.file):$($f.name)"] = $f.reachable }
        }
    }
    $rline = if ($tj) {
        (($reach.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }) | Sort-Object) -join ' '
    } else { '' }
    Add-Case '目录 json：reachable 按「构造得出来吗」判（纯赋值带参真、有副作用假、staticmethod 真）' `
        (($r.Code -eq 0) -and ($reach['clsgreen.py:Vec.norm'] -eq $true) -and `
         ($reach['clsbad.py:Light.shade'] -eq $true) -and `
         ($reach['needarg.py:Fade.apply'] -eq $true) -and `
         ($reach['sidefx.py:Opener.size'] -eq $false) -and `
         ($reach['mixfuzz.py:Good.norm'] -eq $true) -and `
         ($reach['mixfuzz.py:Static.pos'] -eq $true) -and `
         ($reach['mixfuzz.py:NeedArg.apply'] -eq $false)) `
        "exit=$($r.Code)｜$rline"

    $sumUnreach = if ($tj) { ($tj.modules | Measure-Object -Property unreachable -Sum).Sum } else { -1 }
    $nxUnreach = if ($tj) { ($tj.modules | Where-Object { $_.file -eq 'sidefx.py' }).unreachable } else { -1 }
    $naSum = if ($tj) { ($tj.modules | Measure-Object -Property not_applicable -Sum).Sum } else { -1 }
    Add-Case '目录 json：unreachable 数的是「写了契约却抽不到」的方法，且 totals 对得上' `
        ($tj -and ($nxUnreach -eq 1) -and ($tj.totals.unreachable -eq $sumUnreach) -and `
         ($tj.totals.unreachable -ge 2)) `
        "sidefx=$nxUnreach｜totals.unreachable=$(if ($tj) { $tj.totals.unreachable })｜sum=$sumUnreach"
    Add-Case '目录 json：not_applicable 与 unchecked 分得开（__init__ 这类 dunder 单列）' `
        ($tj -and ($naSum -ge 3) -and ($tj.totals.not_applicable -eq $naSum) -and `
         ($tj.totals.unchecked -ge $naSum)) `
        "not_applicable=$(if ($tj) { $tj.totals.not_applicable })｜unchecked=$(if ($tj) { $tj.totals.unchecked })"


    # ------------------------------------------------------------ 区间抽样与「0 次抽样」假绿
    #
    # 这一组守的是一条比功能更重要的性质：**「一次都没验」不许长得像「验过了」**。
    # 起因是真实踩到的坑：k2 的契约要 s ∈ [0.88, 1.12]，而默认抽样空间是 ±250，
    # 300 次抽样一次都落不进去，于是打 `RUN 0 SAMPLES, VIOLATIONS 0` 并退出 0。
    # 那行和「跑完了没问题」逐字相同，但一个函数都没被执行过。
    Write-Text "$tmp\rangeok.py" @'
# @param s range 0.88 1.12
# @requires s >= 0.88
# @requires s <= 1.12
# @ensures result == 0
def in_band(s):
    return 0
'@
    $r = Invoke-Py @('fuzz', '--file', "$tmp\rangeok.py", '--samples', '300')
    $mRun = [regex]::Match($r.Out, 'RUN (\d+) SAMPLES')
    $ran = if ($mRun.Success) { [int]$mRun.Groups[1].Value } else { -1 }
    Add-Case 'range 抽样真的落在业务区间里（300 次全部有效）' `
        (($r.Code -eq 0) -and ($ran -eq 300)) `
        "exit=$($r.Code)｜ran=$ran"

    Write-Text "$tmp\narrow.py" @'
# @param s number
# @requires s >= 0.99900
# @requires s <= 0.99910
# @ensures result == 0
def never_runs(s):
    return 0
'@
    $r = Invoke-Py @('fuzz', '--file', "$tmp\narrow.py", '--samples', '300')
    Add-Case 'requires 窄到一次都抽不进：判为「没验」而不是通过' `
        (($r.Code -eq 1) -and ($r.Out -match '一次有效样本都没跑') -and ($r.Out -match 'never_runs')) `
        "exit=$($r.Code)｜$($r.Out.Trim() -split "`n" | Select-Object -Last 2 | Out-String)"

    Write-Text "$tmp\rev.py" @'
# @param s range 1.12 0.88
# @ensures result == 0
def bad_range(s):
    return 0
'@
    $r = Invoke-Py @('fuzz', '--file', "$tmp\rev.py", '--samples', '10')
    Add-Case 'range 上下界写反是用法错（exit 2）' `
        (($r.Code -eq 2) -and ($r.Out -match '上下界反了')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"

    Write-Text "$tmp\rngname.py" @'
# @param zz range 0.0 1.0
# @ensures result == 0
def bad_name(s):
    return 0
'@
    $r = Invoke-Py @('fuzz', '--file', "$tmp\rngname.py", '--samples', '10')
    Add-Case 'range 写在非参数名下是用法错（exit 2）' `
        (($r.Code -eq 2) -and ($r.Out -match '不是它的参数')) `
        "exit=$($r.Code)｜$($r.Out.Trim())"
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
if ($fail -eq 0) { "Python 后端：{0} 项全部符合" -f $cases.Count; exit 0 }
"Python 后端：{0}/{1} 项不符合" -f $fail, $cases.Count
exit 1

