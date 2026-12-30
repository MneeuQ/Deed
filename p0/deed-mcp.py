#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deed-mcp.py —— 把 Deed 接到 Agent 上（MCP / stdio，零依赖）

为什么需要它：Deed 的定位是「给 AI 用的规约层」。如果 AI 只能靠人去跑
`deed gate`，那这句话就是空的。MCP 是现在唯一一个 Claude Code / Cursor /
各类 Agent 都认的接口，所以 Deed 的第一步落地接口就选它。

    python deed-mcp.py            # 作为 stdio MCP server 启动

暴露三个工具：
    deed_trust    项目级信任表（Rust + JS 合并）
    deed_audit    契约强度审计（多少条 ensures 是空的）
    deed_gate     门禁：只算 git 改动面，返回 PASS/FAIL + witness

行协议：每行一个 JSON-RPC 2.0 消息（不是 LSP 的 Content-Length 头）。
"""

import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPORT = os.path.join(HERE, "deedreport.py")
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

PROTOCOL = "2024-11-05"

TOOLS = [
    {
        "name": "deed_trust",
        "description": "项目级信任表：合并 Rust 与 JS 两层，按层给出 tested/assumed/unproven 与契约覆盖率。不跑测试时是浅表（门禁 UNKNOWN）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "rust": {"type": "array", "items": {"type": "string"}, "description": "Rust crate 目录"},
                "js": {"type": "array", "items": {"type": "string"}, "description": "JS 文件路径"},
                "deep": {"type": "boolean", "description": "真跑测试与抽样（慢但可信）"},
            },
        },
    },
    {
        "name": "deed_audit",
        "description": "契约强度审计：对实现打变异，看契约咬不咬得住；输出「N 条 ensures 里 M 条是空的」。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "rust": {"type": "array", "items": {"type": "string"}},
                "js": {"type": "array", "items": {"type": "string"}},
                "samples": {"type": "integer", "description": "每个变异体的抽样次数，默认 3000"},
            },
        },
    },
    {
        "name": "deed_gate",
        "description": "门禁：只判 git 改动波及的函数（增量），返回 PASS/FAIL 与未兑现契约名单。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "rust": {"type": "array", "items": {"type": "string"}},
                "js": {"type": "array", "items": {"type": "string"}},
                "base": {"type": "string", "description": "git 基线，默认 HEAD"},
            },
        },
    },
]


def run_report(args):
    env = dict(os.environ)
    if os.path.isdir(CARGO_BIN):
        env["PATH"] = CARGO_BIN + os.pathsep + env.get("PATH", "")
    r = subprocess.run([sys.executable, REPORT] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=HERE, env=env)
    out = (r.stdout or "").strip()
    if r.returncode == 2:
        out += "\n[deedreport 参数或环境错误]\n" + (r.stderr or "").strip()[:800]
    return out, r.returncode


def build_args(name, a):
    args = []
    for c in a.get("rust", []) or []:
        args += ["--rust", c]
    for p in a.get("js", []) or []:
        args += ["--js", p]

    if name == "deed_trust":
        if a.get("deep"):
            args.append("--deep")
        return args + ["--samples", "5000"]
    if name == "deed_audit":
        return args + ["--audit", "--samples", str(a.get("samples", 3000))]
    if name == "deed_gate":
        return args + ["--base", a.get("base", "HEAD"), "--deep", "--samples", "5000"]
    raise ValueError(name)


def call_tool(name, a):
    if not (a.get("rust") or a.get("js")):
        return "至少给 rust 或 js 之一。", True
    out, code = run_report(build_args(name, a))
    # isError 只表示「工具没跑成」；门禁结论放在正文第一行，由 Agent 自己判读
    verdict = {0: "PASS", 1: "FAIL"}.get(code, f"EXIT {code}")
    return f"[{verdict}] {name}\n\n{out}", code == 2


def handle(msg):
    mid = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "deed", "version": "0.3.0"},
        }}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            text, is_error = call_tool(name, args)
        except Exception as e:  # 工具内部异常不能把 server 带崩
            text, is_error = f"deed 执行失败：{e}", True
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "content": [{"type": "text", "text": text}],
            "isError": is_error,
        }}
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if mid is None:
        return None
    return {"jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": f"method not found: {method}"}}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32700, "message": "parse error"}}), flush=True)
            continue
        resp = handle(msg)
        if resp is not None:
            print(json.dumps(resp, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
