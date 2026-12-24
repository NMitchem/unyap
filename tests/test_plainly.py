import fcntl, json, os, pty, re, select, struct, subprocess, sys, termios, time

import pytest

from plainly import brief, cli, demo, fonts, history
from plainly.doc import PART, Document
from plainly.picker import Picker
from plainly.reader import Reader, minutes


@pytest.fixture
def doc():
    return demo.document()


@pytest.fixture
def reader(doc):
    r = Reader(doc, demo.seen())
    r.resize(900, 700)
    r.got("first", None, brief.check_first(doc, demo.FIRST))
    r.got("sections", None, brief.check_sections(doc, demo.SECTIONS))
    return r


def spot(r, action, value=None):
    return next(s for s in r.page.spots if s[4] == action and value in (None, s[5]))


def click(r, action, value=None):
    x0, y0, x1, y1, *_ = spot(r, action, value)
    r.top = 0
    r.scroll(y0 - 100)
    r.click((x0 + x1) / 2, y0 - r.top + 3)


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
    assert got["dropped"] == 0 and not got["unsure"]
    assert [a["section"] for a in got["needs_you"]] == [3] and [s["section"] for s in got["steps"]] == [1, 1, 1, 5]
    assert not any(g["unsure"] for g in brief.check_sections(doc, demo.SECTIONS)["gists"].values())


def test_an_invented_quote_or_number_is_left_out(doc):
    bad = dict(demo.FIRST, point="It is 99 times faster.", decided=[
        {"text": "It was approved.", "quote": "the owner approved the whole plan"},
        {"text": "There are 55 workers.", "quote": "Workers poll every 2 s"},
        {"text": "Workers look every 2 seconds.", "quote": "workers POLL every 2 s."}])
    got = brief.check_first(doc, bad)
    assert [d["text"] for d in got["decided"]] == ["Workers look every 2 seconds."] and got["dropped"] == 2 and got["unsure"]


def test_a_wrong_number_in_a_section_is_marked(doc):
    got = brief.check_sections(doc, {"sections": [{"id": 4, "gist": "It takes 10 seconds.", "weight": "key"}, {"id": 2, "gist": "Takes 9 s.", "weight": "key"},
                                                  {"id": 77, "gist": "x", "weight": "key"}], "terms": [{"term": "nowhere", "meaning": "x", "source": "guess"}]})
    assert got["gists"][4]["unsure"] is False and got["gists"][2]["unsure"] is True and 77 not in got["gists"] and got["terms"] == []


def test_a_huge_document_is_cut_to_fit_and_says_so():
    d = Document("\n\n".join(f"## S{i}\n\n" + "word " * 650 for i in range(300)))
    text, skimmed = brief.numbered(d)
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

def test_it_starts_with_the_point_and_folds_the_rest(reader):
    assert [(i.kind, i.id) for i in reader.page.items] == [("ask", 0), *(("row", n) for n in (1, 2, 3, 4, 5)), ("group", 6)]
    click(reader, "group", 6)
    assert [i.id for i in reader.page.items if i.kind == "row"] == [1, 2, 3, 4, 5, 6, 7, 8, 9]


def test_new_sections_are_never_folded(doc):
    r = Reader(doc, demo.seen())
    r.resize(900, 700)
    r.got("sections", None, brief.check_sections(doc, {"terms": [], "sections": [dict(s, weight="record") for s in demo.SECTIONS["sections"]]}))
    assert {("row", 3), ("row", 4)} <= {(i.kind, i.id) for i in r.page.items}


def test_clicking_a_section_shows_the_original(reader):
    before = reader.page.height
    click(reader, "row", 2)
    assert reader.open == {2} and reader.page.height > before
    click(reader, "row", 2)
    assert reader.open == set() and reader.page.height == before


def test_a_line_opens_the_words_it_came_from(reader):
    click(reader, "source", (5, "Keep dual-write for 14 days so that going back is one flag."))
    assert 5 in reader.open and reader.at == ("row", 5)
    y = spot(reader, "quote")[1]
    assert reader.top <= y <= reader.top + reader.h


