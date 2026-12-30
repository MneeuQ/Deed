#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deedpy —— Deed 的 Python 后端（P3 的第二块砖）

和 deedjs 同一套指令、同一套退出码，换的是被测语言，不是写法：

    # @param    a v3              （可选；默认 number，v3 = 三个数的列表）
    # @requires len(a) == 3
    # @ensures  result >= 0
    def f(a):
        ...

两条和 deedjs 一样的硬规矩：

  1. 契约挂在函数上方，被测代码一个字符都不改——「不改语言」是 Deed 的立身之本。
     所以这里不要求 decorator、不要求类型注解，只认紧贴 def 的那几行 `#` 注释。
  2. 判定式不许变成第二个程序：只许数字/名字/四则/比较/and·or·not/下标/白名单函数，
     出现属性访问（`result.__class__`）、lambda、推导式一律 exit 2。

子命令（`--file` 给一个 .py，或给一个目录：目录按模块逐个跑再汇总）：

    scan     只读契约，出信任表（不执行被测代码）
    fuzz     生成 Python 驱动，随机抽样，打印 witness
    extract  按名字抽出函数（可附旁挂契约），落成可直接 python 跑的 .py
    mutate   变异测试：契约到底有没有牙齿（KILLED / SURVIVED / EQUIVALENT）
    sites    透传给语言无关的取数引擎（deedjs.py：正则取数与被测语言无关）
    init     同上（自举：从存量口径提炼候选规则）

退出码（与 EXIT_CODES.md 里 sites 一节同一套语义）：

    0  通过：所有 @ensures 在抽样里都成立
    1  不通过：① 有 VIOLATION（契约被样本证伪）
              ② 这个文件里一条 @ensures 都没有——跑了等于没跑，不许算绿
              ③ 判定求值失败（名字写错之类，契约已经和代码无关了）
    2  用法或契约写错：语法错、白名单之外的语法、@param 类型不认识、
       @param 名字不是参数、函数找不到、文件解析不了、被测模块 import 不成立

目录模式 `scan --file <目录> --json`（喂项目级信任表，`mode=tree`）：

    modules[]   每个被扫到的 .py 一项，**含 0 契约的**（只列有契约的，覆盖率会自己算成 100%）
        file / functions / requires / ensures / no_contract / unchecked /
        not_applicable / fns[]
        fns[]   该模块全部 def：顶层、类内方法（Cls.m）、嵌套（outer.inner）、async 都算，
                按 def 行号排；name / line / requires / ensures / reachable / na 与 deedjs
                的 rows 同名同义（reachable=false 且 na=false 才是真缺口：写了契约也抽不到）
    totals      modules（== len(modules)，被扫模块总数）/ functions / requires /
                ensures / no_contract / unchecked / not_applicable / unreachable，
                全部是 modules[] 的合计
    broken      有模块解析不了时给相对路径数组（同时仍 exit 2，不为了输出而放松退出码）

    unchecked   门禁**不采样**的函数数：嵌套函数、属性/协议钩子、构造不出实例的类方法、
                嵌套类的方法。它们那几行契约只表示「源码里写了」，不代表
                「验过」——算覆盖率分母时把它们剔掉才诚实。0 就是这类函数一个都没有。
                no_contract 则是另一件事：一条 @requires/@ensures 都没有的函数数。
    not_applicable  unchecked 里「本来就不该验」的那部分（dunder、property）。
                单列出来是因为把它算成缺口是**谎报**：标准库里 2582 个 dunder 会让
                「够不着」凭空变成 78%，而真相是那些方法验了也只会产出假信息。
                unchecked - not_applicable 才是「想验而暂时验不了」的真缺口。
    unreachable 其中**写了契约却抽不到**的函数数（fns[].unreach 逐条给原因）。
                这几个是门禁的欠账：源码里看着像「验过」，实际一条也没验。

两轮扩面把「方法够不着」从设计限制压成了真缺口清单：

  - 类实例方法进门禁：能构造出实例就构造一次，getattr 取方法，抽样参数不含 self；
    @staticmethod / @classmethod 直接取类属性，跟能不能构造无关。
  - 构造规则（`_ctor_spec`）：无参构造最容易；`__init__` 除 self 外要参数时，
    **只有函数体是纯赋值**（只含赋值语句、右值里没有 Call）才用抽样值构造——
    否则一个 open()/连库的构造函数会被门禁真的执行一次。
  - async 进门禁：驱动用 `asyncio.run` 取回真实返回值，与同步共用同一份抽样循环。
  - 构造不出来 / 构造有副作用 → 不静默跳过：打 `UNREACH 类.方法 —— 原因`，
    且该模块不算通过（exit 1）。契约写在够不着的地方，就不许被当成「验过」。
  - dunder 与 property 判「不该验」而不是「够不着」：返回值不是业务结果，
    与其谎报缺口，不如明说这一类不在门禁的射程内（见 not_applicable）。

与 deedjs 的两处**刻意**差异（都朝「宁可不判，也不假判通过」的方向）：
  - `@param a zzz` 这种类型笔误是 exit 2。deedjs 的正则只匹配已知类型，
    写错的那些会被静默忽略，然后按 number 抽样——契约看着在跑，其实抽的不是那个东西。
  - 一条 @ensures 都没有是 exit 1。deedjs 此时打印 `RUN 0 SAMPLES, VIOLATIONS 0` 并 exit 0，
    门禁绿得毫无内容。

