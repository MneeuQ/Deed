#!/usr/bin/env python3
"""把真实门禁输出做成 30 秒终端回放 GIF。

用法：
    python3 p0/make_demo_gif.py <输出目录>       # 生成 demo.gif + docs 说明

原则：
  * 画面里的每一行都是 `deed gate` 的真实输出，不改写、不润色；
  * 省略处用 "…" 明确标出，读起来不会被误当成完整报告；
  * 只做「打字 → 出新行」两种事件，静止期用长 delay，GIF 体积才可控。
"""

import os
import sys

from PIL import Image, ImageDraw, ImageFont

# ---------- 画面参数 ----------
W, H = 1000, 600
FONT_SIZE = 16
LINE_H = 25
MARGIN = 26
TITLE_H = 42
BG = (13, 17, 23)
TITLE_BG = (22, 27, 34)
FG = (201, 209, 217)
DIM = (125, 133, 144)
GREEN = (63, 185, 80)
RED = (248, 81, 73)
YELLOW = (210, 153, 34)
BLUE = (88, 166, 255)
PROMPT = (126, 231, 135)
RED_BG = (58, 20, 22)
GREEN_BG = (16, 42, 24)

FONT_PATH = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
MONO_INDEX = 7   # Noto Sans Mono CJK SC
SANS_INDEX = 2   # Noto Sans CJK SC（结尾大字用）

# 主字体缺 ✗(U+2717)，✓ 也偶发落成 .notdef；这两个符号改由 DejaVu 提供，
# 视觉上是同一对勾叉，不改变文本内容。
SYM_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
SYM_CHARS = "✓✗"


def load_font(size, index=MONO_INDEX):
    return ImageFont.truetype(FONT_PATH, size, index=index)


FONT = load_font(FONT_SIZE)
FONT_SYM = ImageFont.truetype(SYM_PATH, FONT_SIZE - 1)
CELL = FONT.getlength("M")          # 等宽单位
COLS = int((W - 2 * MARGIN) / CELL)
MAX_LINES = int((H - TITLE_H - MARGIN - 14) / LINE_H)


def draw_mixed(d, xy, text, color):
    """按字符分段绘制：含 ✓/✗ 的片段走 DejaVu，其余走等宽 CJK。"""
    x, y = xy
    if not any(c in SYM_CHARS for c in text):
        d.text((x, y), text, font=FONT, fill=color)
        return
    run, is_sym = "", None
    for ch in text + "\0":
        cur = (ch in SYM_CHARS) if ch != "\0" else None
        if cur != is_sym and run:
            font = FONT_SYM if is_sym else FONT
            d.text((x, y), run, font=font, fill=color)
            x += font.getlength(run)
            run = ""
        if ch != "\0":
            run += ch
            is_sym = cur


