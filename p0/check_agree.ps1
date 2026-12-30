# check_agree.ps1 —— 跨文件配对（agree）的七项断言
#
# agree 要守的事：A 处写了什么口径，B 处必须按同一口径读。
# 它最容易坏在三种地方，所以三种都要断言：
#   1. 不一致时不红（那就成了装饰）
#   2. 一致时误红（那门禁第一天就被关掉）
#   3. 落进台账通道时被静默跳过（最坏——用户以为豁免住了）
#
# 用法：.\check_agree.ps1 [-Show]

param([switch]$Show)

# 统一编码：GBK/UTF-8 混用会让中文断言静默失配（曾导致整片 check 假红）
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = 'python'
$demo = Join-Path $root 'sites_demo'
$spec = Join-Path $demo 'agree.deedn'
$tmp = Join-Path $env:TEMP ("deed_agree_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$utf8 = New-Object System.Text.UTF8Encoding $false
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

$cases = New-Object System.Collections.ArrayList
function Check($name, $expectCode, $expectText, $r) {
    $problems = @()
    if ($r.code -ne $expectCode) { $problems += "退出码 $($r.code)≠$expectCode" }
    foreach ($t in $expectText) {
        if ($r.out -notmatch [regex]::Escape($t)) { $problems += "输出缺「$t」" }
    }
    [void]$cases.Add(@{ name = $name; ok = ($problems.Count -eq 0); detail = ($problems -join '；'); out = $r.out })
}

function Run-Sites([string[]]$argv) {
    $out = & $py (Join-Path $root 'deedjs.py') sites @argv 2>&1 | Out-String
    return @{ out = $out; code = $LASTEXITCODE }
}

try {
    # 1 断裂必须红，且要说清是哪一侧多出来的值、在哪一行
    Check '两侧不一致：必须红并指名孤儿值' 1 @('SITES: FAIL', 'page_write 独有 20', 'page_read 独有 100', 'OrderApi.java:6') `
        (Run-Sites @('--file', (Join-Path $demo 'agree\bad'), '--spec', $spec))

    # 2 一致必须绿（误红比漏报更容易让人关掉门禁）
    $ok = Run-Sites @('--file', (Join-Path $demo 'agree\ok'), '--spec', $spec)
    Check '两侧一致：必须绿' 0 @('SITES: PASS') $ok
    [void]$cases.Add(@{ name = '一致时报表写明「两侧口径一致」'; ok = ($ok.out -match '两侧口径一致'); detail = '报表没说清楚判定依据'; out = $ok.out })

    # 3 机读：only_a / only_b 要在 json 里（判定失败时退出码仍是 1，这里只看字段与值）
    Check 'json 带 only_a / only_b' 1 @('"only_a": [20.0]', '"only_b": [100.0]') `
        (Run-Sites @('--file', (Join-Path $demo 'agree\bad'), '--spec', $spec, '--json'))

    # 4 spec 写错：引用没声明的集合 → 配置错，退出 2（不能当成"通过"）
    $bad1 = Join-Path $tmp 'nodecl.deedn'
    [System.IO.File]::WriteAllText($bad1, "each a : x\s*=(\d+)`nagree a nosuch`n", $utf8)
    Check 'agree 引用未声明集合：退出 2' 2 @('没声明') (Run-Sites @('--file', (Join-Path $demo 'agree\ok'), '--spec', $bad1))

    # 5 spec 写错：格式不对（三个名字）→ 退出 2，并给出正确写法
    $bad2 = Join-Path $tmp 'shape.deedn'
    [System.IO.File]::WriteAllText($bad2, "each a : x\s*=(\d+)`nagree a b c`n", $utf8)
    Check 'agree 格式错：退出 2 并给出写法' 2 @('agree 行要写成') (Run-Sites @('--file', (Join-Path $demo 'agree\ok'), '--spec', $bad2))

    # 6 值级豁免：认领「某一侧的这个值」（不按行——一个值可能散在十几个文件里）
    $bad = Join-Path $demo 'agree\bad'
    $wA = Join-Path $tmp 'waA.json'
    [System.IO.File]::WriteAllText($wA, '[{"rule":"agree page_write page_read","side":"A","value":20,"until":"2099-12-31","reason":"夹具"}]', $utf8)
    $r6 = Run-Sites @('--file', $bad, '--spec', $spec, '--waive', $wA)
    Check '只认领 A 侧：仍红，只报 B 侧孤儿' 1 @('page_read 独有 100', '另 1 处已按值豁免') $r6
    [void]$cases.Add(@{ name = '只认领 A 侧：不再报 A 侧 20'; ok = ($r6.out -notmatch 'page_write 独有 20'); detail = '认领了还在报，豁免等于没生效'; out = $r6.out })

    $wAB = Join-Path $tmp 'waAB.json'
    [System.IO.File]::WriteAllText($wAB, '[{"rule":"agree page_write page_read","side":"A","value":20,"until":"2099-12-31"},{"rule":"agree page_write page_read","side":"B","value":100,"until":"2099-12-31"}]', $utf8)
    Check '两侧都认领：转绿' 0 @('SITES: PASS', '另 2 处已按值豁免') `
        (Run-Sites @('--file', $bad, '--spec', $spec, '--waive', $wAB))

    $wStale = Join-Path $tmp 'waStale.json'
    [System.IO.File]::WriteAllText($wStale, '[{"rule":"agree page_write page_read","side":"A","value":999,"until":"2099-12-31"}]', $utf8)
    Check '认领不存在的值：点名（防僵尸豁免）' 1 @('没有命中任何取数') `
        (Run-Sites @('--file', $bad, '--spec', $spec, '--waive', $wStale))

    $wExp = Join-Path $tmp 'waExp.json'
    [System.IO.File]::WriteAllText($wExp, '[{"rule":"agree page_write page_read","side":"A","value":20,"until":"2020-01-01"}]', $utf8)
    Check '过期的值级豁免：自动失效' 1 @('到期，本次不生效', 'page_write 独有 20') `
        (Run-Sites @('--file', $bad, '--spec', $spec, '--waive', $wExp))

    $wNoSide = Join-Path $tmp 'waNoSide.json'
    [System.IO.File]::WriteAllText($wNoSide, '[{"rule":"agree page_write page_read","value":20}]', $utf8)
    Check '带 value 却不写 side：配置错 exit 2' 2 @('必须写 side') `
        (Run-Sites @('--file', $bad, '--spec', $spec, '--waive', $wNoSide))

    # 7 值级增量四步：录基线接受现状 → 基线内放行 → 新增口径必红 → 两侧同时升级不算断裂
    $proj = Join-Path $tmp 'proj'
    Copy-Item -Recurse (Join-Path $demo 'agree\bad') $proj
    $base = Join-Path $tmp 'base.json'
    Check '录基线：断裂现状被接受（exit 0）' 0 @('SITES: BASE 已记录', '已随基线接受') `
        (Run-Sites @('--file', $proj, '--spec', $spec, '--write-base', $base))
    [void]$cases.Add(@{ name = '基线文件带 agree 值集合'; ok = ((Get-Content $base -Raw) -match '"agree"'); detail = '基线里没有 agree 段，增量算不出来'; out = '' })

    $r7 = Run-Sites @('--file', $proj, '--spec', $spec, '--base', $base)
    Check '基线内：存量断裂放行（exit 0）' 0 @('SITES: PASS', '存量 2 处') $r7
    [void]$cases.Add(@{ name = '有存量断裂时不说「口径一致」'; ok = ($r7.out -notmatch '两侧口径一致'); detail = '报表在撒谎'; out = $r7.out })

    $utf8n = New-Object System.Text.UTF8Encoding $false
    $bulk = Join-Path $proj 'BulkApi.java'
    [System.IO.File]::WriteAllText($bulk, "public class BulkApi {`n    public static final int pageSize = 30;`n}`n", $utf8n)
    Check '新增口径：必须红并指名新值' 1 @('SITES: FAIL', 'page_write 独有 30') `
        (Run-Sites @('--file', $proj, '--spec', $spec, '--base', $base))

    # 两侧同时加同一个值 = 口径一起升级，不算断裂
    [System.IO.File]::WriteAllText($bulk, "public class BulkApi {`n    public static final int pageSize = 30;`n    public static final int limit = 30;`n}`n", $utf8n)
    Check '两侧同时新增同值：不算断裂' 0 @('SITES: PASS') `
        (Run-Sites @('--file', $proj, '--spec', $spec, '--base', $base))

    # 7.5 base 与 waive 同时用（真实场景：存量靠基线、个别值靠认领）
    $r75 = Run-Sites @('--file', $proj, '--spec', $spec, '--base', $base)
    Check 'base + waive 同时用：两条路不互相踩' 0 @('SITES: PASS') `
        (Run-Sites @('--file', $proj, '--spec', $spec, '--base', $base, '--waive', $wA))
    # 新增的口径值如果被认领，也不该再红
    $wNew = Join-Path $tmp 'waNew.json'
    [System.IO.File]::WriteAllText($wNew, '[{"rule":"agree page_write page_read","side":"A","value":30,"until":"2099-12-31"}]', $utf8n)
    $proj2 = Join-Path $tmp 'proj2'
    Copy-Item -Recurse (Join-Path $demo 'agree\bad') $proj2
    [System.IO.File]::WriteAllText((Join-Path $proj2 'BulkApi.java'), "public class BulkApi {`n    public static final int pageSize = 30;`n}`n", $utf8n)
    $base2 = Join-Path $tmp 'base2.json'
    [void](Run-Sites @('--file', $proj, '--spec', $spec, '--write-base', $base2))
    Check '新增口径被认领：不再红' 0 @('SITES: PASS', '另 1 处已按值豁免') `
        (Run-Sites @('--file', $proj2, '--spec', $spec, '--base', $base2, '--waive', $wNew))

    # 8 只写 agree、没有 assert 的 spec 也要能用（agree 本身就是判定）
    $only = Join-Path $tmp 'onlyagree.deedn'
    [System.IO.File]::WriteAllText($only, "each w : pageSize\s*=\s*(\d+)`neach r : limit\s*=\s*(\d+)`nagree w r`n", $utf8n)
    Check '只写 agree 的 spec 可用' 0 @('SITES: PASS') (Run-Sites @('--file', (Join-Path $demo 'agree\ok'), '--spec', $only))

    # 9 单位换算后缀 `=> N`：同一个量的两种单位（秒 vs 毫秒）
    #   不换算的话，每一处正确写法都会被报成断裂——那样的规则第一天就会被人关掉。
    #   所以这里既要断言「换算后判一致」，也要断言「不写换算就必须红」：证明换算不是装饰。
    $unitDir = Join-Path $tmp 'unit'
    New-Item -ItemType Directory -Force -Path $unitDir | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $unitDir 'T.js'),
        "var a = { timeoutMs: 3000 };`nvar b = { timeoutMs: 3000 };`nvar c = { timeoutSec: 3 };`n", $utf8n)

    $uOk = Join-Path $tmp 'unit_ok.deedn'
    [System.IO.File]::WriteAllText($uOk,
        "each ms : timeoutMs\s*[=:]\s*(\d+)`neach sec : timeoutSec\s*[=:]\s*(\d+) => 1000`nagree ms sec`n", $utf8n)
    Check '换算后缀：3000ms 与 3s 判一致' 0 @('SITES: PASS') `
        (Run-Sites @('--file', $unitDir, '--spec', $uOk))

    $uRaw = Join-Path $tmp 'unit_raw.deedn'
    [System.IO.File]::WriteAllText($uRaw,
        "each ms : timeoutMs\s*[=:]\s*(\d+)`neach sec : timeoutSec\s*[=:]\s*(\d+)`nagree ms sec`n", $utf8n)
    Check '不写换算：同一份代码必须红（换算不是装饰）' 1 @('SITES: FAIL', 'sec 独有 3') `
        (Run-Sites @('--file', $unitDir, '--spec', $uRaw))

    [System.IO.File]::WriteAllText((Join-Path $unitDir 'T.js'),
        "var a = { timeoutMs: 3000 };`nvar b = { timeoutMs: 3000 };`nvar c = { timeoutSec: 30 };`n", $utf8n)
    Check '换算之后仍断裂：点名换算后的 30000' 1 @('SITES: FAIL', '独有 30000') `
        (Run-Sites @('--file', $unitDir, '--spec', $uOk))

    $uBad = Join-Path $tmp 'unit_bad.deedn'
    [System.IO.File]::WriteAllText($uBad,
        "each ms : timeoutMs\s*[=:]\s*(\d+)`neach sec : timeoutSec\s*[=:]\s*(\d+) => abc`nagree ms sec`n", $utf8n)
    Check '换算后缀写错：exit 2 并说清楚' 2 @('换算后缀') `
        (Run-Sites @('--file', $unitDir, '--spec', $uBad))
}
finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}

$fail = 0
foreach ($c in $cases) {
    if ($c.ok) { "OK   {0}" -f $c.name }
    else {
        $fail++
        "FAIL {0}   ← {1}" -f $c.name, $c.detail
        if ($Show -and $c.out) { $c.out.TrimEnd() -split "`n" | Select-Object -Last 10 | ForEach-Object { "       | $_" } }
    }
}
""
if ($fail -eq 0) { "跨文件配对：{0} 项全部符合" -f $cases.Count; exit 0 }
"跨文件配对：{0}/{1} 项不符合" -f $fail, $cases.Count
exit 1

