"""The page: what it shows, what clicks and keys do, and how it is drawn. It knows nothing about terminals."""
import os, re
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from . import fonts
from .doc import PARSER, Span, blocks

BACK, CARD, LINE = (25, 25, 25), (37, 37, 39), (62, 62, 65)
TEXT, SOFT, DIM = (228, 228, 228), (176, 176, 176), (134, 134, 134)
ASK, NEW = (255, 184, 77), (92, 178, 255)           # what needs an answer, and what is new
WPM = 220
KEY, DETAIL, RECORD = (228, 228, 228), (112, 112, 118), (64, 64, 68)            # squares: worth reading, details, history


@dataclass
class Item:
    """Something on the page that can be pointed at, opened or answered."""
    kind: str                   # ask, row or group
    id: object
    y0: float = 0
    y1: float = 0


@dataclass
class Reply:
    about: str
    text: str
    key: object = None


@dataclass
class Page:
    paint: list = field(default_factory=list)       # (y0, y1, function that draws it)
    spots: list = field(default_factory=list)       # (x0, y0, x1, y1, action, value), the last one on top
    items: list = field(default_factory=list)
    height: float = 0


def ago(seconds):
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {name}{'s' * (n != 1)} ago"
    return "just now"


def minutes(words):
    n = max(1, round(words / WPM))
    return f"{n} min" if n < 90 else f"{n // 60} h" + (f" {n % 60} min" if n % 60 else "")


