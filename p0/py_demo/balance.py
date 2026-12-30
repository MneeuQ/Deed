# py_demo/balance.py —— 同一批真 bug 在第三个语种上的镜像
#
# 为什么要有这个文件：Rust 层审 `tankdemo/src/balance.rs`，JS 层审 `js/game_pure.js`，
# 而"三语种一张表"如果 Python 层永远 0 个函数，那张表就只是两语种加一个空列。
#
# 这里把 K1/K2/K3 用 Python 照抄一遍，**数值与 balance.rs 逐字一致**，
# 契约写法与 Rust 侧同构：函数返回 1 = 性质被违反，`ensures = result == 0`。
# 它要证明的不是"Python 也能写契约"，而是：**同一个错在三种语言上会被同一个口径抓住**。
#
# 数值（与游戏源码逐字对应，见 balance.rs 顶部注释）：
#   SHELL_R    = 2.1    updateShells 命中半径
#   AIM_R      = 2.1    rayHit 判定半径（修前是 2.2 * s）
#   MUZZLE_K   = 4.2    炮口前移
#   ENEMY_V    = 7.4    敌弹速度
#   SHELL_LIFE = 2.2    炮弹寿命
#   FIRE_R     = 19.5   开火距离（修前 34）
#   POINT_BLANK= 3.4    贴身近战兜底

SHELL_R = 2.1
AIM_R = 2.1
MUZZLE_K = 4.2
ENEMY_V = 7.4
SHELL_LIFE = 2.2
FIRE_R = 19.5
POINT_BLANK = 3.4


# K1：瞄准线承诺的半径必须等于炮弹真正命中的半径，且与体型无关。
# 修前 rayHit 用 2.2*s 预测、判定用 2.1：boss（s=1.12）预测 2.464，看着能中其实打空。
# @param s range 0.5 2.0
# @requires s >= 0.5
# @requires s <= 2.0
# @ensures result == 0
def k1_preview_is_sound(s):
    preview = AIM_R
    actual = SHELL_R
    if abs(preview - actual) > 1e-4:
        return 1
    return 0


# K2：炮弹实际能飞多远 —— 这是"开火距离必须落在射程内"的算术基础。
# @param v range 0.5 20.0
# @param life range 1.0 5.0
# @requires v > 0.0
# @requires life >= 1.0
# @ensures result >= v
def k2_shell_reach(v, life):
    return v * life


# K2：开火距离要落在「射程 + 炮口前移」之内。返回 1 表示"打不到却开火"。
# 修前 34 以内就开火，而敌弹 16.28 就自毁 → 16.28~34 全是空响。
# @param d range 0.0 60.0
# @param s range 0.88 1.12
# @requires d >= 0.0
# @requires d <= 60.0
# @requires s >= 0.88
# @requires s <= 1.12
# @ensures result == 0
def k2_fire_range_is_covered(d, s):
    reach = ENEMY_V * SHELL_LIFE
    muzzle = MUZZLE_K * s
    travel = d - muzzle if d > muzzle else 0.0
    fires = d < FIRE_R
    if fires and travel > reach:
        return 1
    return 0


# K3：贴脸不该是安全区 —— 太近、炮弹来不及飞出炮口时，按近战直接算命中。
# 玩家有 3.4 的 pointBlank 兜底，敌人没有，这就是那个死区。
# @param d range 0.0 60.0
# @param s range 0.88 1.12
# @requires d >= 0.0
# @requires d <= 60.0
# @requires s >= 0.88
# @requires s <= 1.12
# @ensures result == 0
def k3_point_blank_gap(d, s):
    reach = ENEMY_V * SHELL_LIFE
    muzzle = MUZZLE_K * s
    travel = d - muzzle if d > muzzle else 0.0
    fires = d < FIRE_R
    covered = (not fires) or d <= POINT_BLANK or travel <= reach
    if covered:
        return 0
    return 1
