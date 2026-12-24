"""unyap: walk through the long Markdown your coding agent wrote. You see the whole of it first, then go into what matters.

  unyap FILE            open a document here
  unyap                 choose one: the documents the agent beside you just named, then the newest ones
  unyap open FILE       for agents: open it in a pane beside this one
  unyap --text FILE     print what it says and what is in it
  unyap --demo          show an invented document

Claude reads the document through your own Claude Code (`claude -p`), so its text goes to Anthropic like
anything else you show Claude. With --no-claude nothing is sent and you get the document's own words.
"""
import argparse, json, os, queue, re, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

from . import __version__, brief, history
from .doc import Document


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return Document(f.read(), path)


def rex(*args, **more):
    return subprocess.run(["rex", *args], capture_output=True, text=True, timeout=10, **more)


def paste(block, text):
    """Put the text in another pane's prompt without submitting it."""
    event = {"block_id": block, "event": {"type": "paste", "payload": {"text": text}}}
    r = rex("api", "call", "-s", block, "block.event", "-", input=json.dumps(event))
    if r.returncode:
        raise RuntimeError(r.stderr.strip())


def named(text, folder):
    """Markdown files named in the text that exist, the last one first."""
    out = []
    for m in reversed(re.findall(r"[^\s`'\"()\[\]<>│┃|]+\.(?:md|markdown)\b", text)):
        path = os.path.realpath(os.path.join(folder, os.path.expanduser(m.removeprefix("file://"))))
        if path not in out and os.path.isfile(path):
            out.append(path)
    return out


def newest(folder):
    """Markdown files in the project that git sees as new, changed or recently committed."""
    git = lambda *a: subprocess.run(["git", "-C", folder, *a], capture_output=True, text=True, timeout=10, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}).stdout
    top = git("rev-parse", "--show-toplevel").strip()
    if not top:
        found = [os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".md")]
    else:
        names = git("ls-files", "-mo", "--exclude-standard", "--full-name", ":/*.md").splitlines()
        names += git("log", "-n", "60", "--name-only", "--format=", "--", ":/*.md").splitlines()
        found = [os.path.join(top, n) for n in dict.fromkeys(names) if n]
    return sorted((os.path.realpath(p) for p in found if os.path.isfile(p)), key=os.path.getmtime, reverse=True)


def choose(block):
    """The documents the person most likely means."""
    folder, said = os.getcwd(), ""
    if block:
        said = rex("capture", "-b", block).stdout
        try:                            # the folder the agent works in, if Rex knows
            got = json.loads(rex("api", "call", "com.superlogical.terminal.process", json.dumps({"block_id": block}), "-s", block).stdout)
            there = (got.get("foreground") or got.get("child") or {}).get("cwd")
        except (ValueError, AttributeError):
            there = None
        if there and os.path.isdir(there):
            folder = there
    first = named(said, folder)
    return (first + [p for p in newest(folder) if p not in first])[:12], len(first)


def ask_which(block):
    """The document the person picks, and whether there was more than one to pick from."""
    block = block or os.environ.get("REX_BLOCK")
    paths, n = choose(block)
    if not paths:
        sys.exit("No Markdown files here. Name one: unyap FILE")
    if len(paths) == 1:
        return paths[0], False
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        sys.exit("Name one of these: unyap FILE\n" + "\n".join(paths))
    from .explorer import run
    from .picker import Picker
    v = Picker(paths, n, os.path.realpath(os.getcwd()))
    run(v)
    if v.done in (True, "closed"):
        sys.exit(0)
    return v.done, True


class Asker:
    """Asks Claude in the background, a few things at a time, the most useful first."""

    def __init__(self, tell):
        self.tell, self.jobs, self.answers, self.wake, self.n = tell, queue.PriorityQueue(), queue.Queue(), os.pipe(), 0
        for _ in range(3):
            threading.Thread(target=self.work, daemon=True).start()

    def ask(self, job, value=None):
        self.n += 1
        self.jobs.put(({"explain": 0, "first": 1, "ideas": 2}.get(job, 3), self.n, job, value))

    def work(self):
        while True:
            _, _, job, value = self.jobs.get()
            try:
                out = job, value, self.tell(job, value), None
            except Exception as e:                          # whatever goes wrong, the document can still be read
                out = job, value, None, str(e) or type(e).__name__
            self.answers.put(out)
            os.write(self.wake[1], b"x")

    def tick(self, v):
        for want in v.wants:
            self.ask(*want)
        v.wants.clear()
        some = False
        while not self.answers.empty():
            v.got(*self.answers.get())
            some = True
        return some


