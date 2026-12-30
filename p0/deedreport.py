#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deedreport.py —— 项目级信任表：把 Rust 与 JS 两条后端的结果合成一张表。

    python deedreport.py --rust tankdemo --rust demo --js js/game_pure.js
    python deedreport.py --rust tankdemo --js js/game_pure.js --deep --md TRUST.md --json trust.json

为什么需要它：deed 的两条后端各自只会说"我这一摊"，而 Deed 的北极星是
"每个 PR 上挂一张信任表"——那张表必须是整个系统一张，不是每语言一张。

零依赖，只调 deed.exe 与 deedjs.py，然后合并它们的 JSON。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
def _deed_exe():
    """deed 可执行文件：DEED_EXE 覆盖 > target/release > target/debug。

    以前这里写死 `target/debug/deed.exe`——既假定 Windows 后缀，又假定只编过 debug。
    Linux/CI 上两者都不成立（`cargo build --release` 只产出 `target/release/deed`），
    于是信任表那一关在 CI 里必然崩在 FileNotFoundError。
    """
    p = os.environ.get("DEED_EXE")
    if p and os.path.exists(p):
        return p
    name = "deed.exe" if os.name == "nt" else "deed"
    for prof in ("release", "debug"):
        c = os.path.join(HERE, "target", prof, name)
        if os.path.exists(c):
            return c
    return os.path.join(HERE, "target", "debug", name)

DEED_EXE = _deed_exe()
DEEDJS = os.path.join(HERE, "deedjs.py")
DEEDPY = os.path.join(HERE, "deedpy.py")
def _cargo_bin():
    """工具链目录：DEED_CARGO_BIN > PATH 上的 cargo > ~/.cargo/bin。返回目录或空串。"""
    p = os.environ.get("DEED_CARGO_BIN")
    if p and os.path.isdir(p):
        return p
    w = shutil.which("cargo")
    if w:
        return os.path.dirname(w)
    home = os.path.join(os.path.expanduser("~"), ".cargo", "bin")
    return home if os.path.isdir(home) else ""


CARGO_BIN = _cargo_bin()


def _resolve(p):
    """相对路径按**调用时的 cwd** 解析成绝对路径，再交给子进程。

    以前 rust 层写死 cwd=HERE（=p0/），js 层却继承调用者 cwd：
    同一份参数 `--rust p0/tankdemo --js p0/js/game_pure.js` 里，前者要对、后者要错，
    只能二选一。改成两边都先决胜成绝对路径，`deedreport` 就从哪个目录调都一样。
    """
    return p if os.path.isabs(p) else os.path.abspath(p)

RANK = {"proved": 0, "tested": 1, "assumed": 2, "unproven": 3}
BAD = "unproven"


def run(cmd, **kw):
    env = dict(os.environ)
    if os.path.isdir(CARGO_BIN):
        env["PATH"] = CARGO_BIN + os.pathsep + env.get("PATH", "")
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, **kw)


# ---------------------------------------------------------------- Rust 层

def rust_layer(crate, deep, base=None):
    """返回 (layer_name, [fn dict]) —— 复用 deed 自己的 JSON，不重复实现扫描。

    base 非空时改走 `deed diff`：只算 git 波及的可达子图（增量模式）。
    """
    crate = _resolve(crate)
    if base:
        cmd = [DEED_EXE, "diff", "--crate", crate, "--base", base, "--json"]
    else:
        cmd = [DEED_EXE, "gate" if deep else "scan", "--crate", crate, "--json"]
    r = run(cmd)
    out = (r.stdout or "").strip()
    if not out.startswith("{"):
        raise SystemExit(f"deedreport: {crate} 取不到 JSON（deed.exe 在吗？先 cargo build）\n{out[:400]}")
    data = json.loads(out)
    fns = []
    for f in data["functions"]:
        fns.append(dict(
            name=f["name"],
            module=f.get("module") or data["crate"],
            lang="rust",
            file=f["file"],
            line=f["line"],
            public=f.get("pub", False),
            requires=f.get("requires", 0),
            ensures=f.get("ensures", 0),
            status=f["effective"],
            reason=f.get("reason", ""),
            # Rust 侧从 2026-12-26 起也带这两项（`&self` / async / unsafe 判够不着）。
            # 缺字段时不能默认 True：那会把「没报」说成「可达」，正是这张表最怕的假绿。
            reachable=f.get("reachable"),
            unreach=f.get("unreach") or None,
            na=False,
        ))
    return f"{data['crate']} (Rust)", fns


