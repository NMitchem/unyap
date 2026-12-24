"""Draws assets/demo.png from the invented document: uv run tools/make_picture.py"""
from shot import shot
from plainly import demo
from plainly.reader import Reader

doc, told = demo.document(), demo.answers()
r = Reader(doc, demo.seen())
r.resize(90, 60)
for job, value in (("first", None), ("ideas", None), ("sections", 0)):
    r.got(job, value, told(job, value))
shot(r, 90, 60).save("assets/demo.png", optimize=True)
