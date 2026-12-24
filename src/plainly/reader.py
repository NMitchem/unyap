"""A document you can walk through: the whole of it as a small page, colored by what it is about, beside a few plain words.

Going into a section shows what it says in plain words, then its own, with the small page at the side as a map. It knows nothing
about terminals.
"""
import base64, re
from dataclasses import dataclass

from .doc import PARSER, blocks
from .explorer import ASK, GREY, INK, INK2, NEW, Explorer, Node, cells, clip, rgb, wrap

WPM = 220
CODE, BODY = rgb("#2f2f32"), rgb("#c4c4c4")
FADE = {"key": 0.0, "detail": 0.45, "record": 0.75}         # what matters less is darker


@dataclass
class Reply:
    about: str
    text: str
    key: object


def ago(seconds):
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {name}{'s' * (n != 1)} ago"
    return "just now"


def minutes(words):
    n = max(1, round(words / WPM))
    return f"{n} min" if n < 90 else f"{n // 60} h" + (f" {n % 60} min" if n % 60 else "")


def length(words):
    return minutes(words) if words >= 150 else f"{words} word{'s' * (words != 1)}"


def bare(text):
    """A heading without its numbering and marks."""
    return re.sub(r"[*`_]", "", text).strip() or "Start"


# ---- the parts

def outline(doc):
    """The document's own headings as up to 8 parts, for before Claude has read it: [(name, section ids)]."""
    have = [s for s in doc.sections if s.blocks]
    levels = sorted({s.level for s in have if not s.part or s.part == 1})
    top = next((lv for lv in levels if lv and sum(1 for s in doc.sections if s.level == lv and s.part < 2) > 1), 9)
    groups = []
    for s in doc.sections:
        if not groups or s.level <= top and s.part < 2:
            groups.append((bare(s.title), []))
        if s.blocks:
            groups[-1][1].append(s.id)
    groups = [g for g in groups if g[1]]
    if len(groups) > 8:
        words = lambda g: sum(doc.sections[i].words for i in g[1])
        big = sorted(groups, key=words, reverse=True)[:7]
        rest = [g for g in groups if g not in big]
        groups = [g for g in groups if g in big] + [(f"{len(rest)} shorter parts", [i for g in rest for i in g[1]])]
    return groups


def paragraphs(s, fade):
    out = []
    for i, b in enumerate(s.blocks):
        text = " ".join(b.plain.split())
        if text:
            what = {"code": "Code", "table": "A table"}.get(b.kind) or " ".join(text.split()[:5])
            out.append(Node(clip(what, 40), len(text.split()), more=text, fade=fade, data=("block", s.id, i)))
    return out


