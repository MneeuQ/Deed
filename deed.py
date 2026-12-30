# -*- coding: utf-8 -*-
"""deed.py — Deed 规约语言 v0 MVP（单文件、零依赖）

一条完整垂直切片：
    解析 .deed  →  抽样校验契约（失败给 witness）  →  执行入口  →  信任格传播  →  发布门禁

用法:
    python deed.py examples/hello.deed
退出码: 0 = GATE PASS，1 = GATE FAIL
"""

import sys, re, random, itertools
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

FN_RE = re.compile(r"^(entry\s+)?fn\s+(\w+)\s*\(([^)]*)\)\s*->\s*(\w+)\s*$")
PARAM_RE = re.compile(r"(\w+)\s*:\s*(\w+)")
RANK = {"unproven": 0, "assumed": 1, "tested": 2, "proved": 3}
NAME = {v: k for k, v in RANK.items()}
INT_DOMAIN = [-5, -2, -1, 0, 1, 2, 3, 5, 7]
OUT = []          # 程序输出收集器（check 阶段会被清空，避免噪音）
_FNS = {}

BUILTINS = {
    "min": min, "max": max, "abs": abs, "len": len, "true": True, "false": False,
    "print": lambda *a: OUT.append(" ".join(str(x) for x in a)),
}


class Fn:
    def __init__(self, name, params, ret, entry):
        self.name, self.params, self.ret, self.entry = name, params, ret, entry
        self.requires, self.ensures, self.body = [], [], None
        self.declared = None            # #[trust = ...]
        self.status = "unproven"        # 自身检查结论
        self.reason = ""
        self.deps = set()               # 调用图出边
        self.effective = None           # 传播后的最终等级


def parse(text):
    fns, order, pending, cur = {}, [], None, None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("#[trust"):
            m = re.search(r"=\s*(\w+)", line)
            pending = m.group(1) if m else "assumed"
            continue
        m = FN_RE.match(line)
        if m:
            cur = Fn(m.group(2), [p.group(1) for p in PARAM_RE.finditer(m.group(3))], m.group(4), bool(m.group(1)))
            cur.declared = pending
            pending = None
            fns[cur.name], order = cur, order + [cur.name]
            continue
        if line.startswith("module "):
            continue
        if cur is None:
            raise SystemExit(f"第 {lineno} 行: 游离语句 -> {line!r}")
        if line.startswith("requires "):
            cur.requires.append(line[9:].strip())
        elif line.startswith("ensures "):
            cur.ensures.append(line[8:].strip())
        elif line.startswith("{"):
            if not line.endswith("}"):
                raise SystemExit(f"第 {lineno} 行: v0 只接受单行实现体 {{ expr }}")
            cur.body = line[1:-1].strip() or None
            for ident in re.findall(r"[A-Za-z_]\w*", cur.body):
                if ident in fns:
                    cur.deps.add(ident)
            cur = None
        else:
            raise SystemExit(f"第 {lineno} 行: 无法解析 -> {line!r}")
    return [fns[n] for n in order]


def _callable(fn):
    def f(*args):
        return ev(fn.body, dict(zip(fn.params, args)))
    return f


def ev(expr, env):
    scope = dict(BUILTINS)
    scope.update({n: _callable(f) for n, f in _FNS.items()})
    scope.update(env)
    return eval(expr, {"__builtins__": {}}, scope)


def gen_inputs(n):
    if n <= 3:
        for combo in itertools.product(INT_DOMAIN, repeat=n):
            yield combo
    for _ in range(2000):
        yield tuple(random.randint(-25, 25) for _ in range(n))


def check(fn, budget=2000):
    """返回 (ok, 已抽样数, witness)"""
    if fn.body is None:
        return False, 0, {"kind": "no-body", "fn": fn.name}
    valid = 0
    for args in gen_inputs(len(fn.params)):
        env = dict(zip(fn.params, args))
        if fn.requires and not all(ev(r, env) for r in fn.requires):
            continue
        valid += 1
        OUT.clear()
        try:
            val = ev(fn.body, env)
        except Exception as exc:
            val = f"raised:{type(exc).__name__}"
        finally:
            OUT.clear()
        env["result"] = val
        for idx, clause in enumerate(fn.ensures, 1):
            try:
                ok = ev(clause, env)
            except Exception as exc:
                return False, valid, {"kind": "eval-error", "fn": fn.name, "clause": f"ensures#{idx}",
                                      "expr": clause, "witness": args, "error": repr(exc)}
            if not ok:
                return False, valid, {"kind": "violated", "fn": fn.name, "clause": f"ensures#{idx}",
                                      "expr": clause, "witness": args, "observed": val}
        if valid >= budget:
            break
    return True, valid, None


