# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=11", "markdown-it-py>=4"]
# ///
"""Draw assets/demo.png from the invented document.  uv run tools/make_picture.py"""
import os, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
from plainly import brief, demo
from plainly.reader import Reader

doc = demo.document()
r = Reader(doc, demo.seen())
r.resize(1300, 1500, 1.5)
r.got("first", None, brief.check_first(doc, demo.FIRST))
r.got("sections", None, brief.check_sections(doc, demo.SECTIONS))
r.draw().save(os.path.join(ROOT, "assets", "demo.png"))