class Reader(Explorer):
    keys = short = "click: go in   esc: back   q: quit"
    lines, head = 3, 4

    def __init__(self, doc, seen=None, shelf=False):
        self.doc, self.seen, self.shelf = doc, seen, shelf
        self.first, self.groups, self.gists, self.terms, self.plain, self.problems = None, None, {}, [], {}, {}
        self.waiting, self.wants = None, []             # ideas that wait until the person is back at the start; work to be done
        self.new = {s.id: seen.state(s) for s in doc.sections} if seen else {}
        self.replies, self.answering, self.sure, self.turn = [], None, False, 0
        self.now, self.scroll, self.came, self.seek = None, 0, None, None
        super().__init__(self.tree())

    # ---- what is known so far

    def tree(self):
        doc = self.doc
        self.everything = bare(doc.title)
        groups = [(g["name"], g["say"], g["sections"], ("idea", i)) for i, g in enumerate(self.groups)] if self.groups else \
                 [(name, "", ids, ("part", ids[0])) for name, ids in outline(doc)]
        kids = []
        for name, say, ids, data in groups:
            inside = []
            for i in ids:
                s, got = doc.sections[i], self.gists.get(i)
                fade = FADE[got["weight"]] if got and not self.new.get(i) else 0.0
                parts = paragraphs(s, fade)
                if parts:
                    title = self.name(i)
                    inside.append(Node(title, sum(p.size for p in parts), parts, say=got["gist"] if got else s.first, fade=fade, data=("section", i)))
            if len(inside) == 1 and not self.groups:
                say = say or inside[0].say
            if inside:
                dull = min(n.fade for n in inside)
                kids.append(Node(name, sum(n.size for n in inside), inside, say=say or ", ".join(n.name for n in inside), fade=dull, data=data))
        for i, n in enumerate(kids):
            n.color = GREY if i > 7 else None
        return Node(bare(doc.title), sum(k.size for k in kids), kids)

    def got(self, job, value, answer, problem=None):
        if problem:
            self.problems[job] = problem
            if job == "explain":
                self.plain[value] = f"Couldn't put it in plain words: {problem}"
            return
        self.drawn = None                                   # the marks in the margin may be others now
        if job == "first":
            self.first = answer
        elif job == "explain":
            self.plain[value] = answer
        elif job == "ideas":
            self.waiting = answer
        elif job == "sections":
            self.gists.update(answer["gists"])
            have = {t["term"].lower() for t in self.terms}
            self.terms += [t for t in answer["terms"] if t["term"].lower() not in have]
            self.update(self.tree())
        self.settle_in()

    def settle_in(self):
        """Claude's parts replace the headings, but not under someone who has already gone into one."""
        if self.waiting and self.focus is self.root and (not self.small or self.came is None or self.came == []):
            self.groups, self.waiting = self.waiting, None
            self.update(self.tree())
            if self.small:
                self.pick = self.section_node(self.now)

    def sheets(self):
        """The document from top to bottom, each line belonging to the node of its paragraph."""
        at, out, titles = {n.data: n for n in self.nodes if n.data}, [], []
        for s in self.doc.sections:
            node = at.get(("section", s.id))
            if s.title and s.part < 2:
                titles.append(bare(s.title))
            if not node:
                continue                                    # a heading with nothing under it goes with what follows
            out += [(node, "title", t, 0) for t in titles]
            titles = []
            for i, b in enumerate(s.blocks):
                n = at.get(("block", s.id, i))
                if n and b.kind == "table":
                    rows = [[" ".join("".join(x.text for x in cell).split()) for cell in row] for row in b.rows]
                    out.append((n, "code", "\n".join("   ".join(row) for row in rows), 0))
                elif n:
                    out.append((n, "code" if b.kind == "code" else "item" if b.depth else "text", b.text if b.kind == "code" else b.plain, 3 * b.depth))
        return [out]

    def flag(self, n):
        i = n.data[1]
        if any(a["section"] == i and not self.reply(("ask", j)) for j, a in self.asked()):
            return ASK
        state = self.new.get(i)
        if state == "changed" and n.data[0] == "block":
            state = self.doc.sections[i].blocks[n.data[2]].mark not in self.seen.blocks(self.doc.sections[i])
        return NEW if state and self.seen and (state != "changed") else None

    def section_node(self, i):
        return next((n for n in self.nodes if n.data == ("section", i)), None)

    def loading(self):
        return not self.groups and not self.waiting and "ideas" not in self.problems and not self.problems.get("off")

    # ---- the words beside the page

    def amount(self, n):
        return length(n.size)

    def title(self):
        if self.first:
            return self.first["point"] + (" (A number here isn't in the document: check it.)" if self.first["unsure"] else "")
        if "first" in self.problems:
            return f"{bare(self.doc.title)}. No summary: {self.problems['first']}"
        return f"{bare(self.doc.title)}. Claude is reading it. You can already look around."

    def facts(self):
        key = sum(self.doc.sections[i].words for i, g in self.gists.items() if g["weight"] == "key")
        total = minutes(self.doc.words)
        return f"{minutes(key)} of {total} matters most" if key and key < 0.8 * self.doc.words and minutes(key) != total else f"{total} to read"

    def reserve(self):
        return 26

    def asked(self, sections=None):
        return [(i, a) for i, a in enumerate(self.first["needs_you"] if self.first else []) if sections is None or a["section"] in sections]

    def reply(self, key):
        return next((r for r in self.replies if r.key == key), None)

    def question(self, i, a, width):
        done = self.reply(("ask", i))
        out = [("", INK2)] + [(x, ASK) for x in wrap(a["question"], width, 2)]
        for option in a["options"]:
            mine = done and done.text == option
            out.append((f"  {'●' if mine else '○'} {option}", INK if mine or not done else INK2, ("answer", i, option)))
        if self.answering == ("ask", i):
            out.append((f"  › {self.typing}▏", INK))
        else:
            own = done and done.text not in a["options"]
            out.append((f"  ● {done.text}" if own else "  ○ Something else…" if a["options"] else "  ○ Write an answer…", INK if own else INK2, ("write", ("ask", i))))
        return out

    def below(self, n):
        width = min(75, self.size[0] - self.left - self.box[0] - 6) if self.wide else self.size[0] - 6
        if n.data and n.data[0] == "block":
            s = n.parent
            return [("", INK2), (s.name, INK)] + [(x, BODY) for x in wrap(s.say, width, 3)] + [("", INK2)] + [(x, INK2) for x in wrap(n.more, width, 5)]
        if n.data and n.data[0] == "section" and self.focus.data != n.parent.data:
            return [("", INK2), (n.name, INK)] + [(x, BODY) for x in wrap(n.say, width, 3)]
        out = []
        inside = None if n is self.root else {k.data[1] for k in n.kids if k.data[0] == "section"}
        asked = self.asked(inside)
        left = [x for x in asked if not self.reply(("ask", x[0])) or self.answering == ("ask", x[0])]
        if left:                                            # one at a time: the next one comes when this one is answered
            out += self.question(*left[self.turn % len(left)], width)
            if len(left) > 1:
                out.append((f"  ▸ {len(left) - 1} more question{'s' * (len(left) > 2)}", INK2, ("next",)))
        if self.replies:
            out += [("", INK2), (self.sending(), NEW, ("send",))]
        fresh = [i for i, state in self.new.items() if state and (inside is None or i in inside)]
        if fresh and self.seen:
            out += [("", INK2), (f"New since you read it {self.seen.when}:", NEW)]
            out += [(f"  {self.name(i)}", BODY, ("open", i)) for i in fresh[:4]] + ([(f"  and {len(fresh) - 4} more", INK2)] if len(fresh) > 4 else [])
        if n is self.root and any(g["weight"] != "key" for g in self.gists.values()):
            out += [None, ("", INK2), ("Bright is worth reading. Faded is details and history.", INK2)]
        return out

    def sending(self):
        n = len(self.replies)
        return f"▸ Send {'your reply' if n == 1 else f'{n} replies'} to the agent"

    def name(self, i):
        s, got = self.doc.sections[i], self.gists.get(i)
        return got["name"] if got else " ".join(s.body.split()[:6]) + " …" if s.part > 1 else bare(s.title)

    # ---- moving around

    def enter(self, n):
        kind = n.data[0] if n.data else None
        if kind == "block":
            self.open(n.data[1], n.data[2])
        elif kind == "section":
            self.open(n.data[1])
        elif len(n.kids) == 1 and n.kids[0].data[0] == "section":
            self.open(n.kids[0].data[1])
        else:
            if self.small:
                self.shrink(False)
                self.now, self.came = None, None
            return False
        return True

    def open(self, i, block=None):
        if not self.small:
            self.came = self.focus.path()
        self.now, self.scroll, self.seek = i, 0, block
        self.focus = self.root
        self.pick = self.section_node(i)
        self.shrink(True)
        if i not in self.plain and self.doc.sections[i].words >= 60 and not self.problems.get("off"):
            self.plain[i] = None
            self.wants.append(("explain", i))

    def rest(self):
        return self.section_node(self.now) if self.small else None

    def back(self):
        if not self.small:
            if self.shelf:
                self.quit("back")
                return True
            return None
        self.focus = self.find(self.came or []) or self.root
        self.pick, self.now, self.came = None, None, None
        self.shrink(False)
        self.settle_in()
        return True

    def order(self):
        """Sections from top to bottom."""
        return sorted(n.data[1] for n in self.nodes if n.data and n.data[0] == "section")

    def arrow(self, way):
        if not self.small:
            return False
        if way in "AB":
            self.scroll += 3 if way == "B" else -3
        else:
            order = self.order()
            at = order.index(self.now) + (1 if way == "C" else -1)
            if 0 <= at < len(order):
                self.open(order[at])
        return True

    def wheel(self, way):
        self.scroll += 3 * way

    def tap(self, value):
        kind, *rest = value
        if kind == "answer":
            self.answer(("ask", rest[0]), self.first["needs_you"][rest[0]]["question"], rest[1])
        elif kind == "write":
            self.answering = rest[0]
            old = self.reply(rest[0])
            self.typing = old.text if old and not (rest[0][0] == "ask" and old.text in self.first["needs_you"][rest[0][1]]["options"]) else ""
        elif kind == "next":
            self.turn += 1
        elif kind == "open":
            self.open(rest[0])
        elif kind == "send":
            self.quit("sent")

    def answer(self, key, about, text):
        old, self.drawn = self.reply(key), None
        self.replies = [r for r in self.replies if r.key != key]
        if text and not (old and old.text == text):         # the same answer again takes it back
            self.replies.append(Reply(about, text, key))

    def typed(self, text):
        if text in ("\r", "\n"):
            key, said = self.answering, self.typing.strip()
            about = self.first["needs_you"][key[1]]["question"] if key[0] == "ask" else f"the part “{bare(self.doc.sections[key[1]].title)}”"
            self.replies = [r for r in self.replies if r.key != key]
            self.answer(key, about, said)
            self.typing = self.answering = None
        elif text in ("\x1b", "\x03"):
            self.typing = self.answering = None
        elif text in ("\x7f", "\x08"):
            self.typing = self.typing[:-1]
        elif text.isprintable():
            self.typing += text

    def signal(self):
        """Tells the terminal that a question is waiting here (OSC 7501), so that its tab can show it."""
        left = [a for i, a in self.asked() if not self.reply(("ask", i))]
        if not left:
            return b"\x1b]7501;state=clear\x1b\\" if self.first else b""
        text = base64.b64encode("".join(c for c in left[0]["question"] if c.isprintable()).encode()[:200]).decode()
        return f"\x1b]7501;state=blocked:kind=question:app=plainly:msg={text}\x1b\\".encode()

    def key(self, name):
        if name == "s" and self.replies:
            self.quit("sent")
        elif name.isdigit() and not self.small:
            line = next((t for t in self.taps.values() if t[0] == "answer" and self.first["needs_you"][t[1]]["options"].index(t[2]) == int(name) - 1), None)
            if line:
                self.tap(line)

    def quit(self, how="closed"):
        if how != "sent" and self.replies and not self.sure:
            n = len(self.replies)
            self.sure, self.note = True, f"{n} repl{'ies' if n > 1 else 'y'} not sent. s: send   q again: close without sending"
            return
        self.done = how

    def message_for_agent(self):
        name = self.doc.path or self.doc.title
        return f"About {name}:\n" + "\n".join(f"- {r.about} → {r.text}" if r.key[0] == "ask" else f"- On {r.about}: {r.text}" for r in self.replies) + "\n"

    # ---- a section as a page

    def page(self, put, rows, cols):
        s, node = self.doc.sections[self.now], self.section_node(self.now)
        looked = self.pick                                  # another place on the map says what it is, too
        while looked and looked.data and looked.data[0] == "block":
            looked = looked.parent
        x = self.left + self.box[0] + 3
        width = min(cols - x - 2, 84)
        order = self.order()

        def about(n):
            section = n.data[1] if n.data[0] == "section" else None
            got = self.gists.get(section)
            weight = {"key": "worth reading", "detail": "details", "record": "history"}.get(got["weight"]) if got else None
            state = self.new.get(section) and f"{self.new[section]} since you read it"
            out = [(n.parent.name, self.base[n.parent.id])] if section is not None else []
            out += [(line, INK) for line in wrap(n.name, width, 2)]
            out.append((clip(", ".join(q for q in (length(n.size), weight, state, f"{order.index(section) + 1} of {len(order)}" if section is not None else "") if q), width), INK2))
            return out + [("", INK2)] + [(line, BODY) for line in wrap(n.say, width, 3)] if got or n is not node else out

        put(0, x, clip("‹ " + self.everything, width), INK2)
        self.taps[0] = ("back",)
        mine = about(node)
        for i, (text, color) in enumerate((about(looked) if looked and looked is not self.root else mine)[:max(7, len(mine))]):
            put(2 + i, x, text, color)
        body = self.body(width)
        top = 3 + len(mine)
        room = rows - top - 2
        if self.seek is not None:
            at = next((j for j, line in enumerate(body) if line.block == self.seek), 0)
            self.scroll, self.seek = at - 1 if at else 0, None
        self.scroll = max(0, min(self.scroll, len(body) - room))
        for j, line in enumerate(body[self.scroll:self.scroll + room]):
            c = x
            if line.bar is not None:
                put(top + j, x - 2, "▌", line.bar)
            for text, color, back in line.parts:
                put(top + j, c, text, color, back)
                c += cells(text)
            if line.tap:
                self.taps[top + j] = line.tap
        if len(body) > room:                                # how far down the page this is
            size = max(1, round(room * room / len(body)))
            at = round((room - size) * self.scroll / (len(body) - room))
            for j in range(size):
                put(top + at + j, cols - 1, "▐", INK2)
        if self.note:
            put(rows - 1, 1, clip(self.note, cols - 2), INK)
        else:
            put(rows - 1, 1, clip("wheel: read on   → ←: next, previous   click the small page: go there   esc: back   q: quit", cols - 2), INK2)

    def body(self, width):
        s, out = self.doc.sections[self.now], []
        for i, a in self.asked({s.id}):
            out += [Line([(line[0], line[1], None)], tap=line[2] if len(line) > 2 else None) for line in self.question(i, a, width)[1:]] + [Line()]
        plain = self.plain.get(s.id)
        if s.id in self.plain:
            out.append(Line([("In plain words", INK2, None)]))
            if plain is None:
                out.append(Line([("Claude is writing this…", INK2, None)]))
            else:
                for b in blocks(PARSER.parse(plain)):
                    out += lay(b, width, INK) + [Line()]
                out.pop()
            out.append(Line())
        words = [t for t in self.terms if re.search(r"(?<!\w)" + re.escape(t["term"]) + r"(?!\w)", s.body, re.I)]
        if words:
            out.append(Line([("Words it uses", INK2, None)]))
            for t in words[:6]:
                guess = " (a guess)" if t["source"] == "guess" else ""
                for j, x in enumerate(wrap(f"{t['term']}: {t['meaning']}{guess}", width)):
                    cut = len(t["term"]) + 1 if not j else 0
                    out.append(Line([(x[:cut], INK, None), (x[cut:], INK2, None)]))
            out.append(Line())
        if out:
            out += [Line([(clip("The document's own words" + "  " + "─" * width, width).rstrip("…"), INK2, None)]), Line()]
        old = self.seen.blocks(s) if self.seen and self.new.get(s.id) == "changed" else None
        for i, b in enumerate(s.blocks):
            fresh = self.new.get(s.id) == "new" or old is not None and b.mark not in old
            for line in lay(b, width, BODY):
                line.bar, line.block = NEW if fresh else None, i
                out.append(line)
            out.append(Line(block=i))
        key = ("note", s.id)
        mine = self.reply(key)
        if self.answering == key:
            out += [Line([(x, INK, None)]) for x in wrap(f"› {self.typing}▏", width)]
        else:
            out.append(Line([(clip(f"▸ You said: {mine.text}" if mine else "▸ Say something to the agent about this part", width), NEW, None)], tap=("write", key)))
        if self.replies:
            out += [Line([(self.sending(), NEW, None)], tap=("send",))]
        return out