# ---------------------------------------------------------------- JS 层

def git_hunks(base, path):
    """git diff -U0 拿到 path 在 base..工作区之间被改到的行段 [(起,止)]。"""
    r = run(["git", "diff", "-U0", base, "--", path], cwd=HERE)
    if r.returncode != 0:
        return None
    ranges = []
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("@@"):
            plus = ln.split("+")[1].split("@@")[0].strip()
            parts = plus.split(",")
            s = int(parts[0]) if parts[0] else 0
            n = int(parts[1]) if len(parts) > 1 else 1
            if s > 0:
                ranges.append((s, s + max(n, 1) - 1))
    return ranges


def js_layer(path, deep, samples, ranges=None):
    path = _resolve(path)
    r = run([sys.executable, DEEDJS, "scan", "--file", path, "--json"])
    out = (r.stdout or "").strip()
    if not out.startswith("{"):
        raise SystemExit(f"deedreport: {path} 取不到 JSON\n{out[:400]}")
    data = json.loads(out)

    viol = {}
    if deep:
        f = run([sys.executable, DEEDJS, "fuzz", "--file", path, "--samples", str(samples)])
        for ln in (f.stdout or "").splitlines():
            if ln.startswith("VIOLATION "):
                nm = ln[len("VIOLATION "):].split("(")[0].strip()
                viol.setdefault(nm, 0)
                viol[nm] += 1

    fns = []
    skipped = 0
    for f in data["functions"]:
        lo = f["line"]
        hi = f.get("end", lo)
        if ranges is not None and not any(lo <= b and hi >= a for a, b in ranges):
            skipped += 1
            continue
        has = bool(f["requires"] or f["ensures"])
        if not f.get("reachable", True):
            # 够不着却有契约：绝不能因为「--deep 时没报违约」就写成 tested——
            # 它压根没跑过。na 的那一类（getter/constructor）单说，免得被读成缺口。
            st = "assumed"
            why = ("不该验：" if f.get("na") else "够不着：") + (f.get("unreach") or "")
        elif not has:
            st, why = "assumed", "无契约"
        elif not deep:
            st, why = "assumed", "未跑抽样（加 --deep）"
        elif viol.get(f["name"]):
            st, why = "unproven", f"违约 {viol[f['name']]} 例"
        else:
            st, why = "tested", f"{samples} 次抽样未违约"
        fns.append(dict(
            name=f["name"], module=f["module"], lang="js", file=f["file"], line=f["line"],
            public=True, requires=len(f["requires"]), ensures=len(f["ensures"]),
            status=st, reason=why,
            # 三态与 deedpy 同名同义：2026-12-26 深夜起 deedjs 也认类方法与箭头函数，
            # 于是「可抽样 / 本来就不该验 / 真缺口」这三种必须能分开说，否则 JS 层
            # 会一边把 getter 算成缺口、一边把类方法藏起来。
            reachable=f.get("reachable", True), unreach=f.get("unreach"), na=bool(f.get("na")),
        ))
    name = f"{os.path.basename(path)} (JS)"
    if skipped:
        name += f" [增量: 跳过 {skipped}]"
    return name, fns


# ---------------------------------------------------------------- Python 层

