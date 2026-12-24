# /// script
# requires-python = ">=3.13"
# dependencies = ["pillow>=11"]
# ///
"""Records a tool as a short video for the README, with a mouse pointer. Only invented data can be in it: the tool runs with an
empty home folder and none of your environment, and every word it showed is written to words.txt in the temporary folder.

    uv run tools/record.py tools/demo.json assets/demo.gif      (the tool has to be installed)

SCRIPT.json: {"size": [cols, rows], "run": [command...], "steps": [...]}. The steps, all optional but in order:
["wait", seconds], ["move", col, row, seconds], ["click"], ["drag", col, row, seconds], ["key", "text"], ["type", "text"]
"""
import base64, fcntl, json, os, pty, re, select, shutil, struct, subprocess, sys, tempfile, termios, time, zlib
from multiprocessing import shared_memory
from PIL import Image, ImageDraw, ImageFont

plan, out = json.load(open(sys.argv[1])), os.path.abspath(sys.argv[2])
plan["run"][0] = shutil.which(plan["run"][0])
COLS, ROWS = plan["size"]
W, H, RATE, BACK = 14, 28, 15, (25, 25, 25)
SHRINK = plan.get("shrink", 0.6)
home = os.path.realpath(tempfile.mkdtemp())
for name in plan.get("files", []):
    shutil.copy(os.path.join(os.path.dirname(sys.argv[1]), name), home)
pid, fd = pty.fork()
if pid == 0:
    time.sleep(0.3)  # until the size below is set
    os.chdir(home)
    os.execve(plan["run"][0], plan["run"], {"HOME": home, "TMPDIR": home, "TERM": "xterm-kitty", "COLORTERM": "truecolor", "LANG": "en_US.UTF-8", "PATH": "/usr/bin:/bin"})
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, COLS * W, ROWS * H))

TOKEN = re.compile(rb"\x1b_G(.*?)\x1b\\|\x1b\[([?>=<]?)([\d;:]*)([ -/]*[@-~])|\x1b\].*?(?:\x07|\x1b\\)|\x1bP.*?\x1b\\|\x1b[ -/]*[0-OQ-Z\\^`-~]|([^\x1b]+)", re.S)
buf, body, head, images, cells = b"", b"", "", {}, {}
at, ink, paper, bold, fine = [1, 1], (238,) * 3, BACK, False, False
mouse, down, shots, words = [COLS * 0.93, ROWS * 0.9], False, [], set()


def show(head, body):
    d = dict(p.split("=", 1) for p in head.split(",") if "=" in p)
    w, h = int(d["s"]), int(d["v"])
    if d.get("t") == "s":
        m = shared_memory.SharedMemory(name=base64.b64decode(body).decode().lstrip("/"), track=False)
        data, mode = bytes(m.buf[:w * h * 4]), "RGBA"
        m.close(), m.unlink()
    else:
        data, mode = base64.b64decode(body), "RGBA" if d.get("f", "32") == "32" else "RGB"
        data = zlib.decompress(data) if d.get("o") == "z" else data
    if w * h > 100:
        size = (int(d["c"]) * W, int(d["r"]) * H) if "c" in d else (w, h)
        images[d.get("i")] = Image.frombytes(mode, (w, h), data).convert("RGB"), size, ((at[1] - 1) * W, (at[0] - 1) * H)


def take(data):
    global buf, body, head, ink, paper, bold, fine
    buf += data
    end = 0
    for m in TOKEN.finditer(buf):
        if m.start() != end or (m[5] and m.end() == len(buf) and buf[-1] >= 0x80):
            break
        end = m.end()
        if m[1] is not None:
            keys, _, part = m[1].partition(b";")
            keys = keys.decode()
            number = re.search(r"(?<![a-zA-Z])i=\d+", keys)
            if "a=q" in keys:
                os.write(fd, b"\x1b_G" + number[0].encode() + b";OK\x1b\\")
            elif "a=d" in keys:
                images.pop(number[0][2:], None) if number else images.clear()
            else:
                head, body = (keys, part) if "a=T" in keys else (head, body + part)
                if "m=1" not in keys:
                    show(head, body)
                    os.write(fd, b"\x1b_G" + re.search(r"(?<![a-zA-Z])i=\d+", head)[0].encode() + b";OK\x1b\\")
        elif m[4]:
            args, kind = m[3].decode(), m[4]
            if kind == b"c":
                os.write(fd, b"\x1b[?62;4c")
            elif kind == b"H":
                a = (args or "1;1").split(";")
                at[:] = int(a[0] or 1), int(a[1]) if len(a) > 1 and a[1] else 1
            elif kind == b"J":
                cells.clear()
            elif kind == b"K":
                for k in [k for k in cells if k[0] == at[0] and k[1] >= at[1]]:
                    del cells[k]
            elif kind == b"$p":
                os.write(fd, b"\x1b[?" + args.encode() + b";1$y")
            elif kind == b"h" and "1016" in args:
                fine = True
            elif kind == b"m" and not m[2]:
                a, i = [int(x or 0) for x in args.split(";")], 0
                while i < len(a):
                    if a[i] == 0: ink, paper, bold = (238,) * 3, BACK, False
                    elif a[i] in (1, 22): bold = a[i] == 1
                    elif a[i] == 39: ink = (238,) * 3
                    elif a[i] == 49: paper = BACK
                    elif a[i] in (38, 48):
                        if a[i] == 38: ink = tuple(a[i + 2:i + 5])
                        else: paper = tuple(a[i + 2:i + 5])
                        i += 4
                    i += 1
        elif m[5]:
            for c in m[5].decode("utf8", "replace"):
                if c == "\n": at[0] += 1
                elif c == "\r": at[1] = 1
                elif c >= " ":
                    cells[at[0], at[1]] = c, ink, paper, bold
                    at[1] += 1
    buf = buf[end:]


