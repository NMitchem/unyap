"""A document as a small page you can walk through: every word is a tiny bar, in reading order, in the color of its part.

Point at a line to see what it says, click to go in. This module knows how to draw and move; what the parts are, and what is
said about them, comes from outside.
"""
import base64, os, re, select, signal, struct, sys, termios, time, tty, unicodedata, zlib, fcntl
from multiprocessing import shared_memory
import numpy as np

rgb = lambda h: np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32)
SURFACE, PAPER, INK, INK2, ROW = rgb("#191919"), rgb("#262627"), rgb("#efefef"), rgb("#9c9c9c"), rgb("#333333")
ASK, NEW = rgb("#ffb84d"), rgb("#5cb2ff")
# Neighbors in this order stay apart for color-blind readers on this background.
COLORS = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
GREY = "#7a7a7a"
LETTERS, MARGIN = 66, 4         # letters on a line of the small page, and beside it
PITCH = [*range(18, 1, -1), 1.5]                            # pixels from line to line, largest first


class Node:
    """A thing with a size. `say` is a few words about it, `more` the full line shown when it is pointed at."""

    def __init__(self, name, size=1, kids=(), say="", more="", color=None, fade=0.0, data=None):
        self.name, self.size, self.kids, self.say, self.more, self.color, self.fade, self.data, self.parent = name, size, list(kids), say, more, color, fade, data, None

    @property
    def mark(self):
        """What it is known by when the parts change."""
        return self.name if self.data is None else self.data

    def path(self):
        out, n = [], self
        while n.parent:
            out.append(n.mark)
            n = n.parent
        return out[::-1]


