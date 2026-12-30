# P1 收口：CI 接入 · 10k 行实测 · 拿 Deed 验收 Deed 自己

> 三条交付：①门禁进了 CI（可复制，不只是"我本机能跑"）；②10k 行工程的门禁耗时有了可复现的数字；
> ③顺手修掉一个**没跑测试也判 tested** 的静默通过，然后用修好的门禁去验收 deed 自己。
>
> 全部数字都在本机（Windows 10 / rustc 1.100.1 / debug 构建 / 冷热分开记）实测，命令见 §7。

---

## 1. 收口前缺什么

| 缺口 | 当时的状态 |
|---|---|
| CI 接入 | 仓库里**一条 CI 配置都没有**。`deedreport --pr` 只能人肉跑 |
| 10k 行实测 | 只有一个 12001 行、1200 函数、**每个函数都挂契约**的 `bench`，还不在 workspace 里，编译都过不去 |
| 门禁自足 | `gate` 不生成测试，得先有人跑过 `deed fuzz`——没人跑就是空转 |

第三条是最危险的，见下一节。

---

## 2. 先修掉的那个静默通过（P1 里最值钱的改动）

**症状**：`deed gate --crate bench` 报 `GATE: PASS`，1200 个函数全部 `tested ✓ 抽样未违约`，**耗时 1.1 秒**。

**真相**：`bench` 里根本没有 `tests/` 目录。`run_tests` 的逻辑是「跑 `cargo test`，输出里没提到某个函数的名字，就判它 tested」——一条抽样都没跑，全员照样盖章。这不是性能好，这是门禁在自己给自己签字。

**改法三件套**：

1. `gate`/`diff` 自己调 `write_fuzz` 生成 `tests/deed_fuzz.rs`，不再依赖人先跑 `deed fuzz`。
2. 生成的测试末尾打一行 `deed fuzz done: N 个函数 · M 次抽样/函数`。`cargo test` 带 `--nocapture`，
   `run_tests` **只认这一行**：拿不到它就是 `exit 2`「测试没跑起来，门禁无法判定」，绝不判 PASS。
3. 新增 `fuzz::covers()` 判定「这个函数进得了抽样器射程吗」。进不去的（参数是 `&Path`、`&[FnRec]`、
   元组……）判 **unproven / 参数类型不支持抽样**，不再蹭成 tested。

第 3 条把以前混在一起的两件事拆开了：**"抽样过没违约"** 和 **"压根没抽样"**。前者是证据，后者只是沉默。

> 这一条是自验收的前置条件。门禁要是连"我没测"都不敢说，它凭什么验别人。

### 2.1 反例已固化成常驻测试：`p0/silence_guard`

光改代码不够，得有东西**一直盯着它别再沉默**。新增 `p0/silence_guard`：一个只有 1 个函数、
参数是 `&Path` 的 crate——抽样器射程外。

```
deed gate --crate silence_guard
1 个函数 · proved 0 / tested 0 / assumed 0 / unproven 1
  unproven ✗ pub unsamplable   契约 0需/1诺   src/lib.rs:7   参数类型不支持抽样
GATE: FAIL      （退出码 1）
```

旧版在这里会说 `tested ✓ 抽样未违约 / GATE: PASS`——因为 `&Path` 的函数压根没进测试，
而"输出里没出现它的违约"被当成了通过。CI 里两个 workflow 都有这一步，**而且断言它是 FAIL**。
所以现在门禁的"通过"有了反例兜着，不再是自己给自己签字。

---

## 3. 性能：先把口径说清楚，再报数字

`<30 秒` 这个指标如果只按行数说，是没法证伪的。真实成本模型是：

```
耗时 ≈ 扫描（与行数线性，12k 行 0.14 秒，可忽略）
     + 生成并编译 tests/deed_fuzz.rs（∝ 契约函数个数，每个契约函数 2 个 probe 块）
     + 抽样（∝ 契约函数个数 × 每函数抽样数，实测约 2µs / 次调用，debug + 契约断言未优化）
```

