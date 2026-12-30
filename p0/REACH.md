# 射程扩张：让 Deed 能验收它自己

> 目标一句话：把「能被自动抽样的参数类型」从 3 类扩到 17 类，使 `deed-cli`
> 自身的门禁覆盖率从 **6% 提到 35% 以上**——也就是让这个工具在真实规模上
> 证明自己不是只能验玩具。

## 1. 为什么先做这件事

P1 收口时发现一个尴尬：`deed-cli` 自己 48 个函数里只有 3 个挂了契约（6%）。
原因不是不想挂，而是**抽样器射程太窄**——只要函数签名里有一个它不认识的类型，
整个函数就被判 `unproven 参数类型不支持抽样`，于是跳过。

射程就是覆盖面。射程不动，Deed 永远只能验收那种「只有 i32 参数」的玩具代码。

## 2. 射程前后

| | 之前 | 之后 |
|---|---|---|
| 可抽样类型 | `i32` `f32` `f64` `&str`（+ 少量内部用） | 17 类，见下 |
| `deed-cli` 契约函数 | 3 | 18 |
| `deed-cli` tested / 总函数 | 3 / 48 = 6% | **18 / 51 = 35.3%** |
| 门禁结论 | GATE PASS（但没验到什么） | GATE PASS（均值意义上有验证） |

当前域清单（`fuzz::sampleable`）：

```
i32  f32  f64  usize  u8  &str
Option<i32>  (i32,i32)  Vec<i32>
&[i32]  &[String]  Vec<String>
&[FnRec]  &FnRec  &mut [FnRec]
&HashMap<String, Vec<String>>  &HashSet<String>
+ 任意 &…Path
```

其中 `&[FnRec]` / `&FnRec` / `&mut [FnRec]` 是这一轮的关键：它把 `graph.rs`
整层（`index` / `reverse` / `ancestors` / `counts` / `public_failures` / `propagate`）
从「不可抽样」变成「可以挂契约」。方法是在生成的测试文件里注入一个
`mk_recs(seed)`：造 1~5 条记录，名字取自小集合、被调者互相指（含自指成环）、
状态按 rank 轮转。这样「调用图里的环」这种最难的形状也会被抽到。

## 3. 新增的 10 条契约（都是真契约，写错门禁会咬）

| 函数 | 咬住的性质 |
|---|---|
| `same_file` | 空改动集不匹配任何文件；非匹配时不得是后缀 |
| `arg_value` | 说 `Some` 就必须真出现过这个 key，且值是紧随其后的那个 |
| `rel` | 输出无反斜杠、长度不增 |
| `esc` | 转义后无真换行/回车、长度 ≤ 2s+1、引号数守恒 |
| `is_fn_start` | 双向蕴含（是函数头 ⟺ 含 `fn ` / 以 `fn ` 开头） |
| `module_of` | 无 `/`、无 `.rs`、长度不增 |
| `match_paren` | `open < len`；要么 None，要么下标 ≥ open 且该字节是 `)` |
| `split_params` | 段数 ≤ 逗号数 + 1；空输入空输出 |
| `extract_clauses` | 条数 ≤ `key` 出现次数 + 1；空 key 空输出 |
| `index` / `reverse` / `ancestors` / `ancestors_with` / `counts` / `public_failures` / `propagate` | 见 §4 |

## 4. 调用图那层的契约（Deed 的护城河，值得单独看）

- `propagate`：`trust(f) = min(自身, 所有被调者)` 的两条铁律——
  **信任只会下降不会被抬高**（`effective.rank() <= status.rank()`），
  以及**没有调用者的函数 effective 必须等于自身**。
- `index`：`len <= recs.len()`，且每个下标真的指向同名记录。
- `reverse`：反图的边总数等于原图的边总数（不丢边），键必须真当过被调者。
- `ancestors_with`：种子一定在结果里；结果里每个名字要么是种子、要么真在反图里出现过。
- `counts`：四档之和等于函数总数；`unproven` 那一档等于逐个数出来的个数。
- `public_failures`：条数等于「公开且 unproven」的个数；返回的名字都符合这个条件。

