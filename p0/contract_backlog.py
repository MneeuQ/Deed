#!/usr/bin/env python3
# contract_backlog.py —— 给存量 Python 代码排一份「该先给谁补契约」的清单
#
# 为什么需要它：引擎到这一版已经够用了（scan / fuzz / extract / mutate 都能跑），
# 但真实仓库的实测结果是「495 个 .py、6122 个函数、0 条 @ensures」。
# 也就是说下一步的工作量**不在引擎，而在给存量代码补契约**——而补契约是个体力活，
# 一个人一天能写几条，所以「先写哪几条」比「怎么写」更决定这件事有没有回报。
#
# 打分只回答问题：**这条契约写了，能不能咬住真问题，而且今天就能跑起来**。
# 两个维度各占一半：
#   咬得住（有判据）  —— 数值边界、除法、max/min、常量阈值。这类函数天生有「该多少」的性质。
#   跑得动（可抽样）  —— 参数是基本类型、无 self、无 async。抽样器到不了的地方写了也白写。
#
# 它刻意**不去猜**函数在做什么业务。从一个函数体里推断「这函数该保证什么」是模型该做的事，
# 而这里只标出「这里有东西可保证」——把人送到该动脑的位置，不替人下结论。

import argparse
import ast
import io
import json
import os
import re
import sys

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# 抽样器认识的基本类型（对应 deedpy 的 @param number / int / unit）
SCALARS = {"int", "float", "complex"}


def _names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _is_num(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
        and not isinstance(node.value, bool)


def _annot_kind(fn):
    """从类型注解判断参数能不能被抽样。没有注解时返回 None（未知，按可抽样处理但少加分）。"""
    kinds = []
    for a in list(fn.args.args) + list(fn.args.kwonlyargs):
        ann = a.annotation
        if ann is None:
            kinds.append(None)
        elif isinstance(ann, ast.Name):
            kinds.append(ann.id)
        else:
            kinds.append(ast.dump(ann)[:20])
    return kinds


def score_fn(fn, path):
    """返回 (score, reasons)。reasons 是「这条契约能咬住什么」的人话说明。"""
    score = 0
    reasons = []
    params = [a.arg for a in list(fn.args.args) + list(fn.args.kwonlyargs)]
    pset = set(params)

    # ---- 跑得动吗（抽得到样）
    bad = [p for p in params if p in ("self", "cls")]
    if bad:
        score -= 3
        reasons.append("方法（self）：抽样器不构造实例")
    if isinstance(fn, ast.AsyncFunctionDef):
        score -= 3
        reasons.append("async：驱动是同步直调")
    # 嵌套函数：deedpy 只认顶层
    kinds = _annot_kind(fn)
    unknown = sum(1 for k in kinds if k is None)
    scalar = sum(1 for k in kinds if k in SCALARS)
    if scalar:
        score += 2
        first = params[[k in SCALARS for k in kinds].index(True)]
        reasons.append(f"参数带数值注解（{scalar} 个）：可写 @param {first} range <lo> <hi>")
    if unknown and not scalar:
        score += 0
        reasons.append("参数无类型注解：先补 @param 才能抽样")
    if len(params) > 4:
        score -= 1
        reasons.append(f"{len(params)} 个参数：抽样维度太高，覆盖会变稀")
    if len(params) == 0:
        score -= 2
        reasons.append("无参数：抽样器无输入可抽")

    body = fn.body
    # ---- 咬得住吗（有判据）
    # 1) 数值边界比较：if x < N / x > N，且 N 是字面量
    bounds = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Compare):
            left = n.left
            if isinstance(left, ast.Name) and left.id in pset:
                for op, comp in zip(n.ops, n.comparators):
                    if isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) and _is_num(comp):
                        bounds.append((left.id, comp.value))
    if bounds:
        score += 3
        names = "、".join(sorted({b[0] for b in bounds}))
        reasons.append(f"参数与字面量比大小（{names}，{len(bounds)} 处）：禁入/饱和类契约")

    # 2) 除法：分母含参数 → 除零是真问题
    for n in ast.walk(fn):
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div):
            if isinstance(n.right, ast.Name) and n.right.id in pset:
                score += 3
                reasons.append(f"除以参数 {n.right.id}：除零风险，`@requires {n.right.id} != 0` 立得住")
                break
            if isinstance(n.right, ast.BinOp) and _names(n.right) & pset:
                score += 2
                reasons.append("除以含参数的表达式：除零风险")
                break

    # 3) max/min/clamp：这两类调用几乎总在表达「范围」
    for n in ast.walk(fn):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("max", "min", "round"):
            score += 2
            reasons.append(f"用了 {n.func.id}()：范围/取整性质好写")
            break

    # 4) 模块级常量当阈值：数值口径多半在常量里
    for n in ast.walk(fn):
        if isinstance(n, ast.Name) and n.id.isupper() and n.id not in pset and len(n.id) > 2:
            score += 1
            reasons.append(f"引用常量 {n.id}：口径不写死，契约可以对齐常量")
            break

    # 5) 体量：太长的函数写契约要读懂全部，太短的（一个 return）没什么性质
    nlines = (fn.end_lineno or fn.lineno) - fn.lineno + 1
    if nlines <= 4:
        score -= 1
        reasons.append(f"仅 {nlines} 行：可能没有性质可写")
    elif nlines <= 25:
        score += 1
    elif nlines > 60:
        score -= 1
        reasons.append(f"{nlines} 行：读懂成本高，先放后面")

    return score, reasons, nlines, params


