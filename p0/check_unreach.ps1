# check_unreach.ps1 —— Rust 侧「够不着」的七项断言
#
# 为什么单列一项：这是 Deed 最该怕的那种假绿——**写了契约、门禁 PASS、一次没跑**。
# 2026-12-26 之前 `p0/deed-cli` 就是这个状态：`Vec2::scale(&self, x)` 被 `covers()`
# 静默挡掉，表上只有一行 assumed，看着和「没写契约」一模一样。Python / JS 两侧
# 那天已经统一成「够不着 + 有契约 → 判红」，Rust 侧不能还是三套口径。
#
# 用法：.\check_unreach.ps1 [-Show]
# 退出码：0 全部符合 / 1 有不符合

param([switch]$Show)

# 统一编码：GBK/UTF-8 混用会让中文断言静默失配（曾导致整片 check 假红）
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
# 工具链位置：DEED_CARGO_BIN > CARGO_HOME\bin > 用户级 .cargo\bin，找不到就交给 PATH
$cargoDir = if ($env:DEED_CARGO_BIN) { $env:DEED_CARGO_BIN } elseif ($env:CARGO_HOME -and (Test-Path (Join-Path $env:CARGO_HOME "bin\cargo.exe"))) { Join-Path $env:CARGO_HOME "bin" } elseif ($env:USERPROFILE -and (Test-Path (Join-Path $env:USERPROFILE ".cargo\bin\cargo.exe"))) { Join-Path $env:USERPROFILE ".cargo\bin" } else { "" }
if ($cargoDir) { $env:Path = "$cargoDir;$env:Path" }
$deed = Join-Path $root 'deed.cmd'