本机实测（`p0/bench10k` 与 `p0/bench`）：

| 工程 | 行数 | 函数 | 契约函数 | 每函数抽样 | 总调用 | 冷启动 | 热跑 |
|---|---|---|---|---|---|---|---|
| `bench10k`（现实密度） | **10102** | 1200 | **100** | 12 万 | 1200 万 | **28.4 s** | 24.1 s |
| `bench`（极端：全员挂契约） | 12001 | 1200 | 1200 | 1 万 | 1200 万 | 41.3 s | 25.9 s |
| `bench`（极端 + 默认抽样） | 12001 | 1200 | 1200 | 12 万 | 1.44 亿 | 277.5 s | — |
| 纯 `scan` | 12001 | 1200 | — | — | — | 0.14 s | 0.14 s |

**结论（准确版）**：

- **10k 行 / 1200 函数 / 100 个契约函数，默认 12 万抽样每函数（1200 万次调用），冷启动 28.4 秒 —— `<30 秒` 达成**，而且是默认参数，没有为跑分调过。
- 极端情形（**每个**函数都挂契约，1200 个测试点）同样的抽样预算下冷启动 41.3 秒。超出来的是编译
  1200 个 probe 的时间，不是抽样。这种密度在真实工程里不存在，但它是门禁的上界：**契约密度决定耗时**。
- 所以正确的说法不是"10k 行 30 秒"，而是"**1200 万次抽样 ≈ 25 秒；一个 10k 行工程的契约密度决定它落在哪**"。

### 为了让 12k 行的测试能编过，顺手做的两件事

- 生成器从「一个巨型 `#[test]` 里塞 1200 段」改成「每函数一个 `probe_N` 函数，`#[test]` 只负责挨个调」。
  原因是 rustc 在单个函数里上千个内嵌闭包上会 `STATUS_STACK_OVERFLOW`（实测 0x c00000fd）。
- 抽样循环从「每样本一个 `catch_unwind`」改成「256 个一组，组内直调，整组崩了才回到组起点逐样本复现」。
  语义不变（同一个 LCG 序列、同一个 witness），单次开销从 3.3µs 降到约 2µs。
  踩雷时仍然能报出精确样本：`deed witness: k1_preview_is_sound(...)`。

---

## 4. CI 接入（可复制）

两条，都放在仓库里、都能直接抄：

- `.github/workflows/deed.yml` —— 三个 job
  - **gate**：`deed gate --crate p0/bench10k`（必须 PASS）+ `deed gate --crate p0/tankdemo`（必须 **FAIL**，
    因为 K1/K2/K3 是真缺陷；它要是 PASS 了说明门禁坏了，直接 `::error::` 挂掉）
  - **bite**：`deed mutate --crate p0/tankdemo`，**存活必须为 0**，否则"契约没牙齿"
  - **trust**：PR 上跑 `deedreport --pr`，把信任表当 artifact 传出来
- `.gitee/workflows/deed-gate.yml` —— Gitee Go 的四步（构建 / 10k 门禁 / 自检 / 变异 + 信任表）

两个文件都遵守同一条原则：**门禁的"通过"必须能被"失败"证伪**。所以 tankdemo 那一步是反向断言——
它 FAIL 才对。

---

## 5. 拿 Deed 验收 Deed 自己

### 5.1 先得让它有可能被验

三处结构改动，都是被"验自己"这件事逼出来的：

1. **`deed-cli` 拆出 lib target**（`src/lib.rs` 暴露 6 个模块，`main.rs` 改成薄壳）。
   bin-only 的 crate 生成的 `tests/deed_fuzz.rs` 连 `use` 都写不出来——测试导入不了二进制。
2. **抽样器补 `&str` 域**（语料表 32 条，按 deed 自己那几个文本算子踩过的边界攒：空串、`007`、`1e-3`、
   `0.5.6`、`mask=`、`mask=5 mask=7`、`1_000`、`--1`…）。不给字符串域，Deed 的核心（文本变异）根本进不了射程。
