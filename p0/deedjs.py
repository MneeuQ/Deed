#!/usr/bin/env python3
"""deedjs —— Deed 的最小 JS 后端（P3 的第一块砖）

不新增语法，只认紧跟函数上方的注释：

    // @param    a v3              （可选；默认 number，v3 = 三个数的数组）
    // @requires a.length === 3
    // @ensures  result >= 0
    function f(a) { ... }

子命令：
    scan    只读契约，出信任表（不执行代码）
    fuzz    生成 Node 驱动，跑随机抽样，打印 witness
    extract 从 .html / .js 里按名字抽出函数，落成一个可直接 node 跑的 .js

示例：
    python3 deedjs.py scan  --file game.html
    python3 deedjs.py fuzz  --file game.html --samples 20000
    python3 deedjs.py extract --file game.html --names softLight,toHex --out js/pure.js
"""
import re, sys, json, subprocess, argparse, os, ast, hashlib, datetime

NUM, V3, UNIT, V2, PTS, HEX, INT = "number", "v3", "unit", "v2", "pts", "hex", "int"


# ---------------------------------------------------------------- 源码读取与切分

CODE_EXT = (".java", ".py", ".go", ".js", ".ts", ".html", ".htm", ".kt", ".cs",
            ".yml", ".yaml", ".properties", ".xml")
SKIP_DIRS = {"target", "build", "out", "bin", "node_modules", ".git", ".idea", ".gradle", "dist"}


def _entry_tag():
    """谁在调我。sites / init 是语言无关的取数层，deedpy 会把活透传过来；
    抬头若一律写 DEEDJS，从 Python 侧调用的人会以为自己敲错了语种。"""
    e = os.environ.get("DEED_ENTRY", "").strip()
    return f"   （经 {e} 调用）" if e and e != "deedjs" else ""


def mask_comments(src):
    """把注释清成等长空白，字符串原样保留。

    为什么不能整段 mask：sites 的正则要匹配 `new BigDecimal("100")` 这种带引号的写法，
    字符串一旦被打白就再也取不到数了。所以这里只吃注释：
      - `//...` 清到行尾（但在字符串里的 "http://" 不算注释）
      - `/*...*/` 整块清掉，换行保留，位置与原文一一对应
    意义：被注释掉的死代码不能再参与判定，否则一段 // 掉的旧实现会让契约长期假红。
    """
    out = list(src)
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c in "'\"`":
            q = c
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == q:
                    i += 1
                    break
                i += 1
        elif c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                out[i] = " "
                i += 1
        elif c == "/" and i + 1 < n and src[i + 1] == "*":
            out[i] = out[i + 1] = " "
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                if src[i] != "\n":
                    out[i] = " "
                i += 1
            if i + 1 < n:
                out[i] = out[i + 1] = " "
            i += 2
        else:
            i += 1
    return "".join(out)


def load_tree(root, includes=None):
    """把一个目录（或单个文件）读成一段文本，并给出「偏移 → 文件:行」的索引。

    Java / Go 这类仓库，一条性质往往跨几千个文件（"全仓只有一处定义这个上限"），
    所以 site 必须能扫目录；同时反例要能定位到具体文件第几行，否则结论没法用。
    """
    files = []
    if os.path.isdir(root):
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for fn in sorted(filenames):
                if not fn.endswith(CODE_EXT):
                    continue
                p = os.path.join(dirpath, fn)
                rel = os.path.relpath(p, root).replace("\\", "/")
                if includes and not any(i in rel for i in includes):
                    continue
                files.append((p, rel))
    else:
        files.append((root, os.path.basename(root)))

    chunks, index, pos = [], [], 0
    for p, rel in files:
        if rel.endswith((".html", ".htm")):
            txt = "\n;\n".join(re.findall(r"<script[^>]*>(.*?)</script>",
                                          open(p, encoding="utf-8", errors="replace").read(), re.S))
        else:
            txt = open(p, encoding="utf-8", errors="replace").read()
        # 前置一个换行：让「文件 A 的最后一行」和「文件 B 的第一行」不至于被同一个正则会跨过去
        blob = "\n" + mask_comments(txt)
        index.append((pos, pos + len(blob), rel))
        chunks.append(blob)
        pos += len(blob)
    return "".join(chunks), index


def locate(index, off):
    """偏移 → (相对路径, 该文件在拼接串里的起点)。行号由调用方按起点算。"""
    lo, hi = 0, len(index) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        s, e, rel = index[mid]
        if off < s:
            hi = mid - 1
        elif off >= e:
            lo = mid + 1
        else:
            return rel, s
    return "?", 0


def load_script(path):
    src = open(path, encoding="utf-8").read()
    if path.endswith((".html", ".htm")):
        parts = re.findall(r"<script[^>]*>(.*?)</script>", src, re.S)
        return "\n;\n".join(parts)
    return src


# ---------------------------------------------------------------- 常量引用
#
# 真实仓库里口径几乎从不写成字面量：`limit(PAGE_SIZE)` 才是常态，
# `static final int PAGE_SIZE = 20;` 在另一个文件里。
# 不认常量引用的话，探测器在真实仓库上会大面积"取不到数"——那是这套工具最先撞上的墙。

CONST_PATS = [
    # Java：static final int PAGE_SIZE = 20; / public static final long T = 3000L;
    re.compile(r"(?:static\s+final|final\s+static)\s+[\w.<>\[\],\s]+\s+(\w+)\s*=\s*(-?\d+(?:\.\d+)?)[lLfFdD]?\s*;"),
    # C/C++：#define PAGE_SIZE 20
    re.compile(r"#define\s+(\w+)\s+(-?\d+(?:\.\d+)?)\b"),
    # JS/TS/Python：const PAGE_SIZE = 20 / PAGE_SIZE = 20（模块级全大写）
    re.compile(r"\bconst\s+(\w+)\s*=\s*(-?\d+(?:\.\d+)?)\b"),
    re.compile(r"^\s*([A-Z][A-Z0-9_]{2,})\s*=\s*(-?\d+(?:\.\d+)?)\s*(?:[;,].*)?$", re.M),
]


def load_consts(src):
    """全仓常量定义表：名字 → 值。返回 (table, conflicts)。

    同名不同值不猜：那说明这两个常量本来就不是一回事，硬挑一个会让所有判定都站不住脚，
    所以记成 None 并在报告里点名，让人去改名字。
    """
    table, bad = {}, set()
    for rx in CONST_PATS:
        for h in rx.finditer(src):
            name, val = h.group(1), float(h.group(2))
            if name in table and table[name] != val:
                bad.add(name)
            table[name] = val
    for n in bad:
        table[n] = None
    return table, sorted(bad)


def resolve_number(text, consts):
    """把捕获组里的字面量或常量名换成数；换不了返回 None（不猜）。"""
    t = (text or "").strip()
    try:
        return float(t)
    except ValueError:
        pass
    if consts and t in consts:
        return consts[t]
    return None


def mask(src):
    """注释与字符串清成等长空白，避免括号配对被干扰；位置与原文一一对应。"""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c in "'\"`":
            q = c
            out.append(" ")
            i += 1
            while i < n and src[i] != q:
                if src[i] == "\\":
                    out.append("  ")
                    i += 2
                    continue
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            out.append(" ")
            i += 1
        elif c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                out.append(" ")
                i += 1
        elif c == "/" and i + 1 < n and src[i + 1] == "*":
            out.append("  ")
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            out.append("  ")
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


FUNC_RE = re.compile(r"^[ \t]*function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)\s*\{", re.M)

# 类方法 / 顶层箭头函数：这两类在 2026-12-26 深夜之前是**完全看不见**的——
# 不是「够不着」，是连表都进不去，读者根本不知道它们存在。现代 JS 里这两类恰恰是多数。
CLASS_RE = re.compile(r"^[ \t]*class\s+([A-Za-z_$][\w$]*)[^\{]*\{", re.M)
METH_RE = re.compile(r"^[ \t]*(?:static\s+)?(?:async\s+)?(?:(get|set)\s+)?"
                     r"([A-Za-z_$][\w$]*)\s*\(([^)]*)\)\s*\{", re.M)
ARROW_RE = re.compile(r"^[ \t]*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
                      r"(?:async\s*)?(?:\(([^)]*)\)|([A-Za-z_$][\w$]*))\s*=>", re.M)

# 这些词后面跟 `(...) {` 是语句不是方法：不留神就会把 `if (x) {` 当成方法 f(x)
_NOT_METHOD = {"if", "for", "while", "switch", "catch", "function", "return", "do",
               "else", "try", "finally", "class", "super", "with"}


