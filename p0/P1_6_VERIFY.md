# P1.6 验收报告（云端实测）

时间：2026-12-25 凌晨（云端 Linux，2 核 / 3.8G）
代码基线：gitee `main@94f8c98` + 云端本轮改动（未提交，待回传本机）
结论一句话：**四项门禁全部符合预期，变异测试从「13 条契约偏松」压到「1 条，且已证明是等价变异」，即真实偏松为 0。**

---

## 1. 四项门禁（最终基线）

| crate | 函数数 | 分布 | 耗时 | 判定 |
|---|---|---|---|---|
| deed-cli | 53 | tested 17 / assumed 36 / unproven 0 | ~60s（4000 样本） | **PASS** |
| tankdemo | 13 | tested 10 / unproven 3（K1/K2/K3） | ~5s | **FAIL（预期）** |
| silence_guard | 1 | unproven 1（参数类型不支持抽样） | <1s | **FAIL（预期）** |
| bench10k | 1200 | tested 100 / assumed 1100 | 5s（2000 样本） | **PASS** |

tankdemo 的三条 FAIL 正是 P0 抓到的真实数值缺陷，不是误报：
- `k1_preview_is_sound`（src/balance.rs:35）违约：后置条件
- `k2_fire_range_is_covered`（src/balance.rs:77）违约：后置条件
- `k3_point_blank_gap`（src/balance.rs:115）违约：后置条件

silence_guard 故意声明一个不可抽样类型的后置条件，用来证明「无法判定 ≠ 通过」——它必须 FAIL，否则门禁就是在自欺。

---

## 2. 变异测试：13 → 1（且这 1 条是等价变异）

命令：`deed mutate --crate deed-cli --max-per-fn 3 --budget 36 --samples 5000`（约 100s）

| 阶段 | 判为「契约偏松」的函数 |
|---|---|
| 修 `94f8c98` 之前 | 13 条（几乎全部是抽样器自毁造成的假阳性，见 SELF_POISON.md） |
| 修完后首轮实测 | 4 条：`covers` / `sampleable` / `propagate` / `collect` |
| 补强契约 + 补语料后 | 2 条：`covers` / `propagate` |
| **最终** | **1 条：`propagate`（等价变异，非漏洞）** |

`generate` 每一轮都被打印为「这些函数抽样器观测不到，本轮不算强弱」——它写着盘，本来就不该进抽样池，这是诚实的输出，不是漏判。

### 2.1 剩下这条为什么不是漏洞

```
⚠ L38  if rank[j] < m {   ⇒   if rank[j] <= m {
```

`rank[j] == m` 时，两个分支都是把同一个值再赋一次（赋值幂等），行为完全一致，属于**等价变异**。工具的 `is_equivalent` 只认 `i32/f32/f64` 这类标量参数，遇到 `&mut [FnRec]` 只能回答「不知道」，于是把它算作存活。这是工具的表达力上限，不是契约的强度问题。

### 2.2 三个真正的洞不在契约里，在语料里

`covers` 的 `<= 6 ⇒ < 6` 变异体连续多轮存活，不是契约写松了，而是**语料根本走不到那个边界**。逐层挖出三处：

1. `mk_recs` 造记录时 `params: Vec::new()` 恒为空 → 参数个数永远抽不到 6；改为按 `i % 8` 生成 0~7 个参数（新增 `TYPES` 常量做参数类型池）。
2. `STR_CORPUS` 里没有任何类型串 → `sampleable` 的 `&& ⇒ ||` 抽不到反例；补入 `Path`、`&Path`、`&mut Path`、`&Foo`、`&[FnRec]`、`HashMap<String,Vec<String>>` 等。
3. 记录条数上限是 5（`seed % 5 + 1`）、且记录从不带契约（`requires` 恒空，而 `covers` 第一关就是 `has_contract()`）→ 改成 `% 8 + 1`，并按 `i % 3 == 0` 随机制造带契约的记录。
4. 单条记录抽样（`&FnRec`）永远 `swap_remove(0)`，只拿第 0 条 → 在 `mk_recs` 末尾按种子 `out.rotate_left(k)`，让第 0 条随种子变化。

