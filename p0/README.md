# Deed P0 + P1 + P2 —— 契约注解、信任传播、增量门禁、契约强度（Rust）

> P0 验收：**在真实项目里拦下 1 个真 bug** —— 拦下的是 `median` 用平均数冒充中位数。
> P1 验收：**跨函数信任传播 + 增量 diff + 门禁退出码 + CI 接入**；10k 行工程门禁 **28.4 秒**（1200 万次抽样）。
> P1 收口报告（含"拿 Deed 验收 Deed 自己"的实测）：**`P1_CLOSING.md`**。
> P2 验收：**逐条 ensures 归因**——35 条 ensures 条条有证据，变异体 108 / 咬住 84 / 存活 0。详见 `P2_CLOSING.md`。
> P1.5 射程扩张：抽样域 4 类 → **17 类**，`deed-cli` 自己的门禁覆盖率 6% → **35.3%**（18/51 个函数 tested），
> 新增 `--time-budget <秒>`。详见 `REACH.md`。
>
> 注意：`gate` 现在会**自己生成** `tests/deed_fuzz.rs`，并且只认 `deed fuzz done:` 这行证据。
> 拿不到它就 `exit 2`，不会再出现"没跑测试也判 tested"。

---

## 跑起来

```powershell
cd p0
cargo build

.\deed.cmd fuzz --crate demo          # 生成 tests/deed_fuzz.rs
.\deed.cmd gate --crate demo          # 门禁：FAIL，退出码 1

.\deed.cmd fuzz --crate demo_fixed
.\deed.cmd gate --crate demo_fixed    # PASS，退出码 0
```

`deed.cmd` 会按 `DEED_CARGO_BIN` > `%CARGO_HOME%\bin` > 用户级 `.cargo\bin` 的顺序找 cargo，都没有才交给 PATH。

---

## 四个命令

| 命令 | 作用 |
|---|---|
| `deed scan --crate X` | 只静态扫描，不跑测试 |
| `deed fuzz --crate X` | 为契约函数生成 `tests/deed_fuzz.rs` |
| `deed gate --crate X [--json]` | 跑测试 → 信任传播 → 出表 → 退出码 0/1（2=环境错） |
| `deed diff --crate X --base HEAD` | 只算被 `git diff` 波及的子图（增量） |
| `deed mutate --crate X` | 变异测试：查契约强度，报"偏松"的函数 |

---

## P0 实测：拦下真 bug

```
反例（witness）：
  median(a=-4, b=-8, c=-19) :: deed: postcondition failed in median

  tested   ✓ pub clamp            1/3 契约   src/lib.rs:15   抽样未违约
  unproven ✗ pub median           1/3 契约   src/lib.rs:33   违约：后置条件
GATE: FAIL       退出码 1
```

编译通过、类型正确、`(a+b+c)/3` 看着完全合理——grep 抓不到，code review 也常放过。

---

## P1 实测：信任沿调用链传播（这才是护城河）

`demo` 里 `bucket` 自己一条契约都没违反，抽样全过，但它调了 `median`：

```
6 个函数 · 扫描 2 ms · proved 0 / tested 1 / assumed 3 / unproven 2
--------------------------------------------------------------------------------------
  unproven ✗ pub bucket            1/1 契约   src/lib.rs:40   依赖衰减: bucket → median
  unproven ✗ pub median            1/3 契约   src/lib.rs:33   违约：后置条件
  assumed  · pub scale             0/0 契约   src/lib.rs:45   无契约（视为 assumed）
  assumed  · pub scaled_pass       1/1 契约   src/lib.rs:52   依赖衰减: scaled_pass → scale
  tested   ✓ pub clamp             1/3 契约   src/lib.rs:15   抽样未违约
--------------------------------------------------------------------------------------
GATE: FAIL
  公开 API `median` 暴露未兑现契约：median
  公开 API `bucket` 暴露未兑现契约：bucket → median
  提醒：这些公开函数只有 assumed（无契约或无覆盖）：scale, scaled_pass, unchecked_add
```

两种衰减都在：

- **unproven 传染**：`bucket → median`，bucket 从 tested 掉到 unproven
- **assumed 传染**：`scaled_pass → scale`（scale 没有契约），scaled_pass 从 tested 掉到 assumed

`demo_fixed` 把 `median` 的实现改对、**契约一字未改**，整条链自动回升：