def _block_end(m_src, brace_at):
    """从 `{` 的位置配对出块的结束位置（不含）。"""
    depth, i = 0, brace_at
    while i < len(m_src):
        if m_src[i] == "{":
            depth += 1
        elif m_src[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(m_src)


def _ann_above(src, pos):
    """紧贴 def 上方的注释块 —— 与顶层函数同一套口径，契约写法不因位置而变。"""
    ann = []
    for ln in reversed(src[:pos].splitlines()):
        t = ln.strip()
        if not t and not ann:
            continue
        if t.startswith("//") or t.startswith("/*") or t.startswith("*") or t.endswith("*/"):
            ann.append(t)
        else:
            break
    ann.reverse()
    return ann


def decls_all(src):
    """全部 def → [{name, kind, cls, attr, params, start, end, ann, reachable, unreach, na}]。

    kind ∈ {"function", "method", "arrow"}。三态与 deedpy 的 `_where` 同义：
      reachable=true   驱动真能调到它（顶层 function / 顶层箭头 / 能 new 出来的类方法）
      na=true          本来就不该验（getter/setter：取到的是值；constructor：不是业务函数）
      reachable=false  真缺口，unreach 给原因
    这三类必须分开：把 getter 算成缺口是谎报，把类方法藏起来是假绿——两种都比不做更坏。
    """
    m_src = mask(src)
    out = []
    taken = set()                                   # 已被当成方法的区间起点，防止与顶层正则重复

    def _params(text):
        return [p.strip().split("=")[0].strip().replace("...", "")
                for p in text.split(",") if p.strip()]

    def _body_end(after):
        """`=>` 之后：块体配对括号，表达式体取到行尾（切出调用参数够用）。"""
        i = after
        while i < len(m_src) and m_src[i] in " \t":
            i += 1
        if i < len(m_src) and m_src[i] == "{":
            return _block_end(m_src, i)
        j = m_src.find("\n", after)
        return len(m_src) if j < 0 else j

    for cm in CLASS_RE.finditer(m_src):
        cls = cm.group(1)
        cstart = cm.end() - 1
        cend = _block_end(m_src, cstart)
        for mm in METH_RE.finditer(m_src, cstart, cend):
            acc, nm = mm.group(1), mm.group(2)
            if nm in _NOT_METHOD:
                continue
            out.append(dict(name=f"{cls}.{nm}", kind="method", cls=cls, attr=nm,
                            access=acc, params=_params(mm.group(3)), start=mm.start(),
                            end=_block_end(m_src, mm.end() - 1),
                            ann=_ann_above(src, mm.start())))
            taken.add(mm.start())

    for am in ARROW_RE.finditer(m_src):
        if am.start() in taken:
            continue
        out.append(dict(name=am.group(1), kind="arrow", cls=None, attr=am.group(1),
                        access=None,
                        params=_params(am.group(2) or am.group(3) or ""),
                        start=am.start(), end=_body_end(am.end()),
                        ann=_ann_above(src, am.start())))
        taken.add(am.start())

    for fm in FUNC_RE.finditer(m_src):
        if fm.start() in taken:
            continue
        out.append(dict(name=fm.group(1), kind="function", cls=None, attr=fm.group(1),
                        access=None, params=_params(fm.group(2)), start=fm.start(),
                        end=_block_end(m_src, fm.end() - 1),
                        ann=_ann_above(src, fm.start())))

    # 嵌套：定义在别的 def 体内（函数里的 function、方法里的箭头）→ 模块作用域里取不到。
    # 以前这一类会被当成顶层函数标成可达，驱动里必然 MISSING —— 那是最坏的一种「看着验过」。
    for d in out:
        d["nested"] = any(o is not d and o["start"] < d["start"] < o["end"] for o in out)

    for d in out:
        d.update(_js_where(d, src))
    out.sort(key=lambda x: x["start"])
    return out


def _frozen_ctor(src, cls):
    """类的 constructor 是否「无参」或「有参但体里只有 this.x = x 这类纯赋值」。

    与 deedpy 的 `_ctor_spec` 同一条安全线：用抽样值 new 一个对象，就是在执行 constructor。
    体里有调用（`super()` 除外的不敢放）、循环、if 都不许 —— 那些可能碰 I/O。
    """
    m_src = mask(src)
    cm = re.search(r"^[ \t]*class\s+" + re.escape(cls) + r"[^\{]*\{", m_src, re.M)
    if not cm:
        return True, [], "类定义定位不到（多半是写法超出这一版正则）"
    cstart, cend = cm.end() - 1, _block_end(m_src, cm.end() - 1)
    body = m_src[cstart:cend]
    im = re.search(r"[ \t]*constructor\s*\(([^)]*)\)\s*\{", body)
    if not im:
        return True, [], ""                       # 没有 constructor → 默认构造，无副作用
    params = [p.strip().split("=")[0].strip() for p in im.group(1).split(",") if p.strip()]
    need = [p for p in params if not re.search(r"\b" + re.escape(p) + r"\s*=", im.group(1))]
    if not need:
        return True, [], ""
    bstart = cstart + im.end() - 1
    bb = m_src[bstart:_block_end(m_src, bstart)]
    inner = bb[1:bb.rfind("}")]
    for stmt in [s.strip() for s in inner.split(";") if s.strip()]:
        if stmt.startswith("super("):
            continue
        if not re.match(r"^(?:this\.[\w$]+\s*=\s*[\w$.]+|super\([^()]*\))$", stmt):
            return False, [], ("constructor 除无参外还需要参数（%s），"
                               "而它的体不是纯赋值：用抽样值 new 会执行真实副作用"
                               % "、".join(need))
    return True, need, ""


def _js_where(d, src):
    if d.get("nested"):
        return dict(reachable=False,
                    unreach="定义在别的函数体内（嵌套 function / 方法里的箭头）：模块作用域里没有入口",
                    na=False)
    if d["kind"] == "method":
        if d["attr"] == "constructor":
            # constructor 不是业务函数：new 一下就算「验过」是自欺
            return dict(reachable=False, unreach="constructor：协议钩子，返回值不是业务结果", na=True)
        if d.get("access") in ("get", "set"):
            return dict(reachable=False,
                        unreach="getter/setter：取到的是值，不是可调用的函数", na=True)
        ok, need, why = _frozen_ctor(src, d["cls"])
        if not ok:
            return dict(reachable=False, unreach=f"类 {d['cls']} 构造不出实例：{why}", na=False)
        d["ctor"] = need
        return dict(reachable=True, unreach=None, na=False)
    return dict(reachable=True, unreach=None, na=False)


def decls(src):
    """门禁**真能抽样**的 def —— 与 `decls_all` 同一个判定，只留下 reachable 的。

    以前这里只认 `function f(){}`：类方法、箭头函数连表都进不去。现在它们进得来，
    而且「进得来」与「抽得到」是同一个判断（`decls_all` 的三态），不另算一套。
    """
    return [d for d in decls_all(src) if d["reachable"]]


def contracts_of(d):
    req, ens, types = [], [], {}
    for t in d["ann"]:
        s = t.lstrip("/* ").rstrip("*/ ").strip()
        m = re.match(r"@requires\s+(.+)$", s)
        if m:
            req.append(m.group(1).strip())
        m = re.match(r"@ensures\s+(.+)$", s)
        if m:
            ens.append(m.group(1).strip())
        m = re.match(r"@param\s+([\w$]+)\s+(number|v3|unit|v2|pts|hex|int)$", s)
        if m:
            types[m.group(1)] = m.group(2)
        # 区间抽样，与 Python 侧同一套写法：业务区间窄（体型 0.88~1.12）时，
        # 默认 ±250 的空间几百次抽样都落不进去，跑出来是 `RUN 0 SAMPLES`——假绿。
        m = re.match(r"@param\s+([\w$]+)\s+range\s+(-?[\d.]+)\s+(-?[\d.]+)$", s)
        if m:
            types[m.group(1)] = ("range", float(m.group(2)), float(m.group(3)))
    return req, ens, types


# ---------------------------------------------------------------- 驱动生成

def sample(name, types, idx):
    sh = 3 + idx * 7
    t = types.get(name)
    if isinstance(t, tuple) and t[0] == "range":
        lo, hi = t[1], t[2]
        # %1000 而非 1001：上端取 0.999，避免浮点把 hi 算超一点点，每个样本都被 requires 丢掉
        return f"({lo} + ((__st >>> {sh}) % 1000) / 1000 * ({hi} - {lo}))"
    if t == V3:
        return f"[((__st >>> {sh}) % 256), ((__st >>> {sh + 5}) % 256), ((__st >>> {sh + 11}) % 256)]"
    if types.get(name) == UNIT:
        return f"((__st >>> {sh}) % 1001) / 1000"
    if types.get(name) == INT:
        return f"(((__st >>> {sh}) % 17) - 8)"
    if types.get(name) == V2:
        return f"[(((__st >>> {sh}) % 2001) - 1000) / 10, (((__st >>> {sh + 5}) % 2001) - 1000) / 10]"
    if types.get(name) == PTS:
        return (
            "Array.from({length: 3 + ((__st >>> " + str(sh) + ") % 6)}, (_, i) => "
            "[(((__st >>> (" + str(sh) + " + i)) % 2001) - 1000) / 10, "
            "(((__st >>> (" + str(sh) + " + i + 9)) % 2001) - 1000) / 10])"
        )
    if types.get(name) == HEX:
        return (
            "['#e8dcc6','#a8381f','#2f5f86','#47673a','#fff7e8','#2b1a0e','#000000','#ffffff']"
            "[(__st >>> " + str(sh) + ") % 8]"
        )
    return f"(((__st >>> {sh}) % 2001) - 1000) / 4"


def _js_export_names(ds):
    """驱动要从 eval 里取出来的顶层名字：函数名 / 箭头名 / 类名（方法靠实例取）。"""
    out, seen = [], set()
    for d in ds:
        nm = d["cls"] if d["kind"] == "method" else d["name"]
        if nm not in seen:
            seen.add(nm)
            out.append(nm)
    return out


def build_harness(src, ds, samples):
    L = ["const SRC = " + json.dumps(src) + ";"]
    # 间接 eval 里的 `const` / `class` 声明**不会**留在后续脚本可见的全局作用域里
    # （function 声明会）。所以导出必须和源码在同一次 eval 里做完：
    # 末尾追加一行 `globalThis.__deedx = {名字: 名字}`，之后从 __deedx 上取。
    # 不这么做，箭头函数与类方法就只能靠正则认出来、却永远调不到。
    names = _js_export_names(ds)
    if names:
        exp = ", ".join(f"{json.dumps(n)}: {n}" for n in names)
        L.append("(0, eval)(SRC + "
                 + json.dumps("\n;globalThis.__deedx = {" + exp + "};") + ");")
    else:
        L.append("(0, eval)(SRC);")
    L += [
        "let __st = 0x9E3779B9 >>> 0;",
        "const rnd = () => { let x = (__st + 0x6D2B79F5) >>> 0; x = Math.imul(x ^ (x >>> 15), x | 1); x ^= x + Math.imul(x ^ (x >>> 7), x | 61); __st = (x ^ (x >>> 14)) >>> 0; return __st; };",
        "let viol = 0, ran = 0;",
    ]
    for d in ds:
        req, ens, types = contracts_of(d)
        if not ens:
            continue
        name = d["name"]
        argl = ", ".join(d["params"])
        decl = "".join(f"const {p} = {sample(p, types, i)};" for i, p in enumerate(d["params"]))
        reqs = " && ".join(f"({r})" for r in req) if req else "true"
        checks = []
        for e in ens:
            js_e = e.replace("result", "__r")
            checks.append(
                "if (!(" + js_e + ")) { console.log('VIOLATION " + name + "(' + "
                "JSON.stringify([" + argl + "]) + ') ensures: ' + " + json.dumps(e) +
                "); viol++; break; }"
            )
        if d["kind"] == "method":
            ctor_args = ", ".join(sample(p, types, i)
                                  for i, p in enumerate(d.get("ctor") or []))
            head = ("{ let F;\n"
                    "  try { const __o = new __deedx[%s](%s); F = __o[%s]; }\n"
                    "  catch (e) { console.log('UNREACH %s —— 类 %s(%s) 构造失败: ' + e); }\n"
                    % (json.dumps(d["cls"]), ctor_args, json.dumps(d["attr"]),
                       name, d["cls"], ctor_args or ""))
        else:
            head = ("{ const F = __deedx[%s];\n" % json.dumps(name))
        L.append(
            head +
            "  if (typeof F !== 'function') { console.log('MISSING %s'); }\n"
            "  else {\n"
            "  let __rf = 0;\n"
            "  for (let k = 0; k < %d; k++) {\n"
            "    rnd(); %s\n"
            "    if (!(%s)) continue;\n"
            "    let __r; try { __r = F(%s); } catch (e) { continue; }\n"
            "    ran++; __rf++;\n"
            "    %s\n"
            "  }\n"
            "  console.log('COUNT %s ' + __rf); } }" %
            (name, samples, decl, reqs, argl, "\n    ".join(checks), name)
        )
    L.append("console.log('RUN ' + ran + ' SAMPLES, VIOLATIONS ' + viol);")
    return "\n".join(L)


def load_deedc(path):
    """旁挂契约文件：`## fn` 起一段，下面写 @param/@requires/@ensures。"""
    out, cur = {}, None
    for ln in open(path, encoding="utf-8").read().splitlines():
        t = ln.strip()
        if t.startswith("## "):
            cur = t[3:].strip()
            out[cur] = []
        elif cur and (t.startswith("@") or t.startswith("//")):
            out[cur].append("// " + t)
    return out



# ---------------------------------------------------------------- 变异测试（JS 版契约强度）

OPS = [
    (" <= ", " < "), (" >= ", " > "), (" < ", " <= "), (" > ", " >= "),
    (" === ", " !== "), (" !== ", " === "), (" == ", " != "), (" != ", " == "),
    (" && ", " || "), (" || ", " && "), (" + ", " - "), (" - ", " + "),
    (" * ", " / "), (" / ", " * "),
    ("Math.min(", "Math.max("), ("Math.max(", "Math.min("),
    ("Math.round(", "Math.floor("), ("Math.floor(", "Math.ceil("),
    # 方向翻转：不翻方向就造不出「min 大于 max」，有序性条款（x0 <= x1）永远拿不到证据
    (" <= ", " >= "), (" >= ", " <= "), (" < ", " > "), (" > ", " < "),
]


def build_diff_harness(src, mut_src, d, samples):
    req, ens, types = contracts_of(d)
    name = d["name"]
    argl = ", ".join(d["params"])
    decl = "".join(f"const {p} = {sample(p, types, i)};" for i, p in enumerate(d["params"]))
    reqs = " && ".join(f"({r})" for r in req) if req else "true"
    checks = []
    for i, e in enumerate(ens):
        # 逐条各查一次，合成位掩码：一次运行就能知道「哪几条被踩到」，
        # 而不是像以前那样遇到第一条就 break（后面的条款永远拿不到证据）
        checks.append(
            "      if (!(" + e.replace("result", "__r") + ")) { mask |= (1 << " + str(i) + "); }"
        )
    return f"""
const SRC = {json.dumps(src)};
(0, eval)(SRC);
const MUT = {json.dumps(mut_src)};
(0, eval)(MUT);
let __st = 0x9E3779B9 >>> 0;
const rnd = () => {{ let x = (__st + 0x6D2B79F5) >>> 0; x = Math.imul(x ^ (x >>> 15), x | 1); x ^= x + Math.imul(x ^ (x >>> 7), x | 61); __st = (x ^ (x >>> 14)) >>> 0; return __st; }};
const same = (a, b) => {{
  // 浮点噪声不能算「行为不同」：-35.900000000000006 与 -35.9 是同一个答案。
  // 以前用 JSON 串严格比对，把这种 1ulp 差异判成「存活」，冤枉了一批等价变异体。
  const close = (x, y) => {{
    if (typeof x === 'number' && typeof y === 'number') {{
      if (Number.isNaN(x) && Number.isNaN(y)) return true;
      if (x === y) return true;
      const d = Math.abs(x - y), m = Math.max(Math.abs(x), Math.abs(y));
      return d <= 1e-9 || d <= 1e-9 * m;
    }}
    if (Array.isArray(x) && Array.isArray(y))
      return x.length === y.length && x.every((v, i) => close(v, y[i]));
    if (x && y && typeof x === 'object' && typeof y === 'object') {{
      const kx = Object.keys(x), ky = Object.keys(y);
      return kx.length === ky.length && kx.every((k) => close(x[k], y[k]));
    }}
    return x === y || (x === undefined && y === undefined);
  }};
  return close(a === undefined ? '__u' : a, b === undefined ? '__u' : b);
}};
let diff = 0, hit = 0, mask = 0;
const F = {name}, FM = {name}__mut;
for (let k = 0; k < {samples}; k++) {{
  rnd(); {decl}
  if (!({reqs})) continue;
  let __oa, __ob;
  try {{ __oa = F({argl}); }} catch (e) {{ __oa = '__panic'; }}
  try {{ __ob = FM({argl}); }} catch (e) {{ __ob = '__panic'; }}
  if (!same(__oa, __ob)) {{ diff = 1; }}
  if (__ob === '__panic' && __oa !== '__panic') {{ hit = -1; break; }}   // 变异体崩了 = 被咬住（但不计契约证据）
  let __r;
  try {{ __r = FM({argl}); }} catch (e) {{ continue; }}
  mask = 0;
  {'\n'.join(checks)}
  if (mask) {{ hit = mask; break; }}
}}
console.log(hit ? ('KILLED:' + hit) : (diff ? 'SURVIVED' : 'EQUIVALENT'));
"""


def cmd_mutate(a):
    src = load_script(a.file)
    # 强度审计只认顶层 function：它要把 def 整段切出来变成独立文件再变异。
    # 方法/箭头切出来会带着 this 或依赖外层作用域，是一段跑不起来的半截代码——
    # 与其给一个错的审计结论，不如把这条边界写在代码里（fuzz 不受此限）。
    ds = {d["name"]: d for d in decls(src) if d["kind"] == "function"}
    names = [n.strip() for n in a.names.split(",")] if a.names else [
        d["name"] for d in ds.values() if contracts_of(d)[1]
    ]
    tot = dict(killed=0, survived=0, equivalent=0, invalid=0, killed_no_mask=0)
    rows = []
    print()
    print("DEEDJS MUTATE —— 契约强度（JS）")
    print("-" * 74)
    for nm in names:
        d = ds.get(nm)
        if not d or not contracts_of(d)[1]:
            print(f"  {nm:<18} 没有 @ensures，跳过")
            continue
        ens = contracts_of(d)[1]
        hits = [0] * len(ens)
        body = src[d["start"]:d["end"]]
        lines = body.split("\n")
        ops_m, neg_m, seen = [], [], set()
        for i, ln in enumerate(lines):
            t = ln.strip()
            if t.startswith("//") or t.startswith("/*") or t.startswith("*") or t.startswith("}"):
                continue
            # 一行里每个算子的每一处都出变异体（以前一行只出一个，整行写满的 bbox 只能测到 1 个）
            for f, to in OPS:
                start = 0
                while True:
                    pos = ln.find(f, start)
                    if pos < 0:
                        break
                    m = ln[:pos] + to + ln[pos + len(f):]
                    if m not in seen:
                        seen.add(m)
                        ops_m.append((i, m))
                    start = pos + 1
            # 常量取负：`1` → `-1`。下界类契约（result >= 1）只有这一手能踩到
            for sm in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?", ln):
                a0, b0 = sm.span()
                m = (ln[:a0 - 1] + ln[a0:]) if (a0 > 0 and ln[a0 - 1] == "-") else (ln[:a0] + "-" + ln[a0:])
                if m not in seen:
                    seen.add(m)
                    neg_m.append((i, m))
        cap = getattr(a, "max_mutants", 24)
        mutants = [dict(i=i, line=m, callee=None) for i, m in ops_m[: max(1, cap - min(len(neg_m), 8))]]
        mutants += [dict(i=i, line=m, callee=None) for i, m in neg_m[:8]]

        # ---- 跨函数变异：改动下游函数（含两层），看上游契约守不守得住 ----
        # 像 `result.length === 7`、`result[0] === '#'` 这种条款管的是 toHex/toRGB，
        # 只改自己的函数体永远踩不到它，于是被误判成「零贡献」。
        parent, frontier, order = {}, [nm], []
        while frontier and len(order) < 12:
            cur = frontier.pop(0)
            cb = src[ds[cur]["start"]:ds[cur]["end"]] if cur in ds else ""
            for c in dict.fromkeys(re.findall(r"([A-Za-z_$][\w$]*)\s*\(", cb)):
                if c in ds and c != nm and c != cur and c not in parent:
                    parent[c] = cur
                    frontier.append(c)
                    order.append(c)

        def chain_of(cn):
            path = [cn]
            while path[-1] in parent:
                path.append(parent[path[-1]])
            return path[::-1] if path[-1] == nm else []

        for cn in order:
            path = chain_of(cn)
            if not path or len(path) > 3:
                continue
            cd = ds[cn]
            cbody = src[cd["start"]:cd["end"]]
            c_lines = cbody.split("\n")
            for ci, cl in enumerate(c_lines):
                t = cl.strip()
                if t.startswith("//") or t.startswith("/*") or t.startswith("*") or t.startswith("}"):
                    continue
                for f, to in OPS:
                    pos = cl.find(f)
                    if pos < 0:
                        continue
                    ml = list(c_lines)
                    ml[ci] = cl[:pos] + to + cl[pos + len(f):]
                    # 把整条调用链都复制一份并改名，末端那个带上变异
                    parts = []
                    for fn in reversed(path):
                        b = "\n".join(ml) if fn == cn else src[ds[fn]["start"]:ds[fn]["end"]]
                        for other in path:
                            if other != fn:
                                b = b.replace(other + "(", other + "__mut(")
                        b = b.replace(f"function {fn}(", f"function {fn}__mut(", 1)
                        parts.append(b)
                    mutants.append(dict(i=ci, line=ml[ci], callee=cn, cbody="\n".join(parts)))
                    break
                if len([m for m in mutants if m.get("callee")]) >= 6:
                    break
            if len([m for m in mutants if m.get("callee")]) >= 6:
                break
        res = dict(killed=0, survived=0, equivalent=0, invalid=0, killed_no_mask=0)
        notes = []
        for mu in mutants:
            i, mline, cn = mu["i"], mu["line"], mu.get("callee")
            if cn:
                # cbody 里已经包含「改名后的整条调用链」（nm__mut → … → cn__mut）
                mut_src = mu["cbody"]
            else:
                mlines = list(lines)
                mlines[i] = mline
                mut_src = "\n".join(mlines).replace(f"function {nm}(", f"function {nm}__mut(", 1)
            harness = build_diff_harness(src, mut_src, d, a.samples)
            tmp = os.path.join(os.path.dirname(os.path.abspath(a.file)), ".deedjs_mut.js")
            open(tmp, "w", encoding="utf-8").write(harness)
            r = subprocess.run(["node", tmp], capture_output=True, text=True)
            out = (r.stdout or "") + (r.stderr or "")
            hit = None
            m2 = re.search(r"KILLED:(-?\d+)", out)
            if m2:
                hit = int(m2.group(1))
            if hit is not None and hit >= 0:
                res["killed"] += 1
                for bi in range(len(hits)):
                    if hit & (1 << bi):
                        hits[bi] += 1
                # 掩码为 0 却判死，说明是别的原因（比如返回类型都变了）
                if hit == 0:
                    res["killed_no_mask"] += 1
            elif hit is not None:
                # 变异体崩了：算死，但不计作「哪条契约咬住的」证据
                res["killed"] += 1
                res["killed_no_mask"] += 1
            elif "SURVIVED" in out:
                res["survived"] += 1
                notes.append((i + 1, lines[i].strip() if not cn else f"[下游 {cn}] " + mline.strip(),
                              mline.strip(), ""))
            elif "EQUIVALENT" in out:
                res["equivalent"] += 1
                notes.append((i + 1, lines[i].strip() if not cn else f"[下游 {cn}] " + mline.strip(),
                              mline.strip(), " [等价：差分无差异]"))
            else:
                res["invalid"] += 1
        if res["invalid"]:
            print(f"      （{res['invalid']} 个变异体没能判：驱动跑挂）")
        total = res["killed"] + res["survived"] + res["equivalent"]
        if total == 0:
            verdict = "无可变异点"
        elif res["survived"] == 0:
            verdict = f"契约有牙齿（{res['killed']} 个被咬住" + (
                f"，{res['equivalent']} 个等价已排除）" if res["equivalent"] else "）"
            )
        else:
            verdict = f"契约偏松：{res['survived']}/{total} 个存活"
        print(f"  {nm:<18}{verdict}")
        for i, l0, l1, tag in notes:
            print(f"      {'⚠' if not tag else '○'} L{i}  {l0}   ⇒   {l1}{tag}")
        ck = res["killed"] - res["killed_no_mask"]
        if ck > 0:
            # 逐条归因：有变异体被契约咬死，但这几条一次都没踩到 → 它们等于写成 true
            for ci, h in enumerate(hits):
                if h == 0:
                    t = ens[ci]
                    t = (t[:56] + "…") if len(t) > 58 else t
                    print(f"      ✗ ensures#{ci} 咬住 0 条 —— 写成 true 也一样：{t}")
            dist = " ".join(f"#{i}={h}" for i, h in enumerate(hits))
            print(f"      命中分布  {dist}   （被契约咬死 {ck} 个）")
        elif res["killed_no_mask"]:
            print(f"      ? {res['killed_no_mask']} 个变异体没走契约就死了，不计作证据")
        dead = [i for i, h in enumerate(hits) if h == 0] if ck > 0 else []
        req_n, ens_n = len(contracts_of(d)[0]), len(ens)
        v = 'no-site' if total == 0 else ('loose' if res['survived'] else 'strong')
        rows.append(dict(name=nm, requires=req_n, ensures=ens_n, mutants=total,
                         killed=res['killed'], survived=res['survived'],
                         equivalent=res['equivalent'], invalid=res['invalid'],
                         verdict=v, clause_hits=hits, dead_clauses=dead,
                         alive=[n[2] for n in notes if not n[3]]))
        for k in res:
            tot[k] += res[k]
    print("-" * 74)
    ens_total = sum(r["ensures"] for r in rows)
    ens_dead = sum(len(r["dead_clauses"]) for r in rows)
    print(
        f"逐条归因：{ens_total} 条 ensures 里 {ens_dead} 条零贡献"
        "（有变异体被契约咬死，但它们一条都没踩到）"
    )
    if tot["survived"] == 0:
        print("结论：本轮测到的契约都能咬住变异体。")
    else:
        print(f"结论：{tot['survived']} 个变异体存活——契约在这些路径上是空的。")
    print()
    if getattr(a, "json", False):
        print(json.dumps({"functions": rows}, ensure_ascii=False))


# ---------------------------------------------------------------- 源码契约（sites）
#
# 为什么需要这一层：`fuzz` 是把整段脚本 eval 进 Node 再抽样，这对纯函数库成立；
# 但游戏那 30 万字符的主脚本一上来就摸 document / window / H，eval 必炸。
# 于是「审游戏本体」不能靠执行，只能靠**取数**：
#   在源码里按一个正则取出一处数值，再用算术断言它们之间的关系。
# 取的是文件里真实那一行，不是我手抄的镜像，所以镜像走散的问题从根上消失。

SAFE_FUNCS = {"abs": abs, "min": min, "max": max, "round": round, "float": float, "int": int}


def _agg(fn):
    def wrapped(*a):
        if len(a) != 1 or not isinstance(a[0], list):
            raise SpecError("集合函数只接受一个集合名，例如 count(money_scale)")
        return fn(a[0])
    return wrapped


SAFE_FUNCS.update({
    "count": _agg(len),
    "min": _agg(lambda xs: min(xs) if xs else 0),
    "max": _agg(lambda xs: max(xs) if xs else 0),
    "distinct": _agg(lambda xs: len(set(xs))),
    "sum": _agg(sum),
})


class SpecError(Exception):
    pass


def parse_spec(text, path="<spec>"):
    """spec = 若干 `site` / `each` / `let` / `assert` / `forall` 行。

    site  取一处（必须正好命中 1 次）——适合"这个常量只许定义一次"。
    each  取全部（命中 0 次算失败）——适合"全仓 N 处都得守同一条规则"，例如金额缩放。
    """
    sites, lets, rules, seen = [], [], [], set()
    for ln_no, raw in enumerate(text.splitlines(), 1):
        line = raw.split("//")[0].strip() if not raw.strip().startswith("//") else ""
        if not line or line.startswith("#"):
            continue
        where = f"{os.path.basename(path)}:{ln_no}"
        if line.startswith("site ") or line.startswith("each "):
            kind = "site" if line.startswith("site ") else "each"
            body = line[len(kind) + 1:]
            if ":" not in body:
                raise SpecError(f"{where}  {kind} 行要写成 `{kind} 名字 : 正则`")
            name, pat = body.split(":", 1)
            name = name.strip()
            pat = pat.strip()
            # 可选换算后缀 `=> N`：取到的值先乘 N 再进集合。
            # 为什么需要它：同一个量在两侧用不同单位（秒 vs 毫秒）是最难看见的一类断裂——
            # 3000 和 3 各自都"看着对"，只有先换算到同一单位，集合差才比得出来。
            # 换算写在 each 上而不是 agree 上：它属于"这一侧的数怎么读"，不属于"两侧怎么比"。
            factor = 1.0
            if "=>" in pat:
                pat, _, num = pat.rpartition("=>")
                pat, num = pat.strip(), num.strip()
                if not pat:
                    raise SpecError(f"{where}  {kind} 的换算后缀前面没有正则")
                try:
                    factor = float(num)
                except ValueError:
                    raise SpecError(f"{where}  换算后缀要写成 `=> 1000`，现在：{num!r}")
                if factor == 0:
                    raise SpecError(f"{where}  换算系数不能是 0（乘 0 之后两侧永远相等）")
            if not re.match(r"^[A-Za-z_]\w*$", name):
                raise SpecError(f"{where}  名字不合法：{name}")
            if name in seen:
                raise SpecError(f"{where}  重名：{name}")
            try:
                rx = re.compile(pat)
            except re.error as e:
                raise SpecError(f"{where}  正则不合法：{e}")
            if rx.groups != 1:
                raise SpecError(f"{where}  正则必须正好 1 个捕获组，现在 {rx.groups} 个")
            seen.add(name)
            sites.append(dict(name=name, kind=kind, pattern=pat, rx=rx, line=ln_no, factor=factor))
        elif line.startswith("let "):
            body = line[4:]
            if "=" not in body:
                raise SpecError(f"{where}  let 行要写成 `let 名字 = 表达式`")
            name, expr = body.split("=", 1)
            name = name.strip()
            if not re.match(r"^[A-Za-z_]\w*$", name) or name in seen:
                raise SpecError(f"{where}  名字不合法或重名：{name}")
            seen.add(name)
            lets.append(dict(name=name, expr=expr.strip(), line=ln_no))
        elif line.startswith("agree "):
            # 跨文件配对：两个 each 集合必须同口径。
            # 现实里最贵的一类 bug 不是「某个值不对」，而是「A 写了 2、B 按 3 读」——
            # 它编译得过、单测各测各的也过，只有把两处放在一起看才暴露。
            body = line[6:].strip()
            parts = body.split()
            if len(parts) != 2 or not all(re.match(r"^[A-Za-z_]\w*$", p) for p in parts):
                raise SpecError(f"{where}  agree 行要写成 `agree 集合A 集合B`（两侧都是 each 声明的名字）")
            for p in parts:
                if p not in seen:
                    raise SpecError(f"{where}  agree 引用了没声明的集合：{p}")
            rules.append(dict(kind="agree", sets=(parts[0], parts[1]),
                              expr=f"agree {parts[0]} {parts[1]}", line=ln_no))
        elif line.startswith("assert "):
            rules.append(dict(kind="assert", expr=line[7:].strip(), line=ln_no))
        elif line.startswith("forall "):
            m = re.match(r"^forall\s+([A-Za-z_]\w*)\s+in\s+\[\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\]"
                         r"(?:\s+step\s+([\d.]+))?\s*:\s*(.+)$", line)
            if m:
                rules.append(dict(kind="forall", var=m.group(1), lo=float(m.group(2)),
                                  hi=float(m.group(3)), step=float(m.group(4) or 0),
                                  expr=m.group(5).strip(), line=ln_no))
                continue
            m2 = re.match(r"^forall\s+([A-Za-z_]\w*)\s+in\s+@([A-Za-z_]\w*)\s*:\s*(.+)$", line)
            if not m2:
                raise SpecError(f"{where}  forall 要写成 `forall v in [a,b] step c : 表达式` 或 `forall v in @集合 : 表达式`")
            rules.append(dict(kind="forall_each", var=m2.group(1), set=m2.group(2),
                              expr=m2.group(3).strip(), line=ln_no))
        else:
            raise SpecError(f"{where}  看不懂这一行：{line[:40]}")
    if not sites:
        raise SpecError(f"{os.path.basename(path)}  一条 site 都没有，这份 spec 什么也不查")
    if not rules:
        raise SpecError(f"{os.path.basename(path)}  一条 assert/forall/agree 都没有——取数却不判定等于没查")
    return sites, lets, rules


def _eval(node, env):
    """只放行算术：常量、名字、四则、幂、比较、and/or/not、三元、白名单函数。
    不 eval 字符串——spec 里能写的东西就是这些，写别的直接报错。"""
    if isinstance(node, ast.Expression):
        return _eval(node.body, env)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        raise SpecError("只能出现数字常量")
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise SpecError(f"未定义的量：{node.id}")
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.UAdd):
            return v
        if isinstance(node.op, ast.Not):
            return not v
        raise SpecError("不支持的一元运算")
    if isinstance(node, ast.BinOp):
        a, b = _eval(node.left, env), _eval(node.right, env)
        op = node.op
        if isinstance(op, ast.Add):
            return a + b
        if isinstance(op, ast.Sub):
            return a - b
        if isinstance(op, ast.Mult):
            return a * b
        if isinstance(op, ast.Div):
            return a / b
        if isinstance(op, ast.Pow):
            return a ** b
        raise SpecError("不支持的二元运算")
    if isinstance(node, ast.Compare):
        left = _eval(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval(comp, env)
            ok = (left == right if isinstance(op, ast.Eq) else
                  left != right if isinstance(op, ast.NotEq) else
                  left <= right if isinstance(op, ast.LtE) else
                  left >= right if isinstance(op, ast.GtE) else
                  left < right if isinstance(op, ast.Lt) else
                  left > right if isinstance(op, ast.Gt) else None)
            if ok is None:
                raise SpecError("不支持的比较运算")
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.BoolOp):
        vals = [_eval(v, env) for v in node.values]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.IfExp):
        return _eval(node.body, env) if _eval(node.test, env) else _eval(node.orelse, env)
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_FUNCS:
            raise SpecError("只允许 abs/min/max/round 这几个函数")
        return SAFE_FUNCS[node.func.id](*[_eval(a, env) for a in node.args])
    raise SpecError(f"表达式里出现了不允许的语法：{type(node).__name__}")


