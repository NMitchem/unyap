"""Real type: the system's fonts on a Mac, DejaVu or Pillow's own elsewhere."""
import functools, os

from PIL import ImageFont

MAC = "/System/Library/Fonts/"
LINUX = "/usr/share/fonts/truetype/dejavu/"
SPARE = [MAC + "Supplemental/Arial Unicode.ttf", MAC + "Apple Symbols.ttf", LINUX + "DejaVuSans.ttf"]


@functools.lru_cache(None)
def font(size, weight=400, code=False, italic=False):
    size = max(6, round(size))
    if code:
        paths = [MAC + "SFNSMono.ttf", MAC + "Menlo.ttc", LINUX + "DejaVuSansMono.ttf"]
    else:
        paths = [MAC + ("SFNSItalic.ttf" if italic else "SFNS.ttf"), LINUX + ("DejaVuSans-Bold.ttf" if weight >= 600 else "DejaVuSans.ttf")]
    for path in filter(os.path.exists, paths):
        f = ImageFont.truetype(path, size)
        try:
            want = {b"Weight": weight, b"Optical Size": min(96, max(17, size / 2))}
            f.set_variation_by_axes([min(max(want.get(a["name"], a["default"]), a["minimum"]), a["maximum"]) for a in f.get_variation_axes()])
        except (OSError, NotImplementedError):
            pass                        # not a variable font
        return f
    return ImageFont.load_default(size)


@functools.lru_cache(None)
def spares(size):
    return [ImageFont.truetype(p, size) for p in SPARE if os.path.exists(p)]


@functools.lru_cache(100_000)
def has(f, c):
    """Whether the font can draw the character, going by its picture for a character no font has."""
    return c.isspace() or c < "\u0250" or bytes(f.getmask(c)) != bytes(f.getmask("\U0010fffe"))


def split(text, f):
    """The text in runs, each with a font that has its characters."""
    if text.isascii():
        return [(text, f)]
    runs = []
    for c in text:
        if c in "\ufe0f\u200d\u200b":
            continue
        g = f if has(f, c) else next((s for s in spares(round(f.size)) if has(s, c)), f)
        if runs and runs[-1][1] is g:
            runs[-1][0] += c
        else:
            runs.append([c, g])
    return [tuple(r) for r in runs]


@functools.lru_cache(200_000)
def width(text, f):
    return sum(g.getlength(t) for t, g in split(text, f))


def draw(g, x, y, text, f, fill):
    """Draw on a baseline."""
    for t, face in split(text, f):
        g.text((x, y), t, fill, face, anchor="ls")
        x += face.getlength(t)
