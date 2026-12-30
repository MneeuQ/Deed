# 四项门禁一键跑（Windows）
#
# 期望结果写死在脚本里，不是「跑完看一眼」——门禁一旦被人肉判读，
# 第一次误读之后就会一直误读。
#
#   .\run_gates.ps1              用默认抽样数
#   .\run_gates.ps1 -Quick       抽样数降到 1/4，只用于改完代码冒烟
#   .\run_gates.ps1 -Mutate      额外跑一遍全量变异（约 2 分钟）
#
# 退出码：0 全部符合预期 / 1 有不符合 / 2 环境错误

param(
    [switch]$Quick,
    [switch]$Mutate,
    # release 档要单独编译一遍（契约默认在 release 被折叠，靠 DEED_FORCE_CHECK 打开），
    # 默认不开，因为它是给「要进发布流水线」时用的。
    [switch]$Release
)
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

# 先显式重建 deed 自己，再开始测。
# 理由：pull 完源码是新的、target 里是旧二进制时，第一次 gate 会让 cargo 顺手重编 bin，
# 而那个 bin 正是正在运行的 deed.exe —— Windows 上文件被占用，编译失败，
# 表现为「测试没跑起来（编译失败？）」，看起来像业务代码坏了，其实是自己踩自己。
# 单独先编译一次（此刻没有 deed 在跑），这个问题就不会以假红的形式出现。
$build = & cargo build --quiet --manifest-path (Join-Path $root 'Cargo.toml') --bin deed 2>&1 | Out-String
if ($LASTEXITCODE -ne 0) {
    "环境错误：deed 自身编译失败，下面的门禁无从谈起。"
    $build
    exit 2
}

# crate → 期望(判定, 关键数字说明)
$expect = @(
    @{ Crate = 'deed-cli';      Gate = 'PASS'; Samples = 6000; Why = '77 个函数，unproven 必须 0' },
    @{ Crate = 'tankdemo';      Gate = 'PASS'; Samples = 6000; Why = '游戏源码已修 K1/K2/K3，镜像必须全 tested、unproven 0' },
    @{ Crate = 'silence_guard'; Gate = 'FAIL'; Samples = 1000; Why = '参数类型不可抽样 → 必须 unproven，不许算通过' },
    @{ Crate = 'bench10k';      Gate = 'PASS'; Samples = 2000; Why = '1200 个函数，快照仓库不许有未兑现契约' }
)

$fails = @()
$swAll = [Diagnostics.Stopwatch]::StartNew()

foreach ($e in $expect) {
    $n = if ($Quick) { [Math]::Max(500, [int]($e.Samples / 4)) } else { $e.Samples }
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $out = & .\deed.cmd gate --crate $e.Crate --samples $n 2>&1 | Out-String
    $sw.Stop()

    $verdict = if ($out -match 'GATE:\s*(PASS|FAIL)') { $matches[1] } else { 'NONE' }
    $counts = if ($out -match '(\d+) 个函数 · 扫描') { $matches[1] } else { '?' }
    $ok = $verdict -eq $e.Gate
    $mark = if ($ok) { 'OK  ' } else { 'BAD ' }
    "{0} {1,-14} {2,-6} (期望 {3})  {4,6}s  函数 {5}" -f $mark, $e.Crate, $verdict, $e.Gate, [int]$sw.Elapsed.TotalSeconds, $counts
    if (-not $ok) {
        $fails += "$($e.Crate)：拿到 $verdict，期望 $($e.Gate)（$($e.Why)）"
    }
}