# ---- the document's own words, as lines

class Line:
    def __init__(self, parts=(), tap=None, bar=None, block=None):
        self.parts, self.tap, self.bar, self.block = list(parts), tap, bar, block

    @property
    def text(self):
        return "".join(p[0] for p in self.parts)


def flow(spans, width, ink):
    """Styled words broken into lines of at most `width` cells."""
    lines, line, used = [], [], 0
    def end():
        nonlocal line, used
        while line and line[-1][0].isspace():
            line.pop()
        lines.append(Line(join(line)))
        line, used = [], 0
    for s in spans:
        color = NEW if s.link else INK if s.bold else ink
        back = CODE if s.code else None
        for i, part in enumerate(s.text.split("\n")):
            if i:
                end()
            for word in re.findall(r"\s+|\S+", part):
                word = " " if word.isspace() else word
                n = cells(word)
                if word != " " and used + n > width and line:
                    end()
                if word == " " and not line:
                    continue
                while cells(word) > width:
                    line.append((word[:width], color, back))
                    word = word[width:]
                    end()
                    n = cells(word)
                line.append((word, color, back))
                used += n
    if line:
        end()
    return lines


def join(parts):
    out = []
    for text, color, back in parts:
        if out and out[-1][1] is color and out[-1][2] is back:
            out[-1] = (out[-1][0] + text, color, back)
        else:
            out.append((text, color, back))
    return out


