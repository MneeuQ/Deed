# 统一编码：GBK/UTF-8 混用会让中文断言静默失配（曾导致整片 check 假红）
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
# 退出码契约的自我验证
#
# 门禁要进 CI，CI 只认退出码——所以「哪种情况返回几」必须是可验证的事实，
# 不能是文档里一句话。这个脚本把表里的每一行都真跑一遍。
#
#   0 通过 / 1 不通过（有未兑现契约、策略不达标、内容漂移）/ 2 用法或环境错误
#
# 用法：.\check_exit_codes.ps1     退出码 0 全部符合 / 1 有不符合

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
# 工具链位置：DEED_CARGO_BIN > CARGO_HOME\bin > 用户级 .cargo\bin，找不到就交给 PATH
$cargoDir = if ($env:DEED_CARGO_BIN) { $env:DEED_CARGO_BIN } elseif ($env:CARGO_HOME -and (Test-Path (Join-Path $env:CARGO_HOME "bin\cargo.exe"))) { Join-Path $env:CARGO_HOME "bin" } elseif ($env:USERPROFILE -and (Test-Path (Join-Path $env:USERPROFILE ".cargo\bin\cargo.exe"))) { Join-Path $env:USERPROFILE ".cargo\bin" } else { "" }
if ($cargoDir) { $env:Path = "$cargoDir;$env:Path" }

$cases = @(
    @{ Name = 'PASS 的 crate';      Want = 0; Args = @('gate', '--crate', 'bench10k', '--samples', '20') },
    @{ Name = '有违约的 crate';     Want = 1; Args = @('gate', '--crate', 'silence_guard', '--samples', '20') },
    # tankdemo 已全 tested，proved 为 0 → 拿 proved 当门槛必然不达标（策略判定的基线）
    @{ Name = '--min 策略不达标';   Want = 1; Args = @('gate', '--crate', 'tankdemo', '--samples', '20', '--min', 'proved') },
    @{ Name = '--check 文件缺失';   Want = 1; Args = @('export', '--crate', 'tankdemo', '--md', 'nope_不存在.md', '--check') },
    @{ Name = '目录里没有 Cargo.toml'; Want = 2; Args = @('gate', '--crate', '../js') },
    @{ Name = '未知子命令';         Want = 2; Args = @('bogus') }
)

$bad = 0
foreach ($c in $cases) {
    & .\deed.cmd @($c.Args) > $null 2>&1
    $got = $LASTEXITCODE
    $ok = ($got -eq $c.Want)
    if (-not $ok) { $bad++ }
    "{0} {1,-22} 期望 {2}  实际 {3}" -f $(if ($ok) { 'OK  ' } else { 'BAD ' }), $c.Name, $c.Want, $got
}

if ($bad -gt 0) {
    ""
    "$bad 项退出码与 EXIT_CODES.md 不一致"
    exit 1
}
"六项退出码全部符合 EXIT_CODES.md"
exit 0