为什么用 ast 而不是正则找函数：Python 的函数边界靠缩进，正则切不出块；
一旦切错（多行字符串里的 `def`、装饰器、嵌套函数），后面所有抽样都在审一段幻影代码。
ast 是标准库，解析不了就是解析不了，exit 2 说清楚，不猜。
"""
import argparse
import ast
import io
import json
import os
import re
import subprocess
import sys
import tokenize

NUM, V3, UNIT, V2, PTS, HEX, INT = "number", "v3", "unit", "v2", "pts", "hex", "int"
TYPES = (NUM, V3, UNIT, V2, PTS, HEX, INT)

# 判定式里允许出现的函数。刻意短：契约要能被人一眼看完，
# 一长串白名单等于给判定式开了后门。
SAFE_NAMES = ("len", "abs", "min", "max", "round", "sum", "all", "any", "sorted",
              "float", "int", "str", "bool", "list", "tuple", "isinstance")


class DeedError(Exception):
    """「这次运行本身没成立」——一律 exit 2，不与被测代码的缺陷混为一谈。"""


# ---------------------------------------------------------------- 读源码

def _read(path):
    # utf-8-sig：Windows 上被人用记事本存过的 .py 带 BOM，读成普通 utf-8 会在
    # 第 1 行留一个 \ufeff，ast 报 invalid non-printable character。这不是代码缺陷。
    try:
        return open(path, encoding="utf-8-sig").read()
    except OSError as e:
        # 读不到文件是「这次运行没成立」，不是被测代码的缺陷：exit 2 说清楚
        raise DeedError(f"读不了 {path}：{e.strerror or e}")


def mask_py(src):
    """把注释与字符串清成等长空白（用 tokenize，不是正则）。

    为什么要掩码：变异测试是在函数体里逐行换算子的。如果那一行是
    `# 只有 a <= b 才对` 或者 `msg = "a <= b"`，正则也会把它当成变异点，
    生成的变异体行为与原函数一模一样，于是被判成「存活」——
    契约被一个根本不存在的变异体冤枉成偏松。
    等长替换是为了让掩码串与原串的偏移一一对应，改的时候落在原文上。
    """
    lines = src.split("\n")
    out = [list(ln) for ln in lines]
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return src  # 读不了就退回原文：宁可少几个变异点，也不造假
    for t in toks:
        name = tokenize.tok_name.get(t.type, "")
        if not (t.type == tokenize.COMMENT or t.type == tokenize.STRING
                or name.startswith("FSTRING")):
            continue
        (sr, sc), (er, ec) = t.start, t.end
        for r in range(sr, min(er, len(out)) + 1):
            row = out[r - 1]
            lo = sc if r == sr else 0
            hi = ec if r == er else len(row)
            for i in range(lo, min(hi, len(row))):
                row[i] = " "
    return "\n".join("".join(r) for r in out)


def _parse(src, path="<src>"):
    """(ast, lines, starts)。语法错就是 exit 2：解析不了的模块，说什么都不可信。"""
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        raise DeedError(f"{os.path.basename(path)} 解析不了（第 {e.lineno} 行）：{e.msg}")
    lines = src.split("\n")
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln) + 1)
    return tree, lines, starts


def decls(src, path="<src>"):
    """顶层函数 → [{name, params, start, end, ann, ...}]，外加两类「本轮没覆盖」的计数。

    这是**抽函数 / 变异**用的口径（extract、mutate 要在源码里切一段出来，
    方法切出来会带着 self，落盘就是跑不了的半截代码）。fuzz/scan 不走这里，
    走 gate_decls：顶层同步函数 + 可无参构造类里的同步方法，那才是门禁真正能抽样的集合。

    async 也不进：await 之后才有的值不是返回值，抽样拿到的是一个协程对象，
    对它判 `result >= 0` 只会 TypeError。宁可不判（并说出来），也不假判。
    """
    tree, lines, starts = _parse(src, path)

    out, methods, asyncs = [], 0, 0
    for node in tree.body:
        if isinstance(node, ast.AsyncFunctionDef):
            asyncs += 1
        elif isinstance(node, ast.FunctionDef):
            out.append(_decl_of(node, lines, starts))
        elif isinstance(node, ast.ClassDef):
            methods += sum(1 for b in node.body
                           if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return out, methods, asyncs


def _deco_names(node):
    """装饰器名字的末段（`@staticmethod` / `@functools.cached_property` / `@dataclass(...)`）。"""
    out = []
    for dec in node.decorator_list:
        t = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(t, ast.Name):
            out.append(t.id)
        elif isinstance(t, ast.Attribute):
            out.append(t.attr)
    return out


def _deco_kind(node):
    """这个 def 属于哪一类。只认这四种，其余按普通实例方法处理。"""
    names = _deco_names(node)
    for n, k in (("staticmethod", "static"), ("classmethod", "class"),
                 ("property", "property"), ("cached_property", "property"),
                 # @x.setter / @x.deleter 同样是 property 的入口：取到的是赋值动作，不是函数
                 ("setter", "property"), ("deleter", "property")):
        if n in names:
            return k
    return "instance"


def _ctor_is_pure(fn):
    """__init__ 的函数体是不是「纯赋值」—— 只有纯赋值才敢用抽样值构造实例。

    为什么必须有这条：用随机值构造对象，就是在执行被测代码。一个 __init__ 里
    `open()` / 连数据库 / 起线程的类，抽样器一构造就会真的去干那些事。
    fuzz 本来就执行被测函数，但**新开一个执行面**（构造函数）是这轮才引入的，
    所以规则选最保守的那一档：体里只许赋值、且右值里不许出现任何 Call。
    `self.x = x` 过，`self.f = open(name)` 不过，`self.y = max(x, 0)` 也不过——
    两条宁可错杀，也不让门禁替用户跑构造函数里的副作用。
    """
    for st in fn.body:
        if isinstance(st, ast.Pass):
            continue
        if isinstance(st, ast.Expr):
            # docstring 或 `self.x` 这种空表达式语句
            if isinstance(st.value, ast.Constant) and isinstance(st.value.value, str):
                continue
            return False
        if isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for n in ast.walk(st):
                if isinstance(n, ast.Call):
                    return False
            continue
        return False
    return True


def _ann_type(ann):
    """注解 → 抽样类型名。认不出来就按 number：构造只是为了让方法能跑，不是判定的核心。"""
    if isinstance(ann, ast.Name):
        return {"int": INT, "float": NUM, "bool": NUM}.get(ann.id, NUM)
    return NUM


def _ctor_spec(cls):
    """构造这个类要怎么做 → (ok, [(参数名, 抽样类型)], 原因)。

    与老 `_constructible` 的差别：无参构造只是最容易的一种。真实代码里大量是
    `def __init__(self, w)` 这种一行赋值的 value class —— 它们的方法完全可验，
    以前却整批被判「够不着」（Python 标准库里 2878 个方法卡在这一条上）。
    所以现在允许**带参构造**，但只在 __init__ 是纯赋值时（见 `_ctor_is_pure`）。
    """
    decos = _deco_names(cls)
    if any("dataclass" in n for n in decos):
        need = []
        for b in cls.body:
            if not isinstance(b, ast.AnnAssign) or not isinstance(b.target, ast.Name):
                continue
            if b.value is not None:
                continue
            if isinstance(b.annotation, ast.Name) and b.annotation.id == "ClassVar":
                continue
            need.append((b.target.id, _ann_type(b.annotation)))
        # dataclass 的 __init__ 是装饰器生成的纯赋值，构造安全
        return True, need, ""
    for b in cls.body:
        if not isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if "abstractmethod" in _deco_names(b):
            return False, [], "含 @abstractmethod（%s），实例化会抛 TypeError" % b.name
        if b.name == "__init__":
            a = b.args
            pos = list(getattr(a, "posonlyargs", [])) + list(a.args)
            ndef = len(a.defaults)
            need_pos = pos[:len(pos) - ndef] if ndef else pos
            if need_pos and need_pos[0].arg in ("self", "cls"):
                need_pos = need_pos[1:]
            need = [(p.arg, _ann_type(p.annotation)) for p in need_pos]
            need += [(k.arg, _ann_type(k.annotation))
                     for k, dflt in zip(a.kwonlyargs, a.kw_defaults) if dflt is None]
            if not need:
                return True, [], ""
            if not _ctor_is_pure(b):
                return False, [], ("__init__ 除 self 外还需要参数（%s），"
                                   "而它的函数体不是纯赋值：用抽样值构造会执行真实副作用"
                                   % "、".join(n for n, _ in need))
            return True, need, ""
    return True, [], ""


def _constructible(cls):
    """这个类能不能**无参**构造出实例 → (bool, 原因)。

    保留这个名字是因为它是「最保守那一档」问法；真正驱动用的是 `_ctor_spec`
    （它允许带参构造）。两者判错的方向一致：宁可说不能，也不假装能。
    """
    ok, need, why = _ctor_spec(cls)
    if ok and need:
        return False, "__init__ 除 self 外还需要参数（%s）" % "、".join(n for n, _ in need)
    return ok, why


def _walk_defs(body, prefix="", cls_stack=(), nested_in_fn=False):
    """按源码顺序产出全部函数：(node, 带前缀的名字, 外层类链, 是否在函数体内)。

    名字带前缀（`Cls.method`、`outer.inner`），纯粹为了在信任表里指得清是哪一段代码。
    """
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node, prefix + node.name, cls_stack, nested_in_fn
            yield from _walk_defs(node.body, prefix + node.name + ".", cls_stack, True)
        elif isinstance(node, ast.ClassDef):
            yield from _walk_defs(node.body, prefix + node.name + ".",
                                  cls_stack + (node,), nested_in_fn)


def _where(node, cls_stack, nested_in_fn):
    """门禁够不够得着这个 def → (reachable, 原因, 类别)。

    够得着 == 真的能被抽样。这个判断只有一处：scan / fuzz / fns[] 的 reachable
    全走它，于是「reachable 写着 true 而实际一条样本都抽不到」在结构上不会发生。

    类别把「够不着」拆成两种，这是 2026-12-26 深夜的第二次口径修正：
      "na"      本来就不该验（dunder、property）——把它们算进「够不着」是**谎报缺口**，
                读者会以为「再努力一把就能验」，其实验了也是假信息
      "unreach" 想验但暂时验不了（嵌套 def / 构造有副作用）——这才是真缺口，要列出原因
    两种都在 unchecked 里（不采样），但信任表要把它们分开说。
    """
    if isinstance(node, ast.AsyncFunctionDef):
        # async 在 2026-12-26 深夜放出来了：返回值不在协程对象上，但 `asyncio.run` 之后就在了。
        # 驱动是生成的代码，加一层 run 是零成本的——所以「async 够不着」从此不再是设计，是不存在的限制。
        if nested_in_fn:
            return False, "定义在函数体内（嵌套 def / 局部类）：模块命名空间里没有入口", "unreach"
        if not cls_stack:
            return True, None, "ok"
        if len(cls_stack) > 1:
            return False, "嵌套类 %s：入口路径不在本轮的构造规则里" % ".".join(
                c.name for c in cls_stack), "unreach"
        if node.name.startswith("__") and node.name.endswith("__"):
            return False, "dunder 方法（%s）：协议钩子，返回值不是业务结果" % node.name, "na"
        kind = _deco_kind(node)
        if kind == "property":
            return False, "property：取到的是值，不是可调用的函数", "na"
        if kind in ("static", "class"):
            return True, None, "ok"
        ok, _, why = _ctor_spec(cls_stack[0])
        if not ok:
            return False, "类 %s 构造不出实例：%s" % (cls_stack[0].name, why), "unreach"
        return True, None, "ok"
    if nested_in_fn:
        return False, "定义在函数体内（嵌套 def / 局部类）：模块命名空间里没有入口", "unreach"
    if not cls_stack:
        return True, None, "ok"
    if len(cls_stack) > 1:
        return False, "嵌套类 %s：入口路径不在本轮的构造规则里" % ".".join(
            c.name for c in cls_stack), "unreach"
    if node.name.startswith("__") and node.name.endswith("__"):
        # __init__ / __eq__ 之类是协议钩子：它们的「返回值」不是业务结果，
        # 抽样拿到的 None 判什么都对不上契约，判出来的红也是假的。
        return False, "dunder 方法（%s）：协议钩子，返回值不是业务结果" % node.name, "na"
    kind = _deco_kind(node)
    if kind == "property":
        return False, "property：取到的是值，不是可调用的函数", "na"
    if kind in ("static", "class"):
        return True, None, "ok"                 # 取类属性就能调，跟能不能构造无关
    ok, _, why = _ctor_spec(cls_stack[0])
    if not ok:
        return False, "类 %s 构造不出实例：%s" % (cls_stack[0].name, why), "unreach"
    return True, None, "ok"


def _count_contract_lines(ann):
    """只数条数，不做校验：这里报告的是「源码里写了什么」，不是「验过什么」。"""
    nr = ne = 0
    for t in ann:
        s = t.lstrip("#").strip()
        if re.match(r"@requires\s+.+$", s):
            nr += 1
        elif re.match(r"@ensures\s+.+$", s):
            ne += 1
    return nr, ne


def fns_of(src, path="<src>"):
    """模块里全部函数 → ([{name,line,requires,ensures,reachable,unreach}], 未被门禁覆盖的数)。

    line 取 `def` 所在行（1 基），与 deedjs 的 rows 同名同义，信任表好按函数对齐。
    reachable 与「实际能抽样」是同一个判断（_where），不是另算一套：
    信任表拿 reachable 分开「写了且验过」与「写了也验不到」，unreach 给原因。
    """
    tree, lines, starts = _parse(src, path)
    out, unchecked, na = [], 0, 0
    for node, name, cls_stack, nested in _walk_defs(tree.body):
        d = _decl_of(node, lines, starts)        # 复用同一套「紧贴 def 的注释块」抽取
        nr, ne = _count_contract_lines(d["ann"])
        reachable, why, kind = _where(node, cls_stack, nested)
        out.append(dict(name=name, line=node.lineno, requires=nr, ensures=ne,
                        reachable=reachable, unreach=why,
                        # na = 本来就不该验（dunder/property）：既不是缺口，也不该混进覆盖率
                        na=(not reachable and kind == "na")))
        # 不采样的都不算被门禁覆盖：它们的契约条数在这张表里只是"写了"，不是"验过"。
        if not reachable:
            unchecked += 1
            if kind == "na":
                na += 1
    out.sort(key=lambda f: f["line"])
    return out, unchecked, na


def _skip_method(node):
    """这几类 def 不进「够不着」清单：property / dunder。

    它们在 unchecked 那套口径里已经是「不采样」，再列一遍只是噪音；
    而「够不着」清单要留给读者真正会去改的那一类：类构造不出来、或 __init__ 有副作用。
    （async 在 2026-12-26 深夜放出——它现在够得着了，所以不在跳过之列。）
    """
    return (_deco_kind(node) == "property"
            or (node.name.startswith("__") and node.name.endswith("__")))


def gate_decls(src, path="<src>"):
    """门禁**真正能抽样**的 def → (ds, unreach)。

    ds       顶层同步函数 + 可无参构造类里的同步方法（名字写成 Cls.m，参数已去掉 self）
             + @staticmethod / @classmethod（取类属性即可，不需要实例）
    unreach  构造不出实例的类方法：[{name, line, requires, ensures, why}]

    够不着的类方法不许静默跳过：静默跳过的契约，读表的人会当成验过。
    这里把它们逐条交出去，由 cmd_fuzz 打 UNREACH 并判红。
    判红的只有这一类：async / property / 嵌套 / dunder 沿用「unchecked 不采样」的老口径，
    原因仍然逐条写在 fns[].unreach 里——不采样，但绝不隐姓埋名。

    access 决定驱动怎么取入口：module / static / class / instance。
    """
    tree, lines, starts = _parse(src, path)
    ds, unreach = [], []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            d = _decl_of(node, lines, starts)
            d.update(access="module", cls=None, attr=d["name"],
                     is_async=isinstance(node, ast.AsyncFunctionDef))
            ds.append(d)
        elif isinstance(node, ast.ClassDef):
            ctor = _ctor_spec(node)[1]
            for b in node.body:
                if not isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                ok, why, _kind = _where(b, (node,), False)
                d = _decl_of(b, lines, starts)
                gate = node.name + "." + b.name
                if not ok:
                    if _skip_method(b):
                        continue
                    nr, ne = _count_contract_lines(d["ann"])
                    unreach.append(dict(name=gate, line=b.lineno, requires=nr,
                                        ensures=ne, why=why))
                    continue
                d.update(name=gate, access=_deco_kind(b), cls=node.name, attr=b.name,
                         is_async=isinstance(b, ast.AsyncFunctionDef), ctor=ctor)
                ds.append(d)
    ds.sort(key=lambda x: x["lineno"])
    return ds, unreach


def _decl_of(node, lines, starts):
    a = node.args
    pos = [x.arg for x in getattr(a, "posonlyargs", [])] + [x.arg for x in a.args]
    if pos and pos[0] in ("self", "cls"):
        pos = pos[1:]
    kw = [x.arg for x in a.kwonlyargs]

    first = min([node.lineno] + [d.lineno for d in node.decorator_list])
    ann, i = [], first - 2                    # 0-based：def 上一行
    while i >= 0:
        t = lines[i].strip()
        if t.startswith("#"):
            ann.append(t)
            i -= 1
            continue
        if not t and not ann:
            i -= 1                            # def 与注释之间允许空行
            continue
        break
    ann.reverse()

    return dict(name=node.name, params=pos + kw, params_pos=pos, params_kw=kw,
                lineno=first, line_end=node.end_lineno,
                start=starts[first - 1],
                end=starts[node.end_lineno - 1] + len(lines[node.end_lineno - 1]),
                ann=ann)


def contracts_of(d):
    """从注释里读四类指令。写错就抛 DeedError（exit 2），不许静默忽略。"""
    req, ens, types = [], [], {}
    for t in d["ann"]:
        s = t.lstrip("#").strip()
        m = re.match(r"@requires\s+(.+)$", s)
        if m:
            req.append(m.group(1).strip())
            continue
        m = re.match(r"@ensures\s+(.+)$", s)
        if m:
            ens.append(m.group(1).strip())
            continue
        m = re.match(r"@param\s+([A-Za-z_]\w*)\s+range\s+(-?[\d.]+)\s+(-?[\d.]+)\s*$", s)
        if m:
            # 区间抽样：业务区间很窄时（体型只有 0.88 / 1.12），默认的 ±250 空间几乎抽不进去，
            # 于是 300 次抽样一次都不落在 requires 内，跑出来是「RUN 0 SAMPLES」——
            # 那行和「验过了没问题」长得一样，是最典型的假绿。
            nm, lo, hi = m.group(1), float(m.group(2)), float(m.group(3))
            if nm not in d["params"]:
                raise DeedError(f"{d['name']} 的 @param {nm} 不是它的参数"
                                f"（参数是 {', '.join(d['params']) or '空'}）")
            if lo > hi:
                raise DeedError(f"{d['name']} 的 @param {nm} range 上下界反了：{lo} > {hi}")
            types[nm] = ("range", lo, hi)
            continue
        m = re.match(r"@param\s+([A-Za-z_]\w*)\s+(\S+)\s+(.+)$", s)
        if m:
            # 类型后面还跟着描述。两种可能，必须分开：
            #   `# @param x number 输入值`      → 类型写对了，后面是描述，照认
            #   `# @param host The host object` → epydoc 风格文档注释，第二个词不是类型
            # 后者若当笔误处理，真实仓库里每一句 epydoc 文档都会让函数「不判」或让整仓 exit 2，
            # 而 @param 本来只是抽样提示 —— 按文档注释忽略，但要说一声，不许静默。
            nm, ty = m.group(1), m.group(2)
            if ty in TYPES and nm in d["params"]:
                types[nm] = ty
            else:
                print(f"NOTE {d['name']} 的 @param {nm} 后面不是已知类型（{ty} …），"
                      f"按文档注释忽略（不影响判定）", file=sys.stderr)
            continue
        m = re.match(r"@param\s+([A-Za-z_]\w*)\s+(\S+)\s*$", s)
        if m:
            nm, ty = m.group(1), m.group(2)
            if ty not in TYPES:
                # 为什么这里不再是 exit 2：`@param` 是**抽样提示**，不是承诺；
                # 承诺是 @requires/@ensures。真实仓库里 epydoc 风格的
                # `# @param host The host` 恰好两个词，会被这里当成「类型不认识」，
                # 于是一句文档注释就能让整仓 scan exit 2 —— 那是把假阳性面做成了墙。
                # 但也不能按 number 硬抽（deedjs 的老毛病：抽的不是那个东西，却是绿的）。
                # 折中：记成 unknown，fuzz/mutate 遇到它就不判（UNDECIDED + exit 1），scan 只提醒。
                if nm in d["params"]:
                    types[nm] = ("unknown", ty)
                    print(f"WARN {d['name']} 的 @param {nm} 类型不认识：{ty}"
                          f"（只认 {'/'.join(TYPES)}）—— 按「抽不到样」处理，该函数不会被验",
                          file=sys.stderr)
                continue
            if nm not in d["params"]:
                raise DeedError(f"{d['name']} 的 @param {nm} 不是它的参数"
                                f"（参数是 {', '.join(d['params']) or '空'}）")
            types[nm] = ty
    return req, ens, types


# ---------------------------------------------------------------- 判定式白名单
#
# 为什么在「写契约」这一步就拦住，而不是等 eval 的时候：判定的边界必须是**设计**，
# 不是运行时偶然。一条 `result.__class__.__mro__` 在没有属性访问之前永远是普通表达式，
# 你没法事后知道它本来可以干什么。

_FORBIDDEN = (ast.Attribute, ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp,
              ast.GeneratorExp, ast.Await, ast.Yield, ast.YieldFrom, ast.NamedExpr,
              ast.Starred, ast.JoinedStr)


def check_expr(expr, where):
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise DeedError(f"{where} 判定写不成：{expr[:60]}（{e.msg}）")
    for n in ast.walk(tree):
        if isinstance(n, _FORBIDDEN):
            raise DeedError(f"{where} 判定里出现了不允许的语法：{type(n).__name__}"
                            f"（只许四则、比较、and/or/not、下标、白名单函数）")
        if isinstance(n, ast.Call):
            fn = n.func
            if not (isinstance(fn, ast.Name) and fn.id in SAFE_NAMES):
                raise DeedError(f"{where} 只允许调用 {'/'.join(SAFE_NAMES)}；"
                                f"现在是 {ast.unparse(fn)[:40]}")
        if isinstance(n, ast.Name) and n.id.startswith("__"):
            raise DeedError(f"{where} 不许用双下划线名字：{n.id}")
    return expr


# ---------------------------------------------------------------- 抽样
#
# 六种类型与 deedjs 同名同义，这样同一份契约在两种语言上表达的是同一件事。
# 生成的是**源码表达式**而不是当场算出来的值：驱动要落盘可读，
# 出 witness 时人得能照着那一行自己构造输入。

def sample_expr(name, types, idx):
    sh = 3 + idx * 7
    t = types.get(name, NUM)
    if isinstance(t, tuple) and t[0] == "range":
        lo, hi = t[1], t[2]
        # 用 %1000（而不是 1001）：上端取 0.999，避免浮点把 lo+(hi-lo) 算成略大于 hi，
        # 那样每个函数的最后一个样本都会被 requires 丢掉，等于白抽。
        return f"({lo} + ((_s >> {sh}) % 1000) / 1000 * ({hi} - {lo}))"
    if t == V3:
        return f"[((_s >> {sh}) % 256), ((_s >> {sh + 5}) % 256), ((_s >> {sh + 11}) % 256)]"
    if t == UNIT:
        return f"((_s >> {sh}) % 1001) / 1000"
    if t == INT:
        return f"((_s >> {sh}) % 17) - 8"
    if t == V2:
        return (f"[(((_s >> {sh}) % 2001) - 1000) / 10, "
                f"(((_s >> {sh + 5}) % 2001) - 1000) / 10]")
    if t == PTS:
        return (f"[[(((_s >> ({sh} + i)) % 2001) - 1000) / 10, "
                f"(((_s >> ({sh} + i + 9)) % 2001) - 1000) / 10] "
                f"for i in range(3 + ((_s >> {sh}) % 6))]")
    if t == HEX:
        return ("['#e8dcc6', '#a8381f', '#2f5f86', '#47673a', '#fff7e8', "
                f"'#2b1a0e', '#000000', '#ffffff'][(_s >> {sh}) % 8]")
    return f"((_s >> {sh}) % 2001 - 1000) / 4"


# 驱动的前置：确定性 PRNG + 受限求值 + 结果比对。
#
# PRNG 刻意与 deedjs 的 _rnd **逐位一致**（同一个 32 位 xorshift 与同一个种子）：
# 于是同一份契约在两种语言上抽到的是同一组参数，witness 可以互相对照。
# "在 JS 上红了、在 Python 上没红" 就只能有两种原因——实现不同，或者抽样不同，
# 而后者已经被这一行代码排除掉了。
_PRELUDE = r'''
import builtins as _b

_S = 0x9E3779B9


def _rnd():
    global _S
    x = (_S + 0x6D2B79F5) & 0xFFFFFFFF
    x = ((x ^ (x >> 15)) * (x | 1)) & 0xFFFFFFFF
    t = ((x ^ (x >> 7)) * (x | 61)) & 0xFFFFFFFF
    x = (x ^ ((x + t) & 0xFFFFFFFF)) & 0xFFFFFFFF
    _S = (x ^ (x >> 14)) & 0xFFFFFFFF
    return _S


_SAFE = {n: getattr(_b, n) for n in %(safe)s}


def _aio_run(f, *a):
    """调 async 函数并拿回真实返回值。

    只此一行把 async 从「够不着」里放出来：协程对象上没有结果，run 之后才有。
    用独立的 event loop 是因为驱动是顺序执行的普通脚本，不该被一个被测函数改成异步。
    """
    import asyncio
    return asyncio.run(f(*a))


def _ev(expr, env):
    g = dict(_SAFE)
    g.update(env)
    return eval(expr, {"__builtins__": {}}, g)


_PANIC = object()


def _rp(v):
    # witness 是给人看的：1.0849600000000001 会让人以为是算法不稳，其实是二进制浮点的尾巴。
    # 只掐显示，不掐求值——判定式仍然拿原始值算。
    if isinstance(v, float):
        return round(v, 4)
    return v


def _same(x, y):
    # 浮点噪声不算行为不同：-35.900000000000006 与 -35.9 是同一个答案。
    if isinstance(x, bool) or isinstance(y, bool):
        return x is y
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        try:
            if x == y:
                return True
        except Exception:
            pass
        d = abs(x - y)
        m = max(abs(x), abs(y))
        return d <= 1e-9 or d <= 1e-9 * m
    if isinstance(x, (list, tuple)) and isinstance(y, (list, tuple)):
        return len(x) == len(y) and all(_same(a, b) for a, b in zip(x, y))
    if isinstance(x, dict) and isinstance(y, dict):
        return set(x) == set(y) and all(_same(x[k], y[k]) for k in x)
    try:
        return bool(x == y)
    except Exception:
        return False
''' % dict(safe=repr(SAFE_NAMES))


def _head(path, src, mut_src=None):
    L = ["# 由 deedpy 生成，勿手改：每次运行都会覆盖。",
         "import sys",
         "try:",
         "    sys.stdout.reconfigure(encoding='utf-8', errors='replace')",
         "except Exception:",
         "    pass",
         "_PATH = " + json.dumps(os.path.abspath(path)),
         "_SRC = " + json.dumps(src),
         "_NS = {'__name__': 'deedpy_target', '__file__': _PATH}"]
    # import 不成立（缺依赖、相对导入没包上下文）是「这次运行没成立」，不是代码缺陷：
    # 让它以 IMPORT-FAIL 明确退出 2，而不是甩一段 traceback 让人猜。
    L += ["try:",
          "    exec(compile(_SRC, _PATH, 'exec'), _NS)",
          "except BaseException as _x:",
          "    print('IMPORT-FAIL: ' + repr(_x))",
          "    raise SystemExit(2)"]
    if mut_src is not None:
        L += ["_MUT = " + json.dumps(mut_src),
              "_NS2 = {'__name__': 'deedpy_mutant', '__file__': _PATH}",
              "try:",
              "    exec(compile(_MUT, _PATH, 'exec'), _NS2)",
              "except BaseException as _x:",
              "    print('IMPORT-FAIL: ' + repr(_x))",
              "    raise SystemExit(2)"]
    return L


def _call_args(d):
    # 关键字参数用 kw=kw 传，位置参数按顺序传：契约要能覆盖 "def f(a, *, b)" 这种签名
    return ", ".join(list(d["params_pos"]) +
                     [f"{k}={k}" for k in d["params_kw"]])


def _arg_repr(d):
    return "[" + ", ".join(f"_rp({p})" for p in d["params"]) + "]"


def _ind(lines, n=1, call=None):
    """整段缩进 n 层。空行不缩，免得驱动里留下一串尾随空格。

    call 给了就替换掉循环里那一行 `_r = F(...)`：async 与同步只差这一个调用点，
    没必要为 async 复制一整段循环体（复制出来的两份迟早走散）。
    """
    out = []
    for l in lines:
        if l.strip() == "_r = F_CALL":
            l = l.replace("F_CALL", call or "F_CALL")
        out.append(("    " * n) + l if l.strip() else l)
    return out


def _unknown_types(d, types):
    """参数里被标成「类型不认识」的那些 → [(参数名, 写错的类型)]。

    contracts_of 把它们记成 ("unknown", ty) 而不是抛错：`@param` 是抽样提示不是承诺，
    真实仓库里 `# @param host The host` 这种 epydoc 注释不该让整仓 exit 2。
    但提示读不懂时**绝不能按 number 硬抽** —— 那正是「看着在跑、抽的不是那个东西」。
    所以这里把它们交出来，由 fuzz/mutate 显式判「不判」，scan 只提醒。
    """
    return [(p, types[p][1]) for p in d["params"]
            if isinstance(types.get(p), tuple) and types[p][0] == "unknown"]


def build_harness(src, path, ds, samples):
    L = _head(path, src)
    L.append(_PRELUDE.strip("\n"))
    L += ["_ran = 0", "_viol = 0", "_unreach = 0"]
    for d in ds:
        req, ens, types = contracts_of(d)
        if not ens:
            continue
        unk = _unknown_types(d, types)
        if unk:
            # 不抽、不判、也不装作通过：COUNT 0 + 一句点名，退出码由 cmd_fuzz 的 0 样本规则判红。
            p, ty = unk[0]
            L.append(f"_rf = 0")
            L.append("print('UNDECIDED ' + " + json.dumps(d["name"]) +
                     f" + ' —— @param {p} 类型不认识（{ty}）：这个函数没有抽样，不算通过')")
            L.append("print('COUNT ' + " + json.dumps(d["name"]) + " + ' 0')")
            continue
        # 每行自带绝对缩进，拼起来就是一段合法的 Python：少一层前缀变换，少一处缩进错误
        L.append("\n".join(_fn_block(d, req, ens, types, samples)))
        # 每个函数单独报自己的有效抽样次数：一个函数 0 次、另一个 300 次，
        # 汇总成「RUN 300 SAMPLES」会把前者藏起来，而它恰恰是最该被看见的那个。
        L.append(f"print('COUNT ' + {json.dumps(d['name'])} + ' ' + str(_rf))")
    L.append("print('RUN ' + str(_ran) + ' SAMPLES, VIOLATIONS ' + str(_viol))")
    return "\n".join(L) + "\n"


def _fn_block(d, req, ens, types, samples):
    """一个 def 的整段驱动：取入口 → 抽样 → 判 requires/ensures。

    入口怎么取由 d['access'] 决定，但三种取法拿到的都是「一个可以直接调用的东西」，
    后面的抽样循环因此只有一份——同一份契约不会因为挂在方法上就换了判法。
    这也是「方法也能被验」的成本之所以低的原因：变的只是入口，不是判定。
    """
    name = d["name"]
    rec = "; ".join(f"{p} = {sample_expr(p, types, i)}" for i, p in enumerate(d["params"]))
    reqs = " and ".join(f"({r})" for r in req) if req else "True"
    loop = [
        f"for _k in range({samples}):",
        ("    _s = _rnd(); " + rec) if rec else "    _s = _rnd()",
        "    try:",
        f"        if not ({reqs}):",
        "            continue",
        "    except Exception as _x:",
        f"        print('BROKEN {name} requires: ' + {json.dumps(reqs)} + ' -> ' + repr(_x))",
        "        _viol += 1",
        "        break",
        "    try:",
        f"        _r = F_CALL",
        "    except Exception:",
        "        continue      # 参数组合让函数自己抛：契约只谈 return 值，不算违约",
        "    _ran += 1",
        "    _rf += 1",
        "    _e = {" + ", ".join(json.dumps(p) + ": " + p for p in d["params"]) +
        (", " if d["params"] else "") + "'result': _r}",
    ]
    for e in ens:
        loop += [
            "    try:",
            f"        _ok = _ev({json.dumps(e)}, _e)",
            "    except Exception as _x:",
            f"        print('BROKEN {name} ensures: ' + {json.dumps(e)} + ' -> ' + repr(_x))",
            "        _viol += 1",
            "        break",
            "    if not _ok:",
            f"        print('VIOLATION {name}(' + repr({_arg_repr(d)}) + ') ensures: '"
            f" + {json.dumps(e)})",
            "        _viol += 1",
            "        break",
        ]

    acc = d.get("access") or "module"
    cname, aname = d.get("cls"), d.get("attr")
    # async 的函数体同样只有一份循环，区别只在「怎么调」：asyncio.run 之后返回值就落到 _r 上。
    # 所以 async 不需要第二套驱动，只需要换一个调用点——这也是它值得被放出来的原因。
    if acc == "module":
        call = (f"_aio_run(F, {_call_args(d)})" if d.get("is_async")
                else f"F({_call_args(d)})")
        head = [f"_rf = 0",
                f"F = _NS.get({json.dumps(name)})",
                "if not callable(F):",
                f"    print('MISSING {name} —— 契约挂在 {name} 上，但模块里这个名字不是函数')",
                "    _viol += 1",
                "else:"]
        return head + _ind(loop, 1, call)
    if acc in ("static", "class"):
        kind = "静态方法" if acc == "static" else "类方法"
        call = (f"_aio_run(F, {_call_args(d)})" if d.get("is_async")
                else f"F({_call_args(d)})")
        return ["_rf = 0",
                f"_C = _NS.get({json.dumps(cname)})",
                "if not callable(_C):",
                f"    print('MISSING {name} —— 模块里没有可调用的类 {cname}')",
                "    _viol += 1",
                "else:",
                f"    F = getattr(_C, {json.dumps(aname)}, None)   # {kind}：类属性就能调，不需要实例",
                "    if not callable(F):",
                f"        print('MISSING {name} —— {cname} 上取不到可调用的 {aname}')",
                "        _viol += 1",
                "    else:"] + _ind(loop, 2, call)
    # 实例方法：构造一次，再 getattr 取方法。
    # 构造参数与函数参数走同一套 sample_expr —— 于是「带参构造的 value class」也能进抽样
    # （Python 标准库里这一类是最大的桶）。构造参数里的 (_s >> n) 需要 _s 先存在，
    # 所以构造前单独摇一次种子：构造发生在抽样循环之外，靠循环里的第一次 _rnd() 就晚了。
    ctor = d.get("ctor") or []
    ctor_args = ", ".join(sample_expr(n, dict(ctor), i) for i, (n, _t) in enumerate(ctor))
    call = (f"_aio_run(F, {_call_args(d)})" if d.get("is_async")
            else f"F({_call_args(d)})")
    seed = ["        _s = _rnd()"] if ctor else []
    return ["_rf = 0",
            f"_C = _NS.get({json.dumps(cname)})",
            "if not callable(_C):",
            f"    print('MISSING {name} —— 模块里没有可调用的类 {cname}')",
            "    _viol += 1",
            "else:",
            "    _got = False",
            "    try:"] + seed + [
            f"        _o = _C({ctor_args})   # 构造：方法能被抽样的前提",
            "        _got = True",
            "    except BaseException as _x:",
            (f"        print('UNREACH {name} —— 类 {cname}(' + repr([{ctor_args}]) + ') 构造失败: ' + repr(_x))"
             if ctor else
             f"        print('UNREACH {name} —— 类 {cname}() 无参构造失败: ' + repr(_x))"),
            "        _unreach += 1",
            "    if _got:",
            f"        F = getattr(_o, {json.dumps(aname)}, None)",
            "        if not callable(F):",
            f"            print('MISSING {name} —— 实例上取不到可调用的 {aname}')",
            "            _viol += 1",
            "        else:"] + _ind(loop, 3, call)


def build_diff_harness(src, mut_src, path, d, samples):
    req, ens, types = contracts_of(d)
    name = d["name"]
    rec = "; ".join(f"{p} = {sample_expr(p, types, i)}" for i, p in enumerate(d["params"]))
    reqs = " and ".join(f"({r})" for r in req) if req else "True"
    L = _head(path, src, mut_src)
    L.append(_PRELUDE.strip("\n"))
    L += [f"F = _NS.get({json.dumps(name)})",
          f"FM = _NS2.get({json.dumps(name + '__mut')})",
          "if not callable(F) or not callable(FM):",
          "    print('INVALID')",
          "    raise SystemExit(0)",
          "_diff = 0", "_hit = 0"]
    L += [f"for _k in range({samples}):"]
    L.append(f"    _s = _rnd(); {rec}" if rec else "    _s = _rnd()")
    L += ["    try:",
          f"        if not ({reqs}):",
          "            continue",
          "    except Exception:",
          "        continue",
          "    _e = {" + ", ".join(json.dumps(p) + ": " + p for p in d["params"]) + "}",
          "    try:",
          f"        _oa = F({_call_args(d)})",
          "    except Exception:",
          "        _oa = _PANIC",
          "    try:",
          f"        _ob = FM({_call_args(d)})",
          "    except Exception:",
          "        _ob = _PANIC",
          "    if not _same(_oa, _ob):",
          "        _diff = 1",
          "    if _ob is _PANIC and _oa is not _PANIC:",
          "        _hit = -1          # 变异体崩了 = 被咬住（但不计作契约证据）",
          "        break",
          "    if _ob is _PANIC:",
          "        continue",
          "    _e2 = dict(_e)",
          "    _e2['result'] = _ob",
          "    _m = 0"]
    for i, e in enumerate(ens):
        # 逐条各查一次、合成位掩码：一次运行就知道「哪几条被踩到」，
        # 而不是遇到第一条就停（后面的条款永远拿不到证据）。
        L += ["    try:",
              f"        if not _ev({json.dumps(e)}, _e2):",
              f"            _m |= (1 << {i})",
              "    except Exception:",
              "        pass"]
    L += ["    if _m:",
          "        _hit = _m",
          "        break",
          "if _hit:",
          "    print('KILLED:%d' % _hit)",
          "elif _diff:",
          "    print('SURVIVED')",
          "else:",
          "    print('EQUIVALENT')"]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- 变异
#
# 与 deedjs 同一套思路：在函数体里换一个算子/取一个负号，看契约能不能察觉。
# 察觉不到 = 这条契约对这段代码是空的（写成 true 也一样）。

OPS = [
    (" <= ", " < "), (" >= ", " > "), (" < ", " <= "), (" > ", " >= "),
    (" == ", " != "), (" != ", " == "),
    (" and ", " or "), (" or ", " and "),
    (" + ", " - "), (" - ", " + "), (" * ", " / "), (" / ", " * "),
    (" // ", " / "), (" % ", " * "),
    ("min(", "max("), ("max(", "min("), ("round(", "int("), ("int(", "round("),
    # 方向翻转：不翻方向就造不出「min 大于 max」，有序性条款（x0 <= x1）永远拿不到证据
    (" <= ", " >= "), (" >= ", " <= "), (" < ", " > "), (" > ", " < "),
]


def _block(d):
    """函数（含装饰器）在文件里的行区间，0-based 闭区间。"""
    return d["lineno"] - 1, d["line_end"] - 1


def _rename_def(src, name, new):
    pat = re.compile(r"((?:^|\n)[ \t]*(?:async[ \t]+)?def[ \t]+)" + re.escape(name) + r"(\s*\()")
    return pat.sub(lambda m: m.group(1) + new + m.group(2), src, count=1)


def _mutants_of(lines, masked, d, by_name, cap):
    i0, i1 = _block(d)
    ops_m, neg_m, seen = [], [], set()
    for j in range(i0, i1 + 1):
        t = masked[j].strip()
        if not t or t.startswith("#"):
            continue
        raw = lines[j]
        for f, to in OPS:
            start = 0
            while True:
                pos = masked[j].find(f, start)
                if pos < 0:
                    break
                cand = raw[:pos] + to + raw[pos + len(f):]
                if cand not in seen:
                    seen.add(cand)
                    ops_m.append((j, cand))
                start = pos + 1
        # 常量取负：`1` → `-1`。下界类契约（result >= 1）只有这一手能踩到。
        # 两类跳过，因为它们产出的是噪声而不是证据：
        #   下标 `a[0]` → `a[-0]` 恒等；`a[1]` → `a[-1]` 是「取最后一个」，
        #     和这条契约想验的数值关系无关，存活下来只会把契约冤枉成偏松；
        #   字面 0 → `-0` 在 Python 里恒等。
        for sm in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?", masked[j]):
            a0, b0 = sm.span()
            if float(sm.group(0)) == 0.0:
                continue
            if a0 > 0 and raw[a0 - 1] in "[(" and b0 < len(raw) and raw[b0] in "])":
                continue
            cand = (raw[:a0 - 1] + raw[a0:]) if (a0 > 0 and raw[a0 - 1] == "-") \
                else (raw[:a0] + "-" + raw[a0:])
            if cand not in seen:
                seen.add(cand)
                neg_m.append((j, cand))

    out = [dict(j=j, line=c, path=[d["name"]]) for j, c in
           ops_m[: max(1, cap - min(len(neg_m), 8))]]
    out += [dict(j=j, line=c, path=[d["name"]]) for j, c in neg_m[:8]]

    # ---- 跨函数变异：改动直接下游，看上游契约守不守得住 ----
    # `result[0] == '#'`、`len(result) == 7` 这类条款管的是下游函数，
    # 只改自己永远踩不到它，于是被误判成「零贡献」。
    body = "\n".join(masked[i0:i1 + 1])
    callees = [c for c in dict.fromkeys(re.findall(r"([A-Za-z_]\w*)\s*\(", body))
               if c in by_name and c != d["name"]]
    taken = 0
    for cn in callees:
        if taken >= 6:
            break
        cd = by_name[cn]
        ci0, ci1 = _block(cd)
        done = False
        for j in range(ci0, ci1 + 1):
            t = masked[j].strip()
            if not t or t.startswith("#"):
                continue
            for f, to in OPS:
                pos = masked[j].find(f)
                if pos < 0:
                    continue
                out.append(dict(j=j, line=lines[j][:pos] + to + lines[j][pos + len(f):],
                                path=[d["name"], cn], callee=cn))
                done = True
                break
            if done:
                break
        if done:
            taken += 1
    return out


def _mutant_source(lines, mu, by_name):
    """按变异点重建整份源码：改一行，再把调用链上的名字都改成 __mut。

    整份源码一起 exec（而不是只 exec 那个函数）是为了让模块级的常量、
    import、辅助函数都还在——只抽一个函数出来的话，变异体往往死在 NameError 上，
    于是每条都被判成「被咬住」，契约看起来强得离谱。
    """
    new = list(lines)
    new[mu["j"]] = mu["line"]
    path = mu["path"]
    for fn in path:
        fi0, fi1 = _block(by_name[fn])
        others = [o for o in path if o != fn]
        for o in others:
            pat = re.compile(r"(?<![\w.])" + re.escape(o) + r"\(")
            for j in range(fi0, fi1 + 1):
                new[j] = pat.sub(o + "__mut(", new[j])
    src = "\n".join(new)
    for fn in path:
        src = _rename_def(src, fn, fn + "__mut")
    return src


def _run(path):
    r = subprocess.run([sys.executable, path], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


# ---------------------------------------------------------------- 目录模式
#
# 一个模块是「能 exec 的最小单位」，但门禁挂在仓库上，不是挂在单个文件上。
# 所以 --file 也可以给目录：逐个模块跑同一个子命令，再汇总。
#
# 刻意用「自我调用」而不是在同一个进程里循环：一个模块的 exec 副作用（改全局、
# 注册钩子、打印）会污染下一个模块；分成独立进程，一个模块炸了也只炸它自己。
# 代价是每个模块多一次 Python 启动（约 0.1s），换的是结果归属不会串。

SKIP_DIRS = {"__pycache__", ".git", ".svn", ".hg", ".venv", "venv", "env", "build",
             "dist", "node_modules", ".tox", ".mypy_cache", ".pytest_cache", "site-packages"}


def tree_files(root, includes=None):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in SKIP_DIRS and not d.startswith("."))
        for fn in sorted(filenames):
            # 点开头的一律跳过：deedpy 自己落下的 .deedpy_harness.py / .deedpy_mut.py
            # 就在被测模块旁边，不排掉的话第二次扫目录会把它们当成被测代码数进去
            if fn.startswith(".") or not fn.endswith(".py"):
                continue
            p = os.path.join(dirpath, fn)
            rel = os.path.relpath(p, root).replace("\\", "/")
            if includes and not any(i in rel for i in includes):
                continue
            out.append((p, rel))
    return out


def _survey(path):
    """一个模块的全面账：门禁口径（够得着的 def）+ 信任表口径（全部 def）。

    两套数各管一件事，混起来就出事：
      ne      够得着的 def 的 @ensures 条数 —— 为 0 就不值得起一次进程（门禁口径）
      fns     全部 def 的清单（含方法/嵌套/async）—— 信任表要的那张函数表
      no_contract 一条 @requires/@ensures 都没有的函数数 —— 覆盖率的分母修正项
      unreachable 写了契约却抽不到的 def 数 —— 门禁的欠账，不能混进「验过」
    `requires`/`ensures` 取 fns 的合计，保证 sum(fns) == 模块级数字，读表的人
    不用猜这两个数是怎么来的；门禁到底验了几个函数，看 unchecked。
    """
    src = _read(path)
    ds, unreach = gate_decls(src, path)          # 顺带把契约严格校一遍（写错 exit 2）
    ne = 0
    for d in ds:
        ne += len(contracts_of(d)[1])
    fns, unchecked, na = fns_of(src, path)
    return dict(
        functions=len(fns),
        requires=sum(f["requires"] for f in fns),
        ensures=sum(f["ensures"] for f in fns),
        no_contract=sum(1 for f in fns if not f["requires"] and not f["ensures"]),
        unchecked=unchecked,
        not_applicable=na,
        unreachable=sum(1 for u in unreach if u["ensures"]),
        fns=fns,
        _gate_ensures=ne,
        _unreach=unreach,
    )


def cmd_tree(a):
    files = tree_files(a.file, getattr(a, "include", None) or None)
    # scan 可给 --json：机器读的时候 stdout 里不能混人话，否则解析方第一步就得先剥抬头
    jm = bool(getattr(a, "json", False)) and a.cmd == "scan"

    def _json(extra, scanned):
        # 结构对齐 deedreport：modules 列**全部**被扫到的模块（0 契约的也在）。
        # 只列有契约的那些，正是「495 个文件 0 契约」这种局面被算成覆盖率 100% 的原因。
        mods = [dict(file=s["rel"].replace("\\", "/"), functions=s["functions"],
                     requires=s["requires"], ensures=s["ensures"],
                     no_contract=s["no_contract"], unchecked=s["unchecked"],
                     not_applicable=s["not_applicable"],
                     unreachable=s["unreachable"], fns=s["fns"])
                for s in scanned]
        body = {"mode": "tree", "root": os.path.abspath(a.file), "modules": mods,
                # totals.modules = 被扫到的模块总数（== len(modules)）。曾经它数的是
                # 「有契约的模块数」，于是 modules 列表满了、totals 还写 1，读表的人
                # 一眼就看出自相矛盾——总数就是总数，「有几个验过」由 no_contract 反推。
                "totals": {"modules": len(mods),
                           "functions": sum(m["functions"] for m in mods),
                           "requires": sum(m["requires"] for m in mods),
                           "ensures": sum(m["ensures"] for m in mods),
                           "no_contract": sum(m["no_contract"] for m in mods),
                           "unchecked": sum(m["unchecked"] for m in mods),
                           "not_applicable": sum(m["not_applicable"] for m in mods),
                           "unreachable": sum(m["unreachable"] for m in mods)}}
        body.update(extra)
        print(json.dumps(body, ensure_ascii=False, indent=2))

    if not files:
        if jm:
            _json({"error": "no_py_file"}, [])
        else:
            print(f"deedpy: {a.file} 下没有 .py 文件")
        return 1

    broken, scanned = [], []
    for p, rel in files:
        try:
            s = _survey(p)
        except DeedError as e:
            broken.append((rel, str(e)))
            continue
        s["rel"], s["path"] = rel, p
        scanned.append(s)

    # 门禁只看「够得着的 def 有没有 @ensures」：这是唯一能起进程去抽样的条件
    work = [s for s in scanned if s["_gate_ensures"]]
    # 有契约却一条也抽不到的模块（类构造不出来）：它们不会进 work，
    # 但也不能就这么消失——消失的契约在信任表里会变成「没写」。
    owed = [(s["rel"], u) for s in scanned for u in s["_unreach"] if u["ensures"]]

    if broken:
        # 有模块连解析都不成立，整仓结论就是不可信的：不判，不假装绿。
        # 但 json 里仍要把「哪些解析不了」结构化地给出来，否则信任表只能看到空。
        if jm:
            _json({"broken": [r.replace("\\", "/") for r, _w in broken],
                   "broken_error": {r.replace("\\", "/"): w for r, w in broken}}, scanned)
        else:
            print(f"DEEDPY {a.cmd.upper()} —— 目录模式   {a.file}")
            print("-" * 88)
            print(f"扫到 {len(files)} 个 .py · 其中 {len(work)} 个有 @ensures"
                  f" · {len(broken)} 个读不了或契约写错")
            for rel, why in broken:
                print(f"  BAD  {rel:<46} {why}")
        return 2
    if not work:
        if jm:
            _json({"error": "no_ensures"}, scanned)
        else:
            print(f"DEEDPY {a.cmd.upper()} —— 目录模式   {a.file}")
            print("-" * 88)
            print(f"扫到 {len(files)} 个 .py")
            for rel, u in owed:
                print(f"  UNREACH {rel} {u['name']} —— {u['why']}")
            print("  整个目录没有一条能被抽样的 @ensures —— 这次运行什么也没验")
        return 1

    if a.cmd == "scan":
        # scan 不执行被测代码，在本进程汇总即可：起子进程只是白等
        if jm:
            _json({}, scanned)
            return 0
        print(f"DEEDPY SCAN —— 目录模式   {a.file}")
        print("-" * 88)
        print(f"扫到 {len(files)} 个 .py · 其中 {len(work)} 个有 @ensures")
        print("-" * 88)
        for s in work:
            print(f"  {s['rel']:<46} 函数 {s['functions']:>3} · "
                  f"契约 {s['requires']}需/{s['ensures']}诺")
        print("-" * 88)
        print(f"DEEDPY SCAN: {len(work)} 个模块有契约，"
              f"共 {sum(s['requires'] for s in work)} 需 / "
              f"{sum(s['ensures'] for s in work)} 诺")
        return 0

    print(f"DEEDPY {a.cmd.upper()} —— 目录模式   {a.file}")
    print("-" * 88)
    print(f"扫到 {len(files)} 个 .py · 其中 {len(work)} 个有 @ensures")
    print("-" * 88)

    red, err = [], []
    for s in work:
        p, rel = s["path"], s["rel"]
        args = [sys.executable, os.path.abspath(__file__), a.cmd, "--file", p,
                "--samples", str(a.samples)]
        if a.cmd == "mutate":
            args += ["--max-mutants", str(a.max_mutants)]
            if getattr(a, "names", None):
                args += ["--names", a.names]
        r = subprocess.run(args, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        out = (r.stdout or "") + (r.stderr or "")
        lines = [l.strip() for l in out.splitlines() if l.strip()]
        if r.returncode == 0:
            mark = "OK  "
        elif r.returncode == 1:
            mark = "FAIL"
        else:
            mark = "BAD "
        detail = lines[-1] if lines else ""
        if mark == "OK  " and a.cmd == "mutate":
            # 单模块 mutate 沿用 deedjs 的口径（跑完就 0，偏松只写在报告里）。
            # 目录模式是拿来当门禁的：门禁要的不是「跑完了」，而是「拦不拦得住」，
            # 所以这里把「契约偏松」也算红——和 run_gates.ps1 对 deed mutate 的口径一致。
            loose = [l for l in lines if "契约偏松" in l or l.startswith("判不了")]
            if loose:
                mark = "FAIL"
                detail = loose[0]
        if mark == "FAIL":
            # 红的那一行不够用，把第一条违约/存活点带上：门禁的红必须能直接去改代码
            extra = [l for l in lines if l.startswith(("VIOLATION", "⚠", "BROKEN"))]
            if extra:
                detail = extra[0]
            red.append(rel)
        elif mark == "BAD ":
            err.append(rel)
        print(f"  {mark} {rel:<44} {detail}")
        if mark == "BAD ":
            for l in lines[:6]:
                print(f"       | {l}")
    print("-" * 88)
    if err:
        print(f"DEEDPY {a.cmd.upper()}: BAD  {len(err)} 个模块根本没判成：{'、'.join(err)}")
        return 2
    if red:
        print(f"DEEDPY {a.cmd.upper()}: FAIL  {len(red)}/{len(work)} 个模块红：{'、'.join(red)}")
        return 1
    print(f"DEEDPY {a.cmd.upper()}: PASS  {len(work)} 个模块全绿")
    return 0


# ---------------------------------------------------------------- 子命令

def cmd_scan(a):
    src = _read(a.file)
    ds, unreach = gate_decls(src, a.file)
    seen = []
    for d in ds:
        req, ens, types = contracts_of(d)
        for e in req + ens:
            check_expr(e, d["name"])
        seen.append((d, req, ens, types))
    hit = [x for x in seen if x[1] or x[2]]
    if getattr(a, "json", False):
        # functions 只列「够得着的」，够不着的另立 unreachable：信任表要能把两者分开，
        # 而不是让读者自己去数「哪些写了契约的 def 不在表里」。
        print(json.dumps(dict(
            root=a.file,
            functions=[dict(name=d["name"], access=d.get("access"),
                            module=os.path.basename(a.file),
                            file=os.path.basename(a.file), line=d["lineno"], end=d["line_end"],
                            params=d["params"], types=types, requires=req, ensures=ens,
                            reachable=True, unreach=None)
                       for d, req, ens, types in seen],
            unreachable=[dict(name=u["name"], line=u["line"], requires=u["requires"],
                              ensures=u["ensures"], where=u["why"], reachable=False)
                         for u in unreach]), ensure_ascii=False))
        return 0
    print(f"DEEDPY TRUST REPORT   {os.path.basename(a.file)}")
    print(f"{len(ds)} 个可抽样 def（顶层同步函数 + 可无参构造类的同步方法）"
          f" · 其中 {len(hit)} 个挂了契约"
          + (f" · {len(unreach)} 个类方法够不着（见下）" if unreach else ""))
    print("-" * 78)
    for d, req, ens, _ in sorted(hit, key=lambda x: x[0]["name"]):
        print(f"  {d['name']:<24} 契约 {len(req)}需/{len(ens)}诺   "
              f"参数 {', '.join(d['params']) or '-'}")
    if not hit:
        print("  （这个文件里没有任何 @requires/@ensures，全部是 assumed）")
    if unreach:
        print("-" * 78)
        print(f"够不着：{len(unreach)} 个类方法（写在源码里，但抽不到样本）")
        for u in unreach:
            print(f"  UNREACH {u['name']:<20} {u['why']}"
                  + (f"  —— 其中 {u['ensures']} 条 @ensures 一条也没验" if u["ensures"] else ""))
    print("-" * 78)
    print(f"未挂契约：{len(ds) - len(hit)} 个（assumed）")
    return 0


def cmd_fuzz(a):
    src = _read(a.file)
    ds, unreach = gate_decls(src, a.file)
    if a.samples < 1:
        raise DeedError("--samples 至少 1：抽 0 次一定「零违约」，那是假绿")
    guarded = []
    for d in ds:
        req, ens, types = contracts_of(d)
        for e in req + ens:
            check_expr(e, d["name"])
        if ens:
            guarded.append(d)
    # 写了 @ensures 却构造不出实例的类方法：在这里就点名，不等到跑完再说。
    # 它们一条也验不了，所以本次运行无论别的函数多绿，都不算通过。
    blocked = [u for u in unreach if u["ensures"]]
    for u in blocked:
        print(f"UNREACH {u['name']} —— {u['why']}"
              f"（{u['ensures']} 条 @ensures 抽不到，不参与判定）")
    if not guarded:
        # 一条 @ensures 都没有：跑了也不会验到任何东西。绿在这里就是欺骗。
        print(f"deedpy: {os.path.basename(a.file)} 里没有任何 @ensures —— 这次运行什么也没验")
        return 1

    harness = build_harness(src, a.file, ds, a.samples)
    tmp = a.out or os.path.join(os.path.dirname(os.path.abspath(a.file)), ".deedpy_harness.py")
    try:
        open(tmp, "w", encoding="utf-8").write(harness)
    except OSError as e:
        print(f"deedpy: 驱动写不出去：{e}")
        return 2
    print(f"deedpy: 驱动已生成 {tmp}（{len(guarded)} 个函数 · {a.samples} 次抽样/函数）")
    rc, out = _run(tmp)
    print(out.strip())
    if "IMPORT-FAIL" in out:
        return 2      # 被审文件 import 不成立：没验到任何东西，不许算「通过」
    # 运行期才暴露的够不着（继承来的 __init__ 要参数之类）：驱动里已经打了 UNREACH。
    # 这类函数一条样本都没跑，零违约是「没验」的同义词，不能当绿。
    if re.search(r"^UNREACH ", out, re.M):
        print("deedpy: 上面点名的类方法没能构造出实例 —— 它们的 @ensures 一条也没验，本次不算通过")
        return 1
    if blocked:
        print(f"deedpy: {len(blocked)} 个类方法够不着（构造不出实例），"
              f"压在它们上面的 @ensures 一条也没验")
        return 1
    if re.search(r"VIOLATIONS 0$", out, re.M):
        # 零违约还要再问一句：真的跑过吗？
        # requires 写得窄（比如 [0.88, 1.12]）时，300 次抽样可以一次都不落在区间里，
        # 于是打出 `RUN 0 SAMPLES, VIOLATIONS 0` —— 这行和「跑过了没问题」长得一模一样，
        # 但它其实是「一次都没验」。deedjs 用 silence_guard 拦这种情况，Python 侧同样不能放过。
        counts = re.findall(r"^COUNT (\S+) (\d+)$", out, re.M)
        empty = [n for n, c in counts if int(c) == 0]
        if empty:
            print(f"deedpy: {len(empty)} 个函数一次有效样本都没跑（requires 太窄或抽样空间覆盖不到）："
                  + "、".join(empty[:6]))
            print("        这不是「通过」，是「没验」——放宽 @param 的类型，或把 requires 写成能落进抽样空间的形式。")
            return 1
    return 0 if re.search(r"VIOLATIONS 0$", out, re.M) else 1


def load_deedc(path):
    """旁挂契约：`## fn` 起一段，下面写 @param/@requires/@ensures（注释前缀用 #）。"""
    out, cur = {}, None
    for ln in _read(path).splitlines():
        t = ln.strip()
        if t.startswith("## "):
            cur = t[3:].strip()
            out[cur] = []
        elif cur and (t.startswith("@") or t.startswith("#")):
            out[cur].append("# " + t.lstrip("# ").strip())
    return out


