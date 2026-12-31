# 变更记录

口径：只记**用户能感觉到**的变化。内部重构、断言条数、抽样器细节不算条目，需要的话去 `docs/ENGINEERING.md` 查。

版本号 `0.x` —— 接口（属性名、命令行开关、退出码、`--json` 键名）仍在稳定化，`1.0` 之前按事实改，会写在这里。

---

## v0.1.7

**修一个让 `deed mutate` 在真实 crate 上直接跑不起来的 bug。** 只修一处，判定逻辑一行未动。

- `deed mutate` 会把被测 crate 复制到临时目录，并在副本的 `Cargo.toml` 末尾补一行 `[workspace]`，让它不被上层 workspace 认领。但如果源 crate **自己已经带这一行**（常见做法：这个 crate 不属于任何上层 workspace），副本里就会出现两个 `[workspace]`，TOML 报 `duplicate key`，症状是「基线构建都跑不起来」——很容易被误判成环境问题。现在追加前先检查。
- 新增 `p0/smoke.sh`：把自己当成陌生人，从装包 / 建 crate 一路走到 `scan`、`gate`、`gate --json`、`mutate`，每一步都断言「拿到结论」，整程超过 300 秒直接判红。这就是「5 分钟跑通」的可执行定义，已接入 `run_gates.sh`。
- `--from-crates` 模式真的走 crates.io：它测的是「别人手里那个包」，而不是我们工作树里这一份。这个 bug 就是它撞出来的——本仓库的修复当时已经编好，但发布包 0.1.6 还带着它。

## v0.1.6

**报告正文中英双语。** 这是 0.1.x 里唯一一次改变「人看到的输出」的版本，也是英文用户第一次能真正读懂一份报告。

- 默认仍是中文，**不跟随系统 `LANG`**：中文用户的环境变量一变、输出就跟着变，CI 日志里比对文本的人会以为工具坏了。要英文就显式说：`DEED_LANG=en` 或 `--lang en`。非法值退出 2，不静默回退。
- 覆盖 `gate` / `scan` / `mutate` / `doctor` / `export` / `diff` 的全部人类可读文案：报告表头与各行、GATE 结论、`--waive` 系列提示、信任表与契约清单、九项自检、以及报告「依据」列里那一串 reason（依赖衰减、违约、抽样未违约、副作用、射程外、抽不到）。
- `#[contract]` 生成的违约消息（`deed: postcondition failed in median mask=4`）同语言；宏在展开时读不到语言，所以生成的是运行时读 `DEED_LANG` 的分支。因此 `deed-macros` 同步升到 **0.1.3**。
- **`--json` 一律英文，且优先于 `--lang`。** 机器接口不能随机器语言变：同一个仓库在中文机与英文机上必须产出逐字相同的 JSON，否则下游 diff、缓存、比对全会永远对不上。键名当然也不随语言变。
- 顺手修掉一个一直躺着的 bug：`deed gate --json` 的 stdout 前面还挂着「违约明细 / 反例留档」两段人类文本，任何 `json.load()` 都会崩。人类段落现在走 stderr。
- 演示与 README 里的数字重测：`scan` 在 deed-cli 上为 **87 个函数 · 可达 48/87**（新增 i18n 模块带来的函数数变化，口径未改）。

没有变的东西：退出码、判定逻辑、`--json` 键、witness 行格式、中文输出的每一个字。中文输出由 `tests/golden/` 里的逐字基准盯着，改坏会当场红。

## v0.1.5

**只修 crates.io 页面上的链接与图片，判定一行未动。**

- 修 0.1.4 引入的四个 404：crates.io 渲染 README 时把相对链接 base 到包目录 `p0/deed-cli/`，指向仓库根的链接全部落空，改为 GitHub 绝对地址。
- 演示图同样改为 `raw.githubusercontent.com` 绝对地址。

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
