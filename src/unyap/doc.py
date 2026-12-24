"""Markdown in, sections of simple blocks out."""
import hashlib, os, re
from dataclasses import dataclass, field, replace

from markdown_it import MarkdownIt

PARSER = MarkdownIt("commonmark").enable(["table", "strikethrough"])
PART = 700                  # a longer section is read in parts of about this many words


@dataclass
class Span:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    strike: bool = False
    link: str = ""


@dataclass
class Block:
    kind: str               # text, code, table or rule
    spans: list = field(default_factory=list)
    marker: str = ""        # a bullet, number or tick box
    depth: int = 0          # how deep in lists it is
    quote: bool = False
    rows: list = field(default_factory=list)            # of cells, each a list of spans; the first row is the header
    text: str = ""          # code

    @property
    def plain(self):
        if self.kind == "table":
            return "\n".join(" | ".join("".join(s.text for s in cell) for cell in row) for row in self.rows)
        return self.text or "".join(s.text for s in self.spans)

    @property
    def mark(self):
        return digest(self.kind + self.plain)


@dataclass
class Section:
    id: int
    title: str
    level: int
    blocks: list
    source: str
    part: int = 0           # which part of a long section, from 1

    @property
    def body(self):
        return "\n\n".join(b.plain for b in self.blocks)

    @property
    def words(self):
        return len(self.body.split())

    @property
    def mark(self):
        return digest(self.body)

    @property
    def first(self):
        """Its own first sentence, for when there is no summary."""
        text = " ".join(next((b.plain for b in self.blocks if b.kind == "text" and b.plain.strip()), "").split())
        cut = re.match(r"(.{20,}?[.!?])(\s|$)", text)
        words = (cut[1] if cut else text).split()
        return " ".join(words[:28]) + (" …" if len(words) > 28 else "")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def spans(tokens):
    out, now = [], Span("")
    for t in tokens or []:
        if t.type in ("strong_open", "strong_close"):
            now = replace(now, bold=t.nesting > 0)
        elif t.type in ("em_open", "em_close"):
            now = replace(now, italic=t.nesting > 0)
        elif t.type in ("s_open", "s_close"):
            now = replace(now, strike=t.nesting > 0)
        elif t.type in ("link_open", "link_close"):
            now = replace(now, link=t.attrs.get("href", "") if t.nesting > 0 else "")
        elif t.type == "code_inline":
            out.append(replace(now, text=t.content, code=True))
        elif t.type == "image":
            out.append(replace(now, text=f"[picture: {t.content or t.attrs.get('src', '')}]", italic=True))
        elif t.type in ("softbreak", "hardbreak"):
            out.append(replace(now, text=" " if t.type[0] == "s" else "\n"))
        elif t.type == "html_inline":
            out += [replace(now, text="\n")] if t.content.lower().startswith("<br") else []
        elif t.content:
            out.append(replace(now, text=t.content))
    return out


def blocks(tokens):
    out, lists, quote, marker, table = [], [], 0, "", None
    for t in tokens:
        if t.type in ("bullet_list_open", "ordered_list_open"):
            lists.append(None if t.type[0] == "b" else int(t.attrs.get("start", 1)))
        elif t.type in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif t.type == "list_item_open":
            marker = "•" if lists[-1] is None else f"{lists[-1]}."
            lists[-1] = lists[-1] and lists[-1] + 1
        elif t.type in ("blockquote_open", "blockquote_close"):
            quote += t.nesting
        elif t.type == "table_open":
            table = []
        elif t.type == "tr_open":
            table.append([])
        elif t.type == "table_close":
            out.append(Block("table", rows=table, depth=len(lists)))
            table = None
        elif t.type == "inline" and table is not None:
            table[-1].append(spans(t.children))
        elif t.type == "inline":
            s = spans(t.children)
            box = marker and s and re.match(r"\[([ xX])\] ", s[0].text)
            if box:
                marker, s[0].text = "☐" if box[1] == " " else "☑", s[0].text[4:]
            out.append(Block("text", s, marker, len(lists), quote > 0))
            marker = ""
        elif t.type in ("fence", "code_block"):
            out.append(Block("code", text=t.content.rstrip("\n").expandtabs(4), depth=len(lists)))
        elif t.type == "hr":
            out.append(Block("rule"))
        elif t.type == "html_block":
            text = re.sub(r"<!--.*?-->|<[^>]+>", "", t.content, flags=re.S).strip()
            out += [Block("text", [Span(text)])] if text else []
    return out


class Document:
    def __init__(self, text, path=""):
        self.path, self.text = path, text
        body = re.sub(r"\A---\n.*?\n---\n", "", text.replace("\r\n", "\n"), count=1, flags=re.S)
        lines, tokens = body.split("\n"), PARSER.parse(body)
        starts = [i for i, t in enumerate(tokens) if t.type == "heading_open" and t.level == 0]
        self.sections = []
        for a, b in zip([None, *starts], [*starts, len(tokens)]):
            line = 0 if a is None else tokens[a].map[0]
            end = tokens[b].map[0] if b < len(tokens) else len(lines)
            title = "" if a is None else "".join(s.text for s in spans(tokens[a + 1].children)).strip()
            level = 0 if a is None else int(tokens[a].tag[1])
            inside = blocks(tokens[a + 3 if a is not None else 0:b])
            if a is not None or inside:
                self.add(title, level, inside, "\n".join(lines[line:end]))
        self.title = next((s.title for s in self.sections if s.level == 1), "") or os.path.basename(path)

    def add(self, title, level, inside, source):
        parts, size = [[]], 0
        for b in inside:
            n = len(b.plain.split())
            if parts[-1] and size + n > PART and not (b.kind != "text" and size < PART):
                parts.append([])
                size = 0
            parts[-1].append(b)
            size += n
        for i, p in enumerate(parts):
            s = Section(len(self.sections), title, level, p, source, i + 1 if len(parts) > 1 else 0)
            if len(parts) > 1:                          # the parsed text stands in for the source of a part
                s.source = f"{'#' * max(level, 1)} {title} (part {i + 1})\n\n{s.body}"
            self.sections.append(s)

    @property
    def words(self):
        return sum(s.words for s in self.sections)
