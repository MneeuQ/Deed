# check_init.ps1 —— 自举（deed init）的语义自检
#
# 自举最容易坏在两处，而且都是「看起来成功」：
#   1. 提不出规则却返回 0 —— 用户以为接好了，实际门禁里一条规则都没有
#   2. 生成的候选自相矛盾 —— 候选 spec + 豁免 自己都跑不绿，那接入第一天就红
# 所以逐项断言：能提炼、三件套落盘、生成物自跑必绿、提不出就 exit 1。
#
# 用法：.\check_init.ps1 [-Show]

param([switch]$Show)

# 统一编码：GBK/UTF-8 混用会让中文断言静默失配（曾导致整片 check 假红）
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py   = Join-Path $root 'deedjs.py'
$tmp  = Join-Path $env:TEMP ("deed_init_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$utf8 = New-Object System.Text.UTF8Encoding $false

function Write-Text($path, $text) {
    $dir = Split-Path -Parent $path
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    [System.IO.File]::WriteAllText($path, $text, $utf8)
}

$cases = New-Object System.Collections.ArrayList
function Add-Case($name, $ok, $detail) {
    [void]$cases.Add(@{ name = $name; ok = $ok; detail = $detail })
}

try {
    # 夹具：3 处一致口径（2 位）+ 1 处偏离（4 位）+ 1 处无舍入
    Write-Text "$tmp\src\a\Order.java"  "class Order  { void f(java.math.BigDecimal t){ t.setScale(2, java.math.RoundingMode.HALF_UP); } }"
    Write-Text "$tmp\src\b\Pay.java"    "class Pay    { void f(java.math.BigDecimal t){ t.setScale(2, java.math.RoundingMode.HALF_UP); } }"
    Write-Text "$tmp\src\c\Bill.java"   "class Bill   { void f(java.math.BigDecimal t){ t.setScale(2, java.math.RoundingMode.HALF_UP); } }"
    Write-Text "$tmp\src\d\Rate.java"   "class Rate   { void f(java.math.BigDecimal t){ t.setScale(4, java.math.RoundingMode.HALF_UP); } }"
    $out = "$tmp\out"

    $o = & python $py init --file "$tmp\src" --out-dir $out 2>&1 | Out-String
    $code = $LASTEXITCODE
    Add-Case '能提炼出规则并退出 0' ($code -eq 0) "退出码 $code"
    Add-Case '识别出 scale_plain 一组' ($o -match 'scale_plain') '输出里没有 scale_plain'
    Add-Case '多数派判为 2' ($o -match '多数派 2') '多数派不是 2'

    foreach ($f in @('deed.init.deedn', 'deed.init.waivers.json', 'deed.init.md')) {
        Add-Case "落盘 $f" (Test-Path (Join-Path $out $f)) '文件没生成'
    }

    if (Test-Path "$out\deed.init.deedn") {
        $spec = Get-Content "$out\deed.init.deedn" -Raw
        Add-Case '候选 spec 有 each 规则' ($spec -match '(?m)^each\s+\w+\s*:') '没有 each 行'
        Add-Case '候选 spec 有点级判据' ($spec -match '(?m)^forall\s+v\s+in\s+@\w+') '没有 forall 行'
        Add-Case '候选 spec 自带「这是候选」声明' ($spec -match '这是【候选】') '缺少候选声明，容易被误当契约'

        # 最关键一项：生成物自己跑必须绿（否则接入第一天就红）
        $chk = & python $py sites --file "$tmp\src" --spec "$out\deed.init.deedn" --waive "$out\deed.init.waivers.json" 2>&1 | Out-String
        $cc = $LASTEXITCODE
        Add-Case '候选 spec + 豁免 自跑必绿' ($cc -eq 0) "退出码 $cc（应为 0）"
        if ($Show -and $cc -ne 0) { $chk.TrimEnd() -split "`n" | ForEach-Object { "       | $_" } }
    }

    # 跨文件配对候选：写侧/读侧两侧都取到值时，init 要顺手提出 agree 并自跑绿
    $pair = & python $py init --file (Join-Path $root 'sites_demo\agree\bad') --out-dir "$tmp\out3" --min-hits 2 2>&1 | Out-String
    $pc = $LASTEXITCODE
    Add-Case '配对夹具能提炼出 agree 候选' ($pc -eq 0) "退出码 $pc（应为 0）"
    $pspec = Get-Content "$tmp\out3\deed.init.deedn" -Raw -ErrorAction SilentlyContinue
    Add-Case '候选 spec 里有 agree 行' ($pspec -match '(?m)^agree\s+\w+\s+\w+') '没有 agree 行'
    Add-Case '配对断裂已登记为值级豁免' ((Get-Content "$tmp\out3\deed.init.waivers.json" -Raw) -match '"side"') '豁免里没有 side/value'
    $pchk = & python $py sites --file (Join-Path $root 'sites_demo\agree\bad') --spec "$tmp\out3\deed.init.deedn" --waive "$tmp\out3\deed.init.waivers.json" 2>&1 | Out-String
    Add-Case '配对候选 + 豁免 自跑必绿' ($LASTEXITCODE -eq 0) "退出码 $LASTEXITCODE（应为 0）"

    # 常量引用：真实仓库的口径几乎从不写字面量，`limit(PAGE_SIZE)` 才是常态。
    # 不认常量的话，init 在真实仓库上会大面积"取不到数"——那是接入时最先撞上的墙。
    Write-Text "$tmp\cst\Consts.java" "public class Consts {`n    public static final int PAGE_SIZE = 20;`n}`n"
    Write-Text "$tmp\cst\Dao.java" "class Dao {`n  void a(){ q.limit(PAGE_SIZE); }`n  void b(){ q.limit(PAGE_SIZE); }`n  void c(){ q.setPageSize(20); }`n}`n"
    $co = & python $py init --file "$tmp\cst" --out-dir "$tmp\out4" 2>&1 | Out-String
    Add-Case '常量引用能提炼成候选（exit 0）' ($LASTEXITCODE -eq 0) "退出码 $LASTEXITCODE（应为 0）"
    Add-Case '输出点名「常量解析」处数' ($co -match '常量解析\s+\d+ 处') '没说命中的是常量，用户会以为全是字面量'
    $cspec = Get-Content "$tmp\out4\deed.init.deedn" -Raw -ErrorAction SilentlyContinue
    Add-Case '候选 spec 的正则接受常量名' ($cspec -match 'A-Z') 'spec 只认数字，生成的规则在真实仓库上取不到数'
    $cchk = & python $py sites --file "$tmp\cst" --spec "$tmp\out4\deed.init.deedn" --waive "$tmp\out4\deed.init.waivers.json" 2>&1 | Out-String
    Add-Case '常量候选 + 豁免 自跑必绿' ($LASTEXITCODE -eq 0) "退出码 $LASTEXITCODE（应为 0）"

    # 取不到数时要如实报，且不能把责任推给生成器（"请报 issue"会把人支到错的地方）
    Write-Text "$tmp\unk\Dao.java" "class Dao {`n  void a(){ q.limit(PAGE_SIZE); }`n  void b(){ q.limit(PAGE_SIZE); }`n  void c(){ q.limit(PAGE_SIZE); }`n}`n"
    $uo = & python $py init --file "$tmp\unk" --out-dir "$tmp\out5" 2>&1 | Out-String
    Add-Case '未知常量：退出 1 并点名「取不到数」' (($LASTEXITCODE -eq 1) -and ($uo -match '取不到数') -and ($uo -notmatch '请报 issue')) `
        "退出码 $LASTEXITCODE｜$(($uo -split "`n") | Where-Object { $_ -match '自检' })"

    # 同名常量被定义成不同值：一律不解析（挑哪个都会让后面所有判定站不住脚）
    Write-Text "$tmp\cf\A.java" "class A {`n  public static final int PAGE_SIZE = 20;`n}`n"
    Write-Text "$tmp\cf\B.java" "class B {`n  public static final int PAGE_SIZE = 30;`n}`n"
    Write-Text "$tmp\cf\Dao.java" "class Dao {`n  void a(){ q.limit(PAGE_SIZE); }`n  void b(){ q.limit(PAGE_SIZE); }`n  void c(){ q.limit(PAGE_SIZE); }`n}`n"
    $cfo = & python $py init --file "$tmp\cf" --out-dir "$tmp\out6" 2>&1 | Out-String
    Add-Case '常量同名不同值：点名冲突且不解析' (($cfo -match '常量冲突') -and ($cfo -match 'PAGE_SIZE')) `
        '冲突被静默挑了一个值，后面所有判定都不可信'

    # 提不出东西时必须 exit 1，不能假装成功
    Write-Text "$tmp\empty\Nothing.cs" "class Nothing { int x = 1; }"
    $e = & python $py init --file "$tmp\empty" --out-dir "$tmp\out2" 2>&1 | Out-String
    $ec = $LASTEXITCODE
    Add-Case '提不出规则时退出 1（不假装成功）' ($ec -eq 1) "退出码 $ec（应为 1）"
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
if ($fail -eq 0) { "自举通道：{0} 项全部符合" -f $cases.Count; exit 0 }
"自举通道：{0}/{1} 项不符合" -f $fail, $cases.Count
exit 1

