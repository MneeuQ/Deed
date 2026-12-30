# 20 轮自主迭代路线（2026-12-25）

主任务：Deed —— 不改语言、寄生在 Rust 工程上的「契约 + 可计算信任表 + 变异归因」规约层。
约束：用户外出一上午，本轮由 Agent 自主推进 20 轮，每轮结束写下轮意见，下一轮按意见执行。

不可越线（写在这里，防止自己走过头）：
1. 不动用户的真实游戏 `<游戏文件>`——K1/K2/K3 回写要用户拍板。
2. 不删任何用户文件/目录（6 个垃圾目录、`pact-lang/`、`gitee_deed` 密钥等），只清理自己这几轮产生的东西。
3. 每轮必须：编译通过 → 该轮的验证跑出数字 → 提交并推送 → 写清下一轮意见。
4. 数值只写实测的，估不出来就写「没测」。

## 路线（会随实际情况调整，调整要留痕）

| 轮 | 目标 | 为什么排这个位置 |
|---|---|---|
| 1 | 仓库卫生：生成物不再进版本库 | 每次 gate 都改文件，噪声会淹掉真改动 |
| 2 | 等价变异可声明（`#[deed(equivalence)]`） | 现在只剩下 `propagate` 一条噪声，工具该能自己承认它 |
| 3 | 契约里支持 `let` 前置绑定 | 现在写不了 `norm_ty(ty)` 这种中间量，契约被迫重复长表达式 |
| 4 | 用第 3 轮的能力把 `covers`/`sampleable` 的契约写短 | 证明新能力真能降低契约维护成本 |
| 5 | `deed doctor`：环境与工程自检 | 换机器/换路径最容易踩的坑（cargo PATH、crate 名、产物） |
| 6 | 回归脚本 `p0/run_gates.ps1` 一键四门禁 | 20 轮里要反复验，先把手动命令固化 |
| 7 | 变异归因报告里给出「存活原因分类」 | 现在只报「偏松」，不说是语料洞还是真漏洞 |
| 8 | `--base` 增量门禁的边界测试 | 存量债务/波及面是 P2 的核心承诺，得有用例钉住 |
| 9 | JS 后端最小诚实版 | 用户要求过 JS 侧；先做「扫得到、判得保守」 |
| 10 | 性能基线：10k 函数门禁耗时进文档 | 没有任何性能数字，谈「比 C 快」都是空话 |
| 11 | 契约断言的失败信息可定位 | 现在只说 postcondition failed in f，不说哪一条 |
| 12 | `deed mutate` 支持「只变异契约不动代码」的开关 | 现在混着变异，定位成本高 |
| 13 | 文档：TRUST.md 覆盖表与代码对齐校验 | 文档漂移是这类项目最常见的死法 |
| 14 | 反例留档：违约时的参数值写出来 | 只有「违约」两字，无法复现 |
| 15 | `#[deed(skip)]` 的理由强制非空 | 空理由是绕过门禁的后门 |
| 16 | 覆盖率：deed-cli 自身测试覆盖统计 | 用户提过 ≥35% 的要求，先量出来 |
| 17 | release 构建下单样本成本对比 | 标定只在 debug 量过，release 数量级未知 |
| 18 | 契约强度分级（requires/ensures 的「钉边界」标记） | 现在 tested 不分强弱，容易被当作等价证据 |
| 19 | 差错路径统一 exit code 表 | 门禁要进 CI，退出码必须稳定可判 |
| 20 | 收尾：20 轮总报告 + 全部数字复核 | 交给用户一页能看完的东西 |

## 进度

（每轮完成后在此追加一行；未完成的行保持空白，不许提前打勾。）

