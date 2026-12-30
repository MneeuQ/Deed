# 抽样器把自己抽死了

> 一个「测试把自己覆盖掉，然后永远通过」的 bug。
> 它是 Deed 想抓的那类东西的最纯粹形态：**没有报错、没有红、门禁 PASS，
> 而证据是空的。**

## 症状

`deed mutate --crate deed-cli` 报 13 个函数「契约偏松」，其中 `verdict_fail` 最刺眼：

```
verdict_fail   recs.iter().any(|r| r.effective == Status::Unproven)  ⇒  ... != ...
```

手工把它改成 `!=`，`deed gate --samples 8000` 立刻 **FAIL / unproven ✗ 违约：后置条件**。
契约明明有牙，变异引擎却说它咬不住。也就是说，问题不在契约，在**跑测试这一侧**。

## 根因

`generate` 这个函数**自己也带契约**，于是它被样本生成器抽进了自己的测试里。
它的第一个参数是 `&Path`，而 `&Path` 的语料里正好有 `""`、`"."`、`"lib.rs"`、`"src"`、
`"src/tests"` 这些值。于是每跑一次探针，就相当于：

```rust
generate(<随机路径>, <随机 crate 名>, &[], &[], <随机 usize>);   // 真的执行！
```

后果三连：

1. 它把**正在运行的那份 `tests/deed_fuzz.rs` 覆盖掉了**，写成
   `deed fuzz done: 0 个函数 · 3 次抽样/函数`；
2. 那份测试随即变成空壳，`exit 0`，于是**任何一个变异体都「存活」**；
3. 顺手在工作目录里造出一堆垃圾：`lib.rs/`、`src/tests/`、`src/balance.rs/`、
   `tankdemo/src/lib.rs/` —— 目录名长得像源文件，因为 `dir` 参数就是语料里的路径串。

`cargo test` 只报了一行 `warning: unused variable: buf`（探针没被调用）。
门禁只认 `deed fuzz done:` 这行是否出现，于是「0 个函数」也被当成「跑过了」。

**这是自指塌缩**：工具的一部分在测试另一部分时，把测试的基础设施本身改写了。

## 修法（四处，都在代码里，不靠人记得）

1. `#[deed(skip = "理由")]`：给扫描器看的元数据，编译期原样放行。
   语义只有一条——**别拿随机参数抽我**，专给一调用就会改世界的函数用。
   `generate` 已经标上。
2. `fuzz::covers` 同时要求 `skip.is_none()` 且 `!effectful(body)`。
   `effectful` 是启发式兜底：函数体里出现 `fs::write`/`fs::remove`/`Command::new`
   这类动作就不抽（先剥掉字符串字面量，否则检测器会把自己判成有副作用）。
3. `run_tests`：`deed fuzz done: N 个函数` 里的 `N` 必须 `> 0`，
   否则直接 `exit 2`（门禁无法判定），不再拿「0 个函数」当通过。
4. `generate` 写盘失败不再被 `let _ =` 吞掉；`copy_crate` 拒收名字以 `.rs` 结尾的目录。

## 修完的实测

| | 修之前 | 修之后 |
|---|---|---|
| `verdict_fail` 变异体 | 存活（误报） | **被咬住**，命中 `#0=1` |
| `deed gate --crate deed-cli` | PASS（但测试是空壳） | PASS，`tested 17 / 52`，且抽样数 > 0 |
| 抽样池 | 24 个函数（含义一个自毁装置） | 23 个函数 |

## 留下来的一条教训

> 一个能改世界的函数，被放进「拿随机参数调它」的池子里，就不是在被观察，
> 而是在被允许动手。抽样器的射程表（`REACH.md`）只管「参数类型认不认识」，
> 从来不管「调下去会不会出事」。后者需要作者声明，不能靠猜。