def open_beside(argv):
    ap = argparse.ArgumentParser(prog="unyap open", description="Open a document beside this pane. The user's answers are pasted into this pane's prompt.")
    ap.add_argument("file")
    ap.add_argument("--focus", action="store_true", help="move the keyboard to it")
    a = ap.parse_args(argv)
    block = os.environ.get("REX_BLOCK")
    if not block:
        sys.exit("unyap open needs Rex. Elsewhere, ask the user to run: unyap FILE")
    read(a.file)                        # complain here, where the agent can see it
    r = rex("split", "-b", block, "--split=right", "--ratio=55", f"--focus={str(a.focus).lower()}", "--label=" + os.path.basename(a.file), "--shell=none", "--",
            sys.executable, "-m", "unyap", "--to", block, "--", os.path.abspath(a.file))
    if r.returncode:
        sys.exit("Couldn't open a pane: " + r.stderr.strip())
    print("Opened beside this pane. The user's answers will arrive in your prompt when they send them. Don't wait for them.")


def as_text(doc, model="sonnet"):
    with ThreadPoolExecutor(2) as pool:
        got, groups = pool.map(lambda f: f(doc, model), (brief.first, brief.ideas))
    out = [got["point"]]
    if got["skimmed"]:
        out.append("It is too long to read whole, so this is from the start of each part.")
    if got["needs_you"]:
        out += ["", "Needs an answer:"] + ["- " + a["question"] + (f" ({' / '.join(a['options'])})" if a["options"] else "") + " " + a["why"] for a in got["needs_you"]]
    return "\n".join(out + ["", "What is in it:"] + [f"- {g['name']}: {g['say']}" for g in groups])


def show(argv):
    ap = argparse.ArgumentParser(prog="unyap", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("file", nargs="?")
    ap.add_argument("--text", action="store_true", help="print the first screen as text")
    ap.add_argument("--no-claude", action="store_true", help="send nothing to Claude")
    ap.add_argument("--model", default="sonnet", help="the Claude model that reads it (default: sonnet)")
    ap.add_argument("--to", metavar="BLOCK", help="paste your answers into this Rex pane instead of the clipboard")
    ap.add_argument("--demo", action="store_true", help="show an invented document")
    a = ap.parse_args(argv)
    if a.demo:
        from . import demo
        doc, answers = demo.document(), demo.answers()
        def tell(job, value):
            time.sleep(0.6)                                 # long enough to see that it can be used before Claude is done
            return answers(job, value)
        read_it(doc, demo.seen(), tell, a)
        return
    while True:
        path, shelf = (a.file, False) if a.file else ask_which(a.to)
        doc, seen = read(path), history.load(path)
        if not doc.words:
            sys.exit(f"{path} is empty")
        if a.text or not (sys.stdin.isatty() and sys.stdout.isatty()):
            print(as_text(doc, a.model))
            return
        tell = lambda job, value: brief.first(doc, a.model) if job == "first" else brief.ideas(doc, a.model) if job == "ideas" else \
            brief.sections(doc, value, a.model) if job == "sections" else brief.explain(doc.sections[value], a.model)
        end = read_it(doc, seen, None if a.no_claude else tell, a, shelf)
        history.save(path, doc)
        if end != "back":
            return


def read_it(doc, seen, tell, a, shelf=False):
    from .explorer import run
    from .reader import Reader
    v = Reader(doc, seen, shelf)
    if tell:
        asker = Asker(tell)
        asker.ask("first")
        if len([s for s in doc.sections if s.blocks]) > 3:
            asker.ask("ideas")
        else:
            v.problems["ideas"] = "too short to need it"
        for i in range(len(brief.batches(doc))):
            asker.ask("sections", i)
        run(v, asker.wake, asker.tick)
    else:
        v.problems.update(first="Claude is turned off", off=True)
        run(v)
    sys.stdout.write("\x1b]7501;state=clear\x1b\\")
    if v.done == "sent":
        text = v.message_for_agent()
        if a.to:
            paste(a.to, text)
        elif sys.platform == "darwin":
            subprocess.run(["pbcopy"], input=text.encode())
            print(text + "\nCopied. Paste it into your agent.")
        else:
            print(text)
    return v.done


def main():
    argv = sys.argv[1:]
    held = "--to" in argv               # its pane closes when it ends, so leave time to read an error
    try:
        open_beside(argv[1:]) if argv[:1] == ["open"] else show(argv)
    except (KeyboardInterrupt, EOFError):
        sys.exit(130)
    except (SystemExit, OSError, RuntimeError, brief.Failed, subprocess.TimeoutExpired) as e:
        if isinstance(e, SystemExit) and not isinstance(e.code, str):
            raise
        message = f"Can't open {e.filename}: {e.strerror}" if isinstance(e, OSError) and e.filename and e.strerror else str(e)
        print(message, file=sys.stderr)
        if held and sys.stdin.isatty():
            input("\nPress Enter to close.")
        sys.exit(1)