def eval_expr(expr, env):
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise SpecError(f"表达式写不成：{expr[:50]}（{e.msg}）")
    return _eval(tree, env)


def cmd_sites(a):
    src, index = load_tree(a.file, getattr(a, "include", None) or None)
    spec_text = open(a.spec, encoding="utf-8").read()
    try:
        sites, lets, rules = parse_spec(spec_text, a.spec)
    except SpecError as e:
        print(f"deedjs: spec 有问题：{e}")
        return 2

    # 带台账参数时走另一条通道：全量判定的行为一行不改，避免牵连已有的退出码自检
    if getattr(a, "waive", None) or getattr(a, "base", None) or getattr(a, "write_base", None):
        if any(r["kind"] == "agree" for r in rules) and getattr(a, "waive", None):
            pass  # agree 现在支持值级豁免（side + value）；校验在 _load_waivers 里
        return run_sites_ledger(a, src, index, sites, lets, rules)

    def where(off):
        rel, s = locate(index, off)
        return f"{rel}:{src[s:off].count(chr(10)) + 1}"

    env, rows, pos, bad = {}, [], {}, 0
    consts, const_conflicts = load_consts(src)
    for s in sites:
        hits = list(s["rx"].finditer(src))
        if s["kind"] == "site" and len(hits) != 1:
            # 一条正则命中 0 次 = 源码结构已经变了；命中多次 = 不知道该信哪一处。
            # 两种都不能当成"通过"，否则契约会在代码改名之后悄悄变成空转。
            why = "命中 0 处（源码里没有这个结构了）" if not hits else f"命中 {len(hits)} 处（无法确定取哪一处）"
            rows.append(dict(site=s["name"], kind="site", value=None, line=s["line"], status="BAD", why=why))
            bad += 1
            continue
        if s["kind"] == "each" and not hits:
            # 集合语义下"一处都没有"同样是失败：规则没了落脚点，全靠它守的东西就全裸奔
            rows.append(dict(site=s["name"], kind="each", value=None, line=s["line"], status="BAD",
                             why="命中 0 处（这条规则在源码里找不到任何落点）"))
            bad += 1
            continue
        vals, places, unresolved = [], [], None
        for h in hits:
            v = resolve_number(h.group(1), consts)
            if v is None:
                unresolved = (h.group(1) or "")[:24]
                break
            v *= s.get("factor", 1.0)
            vals.append(v)
            places.append((v, where(h.start())))
        if unresolved is not None:
            rows.append(dict(site=s["name"], kind=s["kind"], value=None, line=s["line"], status="BAD",
                             why=f"捕获组既不是数字也不是已知常量：{unresolved}"))
            bad += 1
            continue
        if s["kind"] == "each":
            env[s["name"]] = vals
            pos[s["name"]] = places
            rows.append(dict(site=s["name"], kind="each", value=vals, line=s["line"], status="ok",
                             places=places))
        else:
            env[s["name"]] = vals[0]
            pos[s["name"]] = places
            rows.append(dict(site=s["name"], kind="site", value=vals[0], line=s["line"], status="ok",
                             at=places[0][1]))

    if bad:
        # 取数失败不直接收场：剩下的取数照样算、照样判。
        # 一次跑就把「哪些结构没了」和「哪些数不对」一起报出来，比只报第一处有用得多。
        for r in rows:
            if r["status"] == "BAD":
                print(f"  BAD   {r['site']:<18} {r['why']}")

    for l in lets:
        try:
            env[l["name"]] = eval_expr(l["expr"], env)
        except SpecError as e:
            print(f"deedjs: let {l['name']}（spec 第 {l['line']} 行）：{e}")
            return 2
        except ZeroDivisionError:
            print(f"deedjs: let {l['name']} 除零")
            return 2

    verdicts = []
    for r in rules:
        try:
            if r["kind"] == "agree":
                sa, sb = r["sets"]
                pa, pb = pos.get(sa), pos.get(sb)
                if pa is None or pb is None:
                    miss = sa if pa is None else sb
                    verdicts.append(dict(kind="agree", expr=r["expr"], ok=None, line=r["line"],
                                         witness=None, why=f"集合 @{miss} 没有取到"))
                    continue
                va = {v for v, _ in pa}
                vb = {v for v, _ in pb}
                only_a = sorted(va - vb)
                only_b = sorted(vb - va)
                # 反例取第一个孤儿值：它在哪一行出现，就是要改（或要认领豁免）的那一行。
                w = None
                if only_a:
                    v0 = only_a[0]
                    w = (sa, v0, next(at for vv, at in pa if vv == v0))
                elif only_b:
                    v0 = only_b[0]
                    w = (sb, v0, next(at for vv, at in pb if vv == v0))
                verdicts.append(dict(kind="agree", expr=r["expr"], ok=(not only_a and not only_b),
                                     line=r["line"], witness=w, a=sa, b=sb,
                                     only_a=only_a, only_b=only_b, waived=0,
                                     points=len(va) + len(vb)))
                continue
            if r["kind"] == "assert":
                ok = bool(eval_expr(r["expr"], env))
                verdicts.append(dict(kind="assert", expr=r["expr"], ok=ok, line=r["line"], witness=None))
            elif r["kind"] == "forall_each":
                places = pos.get(r["set"])
                if places is None:
                    verdicts.append(dict(kind=r["kind"], expr=r["expr"], ok=None, line=r["line"],
                                         witness=None, why=f"集合 @{r['set']} 没有取到"))
                    continue
                worst, ok, cnt = None, True, 0
                for v, at in places:
                    env2 = dict(env)
                    env2[r["var"]] = v
                    cnt += 1
                    if not eval_expr(r["expr"], env2):
                        ok = False
                        worst = (r["var"], v, at)
                        break
                verdicts.append(dict(kind="forall_each", expr=r["expr"], ok=ok, line=r["line"],
                                     witness=worst, points=cnt))
            else:
                st = r["step"] or ((r["hi"] - r["lo"]) / 99.0 or 1.0)
                n = int(round((r["hi"] - r["lo"]) / st)) + 1
                worst, ok, cnt = None, True, 0
                for i in range(n):
                    v = r["lo"] + i * st
                    env2 = dict(env)
                    env2[r["var"]] = v
                    cnt += 1
                    if not eval_expr(r["expr"], env2):
                        ok = False
                        worst = (r["var"], v, "")
                        break
                verdicts.append(dict(kind="forall", expr=r["expr"], ok=ok, line=r["line"],
                                     witness=worst, points=cnt))
        except SpecError as e:
            if "未定义" in str(e):
                # 依赖的量没取到：这条判定的前提不成立，标 n/a，且仍算不通过
                verdicts.append(dict(kind=r["kind"], expr=r["expr"], ok=None, line=r["line"],
                                     witness=None, why=str(e)))
                continue
            print(f"deedjs: 第 {r['line']} 行判定写不成：{e}")
            return 2
        except ZeroDivisionError:
            print(f"deedjs: 第 {r['line']} 行判定除零")
            return 2

    if getattr(a, "json", False):
        print(json.dumps(dict(root=a.file, spec=a.spec, files=len(index),
                              sites=[dict(name=r["site"], kind=r["kind"],
                                          value=(len(r["value"]) if r["kind"] == "each" and r["status"] == "ok" else r["value"]))
                                     for r in rows],
                              rules=[dict(expr=v["expr"], ok=v["ok"], witness=v.get("witness"),
                                          only_a=v.get("only_a"), only_b=v.get("only_b"))
                                     for v in verdicts]),
                         ensure_ascii=False))
    else:
        title = a.file if len(index) == 1 else f"{a.file}  （{len(index)} 个文件）"
        print(f"DEEDJS SITES —— 源码契约（只取数判定，不执行被测代码）   {title}{_entry_tag()}")
        print("-" * 88)
        print(f"取数 {len(sites)} 组 · 派生 {len(lets)} 个 · 判定 {len(rules)} 条")
        print("-" * 88)
        for r in rows:
            if r["status"] == "BAD":
                print(f"  BAD   {r.get('site', '?'):<18} （取数失败：{r['why']}）")
            elif r["kind"] == "each":
                vals = r["value"]
                cnt = {}
                for v in vals:
                    cnt[v] = cnt.get(v, 0) + 1
                # 按出现次数排，不要按值排：口径多的仓库里，最大值往往只出现一次，按值排会把噪声顶到前面
                ds = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))
                shown = ", ".join(f"{d:g}×{c}" for d, c in ds[:8])
                more = f" …共 {len(ds)} 种" if len(ds) > 8 else ""
                uniq = "" if len(ds) == 1 else "  ← 多值"
                print(f"  {r['site']:<18} {len(vals):>5} 处  值分布 {shown}{more}{uniq}")
                limit = getattr(a, "list", 0) or 0
                if limit and r.get("places"):
                    for v, at in r["places"][:limit]:
                        print(f"    {'':<16} {v:g} @ {at}")
                    if len(r["places"]) > limit:
                        print(f"    {'':<16} …还有 {len(r['places']) - limit} 处")
            else:
                print(f"  {r['site']:<18} = {r['value']:<10.6g}  ← {r['at']}")
        for l in lets:
            v = env[l["name"]]
            print(f"  let {l['name']:<14} = {(f'{v:.6g}' if isinstance(v, float) else v)}  ← {l['expr']}")
        print("-" * 88)
        for v in verdicts:
            mark = "OK  " if v["ok"] else ("N/A " if v["ok"] is None else "FAIL")
            extra = ""
            if v["ok"] is None:
                extra = f"   （前提缺失：{v.get('why')}）"
            elif v["kind"] == "agree":
                if v.get("only_a") or v.get("only_b"):
                    seg = []
                    if v["only_a"]:
                        seg.append(f"{v['a']} 独有 " + ", ".join(f"{x:g}" for x in v["only_a"][:6]))
                    if v["only_b"]:
                        seg.append(f"{v['b']} 独有 " + ", ".join(f"{x:g}" for x in v["only_b"][:6]))
                    extra = "   （" + "；".join(seg) + "）"
                    if v["witness"]:
                        extra += f"  反例 {v['witness'][0]}={v['witness'][1]:g} @ {v['witness'][2]}"
                else:
                    extra = f"   （两侧口径一致，共 {v.get('points', 0)} 处取值）"
            elif v["kind"] in ("forall", "forall_each"):
                extra = f"   （扫 {v['points']} 处）"
                if v["witness"]:
                    w = v["witness"]
                    extra += f"  反例 {w[0]}={w[1]:.4g}" + (f" @ {w[2]}" if len(w) > 2 and w[2] else "")
            print(f"  {mark} {v['expr'][:66]}{extra}")
        print("-" * 88)

    fails = [v for v in verdicts if not v["ok"]]
    if fails or bad:
        nf = len([v for v in fails if v["ok"] is not None])
        print(f"SITES: FAIL  {nf}/{len(verdicts)} 条不成立"
              + (f"，另有 {bad} 处取数失败" if bad else ""))
        return 1
    print(f"SITES: PASS  {len(verdicts)} 条全部成立")
    return 0