这六条里任何一条写歪，生成的抽样都会把它咬出来——不是形式主义，
它们各自都对应过一次真实的手误（见 §5）。

## 5. 这轮踩到的 6 个坑（工具被自己逼着改的地方）

1. **宏拒绝带 `return` 的函数体**。`match_paren` / `extract_clauses` / `same_file`
   原来都是多出口，挂契约直接编译报错：「函数体里有 return，会绕过后置条件检查」。
   三个函数都改成了单出口（`out: Option<usize>` / `while !key.is_empty()` / 布尔表达式）。
   **这是 P0 已知限制被真实撞上，不是新 bug——但说明限制会持续逼代码变形。**
2. **`{}` 打印不了 `&[String]` / `&Path`**。生成的 witness 行原来一律用 `{}`，
   加了引用型参数后整个测试编译不过。改成一律 `{:?}`。
3. **`catch_unwind` 不吃 `&mut [T]`**。`propagate(&mut [FnRec])` 要跨 unwind 边界，
   需要 `AssertUnwindSafe` 包一层。
4. **宏包一层 block 会断 `collect()` 的类型推断**（E0282）。`index` 的
   `.collect()` 必须显式写 `.collect::<HashMap<String, usize>>()`。
5. **`deed-cli::scan` 不能无条件 import**。生成的头里写死 `use {crate}::scan::…`，
   结果 tankdemo / bench10k / silence_guard 全部编译失败——它们没有这个模块。
   改成「只有真的用上 `FnRec` 型参数时才注入」（`needs_recs` 标记）。
6. **bin-only 函数永远无法被自己验收**。`arg_value` / `same_file` / `verdict_fail` /
   `read_crate_name` 都在 `main.rs` 里，而 `tests/deed_fuzz.rs` 只能 `use` 库。
   于是新建 `cli.rs` 把这四个纯函数搬进 lib——顺手也是更好的分层。

## 6. 时间预算（`--time-budget`）

新参数把抽样转成时间：`samples = clamp(secs * 1e6 / (契约函数数 * 2µs), 200, 默认值)`，
并打印「时间预算 20s ÷ 23 个契约函数 ≈ 每函数 120000 次抽样（按 2µs/次估）」。

这让「快慢」变成一个可以明说的量：**门禁耗时是抽样预算的函数，不是代码行数的函数**。
CI 里给 15~20 秒预算即可，本地想更狠就调大。

## 7. 还没做到的（诚实边界）

- `&self` 方法（`Status::rank`、`has_contract`、`dead_clauses`）仍然抽不了——
  扫描器不认 `impl` 块，调用路径会生成错。这是下一个射程缺口。
- `Option<(usize, usize)>`、`&mut Vec<FnRec>`、`Arc<Mutex<String>>` 也还不在域里，
  所以 `report::json`、`parse_file`、`run_tests` 仍未挂契约。
- 35% 是「函数条数」口径。按「代码行数」口径远低于此——大头（`mutate.rs` 的
  变异器、`scan.rs` 的解析主循环）还都在没契约的那一侧。
- 门禁通过 ≠ 契约够紧。`deed mutate --crate deed-cli` 之前就暴露过
  「有一批变异体存活、某条 ensures 零贡献」。下一轮该做的是拿变异分反推契约强度。

## 8. 复现

```powershell
$env:Path="~/.cargo/bin;$env:Path"
cd p0
cargo build
.\deed.cmd gate --crate deed-cli --time-budget 20     # 期望：tested 18 / 51，GATE PASS
.\deed.cmd gate --crate tankdemo --time-budget 15     # 期望：FAIL，仍咬 K1/K2/K3 那类缺陷
.\deed.cmd gate --crate silence_guard                 # 期望：FAIL（参数不可抽样 → unproven）
```