3. **生成代码里的 crate 名要做 `-` → `_`**。`deed-cli::mutate::literal_spans(...)` 编译不过，
   Rust 标识符里没有连字符。这个 bug 只在"给带连字符的 crate 生成测试"时才暴露——也就是验自己时。

然后给三个真函数挂契约（都在 `deed-cli/src/mutate.rs`）：

| 函数 | 契约 | 想管住什么 |
|---|---|---|
| `literal_spans` | 3 条 ensures | span 非空 · 落在行内 · 升序不重叠 · 数量不超过行长 |
| `negate_at` | 1 需 1 诺 | 只动符号：结果长度与原文**只差 1** |
| `parse_mask` | 2 条 ensures | 不许凭空造数字 · 报最早出现的那个 `mask=` |

### 5.2 验的结果：GATE PASS，但过程里抓出 3 个我自己的 bug

```
deed gate --crate deed-cli
48 个函数 · 扫描 8 ms · proved 0 / tested 3 / assumed 45 / unproven 0
GATE: PASS
  tested ✓ pub literal_spans   契约 0需/3诺   src/mutate.rs:67   抽样未违约
  tested ✓ pub negate_at       契约 1需/1诺   src/mutate.rs:113  抽样未违约
  tested ✓ pub parse_mask      契约 0需/2诺   src/mutate.rs:135  抽样未违约
```

**bug 1：我的契约写反了（合同错，不是实现错）**

第一版 `parse_mask` 我写的是 `result.is_some() || !out.contains("mask=")`——意思是"输出里出现 `mask=`
就必须解析出数字"。语料里那条 `mask=`（后面一个数字都没有）当场把它踩爆：正确行为就是 `None`。
门禁报 `违约：后置条件`，我去看了一眼实现，实现是对的。**契约是错的。**
改成 `result.is_none() || out.contains("mask=")`（不许凭空造数字）+ 一条"报最早那个"的锚点条款。

这就是 Deed 想确立的姿态：契约违约时，**先怀疑合同**。这一轮它怀疑对了。

**bug 2：调用图上有环，`reason` 字段膨胀到几 MB**

门禁输出里 `is_equivalent` 的降级理由长这样：
`依赖衰减: is_equivalent → main → run → is_equivalent → main → run → …` 绕了上百遍。
`lowest_path` 只用一个 `guard > 64` 兜着，环上每绕一圈就把三个名字再拼一遍。
修法：记 `seen` 集合 + 路径超过 8 段就收尾（`…`）。环不再是"信息"，只是"到头了"。

**bug 3：`digits.collect()` 被当成对自由函数 `collect` 的调用**

`parse_mask` 里写了 `let digits: String = rest.chars().take_while(..).collect();`。
扫描器是把「标识符后面跟 `(`」当调用，于是 `.collect()` 命中了 `scan::collect`，
凭空造出一条 `parse_mask → collect` 的边。`collect` 没契约 → assumed → `parse_mask` 被
**依赖衰减**白白降级成 `assumed`，理由是"依赖衰减: parse_mask → collect"。
**测都测过了，被一条假边打回沉默。** 修法：标识符前一个字符是 `.` 就跳过（方法调用不是自由函数）。

> 顺带一个收获：`tested` 从 2 变成 3，纯粹是因为一条假边被删掉了。**信任表会撒谎，撒的是降级方向的谎。**

### 5.3 再拿变异器咬自己

```
deed mutate --crate deed-cli --max-per-fn 6 --budget 200
literal_spans   契约偏松：2 个变异体存活（另有 2 个没走契约就崩了，不计证据）
negate_at       契约偏松：1 / 7 个变异体存活（invalid 3）
parse_mask      契约有牙齿（1 个变异体全部被咬住）
      ✗ ensures#1 咬住 0 条 —— 写成 true 也一样：!(out == "mask=5 mask=7") || result == Some(5)
```

存活的例子（真·漏网）：
`if i > 0 && b[i-1] == b'-'` → `!=` 存活，说明 `negate_at` 的长度条款对"符号判断反了"这件事不敏感
（反了也还是差 1 个字符）。

