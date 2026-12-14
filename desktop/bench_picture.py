#!/usr/bin/env python3
"""What one picture of a computer's shared screen costs each side, with
main.py's own classes:

  * the computer sharing it: its screen as grabbed (BGRA) made YUV, and
    coded by x264 at each preset the app may use, at the ceiling the app
    plans for that size: the time a picture, the bits, the largest picture;
  * the computer shown it, on a decoder's thread as a call's pictures are
    decoded (VideoReceiver, the newest kept): decoding, and what a tile is
    handed: RGB rows FFmpeg made at the tile's size, or (22.0) the
    decoder's own rows (I420), copied each of three ways;
  * the drawing, on the UI thread: a picture into its tile's texture, the
    copy to the graphics chip and the chip's work waited for (glFinish);
  * end to end: pictures sent 30 and 60 a second, put together, decoded
    and drawn by a call's own classes into a tile of the picture's size:
    how many a second are drawn, and the processor's time a picture,
    every thread's;
  * the same decoded picture drawn both ways into a tile (at its own size,
    and at three quarters of it) and read back: PSNR between the two.

    xvfb-run -a -s "-screen 0 3840x2160x24" python3 \\
        desktop/bench_picture.py main.py [WIDTH HEIGHT]

WIDTH HEIGHT: the screen's, 2560 1440 if not given. A main.py before 22.0
hands its tiles RGB only: the rows are then made here, as 22.0 makes them,
so that both ways can be measured with either. Under xvfb the graphics
chip is drawn in software (the first line names the chip): its work is
the processor's there, and a graphics card's on most computers, so the
drawing and end to end favour RGB there. 22.0 refuses rows on such a
chip (rows_refused, said on the second line); they are drawn here even
so (YuvPicture.usable set), to measure them. Each time is the middle of
three runs:
compare runs on the same quiet machine (`uptime`), as desktop/bench.py
says. Needs PyAV and numpy (desktop/requirements-exe.txt).
"""
import importlib.util
import logging
import math
import os
import random
import statistics
import sys
import tempfile
import threading
import time

os.environ.setdefault("KIVY_NO_ARGS", "1")
os.environ["KIVY_NO_CONSOLELOG"] = "1"
if sys.platform.startswith("linux"):     # xvfb-run's X display
    os.environ.setdefault("SDL_VIDEODRIVER", "x11")
os.environ["HOME"] = tempfile.mkdtemp(prefix="fext-bench-")
os.environ["USERPROFILE"] = os.environ["HOME"]
os.environ["FEXT_LANG"] = "en"

# Only the numbers: the app's log and Kivy's notes stay quiet.
logging.disable(logging.CRITICAL)
_spec = importlib.util.spec_from_file_location("fext_bench", sys.argv[1])
M = importlib.util.module_from_spec(_spec)
sys.modules["fext_bench"] = M
_spec.loader.exec_module(M)
importlib.import_module("kivy.core.window")       # the graphics chip, up
import av                                                   # noqa: E402
import numpy                                                # noqa: E402
from kivy.base import EventLoop                             # noqa: E402
from kivy.graphics import (ClearBuffers, ClearColor, Color,  # noqa: E402
                           Fbo, Rectangle)
from kivy.graphics.opengl import (GL_RENDERER, glFinish,    # noqa: E402
                                  glGetString)
from kivy.graphics.texture import Texture                   # noqa: E402
from PIL import Image, ImageDraw, ImageFilter               # noqa: E402

W, H = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 \
    else (2560, 1440)
N, RUNS, DRAWN = 40, 3, 6     # pictures coded; runs a time; pictures drawn

# ---- the screen: a desktop, a box moving on it, a page scrolling ----------
rnd = random.Random(7)
base = Image.effect_noise((W, H), 60).convert("RGB").filter(
    ImageFilter.GaussianBlur(2))
