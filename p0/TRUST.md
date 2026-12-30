# 契约强度审计

| 层 | 函数 | 契约 | 变异体 | 存活 | 等价 | 判定 |
|---|---|---|---|---|---|---|
| tankdemo (Rust) | `k1_preview_is_sound_fixed` | 2需/1诺 | 5/8 咬住 | 0 存活 | 3 等价 | strong |
| tankdemo (Rust) | `k2_shell_reach` | 2需/1诺 | 1/1 咬住 | 0 存活 | 0 等价 | strong |
| tankdemo (Rust) | `k2_fire_range_is_covered_fixed` | 2需/1诺 | 3/7 咬住 | 0 存活 | 4 等价 | strong |
| tankdemo (Rust) | `k3_point_blank_gap_fixed` | 4需/1诺 | 5/10 咬住 | 0 存活 | 5 等价 | strong |
| tankdemo (Rust) | `ray_hit_distance` | 1需/3诺 | 8/11 咬住 | 0 存活 | 3 等价 | strong |
| tankdemo (Rust) | `cooldown_after` | 3需/3诺 | 6/6 咬住 | 0 存活 | 0 等价 | strong |
| tankdemo (Rust) | `lead_x` | 4需/3诺 | 6/6 咬住 | 0 存活 | 0 等价 | strong |
| tankdemo (Rust) | `spawn_gap` | 1需/3诺 | 5/5 咬住 | 0 存活 | 0 等价 | strong |
| tankdemo (Rust) | `hp_after` | 1需/1诺 | 1/1 咬住 | 0 存活 | 0 等价 | strong |
| tankdemo (Rust) | `walk_mult` | 2需/2诺 | 4/4 咬住 | 0 存活 | 0 等价 | strong |
| game_pure.js (JS) | `bbox` | 1需/4诺 | 6/10 咬住 | 0 存活 | 4 等价 | strong |
| game_pure.js (JS) | `spanAt` | 1需/4诺 | 20/23 咬住 | 0 存活 | 3 等价 | strong |
| game_pure.js (JS) | `mix` | 0需/4诺 | 5/5 咬住 | 0 存活 | 0 等价 | strong |
| game_pure.js (JS) | `shade` | 0需/4诺 | 9/11 咬住 | 0 存活 | 2 等价 | strong |