def tell(button, letter="M"):
    x, y = (int(mouse[0] * W), int(mouse[1] * H)) if fine else (int(mouse[0]) + 1, int(mouse[1]) + 1)
    os.write(fd, b"\x1b[<%d;%d;%d%s" % (button, x, y, letter.encode()))


def pump(seconds):
    """Read for a while, and keep what is on the screen at a steady rate. Drawing it comes later, so nothing is slowed down."""
    stop = time.time() + seconds
    while (left := stop - time.time()) > 0:
        if select.select([fd], [], [], min(left, 1 / RATE / 2))[0]:
            try:
                take(os.read(fd, 1 << 20))
            except OSError:
                return
        now = time.time()
        if not shots or now - shots[-1][0] >= 1 / RATE:
            shots.append((now, dict(cells), list(images.values()), tuple(mouse), down))
            rows = {}
            for (r, c), cell in cells.items():
                rows.setdefault(r, {})[c] = cell[0]
            words.update("".join(row.get(c, " ") for c in range(1, COLS + 1)).strip() for row in rows.values())


def go(col, row, seconds, button):
    a, n = tuple(mouse), max(1, round(seconds * 30))
    for i in range(1, n + 1):
        t = i / n
        t = t * t * (3 - 2 * t)
        mouse[:] = a[0] + (col - a[0]) * t, a[1] + (row - a[1]) * t
        tell(button)
        pump(seconds / n)


first = time.time()
while time.time() - first < 15 and not cells and not images:
    if select.select([fd], [], [], 0.05)[0]:
        take(os.read(fd, 1 << 20))
for step in plan["steps"]:
    kind, *a = step
    if kind == "wait": pump(a[0])
    elif kind == "move": go(a[0], a[1], a[2], 35)
    elif kind == "click":
        down = True
        tell(0), pump(0.12), tell(0, "m")
        down = False
        pump(0.05)
    elif kind == "drag":
        down = True
        tell(0), pump(0.1), go(a[0], a[1], a[2], 32), tell(0, "m")
        down = False
        pump(0.05)
    elif kind == "key": os.write(fd, a[0].encode()), pump(0.1)
    elif kind == "type":
        for c in a[0]:
            os.write(fd, c.encode()), pump(0.06)
os.write(fd, plan.get("quit", "q").encode())
ended = time.time()
while time.time() - ended < 3 and os.waitpid(pid, os.WNOHANG)[0] == 0:
    if select.select([fd], [], [], 0.05)[0]:
        try:
            os.read(fd, 1 << 20)
        except OSError:
            pass
else:
    if time.time() - ended >= 3:
        os.kill(pid, 15)
        print("it did not quit by itself")
shutil.rmtree(home)

face = {b: ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 23, index=int(b)) for b in (False, True)}


def draw(shot, pointer=True):
    _, cells, pictures, (x, y), down = shot
    im = Image.new("RGB", (COLS * W, ROWS * H), BACK)
    for one, size, spot in pictures:
        im.paste(one.resize(size, Image.LANCZOS) if one.size != size else one, spot)
    g = ImageDraw.Draw(im)
    for (r, c), (ch, ink, paper, bold) in cells.items():
        box = (c - 1) * W, (r - 1) * H, c * W - 1, r * H - 1
        if paper != BACK:
            g.rectangle(box, paper)
    for (r, c), (ch, ink, paper, bold) in cells.items():
        if ch == "█":
            g.rectangle(((c - 1) * W, (r - 1) * H, c * W - 1, r * H - 1), ink)
        elif ch.strip():
            g.text(((c - 1) * W, (r - 1 + 0.73) * H), ch, ink, face[bold], anchor="ls")
    if pointer:
        x, y, k = x * W, y * H, 1.9
        if down:
            g.ellipse((x - 26, y - 26, x + 26, y + 26), outline=(255, 255, 255), width=4)
        arrow = [(0, 0), (0, 17), (4, 13.2), (6.8, 19.6), (9.4, 18.5), (6.7, 12.2), (12, 12)]
        g.polygon([(x + a * k, y + b * k) for a, b in arrow], (0, 0, 0), (255, 255, 255), 3)
    return im


open(os.path.join(tempfile.gettempdir(), "words.txt"), "w").write("\n".join(sorted(words)))
small = round(COLS * W * SHRINK / 2) * 2, round(ROWS * H * SHRINK / 2) * 2
start = plan.get("from", 0)
kept = [s for s in shots if s[0] - shots[0][0] >= start]
with tempfile.TemporaryDirectory() as t:
    last, lines = None, []
    for i, s in enumerate(kept):
        gap = (kept[i + 1][0] if i + 1 < len(kept) else s[0] + plan.get("hold", 1.2)) - s[0]
        same = last is not None and s[1:] == last
        if same:
            lines[-1][1] += gap
            continue
        last = s[1:]
        draw(s).resize(small, Image.LANCZOS).save(f"{t}/{i:05}.png", compress_level=1)
        lines.append([f"{t}/{i:05}.png", gap])
    with open(f"{t}/list", "w") as f:
        f.write("".join(f"file '{n}'\nduration {d:.3f}\n" for n, d in lines) + f"file '{lines[-1][0]}'\n")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", f"{t}/list", "-vf", f"fps={RATE},split[a][b];[a]palettegen=max_colors={plan.get('colors', 160)}:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle", "-loop", "0", out], check=True)
print(f"{os.path.basename(out)}: {len(lines)} pictures, {kept[-1][0] - kept[0][0]:.1f} s, {small[0]}x{small[1]}, {os.path.getsize(out) // 1024} KB")