$tmp = Join-Path $env:TEMP ("deed_unreach_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$utf8 = New-Object System.Text.UTF8Encoding $false
New-Item -ItemType Directory -Force -Path (Join-Path $tmp 'src') | Out-Null

function Write-Text($path, $text) { [System.IO.File]::WriteAllText($path, $text, $utf8) }

# 夹具：三类够不着各一个（都挂契约）+ 一个没挂契约的够不着（只报原因，不算违约）
#      + 一个正常自由函数（必须真抽到并判绿）。
$macroPath = (Join-Path $root 'deed-macros').Replace('\', '/')
Write-Text (Join-Path $tmp 'Cargo.toml') @"
[package]
name = "unreach_probe"
version = "0.1.0"
edition = "2021"

[dependencies]
deed-macros = { path = "$macroPath" }
"@
Write-Text (Join-Path $tmp 'src\lib.rs') @'
use deed_macros::contract;

pub struct Vec2 { pub x: i32 }

impl Vec2 {
    // 故意不叫 `new`：只要它叫 `new` 且参数在射程内，`scale` 就会真的被抽样
    // （2026-12-26 深夜（十四）加的「带参构造」），这个夹具就演不成「够不着」了。
    // 构造入口的名字与射程判定，本身也是这两条断言要守住的口径。
    pub fn from_x(x: i32) -> Vec2 { Vec2 { x } }

    #[contract(ensures = "result == self.x * x")]
    pub fn scale(&self, x: i32) -> i32 { self.x * x }

    pub fn quiet(&self) -> i32 { self.x }

    #[contract(ensures = "result >= a")]
    pub async fn aload(a: i32) -> i32 { a }

    #[contract(ensures = "result == a")]
    pub unsafe fn raw(a: i32) -> i32 { a }
}

#[contract(ensures = "result == a + b")]
pub fn add(a: i32, b: i32) -> i32 { a + b }
'@

$cases = New-Object System.Collections.ArrayList
function Check($name, $expectCode, $expectText, $r) {
    $problems = @()
    if ($r.code -ne $expectCode) { $problems += "退出码 $($r.code)≠$expectCode" }
    foreach ($t in $expectText) {
        if ($r.out -notmatch $t) { $problems += "输出缺「$t」" }
    }
    # 反面约束：不该出现的字必须不出现
    foreach ($t in $r.mustNot) {
        if ($t -and $r.out -match $t) { $problems += "不该出现「$t」" }
    }
    [void]$cases.Add(@{ name = $name; ok = ($problems.Count -eq 0); detail = ($problems -join '；'); out = $r.out })
}

function Run-Deed([string[]]$argv, [string[]]$mustNot = @()) {
    $out = & $deed @argv 2>&1 | Out-String
    return @{ out = $out; code = $LASTEXITCODE; mustNot = $mustNot }
}

try {
    Push-Location $root

    # 1 scan 也要看得见：三个够不着各自的原因写在表上，不能只留一行 assumed
    $r = Run-Deed @('scan', '--crate', $tmp)
    Check 'scan：实例方法写明原因' 0 @('抽不到：实例方法') $r
    Check 'scan：async 写明原因' 0 @('抽不到：async fn') $r
    Check 'scan：unsafe 写明原因' 0 @('抽不到：unsafe fn') $r
    # scan 不判红——它不跑测试，写死「必然 PASS」会让人误以为验过了
    Check 'scan：不判红（GATE: PASS）' 0 @('GATE: PASS') $r

    # 2 gate：三个挂契约的够不着必须判红，且退出码 1
    $r = Run-Deed @('gate', '--crate', $tmp, '--samples', '20')
    Check 'gate：有契约却抽不到 → 退出 1' 1 @('GATE: FAIL') $r
    Check 'gate：点名三个够不着' 1 @('unproven ✗ pub scale', 'unproven ✗ pub aload', 'unproven ✗ pub raw') $r
    # 反向：正常的自由函数必须真被测到（否则「判红」可能只是全红）
    Check 'gate：正常自由函数仍是 tested' 1 @('tested   ✓ pub add') $r
    # 反向：没挂契约的够不着不许判红（本轮只红「写了契约却没验」）
    Check 'gate：没契约的够不着只报原因不判红' 1 @('assumed  · pub quiet') $r

    # 3 同一处能豁免：口径必须和别处一致，否则团队没法用它排期
    Write-Text (Join-Path $tmp 'waive.txt') "scale | 2099-12-31 | 实例方法暂不支持抽样`naload | 2099-12-31 | async 暂不支持`nraw | 2099-12-31 | unsafe 暂不支持"
    $r = Run-Deed @('gate', '--crate', $tmp, '--samples', '20', '--waive', (Join-Path $tmp 'waive.txt'))
    Check 'gate：够不着可豁免 → 退出 0' 0 @('GATE: PASS', 'WAIVED: 3 处') $r

    # 4 曾经真的炸过：async / unsafe 的签名里没有 self，参数又是普通 i32，
    #   于是它们**通过** sampleable 被生成到 tests/deed_fuzz.rs，cargo test 编译失败
    #   （`unreach_probe::aload` 不存在），整个门禁 exit 2——什么都判不了。
    #   现在 covers() 先认 unreach，生成物里不许出现这两个名字的调用。
    $fuzz = Join-Path $tmp 'tests\deed_fuzz.rs'
    $r = Run-Deed @('fuzz', '--crate', $tmp, '--samples', '20')
    Check 'fuzz：能跑（不再编译失败 exit 2）' 0 @('已生成') $r
    $src = if (Test-Path $fuzz) { Get-Content -Raw -Path $fuzz } else { '' }
    $bad = @('unreach_probe::aload', 'unreach_probe::raw', 'unreach_probe::scale') | Where-Object { $src -match [regex]::Escape($_) }
    [void]$cases.Add(@{
        name   = 'fuzz：抽不到的入口不进生成物'
        ok     = ($bad.Count -eq 0)
        detail = if ($bad.Count -gt 0) { "生成物里出现了 $($bad -join '、')" } else { '' }
        out    = ''
    })
    # 5 可达口径只能有一套：表头「可达 X/Y」、JSON 的 `reachable`、deedreport 的「可达 X/Y」
    #    必须是同一个数。**这不是洁癖**：2026-12-26 真出现过「表上 67/73、门禁只抽到 38」——
    #    抬头按「参数能不能摇」算，JSON 按「语法上有没有 self」算，两套判定各写一次就必然漂。
    $jsonOut = & $deed scan --crate $tmp --json 2>&1 | Out-String
    $reachJson = if ($jsonOut -match '"reachable":(\d+)') { [int]$matches[1] } else { -1 }
    $r = Run-Deed @('scan', '--crate', $tmp)
    $reachHead = if ($r.out -match '可达 (\d+)/(\d+)') { [int]$matches[1] } else { -1 }
    [void]$cases.Add(@{
        name   = '口径一致：表头「可达」= JSON reachable'
        ok     = ($reachJson -ge 0 -and $reachJson -eq $reachHead)
        detail = "表头 $reachHead / JSON $reachJson"
        out    = ''
    })

    # 6 deedreport 的 Rust 层也要有可达列（以前只有 Python 层有，Rust 显示不出缺口）
    $rep = & python (Join-Path $root 'deedreport.py') --rust $tmp 2>&1 | Out-String
    [void]$cases.Add(@{
        name   = 'deedreport：Rust 层给出可达 N/M'
        ok     = ($rep -match '可达 \d+/\d+')
        detail = 'Rust 层没有可达列'
        out    = $rep
    })

    # 7 射程表：新扩的九种类型必须**真被抽到**，不是「白名单里有一行」。
    #    这一项是这一轮扩面时自己写的验收，扩面那版有三个真坑：
    #    ① `String` 按值传参被 move，witness 行再借用 → E0382；
    #    ② `i8` 的 `- 1000` 字面量越界（deny overflowing_literals）；
    #    ③ `as i8` 后再减仍会溢出 → debug 下 panic，抽样器自己在制造崩溃。
    #    三个坑都只在「真跑一遍」时出现，写在白名单里看不出来。
    $td = Join-Path $tmp 'types'
    New-Item -ItemType Directory -Force -Path (Join-Path $td 'src') | Out-Null
    Write-Text (Join-Path $td 'Cargo.toml') @"
[package]
name = "type_probe"
version = "0.1.0"
edition = "2021"

[dependencies]
deed-macros = { path = "$macroPath" }
"@
    Write-Text (Join-Path $td 'src\lib.rs') @'
use deed_macros::contract;

#[contract(ensures = "result == a ^ b")]
pub fn xor_u32(a: u32, b: u32) -> u32 { a ^ b }

#[contract(ensures = "result == a ^ b")]
pub fn xor_u64(a: u64, b: u64) -> u64 { a ^ b }

#[contract(ensures = "result == a ^ b")]
pub fn xor_i64(a: i64, b: i64) -> i64 { a ^ b }

#[contract(ensures = "result == a ^ b")]
pub fn xor_u16(a: u16, b: u16) -> u16 { a ^ b }

#[contract(ensures = "result == a ^ b")]
pub fn xor_i8(a: i8, b: i8) -> i8 { a ^ b }

#[contract(ensures = "result == a ^ b")]
pub fn xor_isize(a: isize, b: isize) -> isize { a ^ b }

#[contract(ensures = "result == !a")]
pub fn not_bool(a: bool) -> bool { !a }

#[contract(ensures = "result.len() == a.len() + b.len()")]
pub fn cat(a: String, b: String) -> String { format!("{a}{b}") }

#[contract(ensures = "result == a.len()")]
pub fn blen(a: &[u8]) -> usize { a.len() }
'@
    $tr = Run-Deed @('gate', '--crate', $td, '--samples', '50')
    Check '射程表：九种新类型全部抽到（可达 9/9）' 0 @('可达 9/9') $tr
    Check '射程表：九种新类型全部 tested（不是 assumed）' 0 @('tested 9 / assumed 0') $tr

    # 8 实例方法：类型有 `new()` 就该真被抽。
    #   以前 `&self` 一律判够不着，于是同一张表里 Python / JS 都能验实例方法、
    #   只有 Rust 说「我抽不了」。扩这一条靠的是「类型构造表」：impl 类型名 + 无参 new()/default()。
    $mp = Join-Path $tmp 'methods'
    New-Item -ItemType Directory -Force -Path (Join-Path $mp 'src') | Out-Null
    Write-Text (Join-Path $mp 'Cargo.toml') @"
[package]
name = "method_probe"
version = "0.1.0"
edition = "2021"

[dependencies]
deed-macros = { path = "$macroPath" }
"@
    $mlib = @'
use deed_macros::contract;

pub struct Shift { base: i32 }

impl Shift {
    pub fn new() -> Self { Shift { base: 0 } }

    #[contract(ensures = "result == x + self.base")]
    pub fn add(&self, x: i32) -> i32 { x + self.base }

    #[contract(ensures = "result == x * 2")]
    pub fn bump(&mut self, x: i32) -> i32 { self.base = x; x * 2 }
}

pub struct NoCtor { k: i32 }

impl NoCtor {
    pub fn with_k(k: i32) -> Self { NoCtor { k } }

    #[contract(ensures = "result == x % 7")]
    pub fn rem(&self, x: i32) -> i32 { x % 7 }
}
'@
    Write-Text (Join-Path $mp 'src\lib.rs') $mlib
    $mg = Run-Deed @('gate', '--crate', $mp, '--samples', '50')
    Check '实例方法：类型有 new() 时真被抽样（可达 3/5）' 1 @('可达 3/5') $mg
    Check '实例方法：&self 判 tested' 1 @('tested   ✓ pub add') $mg
    Check '实例方法：&mut self 判 tested（要能可变绑定）' 1 @('tested   ✓ pub bump') $mg
    Check '实例方法：造不出实例时点名类型，不许静默跳过' 1 @('类型 NoCtor 没有可用的构造入口') $mg

    # 9 方法违约必须抓得住，而且要点名到 `Shift::add`——只知道「有 1 个违约」等于不知道改哪儿。
    Write-Text (Join-Path $mp 'src\lib.rs') ($mlib.Replace('result == x + self.base', 'result == x + self.base + 1'))
    $mg2 = Run-Deed @('gate', '--crate', $mp, '--samples', '50')
    Check '实例方法：违约时判红并点名到方法' 1 @('Shift::add') $mg2
    Write-Text (Join-Path $mp 'src\lib.rs') $mlib

    # 10 带参构造：`Foo::new(id: u32)` 的构造参数只要在射程内，就摇出来用。
    #    真实代码里 `new(capacity)` 比 `new()` 常见，只认无参等于只覆盖一半类型。
    #    反过来说是：构造参数摇不出来（自定义 struct / &Path）就不认，理由和「不替作者编业务」一致。
    $cp = Join-Path $tmp 'ctor'
    New-Item -ItemType Directory -Force -Path (Join-Path $cp 'src') | Out-Null
    Write-Text (Join-Path $cp 'Cargo.toml') @"
[package]
name = "ctor_probe"
version = "0.1.0"
edition = "2021"

[dependencies]
deed-macros = { path = "$macroPath" }
"@
    Write-Text (Join-Path $cp 'src\lib.rs') @'
use deed_macros::contract;

pub struct Counter { n: u32 }

impl Counter {
    pub fn new(n: u32) -> Self { Counter { n } }

    #[contract(ensures = "result == self.n + x")]
    pub fn add(&self, x: u32) -> u32 { self.n + x }
}

pub struct Opaque { cfg: String }

impl Opaque {
    pub fn from_cfg(cfg: String) -> Self { Opaque { cfg } }

    #[contract(ensures = "result == x")]
    pub fn echo(&self, x: i32) -> i32 { x }
}
'@
    $cg = Run-Deed @('gate', '--crate', $cp, '--samples', '50')
    Check '实例方法：构造参数在射程内就能造（带参 new）' 1 @('tested   ✓ pub add') $cg
    Check '实例方法：不叫 new/default 的构造一律不认' 1 @('类型 Opaque 没有可用的构造入口') $cg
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
        if ($Show -and $c.out) { $c.out.TrimEnd() -split "`n" | Select-Object -Last 14 | ForEach-Object { "       | $_" } }
    }
}
""
if ($fail -eq 0) { "Rust 够不着：{0} 项全部符合" -f $cases.Count; exit 0 }
"Rust 够不着：{0}/{1} 项不符合" -f $fail, $cases.Count
exit 1

