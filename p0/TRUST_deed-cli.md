# deed-cli 信任表（自动生成，勿手改）

69 个函数 · proved 0 / tested 17 / assumed 52 / unproven 0

| 等级 | 函数 | 契约 | 位置 | 依据 |
|---|---|---|---|---|
| assumed | `calibrate` | 0需/0诺 | src/main.rs:484 | 无契约（视为 assumed） |
| assumed | `cargo_fuzz` | 0需/0诺 | src/mutate.rs:473 | 无契约（视为 assumed） |
| assumed | `cargo_test` | 0需/0诺 | src/mutate.rs:461 | 无契约（视为 assumed） |
| assumed | `collect` | 0需/4诺 | src/scan.rs:91 | 依赖衰减: collect → walk |
| assumed | `contract_kills` | 0需/0诺 | src/mutate.rs:32 | 无契约（视为 assumed） |
| assumed | `copy_crate` | 0需/0诺 | src/mutate.rs:507 | 无契约（视为 assumed） |
| assumed | `copy_dir` | 0需/0诺 | src/mutate.rs:541 | 无契约（视为 assumed） |
| assumed | `covers` | 0需/3诺 | src/fuzz.rs:26 | 依赖衰减: covers → effectful → without_string_literals |
| assumed | `days_from_civil` | 0需/0诺 | src/cli.rs:93 | 无契约（视为 assumed） |
| assumed | `dbg_why` | 0需/0诺 | src/equivalent.rs:15 | 无契约（视为 assumed） |
| assumed | `dead_clauses` | 0需/0诺 | src/mutate.rs:37 | 无契约（视为 assumed） |
| assumed | `decls_for` | 0需/0诺 | src/fuzz.rs:139 | 无契约（视为 assumed） |
| assumed | `doctor` | 0需/0诺 | src/main.rs:384 | 无契约（视为 assumed） |
| assumed | `effectful` | 0需/2诺 | src/fuzz.rs:47 | 依赖衰减: effectful → without_string_literals |
| assumed | `emit_md` | 0需/0诺 | src/main.rs:343 | 无契约（视为 assumed） |
| assumed | `export_json` | 0需/0诺 | src/report.rs:51 | 无契约（视为 assumed） |
| assumed | `export_md` | 0需/0诺 | src/report.rs:27 | 无契约（视为 assumed） |
| assumed | `from_name` | 0需/0诺 | src/scan.rs:33 | 无契约（视为 assumed） |
| assumed | `from_rank` | 0需/0诺 | src/scan.rs:24 | 无契约（视为 assumed） |
| assumed | `gate_fail_with_waivers` | 0需/0诺 | src/main.rs:26 | 无契约（视为 assumed） |
| assumed | `generate` | 0需/2诺 | src/fuzz.rs:244 | 声明不抽样：会写盘：抽样等于让它覆盖正在运行的测试 |
| assumed | `git_changed` | 0需/0诺 | src/main.rs:640 | 无契约（视为 assumed） |
| assumed | `has_contract` | 0需/0诺 | src/scan.rs:75 | 无契约（视为 assumed） |
| assumed | `index` | 0需/2诺 | src/graph.rs:13 | 依赖衰减: index → collect → walk |
| assumed | `is_equivalent` | 0需/0诺 | src/equivalent.rs:23 | 无契约（视为 assumed） |
| assumed | `json` | 0需/0诺 | src/mutate.rs:641 | 无契约（视为 assumed） |
| assumed | `json` | 0需/0诺 | src/report.rs:187 | 无契约（视为 assumed） |
| assumed | `load_waivers` | 0需/0诺 | src/cli.rs:161 | 无契约（视为 assumed） |
| assumed | `lowest_path` | 0需/0诺 | src/graph.rs:82 | 无契约（视为 assumed） |
| assumed | `main` | 0需/0诺 | src/main.rs:70 | 无契约（视为 assumed） |
| assumed | `markdown` | 0需/0诺 | src/report.rs:76 | 无契约（视为 assumed） |
| assumed | `name` | 0需/0诺 | src/scan.rs:41 | 无契约（视为 assumed） |
| assumed | `parse_file` | 0需/0诺 | src/scan.rs:129 | 无契约（视为 assumed） |
| assumed | `parse_fn` | 0需/0诺 | src/scan.rs:200 | 无契约（视为 assumed） |
| assumed | `parse_waivers` | 0需/0诺 | src/cli.rs:123 | 无契约（视为 assumed） |
| assumed | `parse_ymd` | 0需/0诺 | src/cli.rs:105 | 无契约（视为 assumed） |
| assumed | `print` | 0需/0诺 | src/mutate.rs:561 | 无契约（视为 assumed） |
| assumed | `propagate` | 0需/2诺 | src/graph.rs:33 | 依赖衰减: propagate → index → collect → walk |
| assumed | `public_failures` | 0需/2诺 | src/graph.rs:169 | 依赖衰减: public_failures → lowest_path |
| assumed | `rank` | 0需/0诺 | src/scan.rs:16 | 无契约（视为 assumed） |
| assumed | `read_crate_name` | 0需/0诺 | src/mutate.rs:447 | 无契约（视为 assumed） |
| assumed | `run` | 0需/0诺 | src/mutate.rs:165 | 无契约（视为 assumed） |
| assumed | `run_tests` | 0需/0诺 | src/main.rs:515 | 无契约（视为 assumed） |
| assumed | `split_fails` | 0需/0诺 | src/cli.rs:169 | 无契约（视为 assumed） |
| assumed | `table` | 0需/0诺 | src/report.rs:103 | 无契约（视为 assumed） |
| assumed | `table_ex` | 0需/0诺 | src/report.rs:111 | 无契约（视为 assumed） |
| assumed | `today_days` | 0需/0诺 | src/cli.rs:116 | 无契约（视为 assumed） |
| assumed | `unproven_clauses` | 0需/0诺 | src/mutate.rs:50 | 无契约（视为 assumed） |
| assumed | `walk` | 0需/0诺 | src/scan.rs:113 | 无契约（视为 assumed） |
| assumed | `without_string_literals` | 0需/0诺 | src/fuzz.rs:69 | 无契约（视为 assumed） |
| assumed | `write_fuzz` | 0需/0诺 | src/main.rs:677 | 无契约（视为 assumed） |
| assumed | `write_or_check` | 0需/0诺 | src/main.rs:350 | 无契约（视为 assumed） |
| tested | `ancestors` | 0需/2诺 | src/graph.rs:139 | 抽样未违约 |
| tested | `ancestors_with` | 0需/2诺 | src/graph.rs:149 | 抽样未违约 |
| tested | `arg_value` | 0需/2诺 | src/cli.rs:17 | 抽样未违约 |
| tested | `counts` | 0需/2诺 | src/graph.rs:185 | 抽样未违约 |
| tested | `esc` | 0需/4诺 | src/report.rs:238 | 抽样未违约 |
| tested | `is_fn_start` | 0需/2诺 | src/scan.rs:194 | 抽样未违约 |
| tested | `literal_spans` | 0需/3诺 | src/mutate.rs:67 | 抽样未违约 |
| tested | `negate_at` | 1需/1诺 | src/mutate.rs:113 | 抽样未违约 |
| tested | `norm_ty` | 0需/2诺 | src/fuzz.rs:97 | 抽样未违约 |
| tested | `parse_mask` | 0需/2诺 | src/mutate.rs:137 | 抽样未违约 |
| tested | `read_crate_name` | 0需/1诺 | src/cli.rs:26 | 抽样未违约 |
| tested | `rel` | 0需/2诺 | src/report.rs:14 | 抽样未违约 |
| tested | `reverse` | 0需/2诺 | src/graph.rs:124 | 抽样未违约 |
| tested | `same_file` | 0需/2诺 | src/cli.rs:54 | 抽样未违约 |
| tested | `sampleable` | 0需/4诺 | src/fuzz.rs:113 | 抽样未违约 |
| tested | `verdict_fail` | 0需/1诺 | src/cli.rs:41 | 抽样未违约 |
| tested | `witness_names` | 0需/2诺 | src/mutate.rs:491 | 抽样未违约 |
