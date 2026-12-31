# Deed（契）—— 把「这段代码现在可信到什么程度」算成一个数

[![CI](https://github.com/MneeuQ/Deed/actions/workflows/deed.yml/badge.svg)](https://github.com/MneeuQ/Deed/actions/workflows/deed.yml)
[![crates.io](https://img.shields.io/crates/v/deed-cli.svg)](https://crates.io/crates/deed-cli)

> **Deed** /diːd/：契据、文书；也是"行为、事迹"。一个词指着两半——**契约**（规定什么算做对了的那份文书）与**行为**（可丢弃、可替换的实现）。中文名：**契**。
>
> English：[`README.en.md`](README.en.md) · 定位与边界一页纸：[`POSITIONING.md`](POSITIONING.md) · 工程实录（怎么做的、踩了哪些坑）：[`docs/ENGINEERING.md`](docs/ENGINEERING.md)

![deed gate：一个写错的 crate 判红，修好后判绿](docs/demo.gif)

**一句话**：不换语言、不换构建系统，给现有 Rust / JS / Python 函数挂上可执行契约，然后由一个门禁回答四个问题——**这个函数守约吗？守约的检查有牙齿吗？一个坏函数会不会传染给调用者？这次改动值不值得签？**

不是第四门"更好的 Rust"。它是**寄生在现有工程里的一层规约 + 一张可计算的信任表**。

---

## 一、它补的是哪个缺口

三件事同时发生了，而现有工具只解决了一半：

1. **测试回答"我举的那些例子对不对"，不回答"这系统现在可信到什么程度"。** 100% 覆盖率可以是 100% 没有断言。
2. **写代码的人正在从人变成模型。** 没人会读完 AI 写的 200 行实现——需要的是"能不能签字"，不是"读一遍"。
3. **门槛不在"对不对"，在"有没有人验过"。** 一个函数自己测过了，但它调的那个函数没人管，它到底算不算可信？

第三点是这套东西的立身之处。同行大多在判**"这一版对不对"**：

- `contracts` / `upcheck` / `rattle-contracts` / `assura` —— 管**"写好契约之后怎么查"**
- `cargo-mutants` —— 管**"测试套件够不够硬"**
- Kani / Verus / CrossHair —— 管**"单个函数对不对"**

**它们都假定起点已经有了。** 而一个五年的仓库里几乎没有契约。你要先知道的是：多少函数有契约、这些契约多硬、缺口在哪，以及——一个函数调了没人验的函数，它自己还算不算可信。

最后这一条是 Deed 的立身之处，它算成一个格：

```
trust(f) = min( 自身等级 , 所有被调者的等级 )
等级： proved > tested > assumed > unproven
```

**你自己测过的函数，盖不过它调用的那个没人管的函数。** 信任会传播，所以能求和、能画曲线、能按 commit 做差。

> 对照表（含「它比我强的地方」）见 [`POSITIONING.md`](POSITIONING.md)。如果已知工具里已经有人把这件事算成了可传播的数，请开 issue 纠正——那说明该改的是定位，不是代码。

---

## 二、装

```bash
cargo install deed-cli        # 装出来的命令就叫 deed
```

包名叫 `deed-cli` 而不是 `deed`，是因为 `deed` 这个 crate 名在 crates.io 上已被别人占着（占位描述写着 "reserved for an upcoming command-line tool"）；你装的和敲的都还是 `deed`。

从源码构建，如果你要改它：

```bash
git clone https://github.com/MneeuQ/Deed
cd Deed/p0 && cargo build --release      # → target/release/deed
```

稳定版 Rust 即可，无运行时依赖，运行时也不联网。

---

## 三、30 秒自证

仓库里有两个 crate 是**故意**这样摆的：`p0/demo` 明知是错的，`p0/tankdemo` 明知是对的。

```bash
cd p0
cargo build --release --bin deed
./target/release/deed gate --crate demo      # 应判 FAIL，退出码 1
./target/release/deed gate --crate tankdemo  # 应判 PASS，退出码 0
```

`demo` 的真实输出（违约明细的重复行已合并）：

```
违约明细（子句原文）：
  deed: median 的 ensures#2 违约： result == a || result == b || result == c
反例留档（照着这组参数就能复现）：
  deed witness: median(a=-2, b=-380, c=1) :: postcondition failed in median mask=4
  deed witness: bucket(a=-2, b=-380, c=1) :: postcondition failed in median mask=4

TRUST REPORT (P1 / Rust)   demo
7 个函数 · 扫描 8 ms · 可达 7/7 · proved 0 / tested 2 / assumed 3 / unproven 2
  unproven ✗ pub bucket   契约 1需/1诺   src/lib.rs:40   依赖衰减: bucket → median
  unproven ✗ pub median   契约 1需/3诺   src/lib.rs:33   违约：后置条件
  assumed  · pub scale    契约 0需/0诺   src/lib.rs:45   无契约（视为 assumed）
GATE: FAIL
  公开 API `median` 暴露未兑现契约：median
  公开 API `bucket` 暴露未兑现契约：bucket → median
exit=1
```

看三处：

- **失败被报成一个具体输入** —— `median(a=-2, b=-380, c=1)`，不是"测试失败"。这组参数能直接粘回 agent 循环里复现。
- **`bucket` 判红只因为它调了坏的 `median`** —— `依赖衰减: bucket → median` 就是那个格在工作。
- **`mask=4` 是失败子句的位掩码** —— 第 2 条 `ensures` 对应 2 号位，所以是 4；五条 `ensures` 的契约能直接告诉你是哪一条被踩了。

`tankdemo` 判绿时是 `10 个函数 · 可达 10/10 · tested 10 / assumed 0 / unproven 0`，`GATE: PASS`，`exit=0`。

任何真实代码上，`scan` 不跑任何东西就能给出地形：

```
87 个函数 · 扫描 47 ms · 可达 48/87 · proved 0 / tested 0 / assumed 87 / unproven 0
```

87 个函数、47 毫秒、抽样器够得着 48 个、一个都没挂契约——这就是价值主张本身：**没有人知道自己仓库的这个数**。

---

## 四、接进你自己的 crate

```toml
# Cargo.toml
[dependencies]
deed-macros = "0.1.2"
```

```rust
use deed_macros::contract;

#[contract(
    requires = "radius >= 0.0",
    ensures  = "result == -1.0 || (result >= 1.0 && result <= 46.0)",
    ensures  = "result == -1.0 || result == rx * dx + rz * dz"
)]
pub fn ray_hit_distance(rx: f32, rz: f32, dx: f32, dz: f32, radius: f32) -> f32 { /* ... */ }
```

契约编成 `debug_assert`，外面包一层 `cfg!(debug_assertions)` —— **release 下零开销**。

然后四个问题，四道门：

| 问题 | 谁回答 | 怎么回答 |
|---|---|---|
| 这个函数守约吗？ | `deed gate` | 按参数类型生成抽样测试，违约就打印 `deed witness: f(...) :: ...` 并退出码 1 |
| 守约的检查有牙齿吗？ | `deed mutate` | 把实现里的运算符、常量符号、比较方向换掉，看契约咬不咬得住。**咬不住 = 这条契约写成 `true` 也一样** |
| 一个坏函数会不会传染？ | 信任格传播 | `trust(f) = min(自身, 所有被调者)` |
| 这次改动值不值得签？ | `deed diff` | 只看本次 diff 波及的子图，存量债务单列，避免"改了别人的锅" |

四个等级的含义，一字不改地写进报告：

```
tested     抽样过、没违约（有证据，但不是证明）
assumed    没有契约，或没有被测到（= 沉默，不当作通过）
unproven   违约了，或者根本抽不了（参数类型在射程外）
proved     形式化证明通过 —— 还没做（见 ROADMAP）
```

> 一条硬规矩：**「没测到」不等于「通过了」。** 门禁拿不到抽样证据时会 `exit 2` 说"无法判定"，而不是判 PASS。仓库里 `p0/silence_guard` 就是这条规矩的常驻反例，CI 断言它必须 FAIL。

### Python 和 JavaScript

同一个思路，函数上方两行注释，运行时不用改任何东西：

```python
# @requires x >= 0
# @ensures  result >= x
def grow(x): ...
```

```javascript
// @requires x >= 0
// @ensures  result >= x
function grow(x) { ... }
```

`p0/deedreport.py` 把三个语种合成一张信任表，所以"这个系统可信到什么程度"只有一个答案，哪怕系统本身不是单语种的。

### 源码契约

还有一道门不执行代码：`deedjs.py sites` 直接按正则从源码里取出真实那一处的值再做判定，用于"镜像和真实源码走散了"这种局面。细节见 [`docs/ENGINEERING.md`](docs/ENGINEERING.md)。

---

## 五、在 CI 里

```
build → unit test →【 deed gate 】→ merge
```

它不替代单元测试（那是"我的例子对不对"），不设覆盖率阈值（它不测覆盖率）。它回答"这一版能不能签字"。

**退出码是 CI 唯一该读的东西：**

| 码 | 含义 | CI 该做什么 |
|---|---|---|
| `0` | 存在的每一条契约都兑现了 | 放行 |
| `1` | 有违约，或策略未达标（`unproven` 太多、变异体存活） | **拦住**，把 witness 行贴进 PR |
| `2` | **判不了**（编译错、crate 找不到、生成的测试跑不起来） | **也拦住** —— 把 `2` 当 `0` 等于关掉门禁 |

`.github/workflows/deed.yml` 三个 job：

| job | 问什么 | 它红了说明 |
|---|---|---|
| `gate` | 契约兑现了吗 | 你的代码或契约坏了 |
| `bite` | 契约有牙齿吗（存活变异体必须为 0） | **门禁坏了** —— 比代码 bug 更严重 |
| `trust` | 这次提交比基线更不可信吗 | 有人在悄悄降级 |

每个 job 还带**反向自检**，因为只有绿证明不了什么：`gate` job 会去跑 `p0/demo`（故意错的）和 `p0/silence_guard`（参数在射程外），断言它们**必须失败**，同时钉住通过那一侧的 `tested > 0` 且 `unproven == 0`。门禁一旦变软，CI 第一个说出来。

---

## 六、它不能做什么

这一节比功能列表重要。

| 不能 | 为什么 |
|---|---|
| **不能证明任何东西** | `tested` 是抽样，不是证明。`proved` 这一档在词表里存在但是**空的**——还没有形式化后端 |
| 不能理解宏生成、类型推断 | 纯文本层面。宏生成的函数它看不见 |
| 不能抽任意类型 | 白名单：`i32/f32/f64/&str`、整数族、`bool`、`String`、`&[u8]`、`Vec<i32>`、`HashMap<…>`。自定义 struct 和闭包一律判 `unproven`，不猜 |
| 不能碰副作用和 `async fn` | 抽样器会**让代码真的跑起来**，所以写盘、起进程、等 I/O 一律拒绝；`async` 明确拒绝，不拿手搓 `block_on` 假装支持 |
| 不能替你改代码 | 只出判定，不出补丁。没有自动修复、没有生成 PR |
| 不是 linter / 覆盖率 / 安全扫描 / 基准 | 做其中任何一件都会让它变成另外四个工具的劣化版 |
| 没有沙箱 | 它假定被测代码是你自己的 |
| 没在百万行规模上验证过 | 实测到 1,200 函数；更大的仓库未经验证，文档就说未经验证 |
| 三个语种不等价 | Rust 是真运行时断言；Python 和 JS 是注释契约 + 静态扫描 |

**这些场景别用**：200 行的个人项目（直接写测试）；一个完全没有测试文化的团队（先写测试——在没有测试习惯的团队里加契约，只会得到第二层注释债）；需要绝对正确性证明（那是 Kani / Verus）。

---

## 七、和同类工具比

| 工具 | 回答什么 | 它比 Deed 强在哪 | 它不回答什么 |
|---|---|---|---|
| `contracts`、`upcheck`、`rattle-contracts`、`assura` | 契约怎么写、怎么写好之后怎么查 | 更丰富的词表（`loop_invariant`、`old()`、ghost state）、Kani 集成、SARIF、棘轮基线 | **存量**代码有多少契约覆盖；非 Rust；跨函数信任 |
| `cargo-mutants` | 我的测试够不够硬 | 更多变异算子、基线校验、生态成熟 | 变异体是被**测试**杀掉的，不是被**契约**；没有信任格 |
| `proptest` / `quickcheck` | 属性抽样与收缩 | 收缩能力强得多 | 没有契约、没有传播、没有可达判定 |
| Kani / Verus / Creusot | 形式化证明 | 真证明；Deed 到 `tested` 就停了 | 成本高、要写注解、不适合 I/O 与业务逻辑 |
| `tarpaulin` / `llvm-cov` | 哪些行跑过 | 精度与成熟度 | 执行过 ≠ 断言过；100% 覆盖可以是 0 条断言 |

**一句话的区别**：它们各自回答"这一版对不对"的一块。没有谁把**"你调的东西没验过，所以你也算没验过"**算成一个能传播、能被流水线卡住的数——也没有谁用同一把尺子量 Rust、Python 和 JS。

如果你知道已经有工具在做这件事，请开 issue：那说明要改的是定位，不是代码。

---

## 八、现在是什么状态

`v0.1.3` —— 在本仓库上端到端跑得通，`cargo install deed-cli` 装得上，**没有在本仓库之外实战过**。

刻意没做、也不假装做了的：形式化证明后端、`async fn` 抽样、泛型 `impl<T>` 实例化、可变方法（只认顶层函数）、沙箱执行、百万行验证。报告正文自 0.1.6 起中英双语：默认中文，`DEED_LANG=en` 或 `--lang en` 切英文；而面向机器的部分（退出码、`--json` 的键、witness 行格式）不随语言变，CI 与 Agent 看到的是同一份契约。上面那些没做的东西，逐条理由写在 `ROADMAP.md` 里。

想比 30 秒自证更认真一点：`p0/run_gates.sh --quick`（Linux，11 项，约 1 分钟）或 `p0/run_gates.ps1 -Quick`（Windows，19 项，约 2 分钟）。两者今天都是全绿，并且都**包含必须保持为红的检查**——一个不会红的门禁不算门禁。

---

## 九、仓库结构

```
deed-lang/
├── README.md / README.en.md   本文件（中文 / 英文一页版）
├── POSITIONING.md             定位、边界、对照、拦截案例（一页纸）
├── ROADMAP.md                 长期路线、北极星、Kill Criteria、三条禁令
├── docs/ENGINEERING.md        工程实录：每个数字怎么来的、踩过哪些坑
├── .github/workflows/deed.yml CI：gate / bite / trust 三个 job
└── p0/                        真正的实现（Rust + 三个语种后端）
    ├── deed-macros/           #[contract] 属性宏（release 下零开销）
    ├── deed-cli/              scan | fuzz | gate | diff | mutate | doctor | export
    ├── tankdemo/              真实游戏数值 + 契约（K1/K2/K3 三条真缺陷已修进源码）
    ├── demo/                  故意写错，必须判红（CI 反向断言用）
    ├── silence_guard/         参数在射程外 → 必须判 unproven
    ├── bench10k/ bench/       性能基准
    ├── deedjs.py deedpy.py    JS / Python 后端
    ├── deedreport.py          跨语种信任表 + 强度审计 + PR 报告 + 增量
    └── deed-mcp.py            MCP server：让 agent 直接调 deed
```

三条自我禁令（写在 `ROADMAP.md` 里，防止自己越做越大）：**不设计新语法 · 不写编译器后端 · 不追求"比 C 快"**。

---

## 十、许可

变更记录见 [`CHANGELOG.md`](CHANGELOG.md)；想报「它在我的代码上判错了」或参与进来，见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。

**MIT OR Apache-2.0 双授权，任选其一**（Rust 生态惯例，两者都不是 copyleft）：[`LICENSE-MIT`](LICENSE-MIT) · [`LICENSE-APACHE`](LICENSE-APACHE)

你不需要在界面上贴署名，也不需要把改动开源回来。唯一的要求写在 Apache-2.0 里：改了文件要留一句"改过"。

如果它真的替你拦住了一个 bug，回来说一声——这比 star 有用得多，因为它能进 `POSITIONING.md` 第五节那张「具体拦截案例」的表。