pen = ImageDraw.Draw(base)
for _ in range(400):
    x, y = rnd.randrange(0, W // 2), rnd.randrange(0, H)
    pen.ellipse((x, y, x + rnd.randrange(10, 120), y + rnd.randrange(10, 120)),
                fill=tuple(rnd.randrange(256) for _ in range(3)))
pen.rectangle((W // 2, 0, W, H), fill=(250, 250, 248))
words = "the quick brown fox jumps over a lazy dog while packets carry " \
        "screens".split()
for row in range(0, H, 14):
    pen.text((W // 2 + 10, row), " ".join(rnd.choice(words)
                                          for _ in range(W // 80)),
             fill=(20, 20, 20) if row % 42 else (190, 30, 30))
page = base.crop((W // 2, 0, W, H))


def screen(n: int):
    """The screen's n-th picture as FFmpeg grabs it (BGRA)."""
    img = base.copy()
    left = (n * 12) % (W // 2 - 160)
    ImageDraw.Draw(img).rectangle((left, 600, left + 160, 760),
                                  fill=(230, 80, 30))
    img.paste(page, (W // 2, -((n * 14) % 200)))
    return av.VideoFrame.from_image(img.convert("RGBA")).reformat(
        W, H, "bgra")


def middle(values) -> float:
    return statistics.median(list(values))


def line(what: str, ms: float, unit: str = "ms a picture") -> None:
    print(f"  {what:<62} {ms:7.1f} {unit}", flush=True)


load = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
CHIP = glGetString(GL_RENDERER).decode("utf-8", "replace")
print(f"{M.APP_VERSION}: a {W}x{H} screen, {N} pictures, "
      f"{os.cpu_count()} CPUs, load {load:.1f}; the graphics chip: {CHIP}")

# ---- the computer sharing it ------------------------------------------------
print("the computer sharing it:")
converting = []
for n in range(N):
    grabbed = screen(n)
    began = time.perf_counter()
    grabbed.reformat(W, H, "yuv420p")
    converting.append(time.perf_counter() - began)
line("BGRA as grabbed -> YUV 4:2:0 (in encode: reformat)",
     sum(converting) * 1000 / N)
KBPS = min(M.screen_steps(min(W, H), 30)[0],
           getattr(M, "SCREEN_MOST", 10 ** 6))     # its plan's ceiling
coded: dict = {}
for preset, name in enumerate(M.X264_PRESETS):
    coder = M.FfmpegEncoder("h264", W, H, 30, KBPS, screen=True,
                            preset=preset)
    spent, out = 0.0, []
    for n in range(N):
        grabbed = screen(n)
        began = time.perf_counter()
        out += coder.encode(grabbed, n == 0)
        spent += time.perf_counter() - began
    line(f"x264 {name} (with the conversion), {coder.ctx.thread_count} "
         f"threads", spent * 1000 / N)
    sizes = [len(data) for data, _key in out]
    print(f"      at {KBPS} kbit/s: key frame {sizes[0] // 1000} kB, the "
          f"largest {max(sizes) // 1000} kB, the rest "
          f"{sum(sizes[1:]) // max(1, len(sizes) - 1) // 1000} kB each "
          f"({sum(sizes) * 8 * 30 // len(sizes) // 1000} kbit/s at 30 a "
          f"second)", flush=True)
    coded[name] = out
    coder.close()
stream = coded[M.X264_PRESETS[0]]           # the preset the app codes at first
pictures = [data for data, _key in stream]


# ---- the computer shown it: the decoder's thread ----------------------------
def joined_slices(frame) -> bytes:
    """The rows as 22.0's i420_rows makes them: slices of the planes (no
    copy), joined (one)."""
    y, u, v = frame.planes
    w, h, half = frame.width, frame.height, frame.width // 2
    ys, us, vs = y.line_size, u.line_size, v.line_size
    ym, um, vm = memoryview(y), memoryview(u), memoryview(v)
    parts = [ym[:w * h]] if ys == w else \
        [ym[r * ys:r * ys + w] for r in range(h)]
    for r in range(h // 2):
        parts += (um[r * us:r * us + half], vm[r * vs:r * vs + half])
    return b"".join(parts)


def planes_cut(frame) -> bytes:
    """Each plane copied as bytes, then cut into rows and joined."""
    y, u, v = frame.planes
    w, h, half = frame.width, frame.height, frame.width // 2
    yb = bytes(y)
    if y.line_size != w:
        yb = b"".join(yb[r * y.line_size:r * y.line_size + w]
                      for r in range(h))
    ub, vb, step = bytes(u), bytes(v), u.line_size
    return yb + b"".join(ub[r * step:r * step + half] +
                         vb[r * step:r * step + half] for r in range(h // 2))


def array_filled(frame) -> bytes:
    """A bytearray of the rows' size, filled row by row from the planes."""
    y, u, v = frame.planes
    w, h, half = frame.width, frame.height, frame.width // 2
    out = bytearray(w * h * 3 // 2)
    ym, um, vm = memoryview(y), memoryview(u), memoryview(v)
    for r in range(h):
        out[r * w:r * w + w] = ym[r * y.line_size:r * y.line_size + w]
    at = w * h
    for r in range(h // 2):
        out[at:at + half] = um[r * u.line_size:r * u.line_size + half]
        out[at + half:at + w] = vm[r * v.line_size:r * v.line_size + half]
        at += w
    return bytes(out)


class Copying:
    """A decoder that hands on each picture's own rows made by `way`."""

    def __init__(self, way) -> None:
        self.ctx = av.CodecContext.create("h264", "r")
        self.ctx.thread_type = "SLICE"         # as FfmpegDecoder's
        self.codec, self.way = "h264", way

    def decode(self, data, box, _fill):
        frames = self.ctx.decode(av.Packet(data))
        if not frames or box is None:
            return None
        frame = frames[-1]
        return self.way(frame), frame.width, frame.height, "i420"


try:
    M.FfmpegDecoder("h264", rows=True)
    ROWS_HERE = True                      # 22.0: main.py's own rows
except TypeError:
    ROWS_HERE = False
# 22.0: a computer draws from rows once its chip has proved itself, and
# refuses one drawn in software (xvfb's is): here rows are drawn whatever
# the chip says, to measure them.
if hasattr(M, "rows_refused"):
    print(f"the chip's proof: {M.rows_refused(CHIP) or 'rows'}; rows are "
          f"drawn here whatever it says", flush=True)
M.YuvPicture.usable = True


def rgb_decoder(codec="h264"):
    return M.FfmpegDecoder(codec)


def rows_decoder(codec="h264"):
    return M.FfmpegDecoder(codec, rows=True) if ROWS_HERE else \
        Copying(joined_slices)


def on_thread(work):
    """work() on a thread of its own, as a call's pictures are decoded."""
    out = []
    thread = threading.Thread(target=lambda: out.append(work()))
    thread.start()
    thread.join()
    return out[0]


def decoding(decoder, box) -> tuple:
    """(ms a picture, the last handed on): the stream decoded by a
    decoder() and each picture handed on for a tile of `box`, the newest
    kept (as VideoReceiver keeps it), on a thread of its own."""
    def run():
        dec, newest = decoder(), None
        began = time.perf_counter()
        for data in pictures:
            newest = dec.decode(data, box, False) or newest
        return (time.perf_counter() - began) * 1000 / len(pictures), newest
    runs = [on_thread(run) for _ in range(RUNS)]
    return middle(ms for ms, _last in runs), runs[-1][1]


print("the computer shown it, on the decoder's thread:")
line("decoding alone (not drawn)", decoding(rgb_decoder, None)[0])
OWN, THREE = (W, H), (W * 3 / 4, H * 3 / 4)
rgb_ms, rgb_last = decoding(rgb_decoder, OWN)
line(f"decoding, and RGB for a tile of its own size ({W}x{H})", rgb_ms)
line("decoding, and RGB for a tile of 3/4 of it (FFmpeg scaling)",
     decoding(rgb_decoder, THREE)[0])
for lines in (1080, 720, 360):
    if lines < H:
        box = (W * lines / H, lines)
        line(f"decoding, and RGB for a tile of {lines} lines",
             decoding(rgb_decoder, box)[0])
rows_ms, rows_last = decoding(rows_decoder, OWN)
line("decoding, and its own rows for a tile of its own size"
     + (" (main.py's)" if ROWS_HERE else " (made here)"), rows_ms)
if ROWS_HERE:
    line("...for a tile of 3/4 of it (main.py's: rows from 3/4 on)",
         decoding(rows_decoder, THREE)[0])
for name, way in (("slices of the planes joined (22.0's)", joined_slices),
                  ("each plane as bytes, cut and joined", planes_cut),
                  ("a bytearray filled row by row", array_filled)):
    line(f"...the rows copied as {name}",
         decoding(lambda way=way: Copying(way), OWN)[0])
print(f"      a picture handed on: {len(rows_last[0]) // 1000} kB of rows "
      f"({rows_last[3]}), against {len(rgb_last[0]) // 1000} kB of RGB; "
      f"rows take {100 * (1 - rows_ms / rgb_ms):.0f} % less of the "
      f"decoder's thread", flush=True)


# ---- the drawing: the UI thread ---------------------------------------------
def drawing(draw, handed) -> float:
    """ms a picture: each drawn into its tile's texture by draw(data), the
    chip's work waited for."""
    runs = []
    for _ in range(RUNS):
        glFinish()
        began = time.perf_counter()
        for picture in handed:
            draw(picture)
            glFinish()
        runs.append((time.perf_counter() - began) * 1000 / len(handed))
    return middle(runs)


def handed_on(decoder, box) -> list:
    """The stream's last DRAWN pictures as a decoder() hands them on."""
    dec, out = decoder(), []
    for data in pictures:
        got = dec.decode(data, box, False)
        if got is not None:
            out = (out + [got])[-DRAWN:]
    return out


print("the drawing, on the UI thread (the chip's work waited for):")
rgb_handed, rows_handed = handed_on(rgb_decoder, OWN), \
    handed_on(rows_decoder, OWN)
texture = Texture.create(size=OWN, colorfmt="rgb")      # as CallVideo's
texture.flip_vertical()
line(f"RGB rows copied to the chip (CallVideo._tick, {W}x{H})", drawing(
    lambda got: texture.blit_buffer(got[0], colorfmt="rgb",
                                    bufferfmt="ubyte"), rgb_handed))
yuv = M.YuvPicture(W, H)
line("its own rows, copied and coloured (YuvPicture.draw)",
     drawing(lambda got: yuv.draw(got[0]), rows_handed))
line("...of which the copy to the chip", drawing(
    lambda got: yuv._rows.blit_buffer(got[0], colorfmt="luminance",
                                      bufferfmt="ubyte"), rows_handed))


# ---- end to end -------------------------------------------------------------
class Replay:
    """The stream again and again, `rate` pictures a second: what
    VideoSender asks of a coder."""

    def __init__(self, rate: int) -> None:
        self.plan = [(0, min(W, H), rate, 10 ** 7)]    # never held back
        self.rate, self.n, self.due = rate, 0, time.monotonic()

    def poll(self, timeout: float) -> list:
        wait = self.due - time.monotonic()
        if wait > timeout:
            time.sleep(timeout)
            return []
        time.sleep(max(0.0, wait))
        self.due += 1 / self.rate
        data, key = stream[self.n % len(stream)]
        self.n += 1
        return [(0, "h264", key, data)]

    def ask_key(self, layer=None) -> None:
        pass


class Tile:
    """A call's tile as CallVideo draws into it: its size, and the
    pictures drawn (refresh, canvas.ask_update)."""

    def __init__(self, size) -> None:
        self.size, self.drawn, self.canvas = size, 0, self

    def refresh(self) -> None:
        self.drawn += 1

    ask_update = refresh


def end_to_end(decoder, rate: int, seconds: float = 5.0) -> tuple:
    """(pictures drawn a second, the processor's ms a picture drawn): the
    stream sent `rate` a second (VideoSender), put together and decoded
    (VideoReceiver, decoder), and drawn by a call's tick (CallVideo) into a
    tile of the picture's size, for `seconds` after one to settle."""
    layer = M.CallVideo("me", {}, on_key=lambda *a: None,
                        on_failed=lambda *a: None)
    layer.receiver.stop()
    layer.receiver = M.VideoReceiver(on_key=lambda *a: None,
                                     decoder=decoder,
                                     on_picture=layer._soon)
    layer.receiver.start()
    tile = Tile(OWN)
    layer.set_view({("them", "s"): tile})
    sender = M.VideoSender("s", Replay(rate), lambda _layer, _flags, piece:
                           layer.receiver.put("them", "s", piece))
    sender.start()
    settled = time.monotonic() + 1.0
    while time.monotonic() < settled:
        EventLoop.idle()
    drawn, cpu, began = tile.drawn, time.process_time(), time.monotonic()
    while time.monotonic() - began < seconds:
        EventLoop.idle()
    took = time.monotonic() - began
    drawn, cpu = tile.drawn - drawn, time.process_time() - cpu
    sender.stop()
    layer.close()
    return drawn / took, cpu * 1000 / max(1, drawn)


print("end to end: sent, received, decoded, drawn (a tile of its own size; "
      "30 a second a screen's own rate, 60 Smoother screen's):")
for rate in (30, 60):
    for name, decoder in (("RGB", rgb_decoder), ("its own rows",
                                                  rows_decoder)):
        runs = [end_to_end(decoder, rate=rate) for _ in range(RUNS)]
        line(f"{rate} a second sent, {name}: drawn", middle(
            r[0] for r in runs), "a second")
        line("...the processor's time a picture drawn (every thread)",
             middle(r[1] for r in runs))


# ---- the same picture drawn both ways ---------------------------------------
def tile_drawn(tex, w: int, h: int):
    """`tex` drawn into a w × h tile as a call's tile draws it (a
    Rectangle), read back: R, G and B, h × w × 3."""
    fbo = Fbo(size=(w, h))
    with fbo:
        ClearColor(0, 0, 0, 1)
        ClearBuffers()
        Color(1, 1, 1, 1)
        Rectangle(texture=tex, size=(w, h))
    fbo.draw()
    return numpy.frombuffer(fbo.pixels, numpy.uint8).reshape(
        h, w, 4)[:, :, :3].astype(numpy.int32)


def rgb_texture(got):
    """RGB rows into a texture as CallVideo._tick makes one."""
    tex = Texture.create(size=got[1:3], colorfmt="rgb")
    tex.flip_vertical()
    tex.blit_buffer(got[0], colorfmt="rgb", bufferfmt="ubyte")
    return tex


def psnr(a, b) -> tuple:
    """(PSNR in dB between two drawings, the largest difference)."""
    d = (a - b).astype(numpy.float64)
    mse = float((d * d).mean())
    return (10 * math.log10(255 ** 2 / mse) if mse else math.inf,
            int(numpy.abs(d).max()))


print("the same decoded picture drawn both ways, read back from its tile "
      "(PSNR over R, G, B):")
yuv.draw(rows_handed[-1][0])                  # the stream's last picture
for share, box in (("its own size", OWN), ("3/4 of it", THREE)):
    rgb = rgb_handed[-1] if box == OWN else \
        handed_on(rgb_decoder, box)[-1]       # FFmpeg scaled it
    w, h = rgb[1], rgb[2]
    db, most = psnr(tile_drawn(rgb_texture(rgb), w, h),
                    tile_drawn(yuv.texture, w, h))
    print(f"  at {share} ({w}x{h}): {db:.1f} dB, the largest difference "
          f"{most} of 255", flush=True)
