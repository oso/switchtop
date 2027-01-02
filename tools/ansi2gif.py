#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Olivier Sobrie <olivier@sobrie.be>
"""Render terminal captures with ANSI colors (tmux capture-pane -e) to a GIF."""

import argparse
import re

from PIL import Image, ImageDraw, ImageFont

BG = (30, 32, 38)
FG = (220, 223, 228)
TITLE_BG = (44, 47, 54)
TITLE_FG = (150, 155, 165)
COLORS = {30: BG, 31: (240, 98, 98), 32: (126, 211, 120),
          33: (229, 192, 123), 34: (97, 175, 239), 35: (198, 120, 221),
          36: (86, 182, 194), 37: FG}
BUTTONS = [(255, 95, 86), (255, 189, 46), (39, 201, 63)]
SGR = re.compile(r"(\x1b\[[0-9;]*m)")
PAD = 18
BAR = 34
SCALE = 2
LINE_HEIGHT = 1.35
BRAILLE = range(0x2800, 0x2900)
# Column and row of the dot of each bit of a braille character
BRAILLE_DOTS = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (0, 3), (1, 3)]


def default_style():
    return {"bold": False, "dim": False, "reverse": False, "fg": FG}


def apply_sgr(style, params):
    for code in map(int, (params or "0").split(";")):
        if code == 0:
            style = default_style()
        elif code == 1:
            style["bold"] = True
        elif code == 2:
            style["dim"] = True
        elif code == 7:
            style["reverse"] = True
        elif code == 39:
            style["fg"] = FG
        elif code in COLORS:
            style["fg"] = COLORS[code]
    return style


def colors(style):
    fg = style["fg"]
    if style["dim"]:
        fg = tuple(int(v * 0.55 + b * 0.45) for v, b in zip(fg, BG))
    return (BG, fg) if style["reverse"] else (fg, None)


def draw_title_bar(draw, width, title, font):
    draw.rectangle([0, 0, width, BAR * SCALE], fill=TITLE_BG)
    y = BAR * SCALE // 2
    radius = 6 * SCALE
    for i, color in enumerate(BUTTONS):
        x = (PAD + 8 + i * 22) * SCALE
        draw.ellipse([x - radius, y - radius, x + radius, y + radius],
                     fill=color)
    draw.text(((width - font.getlength(title)) / 2, y), title, font=font,
              fill=TITLE_FG, anchor="lm")


def draw_braille(draw, char, x, y, cell_w, cell_h, fill):
    """Draw the dots, as many monospace fonts do not have them."""
    radius = cell_w / 6
    for bit, (col, row) in enumerate(BRAILLE_DOTS):
        if (ord(char) - BRAILLE.start) >> bit & 1:
            dot_x = x + (col + 0.5) * cell_w / 2
            dot_y = y + (row + 0.5) * cell_h / 4
            draw.ellipse([dot_x - radius, dot_y - radius,
                          dot_x + radius, dot_y + radius], fill=fill)


def draw_line(draw, line, y, cell_w, cell_h, fonts):
    style = default_style()
    col = 0
    for token in SGR.split(line):
        match = SGR.fullmatch(token)
        if match:
            style = apply_sgr(style, match.group(1)[2:-1])
            continue
        for char in token:
            x = PAD * SCALE + col * cell_w
            fg, bg = colors(style)
            if bg:
                draw.rectangle([x, y, x + cell_w + 1, y + cell_h], fill=bg)
            if ord(char) in BRAILLE:
                draw_braille(draw, char, x, y, cell_w, cell_h, fg)
            elif char != " ":
                draw.text((x, y + cell_h / 2), char, anchor="lm", fill=fg,
                          font=fonts[style["bold"]])
            col += 1


def render(lines, cols, title, font_path, bold_path, size):
    fonts = {False: ImageFont.truetype(font_path, size * SCALE),
             True: ImageFont.truetype(bold_path, size * SCALE)}
    cell_w = fonts[False].getlength("M")
    cell_h = int(size * SCALE * LINE_HEIGHT)
    width = int(cols * cell_w + 2 * PAD * SCALE)
    height = int(len(lines) * cell_h + (2 * PAD + BAR) * SCALE)
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw_title_bar(draw, width, title, fonts[False])
    for row, line in enumerate(lines):
        y = (BAR + PAD) * SCALE + row * cell_h
        draw_line(draw, line, y, cell_w, cell_h, fonts)
    return image.resize((width // SCALE, height // SCALE), Image.LANCZOS)


def save_gif(images, output, frame_ms):
    width, height = images[0].size
    strip = Image.new("RGB", (width, height * len(images)))
    for i, image in enumerate(images):
        strip.paste(image, (0, i * height))
    palette = strip.quantize(256, dither=Image.Dither.NONE)
    frames = [image.quantize(palette=palette, dither=Image.Dither.NONE)
              for image in images]
    frames[0].save(output, save_all=True, append_images=frames[1:],
                   duration=frame_ms, loop=0, optimize=True)


def read_lines(path, rows):
    with open(path) as f:
        lines = f.read().split("\n")[:rows]
    return lines + [""] * (rows - len(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", metavar="input",
                        help="ANSI capture file, one per frame")
    parser.add_argument("output", help="GIF file to write")
    parser.add_argument("--cols", type=int, default=120,
                        help="terminal width in columns")
    parser.add_argument("--rows", type=int, default=36,
                        help="terminal height in rows")
    parser.add_argument("--frame-ms", type=int, default=2000,
                        help="duration of a frame in milliseconds")
    parser.add_argument("--title", default="", help="window title")
    parser.add_argument("--font", required=True,
                        help="monospace font file")
    parser.add_argument("--bold-font", help="bold monospace font file")
    parser.add_argument("--size", type=int, default=15, help="font size")
    args = parser.parse_args()

    images = [render(read_lines(path, args.rows), args.cols, args.title,
                     args.font, args.bold_font or args.font, args.size)
              for path in args.inputs]
    save_gif(images, args.output, args.frame_ms)


if __name__ == "__main__":
    main()
