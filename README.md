# Deed（契）—— 把「这段代码现在可信到什么程度」算成一个数

[![CI](https://github.com/MneeuQ/Deed/actions/workflows/deed.yml/badge.svg)](https://github.com/MneeuQ/Deed/actions/workflows/deed.yml)

> **Deed** /diːd/：契据、文书；同时也是"行为、事迹"。一个词指着两半——**契约**（规定什么算做对了的那份文书）与**行为**（可丢弃、可替换的实现）。
> 中文名：**契**。
>
> **English README:** [`README.en.md`](README.en.md)（一页版，面向英文读者）

![deed gate：一个写错的 crate 判红，修好后判绿](docs/demo.gif)

**它是干什么的，一句话**：不换语言、不换构建系统，给现有 Rust / JS 函数挂上可执行的契约，
然后有一个门禁回答四个问题——**这个函数守约吗？守约的检查有牙齿吗？一个坏函数会不会传染给调用者？这次改动值不值得签？**

不是第四门"更好的 Rust"。它是**寄生在现有工程里的一层规约 + 一张可计算的信任表**。

> **只想先搞清楚它是什么、亮点在哪、边界在哪、在 CI 里占哪一关？** 看 [`POSITIONING.md`](POSITIONING.md)（一页纸）。
> 本 README 是工程实录：怎么做的、踩过哪些坑、每个数字怎么来的。

---

## 一、为什么要做这个

三件事同时发生了，而现有工具只解决了一半：

1. **测试回答的是"我举的那些例子对不对"，不回答"这个系统现在可信到什么程度"。** 100% 覆盖率可以是 100% 没有断言。
2. **写代码的人正在从人变成模型。** 人的本性是不会读完 AI 写的 200 行实现的——需要的是"能不能签字"，不是"读一遍"。
3. **门槛不在"对不对"，在"有没有人验过"。** 一个函数自己测过了，但它调的那个函数没人管，它到底算不算可信？

第三点是这套东西的立身之处。同行大多在判**"这一版对不对"**：
holdtrue / gauntlet / Datadog Bound / Flux / CrossHair / Verus 判单点，
`contracts` / `upcheck` / `rattle-contracts` / `assura` 判**"写好契约之后怎么查"**、
`cargo-mutants` 判**"测试套件够不够硬"**。

**它们都假定契约已经写好了、或者测试已经写全了。**
Deed 补的是前面那一步：存量代码现在到底有多少契约、这些契约有多硬、缺口在哪，
以及——一个函数调了没人验的函数，它自己还算不算可信。

> 对照表（含「它比我强的地方」）见 [`POSITIONING.md`](POSITIONING.md) 第三节。
> 如果已知工具里已经有人把这件事算成了可传播的数，请开 issue 纠正——那说明该改的是定位，不是代码。

---

## 一·补、装一下

```bash
cargo install deed-cli        # 装出来的命令就叫 deed
```

```bash
git clone https://github.com/MneeuQ/Deed
cd Deed/p0 && cargo build --release      # → target/release/deed
```

包名叫 `deed-cli` 而不是 `deed`，是因为 `deed` 这个 crate 名在 crates.io 上已被别人占着；
你装的和敲的都还是 `deed`。稳定版 Rust 即可，无运行时依赖，运行时也不联网。

---

## 二、它现在是什么（不是设计稿，是本机跑得起来的东西）

| 组件 | 在哪 | 干什么 |
|---|---|---|
| **`deed-macros`** | `p0/deed-macros/` | Rust 属性宏 `#[contract(requires = "...", ensures = "...")]`，挂在**真实的 `fn` 上**。每条 ensures 各查一次、压进位掩码（`postcondition failed in f mask=5`），`cfg!(debug_assertions)` 包住整块 → release 下零开销 |
| **`deed`（CLI）** | `p0/deed-cli/` | `scan` 扫描契约与调用图 · `fuzz` 生成抽样测试 · `gate` 门禁（退出码）· `diff` 只算本次改动波及的子图 · `mutate` 用变异检验"契约有没有牙齿" |
| **`deedjs.py`** | `p0/deedjs.py` | JS 后端的同构实现（同样三档判定、位掩码归因、跨函数变异）；另有 `sites` 子命令做**源码契约**：不执行代码，直接对源码取值判定。`fuzz` 支持 `@param x range lo hi`，并逐函数报 `COUNT`：某个函数 0 次有效样本即判红（不是绿）。发现面覆盖三类 def——顶层 `function`、类方法（`Cls.m`，能 `new` 出来才抽）、顶层箭头函数；getter/setter 与 `constructor` 判「不该验」，嵌套 def 判够不着并给原因。`mutate`/`extract` 仍只认顶层 `function`（切方法体会得到带 `this` 的半截代码） |
| **`deedpy.py`** | `p0/deedpy.py` | Python 后端：契约写成函数上方 `# @requires/@ensures` 注释，`ast` 发现函数、白名单 `eval` 求值、确定性 LCG 抽样（与 JS 后端同种子同 witness）；`sites` 直接透传 `deedjs.py`，一份 spec 三个语种共用。`--file` 也收目录：逐模块跑并汇总，任一模块红即整仓红，解析不了的模块 exit 2（不误报通过）；`@param x range lo hi` 按业务区间抽样，一个函数 0 次有效样本判红而不是判绿 |
| **豁免台账** | `p0/deed-cli/src/cli.rs` | Rust 侧 `--waive`：`函数名 \| 到期 2026-03-31 \| 理由`，到期自动失效、没命中的条目被点名、报表与退出码**同一口径**（不会出现「退出码 0 但屏幕写 GATE: FAIL」） |
| **`deedreport.py`** | `p0/deedreport.py` | 项目级跨语言信任表：`--audit` 契约强度审计 · `--base` 增量 · `--pr` 生成可贴 PR 的 markdown · `--json` |
| **`deed-mcp.py`** | `p0/deed-mcp.py` | 零依赖 stdio MCP server（`deed_trust` / `deed_audit` / `deed_gate`），让 Claude Code、Cursor 这类 agent 直接吃到 witness |
| **CI** | `.github/workflows/deed.yml`（`.gitee/workflows/deed-gate.yml` 是同一套断言的 Gitee Go 版，只留在开发库） | 门禁进流水线，且带**反向断言**：已知有 bug 的 crate 必须 FAIL，否则说明门禁已失效 |

**关键设计选择：契约写在代码里、长在现有语言上。** 没有 `.deed` 源文件，没有新语法，没有自己的编译器后端。
一个 Rust 项目接入的方式是加一行依赖 + 在函数上加一个属性。

---

## 三、四个问题，四道门

| 问题 | 谁回答 | 怎么回答 |
|---|---|---|
| 这个函数守约吗？ | `deed gate` | 按参数类型生成抽样测试（`i32/f32/f64/&str`，以及整数族、`bool`、`String`、`&[u8]`），违约就打印 `deed witness: f(...) :: ...` 并退出码 1 |
| 守约的检查有牙齿吗？ | `deed mutate` | 把实现里的运算符、常量符号、比较方向换掉，看契约咬不咬得住。**咬不住 = 这条契约写成 `true` 也一样** |
| 一个坏函数会不会传染？ | 信任格传播 | `trust(f) = min(自身, 所有被调者)`，等级 `proved > tested > assumed > unproven` |
| 这次改动值不值得签？ | `deed diff` + 信任表 | 只看本次 diff 波及的子图，存量债务单列，避免"改了别人的锅" |

四个等级的含义，一字不改地写进报告里：

```
tested     抽样过、没违约（有证据，但不是证明）
assumed    没有契约，或没有被测到（= 沉默，不当作通过）
unproven   违约了，或者根本抽不了（参数类型在射程外）
proved     形式化证明通过 —— 还没做（见 ROADMAP）
```

> 一条硬规矩：**「没测到」不等于「通过了」**。门禁拿不到抽样证据时会 `exit 2` 说"无法判定"，
> 而不是判 PASS。仓库里 `p0/silence_guard` 就是这条规矩的常驻反例，CI 里断言它必须 FAIL。

---

## 四、跑一遍，看真实输出

### 4.1 门禁：抓真 bug 的样子

`p0/tankdemo` 是把一个真实纸艺坦克游戏的数值逻辑抽出来、挂上契约的 crate：

```powershell
cd p0
cargo build --release --bin deed
.\deed.cmd gate --crate tankdemo
```

```
TRUST REPORT (P1 / Rust)   tankdemo
13 个函数 · 扫描 1 ms · proved 0 / tested 10 / assumed 0 / unproven 3
  unproven ✗ pub k1_preview_is_sound      契约 2需/1诺   src/balance.rs:35    违约：后置条件
  unproven ✗ pub k2_fire_range_is_covered 契约 2需/1诺   src/balance.rs:77    违约：后置条件
  unproven ✗ pub k3_point_blank_gap       契约 4需/1诺   src/balance.rs:115   违约：后置条件
GATE: FAIL
```

这三条**不是造出来的作业**，是从真游戏里抓出来的三条数值缺陷（详见 `p0/A_REPORT.md`）：

| 编号 | 缺陷 | 玩家感受 |
|---|---|---|
| K1 | 瞄准预测半径 `2.2×s`，炮弹判定固定 `2.1`。boss `s=1.12` 时预测 2.464、实际 2.1 | 有一圈"看着能中、其实打空" |
| K2 | 敌人 `d<34` 就开火，但敌弹 `7.4×2.2=16.28` 射程 | 16.28–34 这段距离全是空响 |
| K3 | 敌弹出生在自身前方 `4.2×s`，玩家贴身时弹从身后出生 | 贴身是绝对安全区（玩家自己有近战兜底，敌人没有） |

### 4.2 变异：回答"契约是不是装饰"

```powershell
.\deed.cmd mutate --crate tankdemo --max-per-fn 10 --budget 500
python deedreport.py --rust tankdemo --js js/game_pure.js --deep --samples 20000 --audit --md TRUST.md
```

```
14 个带契约的函数 · 变异体 108 个 · 咬住 84 · 存活 0 · 等价已排除 24
35 条 ensures 条条都有证据——每条至少被一个变异体踩到过。
```

**存活 0** 是这张表唯一有意义的结论：每个被咬住的变异体都能归因到**第几条 ensures**
（`ray_hit_distance #0=1 #1=3 #2=5`），所以"这条契约是不是陪跑"是可查的，不靠感觉。

### 4.3 信任表长什么样

`p0/TRUST.md` 由上面的命令直接生成：

| 层 | 函数 | 契约 | 变异体 | 存活 | 等价 | 判定 |
|---|---|---|---|---|---|---|
| tankdemo (Rust) | `k3_point_blank_gap` | 4需/1诺 | 5/10 咬住 | 0 存活 | 5 等价 | strong |
| game_pure.js (JS) | `spanAt` | 1需/4诺 | 20/23 咬住 | 0 存活 | 3 等价 | strong |

### 4.4 源码契约：不执行游戏，也能审游戏本体

上面这些数都是从**镜像**（`tankdemo/src/balance.rs`）里审出来的。镜像能过门禁，不代表游戏是对的——
有人改了源码没改镜像，门禁就会给一个漂亮的假 PASS。所以又加了第四道门：

```powershell
python deedjs.py sites --file <游戏文件> --spec js/tank.deedn
.\check_tank.ps1 -Game <游戏文件> -Before <修前备份>   # 直审 + 反向验证
```

它不 `eval` 游戏（那 30 万字符的脚本一上来就摸 `document`，eval 必炸），而是**按正则从源码里取出
真实那一处的数值，再对这些数做算术判定**：

```
site preview_radius   : Math\.hypot\(rx - dx \* tt, rz - dz \* tt\)\s*<\s*([0-9.]+)
let  edge_normal      = reach + muzzle_enemy * size_normal
assert preview_radius == hit_enemy_radius
assert fire_distance <= edge_normal
```

取的是文件里那一行，所以「镜像走散」这个问题从根上消失。三种失败各有退出码：

| 情况 | 退出码 | 为什么 |
|---|---|---|
| 判定不成立 | 1 | 缺陷本身 |
| 正则命中 0 处 | 1 | 源码结构变了，契约此刻已与代码无关；算通过就是装饰 |
| 正则命中多处 / 捕获组非数字 | 1 | 不知道该信哪一处 |
| spec 语法错、判定越界（下标/属性/任意调用） | 2 | 这次运行本身没成立，不是代码缺陷 |

实测（本机，1.5MB 游戏文件）：

```
当前游戏文件   PASS  14/14 条契约   576ms
修之前的备份   FAIL  3 条不成立 + 1 处取数失败（贴身判定不存在）   558ms
```

修前文件上红的那三条，正是当初抓到的 K1/K2/K3——**同一份 spec，改前红、改后绿**，
这才叫契约有牙。引擎自身的七种错误用法也逐个断言退出码（`check_sites_self.ps1`）。

### 4.5 台账：接进一个已经红了的老仓库

上面那道门直接挂到别人的仓库上，第一次跑必然是红的——存量债务在那儿，契约还是刚写的。
所以有两条路，一条认领老债，一条只拦新债：

```powershell
# 把某一处存量违规登记成「已知、有主、到期要还」——它不再算红，但留在台账里
python deedjs.py sites --file <仓库> --spec <spec> --waive waivers.json

# 录一份基线（接受现状，退出码 0），之后只对基线里没有的新命中判红
python deedjs.py sites --file <仓库> --spec <spec> --write-base deed.base.json
python deedjs.py sites --file <仓库> --spec <spec> --base deed.base.json
```

三条硬规矩，都是为了不让门禁变成装饰：豁免 `until` 到期**自动失效**、没被用到的豁免会被点名；
基线绑定 spec 内容指纹，规则改过就拒绝旧基线；聚合判定（`count` 之类）在增量模式下输出 **SKIP 而不是假绿**。

夹具在 `sites_demo/`，八项断言在 `check_ledger.ps1`（已进 `run_gates.ps1`）。

### 4.6 跨文件配对：A 写了 2，B 按 3 读

最贵的 bug 往往不是「某个值写错了」，而是「两处各自都对、放在一起就不对」：接口承诺一页 20 条，
DAO 真去库里捞 100 条；写入端用 `setScale(2)`，报表端按三位小数展示。
它编译得过，单元测试各测各的也都过——只有把两处并排看才暴露。

spec 里加一行 `agree`，把两个 `each` 集合的口径对齐：

```
each page_write : pageSize\s*=\s*(\d+)
each page_read  : limit\s*=\s*(\d+)
agree page_write page_read
```

```powershell
python deedjs.py sites --file <仓库> --spec <spec>
#   FAIL agree page_write page_read  （page_write 独有 20；page_read 独有 100）  反例 page_write=20 @ OrderApi.java:6
# SITES: FAIL  1/1 条不成立        ← 退出码 1
```

判的是**集合差**：任何一侧出现另一侧没有的值，就是口径断裂，报表直接点名「谁独有什么值、在哪一行」。
`--json` 里给 `only_a` / `only_b`，机器也能读。

口径断裂本身可以**增量接进老仓库**：录一次基线，现状全放行，之后谁新写一个口径就红。

```powershell
python deedjs.py sites --file <仓库> --spec <spec> --write-base deed.base.json   # 接受现状，exit 0
python deedjs.py sites --file <仓库> --spec <spec> --base deed.base.json
#   OK agree page_write page_read  （无新增断裂）  另 2 处存量断裂已按基线放行
```

它的台账单元是**值**，不是行——`agree` 判的是集合差，没有"行"这回事。
两条过滤让它不至于吵人：只对基线里没有的新值判红；两侧同时新增同一个值（口径一起升级）不算断裂。

一个已知边界，写在这里而不是藏起来：`agree` 的豁免**按值记，不按行记**——

```json
{"rule": "agree page_write page_read", "side": "A", "value": 20, "until": "2026-06-30", "reason": "接口承诺值，DAO 侧待改"}
```

因为一个值可能散在十几个文件里，按行认领会逼人为同一个判断写十几条豁免，那种台账没人愿意维护。
代价是：它只能说"我认领了 A 侧的 20"，不能说"我认领了 A 侧 OrderApi.java:6 那一行"。
到期自动失效、认领了却没有命中会被点名——这两条和按行台账完全一致。

**同一个量的两种单位**是这类断裂里最难看见的一种：`timeoutMs: 3000` 与 `timeoutSeconds: 3` 本来是一回事，
不换算的话每一处正确写法都会被报成断裂——那样的规则第一天就会被人关掉。所以 `each` 支持一个换算后缀：

```
each timeout_millis : timeoutMs\s*[=:]\s*(\d+)
each timeout_secs   : timeoutSeconds\s*[=:]\s*(\d+) => 1000
agree timeout_millis timeout_secs
```

换算写在 `each` 上而不是 `agree` 上：它属于「这一侧的数怎么读」，不属于「两侧怎么比」。
报表里点名的是**换算之后**的值（`timeout_secs 独有 30000`），因为那才是真正在比的那个数。

夹具在 `sites_demo/agree/`（`bad` 必须红、`ok` 必须绿），二十五项断言在 `check_agree.ps1`。
其中特意留了两条互相咬住的断言：**换算后判一致**，和**不写换算就必须红**——后者用来证明换算不是装饰。

细节与 spec 写法：`p0/SOURCE_CONTRACTS.md`。

### 4.7 三语种一张表：Python 并进同一张信任表

`deedreport.py` 原本只合 Rust 与 JS。加 `--py` 之后，Python 后端也进同一张表：

```powershell
python deedreport.py --rust tankdemo --js js/game_pure.js --py .
python contract_backlog.py --file <目录> [--top N] [--md out.md] [--json] [--lang py|js|auto]   # 补契约清单：按「咬得住 + 跑得动」排序
```

```
TRUST REPORT   项目级（Rust + JS + Python 合并）
3 层 · 121 个函数 · 有契约 17% · proved 0 / tested 0 / assumed 121 / unproven 0
  tankdemo (Rust)             10 函数   有契约 100%   tested  0  assumed  10  unproven  0   → PASS
  game_pure.js (JS)            7 函数   有契约  57%   tested  0  assumed   7  unproven  0   → PASS
  p0 (Python)                104 函数   有契约   6%   可达 99/104   tested  0  assumed 104  unproven  0   → PASS
GATE: UNKNOWN（浅表，未验证）
  101 个函数没有任何契约（assumed），系统可信度的上限被它们按住。
  另有 4 个本来就不该验（dunder / property）：返回值不是业务结果，验了也只是假信息——这一类不算缺口。
  还有 1 个是暂时够不着（嵌套 / 构造不出实例）：抽样器进不去，就算写了契约也不会被验。
```

这就是"拿自己开刀"的那几行：表把三件事分开报了——
`→ PASS` 回答"有没有被证伪的契约"，`有契约 6%` 回答"代码里到底有几条承诺"，
`可达 99/104` 回答"这些承诺里有多少条真的能被验"。
`可达` 这一列在真实仓库上比分更重要：Python 标准库 15144 个函数里只有 **3138 个（21%）** 够得着，
其余多是方法、嵌套和 async —— 写了契约也不会被抽样验到。不标出来，读者会把它们当成已验证。
（抽样器接上「可无参构造类的实例方法」后是 **8493/15039（56.5%）**；再放行 async 与「纯赋值 `__init__` 的带参构造」后继续上抬——这个数随抽样器扩面而变，别当口径记。）

所以覆盖率给了两个口径，同表并存：

```
1 层 · 3 个函数 · 有契约 33%（可达口径 0%） · proved 0 / tested 0 / assumed 3 / unproven 0
  ur (Python)                  3 函数   有契约  33%   可达 1/3   可达覆盖   0%   tested  0  assumed   3  unproven  0   → PASS
```

全量口径回答"整个仓库有多少承诺"，可达口径回答"**能被验的那些里，承诺齐了没有**"。
两个数相等时说明这一列没起作用；差得越远，越说明该做的是让抽样器够得着，而不是继续往方法上写契约。

`--py` 只收**目录**（走 `deedpy.py scan --file <目录> --json`），传文件会被明确拒绝：
门禁的单位是仓库，不是文件。

三条刻意的取舍，都是为了不让表变成装饰：

| 取舍 | 反面长什么样 | 这一版怎么做 |
|---|---|---|
| 0 契约的模块也要进表 | 只列"有契约的模块"，覆盖率自动变成 **100%** ——整个仓库没有一条 `@ensures` 这件事反而看不见了 | `deedpy` 的目录 JSON 列出全部被扫模块（含 `no_contract` 计数），覆盖率的分母是**扫到的函数**，不是有契约的函数 |
| 0 函数的层不显示 PASS | "没东西可判"被读成"判过且通过" | 层尾显示 `→ NONE`，总闸显示 `GATE: NONE`；`--json` 的 `gate` 也是 `"none"` |
| 够不着的函数单独标 | 方法 / 嵌套 / async 写了契约，抽样器碰不到，却被算进「有契约」——覆盖率虚高，且读者以为验过 | `scan --json` 的每个 `fns[]` 带 `reachable` 与 `na`，表格显示 `可达 X/Y`，尾注把「本来就不该验（`not_applicable`）」与「暂时够不着（真缺口）」分成两句说 |
| 判定式跑不起来记 `unproven` | `@ensures result >= undefined_name` 一跑就 `NameError`，却被记成 `tested` ——这是最坏的一种假绿 | `BROKEN` 行进表，reason 写成「判定式跑不起来：NameError(...)」，退出码 1 |

第一条不是假想：拿一批真实 Python 代码（495 个 `.py`、6122 个函数）跑目录模式，2.2 秒扫完、零解析失败，
但**整个目录一条 `@ensures` 都没有**。这恰恰是表最该说的一句话——它把"引擎到得了"和
"代码里有没有承诺"分开报了，而不是用一个漂亮的 100% 盖住后者。

十七条断言在 `check_report.ps1`（已进 `run_gates.ps1`，共 19 项）。

### 4.7·强 强度审计覆盖 Python：谁的契约是装饰品

信任表回答"有几条承诺"，`--audit` 回答"这些承诺有多硬"——把函数体逐个改坏，看契约能不能咬住。
它原先只覆盖 Rust 与 JS，于是 Python 侧写了什么都是自说自话。现在 `--py` 也进去：

```powershell
python deedreport.py --audit --rust tankdemo --py backlog_demo
```

```
  tankdemo (Rust)            10 函数   有牙齿 10   偏松  0   无可变异点  0
  backlog_demo (Python)       2 函数   有牙齿  0   偏松  2   无可变异点  0
  偏松：2 个函数有变异体存活（契约还能再收紧）
      ⚠ hls_lightness              存活 4/13   [backlog_demo (Python)]
```

那两行"偏松"不是缺陷报告，是**判读**：`hls_lightness` 的契约是 `l + s <= 1.0` 这种值域约束，
它能挡住越界输入，却挡不住 `*6.0 → /6.0` —— 所以值域契约是**护栏，不是规格**。
反过来 `py_demo` 的 K1 只有一条 ensures，`preview != actual` 一改就红，它必须被判成"有牙齿"。
两条判读各有一条断言钉住（`check_report.ps1` 第 13、14 项），否则强度审计自己也会变成装饰。

`--audit` 目录模式下的 Python 是"先 scan 拿模块清单、再逐模块 mutate"：
目录模式的 `mutate` 刻意不出 JSON（每模块一份结论，拼成一个大对象反而看不出是哪个模块红），
而强度审计的单位本来就是函数，合并只能发生在函数级。

### 4.7·补 区间抽样，以及「一次都没验」不许长得像「验过了」

Python 后端的抽样空间默认是 ±250。这对 `@requires total >= 0` 够用，对业务区间就不够用了：
游戏里 boss 的体型只取 `s ∈ [0.88, 1.12]`，宽度 0.24，落在 ±250 里的概率约万分之五——
300 次抽样**一次都抽不进去**，于是驱动打印：

```
RUN 0 SAMPLES, VIOLATIONS 0
```

这行和「跑完了，没问题」逐字相同，但那个函数一次都没被执行过。它不是 bug，是**假绿**：
真正的错误藏在抽样器到不了的地方，而屏幕上显示的是绿的。

两处改动，一放一收：

| 改动 | 作用 |
|---|---|
| `# @param s range 0.88 1.12` | 放：直接按业务区间抽样，300 次全部有效（`RUN 300 SAMPLES`） |
| 每个函数单独报有效样本数，`0` 判 `exit 1` | 收：`COUNT k2_fire_range_is_covered 0` 这种行不准算通过；哪怕整个模块汇总有几百次，某一个是 0 也要点名 |

第二行是重点：`RUN 1200 SAMPLES, VIOLATIONS 0` 是**汇总**，它能把「4 个函数里 1 个从没跑过」
藏成一片绿。所以驱动改成逐函数 `COUNT`，只要有一个 `0`：

```
deedpy: 1 个函数一次有效样本都没跑（requires 太窄或抽样空间覆盖不到）：never_runs
        这不是「通过」，是「没验」——放宽 @param 的类型，或把 requires 写成能落进抽样空间的形式。
```

同一条规矩在 Rust 侧叫 `silence_guard`（参数在抽样器射程外 → 判 `unproven`），JS 侧由
`check_sites_self` 守，Python 侧现在也守住了。三个语种，同一种诚实。

`p0/py_demo/balance.py` 是这条规矩的实证：它是 `tankdemo/src/balance.rs` 的 Python 镜像，
数值逐字一致（`SHELL_R/AIM_R=2.1`、`MUZZLE_K=4.2`、`ENEMY_V=7.4`、`SHELL_LIFE=2.2`、
`FIRE_R=19.5`、`POINT_BLANK=3.4`），契约写法与 Rust 同构（返回 1 = 性质被违反）。

```powershell
python deedpy.py fuzz --file py_demo --samples 300
#   OK   balance.py   RUN 1200 SAMPLES, VIOLATIONS 0
```

把 `FIRE_R` 改回修前的 `34.0`，同一份契约立刻点名：

```
VIOLATION k2_fire_range_is_covered([22.92, 1.085]) ensures: result == 0
```

**同一个错，在 Rust、JS、Python 三个语种上被同一个口径抓住** —— 这才是「三语种一张表」的意义，
不是三张表拼成一张。六项断言在 `check_pydemo.ps1`（含 K1/K2 各自「改前版本必须红」）。

### 4.7·界 够不着：三个语种，一种诚实

上一节防的是「抽样进不去业务区间」。还有一种更钝的假绿：**函数根本进不了抽样器**。

Python / JS 侧从 2026-12-26 起按三态判：`可达` / `本来就不该验`（dunder、property、getter、
`constructor`）/ `够不着`（真缺口）。Rust 侧当时还落后一版，而且落后得很典型——
`scan` 会把 `Vec2::scale(&self, x)` 列进表，`covers()` 却因为 `&self` 不可抽样把它静默挡掉：

```
  assumed  · pub scale   契约 0需/1诺   src/lib.rs:9     ← 挂了契约，门禁照样 PASS
```

那一行和「没写契约」逐字一样。于是有人给 impl 方法写契约、门禁给 PASS、那条契约一次没跑过。
两处 async / unsafe 更糟：它们签名里没有 `self`，参数又是普通 `i32`，**通过**了 `sampleable`
被生成进 `tests/deed_fuzz.rs`，`cargo test` 直接编译失败（`probe2::aload` 不存在）→ 整个门禁 `exit 2`，
什么都判不了。

现在的口径（三语种统一）：

| 情形 | 表上写什么 | 门禁 |
|---|---|---|
| 没契约、也抽不到 | `assumed` + `抽不到（未写契约）：<原因>` | 不判红（本来就没承诺） |
| **有契约、抽不到** | `unproven` + `抽不到：<原因>` | **判红**，可 `--waive` 排期 |
| 有契约、抽得到 | `tested` / `unproven` | 照原样 |

Rust 侧三类原因都是语法判定，不猜语义：

```
  unproven ✗ pub scale   契约 0需/1诺   src/lib.rs:9    抽不到：实例方法：类型 Vec2 没有无参构造（new()/default()），抽样器造不出实例
  unproven ✗ pub aload   契约 0需/1诺   src/lib.rs:14   抽不到：async fn：门禁没有异步运行时，调不动
  unproven ✗ pub raw     契约 0需/1诺   src/lib.rs:17   抽不到：unsafe fn：生成的测试不在 unsafe 块里，调它编译不过
  assumed  · pub quiet   契约 0需/0诺   src/lib.rs:11   抽不到（未写契约）：实例方法：带 self 的入口不会被抽样
GATE: FAIL
```

`fns[]` 的 JSON 多两个字段（`reachable` / `unreach`），`covers()` 也认这条判定——
抽不到的入口**不再进生成物**，门禁不会因为「替它生成的测试编译不过」而整体失明。

顺手把第三个语种的可达数补上了：以前「可达 X/Y」只有 Python 层有，Rust 层算不出（返回 None），
于是同一张表里 Rust 那一层看不出缺口有多大。现在抬头也报：

```
77 个函数 · 扫描 21 ms · 可达 44/77 · proved 0 / tested 17 / assumed 60 / unproven 0
  deed-cli (Rust)   77 函数   有契约 32%   可达 44/77   可达覆盖 55% ...
```

这个数只走**一处判定**（`fuzz::reach_reason`），表头、JSON、`deedreport` 全都调它。
这不是洁癖：改的这一版第一稿里，抬头按「参数能不能摇」算、JSON 按「有没有 self」算，
于是出现过 `可达 67/73` 与门禁实际抽到 `38` 并存——两个数各写一套，迟早有人照错的表去排期。
`check_unreach.ps1` 里有一条专门钉这个等号。

二十二条断言在 `check_unreach.ps1`，其中一条反向钉住「正常的自由函数仍然 must be tested」，
防止「判红」退化成「全红」；另有两条钉**射程表**（见下）。

剩下的差距是能力差距，不是口径差距——2026-12-26 深夜补上了最要紧的那一块：**实例方法**（见 4.7.2）。
还没动的是泛型、带参构造、`async` 方法。

#### 4.7.1 射程表：白名单加一行，不等于抽得到

可达数报出来之后，缺口就成了排期表。deed-cli 那 32 个够不着的里，大头是「参数类型在射程外」——
原来只有 `i32/f32/f64/&str`，真实代码里根本不会只用这四种。于是把常见的九种补进射程：

| 类型 | 取值 | 踩过的坑 |
|---|---|---|
| `u16/u32/u64` | `% 9` / `% 2001` | 无符号不能写 `x - 4`：下溢直接 panic |
| `i16/i32/i64/isize` | 小档 `-4..=4`、大档 `-1000..=1000` 轮转 | — |
| `i8` | 大档用 **i16 中转**算完再收窄 | ① 字面量 `- 1000` 放不进 i8，`deny(overflowing_literals)`，报错位置在 `tests/deed_fuzz.rs`，看着像用户代码的错；② `(200 as i8)` 是 `-56`，`-56 - 100` 在 debug 下 panic——抽样器自己在制造崩溃 |
| `bool` | `((s >> sh) % 4) != 0` | — |
| `String` | 取自 `STR_CORPUS` | 按值传参被函数体 move 掉后，witness 行再借用一次 → `E0382`。解法是 `needs_clone()`：调用点用 `.clone()` 传，witness 行仍借用原值 |
| `&[u8]` | 先造 `Vec<u8>` 再借 | — |

三条规矩，都是为了不让「域表写在注释里」：

1. **白名单、生成分支、`TYPES` 语料表三处同改。** 只加白名单 → 生成的记录永远只用老类型，新分支一行都跑不到。
2. **扩面要真跑一遍才算数。** 上面三个坑没有一个能在读代码时看出来，全都只在生成物编译/运行时炸。
3. **`ensure` 里引用按值传入、且被函数体 move 掉的参数会编译失败。** 这是契约宏层面的限制，不是抽样器的事——
   写在契约里就得让契约自己能跑，`format!("{a}{b}")` 这种能不 move 就不 move。

效果：deed-cli 可达 39/75 → **43/75**（再加实例方法与带参构造后为 **44/77**）；两份断言（可达 9/9、`tested 9 / assumed 0`）加了夹具 `type_probe`
钉住九种新类型「真被抽到」，而不是「白名单里有一行」。

#### 4.7.2 实例方法：类型造得出来，就真验

口径诚实还不够——「我抽不了」说一百遍也不产生证据。Rust 侧以前所有 `&self` 一律够不着，
于是同一张表里 Python / JS 都能验实例方法，唯独 Rust 只会认输。

补的方式是**类型构造表**：`impl` 的类型有没有 `new()` / `default()`，且它的参数摇得出来。

| 局面 | 结果 |
|---|---|
| `impl Shift { fn new() }` | `Shift::add(&self, x)` 真被抽样：`let mut recv__ = Shift::new(); recv__.add(x)` |
| `impl Counter { fn new(n: u32) }` | 构造参数在射程内就摇出来用：`let mut recv__ = Counter::new(c__n);` |
| `impl Opaque { fn from_cfg(cfg: String) }` | 判 `unproven`，原因写「类型 Opaque 没有可用的构造入口…，抽样器造不出实例」 |
| `impl<T> Foo<T>` 之类的泛型 impl | 认不出类型名就放弃，不瞎猜一个名字 |
| 方法违约 | witness 点名到**类型**：`deed witness: Shift::add(x=-2) :: postcondition failed` |

五条刻意的取舍：

1. **只认 `new` / `default` 两个名字。** `Foo::from_cfg(cfg)` 那种不认——名字是作者对「这是不是标准构造」的表态，工具不该替他改口。
2. **构造参数要能摇。** `new(capacity: u32)` 直接用摇出来的值；参数里出现自定义 struct / `&Path` 就放弃，
   理由同上：摇不出来硬编一个默认值，等于替作者编业务。
3. **`self` 不算参数。** 留在参数表里会有两个后果：每个方法都被判「参数在射程外：self」，
   而且生成的测试会写成 `Foo::m(self, x)`，编译直接死。
4. **一律 `let mut recv__`。** `&mut self` 要有可变绑定才调得动，多一个 `mut` 对 `&self` 无害。
5. **witness 带类型名。** 只写 `add` 的话，一个 crate 里几个 `add` 一起违约时报出来的几行一模一样，等于没点名。

零参方法（`fn name(&self) -> &str`）仍然抽不到——它没有可摇的参数，这条限制没变，原因也照实写。
七条断言（可达 3/5、`&self` 判 tested、`&mut self` 判 tested、造不出实例点名类型、违约点名到方法、
带参 `new` 能造、不叫 `new` 的不认）都进 `check_unreach.ps1`（13 → 22 项）。

一个副作用值得记住：夹具 `Vec2::new(x: i32)` 以前用来演「够不着」，加了带参构造后它**真的可达了**，
三条老断言当场变红。能力提升会掀翻原本靠「做不到」维持的夹具——这类夹具的构造入口必须写成
名字不叫 `new` 的形式（现在是 `from_x`），否则它测的就不是「够不着」而是「构造表坏了」。



### 4.8 常量引用：口径几乎从不写成字面量

真实仓库里分页上限不会写成 `limit(20)`，而是 `limit(PAGE_SIZE)`，而 `PAGE_SIZE` 定义在另一个文件里。
探测器只认数字的话，接真仓库那一刻就大面积「取不到数」——这是工具最先撞上的墙，所以先拆它。

`init` 与 `sites` 现在都先扫一遍**常量表**（`static final` / `final static` / `#define` / `const` / 模块级全大写），
捕获组里取到的是名字时按定义值解析：

```java
public static final int PAGE_SIZE = 20;   // 常量表：PAGE_SIZE → 20
...
query.limit(PAGE_SIZE);                    // 命中值 = 20，与 setPageSize(20) 进同一集合
```

三条刻意的规矩：

| 局面 | 做法 | 为什么 |
|---|---|---|
| 同名常量在两处被定义成不同值 | **一律不解析**，报告里点名 | 两个值互相矛盾时，挑哪个都会让后面所有判定站不住脚 |
| 名字既不是字面量、也不在常量表里 | 标 `BAD`，不许当成分布里的一个值 | 把一个看不懂的值塞进分布，比漏掉它更危险 |
| 全是常量引用、且都取不到数 | 明确说「命中 N 处，但一处都取不到数」并列出位置 | 否则用户会以为这份代码没东西可查，而事实是工具读不懂它 |

`init` 的报告里会分别写出「其中 N 处命中的是常量名」与「另有 N 处取不到数」；
后一种情况自检会红，并且提示语是**"先把这些常量补清楚"**而不是"请报 issue"——
工具读不懂用户代码，不是 bug，但也不能装作读懂了。

自举通道二十一项断言在 `check_init.ps1`（已进 `run_gates.ps1`）。

---

## 四·补、命令行全集（含 20 轮迭代后新增的开关）

```powershell
deed scan   --crate <dir>                          # 只扫结构，不出结论
deed gate   --crate <dir> [--samples N | --time-budget 秒]   # 门禁（默认命令）
deed fuzz   --crate <dir>                          # 只生成抽样测试
deed diff   --crate <dir> --base <rev>             # 增量：只看本次改动波及的子图
deed mutate --crate <dir> [--only 函数名] [--json]  # 变异：查契约有没有牙齿
deed doctor --crate <dir>                          # 环境与工程自检（换机器第一件事）
deed export --crate <dir> [--format json]          # 导出契约清单（喂给 AI 读）
deed gate   --crate <dir> --waive <清单>            # 豁免台账：接已经红了的老 crate（到期自动失效、僵尸点名）
python deedjs.py sites --file <目录> --spec <spec> [--list N] [--waive 豁免.json] [--base 基线.json] [--write-base 基线.json]
                                                   # 源码契约（可跨目录/跨语言），带台账：豁免存量、只拦新增
                                                   # spec 里可写 `agree 集合A 集合B`：两侧口径必须一致（跨文件配对）
python deedjs.py init --file <目录> --out-dir <目录>  # 自举：从源码提炼候选契约 + 自动豁免，新仓库不写 spec 也能接入
                                                   # 分页上限这类还能顺手提炼 agree 配对，断裂的值自动登记成值级豁免
python deedpy.py scan  --file <目录> [--json]      # Python 后端：契约写在函数上方 # @requires/@ensures
python deedpy.py fuzz  --file <目录>               # 生成确定性抽样（同种子同 witness，可复现）
python deedpy.py extract --file <目录> --fn <名>   # 把带契约的函数抽成可直接 python 跑的独立文件
python deedpy.py mutate --file <目录> [--only 名]  # 变异：认得出「松契约」（只在真能咬住时判 strong）
python deedreport.py --rust <crate> --js <文件> --py <目录>
                                                   # 三个语种合成一张信任表：--py 走 deedpy 目录模式
                                                   # 0 契约的模块也进表（0 函数层显示 NONE，不是 PASS）
```

`gate` 的策略开关，每个都对应一个真实踩过的坑：

| 开关 | 回答什么 | 与谁不同 |
|---|---|---|
| `--min proved\|tested\|assumed` | 结论够不够格（能不能停在 `assumed`） | 与 `GATE` 不同：GATE 问「有没有 unproven」，它是底线；`--min` 是团队要求 |
| `--min-samples N` | 这份结论的证据有多硬（每函数抽了几次） | 与 `--min` 不同：一个管等级，一个管等级是怎么来的 |
| `--release` | release 语义下契约还成不成立 | 不加时契约在 release 被折叠，跑出来的 PASS 是「什么都没查」的 PASS |
| `--md <路径>` / `--check` | 信任表有没有跟代码脱节 | 文档不会编译失败，所以得有人替它说话 |
| `--time-budget 秒` | 让我跑多久 | 内部先实测单样本成本再折算，不再用固定系数 |

`export` 的产物同理：`--md CONTRACTS_<crate>.md` 落盘、`--check` 只比对。
**它比信任表更要紧**——这份东西是喂给 AI 改代码的输入，过期了 AI 就照着旧承诺改。

一键复核：`.\run_gates.ps1`（默认 19 项，含 11 个 `check_*.ps1` 细断言）/ `-Quick`（抽样降到 1/4）/ `-Release`（多跑一次 release 档）/ `-Mutate`（多跑一遍全量变异）。

Linux / CI 环境用 `p0/run_gates.sh`（`--quick` 冒烟）：同期望、同四个 crate，另加三条跨语种口径（够不着判红、原因上表、可达只有一个数）。它**不跑** `check_*.ps1` 的细断言，所以脚本自己会把这句话印在结尾——少跑一半却声称全绿的脚本比没有脚本更坏。

---

## 五、拿真数据验过什么（不是承诺，是已经跑出来的）

| 节点 | 结论 | 证据 |
|---|---|---|
| **P0 值得存在** | 在真实游戏数值里拦下 3 条真缺陷（K1/K2/K3） | `p0/A_REPORT.md` |
| **P1 信任表** | 10102 行 / 1200 函数 / 100 个契约函数，1200 万次抽样，**冷启动 28.4 秒**（热 24.1） | `p0/P1_CLOSING.md` |
| **P2 契约强度** | 14 函数 / 108 变异体 / 咬住 84 / **存活 0** / 35 条 ensures **零贡献 0 条** | `p0/P2_CLOSING.md` |
| **自验收（拿 Deed 验 Deed 自己）** | `deed-cli` 48 函数挂 3 条契约 → `GATE: PASS`；过程里抓出自己的 3 个 bug | `p0/P1_CLOSING.md` §5 |
| **20 轮迭代（R1–R23）** | 8 项一键复核全符合；契约强度 108 变异体 / 存活 0；release 档也能真查；bench10k 单次门禁 7.1s→5s | `p0/ITER20_REPORT.md` |
| **缺陷真的修回真实代码（R26）** | K1/K2/K3 修进纸坦克游戏本体（2 处 hunk、5 行）；48 项审查从修前 16 红到修后全绿；tankdemo 由 FAIL（3 条 unproven）翻成 PASS（10 函数全 tested）；一键门禁 9 项 134s 全符合 | `<审查报告（已移出仓库）>` |

自验收抓到的三个 bug，值得单独说，因为它们说明这套东西的作用点：

1. **我把自己契约写反了**——`parse_mask` 我写"输出里有 `mask=` 就必须解析出数字"，
   而 `mask=`（后面没数字）正确行为就是 `None`。门禁报违约，我去看实现，**实现是对的，合同是错的**。
2. **调用图有环**（`main → run → is_equivalent → main`），降级理由绕上百遍、膨胀到几 MB。
3. **`digits.collect()` 被当成对自由函数 `collect` 的调用**，凭空造出依赖边，把已经测好的函数打回 `assumed`。
   **信任表会撒谎，撒的是降级方向的谎——这点必须自己先撞上才知道。**

覆盖率必须说清楚：`deed-cli` 的 **48 个函数里只有 3 个挂了契约，自验收覆盖率 6%**。它不是"Deed 已经自证清白"。

---

## 六、它不能做什么（这一节比上一节重要）

| 不能 | 为什么 |
|---|---|
| 把 `tested` 当证明 | 抽样只覆盖抽样器射程：`i32/f32/f64/&str`、整数族（含 `u*`/`i8`/`isize`）、`bool`、`String`、`&[u8]`、`&[FnRec]`。`&Path`、`Vec`、`HashMap`、闭包、元组全在射程外，一律判 `unproven`，不判通过 |
| 保证契约写对了 | 契约是人（或 AI）写的。变异能查出"契约太松"，查不出"方向写反"。**自指那一环仍需外部判据** |
| 给一个 PR 盖"可信"的章 | 它出具的是"**这部分我验过了，那部分我没验**"。签字仍要人，只是签的时候手里多一张表 |
| 替代人工 review | 它替代的是"我们有测试"这类口头承诺，不是判断力 |

三条自我禁令（写在 `ROADMAP.md` 里，防止自己越做越大）：
**不设计新语法 · 不写编译器后端 · 不追求"比 C 快"**。

---

## 七、仓库结构

```
deed-lang/
├── README.md            本文件：这个项目是干什么的
├── ROADMAP.md           长期路线 P0–P5、北极星、Kill Criteria、三条禁令
├── deed.py              v0 原型：一个 .deed 小语言的解释器（历史遗留，保留作对照，
│                        已被下面 p0/ 的 Rust 实现取代——那条路走不通，见"路线"一节）
├── examples/            v0 原型的示例（hello.deed / hello_broken.deed / contracts.deed）
├── .github/workflows/   CI：gate / bite / trust 三个 job
├── .gitee/workflows/    CI：Gitee Go 版本，同一套断言（只在开发库；发布快照不带它）
└── p0/                  真正的实现（Rust）
    ├── deed-macros/     #[contract] 属性宏
    ├── deed-cli/        deed scan | fuzz | gate | diff | mutate（同一 crate 的 lib + bin）
    ├── tankdemo/        真实游戏数值 + 契约（含 K1/K2/K3 三条真缺陷）
    ├── bench10k/        10102 行 / 1200 函数 / 100 契约，性能基准
    ├── bench/           极端基准：1200 个函数每个都挂契约（门禁耗时的上界）
    ├── silence_guard/   反例：参数在抽样器射程外 → 必须判 unproven（CI 断言它 FAIL）
    ├── js/              JS 侧被验函数与旁挂契约
    ├── deedjs.py        JS 后端（scan / fuzz / mutate / sites）
    ├── deedpy.py        Python 后端（scan / fuzz / extract / mutate；sites 透传给 deedjs）
    ├── sites_demo/      台账夹具：三个 Java 文件 + 一份 spec（跨语言取数的样例）
    ├── check_ledger.ps1 台账八项断言：存量必红 / 豁免转绿 / 新增必拦 / spec 变了拒绝
    ├── check_init.ps1   自举二十一项断言：能提炼 / 三件套落盘 / 候选自跑必绿 / 配对候选 / 常量引用 / 取不到数必须如实报 / 提不出必须红
    ├── check_waive.ps1  Rust 豁免六项断言：无豁免仍红 / 转绿且屏幕一致 / 过期失效 / 僵尸点名 / 配置错 exit 2
    ├── check_unreach.ps1 Rust 够不着 + 射程表 + 实例方法二十二项断言：实例方法/async/unsafe 原因上表 / 有契约即红 / 无契约只报原因 / 可豁免 / 抽不到的入口不进生成物 / 正常自由函数仍须 tested / 表头可达 = JSON reachable / deedreport 的 Rust 层给得出可达列 / 九种新类型真被抽到（可达 9/9、tested 9 assumed 0）
    ├── check_py.ps1     Python 后端五十六项断言：契约发现 / 需诺条数 / extract 可跑 / mutate 认松 / 目录模式汇总 / 区间抽样 / 0 次抽样不算通过 / 方法可达与 UNREACH / @param 三种写法 / async 放行 / 带参构造与构造副作用
    ├── py_demo/         三语种同一批真 bug 的 Python 镜像（K1/K2/K3，数值与 balance.rs 逐字一致）
    ├── check_jsfuzz.ps1   JS 驱动十项断言：参数名不得遮蔽 PRNG 状态 / range 抽样 / 0 样本判没验 / 真违约仍红 / 类方法与箭头真抽到 / getter 判不该验 / constructor 有副作用不 new / 嵌套 function 不算可达
    ├── check_pydemo.ps1 Python 镜像十项断言：现源码必绿 / K1、K2 的「改前版本」必须红且点名 / 清单样例的值域契约与「只是护栏」判读
    ├── contract_backlog.py 补契约清单：给存量代码排「该先动谁」（咬得住 + 跑得动 两个维度打分；--lang py|js）
    ├── check_backlog.ps1 清单八项断言：JS 认得出软光混合 / 已写契约的不进待办 / --lang 撞空如实说没有
    ├── backlog_demo/    清单落地的样例（CPython colorsys._v + 契约），另见 CONTRACT_BACKLOG.md
    ├── check_agree.ps1  跨文件配对八项断言：断裂必红 / 一致必绿 / json 带孤儿值 / 写法错 exit 2 / 台账明拒
    ├── deedreport.py    项目级跨语言信任表 + 审计 + PR 报告 + 增量
    ├── deed-mcp.py      MCP server：让 agent 直接调 deed
    ├── deed.cmd         Windows 一键入口（按 DEED_CARGO_BIN / CARGO_HOME / 用户级 .cargo 找 cargo）
    ├── A_REPORT.md      P0：三条真缺陷是怎么抓到的
    ├── P1_CLOSING.md    P1 收口：CI 接入 + 10k 行实测 + 自验收
    ├── P2_CLOSING.md    P2 收口：逐条 ensures 归因
    ├── MCP.md · TANK_DEMO.md · FOUR_ROUNDS.md · PR_BODY.md
    └── TRUST.md         由命令生成的信任表样例
```

---

## 八、路线，以及为什么不是"造一门语言"

最初的设想是造 `.deed` 语言（`deed check / deed run`，独立源文件、自己的语法）。
`deed.py` + `examples/` 就是那条路的原型。它被放弃了，原因写在 `ROADMAP.md`：
**新语言的入场成本远高于它带来的收益**，而真正稀缺的不是语法，是"信任能不能算出来、能不能传播"。
所以现在的形态是：**寄生在 Rust / JS 上的一层契约 + 一张信任表**。

- **已收尾**：P0 拦下真 bug · P1 信任表 / 增量 / CI · P2 逐条 ensures 归因
- **下一步（P3）**：把覆盖率抬上去——抽样器补 `&[i32]`、`Option<i32>`、`&Path` 三个域；
  然后是 GitHub App（PR 挂表并拦截）、三个外部用户接入
- **再远**：`deed prove` 接 Verus/Z3，把 `tested` 升到 `proved`（这一步刻意排在后面：
  `proved` 是纯度指标，而当时更缺的是"契约到底管不管用"，那是变异能回答、证明器回答不了的）

**这套东西的死穴**（写在 ROADMAP 里，不藏）：契约写错，验证全白做；SMT 覆盖率长期有限；
生态引力巨大，所以必须以 crate 形式寄生，绝不要求重写；纯业务 CRUD 用它纯属自虐。

---

## 九、许可

**MIT OR Apache-2.0 双授权，任选其一**（Rust 生态的惯例，两者都不是 copyleft）：

- [`LICENSE-MIT`](LICENSE-MIT)
- [`LICENSE-APACHE`](LICENSE-APACHE)

你不需要在界面上贴署名，也不需要把改动开源回来。唯一的要求写在 Apache-2.0 里：
改了文件要留一句"改过"。

如果它真的替你拦住了一个 bug，回来说一声——这比 star 有用得多，因为它能进
`POSITIONING.md` 第五节那张「具体拦截案例」的表。
