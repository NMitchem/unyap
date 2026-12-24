"""A ring you can walk through: one whole, split into parts, their parts, and so on, down to every single thing.

Point at a slice to see what it is, click to go in, click the middle to come back. This module knows how to draw and move;
what the slices are, and what is said about them, comes from outside. The drawing is the one from diskmap.
"""
import base64, os, re, select, signal, struct, sys, termios, time, tty, unicodedata, zlib, fcntl
from multiprocessing import shared_memory
import numpy as np

rgb = lambda h: np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32)
SURFACE, INK, INK2, ROW = rgb("#191919"), rgb("#efefef"), rgb("#9c9c9c"), rgb("#333333")
ASK = rgb("#ffb84d")
# Neighbors in this order stay apart for color-blind readers on this background.
COLORS = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
GREY = "#7a7a7a"
THIN = 0.25          # slices narrower than this many columns are drawn as one block
BINS = 16384         # steps around the circle in the pixel version, about four per pixel at the rim


class Node:
    """A thing with a size. `say` is a few words about it, `more` the full line shown when it is pointed at."""

    def __init__(self, name, size=1, kids=(), say="", more="", color=None, fade=0.0, data=None):
        self.name, self.size, self.kids, self.say, self.more, self.color, self.fade, self.data, self.parent = name, size, list(kids), say, more, color, fade, data, None

    @property
    def mark(self):
        """What it is known by when the ring is built again."""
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
    keys = "click: go in   middle: back   q: quit"
    short = "click: go in   middle: back   q: quit"
    everything = "Everything"
    lines = 1                           # rows for each thing in the list, at most: more than one leaves room for a sentence
    head = 2                            # rows for the title

    def __init__(self, root):
        self.size, self.note, self.cell = None, "", (10, 20)
        self.dom, self.reveal, self.done = (0.0, 1.0, 0.0), 1.0, False
        self.first_row = 0
        self.small = False              # True: the ring sits in the corner as a map, and page() has the rest of the pane
        self.typing = None              # text being typed: then every key goes to typed()
        self.plant(root)

    # ---- what a tool fills in

    def amount(self, n):
        return f"{n.size:,}"

    def title(self):
        return ""

    def facts(self):
        return ""

    def middle(self, n):
        """Lines for the middle of the ring: (text, bright)."""
        return [(self.amount(n), True)]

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
        """Draws everything but the ring while it is small. put(row, column, text, color, background)"""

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
        self.root, self.nodes, levels, base = root, [], [], []

        def place(n, x0, x1, depth, color, i):
            n.id, n.x0, n.x1, n.depth = len(self.nodes), x0, x1, depth
            self.nodes.append(n)
            c = mix(color, SURFACE, min(0.10 * (depth - 1), 0.45) if depth else 0)
            if i % 2 and depth > 1:
                c = mix(c, INK, 0.10)
            base.append(mix(c, SURFACE, n.fade))
            while len(levels) <= depth:
                levels.append([])
            levels[depth].append(n)
            x, total = x0, max(sum(k.size for k in n.kids), n.size, 1e-9)
            for j, k in enumerate(n.kids):
                k.parent = n
                w = (x1 - x0) * k.size / total
                place(k, x, x + w, depth + 1, rgb(k.color) if k.color else rgb(COLORS[j]) if depth == 0 and j < len(COLORS) else rgb(GREY) if depth == 0 else color, j)
                x += w

        place(root, 0.0, 1.0, 0, SURFACE, 0)
        self.base = np.array(base, dtype=np.float32)
        self.levels = [(np.array([n.x0 for n in lv]), np.array([n.x1 for n in lv]), np.array([n.id for n in lv])) for lv in levels]
        self.nx0, self.nx1 = np.array([n.x0 for n in self.nodes]), np.array([n.x1 for n in self.nodes])
        self.nd = np.array([n.depth for n in self.nodes])
        self.up = np.array([n.parent.id if n.parent else 0 for n in self.nodes])
        self.color = self.base.copy()
        self.rings = min(5, max(3, len(levels) - 1))
        self.focus, self.pick, self.lay = root, None, {}

    def update(self, root):
        """The numbers changed: stay in the same place if it still exists."""
        focus, pick = self.focus.path(), self.pick and self.pick.path()
        self.plant(root)
        self.focus = self.find(focus) or root
        self.pick = self.find(pick) if pick else None
        self.dom = (self.focus.x0, self.focus.x1, float(self.focus.depth))
        if self.size:
            size, self.size = self.size, None
            self.resize(*size, self.cell)

    def find(self, path):
        n = self.root
        for mark in path:
            n = next((k for k in n.kids if k.mark == mark), None)
            if n is None:
                return None
        return n

    # ---- where things are

    def resize(self, cols, rows, cell=(10, 20)):
        self.size, self.cell, self.geo, self.lay = (cols, rows), cell, {}, {}
        side = min((rows - 1 - self.head) * 2, cols - 46)
        under = min(cols - 2, (rows - self.reserve() - self.head + 2) * 2)
        self.wide = side >= under
        d = max(16, min(26, cols // 3) if self.small else side if self.wide else under)
        d -= d % 2
        self.d, self.R = d, d / 2
        self.left, self.top = (1, 1) if self.small else ((1 if self.wide else (cols - d) // 2), self.head)
        self.r0 = self.R * 0.34
        self.ring = (self.R - self.r0) / self.rings
        S = self.S = 3 if d <= 170 else 2
        a = (np.arange(d * S) + 0.5) / S - self.R
        X, Y = np.meshgrid(a, a)
        cx, cy = np.meshgrid(np.arange(d) + 0.5 - self.R, np.arange(0, d, 2) + 1 - self.R)      # middle of each cell
        self.cells = np.hypot(cx, cy), (np.arctan2(cx, -cy) / (2 * np.pi)) % 1.0
        self.rad = np.hypot(X, Y).ravel()
        self.ang = ((np.arctan2(X, -Y) / (2 * np.pi)) % 1.0).ravel()

    def reserve(self):
        """Rows kept free for words when they go under the ring."""
        return 6 + min(9, max(4, len(self.root.kids))) * min(2, self.lines)

    def locate(self, rad, ang):
        """Node id and distance to its nearest edge (in pixels) for points of the disc; -1 where there is none."""
        x0, x1, y0 = self.dom
        y = (rad - self.r0) / self.ring + y0
        lv = np.floor(y).astype(int) + 1
        x = x0 + ang * (x1 - x0)
        ids = np.full(rad.shape, -1)
        edge = np.full(rad.shape, 9.0)
        inside = (rad >= self.r0) & (rad <= self.R)
        for d in range(max(1, int(y0) + 1), min(len(self.levels), int(y0) + self.rings + 2)):
            m = np.nonzero(inside & (lv == d))[0]
            if not len(m):
                continue
            a, b, n = self.levels[d]
            xm = x[m]
            i = np.clip(np.searchsorted(a, xm, "right") - 1, 0, None)
            ok = (xm >= a[i]) & (xm < b[i])
            if self.reveal < 1:
                ok &= ang[m] < ease_out((self.reveal - 0.10 * (d - 1 - int(y0))) / 0.6)
            m, i, xm = m[ok], i[ok], xm[ok]
            ids[m] = n[i]
            px = 2 * np.pi * rad[m] / (x1 - x0)
            wide = (b[i] - a[i]) * px > 3
            e = np.minimum(xm - a[i], b[i] - xm) * px
            edge[m] = np.where(wide, np.minimum(e, (y[m] % 1.0) * self.ring), (y[m] % 1.0) * self.ring)
        return ids, edge

    def geometry(self, scale):
        """Where every pixel of the image sits on the disc. Lengths are in columns, as in locate()."""
        if scale not in self.geo:
            w, h = round(self.d * self.cell[0] * scale), round(self.d // 2 * self.cell[1] * scale)
            k = min(w, h) / self.d
            x = ((np.arange(w) + 0.5 - w / 2) / k).astype(np.float32)[None, :]
            y = ((np.arange(h) + 0.5 - h / 2) / k).astype(np.float32)[:, None]
            rad = np.hypot(x, y).ravel()
            keep = np.flatnonzero((rad > self.r0 - 1 / k) & (rad < self.R + 1 / k))
            ang = (np.arctan2(np.broadcast_to(x, (h, w)), -np.broadcast_to(y, (h, w))).ravel()[keep] / (2 * np.pi)) % 1.0
            self.geo[scale] = w, h, k, keep, rad[keep], np.minimum((ang * BINS).astype(np.int32), BINS - 1)
        return self.geo[scale]

    def layout(self, scale):
        """Which slice each pixel shows and how much of the pixel it covers (for smooth edges)."""
        key = (scale, self.dom, self.reveal)
        if self.lay.get("key") != key:
            w, h, k, keep, rad, bins = self.geometry(scale)
            x0, x1, y0 = self.dom
            top = int(y0)
            a = (np.arange(BINS) + 0.5) / BINS
            x = x0 + a * (x1 - x0)
            ids = np.full((self.rings + 2, BINS), -1, np.int32)
            show, slab = ids.copy(), np.zeros(ids.shape, bool)
            edge, arc = np.zeros((2, self.rings + 2, BINS), np.float32)
            shut = np.zeros(BINS, bool)
            for j in range(self.rings + 2):
                if top + 1 + j < len(self.levels):
                    lo, hi, n = self.levels[top + 1 + j]
                    i = np.clip(np.searchsorted(lo, x, "right") - 1, 0, None)
                    ok = (x >= lo[i]) & (x < hi[i])
                    if self.reveal < 1:
                        ok &= a < ease_out((self.reveal - 0.10 * j) / 0.6)
                    if j:
                        shut |= slab[j - 1]         # what is inside a merged block, however deep, shows once you go in
                        ok &= ~shut
                    ids[j] = np.where(ok, n[i], -1)
                    edge[j] = np.minimum(x - lo[i], hi[i] - x) / (x1 - x0)
                    arc[j] = (hi[i] - lo[i]) / (x1 - x0)
                    # Neighbours too thin to tell apart become one block, colored like the first of them.
                    mid = 2 * np.pi * (self.r0 + (j + 0.5 - (y0 - top)) * self.ring)
                    slab[j] = ok & (arc[j] * mid < THIN)
                    mark = np.where(slab[j], -2 - self.up[ids[j]], ids[j])
                    cuts = np.flatnonzero(np.diff(mark)) + 1
                    runs = np.concatenate(([0], cuts, [BINS]))
                    which = np.searchsorted(runs, np.arange(BINS), "right") - 1
                    a0, a1, b = runs[which], runs[which + 1], np.arange(BINS) + 0.5
                    edge[j] = np.where(slab[j], np.minimum(b - a0, a1 - b) / BINS, edge[j])
                    arc[j] = np.where(slab[j], (a1 - a0) / BINS, arc[j])
                    show[j] = np.where(slab[j], ids[j][a0], ids[j])
            y = (rad - self.r0) / np.float32(self.ring) + np.float32(y0 - top)
            ring = np.clip(y, 0, self.rings + 1).astype(np.int32)
            y -= ring
            flat = ring * BINS + bins
            gap = np.float32(0.13 * k)                          # half the gap between slices
            turn = np.float32(2 * np.pi * k) * rad              # pixels in a full turn at this radius
            wide = arc.ravel()[flat] * turn
            side = np.where(wide < 2, 1, edge.ravel()[flat] * turn - np.minimum(gap, 0.25 * wide) + 0.5)
            cover = np.minimum(side, np.minimum(y, 1 - y) * np.float32(self.ring * k) - gap + 0.5)
            cover = np.minimum(cover, np.minimum(self.R - rad, rad - self.r0) * np.float32(k) + 0.5)
            cover = np.clip(cover, 0, 1)
            soft = np.flatnonzero(cover < 1)
            self.lay = dict(key=key, ids=ids, show=show, slab=slab, flat=flat, soft=soft, cover=cover[soft][:, None])
        return self.lay

    def picture(self, scale):
        """The disc as (width, height, RGBA pixels)."""
        w, h, _, keep, _, _ = self.geometry(scale)
        lay = self.layout(scale)
        paint = self.color[lay["show"]]
        paint[lay["slab"]] = mix(paint[lay["slab"]], SURFACE, 0.22)
        if self.pick:
            paint[lay["ids"] == self.pick.id] = self.color[self.pick.id]
        paint[lay["ids"] < 0] = SURFACE
        paint = paint.reshape(-1, 3)
        table = np.full((len(paint), 4), 255, np.uint8)
        table[:, :3] = paint.round()
        table = table.view(np.uint32).ravel()
        px = table[lay["flat"]]
        soft = paint[lay["flat"][lay["soft"]]]
        px.view(np.uint8).reshape(-1, 4)[lay["soft"], :3] = (SURFACE + (soft - SURFACE) * lay["cover"]).round()
        out = np.full(w * h, np.array([*SURFACE.astype(np.uint8), 255], np.uint8).view(np.uint32)[0], np.uint32)
        out[keep] = px
        return w, h, out

    def target(self):
        if self.pick is None:
            return self.base
        p = self.pick
        mine = (self.nd >= p.depth) & (self.nx0 >= p.x0 - 1e-12) & (self.nx1 <= p.x1 + 1e-12)
        c = mix(self.base, SURFACE, 0.55)
        c[mine] = self.base[mine]
        c[p.id] = mix(self.base[p.id], INK, 0.6 if self.small else 0.22)
        return c

    def settle(self, k):
        """Move slice colors toward their goal; True while they are still moving."""
        t = self.target()
        self.color = t.copy() if np.abs(t - self.color).max() < 3 else mix(self.color, t, k)
        return self.color is not t and not np.array_equal(self.color, t)

    def slices(self):
        """Which node is under each cell of the disc, -1 for none."""
        rad, ang = self.cells
        if not self.lay:
            return self.locate(rad.ravel(), ang.ravel())[0].reshape(rad.shape)
        j = np.floor((rad - self.r0) / self.ring).astype(int)
        on = (j >= 0) & (rad <= self.R) & (j < self.rings)
        return np.where(on, self.lay["ids"][np.where(on, j, 0), (ang * BINS).astype(int)], -1)

    def frame(self, blocks=True):
        """The whole pane as (characters, ink, background). Without blocks, only the words around the picture."""
        cols, rows = self.size
        ch = np.full((rows, cols), " ")
        fg = np.broadcast_to(INK, (rows, cols, 3)).copy()
        bg = np.broadcast_to(SURFACE, (rows, cols, 3)).copy()
        d = self.d
        if blocks:
            S = self.S
            ids, edge = self.locate(self.rad, self.ang)
            px = np.broadcast_to(SURFACE, (len(ids), 3)).copy()
            on = (ids >= 0) & (edge > 0.45)
            px[on] = self.color[ids[on]]
            px = px.reshape(d, S, d, S, 3).mean(axis=(1, 3))
            h, w = min(d // 2, rows - self.top), min(d, cols - self.left)
            lit = np.abs(px - SURFACE).max(axis=2) > 1
            cell = (lit[0::2] | lit[1::2])[:h, :w]
            at = (slice(self.top, self.top + h), slice(self.left, self.left + w))
            ch[at] = np.where(cell, "▀", " ")
            fg[at], bg[at] = px[0::2][:h, :w], px[1::2][:h, :w]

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
            put(self.top + d // 4, self.left + (d - 4) // 2, "back", INK2)
            self.listing = (0, cols)
            self.page(put, rows, cols)
            return ch, fg.round().astype(np.uint8), bg.round().astype(np.uint8)
        n = self.pick or self.focus
        facts = self.facts()
        lead = wrap(self.title(), cols - 2, max(2, self.head - 1), cols - 5 - len(facts) if len(facts) + 30 < cols else None)
        for i, line in enumerate(lead):
            put(i, 1, line)
        if len(facts) + 30 < cols:
            put(0, cols - len(facts) - 1, facts, INK2)

        # middle of the ring: the thing being looked at, or the place we are in
        room = int(self.r0 * 1.72)
        name = [(x, False) for x in wrap(n.name if n is not self.root else self.root.name, room, 3)]
        said = name + [(clip(t, room), b) for t, b in self.middle(n)]
        mid = self.top + d // 4 - len(said) // 2
        for i, (t, bright) in enumerate(said):
            put(mid + i, self.left + (d - cells(t)) // 2, t, INK if bright else INK2)

        # list of what is inside the current place; this doubles as the legend
        if self.wide:
            r, c, width, last = self.head + 1, self.left + d + 3, cols - self.left - d - 5, rows - 2
        else:
            r, c, width, last = self.top + d // 2 + 1, 2, cols - 4, rows - 2
        trail, t = [], self.focus
        while t:
            trail.append(t.name if t is not self.root else self.everything)
            t = t.parent
        put(r - 1, c, clip(" › ".join(reversed(trail)), width), INK2)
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
            tall = 1 + len(told)
            if k is chosen:
                for j in range(tall):
                    put(r + j, c - 1, " " * (width + 1), INK, ROW)
            for j in range(tall):
                put(r + j, c, "██" if j == 0 else "  ", self.base[k.id])
            put(r, c + 3, clip(k.name, width - 5 - len(size)), INK)
            if lines == 1 and k.say:
                free = width - 8 - len(k.name) - len(size)
                if free > 8:
                    at = max(c + 3 + len(k.name) + 2, c + 3 + self.column(kids))
                    put(r, at, clip(k.say, c + width - len(size) - 2 - at), INK2)
            put(r, c + width - len(size), size, INK)
            for j, line in enumerate(told):
                put(r + 1 + j, c + 3, line, INK2)
            for j in range(tall):
                self.hits[r + j] = k
            r += tall + gap
        if len(shown) < len(kids):
            put(r, c + 3, f"{len(kids)} in all: ↑↓ or point at the ring to see the others", INK2)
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
        """What is under a cell: a node, "middle", or None."""
        if self.listing[0] <= col < self.listing[1] and (row in self.hits or row in self.taps):
            return self.hits.get(row) or ("tap", self.taps[row])
        x, y = col - self.left + 0.5 - self.R, (row - self.top) * 2 + 1 - self.R
        rad = float(np.hypot(x, y))
        if rad < self.r0:
            return "middle"
        turn = (np.arctan2(x, -y) / (2 * np.pi)) % 1.0
        if self.lay:            # the image is what is on screen, so ask it
            j = int((rad - self.r0) / self.ring)
            i = self.lay["ids"][j][int(turn * BINS)] if rad <= self.R and j < self.rings else -1
        else:
            i = self.locate(np.array([rad]), np.array([turn]))[0][0]
        return self.nodes[i] if i >= 0 else None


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
SCALES = [1.0, 0.75, 0.5, 0.35]


class Screen:
    """Puts frames on the terminal, as an image if it can show one."""

    def __init__(self, fd, out):
        self.fd, self.out, self.old, self.image, self.n = fd, out, None, 0, 0
        self.sent = None            # when the last image went out, until the terminal confirms it
        self.sharp, self.step = True, 2
        local = not os.environ.get("SSH_CONNECTION") and sys.version_info >= (3, 13)
        self.how = ("shared" if local else "direct") if self.supported() else "blocks"
        self.names = {}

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
        began = time.monotonic()
        scale = SCALES[self.step] if moving else 1.0
        w, h, px = v.picture(scale)
        self.n += 1
        new_id = 1 + self.n % 2
        head = f"a=T,i={new_id},p=1,s={w},v={h},c={v.d},r={v.d // 2},z=-1,C=1"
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
        self.old, self.image, self.sent, self.sharp = text, new_id, time.monotonic(), scale == 1.0
        self.took = self.sent - began
        if moving and self.took > 0.045 and self.step < len(SCALES) - 1:
            self.step += 1
        elif moving and self.took < 0.018 and self.step > 0:
            self.step -= 1

    def reply(self, text):
        """The terminal's answer about an image: i=<id>;OK, or what went wrong."""
        m = re.match(rb"i=(\d+)[^;]*;(.*)", text)
        if not m:
            return
        self.release(int(m[1]), m[2] != b"OK")
        self.sent = None
        if m[2] != b"OK":
            self.how = "direct" if self.how == "shared" else "blocks"
            self.old, self.image, self.sharp = None, 0, False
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
    screen, zoom, held, told = None, None, b"", b""

    def go(n):
        nonlocal zoom
        if n is None or n is v.focus or n.parent is not None and v.enter(n) or not n.kids:
            return
        zoom = (time.monotonic(), v.dom, (n.x0, n.x1, float(n.depth)))
        v.focus, v.pick = n, None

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
                if zoom:
                    zoom, v.dom = None, (v.focus.x0, v.focus.x1, float(v.focus.depth))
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
                if zoom:
                    t = ease((now - zoom[0]) / 0.5)
                    v.dom = tuple(a + (b - a) * t for a, b in zip(zoom[1], zoom[2]))
                    moving = True
                    if t >= 1:
                        v.dom, zoom = zoom[2], None
                fading = v.settle(0.45)
                if v.signal() != told:
                    told = v.signal()
                    screen.write(told)
                if moving or fading or dirty or not screen.sharp:
                    screen.draw(v, moving)
                    dirty = fading or moving
                if dirty or not screen.sharp:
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
                            v.tap(what[1])
                        elif what == "middle" and (v.small or v.focus is v.root):
                            v.back()
                        else:
                            go(v.focus.parent if what == "middle" else what)
                    elif b in (64, 65):
                        v.wheel(1 if b == 65 else -1)
                        dirty = True
                    elif b & 32 and not zoom:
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
                    if v.focus.parent and not v.small:
                        go(v.focus.parent)
                    elif v.back() is None and m[0] == b"\x1b":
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