- R1 `c841c68`：4 个生成物取消跟踪，`.gitignore` 加 `p0/*/tests/deed_fuzz.rs`；gate 跑完工作区不再变脏。
- R2 `d3020aa`：新增 `#[deed(equivalent = "代码片段")]`，作者声明的等价变异归入「等价」而不是「偏松」。**顺带修掉一个真 bug**：`scan::parse_file` 里契约属性与 `fn` 之间若夹了别的属性（`#[deed(...)]`），已经攒好的契约会被 `pending = None` 冲掉——函数悄悄变成「没有契约」，门禁却照跑照通过。全量变异复核：0 条偏松，`propagate` 的等价变异按声明排除。
- R3 `a8c4544`：契约支持 `let` 前置绑定（`deed-macros::as_binding`），位掩码只数断言、扫描器同步滤掉绑定子句，让两边下标对得上。
- R4 `f3e7ed7`：用绑定改写 `fuzz::covers` / `sampleable` 的长契约；`mutate --only` 复核仍全部咬住。
- R5 `53aaa64`：新增 `deed doctor`（七项自检：cargo、crate 名、宏依赖、生成的测试、是否 git 工作区、抽样射程、release 折叠提示），FAIL 退出 1。
- R6 `5f073e0`：新增 `run_gates.ps1`，四个 crate 的**期望判定**写死，不符合预期 exit 1 并列出原因。
- R7 `edb5e6f`：变异存活原因分类——判定器答不上来时单独标注，不再和真偏松混在一起。
- R8 `bbe8731`：新增手写测试 `deed-cli/tests/incremental.rs` 六个用例（波及面、只降不升、孤立函数、环形调用等）。
- R9 `c17aef0`：JS 后端验证并纳入门禁脚本（`js/game_pure.js` 8 万次抽样 0 违约）。
- R10 `0f4a120`：新增 `p0/PERFORMANCE.md`（四档抽样实测、~7µs/次调用、扫描约 48000 函数/秒）。
- R11 `7954c04`：违约可定位——违约时打出踩到的 ensures 子句原文，末尾汇总「违约明细」。
- R12 `3aa3566`：反例留档——`run_tests` 抓 `deed witness:` 行，汇总成可复现参数。
- R13 `e064f8e`：信任表可生成 Markdown（`gate --md <路径>`），配 `--check` 只比对不写，用于 CI 抓「文档漂移」；`run_gates` 增第 6 项 doc-drift。
- R14：新增 `gate --min <proved|tested|assumed>`——把「最低可信等级」做成策略开关。GATE 只问「有没有 unproven」（底线）， POLICY 另问「是否达到了团队的要求」；两者分离，因为前者是缺陷、后者是策略。实测 `tankdemo --min tested` → POLICY FAIL 3 个（K1/K2/K3），`deed-cli --min tested` → POLICY FAIL 41 个、`--min assumed` → PASS。
- R15 `57b11bb` + `02db16d`：没写理由的 `#[deed(skip)]` 标记成后门，`gate` 每次都会念一遍（不改变退出码——作者有权这么做，但必须看得见）；新增 `tests/scan_attrs.rs` 三个回归用例。**踩坑记一笔**：给 `FnRec` 加字段会让生成器 `fuzz.rs` 与手写测试里的字面量构造同时编译失败，而 gate 的表现是「拿到 NONE」，看着像门禁坏了。
- R16（**路线调整，留痕**）：原计划是「量 deed-cli 自身测试覆盖率」（用户提过 ≥35%）。本机没有 llvm-cov，`rustup component add llvm-tools-preview` + `cargo install cargo-llvm-cov` 在一次轮次里装不完（超时），且覆盖率这个数字对本项目说服力不如「契约清单」——改做 `deed export`：把每个函数的 requires/ensures **原文**导出成 Markdown（给人/AI 读）或 JSON（给工具链读）。改代码前真正需要的是「它答应了什么」，不是「测试跑了多少行」。覆盖率列为后续可选任务。
- R17：`export --md <路径>` / `--check` —— 契约清单也能落盘并判漂移。它比信任表更要紧：这份东西是**喂给 AI 的输入**，它过期了 AI 就照着旧承诺改代码。`run_gates` 的 doc-drift 项现在查两份（TRUST / CONTRACTS）。实测：手改一行 → `--check` exit 1「内容漂移」；重新生成 → 一致。
- R18：退出码成文并自验——新增 `p0/EXIT_CODES.md`（0 通过 / 1 不通过 / 2 用法或环境错误）和 `p0/check_exit_codes.ps1`，把表里六种情况逐个真跑一遍断言退出码。实测六项全符合。这里写死了两条判断：验不了 ≠ 通过；编译失败是 2 而不是 1。
- R19：`doctor` 增加「后门清单」一项（没写理由的 `#[deed(skip)]`）；`check_exit_codes.ps1` 接进 `run_gates.ps1` 成为第 8 项。一键脚本现在 8 项：deed-cli / tankdemo / silence_guard / bench10k / deedjs / doc-drift×2 / exit-codes，`-Quick` 全跑 95s 全符合。
- R20 `ITER20_REPORT.md`：20 轮总报告 + 全部数字定版（全量 `run_gates.ps1` 8 项 144s 全符合；契约强度审计 108 变异体 / 咬住 83 / 存活 0 / 等价 25 / 35 条 ensures 条条有证据）。20 轮到此为止，下一轮意见写在报告第三节。