# ---------------------------------------------------------------- 台账：豁免与增量
#
# 把 sites 接进别人的仓库，头两次跑一定是红的：存量债务本来就在，契约也是刚写的。
# 没有下面这两样东西，门禁第一天就会被人关掉：
#   --waive       把某一处存量违规登记成「已知、有主、到期要还」；它不再算红，但留在台账里被点名
#   --base        拿一份基线快照，只对「基线里没有的新命中」判红；老债不吵，新债必拦
# 三条硬规矩：
#   1. 豁免到期自动失效，不需要谁记得去删；没被任何命中用到的豁免会被点出来（防僵尸豁免）
#   2. 基线绑定 spec 内容指纹：规则改过，基线必须重录，否则算出来的「新增」是假的
#   3. 聚合判定（count/sum 之类）不支持增量——它的值天然随存量变，只能 SKIP，不能假装通过


def _line_text(src, off):
    """取命中所在行（已 mask 过注释），作为指纹与豁免匹配的共同基准。"""
    s = src.rfind("\n", 0, off) + 1
    e = src.find("\n", off)
    if e < 0:
        e = len(src)
    return src[s:e].strip()


def _fp(setname, rel, text, idx):
    """命中点指纹 = 集合名 + 文件 + 归一化行文本 + 同文本序号。

    刻意不含行号：行号会随无关改动（上面插一行 import）漂移，
    那样每次小改动都会被算成「全是新增」，增量门禁就废了。
    """
    raw = f"{setname}\x00{rel}\x00{text}\x00{idx}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _spec_sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _load_waivers(path):
    """豁免清单：数组，或 {"version":1,"waivers":[...]}。

    每条：{"rule": 集合名, "file": 相对路径后缀, "match": 行内含片段,
           "reason": 为什么留, "until": "YYYY-MM-DD"}
    file / match 缺省即通配。
    """
    data = json.load(open(path, encoding="utf-8"))
    ws = data.get("waivers") if isinstance(data, dict) else data
    if not isinstance(ws, list):
        raise ValueError('豁免清单要写成数组，或 {"waivers": [...]}')
    out, today = [], datetime.date.today()
    for i, w in enumerate(ws, 1):
        if not isinstance(w, dict) or not w.get("rule"):
            raise ValueError(f"第 {i} 条豁免缺 rule")
        until, expired = w.get("until"), False
        if until:
            try:
                expired = today > datetime.date.fromisoformat(until)
            except ValueError:
                raise ValueError(f"第 {i} 条豁免的 until 不是 YYYY-MM-DD：{until}")
        side, value = w.get("side"), w.get("value")
        if value is not None:
            # 值级豁免（给 agree 用）：认领「某一侧的这个值」，不涉及文件与行。
            if side not in ("A", "B"):
                raise ValueError(f"第 {i} 条豁免带 value 时必须写 side（A 或 B）")
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"第 {i} 条豁免的 value 不是数字：{w.get('value')}")
        out.append(dict(rule=w["rule"], file=w.get("file") or "*", match=w.get("match") or "",
                        reason=w.get("reason") or "", until=until, expired=expired,
                        side=side, value=value, used=0, idx=i))
    return out


