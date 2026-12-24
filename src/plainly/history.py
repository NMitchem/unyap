"""What the person has read before, so a second look starts with what is new."""
import json, os, tempfile, time

from .doc import digest


class Seen:
    def __init__(self, saved, now=None):
        from .reader import ago
        self.saved, self.when = saved, ago((now or time.time()) - saved["time"])
        self.bodies = {s["mark"] for s in saved["sections"]}
        self.titles = {(s["title"], s["part"]): s for s in saved["sections"]}

    def state(self, s):
        if s.mark in self.bodies or not s.blocks:
            return None
        return "changed" if (s.title, s.part) in self.titles else "new"

    def blocks(self, s):
        return set(self.titles[s.title, s.part]["blocks"])

    def gone(self, doc):
        titles, bodies = {(s.title, s.part) for s in doc.sections}, {s.mark for s in doc.sections}
        return sum(1 for k, s in self.titles.items() if k not in titles and s["mark"] not in bodies)


def file(path):
    base = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "plainly")
    return os.path.join(base, digest(os.path.realpath(path)) + ".json")


def load(path):
    try:
        with open(file(path)) as f:
            return Seen(json.load(f))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def snapshot(doc):
    """Fingerprints of what was read and the section titles, not the text."""
    return dict(time=time.time(), sections=[dict(title=s.title, part=s.part, mark=s.mark, blocks=[b.mark for b in s.blocks]) for s in doc.sections])


def save(path, doc):
    to = file(path)
    os.makedirs(os.path.dirname(to), mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=os.path.dirname(to), delete=False) as f:
        json.dump(snapshot(doc), f)
    os.replace(f.name, to)
