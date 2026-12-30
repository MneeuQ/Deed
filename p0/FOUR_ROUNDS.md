# 四轮自动推进记录（云端 · 无人值守）

全部在云主机上完成，环境：Linux 2 核 / rustc 1.100.1 / node v22.24.0 / python 3.12。
每一轮都跑出了可复现的输出，下面贴的是真实结果，不是设想。

---

## 第 1 轮：给 Deed 加最小 JS 后端（`deedjs.py`）

ROADMAP 里 P3 的第一块砖。**不新增语法**，只认紧贴函数上方的注释：

```js
// @param    cb unit
// @param    cs unit
// @requires cb >= 0 && cb <= 1
// @requires cs >= 0 && cs <= 1
// @ensures  result >= 0 && result <= 1
function softLight(cb, cs) { … }
```

三个子命令：

| 命令 | 作用 |
|---|---|
| `scan` | 只读契约出信任表，不执行代码 |
| `fuzz` | 生成 Node 驱动，随机抽样，打印 witness（`参数 / 坏在哪条 ensures`） |
| `extract` | 从 1.5 MB 的 `.html` 里按名字抽出函数，落成可直接 `node` 跑的 `.js` |

支持三种参数类型：`number`（±250，两位小数）、`unit`（0~1）、`v3`（0~255 的三元数组）。

扫描真实文件：

```
DEEDJS TRUST REPORT   纸雕坦克 demo.html
160 个顶层函数 · 其中 0 个挂了契约
未挂契约：160 个（assumed）
```

—— 这正是你那个游戏的现状：**一个契约都没有，全部 assumed**。

---

## 第 2 轮：在你真实的游戏函数上跑（认证 + 抓错）

`extract` 从游戏里原样抽出 `toRGB` / `toHex` / `softLight` 三个真函数，加注释，跑 2 万次抽样：

```
DEEDJS TRUST REPORT   pure.js
3 个顶层函数 · 其中 2 个挂了契约
  softLight   契约 2需/1诺   参数 cb, cs
  toHex       契约 1需/3诺   参数 rgb, g, b
RUN 40000 SAMPLES, VIOLATIONS 0
```

**0 违约** = 这两条性质在你的真实实现上成立（抽样级别）：
* `softLight(cb, cs) ∈ [0,1]` —— 每张卡片每个像素都在用，值域炸了就是画面穿孔
* `toHex(...)` 永远是 7 位、小写、以 `#` 开头 —— 颜色字符串拼错的防线

为了证明它不是"永远说 OK"，做了一份**去掉下界钳制**的变异版（`Math.max(0, …)` 摘掉）：

```
VIOLATION toHex([198,-121.5,118.25]) ensures: result.length === 7
RUN 20001 SAMPLES, VIOLATIONS 1
```

抓到了，而且给了现场参数。**阴性对照成立**。

---

## 第 3 轮：等价变异体判定（C 任务）

上一轮 A 报告里留了 3 条"契约偏松"，全是 `>` ↔ `>=`、`<=` ↔ `<` 这种。
浮点连续取值下这两种写法只在单点不同（测度为零），是**等价变异体**，属于假阳。

新增 `deed-cli/src/equivalent.rs`：变异体活下来之后，先做**差分判定**——
把原函数与变异函数放进同一个差分工程（包名加 `_mut` 后缀避免冲突），
喂同一批 400 个输入，比较返回值的 `Debug` 串：

* 全同 → 等价，单独列 `○`，不计入"偏松"
* 有一个不同 → 契约真的没管住，维持 `⚠`

改完的结果（同一份代码，只多了这一步）：

```
k1_preview_is_sound_fixed    契约有牙齿（0 个被咬住，1 个等价变异体已排除）
    ○ L53 abs() > 1e-4  ⇒  abs() >= 1e-4   [等价：差分无差异，不计入]
k2_fire_range_is_covered_fixed 契约有牙齿（1 个被咬住，1 个等价变异体已排除）
k3_point_blank_gap_fixed     契约有牙齿（0 个被咬住，1 个等价变异体已排除）
ray_hit_distance             契约有牙齿（6 个全部被咬住）
…
结论：本轮测到的契约都能咬住变异体。
```

**修之前**那句结论是"3 个函数的契约偏松"，**修之后**是"都能咬住"——同一批变异体，判据变了。
注意 `k2_fire_range_is_covered_fixed` 里 2 个变异体 1 杀 1 等价，说明判定是有分辨力的，不是一刀切放过。

---

## 第 4 轮：把两个工具短板补掉（回归全绿）

### 4.1 模块路径

之前 `deed fuzz` 生成测试按 `crate::函数名` 拼路径，函数放进 `mod balance` 就找不到符号，
我当时用 `pub use balance::*;` 在 crate 根重导出绕过。这轮正式修了：

* `FnRec` 增加 `module` 字段（`src/balance.rs` → `balance`，`src/lib.rs` → 空）
* `fuzz` 与 `equivalent` 都改成 `crate::module::fn`
* **删掉**`pub use balance::*;` 这个绕行，重新生成测试 → 全部通过

### 4.2 扫描误收 `examples/`

`examples/audit.rs` 的 `main` 被当成被测函数，还带出一条"依赖衰减: main → k1_preview_is_sound"的噪声。
`walk` 里补上跳过 `examples/` 与 `benches/`。

### 4.3 回归结果

```
TRUST REPORT   tankdemo
12 个函数 · proved 0 / tested 9 / assumed 0 / unproven 3
  unproven ✗ k1_preview_is_sound         违约：后置条件
  unproven ✗ k2_fire_range_is_covered    违约：后置条件
  unproven ✗ k3_point_blank_gap          违约：后置条件
  tested   ✓ k1_preview_is_sound_fixed / k2_…_fixed / k3_…_fixed
  tested   ✓ ray_hit_distance / cooldown_after / lead_x / spawn_gap / hp_after / walk_mult
GATE: FAIL（就是 A 阶段那三条真问题，没有新增噪声）

MUTATE: 全部"有牙齿"，3 个等价变异体被正确排除
```

---

## 这四轮合起来说明什么

1. **多语言后端能立起来**：160 个函数零契约 → 抽出 3 个、写 2 条性质 → 4 万次抽样认证 + 变异版被抓。
   JS 这块的 MVP 成本比预想低（一个 200 行的 Python + Node 驱动）。
2. **"存活"不等于"松"**：不做等价判定，变异测试会稳定给你 20~50% 的假阳，报告的可信度会崩。
   差分判定用一个临时 cargo 工程就能做，代价是每个存活变异体多一次 `cargo run --release`。
3. **工具自己的短板会污染结论**：模块路径那个坑如果不修，任何"多文件 crate"都会被误报成
   `assumed`（找不到符号 → 测试没跑 → 全 assumed）。这类问题不写进回归，早晚坑自己。

## 仍然没做到的（别当成已经有了）

* `deedjs` 只支持数值和三元数组参数，**字符串/对象/DOM 全不支持**——所以那个游戏里 160 个函数，
  现在能测的只有 3 个纯数值的。真正要吃下渲染层，得先做对象参数的采样器和 stub。
* `deedjs` 的契约写在注释里，是**同文件**的；游戏文件本身没改（`extract` 出副本再注解）。
  也就是"你的源码保持原样"，代价是契约和实现会漂移。
* 等价判定只看 400 个采样点的返回值全等，**不是证明**；理论上存在"差在采样外"的漏判。
* fuzz 全部是抽样，没有一个 `proved`。Deed 的 `proved` 仍然要等接 Verus/Z3（P4）。
