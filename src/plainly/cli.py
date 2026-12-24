"""plainly: read the long Markdown your coding agent wrote. The point comes first, the rest when you ask for it.

  plainly FILE            open a document here
  plainly                 choose one: the documents the agent beside you just named, then the newest ones
  plainly open FILE       for agents: open it in a pane beside this one
  plainly --text FILE     print the first screen as text
  plainly --demo          show an invented document

Claude reads the document through your own Claude Code (`claude -p`), so its text goes to Anthropic like
anything else you show Claude. With --no-claude nothing is sent and you get the document's own words.
"""
import argparse, json, os, re, subprocess, sys

from . import brief, history
from .doc import Document
from .reader import Reader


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
    block = block or os.environ.get("REX_BLOCK")
    paths, n = choose(block)
    if not paths:
        sys.exit("No Markdown files here. Name one: plainly FILE")
    if len(paths) == 1:
        return paths[0]
    home = os.getcwd() + os.sep
    print("\nWhich document?\n")
    for i, p in enumerate(paths, 1):
        if n and i in (1, n + 1):
            print("  Just named in the terminal" if i == 1 else "\n  Newest in this project")
        print(f"  {i:>2}  {p.removeprefix(home)}")
    while True:
        got = input("\nNumber, or Enter for the first: ").strip() or "1"
        if got.isdigit() and 1 <= int(got) <= len(paths):
            return paths[int(got) - 1]


def open_beside(argv):
    ap = argparse.ArgumentParser(prog="plainly open", description="Open a document beside this pane. The user's answers are pasted into this pane's prompt.")
    ap.add_argument("file")
    ap.add_argument("--focus", action="store_true", help="move the keyboard to it")
    a = ap.parse_args(argv)
    block = os.environ.get("REX_BLOCK")
    if not block:
        sys.exit("plainly open needs Rex. Elsewhere, ask the user to run: plainly FILE")
    read(a.file)                        # complain here, where the agent can see it
    r = rex("split", "-b", block, "--split=right", "--ratio=55", f"--focus={str(a.focus).lower()}", "--label=" + os.path.basename(a.file), "--shell=none", "--",
            sys.executable, "-m", "plainly", "--to", block, "--", os.path.abspath(a.file))
    if r.returncode:
        sys.exit("Couldn't open a pane: " + r.stderr.strip())
    print("Opened beside this pane. The user's answers will arrive in your prompt when they send them. Don't wait for them.")


def as_text(doc):
    got = brief.first(doc)
    out = [got["point"], "", got["what"]]
    if got["skimmed"]:
        out.append("It is too long to read whole, so this is from the start of each part.")
    for title, items in (("Needs you", [a["question"] + (f" ({' / '.join(a['options'])})" if a["options"] else "") + " " + a["why"] for a in got["needs_you"]]),
                         ("Where it stands", [f"{s['label']}: {dict(done='done', now='in progress', next='not yet')[s['state']]}" for s in got["steps"]]),
                         ("Worth knowing", [d["text"] for d in got["decided"]])):
        if items:
            out += ["", title + ":", *("- " + i for i in items)]
    return "\n".join(out)


def show(argv):
    ap = argparse.ArgumentParser(prog="plainly", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?")
    ap.add_argument("--text", action="store_true", help="print the first screen as text")
    ap.add_argument("--no-claude", action="store_true", help="send nothing to Claude")
    ap.add_argument("--model", default="sonnet", help="the Claude model that reads it (default: sonnet)")
    ap.add_argument("--to", metavar="BLOCK", help="paste your answers into this Rex pane instead of the clipboard")
    ap.add_argument("--demo", action="store_true", help="show an invented document")
    a = ap.parse_args(argv)
    from .screen import run
    if a.demo:
        from . import demo
        doc, seen = demo.document(), demo.seen()
        tell = lambda job, value: {"first": lambda: brief.check_first(doc, demo.FIRST), "sections": lambda: brief.check_sections(doc, demo.SECTIONS),
                                   "explain": lambda: demo.PLAIN}[job]()
    else:
        path = a.file or ask_which(a.to)
        doc, seen = read(path), history.load(path)
        if not doc.sections:
            sys.exit(f"{path} is empty")
        if a.text:
            print(as_text(doc))
            return
        tell = lambda job, value: brief.first(doc, a.model) if job == "first" else brief.sections(doc, a.model) if job == "sections" else brief.explain(doc.sections[value], a.model)
        if a.no_claude:
            def tell(job, value):
                raise brief.Failed("Claude is turned off")
    reader = Reader(doc, seen)
    end = run(reader, tell)
    if not a.demo:
        history.save(path, doc)
    if end == "sent":
        text = reader.message_for_agent()
        if a.to:
            paste(a.to, text)
        elif sys.platform == "darwin":
            subprocess.run(["pbcopy"], input=text.encode())
            print(text + "\nCopied. Paste it into your agent.")
        else:
            print(text)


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
