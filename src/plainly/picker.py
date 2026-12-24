"""Choosing a document: all of them as one ring, each as big as it is long, with its sections inside."""
import os, re, time

from . import history
from .explorer import GREY, Explorer, Node, clip
from .reader import ago, bare, length

MOST = 40                                                   # sections drawn for each document


def headings(text):
    """[(title, words)] without parsing the whole file, so that many long ones show at once."""
    out, fence = [["", 0]], False
    for line in text.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        m = None if fence else re.match(r"#{1,6}\s+(.+?)\s*#*$", line)
        if m:
            out.append([bare(m[1]), 0])
        else:
            out[-1][1] += len(line.split())
    return [(title or "Start", n) for title, n in out if n]


class File:
    def __init__(self, path, named, base):
        self.path, self.named = path, named
        with open(path, encoding="utf-8", errors="replace") as f:
            self.parts = headings(f.read())
        self.words = sum(n for _, n in self.parts)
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
            parts = f.parts[:MOST] + ([("The rest", sum(n for _, n in f.parts[MOST:]))] if len(f.parts) > MOST else [])
            kids.append(Node(f.name, f.words, [Node(clip(t, 60), n, more=t, data=("part", f.path, j)) for j, (t, n) in enumerate(parts)],
                             say=f.say(now), color=None if i < 8 else GREY, data=("file", f.path)))
        super().__init__(Node("Which one?", sum(k.size for k in kids), kids))

    def reserve(self):
        return 6 + 2 * len(self.root.kids)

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