# JS 后端（deedjs.py）：契约挂在注释里，跑 Node 抽样。
# 期望 0 违约——这和 Rust 侧 tankdemo 的 FAIL 是两种东西：
# 一边是「契约写对了、实现没兑现」，一边是「实现兑现了契约」，都要有基线。
$jsFile = Join-Path $root 'js\game_pure.js'
if (Test-Path $jsFile) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $out = & python (Join-Path $root 'deedjs.py') fuzz --file $jsFile --samples $(if ($Quick) { 5000 } else { 20000 }) 2>&1 | Out-String
    $sw.Stop()
    $v = if ($out -match 'VIOLATIONS\s+(\d+)') { [int]$matches[1] } else { -1 }
    $mark = if ($v -eq 0) { 'OK  ' } else { 'BAD ' }
    "{0} {1,-14} {2,-6} (期望 0)  {3,6}s" -f $mark, 'deedjs', "$v 违约", [int]$sw.Elapsed.TotalSeconds
    if ($v -ne 0) { $fails += "JS 后端：$v 违约（$($out.Trim().Split("`n")[-1])）" }
} else {
    "SKIP deedjs        没找到 js\game_pure.js"
}

# 文档漂移检查：信任表是生成物，代码改了没重新生成就要报出来。
# 文档不会编译失败，所以必须有人（或这条检查）替它说话。
$mdChecks = @(
    @{ Crate = 'tankdemo'; File = 'TRUST_tankdemo.md'; Kind = 'gate' },
    @{ Crate = 'tankdemo'; File = 'CONTRACTS_tankdemo.md'; Kind = 'export' }
)
foreach ($m in $mdChecks) {
    if (-not (Test-Path $m.File)) { continue }
    if ($m.Kind -eq 'export') {
        $out = & .\deed.cmd export --crate $m.Crate --md $m.File --check 2>&1 | Out-String
    } else {
        $out = & .\deed.cmd gate --crate $m.Crate --samples 300 --md $m.File --check 2>&1 | Out-String
    }
    $ok = $out -match '与代码一致'
    $mark = if ($ok) { 'OK  ' } else { 'BAD ' }
    "{0} {1,-14} {2}" -f $mark, 'doc-drift', $m.File
    if (-not $ok) { $fails += "内容漂移：$($m.File) 与代码不一致（重跑：deed $($m.Kind) --crate $($m.Crate) --md $($m.File)）" }
}

# 退出码自检：门禁要进 CI，而 CI 只认退出码。
# 放进一键脚本的理由和上面一样的——「表里写了」和「真的是这样」中间隔着一次运行。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_exit_codes.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'exit-codes', $(if ($ok) { '六项符合' } else { '与表不一致' })
if (-not $ok) { $fails += "退出码：check_exit_codes.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# 源码契约引擎自检（deedjs sites）：七种用法逐个断言退出码。
# 一个「永远 PASS」的检查器与没有检查器长得一模一样，所以引擎本身也要有基线。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_sites_self.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'sites-self', $(if ($ok) { '八项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "源码契约引擎：check_sites_self.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# 台账通道（豁免 / 增量）：把门禁接进别人仓库的两把钥匙。
# 单列一项，因为这两样静默失效时最有欺骗性——门禁看着还是绿的，实际已经不再拦新债。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_ledger.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'ledger', $(if ($ok) { '八项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "台账通道：check_ledger.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# 自举通道（deed init）：新仓库不写 spec 也能接入。
# 这一项坏掉的方式最隐蔽——提不出规则却返回 0，用户以为接好了，门禁里其实空空如也。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_init.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'init', $(if ($ok) { '二十一项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "自举通道：check_init.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# Rust 侧豁免台账（--waive）：exit 0 但屏幕还写 GATE: FAIL 是个真实发生过的坑。
# 坏掉的方式是「两种说法不一致」，所以这一项同时看退出码和屏幕上的 GATE 行。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_waive.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'waive', $(if ($ok) { '六项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "Rust 豁免：check_waive.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# 「够不着」口径（check_unreach）：写了契约却一次没跑，是 Deed 最该怕的那种假绿。
# 2026-12-26 之前 `&self` 方法 / async / unsafe 会被 covers() 静默挡掉，表上只剩一行 assumed，
# 看着和「没写契约」一模一样；而 async/unsafe 更糟——它们能通过 sampleable，被生成进
# tests/deed_fuzz.rs，cargo test 编译失败，整个门禁 exit 2，什么都判不了。
# 这一项钉三件事：原因要写在表上、有契约要判红、抽不到的入口不许进生成物。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_unreach.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'unreach', $(if ($ok) { '二十二项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "够不着口径：check_unreach.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# Python 后端（deedpy.py）：第三个语种。接了它，同一套契约思路才不是 Rust/JS 的偶然产物。
# 坏掉的方式：Python 没桩却报 PASS（抽样器空转），所以断言里专有一条「mutate 认得松」。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_py.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'python', $(if ($ok) { '五十六项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "Python 后端：check_py.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# 三语种同一批真 bug（py_demo）：Rust 有 tankdemo、JS 有 game_pure.js，Python 侧也要有同构的一份。
# 它不是「再测一次引擎」，而是测**同一个错在第三个语种上会不会被同一个口径抓住**：
# K1/K2 的「改前版本必须红」要是抓不住，说明 Python 契约是装饰品。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_pydemo.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'pydemo', $(if ($ok) { '十项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "Python 镜像：check_pydemo.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# JS 驱动生成（check_jsfuzz）：三件事都是真实踩到的——参数名叫 s 时 PRNG 状态被遮蔽（TDZ 直接崩）、
# 业务区间窄到抽样进不去（RUN 0 SAMPLES 却判绿）、以及修完这两处之后真违约仍然要红。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_jsfuzz.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'jsfuzz', $(if ($ok) { '十项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "JS 驱动：check_jsfuzz.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# 跨文件配对（agree）：A 处写的口径，B 处必须按同一口径读。
# 这类断裂编译得过、单测各测各的也过，所以「一致时必须绿」和「不一致时必须红」都要断言。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_agree.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'agree', $(if ($ok) { '二十五项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "跨文件配对：check_agree.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# 项目级信任表（deedreport.py）：三个语种合成一张表。
# 它最容易犯的错不是算错数，而是把没有证据的地方显示成绿的——0 契约的模块不进表（覆盖率变 100%）、
# 0 函数的层显示 PASS、判定式跑不起来被记成 tested。这三条各有一条断言，所以它必须自己先红过。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_report.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'report', $(if ($ok) { '十七项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "信任表：check_report.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

# 补契约清单（contract_backlog.py）：下一步该给谁写契约的排序器。
# 它不参与判定，只指方向，但方向错了代价最大——把人送去写「抽样器够不着」的函数，
# 写了也不会被验，等于白干一天。所以它自己也要有基线：JS 侧认得出软光混合、
# Python 侧不把已写契约的排进待办、纯 Python 目录按 --lang js 扫要如实说没有。
$out = & pwsh -NoProfile -File (Join-Path $root 'check_backlog.ps1') 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
$mark = if ($ok) { 'OK  ' } else { 'BAD ' }
"{0} {1,-14} {2}" -f $mark, 'backlog', $(if ($ok) { '八项符合' } else { '退出码不符' })
if (-not $ok) { $fails += "补契约清单：check_backlog.ps1 报不一致（$($out.Trim().Split("`n")[-1])）" }