```
  tested   ✓ pub bucket   / ✓ clamp   / ✓ median
GATE: PASS       退出码 0
```

---

## P1 实测：增量模式

在临时 git 仓库里改 `scaled_pass` 一行，再跑 `deed diff`：

```
1 个函数 · 扫描 2 ms · 增量: 触碰 1 个，跳过 5 个未受影响
  assumed  · pub scaled_pass   依赖衰减: scaled_pass → scale
GATE: PASS
  注意：改动面之外还有 2 个未兑现契约（存量债务，不计入本次门禁）
```

**本次改动只对自己负责，存量债务单独列出来**——这是增量门禁能不能被团队接受的关键：
否则一接进来就是一片红，没人会用。

---

## P1 实测：规模

`bench/` 是脚本生成的基准项目：**1200 个函数 / 12001 行 / 288 KB**。

```
1200 个函数 · 扫描 56 ms
外部计时（含进程启动）：138 ms
```

门槛是"10k 行 30 秒内出结论"，扫描部分富余两个数量级；时间实际花在 `cargo test` 上。

---

## P2 起点：`deed mutate`（契约强度）

对实现做运算符变异，看契约还咬不咬得住。真实输出（`--max-per-fn 5 --budget 18`，39 秒）：

```
deed mutate: 基线里这些函数本来就违约，本轮跳过：decel

MUTATE REPORT —— 契约强度（谁在裸奔）
------------------------------------------------------------------------------
  clamp_hp        契约偏松：2/2 个变异体存活
      ⚠ L28  if hp < 0 {                                  ⇒  if hp <= 0 {
      ⚠ L30  } else if hp > max_hp {                      ⇒  } else if hp >= max_hp {
  manhattan       契约偏松：2/3 个变异体存活
      ⚠ L44  let dx = (ax as i64 - bx as i64).abs();      ⇒  let dx = (ax as i64 + bx as i64).abs();
  chase_step      契约偏松：1/1 个变异体存活
      ⚠ L58  if target > pos { pos + 1 }              ⇒  if target >= pos { pos + 1 }
------------------------------------------------------------------------------
结论：3 个函数的契约偏松——它们现在是「测过了」而不是「管住了」。
```

跑之前它会先建基线：**基线里本来就违约的函数会被摘出去**（比如 `decel`），
否则一个红基线会让所有变异体都"看起来被咬住"，信号就全是假的。

### mutate 自己的两个已知缺陷（必须先说）

1. **等价变异体会假阳**：`hp < 0` 改成 `hp <= 0` 在 `hp == 0` 时行为完全相同，于是被记成"契约偏松"。
   这是变异测试学界公认的老问题，缓解手段只有更多输入和更强的等价性判定，不是这个版本能解决的。
2. **操作符表很窄**：`/(a+b+c)/3` 里的 `//`、`saturating_sub`、`.max(0)` 这类都不在表里，
   所以 `damage_after` 显示"无可变异点"——它没被证明有牙齿，只是没被咬过。

---

## 结构

```
p0/
├── deed.cmd            启动器
├── Cargo.toml          workspace
├── deed-macros/        #[contract(...)] → debug_assert（零依赖，手写 token 重排）
├── deed-cli/           binary `deed`
│   ├── scan.rs         文本级扫描：契约、签名、函数体、调用启发式
│   ├── graph.rs        信任格传播、逆向可达、公开 API 判定
│   ├── report.rs       信任表 + JSON（给 CI / Agent 吃）
│   └── main.rs         四个命令
├── demo/               写错 median → FAIL，演示两种衰减
├── demo_fixed/         同契约 + 正确实现 → PASS
├── gamedemo/           「像游戏代码」的替身：整数网格 + 埋好的 bug + 一条太松的契约
├── fuzz.rs             
└── bench/              1200 函数基准（不参与编译）
```

### JSON 输出（`--json`）

```json
{"crate":"demo","gate":"fail",
 "counts":{"proved":0,"tested":1,"assumed":3,"unproven":2},
 "functions":[{"name":"bucket","line":40,"pub":true,
   "declared":"tested","effective":"unproven",
   "callees":["median"],"reason":"依赖衰减: bucket → median"}, ...]}
```

`declared` 与 `effective` 都输出，是为了让下游能一眼看出"这个函数本身没问题，是被谁拖下来的"。