**这就是自验收的意义：它没给我发合格证，它给我列了三条待办。**

---

## 6. 诚实边界：能验自己的哪一半

| 能 | 不能 |
|---|---|
| 纯数值逻辑（`i32/f32/f64` 参数） | `&Path`、`&[FnRec]`、`HashMap`、闭包——**deed 的骨架全在这里** |
| 文本算子（`&str` 参数，有 32 条语料边界） | 语料之外的字符串形态（随机字节撞不到） |
| 契约的"有没有牙齿"（变异归因） | 契约的"条款是否写对"——这一层仍然靠人（本轮 bug 1 就是人看出来才发现是合同错） |

48 个函数里只有 3 个有契约，45 个 assumed。**所以现在的自验收覆盖率是 6%，别把它当成"Deed 已经可信"**。
它证明的是流程闭环能跑通、能咬人、能发现真问题；不是"Deed 自证清白"。

另外两个已知环境问题（与本次改动无关）：

- 本机 workspace 根 `cargo test` 会失败：`error calling dlltool` / `bcryptprimitives.dll` 导入库造不出来
  （Windows-gnu 工具链缺完整的 binutils）。`cargo build`、以及 `gate` 在单个 crate 里跑测试都不受影响。
- `p0/bench/tests/deed_fuzz.rs` 是生成物（740 KB），已加进 `.gitignore`，CI 里由 `gate` 现生成。

---

## 7. 复现

```powershell
$env:Path="~/.cargo/bin;$env:Path"
cd p0
cargo build --release --bin deed

# 10k 行实测（先删 tests/ 与 target/ 才是冷启动）
.\deed.cmd gate --crate bench10k            # 10102 行 · 100 契约 · 28.4s
.\deed.cmd gate --crate bench               # 12001 行 · 1200 契约 · 默认 12 万抽样 277.5s
.\deed.cmd gate --crate bench --samples 10000   # 同上但 1 万抽样：41.3s

# 门禁还咬得住吗
.\deed.cmd gate --crate tankdemo            # 必须 FAIL（K1/K2/K3）
.\deed.cmd mutate --crate tankdemo --max-per-fn 10 --budget 500

# 自验收
.\deed.cmd gate   --crate deed-cli
.\deed.cmd mutate --crate deed-cli --max-per-fn 6 --budget 200
```

---

## 8. 这套流程能不能用来验收 AI 自己

**能的部分，和不能的部分，都很具体。**

能，因为 AI 的产物和人的产物在这件事上没有区别：都是一堆"声称满足了什么"的代码。契约把声称写成
可执行的断言，变异回答"断言有没有牙齿"，信任表把"哪些部分根本没验"摊在明面上。这三件事都不关心
作者是谁。本轮 P1 就靠它抓到了我自己的 3 个 bug——其中一个是**我写的合同错了，而实现是对的**，
这种错人类 review 极难抓到。

不能的地方也是硬的：

1. **射程问题**：抽样器只认 `i32/f32/f64/&str`。AI 写的东西里，真正容易错的部分往往是边界条件与
   状态机（`&Path`、`Vec`、`Option` 的组合），恰好全在射程外。能验的比例是 6%，不是 100%。
2. **合同谁写**：契约本身是 AI 写的。本轮已经出现过"AI 把合同写反、门禁照着错的合同报违约"。
   变异能发现"合同太松"，发现不了"合同方向写反"——**自指的那一环仍然需要外部判据**（人、或者另一份独立规格）。
3. **门禁的沉默不算通过**：这正是 §2 修掉的 bug。"没跑测试"和"跑了没违约"在旧版里长得一样，
   而 AI 最容易犯的错就是让它们长得一样。所以门禁必须先能说"我不知道"。

一句话：**它可以给 AI 的产物出具"这部分我验过了，那部分我没验"，但不能出具"这个 PR 可信"。**
后者仍然要人签字——只不过签的时候手里多了一张表，而不是一段"已测试"的口头承诺。