def cells(text):
    return sum(0 if unicodedata.combining(c) or c in "\u200b\u200d\ufe0f" else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def wrap(text, room, most=99, first=None):
    """Lines of at most `room` letters, `first` for the first one. What doesn't fit in `most` lines ends in an ellipsis."""
    lines, words = [""], text.split()
    for i, w in enumerate(words):
        wide = first if first and len(lines) == 1 else room
        if lines[-1] and len(lines[-1]) + 1 + len(w) > wide:
            if len(lines) == most:
                lines[-1] = clip(lines[-1] + " " + " ".join(words[i:]), wide)
                break
            lines.append("")
            wide = room
        lines[-1] = clip((lines[-1] + " " + w).strip(), wide)
    return lines


def mix(a, b, t):
    return a + (b - a) * t


def ease(t):
    t = min(max(t, 0.0), 1.0)
    return 4 * t**3 if t < 0.5 else 1 - (2 - 2 * t)**3 / 2


def ease_out(t):
    return 1 - (1 - min(max(t, 0.0), 1.0))**3


def clip(s, n):
    return s if len(s) <= n else s[:max(0, n - 1)].rstrip() + "…"


class Explorer:
    """Subclass it to say what the numbers mean: see amount(), title(), facts(), below() and act()."""
    keys = short = "click: go in   esc: back   q: quit"
    everything = "Everything"
    lines = 1                           # rows for each thing in the list, at most: more than one leaves room for a sentence
    head = 2                            # rows for the title

    def __init__(self, root):
        self.size, self.note, self.cell = None, "", (10, 20)
        self.reveal, self.done = 1.0, False
        self.hits, self.taps, self.listing = {}, {}, (0, 0)     # what can be clicked beside the page, by row
        self.first_row = 0
        self.small = False              # True: the page is a narrow map at the side, and page() has the rest of the pane
        self.typing = None              # text being typed: then every key goes to typed()
        self.plant(root)

    # ---- what a tool fills in

    def amount(self, n):
        return f"{n.size:,}"

    def title(self):
        return ""

    def facts(self):
        return ""

    def sheets(self):
        """What is written on each sheet: lists of (node, kind, text, indent). Kinds: title, text, item, code."""
        return []

    def flag(self, n):
        """The color of a mark in the margin beside something, or None."""

    def below(self, n):
        """Lines under the list: (text, color), or (text, color, value) for a line that can be clicked. What follows a None is
        only shown if there is room left over."""
        return []

    def tap(self, value):
        """A line under the list was clicked."""

    def quit(self):
        self.done = True

    def back(self):
        """Going back from the outermost place. Anything but None means that the tool took care of it."""

    def act(self, n):
        """Right-click, or o. Returns what to tell the person."""
        return ""

    def enter(self, n):
        """Called before going into something. True if the tool took care of it."""
        return False

    def key(self, name):
        """A key the explorer doesn't know. True if the screen has to be drawn again."""
        return False

    def page(self, put, rows, cols):
        """Draws everything beside the map while the page is small. put(row, column, text, color, background)"""

    def wheel(self, way):
        """The wheel turned: 1 is down, -1 is up."""

    def arrow(self, way):
        """An arrow key, as one of "ABCD" (up, down, right, left). True if the tool took care of it."""
        return False

    def typed(self, text):
        """What was typed while `typing` is set."""

    def signal(self):
        """Something to tell the terminal besides the picture, such as that the person is needed here."""
        return b""

    def rest(self):
        """What is lit when nothing is pointed at."""
        return None

    def shrink(self, small):
        if self.small != small:
            self.small = small
            if self.size:
                self.resize(*self.size, self.cell)

    # ---- the tree

    def plant(self, root):
        self.root, self.nodes, base = root, [], []

        def place(n, depth, color):
            n.id, n.depth = len(self.nodes), depth
            self.nodes.append(n)
            base.append(mix(color, PAPER, n.fade))
            for j, k in enumerate(n.kids):
                k.parent = n
                place(k, depth + 1, rgb(k.color) if k.color else rgb(COLORS[j]) if depth == 0 and j < len(COLORS) else rgb(GREY) if depth == 0 else color)
            n.last = len(self.nodes)                        # everything inside it comes before this

        place(root, 0, rgb(GREY))
        self.base = np.array(base, dtype=np.float32)
        self.color = self.base.copy()
        self.focus, self.pick, self.drawn = root, None, None

    def update(self, root):
        """The parts changed: stay in the same place if it still exists, and let the colors change slowly."""
        focus, pick = self.focus.path(), self.pick and self.pick.path()
        old = {n.mark: self.color[n.id] for n in self.nodes}
        self.plant(root)
        for n in self.nodes:
            if n.mark in old:
                self.color[n.id] = old[n.mark]
        self.focus = self.find(focus) or root
        self.pick = self.find(pick) if pick else None

    def find(self, path):
        n = self.root
        for mark in path:
            n = next((k for k in n.kids if k.mark == mark), None)
            if n is None:
                return None
        return n

    # ---- where things are

    def resize(self, cols, rows, cell=(10, 20)):
        self.size, self.cell, self.drawn = (cols, rows), cell, None
        self.wide = self.small or cols >= 84
        if self.small:
            self.left, self.top, self.room = 1, 1, (max(8, min(24, cols // 5)), rows - 3)
        elif self.wide:
            self.left, self.top, self.room = 1, self.head, (cols - 46, rows - self.head - 2)
        else:
            self.left, self.top, self.room = 1, self.head, (cols - 2, max(6, rows - self.reserve() - self.head))

    def reserve(self):
        """Rows kept free for words when they go under the page."""
        return 6 + min(9, max(4, len(self.root.kids))) * min(2, self.lines)

    @property
    def box(self):
        """The picture's columns and rows."""
        return self.draft()["box"]

    def draft(self):
        """The page as pixels that say what they belong to, so that changing colors is quick."""
        if self.drawn:
            return self.drawn
        cw, ch = self.cell
        W, H = round(self.room[0] * cw), round(self.room[1] * ch)
        sheets = [lines_of(sheet) for sheet in self.sheets()] or [[]]
        n = len(self.nodes)
        if len(sheets) == 1:                                # one document, on as many pages as it takes
            rows = sheets[0]
            good = ch * 0.28                                # lines closer than this only if there is no other way
            fits = []
            for pitch in PITCH:
                wide, pad = round((LETTERS + 2 * MARGIN) * pitch / 2.2), round(max(3, 1.4 * pitch))
                fit = max(1, int((H - 2 * pad) // pitch))
                gap = max(3, round(pitch * 1.2))
                pages = max(1, -(-len(rows) // fit))
                if pages * wide + (pages - 1) * gap <= W:
                    fits.append((pages, pitch, wide, pad, fit, gap))
            if fits:                                        # as few pages as possible, then as large as possible
                pages, pitch, wide, pad, fit, gap = min((f for f in fits if f[1] >= good), default=fits[0], key=lambda f: (f[0], -f[1]))
            else:                                           # too long even so: leave lines out evenly
                pages = max(1, (W + gap) // (wide + gap))
                rows = [rows[int(i * len(rows) / (pages * fit))] for i in range(pages * fit)]
            tall = round((fit if pages > 1 else max(1, len(rows))) * pitch) + 2 * pad
            places = [(i * (wide + gap), 0, rows[i * fit:(i + 1) * fit]) for i in range(pages)]
        else:                                               # several documents: the start of each, side by side
            gap = round(cw)
            best = max(range(1, len(sheets) + 1), key=lambda k: min((W + gap) / k - gap, ((H + gap) / -(-len(sheets) // k) - gap) / 1.3))
            high = -(-len(sheets) // best)
            wide = int(min((W + gap) / best - gap, ((H + gap) / high - gap) / 1.3))
            pitch, tall = wide * 2.2 / (LETTERS + 2 * MARGIN), int(wide * 1.3)
            pad = round(max(3, 1.4 * pitch))
            fit = max(1, int((tall - 2 * pad) // pitch))
            places = [(i % best * (wide + gap), i // best * (tall + gap), rows[:fit]) for i, rows in enumerate(sheets)]
        box = min(self.room[0], int(np.ceil(max(x for x, _, _ in places) + wide) / cw + 0.999)), min(self.room[1], int((max(y for _, y, _ in places) + tall) / ch + 0.999))
        w, h = round(box[0] * cw), round(box[1] * ch)
        px, line, when = np.full((h, w), 3 * n, np.int32), np.full((h, w), -1, np.int32), np.zeros((h, w), np.float32)
        letter, thick = pitch / 2.2, max(1, round(pitch * 0.56))
        for i, (x, y, rows) in enumerate(places):
            sheet = slice(y, y + tall), slice(x, x + wide)
            px[sheet] = 3 * n + 1
            for a in range(4):                              # soft corners
                px[[y + a, min(h - 1, y + tall - 1 - a)], x:x + 4 - a] = 3 * n
                px[[y + a, min(h - 1, y + tall - 1 - a)], x + wide - 4 + a:x + wide] = 3 * n
            start = 0.0 if len(places) == 1 or len(sheets) > 1 else i / len(places)
            when[sheet] = (start + np.arange(px[sheet].shape[0]) / tall / (1 if start == 0.0 and len(sheets) > 1 else len(places)))[:, None]
            for j, (node, kind, words) in enumerate(rows):
                t = y + pad + round(j * pitch)
                if t >= h:
                    break
                line[t:y + pad + round((j + 1) * pitch), x:x + wide] = node.id
                b = t + thick + (1 if kind == "title" and pitch >= 5 else 0)
                mark = self.flag(node) if words else None
                if mark is not None:
                    px[t:y + pad + round((j + 1) * pitch), x + round(letter):x + round(letter) + max(2, round(letter))] = 3 * n + (3 if mark is ASK else 2)
                shade = node.id + n * {"title": 1, "code": 2}.get(kind, 0)
                for a, z in words:
                    a = x + round((MARGIN + a) * letter)
                    px[t:b, a:max(a + 1, x + round((MARGIN + z) * letter))] = shade
        self.drawn = dict(box=box, px=px, line=line, when=when)
        return self.drawn

    def picture(self):
        """The page as (width, height, RGBA pixels)."""
        d = self.draft()
        paint = np.concatenate([self.color, mix(self.color, INK, 0.45), mix(self.color, PAPER, 0.15), [SURFACE, PAPER, NEW, ASK]])
        table = np.full((len(paint), 4), 255, np.uint8)
        table[:, :3] = paint.round()
        table = table.view(np.uint32).ravel()
        px = d["px"]
        if self.reveal < 1:                                 # it is written from the top
            n = 3 * len(self.nodes)
            px = np.where((d["when"] > ease(self.reveal)) & (px != n), n + 1, px)
        return px.shape[1], px.shape[0], table[px].ravel()

    def target(self):
        p = self.pick or (self.focus if self.focus is not self.root else None)
        if p is None or p is self.root:
            return self.base
        if not p.kids and p.parent is not self.root:
            p = p.parent                                    # pointing at a paragraph lights its section
        c = mix(self.base, PAPER, 0.72)
        c[p.id:p.last] = self.base[p.id:p.last]
        if self.pick or self.small:
            c[p.id:p.last] = mix(c[p.id:p.last], INK, 0.12)
        return c

    def settle(self, k):
        """Move the colors toward their goal; True while they are still moving."""
        t = self.target()
        self.color = t.copy() if np.abs(t - self.color).max() < 3 else mix(self.color, t, k)
        return not np.array_equal(self.color, t)

    def frame(self, blocks=True):
        """The whole pane as (characters, ink, background). Without blocks, only the words around the picture."""
        cols, rows = self.size
        ch = np.full((rows, cols), " ")
        fg = np.broadcast_to(INK, (rows, cols, 3)).copy()
        bg = np.broadcast_to(SURFACE, (rows, cols, 3)).copy()
        across, tall = self.box
        if blocks:
            w, h, px = self.picture()
            px = px.view(np.uint8).reshape(h, w, 4)[:, :, :3].astype(np.float32)
            ys, xs = np.linspace(0, h, tall * 2 + 1).astype(int)[:-1], np.linspace(0, w, across + 1).astype(int)[:-1]
            px = np.add.reduceat(np.add.reduceat(px, ys, axis=0), xs, axis=1)
            px /= (np.diff([*ys, h])[:, None] * np.diff([*xs, w])[None, :])[:, :, None]
            high, wide = min(tall, rows - self.top), min(across, cols - self.left)
            at = (slice(self.top, self.top + high), slice(self.left, self.left + wide))
            ch[at] = "▀"
            fg[at], bg[at] = px[0::2][:high, :wide], px[1::2][:high, :wide]

        def put(r, c, text, color=INK, back=None):
            if not 0 <= r < rows:
                return
            for t in text:
                wide = cells(t)
                if not wide:
                    continue
                if 0 <= c and c + wide <= cols:
                    ch[r, c], fg[r, c] = t, color
                    if wide == 2:
                        ch[r, c + 1] = ""
                    if back is not None:
                        bg[r, c:c + wide] = back
                c += wide

        self.hits, self.taps = {}, {}
        if self.small:
            self.listing = (self.left + across + 1, cols)
            self.page(put, rows, cols)
            return ch, fg.round().astype(np.uint8), bg.round().astype(np.uint8)
        n = self.pick or self.focus
        facts = self.facts()
        lead = wrap(self.title(), cols - 2, max(2, self.head - 1), cols - 5 - len(facts) if len(facts) + 30 < cols else None)
        for i, line in enumerate(lead):
            put(i, 1, line)
        if len(facts) + 30 < cols:
            put(0, cols - len(facts) - 1, facts, INK2)

        # list of what is inside the current place; this doubles as the legend
        if self.wide:
            r, c, width, last = self.head + 1, self.left + across + 3, min(76, cols - self.left - across - 5), rows - 2
        else:
            r, c, width, last = self.top + tall + 1, 2, cols - 4, rows - 2
        trail, t = [], self.focus
        while t:
            trail.append(t.name if t is not self.root else self.everything)
            t = t.parent
        put(r - 1, c, clip(("‹ " if len(trail) > 1 else "") + " › ".join(reversed(trail)), width), INK2)
        if len(trail) > 1:
            self.taps[r - 1] = ("back",)
        kids = self.focus.kids or [self.focus]
        chosen = self.pick
        while chosen and chosen.depth > self.focus.depth + 1:
            chosen = chosen.parent
        rest = self.below(n)
        need = (rest.index(None) if None in rest else len(rest)) + 1 if rest else 0
        rest = [x for x in rest if x]
        say = lambda k, n: wrap(k.say, width - 4, n - 1) if n > 1 and k.say else []
        tries = [(n, gap) for n in range(self.lines, 0, -1) for gap in ((1, 0) if n > 2 else (0,))]
        high = {t: sum(1 + len(say(k, t[0])) + t[1] for k in kids) for t in tries} if len(kids) < 40 else {}
        lines, gap = next((t for room in (last - r - need, last - r) for t in tries if high.get(t, 9999) <= room), (1, 0))
        free = last - r
        if len(kids) * lines > free and lines == 1:         # a long list moves so that what is pointed at is in it
            free -= 1
            at = kids.index(chosen) if chosen in kids else 0
            self.first_row = max(0, min(max(at - free + 1, min(self.first_row, at)) if chosen in kids else self.first_row, len(kids) - free))
        else:
            self.first_row = 0
        shown = kids[self.first_row:self.first_row + free]
        for k in shown:
            size = self.amount(k)
            told = say(k, lines)
            deep = 1 + len(told)
            if k is chosen:
                for j in range(deep):
                    put(r + j, c - 1, " " * (width + 1), INK, ROW)
            put(r, c, "██", self.base[k.id])
            put(r, c + 3, clip(k.name, width - 5 - len(size)), INK)
            if lines == 1 and k.say:
                free = width - 8 - len(k.name) - len(size)
                if free > 8:
                    at = max(c + 3 + len(k.name) + 2, c + 3 + self.column(kids))
                    put(r, at, clip(k.say, c + width - len(size) - 2 - at), INK2)
            put(r, c + width - len(size), size, INK)
            for j, line in enumerate(told):
                put(r + 1 + j, c + 3, line, INK2)
            for j in range(deep):
                self.hits[r + j] = k
            r += deep + gap
        if len(shown) < len(kids):
            put(r, c + 3, f"{len(kids)} in all: ↑↓ or point at the page to see the others", INK2)
            r += 1
        self.listing = (c - 1, c + width)

        # what is under the pointer, in full, and the rest of the room for whatever the tool wants to say
        line = self.note or (n.more if n is not self.root else "")
        space = last - r - 1
        if line and not rest or self.note:
            for i, x in enumerate(wrap(line, cols - 2, max(1, min(3, space)))):
                put(rows - 2 - (len(wrap(line, cols - 2, max(1, min(3, space)))) - 1) + i, 1, x, INK if self.note else INK2)
        elif rest and space > 0:
            for i, (x, color, *value) in enumerate(rest[:space]):
                put(r + i, c, clip(x, width), color)
                if value:
                    self.taps[r + i] = value[0]
        put(rows - 1, 1, self.keys if len(self.keys) < cols - 1 else clip(self.short, cols - 2), INK2)
        return ch, fg.round().astype(np.uint8), bg.round().astype(np.uint8)

    def column(self, kids):
        """Where the words after the names start, so that they line up."""
        return min(26, max((len(k.name) for k in kids), default=0)) + 3

    def at(self, col, row):
        """What is under a cell: a node, "back" for a place with nothing on it, or None."""
        if self.listing[0] <= col < self.listing[1] and (row in self.hits or row in self.taps):
            return self.hits.get(row) or ("tap", self.taps[row])
        across, tall = self.box
        x, y = col - self.left, row - self.top
        if not (0 <= x < across and 0 <= y < tall):
            return None
        line = self.draft()["line"]
        h, w = line.shape
        part = line[int(y * h / tall):int((y + 1) * h / tall), min(w - 1, int((x + 0.5) * w / across))]
        part = part[part >= 0]
        return self.nodes[part[len(part) // 2]] if len(part) else "back"


def lines_of(sheet):
    """The lines of a small page: (node, kind, [(first letter, last letter) of each word])."""
    out, before = [], None
    for node, kind, text, indent in sheet:
        if before and before != "title" and not (kind == before == "item"):
            out += [(node, kind, [])] * (2 if kind == "title" else 1)
        before = kind
        for whole in text.split("\n") if kind == "code" else [text]:
            line, at = [], indent
            if kind == "code":
                at += min(24, len(whole) - len(whole.lstrip()))
            for word in whole.split():
                long = min(cells(word), LETTERS - indent)
                if line and at + long > LETTERS:
                    out.append((node, kind, line))
                    line, at = [], indent
                line.append((at, at + long))
                at += long + 1
            out.append((node, kind, line))
    return out


def encode(new, old):
    """Terminal output that turns the old frame into the new one, a row at a time."""
    ch, fg, bg = new
    out = ["\x1b[?2026h"]
    for r in range(ch.shape[0]):
        if old and all(np.array_equal(a[r], b[r]) for a, b in zip(new, old)):
            continue
        out.append(f"\x1b[{r + 1};1H")
        lf = lb = None
        for t, f, b in zip(ch[r].tolist(), fg[r].tolist(), bg[r].tolist()):
            if not t:                                       # the second half of a wide letter
                continue
            if b != lb:
                out.append("\x1b[48;2;%d;%d;%dm" % tuple(b))
                lb = b
            if f != lf and t != " ":
                out.append("\x1b[38;2;%d;%d;%dm" % tuple(f))
                lf = f
            out.append(t)
    out.append("\x1b[0m\x1b[?2026l")
    return "".join(out).encode()


KEYS = re.compile(rb"\x1b_G([^\x1b]*)\x1b\\|\x1b\[<(\d+);(\d+);(\d+)([Mm])|\x1b[\[O]([ABCD])|\x1b\[[0-9;?]*[a-zA-Z]|\x1b|[\x20-\x7e\r\n\t\x7f\x08\x03]|[\x80-\xff]+")
CUT_OFF = re.compile(rb"\x1b(_[^\x1b]*\x1b?|\[[<0-9;?]*|O)?$")        # an escape sequence whose end hasn't arrived yet


class Screen:
    """Puts frames on the terminal, as an image if it can show one."""

    def __init__(self, fd, out):
        self.fd, self.out, self.old, self.image, self.n = fd, out, None, 0, 0
        self.sent = None            # when the last image went out, until the terminal confirms it
        local = not os.environ.get("SSH_CONNECTION") and sys.version_info >= (3, 13)
        self.how = ("shared" if local else "direct") if self.supported() else "blocks"
        self.names, self.lost = {}, False                    # lost: the last picture didn't arrive

    def supported(self):
        self.write(b"\x1b_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\\x1b[c")
        got, end = b"", time.monotonic() + 1
        while time.monotonic() < end and not re.search(rb"\x1b\[\?[\d;]*c", got):
            if select.select([self.fd], [], [], 0.05)[0]:
                got += os.read(self.fd, 4096)
        return b"_Gi=31;OK" in got

    def write(self, data):
        view = memoryview(data)
        while view:
            view = view[os.write(self.out, view):]

    def fit(self, v):
        rows, cols, w, h = struct.unpack("HHHH", fcntl.ioctl(self.out, termios.TIOCGWINSZ, b"\0" * 8))
        if v.size != (cols, rows) or (w and h and v.cell != (w / cols, h / rows)):
            v.resize(cols, rows, (w / cols, h / rows) if w and h else (10, 20))
            self.old = None
            return True
        return False

    def draw(self, v, moving):
        if self.how == "blocks":
            new = v.frame()
            self.write(encode(new, self.old))
            self.old = new
            return
        w, h, px = v.picture()
        self.n += 1
        new_id = 1 + self.n % 2
        head = f"a=T,i={new_id},p=1,s={w},v={h},c={v.box[0]},r={v.box[1]},z=-1,C=1"
        if self.how == "shared":
            m = shared_memory.SharedMemory(name=f"ex{os.getpid()}-{self.n}", create=True, size=px.nbytes, track=False)
            m.buf[:px.nbytes] = memoryview(px).cast("B")
            m.close()
            self.names[new_id] = m
            image = b"\x1b_G%s,f=32,t=s;%s\x1b\\" % (head.encode(), base64.b64encode(b"/" + m.name.lstrip("/").encode()))
        else:
            data = base64.b64encode(zlib.compress(px.view(np.uint8).reshape(-1, 4)[:, :3].tobytes(), 1))
            parts = [data[i:i + 4096] for i in range(0, len(data), 4096)]
            image = b"".join(b"\x1b_G%sm=%d;%s\x1b\\" % (head.encode() + b",f=24,o=z," if i == 0 else b"", i < len(parts) - 1, p)
                             for i, p in enumerate(parts))
        text = v.frame(blocks=False)
        gone = b"\x1b_Ga=d,d=I,i=%d,q=2\x1b\\" % self.image if self.image else b""
        self.write(b"\x1b[?2026h" + encode(text, self.old).replace(b"\x1b[?2026l", b"").replace(b"\x1b[?2026h", b"")
                   + b"\x1b[%d;%dH" % (v.top + 1, v.left + 1) + image + gone + b"\x1b[?2026l")
        self.old, self.image, self.sent = text, new_id, time.monotonic()

    def reply(self, text):
        """The terminal's answer about an image: i=<id>;OK, or what went wrong."""
        m = re.match(rb"i=(\d+)[^;]*;(.*)", text)
        if not m:
            return
        self.release(int(m[1]), m[2] != b"OK")
        self.sent = None
        if m[2] != b"OK":
            self.how = "direct" if self.how == "shared" else "blocks"
            self.old, self.image, self.lost = None, 0, True
            self.write(b"\x1b_Ga=d,d=A,q=2\x1b\\")

    def release(self, i, unlink):
        m = self.names.pop(i, None)
        if m and unlink:
            try:
                m.unlink()
            except OSError:
                pass

    def waiting(self):
        if self.sent and time.monotonic() - self.sent > 1:
            self.sent = None
        return self.sent is not None

    def close(self):
        for i in list(self.names):
            self.release(i, True)
        if self.how != "blocks":
            self.write(b"\x1b_Ga=d,d=A,q=2\x1b\\")


def run(v, wake=None, tick=None, opening=1.4):
    """Show an explorer until it is closed. `tick(v)` is called when the pipe `wake` has something to read, or every few
    seconds; True means that something changed."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("This needs a terminal")
    fd, out = sys.stdin.fileno(), sys.stdout.fileno()
    before = termios.tcgetattr(fd)
    rd, wr = wake or os.pipe()
    os.set_blocking(wr, False)
    signal.set_wakeup_fd(wr)
    signal.signal(signal.SIGWINCH, lambda *_: None)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(3))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(3))
    screen, held, told = None, b"", b""

    def go(n):
        if n is None or n is v.focus or n.parent is not None and v.enter(n) or not n.kids:
            return
        v.focus, v.pick = n, None

    def up():
        if v.focus.parent and not v.small:
            v.focus, v.pick = v.focus.parent, None
            return True
        return v.back()

    def step(by):
        kids, cur = v.focus.kids, v.pick
        while cur and cur.parent is not v.focus:
            cur = cur.parent
        if kids:
            v.pick = kids[(kids.index(cur) + by) % len(kids)] if cur else kids[0 if by > 0 else -1]

    try:
        tty.setraw(fd)
        os.write(out, b"\x1b[?1049h\x1b[?25l\x1b[?1003h\x1b[?1006h")
        screen = Screen(fd, out)
        started, v.reveal, dirty = time.monotonic(), 0.0 if opening else 1.0, True
        while not v.done:
            wait = 5.0 if tick else None
            if tick and tick(v):
                dirty = True
            if v.done:
                break
            if screen.waiting():
                wait = 1.0
            else:
                now = time.monotonic()
                dirty |= screen.fit(v)
                moving = False
                if v.reveal < 1:
                    v.reveal = min(1.0, (now - started) / opening)
                    moving = True
                fading = v.settle(0.45)
                if v.signal() != told:
                    told = v.signal()
                    screen.write(told)
                if moving or fading or dirty or screen.lost:
                    screen.lost = False
                    screen.draw(v, moving)
                    dirty = fading or moving
                if dirty or screen.lost:
                    wait = 1.0 if screen.waiting() else max(0.0, 1 / 30 - (time.monotonic() - now))
            ready, _, _ = select.select([fd, rd], [], [], min(0.05, wait or 0.05) if held else wait)
            if rd in ready:
                os.read(rd, 512)
            if fd in ready:
                data = os.read(fd, 65536)
                if not data:
                    break
                data, held = held + data, b""
                cut = CUT_OFF.search(data)
                if cut:
                    data, held = data[:cut.start()], data[cut.start():]
            elif held:
                data, held = (held if held == b"\x1b" else b""), b""       # nothing followed: it was the Esc key
            else:
                continue
            for m in KEYS.finditer(data):
                if m[1] is not None:
                    screen.reply(m[1])
                    continue
                if v.typing is not None and not m[2]:
                    v.typed(m[0].decode("utf-8", "ignore"))
                    dirty = True
                    continue
                if v.reveal < 1 and m[0] not in (b"q", b"\x03"):
                    if m[2]:
                        continue            # don't let the mouse passing over cut the opening short
                    v.reveal = 1.0
                if not m[2] or (m[5] == b"M" and not int(m[2]) & 32):       # the next key or click clears the last message
                    dirty = dirty or bool(v.note)
                    v.note = ""
                if m[2]:
                    b, what = int(m[2]), v.at(int(m[3]) - 1, int(m[4]) - 1)
                    if b in (2, 8, 16) and m[5] == b"M":       # right-click, or a click with Option or Control
                        v.note, dirty = v.act(what if isinstance(what, Node) else v.focus) or "", True
                    elif b == 0 and m[5] == b"M":
                        dirty = True
                        if isinstance(what, tuple):
                            up() if what[1] == ("back",) else v.tap(what[1])
                        elif what == "back":
                            up()
                        else:
                            go(what)
                    elif b in (64, 65):
                        v.wheel(1 if b == 65 else -1)
                        dirty = True
                    elif b & 32:
                        now = what if isinstance(what, Node) else v.rest()
                        dirty = dirty or now is not v.pick
                        v.pick = now
                    continue
                dirty = True
                if m[6]:
                    v.arrow(m[6].decode()) or step(1 if m[6] in b"BC" else -1)
                elif m[0] in (b"\r", b"\n", b" "):
                    go(v.pick)
                elif m[0] in (b"\x7f", b"\x08", b"\x1b", b"b"):
                    if up() is None and m[0] == b"\x1b":
                        v.done = True
                elif m[0] == b"o":
                    v.note = v.act(v.pick or v.focus) or ""
                elif m[0] == b"\t":
                    step(1)
                elif m[0] in (b"q", b"\x03"):
                    v.quit()
                else:
                    v.key(m[0].decode("latin-1"))
    finally:
        signal.set_wakeup_fd(-1)
        try:
            if screen:
                screen.close()
            os.write(out, b"\x1b[?1003l\x1b[?1006l\x1b[?25h\x1b[?1049l")
        except OSError:
            pass
        termios.tcsetattr(fd, termios.TCSADRAIN, before)
