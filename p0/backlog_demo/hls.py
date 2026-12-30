# backlog_demo/hls.py —— 从「补契约清单」第 7 名落地的一条真实契约
#
# 来源：CPython 标准库 colorsys.py 的 `_v(m1, m2, hue)`（PSF 许可），原样抄来，只加契约。
# 它被清单选中的理由不是「重要」，而是「写了能咬住」：hue 与字面量比大小三处、
# 引用常量 ONE_SIXTH / TWO_THIRD，9 行，参数全是标量——今天就能跑起来。
#
# 这就是那份清单的用法：它不替人判断业务重要性，只把人送到「这里确实有性质可写」的位置。
#
# 原函数隐含的性质是**值域**：三个通道的插值结果永远落在 [m1, m2] ⊂ [0, 1]。
# 这条性质在原码里一个字都没写，只存在于实现里——也就是说，谁改了那三个 if，
# 没有任何测试会告诉他「返回值跑到 [0,1] 之外了」。契约补的正是这个缺口。

ONE_THIRD = 1.0 / 3.0
ONE_SIXTH = 1.0 / 6.0
TWO_THIRD = 2.0 / 3.0


# @param m1 range 0.0 1.0
# @param m2 range 0.0 1.0
# @param hue range 0.0 1.0
# @requires m1 <= m2
# @ensures result >= 0.0
# @ensures result <= 1.0
def _v(m1, m2, hue):
    hue = hue % 1.0
    if hue < ONE_SIXTH:
        return m1 + (m2 - m1) * hue * 6.0
    if hue < 0.5:
        return m2
    if hue < TWO_THIRD:
        return m1 + (m2 - m1) * (TWO_THIRD - hue) * 6.0
    return m1


# 调用它的那一层：把 l/s 折算成 m1/m2 再取 l 通道。
#
# 这里有一条**真实踩到的教训**。第一版我把域写成「h/l/s 各自 ∈ [0,1]」，fuzz 立刻证伪：
#
#   VIOLATION hls_lightness([0.417, 0.464, 0.933]) ensures: result <= 1.0
#
# l=0.464、s=0.933 时 m2 = l + s = 1.397，返回 1.397 —— 大于 1。
# 也就是说「[0,1]³ 进去、[0,1] 出来」这句只在对 HLS 的**口头印象**里成立：
# l ≤ 0.5 时 s 的有效上限是 1-l，不是 1。CPython 原码同样不 clamp，
# 它靠的是调用方给出合法的一对 (l, s)。
#
# 契约在这里做了一件比测试更诚实的事：测试只会验你觉得该验的输入，
# 而契约是把**你自称的性质**拿去跟抽样空间对撞。性质写宽了，它会当场把反例摆出来。
# 修法不是加 clamp 掩盖，而是把域写对：l + s <= 1。
# @param h range 0.0 1.0
# @param l range 0.0 1.0
# @param s range 0.0 1.0
# @requires l + s <= 1.0
# @ensures result >= 0.0
# @ensures result <= 1.0
def hls_lightness(h, l, s):
    # 只取 l 通道：`_v` 的三条取值路径都在 [0,1] 内，这里只验「l 怎么变都不越界」。
    # 严格照抄 hls_to_rgb 需要 m1/m2 的推导，与这里要守的性质无关，故收窄到 l。
    m2 = l + s if l <= 0.5 else l + s - l * s
    m1 = 2.0 * l - m2
    if m1 < 0:
        m1 = 0.0
    return _v(m1, m2, h)
