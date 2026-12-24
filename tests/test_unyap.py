import fcntl, json, os, pty, re, select, struct, subprocess, sys, termios, time

import numpy as np
import pytest

from unyap import __version__, brief, cli, demo, history
from unyap.doc import PART, Document
from unyap.explorer import ASK, LETTERS, NEW, cells, lines_of
from unyap.picker import Picker
from unyap.reader import Reader, lay, minutes, outline


@pytest.fixture
def doc():
    return demo.document()


ANSWERS = [("first", None), ("ideas", None), ("sections", 0)]


@pytest.fixture
def reader(doc):
    r = Reader(doc, demo.seen())
    r.resize(90, 66, (14, 28))
    told = demo.answers()
    for job, value in ANSWERS:
        r.got(job, value, told(job, value))
    return r


def words(r):
    return ["".join(row).rstrip() for row in r.frame(blocks=False)[0]]


def said(r):
    return " ".join(" ".join(words(r)).split())


def click(r, text):
    """Click a line beside the page by what it says."""
    row = next(i for i, line in enumerate(words(r)) if text in line)
    what = r.at(r.listing[0] + 2, row)
    r.tap(what[1]) if isinstance(what, tuple) else r.enter(what)


# ---- the document

def test_every_word_of_the_document_is_kept():
    text = "---\ntitle: x\n---\nIntro.\n\n# One\n\npara *it* **bo** `co` [li](u)\n\n- a\n  - b\n1. c\n- [x] d\n\n> q\n\n```sh\n# not a heading\n```\n\n| h | i |\n|---|---|\n| j | k |\n\n## Two\n\n***\nend"
    d = Document(text, "x.md")
    assert [(s.title, s.level) for s in d.sections] == [("", 0), ("One", 1), ("Two", 2)]
    assert " ".join(d.sections[1].body.split()) == "para it bo co li a b c d q # not a heading h | i j | k"
    assert [(b.marker, b.depth) for b in d.sections[1].blocks[1:5]] == [("•", 1), ("•", 2), ("1.", 1), ("☑", 1)]
    assert d.sections[2].body.endswith("end") and d.title == "One"


def test_a_very_long_section_is_read_in_parts_that_lose_nothing():
    d = Document("# T\n\n" + "\n\n".join(f"p{i} " + "word " * 99 for i in range(20)))
    assert [s.part for s in d.sections] == [1, 2, 3] and all(s.words <= PART for s in d.sections)
    assert "\n\n".join(s.body for s in d.sections).split() == [w for i in range(20) for w in [f"p{i}"] + ["word"] * 99]


def test_an_empty_document_has_no_sections():
    assert Document("").sections == [] and Document("\n<!-- x -->\n").sections == []


# ---- checking Claude's answers

def test_every_quote_in_the_demo_is_real(doc):
    got = brief.check_first(doc, demo.FIRST)
    assert len(got["needs_you"]) == len(demo.FIRST["needs_you"]) and not got["unsure"]
    assert [a["section"] for a in got["needs_you"]] == [3]
    assert not any(g["unsure"] for g in brief.check_sections(doc, demo.SECTIONS)["gists"].values())


def test_an_invented_quote_or_number_is_left_out(doc):
    ask = lambda q, quote: {"question": q, "why": "", "options": [], "quote": quote}
    got = brief.check_first(doc, {"point": "It is 99 times faster.", "needs_you": [
        ask("Approve it?", "the owner approved the whole plan"), ask("Is 55 enough?", "Workers poll every 2 s"), ask("Is 2 seconds fine?", "workers POLL every 2 s.")]})
    assert [a["question"] for a in got["needs_you"]] == ["Is 2 seconds fine?"] and got["unsure"]


def test_every_section_lands_in_exactly_one_group(doc):
    g = lambda name, *ids: {"name": name, "say": "", "sections": list(ids)}
    got = brief.check_ideas(doc, {"ideas": [g("a", 1, 2, 2, 99), g("b", 2, 3), g("c", 1)]})
    assert [(x["name"], x["sections"]) for x in got] == [("a", [1, 2]), ("b", [3]), ("Everything else", [4, 5, 6, 7, 8, 9])]


def test_a_long_document_is_asked_about_in_parts_that_miss_nothing():
    d = Document("\n\n".join(f"## S{i}\n\nword word" for i in range(60)))
    got = brief.batches(d)
    assert len(got) == 3 and [s.id for b in got for s in b] == list(range(60))