教训：**「契约偏松」的报警有三种来源，必须分开归因**——① 观测不到的函数（假阳性，已由 `#[deed(skip)]` + `effectful` 修掉）；② 契约真的松；③ 语料够不着边界（看起来像②）。第③种最阴，因为改契约永远修不好它。

---

## 3. 新发现：`--time-budget` 的换算系数错了约 400 倍

公式按 2µs/样本估，实测 debug 构建下约 **0.85ms/样本**（6000 样本 × 17 函数跑 87s 反推）。

后果：`--time-budget 20` 实际要跑二十分钟以上。第一次按此跑 `deed-cli` 门禁，17 分钟只跑完一个 crate，只能杀掉改回显式 `--samples`。

修法（已按方案 B 实施，见下）：
- 方案 A：把系数改成实测值（简单，但换机器/换 release 构建就又偏）。
- 方案 B：先跑一小批（如 200 样本）粗测单样本耗时，再折算总样本数（自适应，推荐）。
- 方案 C：`--time-budget` 内部转成「按批次检查已用时间，超了就停在当前批次」——结果可复现性差，但最贴近用户直觉。

### 3.1 已落地（方案 B）

`main::calibrate`：写一份只抽 200 次的测试 → 跑一遍（含编译，丢弃）→ 再跑一遍（源码没变，cargo 不重编，剩的全是抽样）→ 用第二遍耗时除以 `200 × 契约函数数` 得到单样本成本 → 折算「预算秒数 ÷ 单样本成本 ÷ 契约函数数」。系数从此是量出来的，不是猜的。

本机（Windows，debug）实测：

```
deed: 时间预算 20s，实测 0.474ms/次 × 23 个契约函数 ⇒ 每函数 1835 次抽样
54 个函数（比修前多 1 个，就是新加的 calibrate）… GATE: PASS
整条命令墙钟 32.5s（其中约 20s 是抽样，其余两次标定各含一次编译）
```

注意两点：
- 本机 0.474ms/次、云端 0.85ms/次，同一份代码差近 2 倍——固定系数注定不可移植，这本身就是方案 B 的理由。
- 标定要跑两遍 cargo，固定开销约 5~12s；预算小于 10s 时这笔开销占比过高，建议直接用 `--samples`。

---

## 4. 复现命令

```bash
export PATH=$HOME/.cargo/bin:$PATH
cd ~/deed/p0 && cargo build

# 四项门禁
./target/debug/deed gate --crate deed-cli      --samples 6000
./target/debug/deed gate --crate tankdemo      --samples 6000
./target/debug/deed gate --crate silence_guard
./target/debug/deed gate --crate bench10k      --samples 2000

# 变异（约 100s）
./target/debug/deed mutate --crate deed-cli --max-per-fn 3 --budget 36 --samples 5000

# 单函数复测 + 现场保留
DEED_MUT_DEBUG=1 DEED_MUT_KEEP=1 \
  ./target/debug/deed mutate --crate deed-cli --only covers --max-per-fn 3 --samples 5000
```

---

## 5. 状态与待办

- [x] 四项门禁在云端跑通并留档
- [x] 变异 13 → 1，且这条已归因为等价变异
- [x] 三个语料洞定位并修复（`mk_recs` 参数个数/条数/契约、`STR_CORPUS` 类型串、`&FnRec` 取样）
- [x] 云端改动回传本机并提交 Gitee
- [x] `--time-budget` 系数改为实测标定（方案 B）
- [ ] `main.rs:16` 的 `use std::fs;` 未使用警告清理
- [ ] K1/K2/K3 是否回写原游戏文件（等用户拍板，文件不可擅动）