class Reader:
    def __init__(self, doc, seen=None, start=lambda job, value: None):
        self.doc, self.seen, self.start = doc, seen, start          # start(job, value) asks for slow work; got() brings it back
        self.first = self.map = None
        self.problems = {}
        self.open, self.shown, self.plain = set(), set(), {}
        self.replies, self.typing, self.note = [], None, ""
        self.at, self.top, self.mouse, self.message, self.done, self.sure = None, 0.0, None, "", None, False
        self.w, self.h, self.u = 800, 600, 1.0
        self.page = None
        self.new = {s.id: seen.state(s) for s in doc.sections} if seen else {}

    # ---- what happens

    def resize(self, w, h, unit=1.0):
        self.w, self.h, self.u = w, h, unit
        self.relay()

    def got(self, job, value, answer, problem=None):
        if problem:
            self.problems[job] = problem
        if job == "first":
            self.first = answer
        elif job == "sections":
            self.map = answer
        elif job == "explain":
            self.plain[value] = answer or f"Couldn't explain it: {problem}"
        self.relay()

    def relay(self):
        """Lay the page out again, keeping what the person is looking at where it is."""
        keep = self.item(self.at) if self.page else None
        was = keep.y0 - self.top if keep and self.top > 0 else None
        self.page = self.layout()
        now = self.item(self.at)
        if was is not None and now:
            self.top = now.y0 - was
        elif self.at and not now:
            self.at = None
        self.scroll(0)

    def layout(self):
        return Layout(self).page

    def item(self, at):
        return next((i for i in self.page.items if (i.kind, i.id) == at), None) if at else None

    def scroll(self, by):
        old = self.top
        self.top = min(max(0.0, self.top + by), max(0.0, self.page.height - self.h))
        return self.top != old

    def spot(self, x, y):
        y += self.top
        return next((s for s in reversed(self.page.spots) if s[0] <= x < s[2] and s[1] <= y < s[3]), None)

    def move(self, x, y):
        """The mouse moved. True if that changes what is drawn."""
        before = self.mouse and self.spot(*self.mouse)
        self.mouse = (x, y)
        now = self.spot(x, y)
        if now and now[4] in ("row", "group"):
            self.at = (now[4], now[5])
        return before != now

    def click(self, x, y):
        self.move(x, y)
        s = self.spot(x, y)
        if not s:
            return
        action, value = s[4:6]
        if action in ("row", "group"):
            self.toggle((action, value))
        elif action == "source":
            self.jump(*value)
        elif action == "map":
            self.jump(value, "")
        elif action == "answer":
            n, text = value
            self.at = ("ask", n)
            self.answer(n, text) if text else self.write(("ask", n))
        elif action == "do":
            self.command(value)

    def toggle(self, at):
        self.at = at
        kind, value = at
        if kind == "row":
            self.open ^= {value}
        elif kind == "group":
            self.shown ^= {value}
        self.relay()

    def jump(self, section, quote):
        """Open the original at the words a line was based on."""
        self.shown |= {g.id for g in self.page.items if g.kind == "group" and section in self.group(g.id)}
        self.open.add(section)
        self.quote = quote
        self.at = ("row", section)
        self.relay()
        spot = next((s for s in self.page.spots if s[4] == "quote" and s[5] == section), None)
        self.top = 0
        self.scroll((spot[1] if spot else self.item(self.at).y0) - self.h * 0.3)

    quote = ""

    def group(self, first):
        """The sections a collapsed line stands for: from this one to the next key one."""
        out = []
        for s in self.doc.sections[first:]:
            if self.weight(s) == "key":
                break
            out.append(s.id)
        return out

    def weight(self, s):
        got = self.map and self.map["gists"].get(s.id)
        return "key" if not self.map or self.new.get(s.id) in ("new", "changed") else got["weight"] if got else "detail"

    def answer(self, n, text):
        q = self.first["needs_you"][n]["question"]
        self.replies = [r for r in self.replies if r.key != ("ask", n)]
        if text:
            self.replies.append(Reply(q, text, ("ask", n)))
        self.relay()

    def write(self, target):
        self.typing = target
        self.note = next((r.text for r in self.replies if r.key == target), "")

    def text(self, t):
        while t and not self.typing and not self.done:
            self.command(t[0])
            t = t[1:]
        if self.typing:
            self.note += " ".join(t.splitlines()) if "\n" in t or "\r" in t else t

    def key(self, k):
        if self.typing:
            if k in ("enter", "escape"):
                target, note, self.typing, self.note = self.typing, self.note.strip(), None, ""
                if k == "enter" and target[0] == "ask":
                    self.answer(target[1], note)
                elif k == "enter":
                    self.replies = [r for r in self.replies if r.key != target]
                    if note:
                        s = self.doc.sections[target[1]]
                        self.replies.append(Reply(f"the section “{s.title}”", note, target))
                    self.relay()
            elif k == "backspace":
                self.note = self.note[:-1]
            elif k == "word":
                self.note = re.sub(r"\S*\s*$", "", self.note)
            elif k == "clear":
                self.note = ""
            elif k == "quit":
                self.typing = None
            return
        page = self.h * 0.85
        if k in ("up", "down"):
            self.step(1 if k == "down" else -1)
        elif k in ("pageup", "pagedown"):
            self.scroll(page if k == "pagedown" else -page)
        elif k in ("home", "end"):
            self.scroll(self.page.height * (1 if k == "end" else -1))
        elif k == "enter" and self.at:
            self.write(self.at) if self.at[0] == "ask" else self.toggle(self.at)
        elif k in ("escape", "quit"):
            self.command("q")

    def step(self, way):
        """To the next thing, unless there is more of this one to read first."""
        items, now = self.page.items, self.item(self.at)
        line = 60 * self.u
        if now and way > 0 and now.y1 > self.top + self.h and now.y0 < self.top + self.h:
            return self.scroll(3 * line)
        if now and way < 0 and now.y0 < self.top and now.y1 > self.top:
            return self.scroll(-3 * line)
        if not items:
            return self.scroll(way * line)
        i = items.index(now) + way if now else 0 if way > 0 else len(items) - 1
        if not 0 <= i < len(items):
            return self.scroll(way * 3 * line)
        self.at = items[i].kind, items[i].id
        if items[i].y0 < self.top + line:
            self.scroll(items[i].y0 - line - self.top)
        elif items[i].y1 > self.top + self.h - line:
            self.scroll(min(items[i].y0 - line, items[i].y1 + line - self.h) - self.top)

    def command(self, c):
        sure, self.sure, self.message = self.sure, False, ""
        if c in "jk":
            self.step(1 if c == "j" else -1)
        elif c == " ":
            self.key("pagedown")
        elif c == "b":
            self.key("pageup")
        elif c in "gG":
            self.key("home" if c == "g" else "end")
        elif c in "ox" and self.at:
            self.key("enter")
        elif c == "a":
            every = {s.id for s in self.doc.sections}
            self.open = set() if self.open == every else every
            self.shown = {i for i in every} if self.open else set()
            self.relay()
        elif c in "ce" and not (self.at and self.at[0] == "row"):
            self.message = "Point at a section first."
        elif c == "c":
            self.write(self.at)
        elif c == "e":
            n = self.at[1]
            self.open.add(n)
            if not self.plain.get(n) or self.plain[n].startswith("Couldn't"):
                self.plain[n] = ""
                self.start("explain", n)
            self.relay()
        elif c.isdigit() and self.at and self.at[0] == "ask":
            options = self.first["needs_you"][self.at[1]]["options"]
            if 1 <= int(c) <= len(options):
                self.answer(self.at[1], options[int(c) - 1])
        elif c == "s":
            if self.replies:
                self.done = "sent"
            else:
                self.message = "Nothing to send yet. Answer a question, or press c on a section to comment."
        elif c == "q":
            if self.replies and not sure:
                n = len(self.replies)
                self.sure, self.message = True, f"{n} repl{'ies' if n > 1 else 'y'} not sent. Press s to send, or q again to close without sending."
            else:
                self.done = "closed"

    def message_for_agent(self):
        name = self.doc.path or self.doc.title
        return f"About {name}:\n" + "\n".join(f"- {r.about} → {r.text}" if r.key[0] == "ask" else f"- On {r.about}: {r.text}" for r in self.replies) + "\n"

    def footer(self):
        """The line of text under the page, and whether its end matters more than its start."""
        if self.typing:
            what = "Your answer" if self.typing[0] == "ask" else "Your comment"
            return f"{what}: {self.note}▏   Enter: keep   Esc: cancel", True
        if self.message:
            return self.message, False
        n = len(self.replies)
        send = [f"s: send {n} repl{'ies' if n > 1 else 'y'}"] if n else []
        if self.at and self.at[0] == "ask":
            k = len(self.first["needs_you"][self.at[1]]["options"])
            return "   ".join(send + ([f"1–{k}: choose"] if k else []) + ["Enter: write an answer", "q: close"]), False
        if self.at and self.at[0] == "row":
            return "   ".join(send + ["Enter: " + ("fold" if self.at[1] in self.open else "read the original"), "e: explain simply", "c: comment", "q: close"]), False
        return "   ".join(send + ["↑↓ or click: pick something", "a: open everything", "q: close"]), False

    # ---- how it looks

    def draw(self):
        im = Image.new("RGB", (self.w, self.h), BACK)
        g = ImageDraw.Draw(im)
        now, u = self.item(self.at), self.u
        for y0, y1, paint in self.page.paint:
            if y1 > self.top and y0 < self.top + self.h:
                paint(g, -self.top)
        if now:
            x = self.page.left - 22 * u
            g.rounded_rectangle((x, now.y0 - self.top + 3 * u, x + 3 * u, now.y1 - self.top - 3 * u), 2 * u, fill=SOFT)
        if self.page.height > self.h:
            size = max(30 * u, self.h * self.h / self.page.height)
            y = (self.h - size) * self.top / (self.page.height - self.h)
            g.rounded_rectangle((self.w - 6 * u, y, self.w - 3 * u, y + size), 2 * u, fill=LINE)
        s = self.mouse and self.spot(*self.mouse)
        if s and s[4] == "map":
            for x0, y0, x1, y1, action, value in self.page.spots:
                if action == "map" and value == s[5]:
                    g.rounded_rectangle((x0 - 2 * u, y0 - self.top - 2 * u, x1 + u, y1 - self.top + u), 2 * u, outline=(255, 255, 255), width=max(1, round(1.5 * u)))
        if s and s[4] in ("term", "source", "map"):
            self.tip(g, s)
        return im

    def tip(self, g, s):
        """The card under the mouse: what a word means, or the words a line is based on."""
        u = self.u
        if s[4] == "term":
            t = s[5]
            head, body = t["term"], t["meaning"]
            foot = {"guess": "Claude's guess. The document doesn't explain it.", "general": "A common technical term."}.get(t["source"], "")
        elif s[4] == "map":
            part = self.doc.sections[s[5]]
            got = self.map and self.map["gists"].get(part.id)
            head, body, foot = part.title or "Before the first heading", got["gist"] if got else part.first, f"{minutes(part.words)}. Click to read it."
        else:
            head, body, foot = "The document says", f"“{s[5][1]}”", "Click to see it in place."
        small = Layout(self, only=True)
        small.x, small.width, small.y = 0, min(400 * u, self.w - 60 * u), 12 * u
        small.words([Span(head)], 13, SOFT, weight=600)
        small.words([Span(body)], 15, TEXT)
        foot and small.words([Span(foot)], 12.5, DIM)
        w, h = small.width + 28 * u, small.y + 8 * u
        x = min(max(8 * u, s[0]), self.w - w - 12 * u)
        y = s[3] - self.top + 6 * u
        y = y if y + h < self.h else max(4 * u, s[1] - self.top - h - 6 * u)
        g.rounded_rectangle((x, y, x + w, y + h), 9 * u, fill=(52, 52, 56), outline=(84, 84, 90), width=max(1, round(u)))
        for _, _, paint in small.page.paint:
            paint(g, y, x + 14 * u)