def cmd_extract(a):
    src = _read(a.file)
    ds, _, _ = decls(src, a.file)
    by = {d["name"]: d for d in ds}
    names = [n.strip() for n in a.names.split(",") if n.strip()]
    missing = [n for n in names if n not in by]
    if missing:
        print("找不到：" + ", ".join(missing))
        return 2
    side = load_deedc(a.contracts) if getattr(a, "contracts", None) else {}
    parts = []
    for n in names:
        ann = side.get(n) or by[n]["ann"]
        parts.append(("\n".join(ann) + "\n" if ann else "") + src[by[n]["start"]:by[n]["end"]])
    out = a.out or "extracted.py"
    try:
        # 输出目录不存在就建：抽出来的东西是给人接着跑的门禁素材，
        # 卡在「目录不存在」这种和契约无关的事情上，只会让人关掉工具。
        os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
        open(out, "w", encoding="utf-8").write("\n\n".join(parts).rstrip() + "\n")
    except OSError as e:
        print(f"deedpy: 抽出来的文件写不出去：{e}")
        return 2
    print(f"deedpy: 抽出 {len(names)} 个函数 -> {out}"
          f"（{sum(len(p.splitlines()) for p in parts)} 行）")
    return 0


def cmd_mutate(a):
    src = _read(a.file)
    ds, _, _ = decls(src, a.file)
    if a.samples < 1:
        raise DeedError("--samples 至少 1：抽 0 次一定「零存活」，那是假牙")
    by = {d["name"]: d for d in ds}
    names = ([n.strip() for n in a.names.split(",")] if getattr(a, "names", None)
             else [d["name"] for d in ds if contracts_of(d)[1]])
    lines = src.split("\n")
    masked = mask_py(src).split("\n")
    while len(masked) < len(lines):
        masked.append("")

    tot = dict(killed=0, survived=0, equivalent=0, invalid=0, killed_no_mask=0)
    rows = []
    print()
    print("DEEDPY MUTATE —— 契约强度（Python）")
    print("-" * 74)
    for nm in names:
        d = by.get(nm)
        if not d:
            print(f"  {nm:<18} 找不到这个函数")
            continue
        req, ens, types = contracts_of(d)
        for e in req + ens:
            check_expr(e, nm)
        if not ens:
            print(f"  {nm:<18} 没有 @ensures，跳过")
            continue
        unk = _unknown_types(d, types)
        if unk:
            p, ty = unk[0]
            print(f"  {nm:<18} 跳过：@param {p} 类型不认识（{ty}），无法可靠抽样")
            tot["skipped"] = tot.get("skipped", 0) + 1
            rows.append(dict(name=nm, requires=len(req), ensures=len(ens), mutants=0,
                             killed=0, survived=0, equivalent=0, invalid=0, skipped=True,
                             verdict="skipped", clause_hits=[], dead_clauses=[], alive=[]))
            continue
        hits = [0] * len(ens)
        mutants = _mutants_of(lines, masked, d, by, max(1, a.max_mutants))
        res = dict(killed=0, survived=0, equivalent=0, invalid=0, killed_no_mask=0)
        notes = []
        tmp = os.path.join(os.path.dirname(os.path.abspath(a.file)), ".deedpy_mut.py")
        for mu in mutants:
            mut_src = _mutant_source(lines, mu, by)
            try:
                harness = build_diff_harness(src, mut_src, a.file, d, a.samples)
                open(tmp, "w", encoding="utf-8").write(harness)
            except (SyntaxError, OSError):
                res["invalid"] += 1
                continue
            out = _run(tmp)[1]
            if "IMPORT-FAIL" in out:
                res["invalid"] += 1
                continue
            hit = None
            m2 = re.search(r"KILLED:(-?\d+)", out)
            if m2:
                hit = int(m2.group(1))
            if hit is not None and hit >= 0:
                res["killed"] += 1
                for bi in range(len(hits)):
                    if hit & (1 << bi):
                        hits[bi] += 1
                # 掩码为 0 却判死，说明是别的原因（返回类型变了、变异体语法错）
                if hit == 0:
                    res["killed_no_mask"] += 1
            elif hit is not None:
                res["killed"] += 1
                res["killed_no_mask"] += 1
            elif "SURVIVED" in out:
                res["survived"] += 1
                notes.append((mu["j"] + 1, lines[mu["j"]].strip(),
                              mu["line"].strip(), ""))
            elif "EQUIVALENT" in out:
                res["equivalent"] += 1
                notes.append((mu["j"] + 1, lines[mu["j"]].strip(),
                              mu["line"].strip(), " [等价：差分无差异]"))
            else:
                res["invalid"] += 1

        if res["invalid"]:
            print(f"      （{res['invalid']} 个变异体没能判：驱动跑挂）")
        total = res["killed"] + res["survived"] + res["equivalent"]
        if total == 0:
            # 变异体全跑挂时不能说「无可变异点」——那是两种完全不同的结论：
            # 一种是没有可变异的地方，一种是这块根本没判成。
            verdict = (f"判不了（{res['invalid']} 个变异体驱动跑挂，契约强度未知）"
                       if res["invalid"] else "无可变异点")
        elif res["survived"] == 0:
            verdict = f"契约有牙齿（{res['killed']} 个被咬住" + (
                f"，{res['equivalent']} 个等价已排除）" if res["equivalent"] else "）")
        else:
            verdict = f"契约偏松：{res['survived']}/{total} 个存活"
        print(f"  {nm:<18}{verdict}")
        for i, l0, l1, tag in notes:
            print(f"      {'⚠' if not tag else '○'} L{i}  {l0}   ⇒   {l1}{tag}")
        ck = res["killed"] - res["killed_no_mask"]
        if ck > 0:
            for ci, h in enumerate(hits):
                if h == 0:
                    t = ens[ci]
                    t = (t[:56] + "…") if len(t) > 58 else t
                    print(f"      ✗ ensures#{ci} 咬住 0 条 —— 写成 true 也一样：{t}")
            print("      命中分布  " + " ".join(f"#{i}={h}" for i, h in enumerate(hits))
                  + f"   （被契约咬死 {ck} 个）")
        elif res["killed_no_mask"]:
            print(f"      ? {res['killed_no_mask']} 个变异体没走契约就死了，不计作证据")
        dead = [i for i, h in enumerate(hits) if h == 0] if ck > 0 else []
        rows.append(dict(name=nm, requires=len(req), ensures=len(ens), mutants=total,
                         killed=res["killed"], survived=res["survived"],
                         equivalent=res["equivalent"], invalid=res["invalid"],
                         verdict='no-site' if total == 0 else ('loose' if res['survived'] else 'strong'),
                         clause_hits=hits, dead_clauses=dead,
                         alive=[n[2] for n in notes if not n[3]]))
        for k in res:
            tot[k] += res[k]

    print("-" * 74)
    ens_total = sum(r["ensures"] for r in rows)
    ens_dead = sum(len(r["dead_clauses"]) for r in rows)
    print(f"逐条归因：{ens_total} 条 ensures 里 {ens_dead} 条零贡献"
          "（有变异体被契约咬死，但它们一条都没踩到）")
    if tot["survived"] == 0:
        print("结论：本轮测到的契约都能咬住变异体。")
    else:
        print(f"结论：{tot['survived']} 个变异体存活——契约在这些路径上是空的。")
    print()
    if getattr(a, "json", False):
        print(json.dumps({"functions": rows}, ensure_ascii=False))
    return 0