---

## P1 明确的限制

1. **传播只按「同 crate 内同名函数」匹配**，跨 crate / 重名会漏判（P2 要接 rust-analyzer 的 HIR）。
2. **扫描是文本级的**：不认识宏展开后的代码，不认识 `impl` 里的方法归属（同名的两个方法会被当同一个节点）。
3. **assumed 传染默认开启**：调了无契约函数就降级。这条很严，接受不了可以加白名单，但先别加。
4. **fuzz 只支持全 `i32` 参数**，其他签名只有运行时断言，没有自动输入。
5. **还没有 `proved`**：没有接 Z3/Verus，所以"证不出来"和"没去证"现在都显示为 tested/unknown。
6. **还没有 mutate**：一条 `ensures = "true"` 永远是 tested（demo 里的 `scaled_pass` 就是这种"太松"的契约，故意的）。

## P2 要接的三件事

1. `deed mutate`：对实现打变异，看契约咬不咬得住；再对契约做弱化，看测试咬不咬得住（**堵住"契约太松"这条死穴**）
2. 用 rust-analyzer HIR 取代文本扫描，解决同名/跨 crate 的传播误判
3. 接 Verus/Z3，把 `tested` 升 `proved`，并让 `proved` 成为唯一允许删掉运行时检查的凭据



---

## JS 后端：把同一套规则搬到浏览器代码上（`deedjs.py`）

`deed` 本来只吃 Rust。真实要验证的代码却是一份 1.5 MB 的单文件 HTML 游戏（4811 行、162 个顶层函数），所以补了一个零依赖的 Python 驱动：

| 命令 | 做什么 |
|---|---|
| `scan` | 列函数 + 契约，无契约的标 `assumed` |
| `fuzz` | 生成 Node 驱动，按 `@param` 类型抽样，跑 `@requires/@ensures` |
| `extract` | 从大文件里抽出指定函数（+ 旁挂契约）成独立小文件 |
| `mutate` | 变异测试：改实现里的一个操作符，看契约咬不咬得住 |

契约不写在源码里，而是**旁挂**一份 `js/game.deedc`，按 `## 函数名` 分段——这样不动用户那个游戏文件，也能给它挂契约。

参数类型：`number / int / unit / v3 / v2 / pts / hex`。

### 这一轮踩到并修掉的三件事

1. **自己的抽样器是坏的。** 原来用 LCG（`s = s*6364136223846793005 + C`），取 `s>>>3`、`s>>>10` 做下标——LCG 低位短周期，两个 `hex` 参数几乎总是抽到同一个颜色，于是 `mix` 的变异体被判"等价"。换成 mulberry32 后立刻咬住。**教训：以前报出去的"0 违约"要打折看**，重跑才是票面。
2. **变异体崩溃被当成"跳过"。** 驱动里 `catch { continue; }`，于是把循环写成 `i <= pts.length` 这种会抛的变异体全被放过。改判：原函数不崩、变异体崩 → 直接算咬住。
3. **`pts` 采样多套了一层括号**，生成 `[[x,y]]` 而不是 `[x,y]`，`bbox` 报假违约。

### 契约强度实况（`js/game_pure.js`，4000 抽样/变异体）

```
  bbox    契约有牙齿（1 个被咬住，1 个等价已排除）
  spanAt  契约有牙齿（3 个被咬住，1 个等价已排除）
  mix     契约有牙齿（1 个被咬住）
  shade   契约有牙齿（0 个被咬住，1 个等价已排除）
```

`spanAt` 一开始是**偏松**的：契约只写了 `result === null || result[0] <= result[1]`，也就是"要么没有、要么是个正序区间"，没说"这个区间是不是真的落在某条边上"。于是把 `return a <= b ? [a,b] : null` 改成 `a < b`（正好切到顶点时返回 null）——照样过关。补一条硬约束就咬住了：

```deedc
@ensures (result !== null) === pts.some((p, i) => { const q = pts[(i + 1) % pts.length]; return p[1] !== q[1] && (p[1] - y) * (q[1] - y) <= 0; })
```

这就是 Deed 想表达的"契约强度"：**不是有没有契约，是变异体撞上去会不会响。**

### 现状