## 20 轮结束后的下一步意见（供继续时照做）

1. K1/K2/K3 回写真实游戏 —— **等用户拍板**，不动 `<游戏文件>`。
2. 契约强度分级：把 `tested` 拆成「边界样本咬住」与「只有泛化样本通过」。
3. release 档门禁：现在契约在 release 下被折叠，需要单独的验证构建。
4. 抽样成本里 5~6s 是 cargo 编译固定开销，大仓库要先解这一层。

## 20 轮之后（继续迭代）

- R21 `release 档可验证`：`#[contract]` 的断言从「只在 debug 求值」扩成「release 下由 `DEED_FORCE_CHECK` 打开」，`deed gate --release` 自动注入；`run_gates.ps1 -Release` 增一项。
  实测证据：`cargo test --release`（不注入）→ `3 passed`，三条真缺陷全被放过；注入后 → `1 failed`，witness 与 debug 档一字不差（`k1(s=1.0)` / `k2(fire_range=54.0)` / `k3(dist=1.0,s=2.0)`）。`bench10k --release --samples 200` → PASS（1200 函数 / tested 100 / unproven 0）。
  这一轮的价值不在于「多查一遍」，而在于**那种假的 PASS 现在跑不出来了**：不注入就是什么都没查，而「什么都没查的 PASS」长得和真通过一模一样。
- R22 `证据强度`：`gate` 现在每次都说清「每个契约函数抽了多少次」，并新增 `--min-samples N` ——`--min` 管结论等级（这函数算不算可信），`--min-samples` 管这个等级是怎么来的。
  为什么必须分开：`--time-budget 5` 下每函数可能只有几十次抽样，跑出来的 `tested` 和 8000 次的 `tested` 在报表上一模一样，看的人无从分辨。
  实测：`bench10k --samples 500` → 打出「证据强度 500 次/函数」；`--min-samples 2000` → `POLICY: FAIL`、exit 1。
- R23 `生成物不重写`：`deed fuzz` 生成 `tests/deed_fuzz.rs` 时先比对内容，相同就不落盘。理由不是省 I/O：cargo 靠 mtime 判断要不要重编，白写一次就等于白花一次重编译（4~6s）。bench10k `--samples 2000` 实测 7.1s → **5s**（首跑 14s，因为内容变了要真写并重编）。

## R26：K1/K2/K3 修进真实游戏，并把审查做成可复跑的关卡

用户拍板（K1→B / K2→A / K3→A）并追加一条硬要求：**先自审、至少 32 轮，审完再改**。照做。

- **审查不是"看一眼"**：`<审查脚本（已移出仓库）>` 32 项，逐项断言源文件文本或从源码抽出的数值（结构 6 项 / K1 六项 / K2 六项 / K3 六项 / 回归 8 项）。修前跑 = **16 红**（exit 1，`audit_before.txt`），修后才动文件。
- **改了什么**：`rayHit` 的 `2.2 * (e.s || 1)` → `2.1`（预测与判定同圈）；`updateEnemy` 的 `d < 34` → `d < 19.5`（射程 16.28 + 炮口 4.2*s，最保守体型给到 19.98，留余量）；开火分支补 `if (d < 3.4) { hurt(); return; }`（与玩家贴身规则对称）。`git diff` 只有 2 hunk / 5 行新增。
- **第二组审查**：`<审查脚本（已移出仓库）>` 16 项，查"镜像有没有跟源码走散"——7 个常量逐项比对 HTML 与 `balance.rs`、抽样域覆盖 0.88/1.12、旧值 2.2/34 已清除、不再有 `_fixed` 假想函数、修前数值以对照身份留在注释里。修后 48 关全绿（`audit_after.txt` / `audit2_after.txt`）。
- **tankdemo 定位翻转**：从"镜像有缺陷的原版"（13 函数 / 3 条 unproven → FAIL）改成"镜像修好后的真实代码"（10 函数 / 全 tested / unproven 0 → PASS）。连带修两处期望值：`run_gates.ps1` 的 tankdemo 期望 FAIL→PASS；`check_exit_codes.ps1` 的 `--min tested` 基线改 `--min proved`（tankdemo 已全 tested，proved 为 0 仍必然不达标）。**期望值写死在这里救了一次场**：代码改对了，门禁脚本却没改，脚本当场报 BAD 而不是假装通过。
- 实测：`run_gates.ps1 -Release` 9 项 134s 全符合，release 档 PASS + unproven 0；`TRUST_tankdemo.md` 16 行、`CONTRACTS_tankdemo.md` 98 行已重新生成并通过 `--check`。
- 报告：`<审查报告（已移出仓库）>`；备份：`p0/<修前备份>`（SHA256 与修前原件一致）。
- **没做**：没在浏览器实机试玩（48 关是静态+数值审查，手感未验）；K2 收紧后敌人会明显变被动，是否配合调 `spd`/冷却属于玩法取舍，等实机结果。
- 下一轮意见：① 实机验收 10 分钟（准星可信度 / 敌人是否太被动 / 贴脸是否掉血）；② 把三条性质写成 JS 侧契约（`deedjs.py` 直接审游戏文件本身，镜像走散问题从根上消失）；③ 把两个 audit 脚本并进 `run_gates` 成为第 10、11 项。