def _waive_agree(waivers, expr, side, value):
    """agree 的值级豁免：按 (规则表达式, 侧, 值) 认领。

    为什么不用行：agree 的违约单元是「值」，一个值可能出现在十几个文件里，
    按行认领会逼人为同一个判断写十几条豁免——那种台账没人愿意维护。
    """
    for w in waivers:
        if w["expired"] or w["rule"] not in (expr, "*") or w.get("value") is None:
            continue
        if w.get("side") != side:
            continue
        if abs(w["value"] - value) > 1e-9:
            continue
        w["used"] += 1
        return w
    return None


def _waive_hit(waivers, rule, rel, text):
    for w in waivers:
        if w["expired"] or w["rule"] not in (rule, "*"):
            continue
        if w["file"] != "*" and not rel.replace("\\", "/").endswith(w["file"].replace("\\", "/")):
            continue
        if w["match"] and w["match"] not in text:
            continue
        w["used"] += 1
        return w
    return None


def _load_base(path, spec_path):
    data = json.load(open(path, encoding="utf-8"))
    if not isinstance(data, dict) or ("points" not in data and "agree" not in data):
        raise ValueError("基线文件要由 --write-base 生成")
    got = data.get("spec_sha1")
    want = _spec_sha1(open(spec_path, encoding="utf-8").read())
    if got and got != want:
        raise ValueError("这份基线是用另一份 spec 生成的——规则变了，基线必须重录，否则算出来的「新增」是假的")
    # points 是按行指纹的命中点；agree 是「值集合」。
    # 两种台账单元本来就不一样：agree 判的是集合差，没有"行"这回事，硬按行记会算出假新增。
    return dict(points={k: set(v) for k, v in (data.get("points") or {}).items()},
                agree={k: dict(A=set(v.get("A") or []), B=set(v.get("B") or []))
                       for k, v in (data.get("agree") or {}).items()})


AGG_RX = re.compile(r"\b(count|min|max|distinct|sum)\s*\(")


