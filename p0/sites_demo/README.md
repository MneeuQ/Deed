# sites_demo —— 台账与增量的最小夹具

三个 Java 文件 + 一份 spec，用来演示「同一个 spec 在三种状态下红、绿、只拦新增」。
它也是 `check_ledger.ps1` 的手工版：脚本里的八项断言等价于把下面这几条命令各跑一遍。

| 文件 | 内容 | 预期 |
|---|---|---|
| `a/Order.java` | `setScale(2, HALF_UP)` | 合规 |
| `b/Refund.java` | `setScale(2)` 无舍入模式 | 违规（存量） |
| `c/Settle.java` | `setScale(1, HALF_UP)` | 合规 |
| `d/Tax.java` | `setScale(4)` 无舍入且 4 位 | 违规（**新增**，用于演示增量拦截） |

规则（`demo.deedn`）：

```
each scale_no_round : setScale\(\s*(\d+)\s*\)\s*;   # 任何一处无舍入都算缺陷（聚合判定，只能全量）
each scale_any      : setScale\(\s*(\d+)            # 全部小数位（点级判定，可增量）
assert count(scale_no_round) == 0
forall v in @scale_any : v <= 2
```

## 手工跑一遍

```powershell
cd p0

# ① 全量：1 条不成立（b/Refund.java）→ exit 1
python deedjs.py sites --file sites_demo --spec sites_demo\demo.deedn --list 5

# ② 豁免那一处存量：转绿并计入台账 → exit 0
python deedjs.py sites --file sites_demo --spec sites_demo\demo.deedn --waive sites_demo\waivers.json

# ③ 录基线：接受现状 → exit 0，生成 demo.base.json
python deedjs.py sites --file sites_demo --spec sites_demo\demo.deedn --write-base sites_demo\demo.base.json

# ④ 增量无改动：存量放行、聚合判定 SKIP → exit 0
python deedjs.py sites --file sites_demo --spec sites_demo\demo.deedn --base sites_demo\demo.base.json

# ⑤ 增量有新增（d/Tax.java 的 4 位小数）→ exit 1，反例 v=4
python deedjs.py sites --file sites_demo --spec sites_demo\demo.deedn --base sites_demo\demo.base.json --list 8
```

注意 ④⑤ 依赖 ③ 生成的 `demo.base.json` 与当前 spec 一致。spec 改过之后旧基线会被拒绝（`exit 2`），
这是有意的：拿旧基线判「新增」等于算出一个假数。

`check_ledger.ps1` 会在临时目录里从零造同一套数据，所以它可以在任何机器上跑通，不依赖这里的产物。