def walk_js(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if not d.startswith(".") and d not in ("node_modules", "dist", "build", "vendor")]
        for f in filenames:
            if f.endswith((".js", ".mjs")) and not f.startswith("."):
                yield os.path.join(dirpath, f)


# ---- JS 侧：没有 ast，只能按文本给信号。这里刻意只认「结构上确定」的几种形状，
# ---- 认不出来就少给分，宁可漏掉，不要把一个 switch 语句夸成「有边界可写」。
JS_SCALARS = {"number", "int", "unit"}


def score_js(name, params, body, ann, nlines):
    score = 0
    reasons = []
    pset = [p for p in params if p]

    if len(pset) == 0:
        score -= 2
        reasons.append("无参数：抽样器无输入可抽")
    if len(pset) > 4:
        score -= 1
        reasons.append(f"{len(pset)} 个参数：抽样维度太高，覆盖会变稀")
    if re.search(r"\bthis\b", body):
        score -= 3
        reasons.append("用 this：抽样器不构造对象，打了也验不到")
    if re.search(r"\basync\b", body) or re.search(r"\bawait\b", body):
        score -= 3
        reasons.append("async/await：驱动是同步直调")

    # 有 @param 类型注解才算「今天跑得动」，否则先补注解
    typed = []
    for line in ann:
        m = re.match(r"\s*//\s*@param\s+([A-Za-z_$][\w$]*)\s+(\w+)", line)
        if m and m.group(2).lower() in JS_SCALARS:
            typed.append(m.group(1))
    if typed:
        score += 2
        reasons.append(f"参数带类型注解（{len(typed)} 个）：可直接抽样")

    # 1) 参数与字面量比大小
    bounds = []
    for p in pset:
        e = re.escape(p)
        if re.search(rf"\b{e}\s*(<=|>=|<|>)\s*-?\d", body) or \
           re.search(rf"-?\d\s*(<=|>=|<|>)\s*{e}\b", body):
            bounds.append(p)
    if bounds:
        score += 3
        reasons.append(f"参数与字面量比大小（{'、'.join(bounds)}）：禁入/饱和类契约")

    # 2) 除以参数
    divp = [p for p in pset
            if re.search(rf"/\s*{re.escape(p)}\b", body) or re.search(rf"\([^()]*\b{re.escape(p)}\b[^()]*\)\s*/", body)]
    if divp:
        score += 3
        reasons.append(f"除以参数 {divp[0]}：除零风险，`@requires {divp[0]} !== 0` 立得住")

    # 3) Math.max/min/round/toFixed
    m = re.search(r"Math\.(max|min|round|floor|ceil)|\btoFixed\(", body)
    if m:
        score += 2
        reasons.append(f"用了 {m.group(0)}：范围/取整性质好写")

    # 4) 全大写常量当阈值（JS 里 const 惯例）
    c = re.search(r"\b([A-Z][A-Z0-9_]{2,})\b", body)
    if c:
        score += 1
        reasons.append(f"引用常量 {c.group(1)}：口径不写死，契约可对齐常量")

    if nlines <= 4:
        score -= 1
        reasons.append(f"仅 {nlines} 行：可能没有性质可写")
    elif nlines <= 25:
        score += 1
    elif nlines > 60:
        score -= 1
        reasons.append(f"{nlines} 行：读懂成本高，先放后面")
    return score, reasons


def audit_js_file(path, root):
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return []
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import deedjs
    out = []
    for d in deedjs.decls(src):
        body = src[d["start"]:d["end"]]
        nlines = body.count("\n") + 1
        ann = d.get("ann") or []
        score, reasons = score_js(d["name"], d.get("params") or [], body, ann, nlines)
        out.append({
            "name": d["name"],
            "file": os.path.relpath(path, root).replace("\\", "/"),
            "line": src[:d["start"]].count("\n") + 1,
            "score": score,
            "lines": nlines,
            "params": d.get("params") or [],
            "has_contract": any("@ensures" in a for a in ann),
            "reasons": reasons,
            "decorated": False,
        })
    return out