def run_sites_ledger(a, src, index, sites, lets, rules):
    """sites 的台账通道：豁免 + 增量。取数与判定的口径与全量通道一致。"""
    waivers = []
    if getattr(a, "waive", None):
        try:
            waivers = _load_waivers(a.waive)
        except (OSError, ValueError) as e:
            print(f"deedjs: 豁免清单读不了：{e}")
            return 2

    baseline = None
    if getattr(a, "base", None):
        try:
            baseline = _load_base(a.base, a.spec)
        except (OSError, ValueError) as e:
            print(f"deedjs: 基线读不了：{e}")
            return 2

    def where(off):
        rel, s = locate(index, off)
        return rel, src[s:off].count("\n") + 1

    env, rows, pos, bad, notes = {}, [], {}, 0, []
    all_points = {}
    consts, const_conflicts = load_consts(src)
    for s in sites:
        hits = list(s["rx"].finditer(src))
        if s["kind"] == "site" and len(hits) != 1:
            why = "命中 0 处（源码里没有这个结构了）" if not hits else f"命中 {len(hits)} 处（无法确定取哪一处）"
            rows.append(dict(site=s["name"], kind="site", value=None, status="BAD", why=why))
            bad += 1
            continue
        if s["kind"] == "each" and not hits:
            rows.append(dict(site=s["name"], kind="each", value=None, status="BAD",
                             why="命中 0 处（这条规则在源码里找不到任何落点）"))
            bad += 1
            continue
        places, seen_txt, broken = [], {}, None
        for h in hits:
            v = resolve_number(h.group(1), consts)
            if v is None:
                broken = (h.group(1) or "")[:24]
                break
            v *= s.get("factor", 1.0)
            rel, ln = where(h.start())
            text = _line_text(src, h.start())
            key = (rel, text)
            idx = seen_txt.get(key, 0)
            seen_txt[key] = idx + 1
            p = dict(v=v, at=f"{rel}:{ln}", rel=rel, line=ln, text=text,
                     fp=_fp(s["name"], rel, text, idx), state="", why="")
            if s["kind"] == "each":
                w = _waive_hit(waivers, s["name"], rel, text)
                if w:
                    p["state"], p["why"] = "waived", f"豁免#{w['idx']}"
            places.append(p)
        if broken is not None:
            rows.append(dict(site=s["name"], kind=s["kind"], value=None, status="BAD",
                             why=f"捕获组既不是数字也不是已知常量：{broken}"))
            bad += 1
            continue
        all_points[s["name"]] = [p["fp"] for p in places]
        pos[s["name"]] = places
        if s["kind"] == "each":
            env[s["name"]] = [p["v"] for p in places if p["state"] != "waived"]
            rows.append(dict(site=s["name"], kind="each", value=[p["v"] for p in places],
                             status="ok", places=places))
        else:
            env[s["name"]] = places[0]["v"]
            rows.append(dict(site=s["name"], kind="site", value=places[0]["v"],
                             status="ok", at=places[0]["at"]))

    # 有豁免清单却没有一条集合可以吃它：说明规则名或路径写错了，必须说出来，不能静默
    # 「僵尸豁免」的判定必须放在全部判定**之后**：agree 的值级豁免是在判定里才被用到的，
    # 提前算会把明明命中的豁免误报成没命中。
    if waivers:
        for w in waivers:
            if w["expired"]:
                notes.append(f"豁免#{w['idx']}（{w['rule']}）已于 {w['until']} 到期，本次不生效")

    # 基线对齐：基线里没有的命中点才是「新增」
    if baseline is not None:
        for name, places in pos.items():
            known = baseline["points"].get(name, set())
            for p in places:
                if p["state"] == "waived":
                    continue
                p["state"] = "inherit" if p["fp"] in known else "new"
    else:
        for places in pos.values():
            for p in places:
                if not p["state"]:
                    p["state"] = "new"

    if getattr(a, "write_base", None):
        # agree 的台账单元是「值」不是「行」：记下两侧各出现过哪些值，
        # 之后只对「基线里没有的新值」判是否造成断裂。
        agree_points = {}
        for r in rules:
            if r["kind"] != "agree":
                continue
            sa, sb = r["sets"]
            pa, pb = pos.get(sa) or [], pos.get(sb) or []
            agree_points[r["expr"]] = dict(A=sorted({p["v"] for p in pa}),
                                           B=sorted({p["v"] for p in pb}))
        data = dict(version=1, spec=os.path.basename(a.spec),
                    spec_sha1=_spec_sha1(open(a.spec, encoding="utf-8").read()),
                    generated=datetime.datetime.now().isoformat(timespec="seconds"),
                    points=all_points)
        if agree_points:
            data["agree"] = agree_points
        try:
            open(a.write_base, "w", encoding="utf-8").write(
                json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        except OSError as e:
            print(f"deedjs: 基线写不出去：{e}")
            return 2

    for l in lets:
        try:
            env[l["name"]] = eval_expr(l["expr"], env)
        except SpecError as e:
            print(f"deedjs: let {l['name']}（spec 第 {l['line']} 行）：{e}")
            return 2
        except ZeroDivisionError:
            print(f"deedjs: let {l['name']} 除零")
            return 2

    verdicts = []
    for r in rules:
        try:
            if r["kind"] == "agree":
                sa, sb = r["sets"]
                pa, pb = pos.get(sa), pos.get(sb)
                if pa is None or pb is None:
                    miss = sa if pa is None else sb
                    verdicts.append(dict(kind="agree", expr=r["expr"], ok=None, line=r["line"],
                                         witness=None, why=f"集合 @{miss} 没有取到"))
                    continue
                va = {p["v"] for p in pa}
                vb = {p["v"] for p in pb}
                n_all = len(va) + len(vb)   # 豁免前的取值数，报表要显示原始规模
                # 值级豁免：先从两侧把已认领的值摘掉，剩下的才算断裂。
                n_waived = 0
                if waivers:
                    for sn, sv in ((sa, va), (sb, vb)):
                        for v in sorted(list(sv)):
                            if _waive_agree(waivers, r["expr"], "A" if sn == sa else "B", v):
                                sv.discard(v)
                                n_waived += 1
                base_agree = (baseline or {}).get("agree", {}).get(r["expr"])
                if base_agree:
                    # 增量口径：只有「基线里没有的新值」才可能造成新断裂。
                    # 两层过滤都很关键：
                    #   new_* 只留新出现的值 → 老债不吵；
                    #   `v not in 当前另一侧` → 两侧同时新增同一个值（口径一起升级）不算断裂。
                    new_a = va - base_agree["A"]
                    new_b = vb - base_agree["B"]
                    only_a = sorted(v for v in new_a if v not in vb)
                    only_b = sorted(v for v in new_b if v not in va)
                    held = len((va - vb) | (vb - va)) - len(only_a) - len(only_b)
                    verdicts.append(dict(kind="agree", expr=r["expr"], ok=(not only_a and not only_b),
                                         line=r["line"], witness=None, a=sa, b=sb,
                                         only_a=only_a, only_b=only_b,
                                         held=max(held, 0), waived=n_waived,
                                         points=n_all))
                    continue
                only_a = sorted(va - vb)
                only_b = sorted(vb - va)
                w = None
                if only_a:
                    v0 = only_a[0]
                    w = (sa, v0, next(p["at"] for p in pa if p["v"] == v0))
                elif only_b:
                    v0 = only_b[0]
                    w = (sb, v0, next(p["at"] for p in pb if p["v"] == v0))
                verdicts.append(dict(kind="agree", expr=r["expr"], ok=(not only_a and not only_b),
                                     line=r["line"], witness=w, a=sa, b=sb,
                                     only_a=only_a, only_b=only_b, waived=n_waived,
                                     points=n_all))
                continue
            if r["kind"] == "assert":
                if baseline is not None and AGG_RX.search(r["expr"]):
                    verdicts.append(dict(kind="assert", expr=r["expr"], ok=None, line=r["line"],
                                         witness=None, skip=True,
                                         why="聚合判定的值随存量变化，增量模式下无从判定，只能 SKIP"))
                    continue
                ok = bool(eval_expr(r["expr"], env))
                verdicts.append(dict(kind="assert", expr=r["expr"], ok=ok, line=r["line"], witness=None))
            elif r["kind"] == "forall_each":
                places = pos.get(r["set"])
                if places is None:
                    verdicts.append(dict(kind=r["kind"], expr=r["expr"], ok=None, line=r["line"],
                                         witness=None, why=f"集合 @{r['set']} 没有取到"))
                    continue
                active = [p for p in places if p["state"] == "new"]
                worst, ok, cnt = None, True, 0
                for p in active:
                    env2 = dict(env)
                    env2[r["var"]] = p["v"]
                    cnt += 1
                    if not eval_expr(r["expr"], env2):
                        ok = False
                        worst = (r["var"], p["v"], p["at"])
                        break
                verdicts.append(dict(kind="forall_each", expr=r["expr"], ok=ok, line=r["line"],
                                     witness=worst, points=cnt, held=len(places) - len(active)))
            else:
                st = r["step"] or ((r["hi"] - r["lo"]) / 99.0 or 1.0)
                n = int(round((r["hi"] - r["lo"]) / st)) + 1
                worst, ok, cnt = None, True, 0
                for i in range(n):
                    v = r["lo"] + i * st
                    env2 = dict(env)
                    env2[r["var"]] = v
                    cnt += 1
                    if not eval_expr(r["expr"], env2):
                        ok = False
                        worst = (r["var"], v, "")
                        break
                verdicts.append(dict(kind="forall", expr=r["expr"], ok=ok, line=r["line"],
                                     witness=worst, points=cnt))
        except SpecError as e:
            if "未定义" in str(e):
                verdicts.append(dict(kind=r["kind"], expr=r["expr"], ok=None, line=r["line"],
                                     witness=None, why=str(e)))
                continue
            print(f"deedjs: 第 {r['line']} 行判定写不成：{e}")
            return 2
        except ZeroDivisionError:
            print(f"deedjs: 第 {r['line']} 行判定除零")
            return 2

    if getattr(a, "json", False):
        print(json.dumps(dict(root=a.file, spec=a.spec, files=len(index),
                              mode=("base" if baseline is not None else "full"),
                              sites=[dict(name=r["site"], kind=r["kind"],
                                          total=len(r["places"]) if r.get("places") else None,
                                          new=(len([p for p in r["places"] if p["state"] == "new"])
                                               if r.get("places") else None),
                                          waived=(len([p for p in r["places"] if p["state"] == "waived"])
                                                  if r.get("places") else None),
                                          inherit=(len([p for p in r["places"] if p["state"] == "inherit"])
                                                   if r.get("places") else None))
                                     for r in rows if r["status"] == "ok"],
                              rules=[dict(expr=v["expr"], ok=v["ok"], skip=v.get("skip", False),
                                          witness=v.get("witness"),
                                          only_a=v.get("only_a"), only_b=v.get("only_b")) for v in verdicts],
                              waivers=[dict(idx=w["idx"], rule=w["rule"], used=w["used"],
                                            expired=w["expired"]) for w in waivers],
                              notes=notes),
                         ensure_ascii=False))
    else:
        mode = "增量（基线对比）" if baseline is not None else "全量"
        title = a.file if len(index) == 1 else f"{a.file}  （{len(index)} 个文件）"
        print(f"DEEDJS SITES · {mode} —— 源码契约   {title}{_entry_tag()}")
        print("-" * 88)
        print(f"取数 {len(sites)} 组 · 派生 {len(lets)} 个 · 判定 {len(rules)} 条"
              + (f" · 豁免 {len([w for w in waivers if not w['expired']])} 条" if waivers else ""))
        print("-" * 88)
        for r in rows:
            if r["status"] == "BAD":
                print(f"  BAD   {r.get('site', '?'):<18} （取数失败：{r['why']}）")
            elif r["kind"] == "each":
                places = r["places"]
                vals = r["value"]
                cnt = {}
                for v in vals:
                    cnt[v] = cnt.get(v, 0) + 1
                ds = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))
                shown = ", ".join(f"{d:g}×{c}" for d, c in ds[:8])
                more = f" …共 {len(ds)} 种" if len(ds) > 8 else ""
                uniq = "" if len(ds) == 1 else "  ← 多值"
                tags = []
                for st, lab in (("new", "新增"), ("inherit", "存量"), ("waived", "豁免")):
                    n = len([p for p in places if p["state"] == st])
                    if n and not (st == "new" and baseline is None):
                        tags.append(f"{lab} {n}")
                print(f"  {r['site']:<18} {len(places):>5} 处  值分布 {shown}{more}{uniq}"
                      + (f"   [{' · '.join(tags)}]" if tags else ""))
                limit = getattr(a, "list", 0) or 0
                if limit:
                    for p in places[:limit]:
                        print(f"    {'':<16} {p['v']:g} @ {p['at']}"
                              + (f"   ({p['why']})" if p["state"] == "waived"
                                 else (f"   ({p['state']})" if p["state"] != "new" else "")))
                    if len(places) > limit:
                        print(f"    {'':<16} …还有 {len(places) - limit} 处")
            else:
                print(f"  {r['site']:<18} = {r['value']:<10.6g}  ← {r['at']}")
        for l in lets:
            v = env[l["name"]]
            print(f"  let {l['name']:<14} = {(f'{v:.6g}' if isinstance(v, float) else v)}  ← {l['expr']}")
        print("-" * 88)
        for v in verdicts:
            if v.get("skip"):
                print(f"  SKIP {v['expr'][:66]}   （{v.get('why')}）")
                continue
            mark = "OK  " if v["ok"] else ("N/A " if v["ok"] is None else "FAIL")
            extra = ""
            if v["ok"] is None:
                extra = f"   （前提缺失：{v.get('why')}）"
            elif v["kind"] == "agree":
                if v.get("only_a") or v.get("only_b"):
                    seg = []
                    if v["only_a"]:
                        seg.append(f"{v['a']} 独有 " + ", ".join(f"{x:g}" for x in v["only_a"][:6]))
                    if v["only_b"]:
                        seg.append(f"{v['b']} 独有 " + ", ".join(f"{x:g}" for x in v["only_b"][:6]))
                    extra = "   （" + "；".join(seg) + "）"
                    if v["witness"]:
                        extra += f"  反例 {v['witness'][0]}={v['witness'][1]:g} @ {v['witness'][2]}"
                else:
                    # 有存量断裂时不能说「口径一致」——那是在撒谎，读日志的人会以为没事。
                    if v.get("held"):
                        extra = "   （无新增断裂）"
                    else:
                        extra = f"   （两侧口径一致，共 {v.get('points', 0)} 处取值）"
                if v.get("waived"):
                    extra += f"  另 {v['waived']} 处已按值豁免"
            elif v["kind"] in ("forall", "forall_each"):
                extra = f"   （扫 {v['points']} 处"
                if v.get("held"):
                    extra += f"，另 {v['held']} 处存量/豁免已放行"
                extra += "）"
                if v["witness"]:
                    w = v["witness"]
                    extra += f"  反例 {w[0]}={w[1]:.4g}" + (f" @ {w[2]}" if len(w) > 2 and w[2] else "")
            print(f"  {mark} {v['expr'][:66]}{extra}")
        for w in waivers:
            if not w["expired"] and w["used"] == 0:
                if w.get("value") is not None and not any(r["kind"] == "agree" for r in rules):
                    # 值级豁免属于带 agree 规则的那份 spec，这份 spec 里根本用不到——不是僵尸
                    continue
                notes.append(f"豁免#{w['idx']}（{w['rule']}）没有命中任何取数——可能已修好，建议删掉这条")
        for n in notes:
            print(f"  NOTE {n}")
        print("-" * 88)

    fails = [v for v in verdicts if v["ok"] is False]
    skips = [v for v in verdicts if v.get("skip")]
    n_waived = sum(len([p for p in r["places"] if p["state"] == "waived"])
                   for r in rows if r.get("places"))
    n_inherit = sum(len([p for p in r["places"] if p["state"] == "inherit"])
                    for r in rows if r.get("places"))
    if getattr(a, "write_base", None):
        print(f"SITES: BASE 已记录 {sum(len(v) for v in all_points.values())} 个命中点"
              + (f"；当前仍有 {len(fails)} 条判定不成立（已随基线接受，后续新增才会红）" if fails else ""))
        return 0
    if fails or bad:
        print(f"SITES: FAIL  {len(fails)}/{len(verdicts)} 条不成立"
              + (f"，另有 {bad} 处取数失败" if bad else "")
              + (f"；已放行 豁免 {n_waived} 处 / 存量 {n_inherit} 处" if (n_waived or n_inherit) else ""))
        return 1
    tail = []
    if n_waived:
        tail.append(f"豁免 {n_waived} 处")
    if n_inherit:
        tail.append(f"存量 {n_inherit} 处（基线内，未计入）")
    if skips:
        tail.append(f"SKIP {len(skips)} 条")
    print(f"SITES: PASS  {len(verdicts) - len(skips)} 条成立" + (f"，{'，'.join(tail)}" if tail else ""))
    return 0


# ---------------------------------------------------------------- 自举：deed init
#
# 为什么要有这个，而不是「每接一个项目就手写一份 spec」：
# 手写 spec 的成本是线性的——每来一个新仓库都要人从零读代码定规则，项目越多越做不完。
# 要压下去的是**接入成本**，不是每个项目的规则本身。
#
# init 干的事：扫一遍仓库，把「已经存在且有明确多数派」的口径提炼成候选规则，
# 同时把当前全部命中登记成豁免（于是接入那一刻就是绿的），人只做取舍：
# 认可的口径 → 删掉对应豁免，门禁从此开始真的拦；
# 不认可的口径 → 改判据或改代码。
#
# 一条诚实纪律：候选是猜的，必须人工过一遍。输出里四处写明这一点，不许让人误当契约。