if ($Release) {
    # release 档：不注入 DEED_FORCE_CHECK 的话，`debug_assert!` 全被剥掉，
    # 跑出来的 PASS 是「什么都没查」的 PASS——这一项就是拦这个的。
    # K1/K2/K3 已修进游戏源码，所以现在期望是 PASS；分辨力由「unproven 必须 0」承担：
    # 契约要是被折叠掉了，函数会掉到 unproven，这条就红。
    $out = & .\deed.cmd gate --crate tankdemo --samples 300 --release 2>&1 | Out-String
    $v = if ($out -match 'GATE:\s*(PASS|FAIL)') { $matches[1] } else { 'NONE' }
    $unp = if ($out -match 'proved \d+ / tested \d+ / assumed \d+ / unproven (\d+)') { [int]$matches[1] } else { -1 }
    $ok = ($v -eq 'PASS') -and ($unp -eq 0)
    $mark = if ($ok) { 'OK  ' } else { 'BAD ' }
    "{0} {1,-14} {2,-6} (期望 PASS, unproven 0)  unproven {3}" -f $mark, 'release', $v, $unp
    if (-not $ok) { $fails += "release 档：拿到 $v / unproven $unp（契约在 release 下没被强制检查）" }
}

if ($Mutate) {    $out = & .\deed.cmd mutate --crate deed-cli --max-per-fn 3 --budget 36 --samples 5000 2>&1 | Out-String
    $sw.Stop()
    $weak = if ($out -match '(\d+) 个函数的契约偏松') { [int]$matches[1] } else { 0 }
    if ($out -match '本轮测到的契约都能咬住') { $weak = 0 }
    $mark = if ($weak -eq 0) { 'OK  ' } else { 'BAD ' }
    "{0} {1,-14} {2,-6} (期望 0)  {3,6}s" -f $mark, 'mutate', "$weak 条偏松", [int]$sw.Elapsed.TotalSeconds
    if ($weak -ne 0) { $fails += "变异测试：$weak 条契约偏松（看上面的函数名）" }
}

$swAll.Stop()
""
"总耗时 {0:N0}s" -f $swAll.Elapsed.TotalSeconds
if ($fails.Count -gt 0) {
    ""
    "不符合预期："
    $fails | ForEach-Object { "  - $_" }
    exit 1
}
"全部符合预期"
exit 0

