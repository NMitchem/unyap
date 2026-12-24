"""Choosing a document: how long each one is, how old, and whether it changed since it was read."""
import os, re, time

from . import history
from .doc import Document, Span
from .reader import DETAIL, DIM, KEY, NEW, SOFT, TEXT, Item, Layout, Reader, ago, minutes

ROOM = 60                                                   # squares in a row


class File:
    def __init__(self, path, named, base):
        self.path, self.named = path, named
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        self.words = len(text.split())
        self.name = os.path.basename(path)
        self.folder = os.path.dirname(os.path.relpath(path, base)) if path.startswith(base + os.sep) else os.path.dirname(path).replace(os.path.expanduser("~"), "~", 1)
        found = re.search(r"^#\s+(.+?)\s*#*$", text, re.M)
        self.title = re.sub(r"[*`_]", "", found[1]) if found else ""
        self.time = os.path.getmtime(path)
        seen = history.load(path)
        self.state = "" if not seen else "changed" if self.time > seen.saved["time"] else "read"


class Picker(Reader):
    """Behaves like the reader, with documents where it has sections."""

    def __init__(self, paths, named=0, base="", now=None):
        super().__init__(Document(""))
        self.files, self.now = [File(p, i < named, base) for i, p in enumerate(paths)], now or time.time()
        self.at = ("row", 0)

    def layout(self):
        return List(self).page

    def toggle(self, at):
        self.done = self.files[at[1]].path

    def command(self, c):
        if c in "jk bgG":
            super().command(c)
        elif c in "ox":
            self.key("enter")
        elif c.isdigit() and 0 < int(c) <= len(self.files):
            self.toggle(("row", int(c) - 1))
        elif c == "q":
            self.done = "closed"

    def footer(self):
        return "click or Enter: read it   ↑↓: choose   q: close", False


class List(Layout):
    def everything(self):
        r, u = self.r, self.u
        self.words([Span("Which document?")], 25, (245, 245, 245), weight=600)
        each = next(n for n in (10, 20, 50, 100, 200, 500, 1000, 10 ** 9) if max(f.words for f in r.files) / n <= ROOM)
        for i, f in enumerate(r.files):
            if i == 0 or f.named != r.files[i - 1].named:
                self.heading("Just named in the terminal" if f.named else "Newest in this project")
                self.y += 2 * u
            self.file(i, f, each)
        self.y += 14 * u
        used = {f.state for f in r.files}
        self.legend([(c, text) for c, text, state in ((KEY, "not read yet", ""), (NEW, "changed since you read it", "changed"), (DETAIL, "read", "read")) if state in used],
                    f"one square: {each} words")

    def file(self, i, f, each):
        u, top = self.u, self.y
        self.y += 9 * u
        aside = f"{minutes(f.words)}   {ago(self.r.now - f.time)}"
        width, small = self.width, self.width - 150 * u
        y = self.y
        self.width = small
        self.words([Span(f.name)], 16.5, SOFT if f.state == "read" else TEXT, weight=600, lead=1.35)
        self.width = width
        from . import fonts
        face = fonts.font(13 * u)
        w = fonts.width(aside, face)
        self.put(y, y + 20 * u, lambda g, dy, dx=0: fonts.draw(g, self.page.left + width - w, y + 16 * u + dy, aside, face, DIM))
        about = "   ".join(x for x in (f.title if f.title.lower() != f.name.rsplit(".", 1)[0].lower() else "", f.folder and "in " + f.folder) if x)
        if about:
            f_, room = fonts.font(14 * u), self.width
            while fonts.width(about, f_) > room and len(about) > 4:
                about = about[:-2].rstrip("… ") + "…"
            at = self.y
            self.put(at, at + 20 * u, lambda g, dy, dx=0, about=about: fonts.draw(g, self.page.left, at + 14 * u + dy, about, f_, DIM))
            self.y += 20 * u
        pitch = self.width / ROOM
        side, color, y0 = pitch - 1.5 * u, {"": KEY, "changed": NEW, "read": DETAIL}[f.state], self.y + 3 * u
        n = max(1, round(f.words / each))
        def paint(g, dy, dx=0):
            for k in range(n):
                x = self.page.left + k * pitch
                g.rectangle((round(x), round(y0 + dy), round(x + side) - 1, round(y0 + dy + side) - 1), fill=color)
        self.put(y0, y0 + pitch, paint)
        self.y = y0 + pitch + 8 * u
        self.spot(self.x - 16 * u, top, self.x + self.width, self.y, "row", i)
        self.page.items.append(Item("row", i, top, self.y))