def _delegate(argv):
    """sites / init 是「正则取数」层，与被测语言无关，所以不复制一份实现。

    复制一份的代价是两处实现迟早走散（改了一边忘了另一边），
    而 sites 的整个立论就是「不要有第二份副本」——它审的必须是源码里真实那一行。
    """
    js = os.path.join(os.path.dirname(os.path.abspath(__file__)), "deedjs.py")
    if not os.path.exists(js):
        print(f"deedpy: 找不到语言无关引擎 {js}")
        return 2
    print("deedpy: sites/init 是取数层，与语言无关，交给 deedjs.py 执行（同一份实现）")
    # 传一个入口标记：deedjs 的抬头据此标「经 deedpy 调用」，
    # 否则从 Python 侧调用的人看到的是一整屏 DEEDJS，会以为自己敲错了命令。
    env = dict(os.environ)
    env["DEED_ENTRY"] = "deedpy " + argv[0]
    return subprocess.run([sys.executable, js] + argv, env=env).returncode


def _extract_from_tree(a):
    """目录里抽函数：先定位到「哪一个文件定义了它」，不猜。

    两个文件同名函数是常态（每个模块都有自己的 normalize），
    猜一个就等于把契约挂到了别人身上——比抽不出来危险得多。
    """
    names = [n.strip() for n in a.names.split(",") if n.strip()]
    files = tree_files(a.file, getattr(a, "include", None) or None)
    where = {}
    for p, rel in files:
        try:
            ds, _, _ = decls(_read(p), p)
        except DeedError as e:
            print(f"deedpy: {e}")
            return 2
        for d in ds:
            if d["name"] in names:
                where.setdefault(d["name"], []).append(p)
    missing = [n for n in names if n not in where]
    if missing:
        print("找不到：" + ", ".join(missing))
        return 2
    amb = {n: v for n, v in where.items() if len(v) > 1}
    if amb:
        for n, v in sorted(amb.items()):
            print(f"deedpy: {n} 在 {len(v)} 个文件里都有：{', '.join(v)}")
        print("        不知道该抽哪一个——先用 --file 指定模块")
        return 2
    used = {v[0] for v in where.values()}
    if len(used) > 1:
        print("deedpy: 这些函数不在同一个文件里，抽到一起会互相缺依赖："
              + ", ".join(sorted(used)))
        return 2
    one = argparse.Namespace(**vars(a))
    one.file = used.pop()
    return cmd_extract(one)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("sites", "init"):
        return _delegate(argv)

    ap = argparse.ArgumentParser(description="Deed 的 Python 后端")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "fuzz", "extract", "mutate"):
        p = sub.add_parser(name)
        p.add_argument("--file", required=True, help="一个 .py，或一个目录（目录按模块逐个跑）")
        p.add_argument("--include", action="append",
                       help="目录模式下只跑到路径里含该片段的模块，可多次给")
        if name == "scan":
            p.add_argument("--json", action="store_true")
        if name == "fuzz":
            p.add_argument("--samples", type=int, default=20000)
            p.add_argument("--out")
        if name == "extract":
            # --fn / --only 是别名：deed-cli 用 --only、人写文档常写 --fn，
            # 同一个东西三个写法，比让调用方记住哪个才是我认的更省事。
            p.add_argument("--names", "--fn", "--only", dest="names", required=True)
            p.add_argument("--out")
            p.add_argument("--contracts", help="旁挂契约文件（## 函数名 起一段）")
        if name == "mutate":
            p.add_argument("--names", "--fn", "--only", dest="names")
            p.add_argument("--samples", type=int, default=4000)
            p.add_argument("--max-mutants", type=int, default=24, dest="max_mutants")
            p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if os.path.isdir(a.file):
        # 目录 = 一个仓库。门禁挂在仓库上，所以目录是正经输入，不是用法错误。
        if a.cmd == "extract":
            return _extract_from_tree(a)
        if a.cmd in ("fuzz", "mutate") and getattr(a, "json", False):
            print(f"deedpy: {a.cmd} 的目录模式不出 json——每模块一份结论，"
                  "拼成一个大对象反而看不出是哪个模块红；要机器读请逐模块跑")
            return 2
        return cmd_tree(a)
    try:
        return {"scan": cmd_scan, "fuzz": cmd_fuzz,
                "extract": cmd_extract, "mutate": cmd_mutate}[a.cmd](a)
    except DeedError as e:
        print(f"deedpy: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main() or 0)