def test_answers_and_comments_go_back_together(reader):
    click(reader, "answer", (0, "Hold them and ask customers"))
    click(reader, "answer", (0, "Assume UTC (right for about 94%)"))           # a change of mind
    reader.at = ("row", 5)
    reader.text("cnot on a Friday")
    reader.key("enter")
    assert reader.footer()[0].startswith("s: send 2 replies")
    reader.text("q")
    assert not reader.done and "not sent" in reader.footer()[0]
    reader.text("s")
    assert reader.done == "sent"
    assert reader.message_for_agent() == ("About import-v2.md:\n- What should happen to old exports that don't say their time zone? → Assume UTC (right for about 94%)\n"
                                          "- On the section “T9 cutover plan”: not on a Friday\n")


def test_an_own_answer_can_be_typed(reader):
    click(reader, "answer", (0, None))
    reader.text("Use the customer's zone, s and q included")
    reader.key("enter")
    assert [r.text for r in reader.replies] == ["Use the customer's zone, s and q included"] and not reader.done
    reader.key("enter")
    reader.key("clear")
    reader.key("enter")
    assert reader.replies == []                     # an empty answer takes it back


def test_explaining_a_section_asks_once_and_shows_the_answer(reader):
    asked = []
    reader.start = lambda job, n: asked.append((job, n))
    reader.at = ("row", 5)
    reader.text("ee"[0])
    assert asked == [("explain", 5)] and 5 in reader.open
    short = reader.page.height
    reader.got("explain", 5, demo.PLAIN)
    assert reader.page.height > short
    reader.text("e")
    assert len(asked) == 1


def test_words_have_meanings_on_hover_but_not_inside_paths(doc):
    d = Document("## A\n\nThe shim is in `src/shim/a.py`, and `shim` runs it. The shim again.")
    r = Reader(d)
    r.resize(900, 700)
    r.got("sections", None, {"gists": {}, "terms": [{"term": "shim", "meaning": "A layer.", "source": "guess"}]})
    r.toggle(("row", 0))
    terms = [s for s in r.page.spots if s[4] == "term"]
    assert len(terms) == 1                          # once where it is first read
    assert r.move(terms[0][0] + 2, terms[0][1] + 5 - r.top) and r.spot(*r.mouse)[4] == "term"
    r.draw()


def test_the_summary_arriving_does_not_move_what_is_being_read(doc):
    r = Reader(doc)
    r.resize(900, 400)
    r.toggle(("row", 5))
    r.top = r.item(("row", 5)).y0 - 50
    r.got("first", None, brief.check_first(doc, demo.FIRST))
    assert r.item(("row", 5)).y0 - r.top == pytest.approx(50)


def test_keys_reach_everything_and_long_sections_scroll_first(reader):
    met = []
    for _ in range(60):
        reader.key("down")
        if reader.at not in met:
            met.append(reader.at)
    assert met == [(i.kind, i.id) for i in reader.page.items]
    reader.command("a")
    reader.resize(900, 200)
    reader.key("home")
    reader.at = ("row", 6)
    reader.top = reader.item(("row", 6)).y0
    top = reader.top
    reader.key("down")
    assert reader.at == ("row", 6) and reader.top > top


@pytest.mark.parametrize("w, h, u", [(260, 200, 1), (720, 500, 1), (3000, 1800, 2.2)])
def test_nothing_leaves_the_page_at_any_size(doc, w, h, u):
    r = Reader(Document(demo.TEXT + "\n\n## 日本語 🎉\n\n" + "x" * 400 + "\n\n```\n" + "y" * 400 + "\n```\n\n| " + " | ".join("abcdef") + " |\n" + "|---" * 6 + "|\n| " + " | ".join(["wide words here"] * 6) + " |\n"), demo.seen())
    r.resize(w, h, u)
    r.got("first", None, brief.check_first(doc, demo.FIRST))
    r.command("a")
    assert all(x0 >= 0 and x1 <= w for x0, _, x1, _, *_ in r.page.spots)
    while True:
        r.draw()
        if not r.scroll(h):
            break


def test_without_claude_the_document_is_still_there(doc):
    r = Reader(doc)
    r.resize(900, 700)
    r.got("first", None, None, "Claude Code isn't installed")
    r.got("sections", None, None, "Claude Code isn't installed")
    assert len([i for i in r.page.items if i.kind == "row"]) == 9 and r.draw()


def test_characters_the_font_lacks_come_from_another():
    f = fonts.font(20)
    assert "".join(t for t, _ in fonts.split("a → 日 b", f)) == "a → 日 b" and fonts.width("a\ufe0f", f) == fonts.width("a", f)