def py_layer(path, deep, samples):
    """Python 层：走 deedpy 的目录模式 JSON。

    为什么只收目录、不收单文件：门禁的单位是仓库，不是文件。
    信任表如果只肯收单文件，真实仓库里那种「整个目录一条 @ensures 都没有」
    的局面就永远不出现在表上——而那恰恰是最该被看见的一行。
    """
    if not os.path.isdir(path):
        raise SystemExit(f"deedreport: --py 要的是目录（拿到 {path}）；单文件请直接 deedpy scan")
    r = run([sys.executable, DEEDPY, "scan", "--file", path, "--json"])
    out = (r.stdout or "").strip()
    if not out.startswith("{"):
        raise SystemExit(f"deedreport: {path} 取不到 Python 层 JSON（exit {r.returncode}）\n{out[:400]}")
    data = json.loads(out)
    mods = data.get("modules") or []
    broken = data.get("broken") or []
    # JSON 里连一个函数明细都没有，说明 deedpy 的输出契约变了——
    # 这时候绝不能安静地显示「0 个函数 / 无违约」，那比直接报错更危险。
    if mods and not any("fns" in m for m in mods):
        raise SystemExit("deedreport: deedpy 的 scan --json 没给 module.fns[]，Python 层无法计入信任表"
                         "（字段应为 name/line/requires/ensures）")

    viol, knack = {}, {}
    if deep:
        # 目录模式的 fuzz 是文本输出：任一模块红即整体 exit 1。
        # 两种红都要抓：VIOLATION（样本证伪）与 BROKEN（判定式自己跑不起来）。
        # 只抓前者的话，一个 NameError 的契约会被记成 tested——那是最坏的假绿。
        f = run([sys.executable, DEEDPY, "fuzz", "--file", path, "--samples", str(samples)])
        for ln in (f.stdout or "").splitlines():
            i = ln.find("VIOLATION ")
            if i >= 0:
                nm = ln[i + len("VIOLATION "):].split("(")[0].strip()
                if nm:
                    viol[nm] = viol.get(nm, 0) + 1
                continue
            i = ln.find("BROKEN ")
            if i >= 0:
                rest = ln[i + len("BROKEN "):].strip()
                nm = rest.split()[0] if rest else ""
                err = rest.split("->", 1)[1].strip() if "->" in rest else "判定式跑不起来"
                if nm:
                    knack[nm] = err

    fns = []
    for m in mods:
        for g in (m.get("fns") or []):
            has = bool(g.get("requires") or g.get("ensures"))
            if g.get("reachable") is False:
                # 够不着就没跑过：哪怕 --deep 也没报违约，也不能记成 tested（同 JS 层那条）
                st = "assumed"
                why = ("不该验：" if g.get("na") else "够不着：") + (g.get("unreach") or "")
            elif not has:
                st, why = "assumed", "无契约"
            elif not deep:
                st, why = "assumed", "未跑抽样（加 --deep）"
            elif knack.get(g["name"]):
                st, why = "unproven", f"判定式跑不起来：{knack[g['name']]}"
            elif viol.get(g["name"]):
                st, why = "unproven", f"违约 {viol[g['name']]} 例"
            else:
                st, why = "tested", f"{samples} 次抽样未违约"
            fns.append(dict(name=g["name"], module=m.get("file"), lang="py",
                            file=m.get("file"), line=g.get("line") or 0, public=True,
                            requires=g.get("requires") or 0, ensures=g.get("ensures") or 0,
                            # 方法 / 嵌套 / async：抽样器够不着。带着它，信任表才能把
                            # 「有契约」和「有契约且能被验」分成两件事说。
                            reachable=g.get("reachable", True),
                            status=st, reason=why))

    name = f"{os.path.basename(os.path.abspath(path))} (Python)"
    if not fns and not broken:
        name += " [没有可扫的 .py]"
    if broken:
        name += f" [坏模块 {len(broken)}：{', '.join(broken[:3])}]"
    return name, fns


# ---------------------------------------------------------------- 契约强度审计

