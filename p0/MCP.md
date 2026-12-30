# 把 Deed 接到 Agent 上（MCP）

`deed-mcp.py` 是一个零依赖的 stdio MCP server，暴露三个工具：`deed_trust` / `deed_audit` / `deed_gate`。

## 注册

Claude Code（`.mcp.json` 放在项目根）：

```json
{
  "mcpServers": {
    "deed": {
      "command": "python",
      "args": ["<仓库目录>\\p0\\deed-mcp.py"],
      "env": { "PATH": "%DEED_CARGO_BIN%;%PATH%" }
    }
  }
}
```

Cursor（Settings → MCP → Add）：

```json
{
  "deed": {
    "command": "python",
    "args": ["<仓库目录>\\p0\\deed-mcp.py"]
  }
}
```

## 工具与参数

| 工具 | 参数 | 什么时候用 |
|---|---|---|
| `deed_trust` | `rust: [crate]`, `js: [file]`, `deep: bool` | 想知道「这个仓库现在可信到什么程度」 |
| `deed_audit` | `rust`, `js`, `samples` | 想知道「我写的契约是不是形同虚设」 |
| `deed_gate` | `rust`, `js`, `base`（默认 HEAD） | 提交前/PR 前，只判改动面 |

## 返回值约定

正文第一行是结论：`[PASS]` / `[FAIL]` / `[EXIT 2]`。

`isError` **只**表示工具没跑成（参数错、环境缺 cargo），不表示门禁失败——门禁结论必须由 Agent 读正文。这样做的原因：把「工具坏了」和「代码不可信」混成同一个布尔，Agent 会分不清该重试还是该改代码。

## 已验证

```
INIT ok: deed 2024-11-05
TOOLS: deed_trust, deed_audit, deed_gate
CALL isError = false
[PASS] deed_trust
```

复现：`node js/mcp_probe.js`（信任表）、`node js/mcp_probe2.js`（门禁 + 审计）。

## 还没做

- 没有写资源（resources）和提示（prompts），只有 tools；
- 没有 SSE/HTTP 传输，只支持 stdio；
- `deed_gate` 依赖目标目录是 git 仓库，非 git 环境会退回全量门禁（会慢、而且判的是存量债务）。
