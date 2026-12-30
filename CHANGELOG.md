# 变更记录

口径：只记**用户能感觉到**的变化。内部重构、断言条数、抽样器细节不算条目，需要的话去 `docs/ENGINEERING.md` 查。

版本号 `0.x` —— 接口（属性名、命令行开关、退出码、`--json` 键名）仍在稳定化，`1.0` 之前按事实改，会写在这里。

---

## v0.1.4

**这一版只动文档与元数据，不动判定。** `deed gate` / `scan` / `mutate` 的行为与 0.1.3 逐字相同。

- crates.io 页面现在显示完整 README（此前只有 Cargo 元数据那几行，等于没说明）。
- 中英文 README 全部重写（原中文版 706 → 285 行）：按读者顺序重排为"缺口 → 装 → 30 秒自证 → 接进 crate → CI → 不能做什么 → 同类对比 → 状态"，去掉历史章节编号与 Windows 专属命令。
- 修正一处**事实错误**：README 曾称示例 crate `tankdemo` 判 FAIL，实际那三个缺陷（K1/K2/K3）早已修进源码，现在判 PASS 且 CI 断言它必须绿。
- 新增 `docs/ENGINEERING.md`：README 里每个数字的出处、时点，以及抽样器踩过的坑。
- 新增 `CHANGELOG.md`（本文件）与 `CONTRIBUTING.md`。

## v0.1.3

- 修 `deed --help` / `deed --version`：装完直接跑这两个会去读当前目录的 `Cargo.toml`，报"没找到 [package] name"。**0.1.2 的安装包在这两个命令上是坏的**，功能正常，但任何人装完第一件事就是试它。

## v0.1.2

- `deed-macros` 的 `repository` 从私有地址改为公开库。**0.1.1 已经把这个地址印在 crates.io 页面上**，crates.io 不允许覆盖同版本，那一页只能申请删除，改不了。
- `deed-cli` 同版本发布。

## v0.1.1

- 首次发布到 crates.io：`deed-macros` 0.1.1、`deed-cli` 0.1.1。
- 包名不是 `deed`（该名已被他人预留），用 `deed-cli` 装、二进制名仍叫 `deed`。

## v0.1.0

- 首个公开版本：`scan` / `gate` / `fuzz` / `diff` / `mutate` / `doctor` / `export`，三语种信任表，CI 三条 job（门禁、反向自检、PR 信任表）。