def rust_audit(crate):
    r = run([DEED_EXE, "mutate", "--crate", _resolve(crate), "--max-per-fn", "10", "--budget", "500", "--json"])
    lines = [l for l in (r.stdout or "").splitlines() if l.strip().startswith("{")]
    if not lines:
        raise SystemExit(f"deedreport: {crate} 的 mutate 没产出 JSON\n{(r.stdout or '')[-400:]}")
    return f"{crate} (Rust)", json.loads(lines[-1])["functions"]


def js_audit(path, samples):
    r = run([sys.executable, DEEDJS, "mutate", "--file", path, "--samples", str(samples), "--json"])
    lines = [l for l in (r.stdout or "").splitlines() if l.strip().startswith("{")]
    if not lines:
        raise SystemExit(f"deedreport: {path} 的 mutate 没产出 JSON\n{(r.stdout or '')[-400:]}")
    return f"{os.path.basename(path)} (JS)", json.loads(lines[-1])["functions"]


def py_audit(path):
    """Python 层契约强度。

    目录模式的 `mutate` 刻意不出 JSON（每模块一份结论，拼成一个大对象反而看不出是哪个模块红），
    所以这里先 `scan --json` 拿模块清单，再**逐模块**跑 `mutate --json` 合并。
    这不是绕路：强度审计的单位本来就是「一个函数的契约有多硬」，合并只能发生在函数级。
    """
    if not os.path.isdir(path):
        raise SystemExit(f"deedreport: --audit --py 要的是目录（拿到 {path}）")
    r = run([sys.executable, DEEDPY, "scan", "--file", path, "--json"])
    out = (r.stdout or "").strip()
    if not out.startswith("{"):
        raise SystemExit(f"deedreport: {path} 取不到 Python 模块清单（exit {r.returncode}）\n{out[:400]}")
    mods = json.loads(out).get("modules") or []

    fns = []
    n = 0
    for m in mods:
        rel = m.get("file") or ""
        p = os.path.join(path, rel)
        n += 1
        # 每个模块跑一次全量变异，几百个模块会跑很久。先说一句要审谁、审到第几个：
        # 强度审计最坏的样子不是慢，是让人以为卡死然后 Ctrl-C —— 半截数字比没有数字更危险。
        if len(mods) > 1:
            print(f"  审计 {rel} …（{n}/{len(mods)}）", file=sys.stderr)
        mr = run([sys.executable, DEEDPY, "mutate", "--file", p, "--json"])
        lines = [l for l in (mr.stdout or "").splitlines() if l.strip().startswith("{")]
        if not lines:
            # 没契约的模块 mutate 会直接退出（不给 JSON）。那不是错误，只是没东西可审。
            continue
        for f in json.loads(lines[-1]).get("functions") or []:
            f["file"] = rel
            fns.append(f)
    return f"{os.path.basename(os.path.abspath(path))} (Python)", fns