def test_a_wrong_number_in_a_section_is_marked(doc):
    got = brief.check_sections(doc, {"sections": [{"id": 4, "gist": "It takes 10 seconds.", "weight": "key"}, {"id": 2, "gist": "Takes 9 s.", "weight": "key"},
                                                  {"id": 77, "gist": "x", "weight": "key"}], "terms": [{"term": "nowhere", "meaning": "x", "source": "guess"}]})
    assert got["gists"][4]["unsure"] is False and got["gists"][2]["unsure"] is True and 77 not in got["gists"] and got["terms"] == []


def test_a_huge_document_is_cut_to_fit_and_says_so():
    d = Document("\n\n".join(f"## S{i}\n\n" + "word " * 650 for i in range(300)))
    some, skimmed = brief.chosen(d)
    text = brief.numbered(some, brief.LIMIT // len(some))
    assert skimmed and len(text.split()) <= brief.LIMIT * 1.05 and "[[299]]" in text and "[[100]]" not in text


def test_claude_is_asked_once_and_without_tools(doc, tmp_path, monkeypatch):
    fake = tmp_path / "bin" / "claude"
    fake.parent.mkdir()
    fake.write_text(f"#!{sys.executable}\nimport json, sys\nopen({str(tmp_path / 'calls')!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                    f"assert '[[3]]' in sys.stdin.read()\nprint(json.dumps(dict(structured_output=json.loads({json.dumps(demo.FIRST)!r}))))\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    assert brief.first(doc) == brief.first(doc) and brief.first(doc)["point"] == demo.FIRST["point"]
    calls = [json.loads(line) for line in (tmp_path / "calls").read_text().splitlines()]
    assert len(calls) == 1 and calls[0][calls[0].index("--tools") + 1] == "" and "--no-session-persistence" in calls[0]


def test_claude_is_found_without_the_shells_path(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".local/bin").mkdir(parents=True)
    (tmp_path / ".local/bin/claude").write_text("")
    (tmp_path / ".local/bin/claude").chmod(0o755)
    assert brief.program() == str(tmp_path / ".local/bin/claude")


@pytest.mark.parametrize("prints, says", [("", "no answer"), ('{"is_error": true, "result": "Usage limit reached"}', "Usage limit"), ("{}", "no answer")])
def test_when_claude_fails_it_says_why(doc, tmp_path, monkeypatch, prints, says):
    (tmp_path / "claude").write_text(f"#!/bin/sh\ncat > /dev/null\necho '{prints}'\n")
    (tmp_path / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    with pytest.raises(brief.Failed, match=says):
        brief.first(doc)


# ---- what has been read before

def test_only_what_changed_is_new(doc):
    seen = demo.seen()
    assert {doc.sections[i].title: v for i, v in ((s.id, seen.state(s)) for s in doc.sections) if v} == {"OPEN: old exports": "new", "Numbers": "changed"}
    assert seen.when == "2 days ago" and seen.gone(doc) == 0


def test_a_renamed_section_is_not_new_and_a_removed_one_is_counted(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    path = str(tmp_path / "a.md")
    assert history.load(path) is None
    history.save(path, Document("## A\n\none\n\n## B\n\ntwo\n\n## C\n\nthree"))
    seen, now = history.load(path), Document("## A\n\none\n\n## Bee\n\ntwo")
    assert [seen.state(s) for s in now.sections] == [None, None] and seen.gone(now) == 1
    assert "three" not in open(history.file(path)).read()


# ---- the page

def test_the_parts_are_the_whole_document(reader, doc):
    for r in (reader, Reader(doc)):
        assert r.root.size == doc.words
        for n in r.nodes:
            assert not n.kids or n.size == sum(k.size for k in n.kids), n.name
        assert sorted(r.order()) == [s.id for s in doc.sections if s.blocks]


def test_the_first_screen_says_what_matters(reader):
    text = "\n".join(words(reader))
    for part in ("about five times faster", "matters most", "Where it stands", "Still undecided", "What should happen to old exports", "○ Hold them and ask customers",
                 "New since you read it 2 days ago", "click: go in   esc: back"):
        assert part in text, part
    assert "Dual-write" not in text                         # the document's own jargon waits until it is asked for


def test_it_can_be_used_before_claude_has_read_it(doc):
    r = Reader(doc)
    r.resize(90, 66, (14, 28))
    text = said(r).replace(" 2 min to read", "")
    assert "Claude is reading it" in text and "Status at 4f1c2aa" in text and "T9 cutover plan" in text
    assert len(outline(Document("\n\n".join(f"## S{i}\n\nword" for i in range(60))))) == 8


def test_the_small_page_has_every_word_in_the_documents_order(doc):
    r = Reader(doc)
    r.resize(90, 66, (14, 28))
    lines = lines_of(r.sheets()[0])
    places = [n.data[1] for n, _, _ in lines]
    assert places == sorted(places) and set(places) == set(r.order())
    drawn = sum(len(w) for n, kind, w in lines if kind != "title")
    assert drawn == sum(len(b.plain.replace(" | ", " ").split()) for s in doc.sections for b in s.blocks)
    assert all(z <= LETTERS for _, _, w in lines for _, z in w)


def test_pointing_at_a_line_finds_its_paragraph(reader):
    across, tall = reader.box
    found = [reader.at(reader.left + 5, reader.top + y) for y in range(tall)]
    order = [n.data[1] for n in found if n != "back"]
    assert order == sorted(order) and set(order) == set(reader.order())
    assert reader.at(reader.left + across + 1, reader.top + 30) is None
    reader.pick = next(n for n in found if n != "back" and n.data == ("block", 5, 2))
    text = said(reader)
    assert "The switch pauses imports for ten minutes" in text and "Flip IMPORT_READS=v2" in text
    lit = np.abs(reader.target() - reader.base).max(axis=1)
    here, other = reader.section_node(5), reader.section_node(1)
    assert lit[here.id:here.last].max() < 30 < lit[other.id:other.last].min()


def test_the_margin_shows_what_needs_you_and_what_is_new(reader):
    mark = lambda kind, *at: reader.flag(next(n for n in reader.nodes if n.data == (kind, *at)))
    assert mark("section", 3) is ASK and mark("section", 1) is None and mark("block", 4, 0) is NEW
    reader.tap(("answer", 0, "Hold them and ask customers"))
    assert mark("section", 3) is NEW                        # answered, but it is still new
    assert reader.drawn is None


@pytest.mark.parametrize("copies", [1, 12, 400])
def test_a_document_of_any_length_fits(copies):
    r = Reader(Document("\n\n".join([demo.TEXT] * copies)))
    for size in ((90, 66), (120, 42), (60, 30)):
        r.resize(*size, (14, 28))
        across, tall = r.box
        assert r.left + across <= size[0] and r.top + tall <= size[1]
        ends = [r.draft()["line"].max(), max(n.id for n in r.nodes if not n.kids)]
        assert ends[0] > 0.95 * ends[1]                     # down to the last lines


def test_the_way_back_is_a_line_that_can_be_clicked(reader):
    reader.focus = reader.root.kids[1]
    row = next(i for i, line in enumerate(words(reader)) if "‹" in line)
    assert reader.at(reader.listing[0] + 2, row) == ("tap", ("back",))
    reader.open(5)
    words(reader)
    assert reader.at(reader.listing[0] + 2, 0) == ("tap", ("back",))


def test_history_is_darker_than_what_matters(reader):
    dark = {n.name: n.fade for n in reader.nodes if n.data and n.data[0] == "section"}
    assert dark["Speed"] == 0 < dark["Dates that are hours off"] < dark["Test runs"]


def test_going_into_a_section_shows_it_in_plain_words_and_its_own(reader):
    reader.enter(reader.section_node(5))
    assert reader.small and reader.wants == [("explain", 5)]
    assert any("Claude is writing this" in x for x in words(reader))
    reader.got("explain", 5, demo.SWITCH)
    text = "\n".join(words(reader))
    for part in ("Switching over", "The switch", "nobody can import", "Dual-write: Saving every import", "The document's own words", "1. Freeze v1 writes for ten minutes", "back"):
        assert part in text, part
    reader.wants.clear()
    reader.back()
    assert not reader.small and reader.focus is reader.root
    reader.enter(reader.section_node(5))
    assert not reader.wants                                 # asked once


def test_a_paragraph_opens_its_section_at_that_paragraph(doc):
    d = Document("## A\n\n" + "\n\n".join(f"paragraph {i} " + "word " * 30 for i in range(30)))
    r = Reader(d)
    r.resize(90, 40, (14, 28))
    r.enter(next(n for n in r.nodes if n.data == ("block", 0, 20)))
    r.got("explain", 0, "Short.")
    text = "\n".join(words(r))
    assert "paragraph 20" in text and "paragraph 2 " not in text
    for _ in range(50):
        r.wheel(1)
    assert "Say something to the agent" in "\n".join(words(r))


def test_back_returns_to_where_it_was(reader):
    idea = next(n for n in reader.root.kids if n.name == "What gets better")
    reader.focus = idea
    assert reader.enter(idea.kids[0]) and reader.focus is reader.root
    assert reader.arrow("C") and reader.now == 3
    reader.back()
    assert reader.focus.name == "What gets better" and not reader.small


def test_claudes_parts_wait_for_someone_who_already_went_in(doc):
    r = Reader(doc)
    r.resize(90, 66, (14, 28))
    r.focus = r.root.kids[0]
    r.got("ideas", None, brief.check_ideas(doc, demo.IDEAS))
    assert not r.groups and r.waiting
    r.focus = r.root
    r.settle_in()
    assert [n.name for n in r.root.kids][0] == "Where it stands"


def test_answers_and_comments_go_back_together(reader):
    click(reader, "Hold them and ask customers")
    assert reader.replies[0].text == "Hold them and ask customers"
    reader.open(5)
    reader.got("explain", 5, demo.SWITCH)
    click(reader, "Say something to the agent")
    for key in "Go wit\x7fth ité\r":
        reader.typed(key)
    assert reader.typing is None
    assert reader.message_for_agent() == ("About import-v2.md:\n- What should happen to old exports that don't say their time zone? → Hold them and ask customers\n"
                                          "- On the part “T9 cutover plan”: Go with ité\n")
    reader.quit()
    assert not reader.done and "2 replies not sent" in reader.note
    click(reader, "Send 2 replies")
    assert reader.done == "sent"


def test_an_own_answer_can_be_typed_and_taken_back(reader):
    click(reader, "Something else")
    assert reader.typing == ""
    for key in "Ask me\r":
        reader.typed(key)
    assert reader.replies[0].text == "Ask me"
    reader.answer(("ask", 0), "q", "Ask me")
    assert not reader.replies
    reader.quit()
    assert reader.done == "closed"


def test_questions_come_one_at_a_time(doc):
    r = Reader(doc)
    r.resize(90, 66, (14, 28))
    q = lambda i: dict(demo.FIRST["needs_you"][0], question=f"Question {i}?", section=3)
    r.got("first", None, {"point": "x", "unsure": False, "skimmed": False, "needs_you": [q(1), q(2), q(3)]})
    seen = lambda: [i for i in (1, 2, 3) if any(f"Question {i}?" in x for x in words(r))]
    assert seen() == [1] and any("2 more questions" in x for x in words(r))
    click(r, "Assume UTC")
    assert seen() == [2]
    click(r, "1 more question")
    assert seen() == [3]


def test_words_are_explained_only_where_they_are_used(reader):
    reader.open(6)
    reader.got("explain", 6, "x")
    text = "\n".join(words(reader))
    assert "R-12: " not in text or "The time zone bug" in text
    assert "shim:" not in text


@pytest.mark.parametrize("size", [(90, 66), (177, 60), (60, 30), (30, 12)])
def test_it_draws_at_any_size(doc, size):
    r = Reader(doc, demo.seen())
    r.resize(*size, (14, 28))
    told = demo.answers()
    for job, value in ANSWERS:
        r.got(job, value, told(job, value))
    for step in (lambda: None, lambda: r.open(4), lambda: r.got("explain", 4, demo.SWITCH), lambda: r.wheel(1), r.back):
        step()
        w, h, px = r.picture()
        assert px.size == w * h and r.frame()[0].shape == (size[1], size[0])


def test_no_line_is_wider_than_the_page():
    wide = "| a | b |\n|---|---|\n| " + "long " * 40 + " | x |\n\n- " + "w" * 300 + "\n\n```\n" + "c" * 300 + "\n```\n\n> " + "日本語 " * 60
    for width in (30, 84):
        for b in Document(wide).sections[0].blocks:
            for line in lay(b, width, None):
                assert cells(line.text) <= width


def test_without_claude_the_document_is_still_there(doc):
    r = Reader(doc)
    r.resize(90, 66, (14, 28))
    r.problems.update(first="Claude is turned off", off=True)
    assert "No summary: Claude is turned off" in said(r).replace(" 2 min to read", "")
    r.open(5)
    assert not r.wants and "Freeze v1 writes" in "\n".join(words(r))


def test_it_finds_the_documents_an_agent_named(tmp_path):
    (tmp_path / "docs").mkdir()
    for n in ("a.md", "docs/b.md", "c.md"):
        (tmp_path / n).write_text("x")
    real = [os.path.realpath(tmp_path / n) for n in ("docs/b.md", "a.md")]
    assert cli.named("Wrote a.md, gone.md and `docs/b.md` (see docs/b.md:12).", str(tmp_path)) == real


def test_newest_documents_come_first(tmp_path):
    git = lambda *a: subprocess.run(["git", "-C", tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)
    git("init")
    for i, n in enumerate(("old.md", "sub/new.md", "other.txt")):
        (tmp_path / n).parent.mkdir(exist_ok=True)
        (tmp_path / n).write_text(n)
        os.utime(tmp_path / n, (i * 1000, i * 1000))
    git("add", "old.md")
    git("commit", "-m", "x")
    assert [os.path.basename(p) for p in cli.newest(str(tmp_path / "sub"))] == ["new.md", "old.md"]


def squares(r):
    return [q for q in r.page.spots if q[4] == "map"]


def test_time_to_read_is_said_the_way_people_say_it():
    assert [minutes(220 * n) for n in (0, 1, 89, 90, 120, 207)] == ["1 min", "1 min", "89 min", "1 h 30 min", "2 h", "3 h 27 min"]


def test_choosing_a_document(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    names = ["report", "plan", "notes"]
    for i, n in enumerate(names):
        (tmp_path / f"{n}.md").write_text(f"# The {n} of the week\n" + "word " * 900 * (i + 1))
    paths = [str(tmp_path / f"{n}.md") for n in names]
    history.save(paths[1], Document((tmp_path / "plan.md").read_text(), paths[1]))
    history.save(paths[2], Document("old", paths[2]))
    os.utime(paths[1], (1000, 1000))
    os.utime(paths[2], (time.time() + 50, time.time() + 50))
    p = Picker(paths, 1, str(tmp_path))
    assert [f.state for f in p.files] == ["", "you've read it", "changed since you read it"]
    for size in ((90, 66), (30, 12)):
        p.resize(*size, (14, 28))
        assert p.picture()[2].size and p.frame()[0].shape == size[::-1]
    p.resize(90, 66, (14, 28))
    text = "\n".join(words(p))
    assert "Your agent just named one of these" in text and "Your agent just named it, written" in text and "Changed since you read it" in text
    assert p.enter(p.root.kids[1]) and p.done == paths[1]
    across, tall = p.box
    under = [p.at(p.left + c, p.top + r) for c in range(across) for r in range(tall)]
    seen = {n.name for n in under if n not in (None, "back")}
    assert seen == {"report.md", "plan.md", "notes.md"}     # the first page of each


def terminal(args, answer, then, env, size=(40, 100, 1000, 800)):
    """Run unyap in a pretend terminal that answers its questions, send it input, and return (exit code, output)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.update(env)
        os.execv(sys.executable, [sys.executable, "-m", "unyap", *args])
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", *size))
    out, end, todo, asked = b"", time.time() + 15, list(then), False
    while time.time() < end:
        try:
            if select.select([fd], [], [], 0.15)[0]:
                got = os.read(fd, 1 << 20)
                if not got:
                    break
                out += got
                for i in re.findall(rb"a=T,i=(\d)", got):
                    os.write(fd, b"\x1b_Gi=%s;OK\x1b\\" % i)          # the picture arrived
            elif asked and todo and b"\x1b[?2026l" in out:
                os.write(fd, todo.pop(0))
        except OSError:
            break
        if not asked and b"\x1b[c" in out:
            asked = os.write(fd, answer)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), out.decode("utf-8", "ignore")


YES = b"\x1b_Gi=31;OK\x1b\\\x1b[?1016;2$y\x1b[?62c"


def test_the_whole_program(tmp_path):
    env = dict(SSH_CONNECTION="x", XDG_STATE_HOME=str(tmp_path), PATH="/usr/bin:/bin")
    (tmp_path / "x.md").write_text(demo.TEXT)
    code, out = terminal(["--demo"], YES, [b""] * 8 + [b"1", b"\x1b[B", b"q", b"q"], env)
    plain = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", out).replace(" ", "")          # only cells that changed are written
    assert code == 0 and "1replynotsent" in plain and "state=blocked" in out and "state=clear" in out and "f=24,o=z" in out
    code, out = terminal([str(tmp_path / "x.md"), "--no-claude"], YES, [b" ", b"\x1b[<65;50;50M", b"\x1b"], env)
    assert code == 0 and len(os.listdir(tmp_path / "unyap")) == 1


def test_mistakes_are_explained(tmp_path):
    (tmp_path / "e.md").write_text("")
    run = lambda *a: subprocess.run([sys.executable, "-m", "unyap", *a], capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr
    assert "No such file" in run("nope.md")
    assert "is empty" in run(str(tmp_path / "e.md"))
    assert "needs a terminal" in run("--demo")


def test_version():
    out = subprocess.run([sys.executable, "-m", "unyap", "--version"], capture_output=True, text=True).stdout
    assert out == f"unyap {__version__}\n"