def propagate(fns):
    rank, changed = {}, True
    while changed:
        changed = False
        for f in fns:
            dep = min([rank.get(d, RANK[f.status]) for d in f.deps] or [RANK["proved"]])
            new = min(RANK.get(f.status, 0), dep)
            if rank.get(f.name) != new:
                rank[f.name] = new
                changed = True
    for f in fns:
        f.effective = NAME[rank[f.name]]


def bar(title):
    print("\n" + "─" * 66)
    print(title)
    print("─" * 66)


def main():
    if len(sys.argv) < 2:
        raise SystemExit("用法: python deed.py <file.deed>")
    path = Path(sys.argv[1])
    src = path.read_text(encoding="utf-8")
    fns = parse(src)
    _FNS.update({f.name: f for f in fns})
    by_name = _FNS

    print("╔" + "═" * 64 + "╗")
    print("║" + f" DEED  {path.name}".ljust(64) + "║")
    print("╚" + "═" * 64 + "╝")

    # ---- [1/3] 契约检查 -------------------------------------------------
    bar("[1/3] 契约检查（抽样 + 反例）")
    failures = []
    for f in fns:
        ok, valid, witness = check(f)
        if f.body is None:
            f.status, f.reason = "unproven", "无实现体（规格-only）"
        elif ok:
            f.status = "assumed" if f.declared == "assumed" else "tested"
            f.reason = f"{valid} 组合法输入通过"
        else:
            f.status, f.reason = "unproven", "检查失败"
            failures.append(witness)

        mark = "✗" if not ok and f.body is not None else ("–" if f.body is None else "✓")
        print(f"  [{mark}] {f.name}({', '.join(f.params)}) -> {f.ret}")
        print(f"       {len(f.requires)} requires / {len(f.ensures)} ensures")
        if witness and "witness" in witness:
            print(f"       witness: 输入 {dict(zip(f.params, witness['witness']))}")
            print(f"                违反 {witness['clause']}: {witness['expr']}")
            print(f"                实际 result = {witness['observed']!r}")

    # ---- [2/3] 执行入口 -------------------------------------------------
    bar("[2/3] 执行入口")
    entries = [f for f in fns if f.entry and f.body]
    if not entries:
        print("  （本文件没有 entry fn，跳过）")
    for f in entries:
        OUT.clear()
        try:
            ev(f.body, {})
        except Exception as exc:
            print(f"  ✗ {f.name} 运行期异常: {exc!r}")
        for line in OUT:
            print(f"  → {line}")
        if not OUT:
            print(f"  （{f.name} 无输出）")
    if failures and entries:
        print("\n  注意：程序照样跑出了结果——「能跑」和「按契约做对了」是两件事，")
        print("        这正是 Deed 存在的理由。")

    # ---- [3/3] 信任报告 -------------------------------------------------
    bar("[3/3] 信任报告（人 review 的唯一界面）")
    propagate(fns)
    tip = {"proved": "已证明", "tested": "抽样通过", "assumed": "仅声明", "unproven": "未兑现"}
    for f in sorted(fns, key=lambda x: (-RANK[x.effective], x.name)):
        extra = ""
        if RANK[f.effective] < RANK[f.status]:
            low = [d for d in f.deps if by_name[d].effective in ("unproven", "assumed")]
            extra = "  ← 依赖衰减: " + ", ".join(f"{d}({by_name[d].effective})" for d in low)
        print(f"  {f.effective:<9}{f.name:<12}{tip[f.effective]}{extra}")

    dead = [f.name for f in fns if f.effective == "unproven"]
    print()
    if dead:
        print("GATE: FAIL —— 存在未兑现契约: " + ", ".join(dead))
        print("\n给 Agent 的修复输入（deed check --json 的等价物）：")
        for w in failures:
            print("  " + str(w))
        sys.exit(1)
    print("GATE: PASS")


if __name__ == "__main__":
    main()