def audit_report(layers):
    allf = [(lay, f) for lay, fns in layers for f in fns]
    mutants = sum(f["mutants"] for _, f in allf)
    killed = sum(f["killed"] for _, f in allf)
    surv = sum(f["survived"] for _, f in allf)
    eq = sum(f["equivalent"] for _, f in allf)
    ens_total = sum(f["ensures"] for _, f in allf)
    # 逐条归因（P2 收尾）：clause_hits 为 0 且该函数确实有变异体被契约咬死 → 这条等于写成 true
    ens_dead = 0
    dead_rows = []
    for lay, f in allf:
        hits = f.get("clause_hits") or []
        ck = f["killed"] - f.get("killed_no_mask", 0)
        if hits and ck > 0:
            zeros = [i for i, h in enumerate(hits) if h == 0]
            if zeros:
                ens_dead += len(zeros)
                dead_rows.append((lay, f, zeros))
    no_site = [(lay, f) for lay, f in allf if f["mutants"] == 0 and f["ensures"] > 0]
    # 空契约 = 有 ensures、却一个变异体都没咬住、也没有存活体（无从判定或全是等价）
    empty = [(lay, f) for lay, f in allf
             if f["ensures"] > 0 and f["killed"] == 0 and f["survived"] == 0]
    ens_empty = sum(f["ensures"] for _, f in empty)
    loose = [(lay, f) for lay, f in allf if f["survived"] > 0]

    L = ["", "CONTRACT STRENGTH AUDIT   契约强度（谁在裸奔）", "-" * 92,
         f"{len(allf)} 个带契约的函数 · 变异体 {mutants} 个 · 咬住 {killed} · 存活 {surv} · 等价已排除 {eq}",
         "-" * 92]
    for lay, fns in layers:
        if not fns:
            continue
        strong = sum(1 for f in fns if f["verdict"] == "strong")
        L.append(f"  {lay:<26}{len(fns):>3} 函数   有牙齿 {strong:>2}   偏松 {sum(1 for f in fns if f['verdict']=='loose'):>2}"
                 f"   无可变异点 {sum(1 for f in fns if f['verdict']=='no-site'):>2}")
    L.append("-" * 92)
    if empty:
        L.append(f"  空契约：{len(empty)} 个函数挂了 ensures 却咬不住任何变异体（共 {ens_empty} 条）")
        for lay, f in empty:
            reason = "无可变异点" if f["mutants"] == 0 else f"{f['equivalent']} 个变异体全是等价"
            L.append(f"      ⚠ {f['name']:<26} {f['ensures']}诺 · {reason}   [{lay}]")
    if loose:
        L.append(f"  偏松：{len(loose)} 个函数有变异体存活（契约还能再收紧）")
        for lay, f in loose:
            L.append(f"      ⚠ {f['name']:<26} 存活 {f['survived']}/{f['mutants']}   [{lay}]")
    if dead_rows:
        n = sum(len(z) for _, _, z in dead_rows)
        L.append(f"  零贡献条款：{n} 条 ensures 从没被任何变异体踩到（等于写成 true）")
        for lay, f, zeros in dead_rows:
            L.append(f"      ✗ {f['name']:<26} ensures#{', #'.join(map(str, zeros))}   [{lay}]")
    L.append("-" * 92)
    if ens_total:
        if ens_dead:
            L.append(f"一句话：{ens_total} 条 ensures 里 {ens_dead} 条零贡献"
                     f"（{100.0 * (ens_total - ens_dead) / ens_total:.0f}% 有牙齿）。")
        else:
            L.append(f"一句话：{ens_total} 条 ensures 条条都有证据——每条至少被一个变异体踩到过。")
    else:
        L.append("一句话：这一轮没有任何 ensures 可审计。")
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------- 合并与计分

def counts(fns):
    c = {"proved": 0, "tested": 0, "assumed": 0, "unproven": 0}
    for f in fns:
        c[f["status"]] = c.get(f["status"], 0) + 1
    return c


def coverage(fns):
    """有契约（需或诺）的函数占比 —— 这是"信任表"最该先看的数。"""
    if not fns:
        return 0.0
    has = sum(1 for f in fns if f["requires"] or f["ensures"])
    return 100.0 * has / len(fns)


def coverage_reachable(fns):
    """可达口径的覆盖率：只拿"抽样器够得着"的函数当分母。

    为什么需要第二个数：全量口径把方法 / 嵌套 / 构造不出实例的类都算成"没写契约"，
    于是真实仓库里覆盖率永远上不去，读者也就永远看不出"该写的都写了没有"。
    两轮扩面后 Python 标准库的可达比例已经从 3134/15039 抬到 8493/15039（56.5%），
    async 与带参构造的 value class 都进来了——这个数会随抽样器扩面继续变，
    所以别把某一轮的具体数字当口径写死。

    2026-12-26 起 Rust 层也带 reachable（`&self` / async / unsafe / 参数出射程 / 带副作用都算够不着），
    所以三个语种现在都能给可达口径；只有「一条 reachable 都没有」的层才返回 None，
    不硬编一个数出来。
    """
    rl = [f for f in fns if f.get("reachable") is True]
    if not rl:
        return None
    has = sum(1 for f in rl if f["requires"] or f["ensures"])
    return 100.0 * has / len(rl)