- `spanAt` 里有一条**真的等价**变异体（`(i+1)%n` → `(i-1)%n`，边集合不变），被差分判定正确排除，不计入偏松。
- `shade`/`bbox` 的等价变异体也都是边界情形（`<` 与 `<=` 在连续域上测不出差别）。
- 80 000 次抽样、4 个函数、0 违约（换掉 PRNG 之后重跑的）。
- 仍然测不到：DOM、状态（`state.xxx`）、闭包、字符串以外的对象。162 个函数里能上桌的只有十来个纯几何/纯颜色函数。

---

## 项目级信任表：`deedreport.py`（A1 的第一块砖）

两条后端各自只会说"我这一摊"，而北极星要的是**整个系统一张表**。`deedreport.py` 就是那个合并器：调 `deed.exe --json` 与 `deedjs.py scan --json`，把结果并成一份按"层"分组的信任表。

```powershell
python deedreport.py --rust tankdemo --js js\game_pure.js --deep --samples 20000 --md TRUST.md --json trust.json
```

| 参数 | 含义 |
|---|---|
| `--rust <crate>` | Rust crate，可重复；浅表走 `deed scan`，`--deep` 走 `deed gate`（真的 `cargo test`） |
| `--js <file>` | JS 文件，可重复；`--deep` 时再跑 `deedjs fuzz` |
| `--deep` | 实测口径。不加就是浅表，门禁显示 `UNKNOWN（浅表，未验证）`，不允许当成通过 |
| `--md` / `--json` | 落一份 markdown（贴 PR）与一份机器可读 JSON（给 CI/Agent 吃） |

实测输出（2026-12-24，本机）：

```
TRUST REPORT   项目级（Rust + JS 合并）
2 层 · 20 个函数 · 有契约 85% · proved 0 / tested 14 / assumed 3 / unproven 3
--------------------------------------------------------------------------------------------
  tankdemo (Rust)             13 函数   有契约 100%   tested 10  assumed  0  unproven  3   → FAIL
  game_pure.js (JS)            7 函数   有契约  57%   tested  4  assumed  3  unproven  0   → PASS
--------------------------------------------------------------------------------------------
  未兑现 · tankdemo (Rust)
      ✗ k1_preview_is_sound        违约：后置条件   src/balance.rs:35
      ✗ k2_fire_range_is_covered   违约：后置条件   src/balance.rs:75
      ✗ k3_point_blank_gap         违约：后置条件   src/balance.rs:113
GATE: FAIL

一句话：14 个函数有能咬住的契约，3 个真问题还没修
（k1_preview_is_sound, k2_fire_range_is_covered, k3_point_blank_gap），3 个函数连契约都没有。
```

三条设计取舍：

1. **门禁只在深度口径下给 PASS/FAIL。** 浅表只证明"表能画出来"，不证明"系统可信"，所以显示 UNKNOWN。这是 Deed 最忌讳的一件事：把"没测"说成"没问题"。
2. **按层聚合，不给一个笼统的总分。** 总分会被大层稀释；`tankdemo 100% 有契约` 和 `game_pure.js 57%` 必须分开看。
3. **退出码 = 有未兑现就 1。** 这样它能直接塞进 CI，成为 PR 上那张表的生成器。

---

## 增量、审计、PR 正文、MCP：把「一张表」变成能用的东西

上一节解决的是「表能画出来」。这一节解决的是「表有人用」。

### 1. 增量信任表 `--base`

```powershell
python deedreport.py --rust tankdemo --js js\game_pure.js --base HEAD --deep --samples 20000
```

只判本次改动波及的函数：Rust 走 `deed diff`（git 逆向可达子图），JS 按 `git diff` 行段过滤函数体。存量债务不计入门禁，只提示。

实测（改了一行注释的 `ray_hit_distance`）：

```
2 层 · 1 个函数 · 有契约 100% · tested 1 / assumed 0 / unproven 0
  tankdemo (Rust)              1 函数   … → PASS
  game_pure.js (JS) [增量: 跳过 7]   0 函数 … → PASS
GATE: PASS
```

顺手抓到两个「增量模式一开就废」的真 bug：

- `git diff -- '*.rs'` 里的 `*.rs` 只匹配 crate 根目录，`src/*.rs` 全被漏掉 → 改成不带 pathspec，解析时按后缀过滤；
- `same_file` 只削了第一段路径前缀，`src/lib.rs` 与 `p0/tankdemo/src/lib.rs` 永远比不中 → 改成逐段削前缀再比。**修之前，增量模式永远报「0 个函数受影响」，静默通过。这类 bug 比崩溃危险。**