def lay(b, width, ink):
    """One block as lines."""
    if b.kind == "rule":
        return []
    if b.kind == "code":
        rows = b.text.split("\n")
        out = [Line([((" " + clip(x, width - 2)).ljust(width), BODY, CODE)]) for x in rows]
        return out
    if b.kind == "table":
        return table(b, width, ink)
    indent = 2 * max(0, b.depth - 1)
    lead = b.marker + " " if b.marker else "  " if b.depth else "│ " if b.quote else ""
    out = flow(b.spans, width - indent - len(lead), INK2 if b.quote else ink)
    for i, line in enumerate(out):
        line.parts.insert(0, (" " * indent + (lead if i == 0 or b.quote else " " * len(lead)), INK2, None))
    return out


def table(b, width, ink):
    plain = [["".join(s.text for s in cell).replace("\n", " ") for cell in row] for row in b.rows]
    if not plain:
        return []
    n = max(map(len, plain))
    plain = [row + [""] * (n - len(row)) for row in plain]
    wide = [max(cells(row[i]) for row in plain) for i in range(n)]
    out = []
    if sum(wide) + 2 * (n - 1) <= width:
        for j, row in enumerate(plain):
            text = "  ".join(x + " " * (w - cells(x)) for x, w in zip(row, wide))
            out.append(Line([(text.rstrip(), INK2 if j == 0 else ink, None)]))
        return out
    head = plain[0]
    for row in plain[1:]:                                   # too wide: each row becomes a small list
        for i, x in enumerate(row):
            if x:
                lead = "" if i == 0 or not head[i] else f"{head[i]}: "
                for k, y in enumerate(wrap(lead + x, width - (2 if i else 0))):
                    out.append(Line([("  " if i else "", ink, None), (y, INK if i == 0 else ink, None)]))
        out.append(Line())
    return out[:-1]