def verdict(c):
    return "FAIL" if c["unproven"] else "PASS"


def text_report(layers, deep):
    allf = [f for _, fns in layers for f in fns]
    c = counts(allf)
    cov = coverage(allf)
    gate = "FAIL" if c["unproven"] else "PASS"

    L = []
    L.append("")
    langs = {f.get("lang") or "?" for f in allf}
    order = ["rust", "js", "py"]  # 按接入先后署名，不按字母序
    langs = sorted(langs, key=lambda x: (order.index(x) if x in order else 9, x))
    label = (" + ".join({"rust": "Rust", "js": "JS", "py": "Python"}.get(x, x)
                        for x in langs) if langs else "无函数")
    L.append(f"TRUST REPORT   项目级（{label} 合并）")
    L.append(f"{len(layers)} 层 · {len(allf)} 个函数 · 有契约 {cov:.0f}%"
             + (f"（可达口径 {coverage_reachable(allf):.0f}%）" if coverage_reachable(allf) is not None else "")
             + f" · proved {c['proved']} / tested {c['tested']} / assumed {c['assumed']} / unproven {c['unproven']}")
    L.append("-" * 92)
    for name, fns in layers:
        lc = counts(fns)
        # 「可达」只对带了 reachable 字段的层（当前是 Python）显示：
        # 一个函数就算写了契约，只要是方法/嵌套/async，抽样器也碰不到它——
        # 这一列就是在说「写了的那些里，有多少条真的能被验」。
        reach_txt = ""
        rl = [f for f in fns if "reachable" in f]
        if rl:
            ok = sum(1 for f in rl if f["reachable"])
            rc = coverage_reachable(fns)
            reach_txt = f"   可达 {ok}/{len(rl)}"
            if rc is not None:
                reach_txt += f"   可达覆盖 {rc:>3.0f}%"
        # 0 函数的层不能显示 PASS：那是「没东西可判」，不是「判过且通过」
        L.append(f"  {name:<26}{len(fns):>4} 函数   有契约 {coverage(fns):>3.0f}%{reach_txt}"
                 f"   tested {lc['tested']:>2}  assumed {lc['assumed']:>3}  unproven {lc['unproven']:>2}"
                 f"   → {verdict(lc) if fns else 'NONE'}")
    L.append("-" * 92)
    for name, fns in layers:
        bad = [f for f in fns if f["status"] == "unproven"]
        if bad:
            L.append(f"  未兑现 · {name}")
            for f in bad:
                L.append(f"      ✗ {f['name']:<26} {f['reason']}   {f['file']}:{f['line']}")
    hot = [f for f in allf if f["requires"] or f["ensures"]]
    hot.sort(key=lambda f: (-(f["requires"] + f["ensures"]), f["name"]))
    if hot:
        L.append("  契约最厚的几个（承重墙）")
        for f in hot[:5]:
            L.append(f"      {f['name']:<26} {f['requires']}需/{f['ensures']}诺   {f['status']}")
    L.append("-" * 92)
    if deep:
        gate_txt = gate if allf else "NONE（没有任何可判函数）"
    else:
        gate_txt = "UNKNOWN（浅表，未验证）"
    L.append(f"GATE: {gate_txt}")
    if not deep:
        L.append("  注意：本次是浅表（scan），一行样例都没跑；加 --deep 才是实测口径。")
    naked = [f for f in allf if not (f["requires"] or f["ensures"])]
    if naked:
        L.append(f"  {len(naked)} 个函数没有任何契约（assumed），系统可信度的上限被它们按住。")
    unreach = [f for f in allf if f.get("reachable") is False]
    if unreach:
        na = [f for f in unreach if f.get("na")]
        gap = [f for f in unreach if not f.get("na")]
        if na:
            L.append(f"  另有 {len(na)} 个本来就不该验（协议钩子 / getter 一类）：返回值不是业务结果，"
                     f"验了也只是假信息——这一类不算缺口，不进口径。")
        if gap:
            L.append(f"  还有 {len(gap)} 个是暂时够不着（带 self / async / unsafe / 嵌套 / 构造不出实例）："
                     f"抽样器进不去，就算写了契约也不会被验（reachable=false）——这是真缺口，原因在 fns[].unreach。")
    if deep:
        badnames = [f["name"] for f in allf if f["status"] == "unproven"]
        L.append("")
        L.append(f"一句话：{c['tested']} 个函数有能咬住的契约，"
                 f"{len(badnames)} 个真问题还没修"
                 + (f"（{', '.join(badnames)}）" if badnames else "")
                 + f"，{c['assumed']} 个函数连契约都没有。")
    L.append("")
    return "\n".join(L)