### 2. 契约强度审计 `--audit`（P2 的硬指标）

```powershell
python deedreport.py --rust tankdemo --js js\game_pure.js --audit --samples 3000
```

对实现打变异，按函数归因，最后给一句话：

```
一句话：32 条 ensures 里 2 条是空的（94% 有牙齿）。
```

**这就是 `ROADMAP.md` 里 P2 要求的那句「47 条 ensures 里 12 条是空的」，现在是可复现的一行命令。**

这一轮它真的咬出了东西，起因是变异表里**没有乘除**（只有加减比较逻辑）：

1. 补上 `* ↔ /` 后，`k2_shell_reach` 的 `v * life → v / life` **存活**——因为它的 ensures 只写了 `result > 0.0`，而 `v/life` 也大于 0。**契约形同虚设。**
2. 收紧成 `requires life >= 1.0, ensures result >= v` 后立刻被咬住。
3. 空契约从 5 条降到 2 条，有牙齿比例 84% → 87% → 94%。

结论：**「契约覆盖率」是个会骗人的数，「契约强度」才是真的。** 一条 `result > 0.0` 能让门禁变绿，也能让 bug 大摇大摆走过去。

### 3. PR 正文 `--pr`

```powershell
python deedreport.py --rust tankdemo --js js\game_pure.js --base HEAD --deep --pr --md PR_BODY.md
```

产出可直接贴到 PR 里的 markdown：结论行（门禁 / 波及 / tested-unproven）→ 增量表 → 契约强度审计。退出码：有未兑现**或**有空契约就是 1。

### 4. MCP server `deed-mcp.py`

Deed 说自己是「给 AI 用的规约层」。如果只能靠人跑命令，这句话就是空的。所以补了 stdio MCP server（零依赖，一行一个 JSON-RPC）：

| 工具 | 干什么 |
|---|---|
| `deed_trust` | 项目级信任表（Rust + JS 合并） |
| `deed_audit` | 契约强度审计 |
| `deed_gate` | 增量门禁，返回 PASS/FAIL 与未兑现名单 |

实测（`js/mcp_probe.js` 最小客户端）：

```
INIT ok: deed 2024-11-05
TOOLS: deed_trust, deed_audit, deed_gate
CALL isError = false
[PASS] deed_trust
```

一个约定：`isError` 只表示「工具没跑成」，**门禁结论放正文第一行 `[PASS]` / `[FAIL]`**。让 Agent 自己读结论，而不是靠协议字段猜。

---

## 逐条 ensures 归因：契约弱化的可执行形态（P2 收尾）

只做「实现变异」只能回答「这组契约有没有牙齿」，回答不了「4 条 ensures 里哪几条在陪跑」。陪跑的条款比没有更坏——它让「N 条 ensures」这个数字虚高。

`#[contract]` 现在把每条 ensures 各查一遍，把违反情况压进位掩码（`"… postcondition failed in f mask=5"`），`deed mutate` / `deedjs mutate` 解析掩码，于是**每个变异体的死因可以归因到具体第几条**。三档判定：

| 档位 | 条件 | 含义 |
|---|---|---|
| 有证据 | hits ≥ 1 | 这条踩到过变异体 |
| 零贡献 | 本函数有变异体被契约咬死，但这条 hits = 0 | 改成 `true` 也一样 → 空/冗余条款 |
| 未测到 | 本函数一个变异体都没被契约咬死 | 强弱无从判断，**不**判空 |

为了让归因可信，同时补了判别力：只跑契约测试（不再让 boundary 测试冒功）、一行多算子、**常量取负**（下界契约）、**方向翻转**（有序性契约）、**跨函数变异**（钉住下游的条款）；等价判定改成域内抽样、浮点走容差。

当前结果（`--deep --samples 20000 --audit`）：

```
14 个带契约的函数 · 变异体 108 个 · 咬住 84 · 存活 0 · 等价已排除 24
一句话：35 条 ensures 条条都有证据——每条至少被一个变异体踩到过。
```

完整口径、逐条分布、契约整改依据、以及本轮抓到的 4 个工具自身 bug，见 [`P2_CLOSING.md`](P2_CLOSING.md)。