DETECTORS = [
    dict(name="scale_plain",
         title="小数位缩放（setScale 的字面位数）",
         rx=re.compile(r"setScale\(\s*(\d+)\s*[),]"),
         hint="金额/费率的口径必须全仓一致；多数派之外的每一处都该有理由",
         # 写侧按 2 位存、读侧按 3 位展示：编译得过、单测各测各的也过，
         # 但报表上会多出一位永远为 0 的小数——这类"看着都对、并排就错"的正是 agree 的目标。
         pair=dict(a=re.compile(r"setScale\(\s*(\w+)\s*[),]"),
                   b=re.compile(r"toFixed\(\s*(\w+)\s*\)"),
                   aname="scale_write", bname="scale_read")),
    dict(name="unit_div",
         title="单位换算的乘除常量（/100 · /1000 · *10000 之类）",
         rx=re.compile(r"[/*]\s*(100|1000|10000|1000000)\b"),
         hint="同一字段被两种除数换算过就是差 100 倍的经典事故"),
    dict(name="page_limit",
         title="分页/批量上限的字面量或常量",
         rx=re.compile(r"(?:[Pp]ageSize|[Pp]age_size|[Ll]imit|[Mm]axResults|[Bb]atchSize|[Bb]atch_size)\w*\s*(?:[=:]|\()\s*(\d+|[A-Z][A-Z0-9_]{1,})"),
         hint="同类上限多种取值里，通常有一两个是笔误",
         # 这一组还能顺手做跨文件配对：接口承诺了一页多少，DAO 真的取多少。
         # 「承诺 20、取 100」是不会报错的 bug，只有把两处并排看才暴露。
         pair=dict(a=re.compile(r"(?:[Pp]ageSize|[Pp]age_size)\w*\s*(?:[=:]|\()\s*(\d+|[A-Z][A-Z0-9_]{1,})"),
                   b=re.compile(r"(?:[Ll]imit|[Mm]axResults|[Bb]atchSize|[Bb]atch_size)\w*\s*(?:[=:]|\()\s*(\d+|[A-Z][A-Z0-9_]{1,})"),
                   aname="page_write", bname="page_read")),
    dict(name="timeout_ms",
         title="超时 / 间隔的毫秒字面量或常量",
         rx=re.compile(r"(?:timeout|Timeout|interval|Interval)\w*\s*(?:[=:]|\()\s*(\d+|[A-Z][A-Z0-9_]{1,})"),
         hint="秒与毫秒混用是最常见的线上事故来源",
         # 命名带秒的一侧乘 1000 再比：`timeout: 3000` 与 `timeoutSeconds: 3` 本来是一回事，
         # 不换算就会把每一个正确写法都报成断裂。
         pair=dict(a=re.compile(r"(?:timeoutMs|timeout_ms|TimeoutMs|timeoutMillis)\w*\s*(?:[=:]|\()\s*(\w+)"),
                   b=re.compile(r"(?:timeoutSec|timeout_sec|timeoutSeconds|TimeoutSeconds)\w*\s*(?:[=:]|\()\s*(\w+)"),
                   aname="timeout_millis", bname="timeout_secs", bfactor=1000.0)),
]


def _scan_pat(src, index, rx, factor=None, consts=None):
    f = factor or 1.0
    hits = []
    for h in rx.finditer(src):
        rel, s = locate(index, h.start())
        ln = src[s:h.start()].count("\n") + 1
        raw = (h.group(1) or "").strip()
        v = resolve_number(raw, consts)
        hits.append(dict(v=(v * f) if v is not None else None, raw=raw,
                         via=("const" if (v is not None and not _is_num(raw)) else "literal"),
                         rel=rel, line=ln, at=f"{rel}:{ln}", text=_line_text(src, h.start())))
    return hits


def _is_num(text):
    try:
        float(text)
        return True
    except ValueError:
        return False


def _scan_detector(src, index, det, consts=None):
    return _scan_pat(src, index, det["rx"], consts=consts)