def md_report(layers, deep):
    allf = [f for _, fns in layers for f in fns]
    c = counts(allf)
    out = ["# 信任表（Deed 项目级）", "",
           f"- 层数：{len(layers)}",
           f"- 函数：{len(allf)}",
           f"- 有契约：{coverage(allf):.0f}%",
           f"- proved {c['proved']} / tested {c['tested']} / assumed {c['assumed']} / unproven {c['unproven']}",
           f"- 门禁：**{'FAIL' if c['unproven'] else 'PASS'}**",
           f"- 口径：{'深度（含 JS 抽样）' if deep else '浅表（仅扫描）'}", ""]
    for name, fns in layers:
        lc = counts(fns)
        out += [f"## {name}", "",
                f"{len(fns)} 函数 · 有契约 {coverage(fns):.0f}% · tested {lc['tested']} / assumed {lc['assumed']} / unproven {lc['unproven']}",
                "", "| 状态 | 函数 | 契约 | 位置 | 说明 |", "|---|---|---|---|---|"]
        for f in sorted(fns, key=lambda f: (RANK.get(f["status"], 9), f["name"])):
            mark = {"proved": "✓ proved", "tested": "✓ tested", "assumed": "· assumed", "unproven": "✗ unproven"}[f["status"]]
            out.append(f"| {mark} | `{f['name']}` | {f['requires']}需/{f['ensures']}诺 | {f['file']}:{f['line']} | {f['reason']} |")
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rust", action="append", default=[], help="Rust crate 目录，可重复")
    ap.add_argument("--js", action="append", default=[], help="JS 文件，可重复")
    ap.add_argument("--py", action="append", default=[], help="Python 目录，可重复（走 deedpy 目录模式）")
    ap.add_argument("--deep", action="store_true", help="跑真实抽样（Rust 走 gate，JS 走 fuzz）")
    ap.add_argument("--samples", type=int, default=5000)
    ap.add_argument("--base", help="增量模式：只算 git diff 触碰到的影响面（Rust 走 deed diff，JS 按行段过滤）")
    ap.add_argument("--audit", action="store_true", help="契约强度审计：跑变异测试，报「多少条 ensures 是空的」")
    ap.add_argument("--pr", action="store_true", help="生成 PR 正文（增量信任表 + 契约强度审计）")
    ap.add_argument("--md", help="另存 markdown")
    ap.add_argument("--json", help="另存机器可读 JSON")
    a = ap.parse_args()
    if not a.rust and not a.js and not a.py:
        ap.error("至少给一个 --rust / --js / --py")

    if a.audit:
        alayers = ([rust_audit(c) for c in a.rust] + [js_audit(p, a.samples) for p in a.js]
                   + [py_audit(p) for p in a.py])
        print(audit_report(alayers))
        if a.md:
            rows = "".join(
                f"| {lay} | `{f['name']}` | {f['requires']}需/{f['ensures']}诺 | "
                f"{f['killed']}/{f['mutants']} 咬住 | {f['survived']} 存活 | {f['equivalent']} 等价 | {f['verdict']} |\n"
                for lay, fns in alayers for f in fns
            )
            open(a.md, "w", encoding="utf-8").write(
                "# 契约强度审计\n\n| 层 | 函数 | 契约 | 变异体 | 存活 | 等价 | 判定 |\n|---|---|---|---|---|---|---|\n" + rows
            )
            print(f"deedreport: markdown -> {a.md}")
        if a.json:
            open(a.json, "w", encoding="utf-8").write(json.dumps(
                {"layers": [{"name": n, "functions": f} for n, f in alayers]}, ensure_ascii=False, indent=2))
            print(f"deedreport: json -> {a.json}")
        exposed = sum(f["ensures"] for _, fns in alayers for f in fns if f["ensures"] and f["killed"] == 0)
        sys.exit(1 if exposed else 0)

    layers = []
    for crate in a.rust:
        layers.append(rust_layer(crate, a.deep, a.base))
    for path in a.js:
        ranges = None
        if a.base:
            ranges = git_hunks(a.base, path)
            if ranges is None:
                print(f"deedreport: `git diff {a.base} -- {path}` 失败，JS 层退回全量。")
        layers.append(js_layer(path, a.deep, a.samples, ranges))
    for path in a.py:
        layers.append(py_layer(path, a.deep, a.samples))

    allf = [f for _, fns in layers for f in fns]

    if a.pr:
        # PR 正文：一句话结论 + 增量表 + 契约强度审计，三段合一
        alayers = ([rust_audit(c) for c in a.rust] + [js_audit(p, a.samples) for p in a.js]
                   + [py_audit(p) for p in a.py])
        c = counts(allf)
        ens_total = sum(f["ensures"] for _, fns in alayers for f in fns)
        ens_empty = sum(f["ensures"] for _, fns in alayers for f in fns
                        if f["ensures"] and f["killed"] == 0)
        bad = [f["name"] for f in allf if f["status"] == "unproven"]
        gate = "FAIL" if c["unproven"] else ("PASS" if allf else "NONE")
        lines = [
            f"## Deed 信任表 · `{a.base or 'full'}`",
            "",
            f"**门禁 {gate}** · 波及 {len(allf)} 个函数 · "
            f"tested {c['tested']} / assumed {c['assumed']} / unproven {c['unproven']}",
            "",
        ]
        if bad:
            lines.append("未兑现契约：" + "、".join(f"`{n}`" for n in bad))
            lines.append("")
        lines.append("```")
        lines.append(text_report(layers, a.deep).strip())
        lines.append("")
        lines.append(audit_report(alayers).strip())
        lines.append("```")
        lines.append("")
        body = "\n".join(lines)
        out = a.md or "PR_BODY.md"
        open(out, "w", encoding="utf-8").write(body)
        print(body)
        print(f"deedreport: PR 正文 -> {out}")
        sys.exit(1 if (c["unproven"] or ens_empty) else 0)

    print(text_report(layers, a.deep))
    if a.base:
        print(f"  增量口径：--base {a.base}（只判本次改动波及的函数，存量债务不计入门禁）")
        if not allf:
            print("  本次改动没有碰到任何函数，无事可判。")
        print()

    if a.md:
        open(a.md, "w", encoding="utf-8").write(md_report(layers, a.deep))
        print(f"deedreport: markdown -> {a.md}")
    if a.json:
        payload = {
            "layers": [{"name": n, "counts": counts(f), "coverage": round(coverage(f), 1), "functions": f}
                       for n, f in layers],
            "total": {"functions": len(allf), "coverage": round(coverage(allf), 1), "counts": counts(allf)},
            "gate": ("none" if not allf else ("fail" if counts(allf)["unproven"] else "pass")),
        }
        open(a.json, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=2))
        print(f"deedreport: json -> {a.json}")

    sys.exit(1 if counts([f for _, fns in layers for f in fns])["unproven"] else 0)


if __name__ == "__main__":
    main()