# ---- the program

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


def test_the_map_shows_every_section_by_its_length(doc):
    r = Reader(doc)
    r.resize(1300, 1500, 1.5)
    r.got("sections", None, brief.check_sections(doc, demo.SECTIONS))
    long = [s for s in doc.sections if s.blocks]
    assert list(dict.fromkeys(q[5] for q in squares(r))) == [s.id for s in long]
    wide = {s.id: sum(q[2] - q[0] for q in squares(r) if q[5] == s.id) for s in long}
    a, b = max(long, key=lambda s: s.words), min(long, key=lambda s: s.words)
    assert wide[a.id] > wide[b.id]
    pitch = 10 * r.u
    n = {i: round(w / pitch) for i, w in wide.items()}
    assert n[a.id] / max(1, n[b.id]) == pytest.approx(a.words / max(b.words, 1), rel=0.5)


def test_clicking_the_map_opens_that_section(doc):
    r = Reader(doc)
    r.resize(1300, 900, 1.5)
    r.got("sections", None, brief.check_sections(doc, demo.SECTIONS))
    x0, y0, x1, y1, _, section = squares(r)[-1]
    r.move((x0 + x1) / 2, (y0 + y1) / 2)
    r.draw()                                                # with its name in a card
    r.click((x0 + x1) / 2, (y0 + y1) / 2)
    assert r.at == ("row", section) and section in r.open
    assert 0 <= r.item(r.at).y0 - r.top < r.h


def test_time_to_read_is_said_the_way_people_say_it():
    assert [minutes(220 * n) for n in (0, 1, 89, 90, 120, 207)] == ["1 min", "1 min", "89 min", "1 h 30 min", "2 h", "3 h 27 min"]


def test_choosing_a_document(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    names = ["report", "plan", "notes"]
    for i, n in enumerate(names):
        (tmp_path / f"{n}.md").write_text(f"# The {n} of the week\n" + "word " * 900 * (i + 1))
    paths = [str(tmp_path / f"{n}.md") for n in names]
    from plainly.doc import Document
    history.save(paths[1], Document((tmp_path / "plan.md").read_text(), paths[1]))
    history.save(paths[2], Document("old", paths[2]))
    os.utime(paths[1], (1000, 1000))
    os.utime(paths[2], (time.time() + 50, time.time() + 50))
    p = Picker(paths, 1, str(tmp_path))
    assert [f.state for f in p.files] == ["", "read", "changed"]
    for size in ((1358, 1700, 1.55), (400, 300, 1.0)):
        p.resize(*size)
        assert p.draw().size == size[:2]
    p.text("j")
    p.key("enter")
    assert p.done == paths[1]
    p = Picker(paths)
    p.resize(1300, 1000, 1.5)
    x0, y0, x1, y1, *_ = next(q for q in p.page.spots if q[5] == 2)
    p.click((x0 + x1) / 2, (y0 + y1) / 2)
    assert p.done == paths[2]
    p = Picker(paths)
    p.resize(1300, 1000, 1.5)
    p.text("acesq")                                         # letters that mean something in the reader do nothing here
    assert p.done == "closed"


def terminal(args, answer, then, env, size=(40, 100, 1000, 800)):
    """Run plainly in a pretend terminal that answers its questions, send it input, and return (exit code, output)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.update(env)
        os.execv(sys.executable, [sys.executable, "-m", "plainly", *args])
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
    code, out = terminal(["--demo"], YES, [b"\x1b[B", b"1", b"q", b"q"], env)
    assert code == 0 and "1 reply not sent" in out and "state=blocked" in out and "state=clear" in out and "f=24,o=z" in out
    code, out = terminal([str(tmp_path / "x.md"), "--no-claude"], YES, [b" ", b"\x1b[<65;50;50M", b"\x1b"], env)
    assert code == 0 and len(os.listdir(tmp_path / "plainly")) == 1


def test_mistakes_are_explained(tmp_path):
    (tmp_path / "e.md").write_text("")
    run = lambda *a: subprocess.run([sys.executable, "-m", "plainly", *a], capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr
    assert "No such file" in run("nope.md")
    assert "is empty" in run(str(tmp_path / "e.md"))
    assert "needs a terminal" in run("--demo")
