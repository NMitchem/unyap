"""Choosing a document: the first page of each, as on a desk."""
import itertools, os, re, time

from . import history
from .explorer import GREY, Explorer, Node
from .reader import ago, bare, length

LINES = 60                                                  # lines drawn of each document


class File:
    def __init__(self, path, named, base):
        self.path, self.named = path, named
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        self.words = len(text.split())
        self.start = list(itertools.islice((x for x in text.split("\n") if x.strip()), LINES))
        self.name = os.path.basename(path)
        self.folder = os.path.dirname(os.path.relpath(path, base)) if path.startswith(base + os.sep) else os.path.dirname(path).replace(os.path.expanduser("~"), "~", 1)
        self.time = os.path.getmtime(path)
        seen = history.load(path)
        self.state = "" if not seen else "changed since you read it" if self.time > seen.saved["time"] else "you've read it"

    def say(self, now):
        bits = ["your agent just named it" if self.named else "", self.state, f"written {ago(now - self.time)}", f"in {self.folder}" if self.folder else ""]
        text = ", ".join(b for b in bits if b)
        return text[0].upper() + text[1:]


class Picker(Explorer):
    keys = "click: read it   ↑↓: choose   q: quit"
    short, everything, lines, head = keys, "Newest documents here", 2, 3

    def __init__(self, paths, named=0, base="", now=None):
        self.files, now, kids = [File(p, i < named, base) for i, p in enumerate(paths)], now or time.time(), []
        self.files = [f for f in self.files if f.words]
        for i, f in enumerate(self.files):
            kids.append(Node(f.name, f.words, say=f.say(now), color=None if i < 8 else GREY, data=("file", f.path)))
        super().__init__(Node("Which one?", sum(k.size for k in kids), kids))

    def reserve(self):
        return 6 + 2 * len(self.root.kids)

    def sheets(self):
        out = []
        for f, node in zip(self.files, self.root.kids):
            sheet, code = [], False
            for x in f.start:
                fence = x.lstrip().startswith(("```", "~~~"))
                code ^= fence
                title = not code and re.match(r"#{1,6}\s+(.+)", x)
                if not fence:
                    sheet.append((node, "code" if code else "title" if title else "item" if re.match(r"\s*([-*+]|\d+\.)\s", x) else "text", bare(title[1]) if title else x, 0))
            out.append(sheet)
        return out

    def amount(self, n):
        return length(n.size)

    def title(self):
        n = sum(f.named for f in self.files)
        return "Which document?" + (f" Your agent just named {'one' if n == 1 else n} of these." if n else "")

    def facts(self):
        return f"{length(self.root.size)} in all"

    def enter(self, n):
        self.done = n.data[1]
        return True

    def quit(self):
        self.done = "closed"
