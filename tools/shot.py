"""Draws an explorer as a picture, for the README and for looking at without a terminal."""
from PIL import Image, ImageDraw, ImageFont

CELL = 14, 28


def font(bold=False):
    for path in ("/System/Library/Fonts/Menlo.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(path, 23)
        except OSError:
            continue
    return ImageFont.load_default(23)


def shot(v, cols, rows):
    if v.size != (cols, rows) or v.cell != CELL:
        v.resize(cols, rows, CELL)
    while v.settle(1.0):
        pass
    w, h, px = v.picture(1.0)
    im = Image.new("RGB", (cols * CELL[0], rows * CELL[1]), (25, 25, 25))
    im.paste(Image.frombytes("RGBA", (w, h), px.tobytes()).convert("RGB"), (v.left * CELL[0], v.top * CELL[1]))
    g, face = ImageDraw.Draw(im), font()
    ch, fg, bg = v.frame(blocks=False)
    for r in range(rows):
        for c in range(cols):
            x, y = c * CELL[0], r * CELL[1]
            if tuple(bg[r, c]) != (25, 25, 25):
                g.rectangle((x, y, x + CELL[0] - 1, y + CELL[1] - 1), fill=tuple(int(q) for q in bg[r, c]))
    for r in range(rows):
        for c in range(cols):
            if ch[r, c] == "█":
                x, y = c * CELL[0], r * CELL[1]
                g.rectangle((x, y, x + CELL[0] - 1, y + CELL[1] - 1), fill=tuple(int(q) for q in fg[r, c]))
            elif ch[r, c].strip():
                g.text((c * CELL[0], (r + 0.73) * CELL[1]), ch[r, c], tuple(int(q) for q in fg[r, c]), face, anchor="ls")
    return im