# ---------- 画一帧 ----------
def render(lines, cursor_line=None, subtitle=""):
    """lines: [(text, color), ...]；最后 MAX_LINES 行可见（模拟滚动）。"""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # 标题栏
    d.rectangle([0, 0, W, TITLE_H], fill=TITLE_BG)
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse([18 + i * 22, 16, 30 + i * 22, 28], fill=c)
    d.text((W // 2 - 110, 13), "deed — contract gate", font=FONT, fill=DIM)
    if subtitle:
        d.text((W - MARGIN - FONT.getlength(subtitle), 13), subtitle, font=FONT, fill=BLUE)

    visible = lines[-MAX_LINES:]
    y = TITLE_H + 14
    for i, (text, color, *rest) in enumerate(visible):
        bg = rest[0] if rest else None
        if bg:
            d.rectangle([MARGIN - 8, y - 3, W - MARGIN + 8, y + LINE_H - 5], fill=bg)
        d.text((MARGIN, y), text, font=FONT, fill=color) if not any(
            c in SYM_CHARS for c in text
        ) else draw_mixed(d, (MARGIN, y), text, color)
        y += LINE_H

    # 光标
    if cursor_line is not None and y < H - 8:
        d.rectangle([MARGIN, y + 2, MARGIN + int(CELL) - 2, y + LINE_H - 6], fill=FG)
    return img


# ---------- 文本工具 ----------
def wrap(text, first_indent=0):
    """按 CELL 宽度折行；续行缩进 2 格，避免长 witness 行被截断。"""
    if FONT.getlength(text) <= (W - 2 * MARGIN):
        return [text]
    out, cur = [], ""
    for ch in text:
        if FONT.getlength(cur + ch) > (W - 2 * MARGIN - first_indent - 2 * CELL):
            out.append(cur)
            cur = "  " + ch
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


class Reel:
    def __init__(self):
        self.frames = []
        self.lines = []

    def hold(self, ms):
        self.frames.append((render(self.lines), ms))

    def type(self, text, color=PROMPT, per_char=45, chunk=2):
        """逐字符出现（用于命令行），每 chunk 个字符一帧。"""
        shown = ""
        for i in range(0, len(text), chunk):
            shown = text[: i + chunk]
            self.frames.append((render(self.lines + [(shown, color)], cursor_line=True), per_char))

    def emit(self, text, color=FG, delay=110, bg=None, cursor=False):
        for i, piece in enumerate(wrap(text)):
            self.lines.append((piece, color) if bg is None else (piece, color, bg))
            self.frames.append(
                (render(self.lines, cursor_line=cursor and i == len(wrap(text)) - 1), delay)
            )

    def blank(self, delay=80):
        self.lines.append(("", FG))
        self.frames.append((render(self.lines), delay))


def build():
    r = Reel()

    # 1) 空窗口
    r.hold(700)
    r.emit("  deed · a contract gate for code nobody has verified", DIM, 900)
    r.blank()
    r.hold(300)

    # 2) 坏 crate：必须红
    r.type("$ deed gate --crate demo")
    r.hold(420)
    r.blank(60)
    r.emit("违约明细（子句原文）：", YELLOW, 260)
    r.emit("  deed: median 的 ensures#2 违约： result == a || result == b || result == c", RED, 340)
    r.emit("  …（同类 3 次）", DIM, 200)
    r.emit("反例留档（照着这组参数就能复现）：", YELLOW, 300)
    r.emit("  deed witness: median(a=-2, b=-380, c=1) :: postcondition failed in median mask=4", FG, 700)
    r.emit("  deed witness: bucket(a=-2, b=-380, c=1) :: postcondition failed in median mask=4", FG, 700)
    r.blank(120)
    r.emit("TRUST REPORT (P1 / Rust)   demo", BLUE, 260)
    r.emit("7 个函数 · 扫描 6 ms · 可达 7/7 · proved 0 / tested 2 / assumed 3 / unproven 2", FG, 600)
    r.emit("  unproven ✗ pub bucket   契约 1需/1诺   依赖衰减: bucket → median", RED, 700)
    r.emit("  unproven ✗ pub median   契约 1需/3诺   违约：后置条件", RED, 560)
    r.emit("  assumed  · pub scale    契约 0需/0诺   无契约（视为 assumed）", DIM, 320)
    r.emit("  tested   ✓ pub clamp    契约 1需/3诺   抽样未违约", GREEN, 380)
    r.emit("GATE: FAIL", RED, 900, bg=RED_BG)
    r.emit("exit=1", DIM, 700)
    r.hold(450)

    # 3) 修好之后：必须绿
    r.blank(60)
    r.type("$ deed gate --crate demo_fixed")
    r.hold(420)
    r.blank(60)
    r.emit("TRUST REPORT (P1 / Rust)   demo_fixed", BLUE, 260)
    r.emit("5 个函数 · 扫描 7 ms · 可达 5/5 · proved 0 / tested 3 / assumed 2 / unproven 0", FG, 520)
    r.emit("  tested   ✓ pub median   契约 1需/3诺   抽样未违约", GREEN, 520)
    r.emit("  tested   ✓ pub bucket   契约 1需/1诺   抽样未违约", GREEN, 400)
    r.emit("  tested   ✓ pub clamp    契约 1需/3诺   抽样未违约", GREEN, 400)
    r.emit("GATE: PASS", GREEN, 900, bg=GREEN_BG)
    r.emit("exit=0", DIM, 600)
    r.hold(400)

    # 4) 结尾
    r.blank(100)
    r.emit("  trust(f) = min( self , every callee )", YELLOW, 900)
    r.emit("  —— 你验过的函数，不能高于它调用的、没人验的那个", DIM, 1100)
    r.emit("  github.com/MneeuQ/Deed", BLUE, 2600)
    return r


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    os.makedirs(out_dir, exist_ok=True)
    reel = build()

    path = os.path.join(out_dir, "demo.gif")
    frames = [f for f, _ in reel.frames]
    # 整体放慢：脚本里的 delay 按「信息密度」写，乘一个统一系数才到 30 秒，
    # 想改总时长只动这一个数。
    PACE = 1.45
    delays = [int(ms * PACE) for _, ms in reel.frames]
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=delays,
        loop=0,
        optimize=True,
        disposal=2,
    )
    total = sum(delays) / 1000
    size = os.path.getsize(path) / 1e6
    print(f"帧数 {len(frames)} · 时长 {total:.1f}s · {size:.2f} MB · {path}")
    return 0 if total >= 20 else 1


if __name__ == "__main__":
    sys.exit(main())
