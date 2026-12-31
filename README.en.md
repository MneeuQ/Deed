# Deed

[![CI](https://github.com/MneeuQ/Deed/actions/workflows/deed.yml/badge.svg)](https://github.com/MneeuQ/Deed/actions/workflows/deed.yml)
[![crates.io](https://img.shields.io/crates/v/deed-cli.svg)](https://crates.io/crates/deed-cli)

**A contract gate for code that nobody has verified.**

Deed answers one question your test suite cannot: *how trustworthy is this function right now* — and
turns the answer into a number that a CI job can gate on.

![deed gate: a failing crate, then a passing one](https://raw.githubusercontent.com/MneeuQ/Deed/main/docs/demo.gif)

No new language. No new build system. No `.deed` source files. Contracts live on your existing
functions, in your existing syntax.

> 中文说明见 [`README.md`](https://github.com/MneeuQ/Deed/blob/main/README.md) · 定位与边界见 [`POSITIONING.md`](https://github.com/MneeuQ/Deed/blob/main/POSITIONING.md)

---

## The gap it fills

There are good tools for *writing* contracts and for *checking them once written* — `contracts`,
`upcheck`, `rattle-contracts`, `assura`. There are good tools for *how hard is my test suite* —
`cargo-mutants`. And good tools for *is this one function correct* — Kani, Verus, CrossHair.

**All of them assume the contracts are already written.**

A five-year-old repository has almost none. What you need first is: how many functions have
contracts, how hard are those contracts, where are the gaps, and — **if a function calls code
nobody verified, is that function itself still trustworthy?**

That last one is the part no other tool computes. Deed computes it as a lattice:

```
trust(f) = min( own level , levels of every callee )
levels:   proved > tested > assumed > unproven
```

A function you tested yourself cannot outrank the unchecked function it calls. Trust propagates,
so it can be summed, plotted, and diffed between commits.

---

## Install

```bash
cargo install deed-cli        # installs a binary named `deed`
```

Two crates ship to crates.io: `deed-macros` (the attribute macros) and `deed-cli` (the command).
The package is `deed-cli` because the bare name `deed` was already taken on crates.io by an
unrelated reserved entry; what you install and type is still `deed`.

From source, if you prefer:

```bash
git clone https://github.com/MneeuQ/Deed
cd Deed/p0 && cargo build --release      # → target/release/deed
```

Stable Rust, no runtime dependencies, no network access at run time.

---

## See it in 30 seconds

Two crates ship in this repo on purpose: `p0/demo` is *known to be wrong*, `p0/tankdemo` is *known
to be sound*. Unless you already have the source:

```bash
git clone https://github.com/MneeuQ/Deed && cd Deed/p0
cargo build --release --bin deed

./target/release/deed gate --crate demo      # expect FAIL, exit 1
./target/release/deed gate --crate tankdemo  # expect PASS, exit 0
```

On the broken one, verbatim output (repeated violation lines collapsed; the exit code and the
JSON output are what CI reads, the report text follows the language you ask for):

```
violations (verbatim clauses):
  deed: median ensures#2 violated: result == a || result == b || result == c
counterexamples (replay these exact arguments to reproduce):
  deed witness: median(a=-2, b=-380, c=1) :: postcondition failed in median mask=4
  deed witness: bucket(a=-2, b=-380, c=1) :: postcondition failed in median mask=4

TRUST REPORT (P1 / Rust)   demo
7 functions · scanned 4 ms · reachable 7/7 · proved 0 / tested 2 / assumed 3 / unproven 2
--------------------------------------------------------------------------------------
  unproven ✗ pub bucket            contract 1req/1ens  src/lib.rs:40   dependency decay: bucket → median
  unproven ✗ pub median            contract 1req/3ens  src/lib.rs:33   violated: postcondition
  assumed  · pub scale             contract 0req/0ens  src/lib.rs:45   no contract (counted as assumed)
--------------------------------------------------------------------------------------
GATE: FAIL
  public API `median` exposes an unhonored contract: median
  public API `bucket` exposes an unhonored contract: bucket → median
exit=1
```

Reading the parts that matter:

| field | meaning |
|---|---|
| `7 个函数 · 扫描 8 ms · 可达 7/7` | functions found, scan time, and how many the sampler can actually reach |
| `契约 1需/1诺` | 1 `requires`, 1 `ensures` — the contract's shape |
| `src/lib.rs:40` | where to look |
| `依赖衰减: bucket → median` | `bucket` is red **only** because it calls the bad `median` — this is the lattice propagating |
| `mask=4` | bitmask of the failing `ensures` clauses (clause #2 → bit 2 → `4`), so a 5-clause contract tells you which one broke |

Two things to notice. The failure is reported as **a concrete input** — `median(a=-2, b=-380, c=1)` —
not as "test failed", so it can be pasted straight back into an agent loop. And `bucket` is red
**only because** it calls the bad `median`; that `依赖衰减` line is the lattice doing its job.

On the healthy crate (verbatim, trimmed to three rows):

```
TRUST REPORT (P1 / Rust)   tankdemo
10 个函数 · 扫描 10 ms · 可达 10/10 · proved 0 / tested 10 / assumed 0 / unproven 0
  tested   ✓ pub ray_hit_distance  契约 1需/3诺   src/lib.rs:23   抽样未违约
  tested   ✓ pub k1_preview_is_sound契约 2需/1诺   src/balance.rs:46   抽样未违约
GATE: PASS
exit=0
```

On any real codebase, `scan` gives the lay of the land without running anything:

```
$ ./target/release/deed scan --crate deed-cli
87 functions · scanned 47 ms · reachable 48/87 · proved 0 / tested 0 / assumed 87 / unproven 0
```

87 functions, 47 ms, 48 reachable by the sampler, 0 with contracts. That output is the value
proposition: nobody knows that number about their own repo.

> The report and the exit code are generated from one source, and assertions in the repo pin them
> equal. "Screen says FAIL, exit code is 0" is treated as a bug class, not a rare glitch.

---

## Use it in your crate

```toml
# Cargo.toml
[dependencies]
deed-macros = "0.1.2"
```

(Building from a checkout of this repo instead? Use the path dependency:
`deed-macros = { path = "../deed-macros" }`.)

```rust
use deed_macros::contract;

#[contract(
    requires = "radius >= 0.0",
    ensures  = "result == -1.0 || (result >= 1.0 && result <= 46.0)",
    ensures  = "result == -1.0 || result == rx * dx + rz * dz"
)]
pub fn ray_hit_distance(rx: f32, rz: f32, dx: f32, dz: f32, radius: f32) -> f32 { /* ... */ }
```

Then:

```bash
deed gate   --crate .                    # are the contracts honored?  (exit code)
deed mutate --crate .                    # are they load-bearing, or would `true` do?
deed diff   --crate . --base origin/main # did this change make us less trustworthy?
```

`mutate` flips operators, constant signs and comparison directions in the implementation and checks
whether the contracts catch it. A contract that survives every mutant was decoration. The surviving
mutants are named in the report, attributed per-`ensures` clause.

Contracts compile to `debug_assert` guarded by `cfg!(debug_assertions)` — **zero cost in release**.

### Python and JavaScript

Same idea, two comment lines above the function, no runtime changes:

```python
# @requires x >= 0
# @ensures  result >= x
def grow(x): ...
```

```javascript
// @requires x >= 0
// @ensures  result >= x
function grow(x) { ... }
```

`p0/deedreport.py` merges all three languages into one trust table, so "how trustworthy is this
system" has a single answer even when the system isn't single-language.

---

## In CI

```
build → unit test →【 deed gate 】→ merge
```

It does not replace unit tests (they answer "are my examples right"). It does not set coverage
thresholds (it doesn't measure coverage). It answers "can this be signed off".

**Exit codes — the only thing CI should read:**

| code | meaning | CI should |
|---|---|---|
| `0` | every contract that exists was honored | pass |
| `1` | a violation, or policy unmet (too many `unproven`, surviving mutants) | **block**, paste the witness lines into the PR |
| `2` | **cannot decide** (compile error, crate not found, generated tests won't run) | **block too** — treating `2` as `0` is the same as disabling the gate |

The workflow in `.github/workflows/deed.yml` has three jobs:

| job | question | if it breaks |
|---|---|---|
| `gate` | are contracts honored | your code or contract is broken |
| `bite` | are the contracts load-bearing (surviving mutants must be 0) | **the gate is broken** — worse than a code bug |
| `trust` | is this commit less trustworthy than the base | someone is quietly downgrading |

Each job also carries a **reverse self-check**, because green alone proves nothing: the `gate` job
runs `p0/demo` (deliberately wrong) and `p0/silence_guard` (parameter types outside sampler range)
and asserts they **must fail**, plus pins `tested > 0` and `unproven == 0` on the passing crate.
If the gate ever goes soft, CI says so first.

Durations, measured: `scan` 18–53 ms; one `gate` on 1,200 functions ≈ 35 s; `mutate` on 10 functions
with 500 budget ≈ 160 s. No async, no hidden network calls.

---

## What it is not

This section matters more than the feature list.

- **It does not prove anything.** `tested` is sampling, not proof. The `proved` tier exists in the
  vocabulary and is **empty** — no formal backend yet.
- **It is text-level.** No type inference, no macro expansion. Functions generated by macros are
  invisible to it.
- **It samples a whitelist of types.** ≤6 params, `i32/f32/f64/&str`, integer families, `bool`,
  `String`, `&[u8]`, `Vec<i32>`, `HashMap<…>`. Custom structs and closures are declared `unproven`
  rather than guessed at.
- **It refuses side effects and `async fn`.** Writing to disk, spawning processes, awaiting I/O —
  the sampler *makes the code act*, so it won't. `async` is declined rather than faked with a
  hand-rolled `block_on`.
- **It does not fix code.** Verdicts, not patches. No auto-repair, no generated PRs.
- **It is not a linter, coverage tool, security scanner, or benchmark.** Doing any of those would
  make it a worse version of four other tools.
- **No sandbox.** It assumes the code under test is your own.
- **Not validated at million-line scale.** 1,200 functions measured; larger repos unverified, and
  the docs say so.
- **Rust / Python / JS are not equivalent.** Rust gets real runtime assertions; Python and JS are
  comment contracts with static scanning.

**Do not use it** on a 200-line solo project (just write tests), on a team with no tests at all
(write tests first — contracts on top of no test culture become a second layer of comment debt), or
when you need absolute correctness proofs (that's Kani/Verus).

---

## Honest comparison

| Tool | Answers | Stronger than Deed at | Doesn't answer |
|---|---|---|---|
| `contracts`, `upcheck`, `rattle-contracts`, `assura` | how to write and check contracts | richer vocabulary (`loop_invariant`, `old()`, ghost state), Kani integration, SARIF, ratchet baselines | how much contract coverage *existing* code has; non-Rust; cross-function trust |
| `cargo-mutants` | is my test suite hard enough | more mutation operators, baseline checks, mature ecosystem | mutants are killed by *tests*, not by *contracts*; no trust lattice |
| `proptest` / `quickcheck` | property sampling and shrinking | vastly better shrinking | no contracts, no propagation, no reachability verdicts |
| Kani / Verus / Creusot | formal proof | actual proof; Deed stops at `tested` | high cost, annotations required, poor fit for I/O and business logic |
| `tarpaulin` / `llvm-cov` | which lines ran | precision, maturity | executed ≠ asserted; 100% coverage can be 0 assertions |

**The one-line difference:** each of them answers a slice of "is this version correct". None of them
turns *"your callee is unverified, therefore so are you"* into a propagating number that a pipeline
can gate on — and none measures Rust, Python and JS with the same ruler.

If you know a tool that already does this, please open an issue: that would mean the positioning
needs fixing, not the code.

---

## Status

`v0.1.3` — works end to end on this repository; installable with `cargo install deed-cli`;
not yet battle-tested elsewhere.

Deliberately not done, and not pretended otherwise: formal proof backend, `async fn` sampling,
generic `impl<T>` instantiation, mutating methods (only top-level functions), sandboxed execution,
million-line validation. The report text is bilingual as of 0.1.6 — Chinese by default,
`DEED_LANG=en` or `--lang en` for English — and the machine-facing parts (exit codes, `--json` keys,
the witness line format) never change with the language, so CI and agents see one stable contract.
`ROADMAP.md` lists each with the reasoning.

Self-verification, if you want more than the 30-second check above: `p0/run_gates.sh --quick`
(Linux, 11 checks, ~35 s) or `p0/run_gates.ps1 -Quick` (Windows, 19 checks, ~2 min). Both are all-green
today, and include checks that *must* stay red.

Where the numbers come from: `docs/ENGINEERING.md` is the engineering log — every measured figure
with its date, the three shapes of false green this tool was built to expose (including the ones it
found in itself), and the sampling traps behind each whitelist entry. It is in Chinese, unlike the report text.

## License

MIT OR Apache-2.0, at your option.

Change history: [`CHANGELOG.md`](https://github.com/MneeuQ/Deed/blob/main/CHANGELOG.md). If it judged your code wrong, or you want to
contribute: [`CONTRIBUTING.md`](https://github.com/MneeuQ/Deed/blob/main/CONTRIBUTING.md).