class Layout:
    """Places everything on the page, once for each change."""

    def __init__(self, reader, only=False):
        self.r, self.u, self.page = reader, reader.u, Page()
        self.terms, self.met = None, set()
        u = self.u
        self.width = min(reader.w - 64 * u, 680 * u)
        self.x = self.page.left = max(34 * u, (reader.w - self.width) / 2)
        self.y = 34 * u
        if not only:
            terms = (reader.map or {}).get("terms", [])
            self.known = {t["term"].lower(): t for t in terms}
            if terms:
                self.terms = re.compile(r"(?<!\w)(" + "|".join(sorted((re.escape(t["term"]) for t in terms), key=len, reverse=True)) + r")(?!\w)", re.I)
            self.everything()
            self.page.height = self.y + 40 * u

    # ---- pieces

    def put(self, y0, y1, paint):
        self.page.paint.append((y0, y1, paint))

    def spot(self, x0, y0, x1, y1, action, value):
        self.page.spots.append((x0, y0, x1, y1, action, value))

    def box(self, x0, y0, x1, y1, fill=None, line=None, r=8):
        u = self.u
        self.put(y0, y1, lambda g, dy, dx=0: g.rounded_rectangle((x0 + dx, y0 + dy, x1 + dx, y1 + dy), r * u, fill=fill, outline=line, width=max(1, round(u))))

    def pieces(self, spans, size, weight):
        """Words with their fonts: (text, font, span, term). A break is a None."""
        for s in spans:
            f = fonts.font(size * self.u * (0.9 if s.code else 1), max(weight, 650) if s.bold else weight, s.code, s.italic)
            for i, line in enumerate(s.text.split("\n")):
                if i:
                    yield None
                parts, last = [], 0
                for m in self.terms.finditer(line) if self.terms and not s.link else ():
                    key = m[1].lower()
                    if s.code and m[1] != line.strip():
                        continue                            # part of a path or a command
                    if key not in self.met:                 # mark a word once in each place it is read
                        self.met.add(key)
                        parts += [(line[last:m.start()], None), (m[1], self.known[key])]
                        last = m.end()
                for text, term in parts + [(line[last:], None)]:
                    for word in re.findall(r"\s+|\S+", text):
                        yield word, f, s, term

    def words(self, spans, size=16.5, colour=TEXT, weight=400, lead=1.5, indent=0, airy=False, find=""):
        """Set text in the column from self.y. Returns the right edge of its last line."""
        u, x0 = self.u, self.x + indent * self.u
        limit, lines, line, x, count = self.width - indent * u, [], [], 0.0, 0
        def end(gap=0.0):
            nonlocal line, x
            lines.append((line, gap))
            line, x = [], 0.0
        for piece in self.pieces(spans, size, weight):
            if piece is None:
                end()
                continue
            word, f, s, term = piece
            blank = word.isspace()
            word = " " if blank else word
            if airy and blank and count > 45 and line and re.search(r"[^.][.!?][)\"”]?$", line[-1][1]):
                end(size * 0.55 * u)                    # give a wall of text a breath at the end of a sentence
                count = 0
                continue
            w = fonts.width(word, f)
            if not blank:
                count += 1
                if x + w > limit and line:
                    end()
                while w > limit and len(word) > 1:      # a word longer than the line
                    n = max(1, int(len(word) * limit / w) - 1)
                    line.append((0.0, word[:n], f, s, term, fonts.width(word[:n], f)))
                    end()
                    word = word[n:]
                    w = fonts.width(word, f)
            elif not line:
                continue
            line.append((x, word, f, s, term, w))
            x += w
        if line:
            end()
        edge = x0
        want = " ".join(re.sub(r"[\W_]+", " ", find).lower().split())
        for parts, gap in lines:
            top, high = self.y, size * lead * u
            base = top + high * 0.5 + size * 0.36 * u
            self.line(parts, x0, base, size, colour)
            for x, _, _, _, term, w in parts:
                term and self.spot(x0 + x, top, x0 + x + w, top + high, "term", term)
            edge = x0 + (parts[-1][0] + parts[-1][5] if parts else 0)
            self.y += high + gap
        if want and want in " ".join(re.sub(r"[\W_]+", " ", "".join(s.text for s in spans)).lower().split()):
            return True
        return edge

    def line(self, parts, x0, base, size, colour):
        u, code, last = self.u, [], None
        for x, _, _, s, _, w in parts:                  # one shape behind each piece of code
            if s.code and s is last:
                code[-1][1] = x + w
            elif s.code:
                code.append([x, x + w])
            last = s
        def paint(g, dy, dx=0):
            y, left = base + dy, x0 + dx
            for a, b in code:
                g.rounded_rectangle((left + a - 2 * u, y - size * 0.92 * u, left + b + 2 * u, y + size * 0.3 * u), 3 * u, fill=(47, 47, 50))
            for x, word, f, s, term, w in parts:
                fonts.draw(g, left + x, y, word, f, NEW if s.link else colour)
                if term:
                    for i in range(int(w // (4 * u))):
                        g.ellipse((left + x + i * 4 * u, y + 4 * u, left + x + i * 4 * u + 1.6 * u, y + 5.6 * u), fill=DIM)
                if s.strike:
                    g.line((left + x, y - size * 0.3 * u, left + x + w, y - size * 0.3 * u), fill=colour, width=max(1, round(u)))
        self.put(base - size * 1.2 * u, base + size * 0.6 * u, paint)

    def heading(self, text, colour=DIM):
        self.y += 30 * self.u
        self.words([Span(text)], 13, colour, weight=600)
        self.y += 5 * self.u

    # ---- the page

    def everything(self):
        r, u, d = self.r, self.u, self.r.doc
        terms, self.terms = self.terms, None
        self.words([Span(d.title)], 14, DIM, weight=500)
        self.terms = terms
        self.y += 6 * u
        if r.first:
            self.words([Span(r.first["point"])], 25, (245, 245, 245), weight=600, lead=1.32)
            self.y += 6 * u
            note = r.first["what"]
            if r.first["skimmed"]:
                note += " It is too long to read whole, so this is from the start of each part."
            if r.first["unsure"]:
                note += " A number above isn't in the document: check it."
            self.words([Span(note)], 15, SOFT)
        elif "first" in r.problems:
            self.words([Span("No summary: " + r.problems["first"])], 17, SOFT)
            self.words([Span("Below is each section's own first sentence.")], 15, DIM)
        else:
            self.words([Span("Claude is reading this…")], 25, DIM, weight=600, lead=1.32)
            self.y += 6 * u
            self.words([Span("You can start below: each section shows its first sentence.")], 15, DIM)
        self.changes()
        self.shape()
        if r.first:
            self.asks()
            self.steps()
            self.decided()
        self.rows()

    def shape(self):
        """The whole document, a square for every so many words, so its size and the part that matters are seen at once."""
        r, u, d = self.r, self.u, self.r.doc
        if d.words < 400:
            return
        pitch, side = 10 * u, 8.5 * u
        across = int(self.width / pitch)
        each = next(n for n in (5, 10, 20, 25, 50, 100, 200, 500, 1000, 10 ** 9) if d.words / n + len(d.sections) / 2 <= across * 15)
        asked = {a["section"] for a in r.first["needs_you"]} if r.first else set()
        states = {"ask": [ASK, "asks you something", 0], "new": [NEW, "new or changed", 0], "key": [KEY if r.map else DETAIL, "worth reading", 0],
                  "detail": [DETAIL, "details", 0], "record": [RECORD, "history", 0]}
        self.y += 22 * u
        x, y, squares = 0.0, self.y, []
        for s in d.sections:
            if not s.blocks:
                continue
            got = r.map and r.map["gists"].get(s.id)
            state = "ask" if s.id in asked else "new" if r.new.get(s.id) else got["weight"] if got else "key" if not r.map else "detail"
            states[state][2] += s.words
            start = x
            for _ in range(max(1, round(s.words / each))):
                if x + side > self.width:
                    self.spot(self.x + start, y, self.x + x, y + pitch, "map", s.id)
                    x, start, y = 0.0, 0.0, y + pitch
                squares.append((self.x + x, y, states[state][0]))
                x += pitch
            self.spot(self.x + start, y, self.x + x, y + pitch, "map", s.id)
            x += 3 * u                                      # a little space between sections
        def paint(g, dy, dx=0):
            for a, b, color in squares:
                g.rectangle((round(a + dx), round(b + dy), round(a + dx + side) - 1, round(b + dy + side) - 1), fill=color)
        self.put(self.y, y + pitch, paint)
        self.y = y + pitch + 7 * u
        total = f"{minutes(d.words)} of reading"
        worth = sum(states[k][2] for k in ("ask", "new", "key"))
        if r.map and worth < d.words * 0.9:
            bright = "The " + minutes(worth) + (" in color or white is" if states["ask"][2] or states["new"][2] else " in white is")
            self.words([Span(f"{total}. {bright} what matters now.")], 15, TEXT)
        else:
            self.words([Span(total + ".")], 15, TEXT)
        self.legend([(c, text) for c, text, n in states.values() if n] if r.map else [], f"one square: {each} words")

    def legend(self, items, last):
        u, f, x = self.u, fonts.font(13 * self.u, 400), self.x
        top = self.y
        for color, text in [*items, (None, last)]:
            w = fonts.width(text, f) + (14 * u if color else 0)
            if x > self.x and x + w > self.x + self.width:
                x, self.y = self.x, self.y + 19 * u
            def paint(g, dy, dx=0, x=x, y=self.y, color=color, text=text):
                if color:
                    g.rectangle((round(x), round(y + 6 * u + dy), round(x + 8 * u), round(y + 14 * u + dy)), fill=color)
                fonts.draw(g, x + (14 * u if color else 0), y + 14.5 * u + dy, text, f, DIM)
            self.put(self.y, self.y + 20 * u, paint)
            x += w + 18 * u
        self.y += 20 * u

    def asks(self):
        r, u = self.r, self.u
        asks = r.first["needs_you"]
        if not asks:
            return
        self.heading("Needs you", ASK)
        for n, a in enumerate(asks):
            chosen = next((x.text for x in r.replies if x.key == ("ask", n)), None)
            top, slot = self.y, len(self.page.paint)
            x, width = self.x, self.width
            self.x, self.width, self.y = x + 18 * u, width - 36 * u, self.y + 13 * u
            self.words([Span(a["question"])], 17, TEXT, weight=600, lead=1.4)
            self.words([Span(a["why"])], 14.5, SOFT, lead=1.45)
            self.spot(x, top, x + width, self.y, "source", (a["section"], a["quote"]))
            self.y += 9 * u
            self.pills(n, a["options"], chosen)
            self.x, self.width = x, width
            self.y += 13 * u
            self.box(x, top, x + width, self.y, CARD, None if chosen else (112, 86, 46), 10)
            self.page.paint.insert(slot, self.page.paint.pop())         # the card goes under its words
            self.page.items.append(Item("ask", n, top, self.y))
            self.y += 10 * u

    def pills(self, n, options, chosen):
        u, x = self.u, self.x
        own = chosen if chosen and chosen not in options else None
        for text in [*options, None]:
            label = text or own or ("Something else…" if options else "Write an answer…")
            on = bool(chosen) and label == chosen
            f = fonts.font(14 * u, 600 if on else 450)
            while fonts.width(label, f) > self.width - 24 * u:
                label = label[:-2].rstrip() + "…"
            w, h = fonts.width(label, f) + 24 * u, 28 * u
            if x + w > self.x + self.width:
                x, self.y = self.x, self.y + h + 7 * u
            y = self.y
            self.box(x, y, x + w, y + h, ASK if on else None, None if on else (96, 96, 100), 14)
            ink = (30, 24, 12) if on else TEXT if text else SOFT
            self.put(y, y + h, lambda g, dy, dx=0, x=x, y=y, label=label, f=f, ink=ink: fonts.draw(g, x + 12 * u + dx, y + 19 * u + dy, label, f, ink))
            self.spot(x, y, x + w, y + h, "answer", (n, text))
            x += w + 8 * u
        self.y += 28 * u

    def changes(self):
        r = self.r
        if not r.seen:
            return
        new, changed = (sum(v == k for v in r.new.values()) for k in ("new", "changed"))
        gone = r.seen.gone(r.doc)
        parts = [f"{n} {word}" for n, word in ((new, "new"), (changed, "changed"), (gone, "removed")) if n]
        marked = ", marked in blue below" if new or changed else ""
        self.y += 18 * self.u
        if parts:
            self.words([Span("Since you read it "), Span(r.seen.when + ": ", bold=False), Span(", ".join(parts), bold=True), Span(f" section{'s' * (new + changed + gone != 1)}{marked}.")], 15, NEW)
        else:
            self.words([Span(f"Nothing has changed since you read it {r.seen.when}.")], 15, DIM)

    def steps(self):
        u, steps = self.u, self.r.first["steps"]
        if len(steps) < 2:
            return
        self.heading("Where it stands")
        each, y, top, low = self.width / len(steps), self.y + 9 * u, self.y, self.y
        x, width = self.x, self.width
        for i, s in enumerate(steps):
            cx, ink = x + i * each + 7 * u, {"done": SOFT, "now": TEXT, "next": DIM}[s["state"]]
            if i + 1 < len(steps):
                both = s["state"] == "done" and steps[i + 1]["state"] != "next"
                self.put(y - 2 * u, y + 2 * u, lambda g, dy, dx=0, cx=cx, both=both: g.line((cx + 11 * u, y + dy, cx + each - 11 * u, y + dy), fill=SOFT if both else LINE, width=round(2 * u)))
            def dot(g, dy, dx=0, cx=cx, state=s["state"]):
                k = 6 * u
                g.ellipse((cx - k, y - k + dy, cx + k, y + k + dy), fill=SOFT if state == "done" else BACK, outline=TEXT if state == "now" else SOFT if state == "done" else DIM, width=round(2 * u))
                if state == "now":
                    g.ellipse((cx - 2.5 * u, y - 2.5 * u + dy, cx + 2.5 * u, y + 2.5 * u + dy), fill=TEXT)
            self.put(y - 8 * u, y + 8 * u, dot)
            self.x, self.width, self.y = x + i * each, each - 10 * u, y + 13 * u
            self.words([Span(s["label"])], 13.5, ink, weight=600 if s["state"] == "now" else 400, lead=1.35)
            self.words([Span({"done": "done", "now": "in progress", "next": "not yet"}[s["state"]])], 12, DIM, lead=1.35)
            self.spot(x + i * each, top, x + (i + 1) * each - 8 * u, self.y, "source", (s["section"], s["quote"]))
            low = max(low, self.y)
        self.x, self.width, self.y = x, width, low

    def decided(self):
        u, items = self.u, self.r.first["decided"]
        if not items:
            return
        self.heading("Worth knowing")
        for d in items:
            top = self.y
            self.bullet("•", 0)
            self.words([Span(d["text"])], 16, TEXT, indent=18, lead=1.45)
            self.spot(self.x, top, self.x + self.width, self.y, "source", (d["section"], d["quote"]))
            self.y += 4 * u
        if self.r.first["dropped"]:
            n = self.r.first["dropped"]
            self.words([Span(f"{n} more left out, because {'its' if n == 1 else 'their'} evidence wasn't in the document.")], 13, DIM, indent=18)

    def bullet(self, marker, indent, size=16, colour=DIM):
        u, y = self.u, self.y + size * 0.72 * self.u + size * 0.36 * self.u
        f = fonts.font(size * u, 400)
        self.put(self.y, self.y + size * 1.5 * u, lambda g, dy, dx=0: fonts.draw(g, self.x0 + indent * u, y + dy, marker, f, colour))
    x0 = property(lambda self: self.page.left)

    def rows(self):
        r, u, d = self.r, self.u, self.r.doc
        words = d.words
        self.heading("The document, part by part" if words >= 400 else f"The document: {words:,} words")
        self.y += 4 * u
        i = 0
        while i < len(d.sections):
            s = d.sections[i]
            if not s.blocks and s.title == d.title:         # it is already at the top of the page
                i += 1
                continue
            if r.weight(s) != "key":
                ids = r.group(i)
                if len(ids) > 1:
                    self.group(i, ids)
                    if i in r.shown:
                        for n in ids:
                            self.row(d.sections[n], True)
                    i = ids[-1] + 1
                    continue
            self.row(s, r.weight(s) != "key")
            i += 1

    def group(self, first, ids):
        r, u, top = self.r, self.u, self.y
        n = sum(1 for i in ids if r.weight(r.doc.sections[i]) == "record")
        what = "history and evidence" if n > len(ids) / 2 else "details for whoever does the work"
        words = sum(r.doc.sections[i].words for i in ids)
        self.y += 9 * u
        self.words([Span(f"{'▾' if first in r.shown else '▸'}  {len(ids)} sections of {what}, {minutes(words)}")], 14.5, DIM)
        self.y += 9 * u
        self.spot(self.x - 16 * u, top, self.x + self.width, self.y, "group", first)
        self.page.items.append(Item("group", first, top, self.y))

    def row(self, s, quiet):
        r, u, top = self.r, self.u, self.y
        got = r.map and r.map["gists"].get(s.id)
        state, opened = r.new.get(s.id), s.id in r.open
        self.met = set()
        self.y += 9 * u
        y = self.y
        title = s.title or "Before the first heading"
        title += f", part {s.part}" if s.part else ""
        f, right = fonts.font(13 * u, 550), minutes(s.words) if s.words > 1.5 * WPM else ""
        w = fonts.width(right, fonts.font(13 * u))
        room, flag = self.width - w - 16 * u, {"new": "new   ", "changed": "changed   "}.get(state, "")
        while fonts.width(flag + title, f) > room and len(title) > 4:
            title = title[:-2].rstrip("… ") + "…"
        def head(g, dy, dx=0):
            fonts.draw(g, self.page.left, y + 14 * u + dy, flag, f, NEW)
            fonts.draw(g, self.page.left + fonts.width(flag, f), y + 14 * u + dy, title, f, DIM)
            fonts.draw(g, self.page.left + self.width - w, y + 14 * u + dy, right, fonts.font(13 * u), DIM)
        self.put(y, y + 20 * u, head)
        self.y += 20 * u
        gist = got["gist"] if got else s.first
        if gist:
            unsure = [Span("  (check the number)", italic=True)] if got and got["unsure"] else []
            self.words([Span(gist), *unsure], 16.5, SOFT if quiet or not got else TEXT, lead=1.42)
        self.spot(self.x - 16 * u, top, self.x + self.width, self.y + 6 * u, "row", s.id)
        # words with a meaning stay on top of the row they are in
        self.page.spots.sort(key=lambda q: q[4] == "term")
        if opened:
            self.y += 8 * u
            self.original(s)
        self.y += 9 * u
        self.page.items.append(Item("row", s.id, top, self.y))
        note = next((x.text for x in r.replies if x.key == ("row", s.id)), None)
        if note:
            self.words([Span("You: " + note)], 14.5, ASK, indent=14)
            self.y += 6 * u

    def original(self, s):
        r, u = self.r, self.u
        x, width = self.x, self.width
        if s.id in r.plain:
            top, slot = self.y, len(self.page.paint)
            self.x, self.width, self.y = x + 16 * u, width - 32 * u, self.y + 11 * u
            self.words([Span("In plain words, by Claude")], 12.5, DIM, weight=600)
            self.y += 2 * u
            if r.plain[s.id]:
                self.blocks(blocks(PARSER.parse(r.plain[s.id])), 16)
            else:
                self.words([Span("Claude is rereading this section…")], 15, DIM)
            self.y += 8 * u
            self.x, self.width = x, width
            self.box(x, top, x + width, self.y, CARD, None, 10)
            self.page.paint.insert(slot, self.page.paint.pop())
            self.y += 12 * u
        top = self.y
        self.x, self.width = x + 18 * u, width - 18 * u
        old = r.seen.blocks(s) if r.seen and r.new.get(s.id) == "changed" else None
        self.blocks(s.blocks, 15.5, old, s.id)
        self.x, self.width = x, width
        bottom = self.y
        self.put(top, bottom, lambda g, dy, dx=0: g.line((x + 3 * u, top + dy, x + 3 * u, bottom + dy), fill=LINE, width=max(1, round(1.5 * u))))

    def blocks(self, items, size, old=None, section=None):
        r, u = self.r, self.u
        for b in items:
            top, find = self.y, r.quote if section is not None and r.at == ("row", section) else ""
            indent = max(0, b.depth - 1) * 20 + (22 if b.depth else 0) + (14 if b.quote else 0)
            hit = False
            if b.kind == "rule":
                self.y += 14 * u
                continue
            if b.kind == "code":
                self.code(b, indent)
            elif b.kind == "table":
                self.table(b)
            else:
                if b.marker:
                    left, mark, y, f = self.x + (indent - 20) * u, b.marker, self.y + (size * 0.75 + size * 0.36) * u, fonts.font(size * u)
                    self.put(y - size * u, y + 4 * u, lambda g, dy, dx=0, left=left, mark=mark, y=y, f=f: fonts.draw(g, left + dx, y + dy, mark, f, DIM))
                hit = self.words(b.spans, size, SOFT if b.quote else TEXT, indent=indent, airy=True, find=find) is True
            if hit:
                y0, y1, x0 = top, self.y, self.x
                self.put(y0, y1, lambda g, dy, dx=0, y0=y0, y1=y1: g.rounded_rectangle((x0 - 10 * u, y0 + dy + 2 * u, x0 - 7 * u, y1 + dy - 2 * u), u, fill=ASK))
                self.spot(0, y0, 0, y1, "quote", section)
            elif old is not None and b.mark not in old:
                y0, y1, x0 = top, self.y, self.x
                self.put(y0, y1, lambda g, dy, dx=0, y0=y0, y1=y1: g.rounded_rectangle((x0 - 10 * u, y0 + dy + 2 * u, x0 - 7 * u, y1 + dy - 2 * u), u, fill=NEW))
            self.y += (4 if b.marker else 9) * u

    def code(self, b, indent):
        u, x = self.u, self.x + indent * self.u
        f, lines = fonts.font(13 * u, 400, True), b.text.split("\n")
        room = self.width - indent * u - 24 * u
        n = max(8, int(room / fonts.width("m", f)))
        lines = [line[i:i + n] for line in lines for i in range(0, max(1, len(line)), n)]
        top, high = self.y, 19 * u
        self.box(x, top, x + room + 24 * u, top + len(lines) * high + 18 * u, (33, 33, 35), None, 7)
        for i, line in enumerate(lines):
            y = top + 9 * u + (i + 0.72) * high
            self.put(y - high, y + high / 2, lambda g, dy, dx=0, y=y, line=line: fonts.draw(g, x + 12 * u + dx, y + dy, line, f, SOFT))
        self.y = top + len(lines) * high + 18 * u

    def table(self, b):
        """Columns share the width by what they hold, and long cells wrap."""
        u, x, width = self.u, self.x, self.width
        cols = max(map(len, b.rows))
        long = [max((sum(len(s.text) for s in r[c]) if c < len(r) else 0) for r in b.rows) for c in range(cols)]
        least = [max((max(map(len, "".join(s.text for s in r[c]).split()), default=0) if c < len(r) else 0) for r in b.rows) for c in range(cols)]
        want = [min(n, 46) + 2 for n in long]
        floor = [min(n, 18) + 2 for n in least]
        char = 7.6 * u
        if sum(want) * char <= width:
            sizes = [n * char for n in want]
        else:
            spare = max(0, width - sum(floor) * char)
            more = [max(0, a - c) for a, c in zip(want, floor)]
            sizes = [c * char + spare * m / (sum(more) or 1) for c, m in zip(floor, more)]
            fit = min(1, width / sum(sizes))
            sizes = [s * fit for s in sizes]
        for i, row in enumerate(b.rows):
            top = low = self.y + 5 * u
            left = x
            for c, size in enumerate(sizes):
                self.x, self.width, self.y = left, size - 12 * u, top
                self.words(row[c] if c < len(row) else [], 14, DIM if i == 0 else TEXT, weight=600 if i == 0 else 400, lead=1.4)
                low, left = max(low, self.y), left + size
            self.y = low + 5 * u
            y = self.y
            self.put(y - 1, y + 1, lambda g, dy, dx=0, y=y: g.line((x, y + dy, x + min(width, sum(sizes)), y + dy), fill=LINE, width=max(1, round(u))))
        self.x, self.width = x, width
        self.y += 4 * u