def walk_py(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if not d.startswith(".") and d not in ("__pycache__", "node_modules", "site-packages", ".venv")]
        for f in filenames:
            # 以点开头的文件是工具自己的产物（.deedpy_harness.py / .deedpy_mut.py），不是被测代码
            if f.endswith(".py") and not f.startswith("."):
                yield os.path.join(dirpath, f)


def audit_file(path, root):
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
        tree = ast.parse(src)
    except (SyntaxError, OSError):
        return []
    out = []
    lines = src.splitlines()
    for node in tree.body:      # 只看顶层：嵌套/方法抽样器到不了
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            score, reasons, nlines, params = score_fn(node, path)
            ann = [ast.get_source_segment(src, d) or "" for d in node.decorator_list]
            # 契约写在函数上方的注释里：只看紧邻的 12 行，隔太远的不算它的
            head = "\n".join(lines[max(0, node.lineno - 13):node.lineno - 1])
            out.append({
                "name": node.name,
                "file": os.path.relpath(path, root).replace("\\", "/"),
                "line": node.lineno,
                "score": score,
                "lines": nlines,
                "params": params,
                "has_contract": "@ensures" in head,
                "reasons": reasons,
                "decorated": bool(ann),
            })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="排一份「该先给谁补契约」的清单")
    ap.add_argument("--file", required=True, help="要扫的目录")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--md", help="把清单写成 markdown（给 PR / issue 用）")
    ap.add_argument("--all", action="store_true", help="把已经有契约的函数也列出来（默认只列待补的）")
    ap.add_argument("--lang", choices=["auto", "py", "js"], default="auto",
                    help="扫哪种代码（auto：目录里有 .py 就按 Python，否则按 JS）")
    a = ap.parse_args(argv)

    root = a.file
    if not os.path.isdir(root):
        print(f"contract_backlog: {root} 不是目录（门禁的单位是仓库，不是文件）")
        return 2

    lang = a.lang
    if lang == "auto":
        lang = "py" if any(True for _ in walk_py(root)) else "js"
    label = "顶层同步函数" if lang == "py" else "顶层函数"

    fns = []
    if lang == "py":
        for p in walk_py(root):
            fns += audit_file(p, root)
    else:
        for p in walk_js(root):
            fns += audit_js_file(p, root)
    if not fns:
        print(f"contract_backlog: {root} 里没有可扫的{label}")
        return 1

    total = len(fns)
    if not a.all:
        # 已经写过 @ensures 的不进清单：这份清单回答的是「下一步该动谁」
        fns = [f for f in fns if not f["has_contract"]]
    fns.sort(key=lambda f: (-f["score"], f["file"], f["line"]))
    top = fns[:a.top]
    worth = [f for f in fns if f["score"] >= 3]
    runnable = [f for f in fns if not any("抽样器" in r or "async" in r for r in f["reasons"])]

    if a.json:
        print(json.dumps({
            "root": root, "functions": len(fns), "worth": len(worth),
            "runnable": len(runnable), "top": top,
        }, ensure_ascii=False, indent=1))
        return 0

    print(f"补契约清单   {root}")
    print("-" * 88)
    print(f"顶层同步函数 {total} 个（待补 {len(fns)}）· 值得先写（分数≥3）{len(worth)} 个 · 抽样器够得着 {len(runnable)} 个"
          f"（{len(runnable) * 100 // max(len(fns), 1)}%）")
    print("-" * 88)
    for i, f in enumerate(top, 1):
        print(f"{i:2}. [{f['score']:+d}] {f['file']}:{f['line']}  {f['name']}({', '.join(f['params']) or ''})"
              f"  {f['lines']} 行")
        for r in f["reasons"][:3]:
            print(f"      · {r}")
    print("-" * 88)
    print("读法：分数是「写了能咬住 + 今天跑得动」的合成，不是重要性排名。")
    print("      带「方法/async」扣分的那些，除非先让抽样器支持实例化，否则写了也不会被验。")

    if a.md:
        L = [f"# 补契约清单：{root}", "",
             f"顶层同步函数 **{len(fns)}** 个，其中值得先写（分数 ≥3）**{len(worth)}** 个，"
             f"抽样器够得着 **{len(runnable)}** 个（{len(runnable) * 100 // max(len(fns), 1)}%）。", "",
             "| # | 分数 | 位置 | 函数 | 行数 | 能咬住什么 |", "|---|---|---|---|---|---|"]
        for i, f in enumerate(top, 1):
            why = "；".join(f["reasons"][:2]).replace("|", "\\|")
            L.append(f"| {i} | {f['score']:+d} | `{f['file']}:{f['line']}` | `{f['name']}` | {f['lines']} | {why} |")
        L += ["", "> 分数只回答「写了能不能咬住、今天跑不跑得动」，不代表业务重要性。"]
        open(a.md, "w", encoding="utf-8").write("\n".join(L) + "\n")
        print(f"已写 {a.md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