def cmd_init(a):
    src, index = load_tree(a.file, getattr(a, "include", None) or None)
    if not index:
        print(f"deedjs: {a.file} 下没有可扫的源码（扩展名白名单见 CODE_EXT）")
        return 1

    min_hits = getattr(a, "min_hits", 3) or 3
    # 常量表：`limit(PAGE_SIZE)` 这种写法只有在认得常量之后才算得上口径。
    # 取不到数的命中不丢进"分布"，而是单独计数——它们不是"某个值"，是"还不知道是什么"。
    consts, const_conflicts = load_consts(src)
    seen_un = {}

    def _usable(hs):
        ok = []
        for h in hs:
            if h["v"] is None:
                # 同一个位置会被多个探测器各扫到一次（page_limit 与 page_read 都会命中），
                # 报告里按位置去重，否则读者会以为有那么多处。
                seen_un[(h["at"], h["raw"])] = h
            else:
                ok.append(h)
        return ok

    from_const = 0
    groups = []
    for det in DETECTORS:
        hits = _usable(_scan_detector(src, index, det, consts))
        from_const += sum(1 for h in hits if h.get("via") == "const")
        if len(hits) >= min_hits:
            cnt = {}
            for h in hits:
                cnt[h["v"]] = cnt.get(h["v"], 0) + 1
            ranked = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))
            mode, mode_n = ranked[0]
            groups.append(dict(det=det, hits=hits, dist=ranked, mode=mode,
                               share=mode_n / len(hits)))

    # 跨文件配对候选：只有两侧都真的取到值才生成 agree，
    # 否则生成出来的规则第一跑就是「命中 0 处」，等于给用户埋一个假的失败。
    # 放在 groups 判断之前：配对本身就是一条候选，不依赖单点规则提不提得出来。
    pairs = []
    for det in DETECTORS:
        pr = det.get("pair")
        if not pr:
            continue
        ha = _usable(_scan_pat(src, index, pr["a"], pr.get("afactor"), consts))
        hb = _usable(_scan_pat(src, index, pr["b"], pr.get("bfactor"), consts))
        if not ha or not hb:
            continue
        if len(ha) + len(hb) < min_hits:
            continue
        va = {h["v"] for h in ha}
        vb = {h["v"] for h in hb}
        pairs.append(dict(det=det, pr=pr, ha=ha, hb=hb,
                          only_a=sorted(va - vb), only_b=sorted(vb - va)))

    unresolved = sorted(seen_un.values(), key=lambda h: (h["at"], h["raw"]))

    if not groups and not pairs:
        if unresolved:
            # 提不出规则的原因往往不是"没有口径"，而是"口径全是常量引用，而常量还不认识"。
            # 这句话必须说清楚，否则用户会以为这份代码没东西可查。
            print(f"deedjs: 命中 {len(unresolved)} 处，但一处都取不到数"
                  f"（捕获组是名字，既不是字面量，也不在常量表里）：")
            for h in unresolved[:8]:
                print(f"        {h['at']}  {h['raw'][:40]}")
            if const_conflicts:
                print(f"deedjs: 常量冲突 {len(const_conflicts)} 个名字在同一仓库里被定义成不同值，一律不解析："
                      + "、".join(const_conflicts[:6]))
            print("        先把这些常量定义补进仓库，或让 spec 直接取字面量——不乱猜数字，猜错比不猜更危险。")
            return 1
        print(f"deedjs: 一份候选规则都提不出来——{a.file} 里没有出现足够多的同类字面量。")
        print("        这说明要么这份代码没有这类口径，要么口径藏在别处（常量引用已经认得，见上一条）。")
        return 1

    out_dir = getattr(a, "out_dir", None) or "."
    os.makedirs(out_dir, exist_ok=True)
    spec_path = os.path.join(out_dir, "deed.init.deedn")
    waive_path = os.path.join(out_dir, "deed.init.waivers.json")
    md_path = os.path.join(out_dir, "deed.init.md")

    until = (datetime.date.today() + datetime.timedelta(days=getattr(a, "until_days", 90) or 90)).isoformat()

    # ---- 候选 spec：判据取「多数派」，偏离多数派的命中全部由豁免兜住
    spec_lines = [
        f"# 由 deed init 从源码提炼，生成于 {datetime.datetime.now().isoformat(timespec='seconds')}",
        f"# 扫描对象：{a.file}（{len(index)} 个文件）",
        "#",
        "# 这是【候选】，不是契约。四条纪律：",
        "#   1. 判据取的是「多数派」，多数派不等于正确口径，必须人工确认（看 deed.init.md 的分布）",
        "#   2. 偏离多数派的存量命中已全部登记在 deed.init.waivers.json，所以现在跑是绿的",
        "#   3. 确认某条口径后，把该规则对应的豁免条目删掉——门禁从那一刻开始真的拦新增",
        "#   4. 不接受的口径直接改判据；规则完全不适用就整条删掉，不要留一条永远绿的规则空转",
        "",
    ]
    for g in groups:
        name, mode = g["det"]["name"], g["mode"]
        spec_lines.append(f"# {g['det']['title']}")
        spec_lines.append(f"#   {g['det']['hint']}")
        spec_lines.append(f"each {name} : {g['det']['rx'].pattern}")
        spec_lines.append(f"forall v in @{name} : v == {mode:g}")
        spec_lines.append("")
    for p in pairs:
        an, bn = p["pr"]["aname"], p["pr"]["bname"]
        spec_lines.append("# 跨文件配对候选：写侧（接口承诺）与读侧（真去取的条数）必须同口径")
        spec_lines.append("#   两侧独有的值已登记为值级豁免；确认哪一侧该改，就把对应豁免删掉")
        spec_lines.append(f"each {an} : {p['pr']['a'].pattern}")
        # 有换算的就把后缀写进 spec：init 交出去的 spec 必须能自己跑绿，
        # 否则用户第一次跑就是红的，而红的原因只是"生成器忘了写换算"。
        btail = f" => {p['pr']['bfactor']:g}" if p["pr"].get("bfactor") else ""
        spec_lines.append(f"each {bn} : {p['pr']['b'].pattern}{btail}")
        spec_lines.append(f"agree {an} {bn}")
        spec_lines.append("")
    spec_text = "\n".join(spec_lines)
    open(spec_path, "w", encoding="utf-8").write(spec_text)

    # ---- 豁免：把「偏离多数派」的每一处都登记下来，接入即绿
    waivers = []
    for g in groups:
        for h in g["hits"]:
            if h["v"] == g["mode"]:
                continue
            waivers.append(dict(rule=g["det"]["name"], file=h["rel"],
                                match=h["text"][:120],
                                reason=f"deed init 自动登记：偏离多数派 {g['mode']:g}（{h['v']:g} @ {h['at']}）",
                                until=until))
    # 配对断裂：按「值」登记（side + value），因为 agree 的违约单元是值不是行
    for p in pairs:
        an, bn = p["pr"]["aname"], p["pr"]["bname"]
        rule = f"agree {an} {bn}"
        for side, vals, side_hits in (("A", p["only_a"], p["ha"]), ("B", p["only_b"], p["hb"])):
            for v in vals:
                at = next((h["at"] for h in side_hits if h["v"] == v), "?")
                waivers.append(dict(rule=rule, side=side, value=v,
                                    reason=f"deed init 自动登记：跨文件配对 {an}/{bn} 的 {side} 侧独有值 {v:g}（@ {at}）",
                                    until=until))
    open(waive_path, "w", encoding="utf-8").write(
        json.dumps(dict(version=1, waivers=waivers), ensure_ascii=False, indent=1) + "\n")

    # ---- 报告：分布 + 每条规则该怎么做 + 下一步命令
    md = [f"# deed init 报告：{a.file}", "",
          f"扫描 {len(index)} 个文件，提炼出 {len(groups)} 组候选规则。",
          f"判定口径 = 每组出现最多的那个值；偏离它的 {len(waivers)} 处已登记为待还债务（{until} 到期）。", ""]
    if from_const:
        md.append(f"其中 **{from_const}** 处命中的是常量名（如 `limit(PAGE_SIZE)`），"
                  f"已按定义处的字面值解析后计入（常量表 {len(consts)} 条）。")
    if unresolved:
        md.append("")
        md.append(f"另有 **{len(unresolved)}** 处取不到数：捕获组是名字，但它既不是字面量、也不在常量表里。"
                  f"这些**没有**被算进任何分布——把一个看不懂的值塞进分布，比漏掉它更危险：")
        md.append("")
        md.append("| 位置 | 取到的名字 |")
        md.append("|---|---|")
        for h in unresolved[:12]:
            md.append(f"| `{h['at']}` | `{h['raw'][:40]}` |")
        md.append("")
        md.append("> 这几处就是自检为什么没绿的原因（spec 跑起来会报「捕获组既不是数字也不是已知常量」）。"
                  "**先解决它们再删豁免**：把常量定义补进仓库，或在 spec 的正则里改成直接取字面量。")
    if const_conflicts:
        md.append(f"常量表里有 {len(const_conflicts)} 个名字在同一仓库里被定义成不同的值（"
                  + "、".join(f"`{c}`" for c in const_conflicts[:8])
                  + "），这些名字**一律不解析**：两个值互相矛盾时，挑哪个都会让后面所有判定站不住脚。")
        md.append("")
    for g in groups:
        det, hits, dist, mode, share = g["det"], g["hits"], g["dist"], g["mode"], g["share"]
        md.append(f"## {det['name']} —— {det['title']}")
        md.append("")
        md.append(f"- 命中 **{len(hits)}** 处，多数派 `{mode:g}`（{dist[0][1]} 处，{share:.0%}）")
        md.append(f"- 值分布：" + "、".join(f"`{v:g}`×{c}" for v, c in dist[:10])
                  + (f" …共 {len(dist)} 种" if len(dist) > 10 else ""))
        md.append(f"- 口径提示：{det['hint']}")
        if share >= 0.9:
            md.append(f"- 判断：口径高度统一（{share:.0%}），偏离的那几处**大概率是笔误**，优先改代码而不是改判据")
        elif share >= 0.5:
            md.append(f"- 判断：多数派只占 {share:.0%}，说明这里本来就有多种口径——**先搞清楚哪些是业务差异、哪些是笔误**，再决定判据")
        else:
            md.append(f"- 判断：没有任何口径占多数（最高 {share:.0%}）——这条规则现在接进门禁只会制造噪音，建议只做观察（WATCH）")
        md.append("")
        md.append("偏离多数派的位置（前 12 处）：")
        md.append("")
        md.append("| 值 | 位置 |")
        md.append("|---|---|")
        for h in [x for x in hits if x["v"] != mode][:12]:
            md.append(f"| `{h['v']:g}` | `{h['at']}` |")
        md.append("")
    if pairs:
        md.append("## 跨文件配对候选（agree）")
        md.append("")
        md.append("写侧与读侧各自的口径集合不一致时，是**不会报错的 bug**：接口承诺一页 20 条，DAO 真去捞 100 条，")
        md.append("编译过、单测各测各的也过。下面每组的两侧独有值都已登记成值级豁免，所以现在是绿的。")
        md.append("")
        for p in pairs:
            an, bn = p["pr"]["aname"], p["pr"]["bname"]
            left = ("写侧独有 " + "、".join(f"`{v:g}`" for v in p["only_a"][:6])) if p["only_a"] else "写侧无独有值"
            right = ("读侧独有 " + "、".join(f"`{v:g}`" for v in p["only_b"][:6])) if p["only_b"] else "读侧无独有值"
            md.append(f"- `{an}`（{len(p['ha'])} 处）vs `{bn}`（{len(p['hb'])} 处）：{left}；{right}")
        md.append("")
    md += ["## 下一步（三条命令）", "",
           "```powershell",
           f"# ① 现在就能跑：候选 spec + 全量豁免，应当 exit 0（接入即绿）",
           f"python deedjs.py sites --file {a.file} --spec {spec_path} --waive {waive_path}",
           f"# ② 确认口径后，录基线；此后只拦新增",
           f"python deedjs.py sites --file {a.file} --spec {spec_path} --write-base deed.base.json",
           f"python deedjs.py sites --file {a.file} --spec {spec_path} --base deed.base.json",
           "```", "",
           "> 记住：`deed.init.deedn` 是候选。删豁免之前，先看清报告里每一组的多数派占比——",
           "> 占比低的组，说明「统一口径」这件事本身还没被决定，别急着用它卡人。"]
    open(md_path, "w", encoding="utf-8").write("\n".join(md) + "\n")

    # ---- 打印 + 自检：立刻用生成的 spec+waivers 跑一遍，必须绿
    print(f"DEED INIT —— 从源码提炼候选契约   {a.file}  （{len(index)} 个文件）")
    print("-" * 88)
    for g in groups:
        det, dist, mode, share = g["det"], g["dist"], g["mode"], g["share"]
        shown = "、".join(f"{v:g}×{c}" for v, c in dist[:6])
        more = f" …共 {len(dist)} 种" if len(dist) > 6 else ""
        print(f"  {det['name']:<14} {len(g['hits']):>5} 处  多数派 {mode:g}（{share:.0%}）  {shown}{more}")
    for p in pairs:
        an, bn = p["pr"]["aname"], p["pr"]["bname"]
        print(f"  agree {an}/{bn:<10} {len(p['ha'])} vs {len(p['hb'])} 处  独有 写{len(p['only_a'])} / 读{len(p['only_b'])}")
    if from_const:
        print(f"  常量解析        {from_const} 处命中的是常量名，已按定义值计入（常量表 {len(consts)} 条）")
    if unresolved:
        print(f"  取不到数        {len(unresolved)} 处（名字既不是字面量也不在常量表里）")
        for h in unresolved[:5]:
            print(f"                  {h['at']}  {h['raw'][:40]}")
    if const_conflicts:
        print(f"  常量冲突        {len(const_conflicts)} 个名字被定义成不同值，一律不解析："
              + "、".join(const_conflicts[:6]))
    print("-" * 88)
    print(f"  产出：{spec_path}")
    print(f"        {waive_path}   （{len(waivers)} 条豁免，{until} 到期）")
    print(f"        {md_path}")
    print("-" * 88)

    check = subprocess.run([sys.executable, os.path.abspath(__file__), "sites",
                            "--file", a.file, "--spec", spec_path, "--waive", waive_path],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    ok = check.returncode == 0
    tail = [l for l in (check.stdout or "").splitlines() if l.startswith("SITES:")]
    if ok:
        verdict = "PASS（接入即绿）"
    elif unresolved:
        # 这不是生成器的 bug，是代码里确实有 init 看不懂的常量引用：
        # 说成"请报 issue"会把人支到错的方向去。
        verdict = f"FAIL（{len(unresolved)} 处取不到数——先把这些常量补清楚，见 md）"
    elif const_conflicts:
        verdict = f"FAIL（{len(const_conflicts)} 个常量名字冲突，先统一命名，见 md）"
    else:
        verdict = "FAIL（生成的候选自相矛盾，请报 issue）"
    print(f"  自检：候选 spec + 豁免 → {verdict}"
          + (f"   {tail[-1]}" if tail else ""))
    if not ok:
        print(check.stdout[-800:] if check.stdout else (check.stderr or "")[-800:])
    print("-" * 88)
    print("  下一步：读 deed.init.md 逐条确认口径；确认一条就删掉它对应的豁免，门禁从那一刻开始拦新增。")
    return 0 if ok else 1


# ---------------------------------------------------------------- 子命令

def cmd_scan(a):
    src = load_script(a.file)
    alls = decls_all(src)
    ds = [d for d in alls if d["reachable"]]
    hit = [d for d in ds if contracts_of(d)[1] or contracts_of(d)[0]]
    # 不采样的三类：na（本来就不该验）、unreach（真缺口）。分开说，不混成一个数。
    na = [d for d in alls if d["na"]]
    gap = [d for d in alls if not d["reachable"] and not d["na"]]
    if getattr(a, "json", False):
        funcs = []
        for d in alls:
            req, ens, types = contracts_of(d)
            funcs.append(
                dict(
                    name=d["name"],
                    module=os.path.basename(a.file),
                    file=os.path.basename(a.file),
                    line=src[: d["start"]].count("\n") + 1,
                    end=src[: d["end"]].count("\n") + 1,
                    kind=d["kind"],
                    params=d["params"],
                    types=types,
                    requires=req,
                    ensures=ens,
                    reachable=d["reachable"],
                    unreach=d["unreach"],
                    na=d["na"],
                )
            )
        print(json.dumps({"root": a.file, "functions": funcs}, ensure_ascii=False))
        return
    print(f"DEEDJS TRUST REPORT   {os.path.basename(a.file)}")
    print(f"{len(alls)} 个 def（顶层函数 / 类方法 / 顶层箭头）· 可抽样 {len(ds)} · "
          f"其中 {len(hit)} 个挂了契约")
    print("-" * 78)
    for d in sorted(hit, key=lambda x: x["name"]):
        req, ens, _ = contracts_of(d)
        print(f"  {d['name']:<24} 契约 {len(req)}需/{len(ens)}诺   参数 {', '.join(d['params']) or '-'}")
    if not hit:
        print("  （这个文件里没有任何 @requires/@ensures，全部是 assumed）")
    print("-" * 78)
    if na:
        print(f"本来就不该验：{len(na)} 个（getter/setter、constructor）——不算缺口，不进口径")
    if gap:
        print(f"够不着：{len(gap)} 个（写了契约也不会被验）")
        for d in gap:
            print(f"  UNREACH {d['name']} —— {d['unreach']}")
    print(f"未挂契约：{len(ds) - len(hit)} 个（assumed，只在可抽样的那部分里数）")


def cmd_fuzz(a):
    src = load_script(a.file)
    alls = decls_all(src)
    ds = [d for d in alls if d["reachable"]]
    # 够不着却写了契约的：不许静默跳过。这里点名、并让整次运行判红——
    # 与 deedpy 的 UNREACH 同一条规矩：契约写在抽不到的地方，就不算验过。
    blocked = [d for d in alls if not d["reachable"] and not d["na"] and contracts_of(d)[1]]
    for d in blocked:
        print(f"UNREACH {d['name']} —— {d['unreach']}"
              f"（{len(contracts_of(d)[1])} 条 @ensures 抽不到，不参与判定）")
    harness = build_harness(src, ds, a.samples)
    tmp = a.out or os.path.join(os.path.dirname(os.path.abspath(a.file)), ".deedjs_harness.js")
    open(tmp, "w", encoding="utf-8").write(harness)
    print(f"deedjs: 驱动已生成 {tmp}（{a.samples} 次抽样/函数）")
    r = subprocess.run(["node", tmp], capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    print(out.strip())
    if "VIOLATIONS 0" in out:
        # 零违约还得问一句「真的跑过吗」：requires 窄到抽样进不去时，
        # 驱动打的是 `RUN 0 SAMPLES, VIOLATIONS 0` —— 和「跑完了没问题」逐字相同，
        # 但一个样本都没执行。Python 侧（deedpy）与 Rust 侧（silence_guard）都判这种情况为「没验」，
        # JS 侧此前是绿的，这里补上。
        empty = [n for n, c in re.findall(r"^COUNT (\S+) (\d+)$", out, re.M) if int(c) == 0]
        if empty:
            print(f"deedjs: {len(empty)} 个函数一次有效样本都没跑（requires 太窄或抽样空间覆盖不到）："
                  + "、".join(empty[:6]))
            print("        这不是「通过」，是「没验」——放宽 @param 的类型，或改用 range 抽样。")
            return 1
    if "VIOLATIONS 0" in out and blocked:
        print(f"deedjs: {len(blocked)} 个 def 够不着却挂了契约 —— 它们的 @ensures 一条也没验，本次不算通过")
        return 1
    return 0 if "VIOLATIONS 0" in out else 1


def cmd_extract(a):
    src = load_script(a.file)
    names = [n.strip() for n in a.names.split(",") if n.strip()]
    # extract 与 mutate 同一条边界：只切顶层 function（理由见 cmd_mutate）
    ds = {d["name"]: d for d in decls(src) if d["kind"] == "function"}
    missing = [n for n in names if n not in ds]
    if missing:
        print("找不到：" + ", ".join(missing))
        return 2
    side = load_deedc(a.contracts) if getattr(a, "contracts", None) else {}
    parts = []
    for n in names:
        ann = side.get(n, [])
        body = src[ds[n]["start"]:ds[n]["end"]]
        parts.append(("\n".join(ann) + "\n" if ann else "") + body)
    out = a.out or "extracted.js"
    open(out, "w", encoding="utf-8").write("\n\n".join(parts) + "\n")
    print(f"deedjs: 抽出 {len(names)} 个函数 -> {out}（{sum(len(p.splitlines()) for p in parts)} 行）")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Deed 的最小 JS 后端")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "fuzz", "extract", "mutate", "sites", "init"):
        p = sub.add_parser(name)
        p.add_argument("--file", required=True)
        if name == "init":
            p.add_argument("--out-dir", dest="out_dir", default=".",
                           help="候选 spec / 豁免清单 / 报告落在哪个目录（默认当前目录）")
            p.add_argument("--min-hits", type=int, default=3, dest="min_hits",
                           help="一组至少命中多少处才值得提炼成规则（默认 3）")
            p.add_argument("--until-days", type=int, default=90, dest="until_days",
                           help="自动登记的豁免多少天后到期（默认 90）")
            p.add_argument("--include", action="append",
                           help="只扫描路径里包含该片段的文件，可多次给")
        if name == "fuzz":
            p.add_argument("--samples", type=int, default=20000)
            p.add_argument("--out")
        if name in ("scan", "fuzz"):
            p.add_argument("--json", action="store_true")
        if name == "mutate":
            p.add_argument("--json", action="store_true")
            p.add_argument("--samples", type=int, default=4000)
            p.add_argument("--names")
            p.add_argument("--max-mutants", type=int, default=24)
        if name == "extract":
            p.add_argument("--names", required=True)
            p.add_argument("--out")
            p.add_argument("--contracts")
        if name == "sites":
            # --file 也可以给目录：Java/Go 这类仓库，一条性质往往要横跨几万个文件才算数
            p.add_argument("--spec", required=True)
            p.add_argument("--include", action="append",
                           help="只扫描路径里包含该片段的文件，可多次给（如 --include mall-order）")
            p.add_argument("--list", type=int, default=0, metavar="N",
                           help="每个集合额外列出前 N 个命中位置（文件:行），便于直接去改")
            p.add_argument("--waive", metavar="JSON",
                           help="豁免清单：把存量违规登记成「已知、到期要还」，它不再算红")
            p.add_argument("--base", metavar="JSON",
                           help="基线快照：只对基线里没有的新命中判红（老债不吵）")
            p.add_argument("--write-base", metavar="JSON", dest="write_base",
                           help="把当前全部命中点录成基线（首次接入用），退出码 0")
            p.add_argument("--json", action="store_true")
    a = ap.parse_args()
    return {"scan": cmd_scan, "fuzz": cmd_fuzz, "extract": cmd_extract,
            "mutate": cmd_mutate, "sites": cmd_sites, "init": cmd_init}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main() or 0)