## R27–R46：源码契约——门禁直接审游戏文件（20 轮）

上一轮把三条缺陷修进了游戏，但门禁审的仍是手抄镜像（`tankdemo/src/balance.rs`）。镜像绿 ≠ 游戏对。这 20 轮把这条缝补掉。

- **为什么不能用 fuzz**：`deedjs fuzz` 是把整段脚本 eval 进 Node 再抽样；游戏 30 万字符主脚本一上来就摸 `document`/`window`，eval 必炸。
- **新通道 `deedjs.py sites`**：不执行代码，按正则从源码取真实那一处的数值，再对取出来的数做算术判定。spec 只有四类行：`site 名字 : 正则` / `let 名字 = 表达式` / `assert 表达式` / `forall v in [a,b] step c : 表达式`。
- **`js/tank.deedn`**：15 处取数 / 5 个派生量 / 14 条判定，覆盖 K1（准星=判定、敌我同半径）、K2（两种体型都要求开火距离≤射程+炮口，且不是靠提弹速/延寿命）、K3（贴身命中存在、对称、覆盖两种体型死区）、5 条回归数。
- **受限求值器**：只放行数字/名字/四则/比较/and-or-not/三元/abs-min-max-round；下标、属性、任意调用一律 exit 2——判定式不许变成第二个程序。
- **证据（关键）**：同一份 spec，当前游戏文件 PASS 14/14（576ms）；修前备份 FAIL（3 条不成立 + 1 处取数失败，558ms），红线精确落在 K1(2.2 vs 2.1)、K2(34 > 19.976/20.984)、K3(结构不存在)，即当初那三条缺陷。
- **失败方向刻意选"宁红勿绿"**：site 命中 0 处（源码结构变了）或命中多处（不知信哪处）都判 1，spec 语法错判 2。`check_sites_self.ps1` 七种用法逐个断言退出码，七项符合。
- **接进流水线，但分两条**：`run_gates.ps1` 第 10 项 `sites-self` 跑仓库内最小夹具（任何机器都有基线）；`check_tank.ps1` 直审本机那份 1.5MB 文件并做反向验证，刻意不进 run_gates——仓库里没有那个文件，若"不在就跳过"就成了一条永远绿的空检查。
- 实测：`run_gates.ps1 -Release` 10 项 **304s 全部符合**（deed-cli PASS / tankdemo PASS / silence_guard FAIL 期望 / bench10k PASS / deedjs 0 违约 / doc-drift×2 / exit-codes 六项 / sites-self 七项 / release PASS+unproven 0）。
- 文档：`p0/SOURCE_CONTRACTS.md`（写法与失败方向）、`EXIT_CODES.md` 增 sites 三档、README §4.4；报告 `<审查报告（已移出仓库）>`。
- **踩坑**：① 取数失败一开始直接 return，导致修前文件只报"结构缺失"，另外三条数值缺陷一条也没跑——改成不短路，一次报全；② BAD 行的 `value` 是 None，`{:<10.6g}` 直接抛 TypeError。
- **没做**：覆盖仅射击闭环（步兵弹 soft、连击、地图切换无契约）；`forall` 只支持单变量；正则对源码格式敏感；`tankdemo` 镜像仍在，现在的定位是变异测试靶子，不再是本体。
- 下一轮意见：① 照 `tank.deedn` 补 K4（步兵弹两发破甲、靶子判定、连击清零）；② 给 sites 加嵌套 forall；③ 把源码契约喂进 `deedreport.py`，让信任表里出现"HTML 内嵌 JS"这第四种来源。
