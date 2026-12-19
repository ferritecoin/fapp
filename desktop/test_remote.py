#!/usr/bin/env python3
"""Remote control (19.0, REMOTE): a shared screen controlled in a call,
and remote sessions a computer answers by itself for the people on its
access list (.private/PLAN_REMOTE.md).

    xvfb-run -a python3 desktop/test_remote.py main.py

The wire first (input packets, their numbers, what is held), then where a
finger lands on a letterboxed picture, the access list and the start-up
entry, two call engines with one controlling the other, and two real apps
through stand-ins for the relay: a remote session answered by itself, its
input done, control released and asked again, Stop, a session that drops
and is placed again, someone not listed set aside, and control asked in an
ordinary call, allowed, and ended by the screen no longer shared. Last,
the computer's real injector: on X11 (Xvfb) it moves the pointer, holds a
button and a key and types into a window; on Windows (the Devices
workflow) it moves the cursor and reads it back. And (21.2) a controller's
own keyboard over their picture: real keys on X11, and on Windows typing
as Windows gives it to a window (WM_CHAR). And (22.0, CURTAIN31) the
curtain over a computer used from afar: against a stand-in Windows (its
window, its hooks' rule, the desktop it watches, every way it goes down),
in the two apps (up and down with control, the side controlling told, the
lock as a session ends), and on Windows for real (gdigrab reads the screen
beneath it; the session's pointer and click go through; it goes with its
process). And (22.0, O) what a session says of itself: its account's lines
with its numbers driven by hand (once each, the ceiling's and the way's
ten seconds apart, no picture yet, its end), and in the two apps each
side's log, the line kept with the session, Keys › Connection said again
each second, and Copy details without a name, address or key. And (22.1,
BW35) the way's limit holding a session's picture back: one line a
session for each way, Keys › Connection while it holds, Copy details; a
22.0 computer's word without it, and any other word for it dropped.
"""
import ctypes
import ctypes.util
import importlib.util
import json
import os
import queue
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("KIVY_NO_ARGS", "1")
os.environ["KIVY_NO_CONSOLELOG"] = "1"
if sys.platform.startswith("linux"):     # xvfb-run's X display
    os.environ.setdefault("SDL_VIDEODRIVER", "x11")
os.environ["HOME"] = tempfile.mkdtemp(prefix="fext-remote-")
os.environ["USERPROFILE"] = os.environ["HOME"]   # Path.home() on Windows
os.environ["XDG_CONFIG_HOME"] = os.path.join(os.environ["HOME"], ".config")
os.environ["FEXT_LANG"] = "en"          # the English the checks read
os.environ["FEXT_SERVER_HOST"] = "127.0.0.1:1"
os.environ["FEXT_CALL_LOOPBACK"] = "1"         # this machine is "the LAN"

_spec = importlib.util.spec_from_file_location(
    "fext_remote", sys.argv[1] if len(sys.argv) > 1 else "main.py")
M = importlib.util.module_from_spec(_spec)
sys.modules["fext_remote"] = M
_spec.loader.exec_module(M)

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("  [PASS] " if cond else "  [FAIL] ") + name
          + (f" — {detail}" if detail and not cond else ""), flush=True)


def wait_until(cond, timeout=5.0, tick=None):
    end = time.time() + timeout
    while time.time() < end:
        if tick is not None:
            tick()
        if cond():
            return True
        time.sleep(0.02)
    return cond()


MOVE, BUTTON, WHEEL, KEY, TEXT = (M.INPUT_MOVE, M.INPUT_BUTTON,
                                  M.INPUT_WHEEL, M.INPUT_KEY, M.INPUT_TEXT)


def key(name):
    return M.REMOTE_KEYS.index(name)


# ---- the wire ------------------------------------------------------------------
print("\nInput packets: each kind both ways, and nothing malformed taken")
events = [(1, MOVE, (0, 65535)), (2, BUTTON, (1, 1, 100, 200)),
          (3, WHEEL, (-120, 240)), (4, KEY, (key("ctrl"), 1)),
          (5, TEXT, ("héllo 中",))]
packet = M.pack_input(events, 1, 2)
check("every kind of event, the buttons and keys held: read back as sent",
      M.unpack_input(packet) == (events, 1, 2), M.unpack_input(packet))
good = M.pack_input([(9, MOVE, (5, 6))], 0, 0)
bad = {
    "empty": b"",
    "another version": bytes([2]) + good[1:],
    "more events than a packet holds": bytes([1, M.REMOTE_KEEP + 2, 0, 0])
    + good[4:],
    "a kind unknown": M._INPUT_HEAD.pack(1, 1, 0, 0) +
    M._INPUT_EVENT.pack(1, 9) + b"\0\0\0\0",
    "a key beyond the list": M.pack_input([(1, KEY, (len(M.REMOTE_KEYS),
                                                     1))], 0, 0),
    "a fourth button": M._INPUT_HEAD.pack(1, 1, 0, 0) +
    M._INPUT_EVENT.pack(1, BUTTON) + struct.pack("!BBHH", 4, 1, 0, 0),
    "text longer than allowed": M._INPUT_HEAD.pack(1, 1, 0, 0) +
    M._INPUT_EVENT.pack(1, TEXT) + bytes([60]) + b"a" * 60,
    "a byte left over": good + b"\0",
    "cut short": good[:-1],
}
refused = [name for name, raw in bad.items() if M.unpack_input(raw) is None]
check("every malformed packet is refused whole", len(refused) == len(bad),
      set(bad) - set(refused))
check("typed text is cut to 48 bytes between characters, never inside one",
      M.remote_text("中" * 20) == "中" * 16 and
      M.remote_text("a" * 60) == "a" * 48)

print("\nNumbers and repeats: a lost packet made good, nothing done twice")
out, done = M.InputOut(), M.RemoteInjector()
into = M.InputIn(done)
for n in range(3):
    out.add(MOVE, (n, n), 0.0)
check("only the newest pointer move is carried",
      [e for e in M.unpack_input(out.packet())[0] if e[1] == MOVE] ==
      [(3, MOVE, (2, 2))])
first = out.packet()
out.add(BUTTON, (1, 1, 10, 20), 0.0)
out.add(BUTTON, (1, 0, 10, 20), 0.0)
out.add(TEXT, ("ok",), 0.0)
second = out.packet()
check("the second packet alone (the first lost) does everything, in order",
      into.take(second) == 4 and done.done == [
          ("move", 2, 2), ("button", 1, True, 10, 20),
          ("button", 1, False, 10, 20), ("text", "ok")], done.done)
check("the same packet again, or an older one late, does nothing",
      into.take(second) == 0 and into.take(first) == 0 and
      len(done.done) == 4)
for n in range(20):
    out.add(KEY, (key("a"), n % 2), 0.0)
check("a packet keeps the last twelve events and the newest move",
      len(M.unpack_input(out.packet())[0]) == M.REMOTE_KEEP + 1)

print("\nWhat is held: a stuck button or key let go")
done, out = M.RemoteInjector(), M.InputOut()
into = M.InputIn(done)
out.add(BUTTON, (1, 1, 50, 60), 0.0)
out.add(KEY, (key("ctrl"), 1), 0.0)
into.take(out.packet())
check("held down there as here", into.held == 1 and into.mods == 2,
      (into.held, into.mods))
late = M.pack_input([(out.number + 1, MOVE, (70, 80))], 0, 0)
into.take(late)      # their letting go was lost; this packet holds nothing
check("a newer packet that holds nothing lets both go there",
      ("button", 1, False, 70, 80) in done.done and
      ("key", "ctrl", False) in done.done and into.held == into.mods == 0,
      done.done[-3:])
out = M.InputOut()
out.add(BUTTON, (2, 1, 1, 1), 0.0)
out.add(KEY, (key("shift"), 1), 0.0)
out.let_go(0.0)
check("the side that controls, letting go, says every button and key up",
      out.held == out.mods == 0 and (3, BUTTON, (2, 0, 0, 0)) in
      out.recent and (4, KEY, (key("shift"), 0)) in out.recent, out.recent)
done = M.RemoteInjector()
into = M.InputIn(done)
into.take(M.pack_input([(1, BUTTON, (3, 1, 9, 9)), (2, KEY, (key("alt"),
                                                            1))], 4, 4))
into.let_go()
check("control ended: the computer lets go of all it was told to hold",
      ("button", 3, False, 9, 9) in done.done and
      ("key", "alt", False) in done.done)

# ---- where a finger lands --------------------------------------------------------
print("\nWhere on their screen: a letterboxed picture")
tex = M.Texture.create(size=(1920, 1080))     # a shared 1080p screen
picture = M.CallPicture(lambda _u, _t: tex, "x", size_hint=(None, None),
                        size=(1000, 800), pos=(0, 0))
picture.track = "s"
sent = []
surface = M.RemoteSurface(picture, lambda kind, fields: sent.append(
    (kind, tuple(fields))))
top = 400 + 1000 * 1080 / 1920 / 2
check("the picture's middle is the middle of their screen",
      surface.where(500, 400) == (32768, 32768), surface.where(500, 400))
check("its top left corner is theirs; the bands around it are nowhere",
      surface.where(0, top) == (0, 0) and surface.where(500, 100) is None
      and surface.where(500, top + 5) is None)


class Finger:
    """A touch as Kivy hands it to the widget that took it."""

    def __init__(self, x, y, uid=1):
        self.uid, self.ud, self.grab_current = uid, {}, None
        self.device, self.button = "touch", ""
        self.to(x, y)

    def to(self, x, y):
        self.x, self.y, self.pos = x, y, (x, y)

    def grab(self, widget, exclusive=False):
        self.grab_current = widget

    def ungrab(self, widget):
        self.grab_current = None


surface.active = True               # as start() leaves it, on a phone
tap = Finger(500, 400)
surface.on_touch_down(tap)
surface.on_touch_up(tap)
check("a tap: the pointer there, then a click",
      sent == [(MOVE, (32768, 32768)), (BUTTON, (1, 1, 32768, 32768)),
               (BUTTON, (1, 0, 32768, 32768))], sent)
sent.clear()
drag = Finger(400, 400)
surface.on_touch_down(drag)
drag.to(600, 400)
surface.on_touch_move(drag)
surface.on_touch_up(drag)
check("a finger drawn: the left button down, moved, up where it ends",
      [k for k, _f in sent] == [MOVE, BUTTON, MOVE, BUTTON] and
      sent[1][1][:2] == (1, 1) and sent[3][1][:2] == (1, 0) and
      sent[3][1][2] > sent[1][1][2], sent)
sent.clear()
one, two = Finger(450, 400, 1), Finger(550, 400, 2)
surface.on_touch_down(one)
surface.on_touch_down(two)
two.to(550, 400 + 2 * surface.STEP + 1)
surface.on_touch_move(two)
surface.on_touch_up(two)
surface.on_touch_up(one)
check("two fingers drawn up scroll: two notches, the page moving with them",
      sent == [(WHEEL, (0, -120)), (WHEEL, (0, -120))], sent)
sent.clear()
for x in (100, 200, 300):              # a mouse's places within one frame
    surface._move((x, 500))
waiting = list(sent)
M.Clock.tick_draw()                    # the frame's end, before it is drawn
check("21.0: the pointer's moves in one frame go as one, its newest, at "
      "the frame's end (each went as a packet of its own)",
      waiting == [] and sent == [(MOVE, (300, 500))], (waiting, sent))
sent.clear()
surface._move((400, 500))
surface.send(BUTTON, (1, 1, 400, 500))
M.Clock.tick_draw()
check("...any other event goes at once, after the move waiting, which is "
      "not sent again",
      sent == [(MOVE, (400, 500)), (BUTTON, (1, 1, 400, 500))], sent)
surface.active = False

print("\n21.1: a phone's trackpad, its zoom, and the pointer drawn here")
surface.size = (1000, 800)                 # the call's screen: a pad
surface.mode, surface.active, surface.at = "trackpad", True, (0.5, 0.5)
sent.clear()
slide = Finger(100, 100)                   # off their picture: a pad anywhere
surface.on_touch_down(slide)
for x in (100 + surface.SLOP + 1, 100 + surface.SLOP + 41):
    slide.to(x, 100)
    surface.on_touch_move(slide)
surface.on_touch_up(slide)
M.Clock.tick_draw()
moves = [f for k, f in sent if k == MOVE]
check("trackpad: a finger slid moves the pointer on from where it was, "
      "further when quick, and clicks nothing",
      moves and moves[-1][0] > 40000 and moves[-1][1] == 32768 and
      BUTTON not in [k for k, _f in sent], sent)
at = surface._shares()
sent.clear()
tap = Finger(900, 700)                     # far from the pointer
surface.on_touch_down(tap)
surface.on_touch_up(tap)
check("trackpad: a tap clicks where the pointer is, not under the finger",
      sent == [(BUTTON, (1, 1) + at), (BUTTON, (1, 0) + at)], sent)
sent.clear()
hold = Finger(300, 300)
surface.on_touch_down(hold)
surface._cancel_hold()
surface._held()                            # held still for HOLD
surface.on_touch_up(hold)
check("trackpad: held still and let go, a right click there",
      sent == [(BUTTON, (2, 1) + at), (BUTTON, (2, 0) + at)], sent)
sent.clear()
drag = Finger(300, 300)
surface.on_touch_down(drag)
surface._cancel_hold()
surface._held()
drag.to(300 + surface.SLOP + 21, 300)
surface.on_touch_move(drag)
surface.on_touch_up(drag)
check("trackpad: held, then moved: a drag, the left button held as the "
      "pointer moves",
      [k for k, _f in sent] == [BUTTON, MOVE, BUTTON] and
      sent[0][1][:2] == (1, 1) and sent[2][1][:2] == (1, 0) and
      sent[2][1][2] > sent[0][1][2], sent)
at = surface._shares()
sent.clear()
a, b = Finger(400, 400, 1), Finger(500, 400, 2)
for finger in (a, b):
    surface.on_touch_down(finger)
for finger in (b, a):
    surface.on_touch_up(finger)
check("two fingers tapped together: a right click",
      sent == [(BUTTON, (2, 1) + at), (BUTTON, (2, 0) + at)], sent)
sent.clear()
a, b = Finger(400, 400, 1), Finger(500, 400, 2)
for finger in (a, b):
    surface.on_touch_down(finger)
surface.on_touch_up(b)                     # one finger up first
tapped = list(sent)                        # (two fingers tapped)
a.to(460, 400)
surface.on_touch_move(a)                   # the other still moving
surface.on_touch_up(a)
check("...one of two fingers up first, the other moved on: nothing "
      "breaks (it unpacked one finger as two) and nothing more is sent",
      sent == tapped and surface._two is None and not surface._fingers,
      (tapped, sent))
sent.clear()
a, b = Finger(400, 400, 1), Finger(600, 400, 2)
for finger in (a, b):
    surface.on_touch_down(finger)
b.to(800, 400)                             # twice as far apart
surface.on_touch_move(b)
for finger in (b, a):
    surface.on_touch_up(finger)
left, bottom, w, h = picture.rect()
check("a pinch zooms their picture in, never past its own edges, and "
      "sends nothing",
      picture.zoom == 2.0 and abs(w - 2000) < 1e-6 and left <= 0 and
      left + w >= 1000 and not sent, (picture.zoom, picture.rect(), sent))
check("…zoomed, a place on the picture is the same place on their screen",
      surface.where(left + w / 4, bottom + h * 3 / 4) == (16384, 16384),
      surface.where(left + w / 4, bottom + h * 3 / 4))
zoom = picture.zoom
picture.zoom_at(10, 500, 400)
check("…four times at the most", picture.zoom == M.CallPicture.ZOOM_MOST,
      picture.zoom)
surface.pointer_said("ibeam", (65535, 0), False)
check("their computer's pointer: its shape, and where something there "
      "moved it (the trackpad's pointer goes there)",
      surface.shape == "ibeam" and surface.at == (1.0, 0.0) and
      not surface.drawn_there)
surface.pointer_said("<script>")
check("…a shape not known is an arrow", surface.shape == "arrow")
M.IS_MOBILE = True
surface._draw_pointer()
drawn = len(surface.canvas.after.children)
surface.mode = "touch"
surface.pointer_said("arrow", None, True)  # their picture has it in it
undrawn = len(surface.canvas.after.children)
M.IS_MOBILE = False
check("a phone draws the pointer over their picture at once: the "
      "trackpad's always, a touch's only where their picture has none",
      drawn > 0 and undrawn == 0, (drawn, undrawn))
shapes = []
real_cursor = M.Window.set_system_cursor
M.Window.set_system_cursor = lambda name: shapes.append(name) or True
surface._over = True
surface.pointer_said("hand", None, False)
surface.pointer_said("hand", None, True)
M.Window.set_system_cursor = real_cursor
check("a computer's own pointer over their picture takes their pointer's "
      "shape; an arrow where their picture has it in it",
      shapes == ["hand", "arrow"], shapes)
surface.stop()
check("control over: the picture whole again", picture.zoom == 1.0 and
      picture.focus == (0.5, 0.5))
surface._over = False

print("\n20.0: a computer's keyboard: signs in shortcuts, AltGr, old computers")
codes = M.kivy_remote_keys()
by_name = {}
for code, name in codes.items():
    by_name.setdefault(name, code)
surface._codes, surface.active, surface._over = codes, True, True
KEY, TEXT = M.INPUT_KEY, M.INPUT_TEXT


def press(name, text=None):
    """A key down, what it types (if anything), and up."""
    surface._key_down(None, by_name[name])
    if text is not None:
        surface._typed(None, text)
    surface._key_up(None, by_name[name])


del sent[:]
press("slash", "/")
press("a", "a")
check("a sign or a letter typed alone goes as text only",
      sent == [(TEXT, ("/",)), (TEXT, ("a",))], sent)
del sent[:]
surface._key_down(None, by_name["ctrl"])
press("slash")
press("grave")
press("minus")
surface._key_up(None, by_name["ctrl"])
check("Ctrl+/, Ctrl+` and Ctrl+- go as those keys, Ctrl held about them",
      sent == [(KEY, (key("ctrl"), 1)),
               (KEY, (key("slash"), 1)), (KEY, (key("slash"), 0)),
               (KEY, (key("grave"), 1)), (KEY, (key("grave"), 0)),
               (KEY, (key("minus"), 1)), (KEY, (key("minus"), 0)),
               (KEY, (key("ctrl"), 0))], sent)
check("the new keys are at the table's end: 19.0's numbers are as they "
      "were", M.REMOTE_KEYS.index("9") == M.REMOTE_KEYS_19 - 1 and
      M.REMOTE_KEYS.index("minus") == M.REMOTE_KEYS_19 and
      all(name in M.WindowsInjector._VK and name in M.X11Injector._SYMS
          for name in M.REMOTE_KEYS[M.REMOTE_KEYS_19:]))
del sent[:]
surface._key_down(None, by_name["altgr"])          # X11: AltGr alone
press("q", "@")
surface._key_up(None, by_name["altgr"])
check("AltGr types (@ on a German keyboard): its character goes as text, "
      "and no Alt", sent == [(TEXT, ("@",))], sent)
del sent[:]
surface._key_down(None, by_name["ctrl"])           # Windows: Ctrl, then it
surface._key_down(None, by_name["altgr"])
press("7", "{")
surface._key_up(None, by_name["altgr"])
surface._key_up(None, by_name["ctrl"])
check("...and as Windows gives it, after a Ctrl of its own: that Ctrl is "
      "let go there before the character",
      sent == [(KEY, (key("ctrl"), 1)), (KEY, (key("ctrl"), 0)),
               (TEXT, ("{",))], sent)
del sent[:]
surface._key_down(None, by_name["ctrl"])
surface._ctrl_at -= 1.0                            # Ctrl held a while
surface._key_down(None, by_name["altgr"])
surface._key_up(None, by_name["altgr"])
surface._key_up(None, by_name["ctrl"])
check("a Ctrl held before AltGr was pressed is the person's own: kept",
      sent == [(KEY, (key("ctrl"), 1)), (KEY, (key("ctrl"), 0))], sent)
surface.active = surface._over = False

print("\n21.2: a phone's typing (Keys › Type on their computer)")
typed = []
pad = M.RemoteTypeSheet(lambda kind, fields: typed.append((kind,
                                                          tuple(fields))))


def keys_typed():
    return [M.REMOTE_KEYS[f[0]] for kind, f in typed if kind == KEY and f[1]]


def text_typed():
    return "".join(f[0] for kind, f in typed if kind == TEXT)


for text in ("Hel", "Hello", "Help"):       # the keyboard's word replaced
    pad.field.text = text
check("what a phone's keyboard writes goes as typed; a word it corrects "
      "goes back as many keys and is typed again",
      text_typed() == "Hellop" and keys_typed() == ["backspace"] * 2,
      (text_typed(), keys_typed()))
del typed[:]
pad.field.dispatch("on_text_validate")
check("its Enter is Enter there, and the field starts again",
      keys_typed() == ["enter"] and pad.field.text == "" and
      not text_typed(), typed)
del typed[:]
pad.field.text = "你好, x" * 20
check("a long paste goes whole, in pieces a packet holds, letters no "
      "keyboard there has too", text_typed() == "你好, x" * 20 and all(
          len(f[0].encode()) <= M.REMOTE_TEXT_MAX for kind, f in typed
          if kind == TEXT), [len(f[0].encode()) for _k, f in typed])
pad.dismiss()

# ---- the access list ---------------------------------------------------------------
print("\nThe access list: who, until when, per identity")
me, other = "Fme" + "1" * 30, "Fother" + "2" * 28
A1, A2 = "Fpeer" + "3" * 29, "Fpeer" + "4" * 29
now = time.time()
M.remote_access_grant(me, A1, 1)
M.remote_access_grant(me, A2, 0)
listed = M.remote_access_list(me)
check("listed newest first, a day's grant ending in a day, the other never",
      [e["a"] for e in listed] == [A2, A1] and listed[0]["until"] == 0 and
      abs(listed[1]["until"] - (now + 86400)) < 5, listed)
check("one identity's list is not another's",
      M.remote_access_list(other) == [] and
      not M.remote_access_allows(other, A1))
M.remote_access_grant(me, A1, 1, now=now - 2 * 86400)
check("a grant whose end has passed lets no one in",
      not M.remote_access_allows(me, A1) and M.remote_access_allows(me, A2))
check("Settings' line counts them",
      "One person" in M.remote_access_summary(me) and
      "No one" in M.remote_access_summary(other))
check("keep awake: wanted while someone is listed, unless turned off",
      M.keep_awake_wanted(me) and not M.keep_awake_wanted(other))
M.save_pref("remote_awake", False)
check("… and not once Keep this computer awake is off",
      not M.keep_awake_wanted(me))
M.save_pref("remote_awake", True)
M.remote_access_revoke(me, A2)
check("removed: let in no more", not M.remote_access_allows(me, A2))
for n in range(M.REMOTE_SESSIONS_KEPT + 3):
    M.remote_session_kept(A1, "away", n, n + 60)
check("the sessions kept: the newest twenty",
      len(M.remote_sessions()) == M.REMOTE_SESSIONS_KEPT and
      M.remote_sessions()[0]["start"] == M.REMOTE_SESSIONS_KEPT + 2)
M.save_pref("remote_sessions", [])

if sys.platform.startswith("linux"):
    print("\nLinux: started when its person signs in")
    check("an autostart entry made, naming this Ferritext minimised",
          M.set_start_with_session(True) and M.start_with_session() and
          M.STARTUP_FLAG in M.linux_autostart_path().read_text())
    check("… and removed again", M.set_start_with_session(False) and
          not M.linux_autostart_path().exists() and
          not M.start_with_session())

# ---- the offer, and the engine's flags ---------------------------------------------
print("\nThe offer and the media state")
offer = {"id": "a" * 32, "tag": "b" * 16, "k": M.new_call_key()[1],
         "codecs": ["ima16"], "c": []}
check("a remote session's offer says so; anything but true is not one",
      M.sanitize_call_signal("call", dict(offer, rc=True))["rc"] is True and
      M.sanitize_call_signal("call", dict(offer, rc=1))["rc"] is False and
      M.sanitize_call_signal("call", offer)["rc"] is False)
check("the media flags: asks 16, lets 32, can be controlled 64",
      (M.CALL_MEDIA_FLAGS["control"], M.CALL_MEDIA_FLAGS["lets"],
       M.CALL_MEDIA_FLAGS["controllable"]) == (16, 32, 64))
told = []
engine = M.CallEngine("c" * 32, b"t" * 8, 0, None, "",
                      on_event=lambda k, v: told.append((k, v)))


def heard(flags):
    engine._heard_media(M._CALL_MEDIA.pack(flags, 1, 0, 0, 0, 0, 0, 0))


engine.set_control(True, False, True)
check("this side's bits: it asks, and its own screen can be controlled",
      engine._control_bits == 16 | 64)
heard(4 | 64)
check("asking is not controlling until they let it",
      not engine.controlling and ("control", True) not in told)
heard(4 | 32 | 64)
check("they let it: controlling, and the app told",
      engine.controlling and ("control", True) in told)
heard(4 | 64)
check("they stop letting it: no longer, and the app told",
      not engine.controlling and ("control", False) in told)
heard(4 | 32 | 64)
engine.set_control(False, False)
check("this side letting go ends it at once",
      not engine.controlling and told[-1] == ("control", False))
engine.sock.close()

# ---- two engines ---------------------------------------------------------------------
print("\nTwo engines: one controls the other's screen")
os.environ["FEXT_REMOTE_TEST"] = "1"      # the computer keeps what it is told
cid, tg, secret = os.urandom(16).hex(), os.urandom(8), os.urandom(32)
said = {0: [], 1: []}
pair = {}
for role in (0, 1):
    pair[role] = M.CallEngine(cid, tg, role, None, "", on_event=lambda k, v,
                              r=role: said[r].append((k, v)),
                              audio_factory=M.CallAudio)
    pair[role].set_keys(M.CallKeys(secret, cid, tg, caller=role == 0))
pair[0].add_candidates(pair[1].candidates())
pair[1].add_candidates(pair[0].candidates())
for e in pair.values():
    e.start()
    e.start_audio()
controller, computer = pair[0], pair[1]
controller.set_control(True, False)
controller.send_input(MOVE, (1, 1))       # not controlling yet: not sent
computer.set_media(False, False, True)
computer.set_control(False, True, True)
check("the controller controls once the computer lets it",
      wait_until(lambda: controller.controlling, 4))
controller.send_input(MOVE, (100, 200))
controller.send_input(BUTTON, (1, 1, 100, 200))
controller.send_input(BUTTON, (1, 0, 100, 200))
controller.send_input(TEXT, ("Grüße",))
controller.send_input(KEY, (key("ctrl"), 1))


def computer_done():
    return computer.input_in.injector.done if computer.input_in else []


check("the computer does each event once, in order (nothing sent before)",
      wait_until(lambda: len(computer_done()) >= 5, 3) and
      computer_done()[:5] == [("move", 100, 200),
                              ("button", 1, True, 100, 200),
                              ("button", 1, False, 100, 200),
                              ("text", "Grüße"), ("key", "ctrl", True)],
      computer_done())
time.sleep(0.6)               # repeats and the half-second state, meanwhile
check("repeated ten times a second, done once", len(computer_done()) == 5,
      computer_done())
injector = computer.input_in.injector
computer.set_control(False, False, True)
check("the computer stops letting it: Ctrl let go there, the controller "
      "told", wait_until(lambda: computer.input_in is None and
                         not controller.controlling, 3) and
      ("key", "ctrl", False) in injector.done and
      ("control", False) in said[0], injector.done[-2:])
controller.send_input(MOVE, (5, 5))
time.sleep(0.3)
check("nothing more is done there", computer.input_in is None)
for e in pair.values():
    e.stop()
for e in pair.values():
    e.join(timeout=2)


# ---- 22.0 (CURTAIN31): the curtain ----------------------------------------------
print("\n22.0 (CURTAIN31): the curtain, against a stand-in Windows")


class CurtainWindows:
    """user32, kernel32 and gdi32 as the curtain uses them. Its window and
    hooks are kept (`made`, `hooks`: handle -> (kind, procedure)), each
    call it made in order (`done`); the desktop in front (`desktop`: its
    name, None for one a person's program cannot open); its thread's
    messages from a queue: a timer's each CURTAIN_CHECK, WM_QUIT once
    posted; the keys and buttons someone holds there (`held`), and what
    was put in ([(kind, virtual key, flags)] a call; `takes_input`)."""

    def __init__(self, desktop="Default"):
        self.desktop, self.done, self.hooks = desktop, [], {}
        self.windows = set()
        self.keeps_out, self.lets_hook, self.affinity = True, True, 0
        self.made, self.messages = None, queue.Queue()
        self.held, self.put_in, self.takes_input = set(), [], True

    def GetCurrentThreadId(self):
        return 4242

    def GetModuleHandleW(self, _name):
        return 0x400000

    def PeekMessageW(self, *_a):
        return 0

    def RegisterClassExW(self, ref):
        self.done.append(("class", ref._obj.lpszClassName))
        return 0xC001

    def UnregisterClassW(self, name, _module):
        self.done.append(("unclass", name))
        return 1

    def CreateWindowExW(self, ex, _kind, _title, style, x, y, w, h, *_a):
        self.made = {"ex": ex, "style": style, "box": (x, y, w, h)}
        self.windows.add(0x77)
        self.done.append(("window",))
        return 0x77

    def SetLayeredWindowAttributes(self, _hwnd, _key, alpha, flags):
        self.done.append(("opaque", alpha, flags))
        return 1

    def SetWindowDisplayAffinity(self, _hwnd, affinity):
        self.done.append(("affinity", affinity))
        self.affinity = affinity if self.keeps_out else 0
        return int(self.keeps_out)

    def GetWindowDisplayAffinity(self, _hwnd, ref):
        ref._obj.value = self.affinity
        return 1

    def SetWindowsHookExW(self, kind, procedure, _module, thread):
        if not self.lets_hook:
            return 0
        handle = 0x900 + len(self.done)
        self.hooks[handle] = (kind, procedure)
        self.done.append(("hook", kind, thread))
        return handle

    def UnhookWindowsHookEx(self, handle):
        self.hooks.pop(handle, None)
        self.done.append(("unhook", handle))
        return 1

    def CallNextHookEx(self, *_a):
        return 0

    def SetWindowPos(self, _hwnd, _after, _x, _y, _w, _h, flags):
        self.done.append(("place", flags))
        return 1

    def IsWindow(self, hwnd):
        return hwnd in self.windows

    def DestroyWindow(self, hwnd):
        self.windows.discard(hwnd)
        self.done.append(("gone",))
        return 1

    def SetTimer(self, *_a):
        return 1

    def KillTimer(self, *_a):
        return 1

    def GetMessageW(self, ref, *_a):
        try:
            message = self.messages.get(timeout=M.CURTAIN_CHECK)
        except queue.Empty:
            message = 0x0113                                    # WM_TIMER
        if message == 0x0012:                                   # WM_QUIT
            return 0
        ref._obj.message, ref._obj.hWnd = message, None
        return 1

    def DispatchMessageW(self, _ref):
        return 0

    def PostThreadMessageW(self, _thread, message, _w, _l):
        self.messages.put(message)
        return 1

    def GetSystemMetrics(self, index):
        return {76: -1920, 77: 0, 78: 3840, 79: 1080}.get(index, 1080)

    def OpenInputDesktop(self, *_a):
        return 0x51 if self.desktop else 0

    def GetThreadDesktop(self, _thread):
        return 0x52

    def CloseDesktop(self, _desk):
        return 1

    def GetUserObjectInformationW(self, desk, _kind, found, _size, _need):
        found.value = self.desktop if desk == 0x51 else "Default"
        return 1

    def SetThreadDpiAwarenessContext(self, _context):
        return 1

    def GetAsyncKeyState(self, vk):
        return -0x8000 if vk in self.held else 0       # SHORT, its top bit

    def SendInput(self, count, array, _size):
        self.done.append(("input",))
        self.put_in.append([
            (array[i].type, array[i].u.ki.wVk, array[i].u.ki.dwFlags)
            if array[i].type == 1 else
            (array[i].type, None, array[i].u.mi.dwFlags)
            for i in range(count)])
        return count if self.takes_input else 0


def curtain(stand_in=None, build=19041):
    """A curtain over a stand-in Windows, put up: (it, its Windows)."""
    stand_in = stand_in or CurtainWindows()
    made = M.RemoteCurtain("In use from afar by alice since 14:05",
                           dlls=(stand_in, stand_in, stand_in), build=build)
    made.up()
    wait_until(lambda: made.said() is not None, 3)
    return made, stand_in


def gone(stand_in):
    """Its window and hooks gone, and its window's class with it."""
    return not stand_in.hooks and not stand_in.windows and \
        stand_in.done[-1][0] == "unclass"


real_check, real_renew = M.CURTAIN_CHECK, M.CURTAIN_RENEW
M.CURTAIN_CHECK = 0.05                     # its thread's look, quicker here
M.CURTAIN_RENEW = 60.0                     # (but where that is checked)
cover, stand_in = curtain()
check("it goes up (Windows 10 2004 or later)", cover.said() == "up",
      (cover.said(), cover.why))
ex = stand_in.made["ex"]
check("its window: above all others, in no list of windows, never taking "
      "the keyboard, and letting every click through (layered and "
      "transparent: the session's own clicks land on the windows beneath); "
      "a popup over the whole virtual screen, every screen",
      ex & 0x08 and ex & 0x80 and ex & 0x08000000 and ex & 0x00080000 and
      ex & 0x20 and stand_in.made["style"] == 0x80000000 and
      stand_in.made["box"] == (-1920, 0, 3840, 1080), stand_in.made)
steps = [step[0] for step in stand_in.done]
place = stand_in.done[steps.index("place")] if "place" in steps else (0, 0)
check("…opaque, kept out of every copy of the screen "
      "(WDA_EXCLUDEFROMCAPTURE, so gdigrab and the helper read what is "
      "beneath), its hooks on, and "
      "only then shown, without taking the keyboard",
      ("opaque", 255, 2) in stand_in.done and ("affinity", 0x11) in
      stand_in.done and steps.index("affinity") < steps.index("hook") <
      steps.index("place") and place[1] & 0x0040 and place[1] & 0x0010,
      stand_in.done)
check("…the keyboard's and the mouse's low-level hooks (WH_KEYBOARD_LL, "
      "WH_MOUSE_LL), for every thread",
      sorted(kind for kind, _p in stand_in.hooks.values()) == [13, 14] and
      all(step[2] == 0 for step in stand_in.done if step[0] == "hook"),
      stand_in.done)
TYPES = M._curtain_types()
by_kind = {kind: procedure for kind, procedure in stand_in.hooks.values()}
key_event, mouse_event = TYPES.KBDLLHOOKSTRUCT(vkCode=0x41), \
    TYPES.MSLLHOOKSTRUCT()


def hooked(kind, event, flags, code=0):
    """The hook called as Windows calls it: 1 dropped, 0 passed on."""
    event.flags = flags
    return by_kind[kind](code, 0x0100, ctypes.addressof(event))


check("the hooks' rule, called as Windows calls it: the computer's own key "
      "and mouse dropped; the session's (SendInput: flagged as put in, from "
      "this process or the service's helper) passed on",
      [hooked(13, key_event, flags) for flags in (0, 0x10, 0x12)] +
      [hooked(14, mouse_event, flags) for flags in (0, 0x01, 0x03)] ==
      [1, 0, 0, 1, 0, 0])
check("…and an event that is not one to act on (a code other than "
      "HC_ACTION) passed on unread",
      hooked(13, key_event, 0, code=-1) == 0 and
      hooked(14, mouse_event, 0, code=3) == 0 and
      not M.curtain_drops(1, 0, 0x10))
first = sorted(stand_in.hooks)
real_rehook, M.CURTAIN_REHOOK = M.CURTAIN_REHOOK, 0.2
check("its hooks put on again every CURTAIN_REHOOK (Windows takes off one "
      "that was slow, without a word), the new ones before the old go",
      wait_until(lambda: sorted(stand_in.hooks) != first, 2) and
      len(stand_in.hooks) == 2 and ("unhook", first[0]) in stand_in.done)
M.CURTAIN_REHOOK = real_rehook
places = sum(1 for step in stand_in.done if step[0] == "place")
check("…and itself put above every other window again, twice a second "
      "here (the taskbar, clicked, comes above it)",
      wait_until(lambda: sum(1 for step in stand_in.done
                             if step[0] == "place") >= places + 2, 2))
stand_in.desktop = "Winlogon"                  # Ctrl+Alt+Del, the lock screen
check("Windows' own screen in front (another desktop: Ctrl+Alt+Del, the "
      "lock screen, a permission prompt): down at once, its window and "
      "hooks with it, and said so",
      wait_until(lambda: cover.said() == "off", 1) and
      cover.why == "desktop" and
      gone(stand_in), (cover.said(), cover.why, stand_in.done[-3:]))
stand_in.desktop = "Default"
time.sleep(0.2)
check("…and it stays down, the screen the person's again, until control "
      "begins again", cover.said() == "off" and not stand_in.windows)
stand_in = CurtainWindows(desktop=None)        # control begins locked
cover = M.RemoteCurtain("x", dlls=(stand_in,) * 3, build=19041)
cover.up()
time.sleep(0.3)
check("control begun on the lock screen (a desktop this computer's programs "
      "cannot open): the curtain waits, nothing shown, nothing said",
      cover.said() is None and stand_in.made is None and
      not stand_in.hooks, (cover.said(), stand_in.done))
stand_in.desktop = "Default"                    # unlocked from afar
check("…and goes up once the person's desktop is shown (unlocked from afar)",
      wait_until(lambda: cover.said() == "up", 1), cover.said())
stand_in.desktop = None                         # locked again
check("…then down at once as it locks again, and for good",
      wait_until(lambda: cover.said() == "off", 1) and
      cover.why == "desktop" and gone(stand_in), (cover.said(), cover.why))
stand_in = CurtainWindows(desktop=None)
cover = M.RemoteCurtain("x", dlls=(stand_in,) * 3, build=19041)
cover.up()
time.sleep(0.2)
cover.down()
cover.join(2)
check("…control ended while it waits: it never goes up",
      cover.said() == "no" and cover.why == "control" and
      stand_in.made is None, (cover.said(), cover.why))
stand_in = CurtainWindows()
stand_in.held = {0xA0}                         # someone holds left Shift
cover, stand_in = curtain(stand_in)
steps = [step[0] for step in stand_in.done]
check("a key held at the computer as it rises (its letting go would be "
      "dropped, and the session's typing come out shifted): let go of, by "
      "exactly one key-up put in, once its hooks are on and before it shows",
      cover.said() == "up" and stand_in.put_in == [[(1, 0xA0, 0x2)]] and
      steps.index("hook") < steps.index("input") < steps.index("place"),
      (stand_in.put_in, steps))
cover.down()
cover, stand_in = curtain()
check("…nothing held: nothing put in", cover.said() == "up" and
      stand_in.put_in == [], stand_in.put_in)
cover.down()
stand_in = CurtainWindows()
stand_in.held = {0xA5, 0x5B, 0x01}           # right Alt, Windows, a button
cover, stand_in = curtain(stand_in)
check("…an Alt or a Windows key let go after a press of a key no keyboard "
      "has (vkE8: alone, Windows would take it for a tap and open the "
      "Start menu or a menu bar); a mouse button held let go too (the "
      "session's moves would be drags)",
      stand_in.put_in == [[(1, 0xE8, 0), (1, 0xE8, 0x2), (1, 0xA5, 0x3),
                           (1, 0x5B, 0x3), (0, None, 0x0004)]],
      stand_in.put_in)
cover.down()
stand_in = CurtainWindows()
stand_in.held, stand_in.takes_input = {0xA2}, False
cover, stand_in = curtain(stand_in)
check("…Windows refusing to let go: the curtain goes up all the same",
      cover.said() == "up" and len(stand_in.put_in) == 1, cover.said())
cover.down()
cover, stand_in = curtain()
began = time.monotonic()
cover.down()
check("control ended (Stop, released, the screen no longer shared, the "
      "call ended or lost: all end control): down at once",
      wait_until(lambda: cover.said() == "off", 1) and
      cover.why == "control" and
      gone(stand_in) and time.monotonic() - began < 0.5,
      (cover.said(), cover.why, time.monotonic() - began))
M.CURTAIN_RENEW = 0.4
cover, stand_in = curtain()
began = time.monotonic()
while time.monotonic() - began < 0.8:
    cover.renew()
    time.sleep(0.05)
renewed = cover.said()
check("the session says each second that control goes on: renewed, it "
      "stays up; not renewed for CURTAIN_RENEW (Ferritext hung, or control "
      "ended a way not foreseen), it goes by itself",
      renewed == "up" and wait_until(lambda: cover.said() == "off", 2) and
      cover.why == "renew" and gone(stand_in), (renewed, cover.why))
M.CURTAIN_RENEW = 60.0
cover, stand_in = curtain()
stand_in.windows.clear()                    # closed by another program
check("its window closed by something else: its hooks go with it",
      wait_until(lambda: cover.said() == "off", 1) and
      cover.why == "closed" and
      not stand_in.hooks, (cover.said(), cover.why))
cover, stand_in = curtain(build=18363)
check("before Windows 10 2004 (which would black it out of the session's "
      "own picture instead): no curtain at all, and said so",
      cover.said() == "no" and cover.why == "old" and stand_in.made is None,
      (cover.said(), cover.why))
refusing = CurtainWindows()
refusing.keeps_out = False
cover, stand_in = curtain(refusing)
check("Windows not keeping it out of copies: not shown (it would blank the "
      "session's own picture), made undone, and said so",
      cover.said() == "no" and cover.why == "refused" and
      "place" not in [step[0] for step in stand_in.done] and
      gone(stand_in), (cover.said(), cover.why, stand_in.done))
refusing = CurtainWindows()
refusing.lets_hook = False
cover, stand_in = curtain(refusing)
check("Windows not letting it hold the keyboard and mouse: not shown, and "
      "said so", cover.said() == "no" and cover.why == "hooks" and
      "place" not in [step[0] for step in stand_in.done] and
      gone(stand_in), (cover.said(), cover.why))
early = M.RemoteCurtain("x", dlls=(CurtainWindows(),) * 3, build=19041)
early.down()                                     # control over before it
early.up()                                       # began to rise
early.join(2)
check("taken down before its thread began: it never goes up",
      early.said() == "no" and early.why == "control" and
      early.dlls[0].made is None, (early.said(), early.why))
M.CURTAIN_CHECK, M.CURTAIN_RENEW = real_check, real_renew
said_states = [M.sanitize_remote_state({"cu": value})["cu"]
               for value in ("up", "no", "off", "down", 1, None)]
check("what the side controlling is told of it, checked as read: \"up\", "
      "\"no\" (could not go up), \"off\" (went down there), nothing else",
      said_states == ["up", "no", "off", None, None, None], said_states)
unset = M.remote_curtain_on()
M.save_pref("remote_curtain", True)
turned = M.remote_curtain_on()
M.save_pref("remote_curtain", False)
check("Settings' switch: off unless turned on, and on Windows only",
      not unset and turned is M.IS_WINDOWS, (unset, turned))


# ---- 22.0 (O): a session says what happened to it ------------------------------
print("\n22.0 (O): a session's account, its numbers driven by hand")


def numbers(**kw):
    """What a session's account reads in a second (_account_facts), for a
    session in which nothing has come or gone yet; the rest set by hand."""
    out = dict(path="relay", rtt=142.0, pictured=False, picture=None,
               pictures=0, pieces=0, again=0, extra=0, keys=0, bytes=0,
               loss=0.0, heard=0, back=0, whole=0, lost=0, repairs=True,
               screen="ok", relay_kbps=0, relay_pps=0)
    out.update(kw)
    return out


def ticks(account, first, last, **kw):
    """The account read each second from `first` to `last` (the same
    numbers each time): its lines, each with its second."""
    said = []
    for t in range(first, last + 1):
        said += [(t, line) for line in account.tick(float(t), numbers(**kw))]
    return said


PIC = {"w": 2560, "h": 1440, "f": 30, "c": "h264", "top": 1500, "kbps": 900}
WAY = "Through the relay · 142 ms"
there = M.SessionAccount("there", 100.0, numbers(keys=2))
said = ticks(there, 100, 111, keys=4)
check("the side controlling: nothing said while no picture has come, for "
      "twelve seconds", said == [], said)
said = ticks(there, 112, 120, keys=6)
check("…then one line, once: no picture, nothing of it heard, the key "
      "frames asked for in the session (not before it), what their computer "
      "last said of its screen, the way",
      said == [(112, "No picture after 12 s · nothing of it heard · 4 key "
                "frames asked for · the screen: usable · " + WAY)], said)
said = ticks(there, 121, 121, keys=6, pictured=True)
check("their picture drawn before their computer told what it sends: its "
      "line waits for that", said == [], said)
said = ticks(there, 122, 130, keys=6, pictured=True, picture=PIC)
check("…told: the first picture's line, once: how long after control began "
      "(when it was drawn), its size, rate, codec and ceiling, the way",
      said == [(122, "The first picture came within 21 s · 2560x1440, 30 a "
                "second, H.264, up to 1500 kbit/s · " + WAY)], said)
said = []
for t in range(131, 161):           # the ceiling moves every two seconds
    top = 2300 if t < 126 else 4300 if t < 140 else 2300 if t < 142 else 3500
    said += [(t, line) for line in there.tick(float(t), numbers(
        keys=6, pictured=True, picture=dict(PIC, top=top)))]
check("the screen's ceiling, moving every two seconds: a line ten seconds "
      "after the first picture's at the earliest, then ten apart at the "
      "least, each from the ceiling last said",
      said == [(132, "The screen's ceiling moved from 1500 to 4300 kbit/s"),
               (142, "The screen's ceiling moved from 4300 to 3500 kbit/s")],
      said)
said = ticks(there, 161, 166, path=None, keys=6, pictured=True,
             picture=dict(PIC, top=3500))
said += ticks(there, 167, 175, keys=6, pictured=True,
              picture=dict(PIC, top=3500))
check("the way lost, back six seconds later: said as lost at once, back "
      "ten seconds after that",
      said == [(161, "The way changed: nothing heard from the other side "
                "lately"), (171, "The way changed: " + WAY)], said)
lines = there.end(200.0, numbers(
    keys=6, pictured=True, picture=dict(PIC, top=3500), pictures=900,
    pieces=20000, again=240, heard=19990, back=230, whole=900))
check("its end: one line, how long, the pictures that came, the share of "
      "their pieces asked again, key frames asked for, their kbit/s on "
      "average, the way most of it went and how long nothing was heard",
      lines == ["The session lasted 1:40 · 900 pictures came · 1.2% of pieces "
                "asked again · 4 key frames asked for · 900 kbit/s on average "
                "· " + WAY + " · nothing heard for 6 s"], lines)
details = there.details(200.0, numbers(
    keys=6, pictured=True, picture=PIC, pictures=900, pieces=20000,
    again=240, heard=19990, back=230, whole=900))
check("Copy details: the version, when it began, each of its lines with "
      "its time, the connection now, their screen, its counts",
      details.startswith(f"Ferritext {M.APP_VERSION}: a session controlling "
                         "a computer from afar\nIt began ") and
      all(line in details for _t, line in there.lines) and
      len(there.lines) == 7 and
      "Now: " + WAY + " · 2560x1440, 30 a second · 900 kbit/s · 1.2% of "
      "pieces asked again" in details and "\nthe screen: usable\n" in details
      and "Since it began: 900 pictures came; 19990 pieces heard, 240 asked "
      "again, 230 came back, 0 rebuilt; 4 key frames asked for; 900 pictures "
      "whole, 0 lost" in details and "not asked for again" not in details,
      details)
old = M.SessionAccount("there", 0.0, numbers(path=None, screen=None,
                                             repairs=False))
said = ticks(old, 1, 12, path=None, screen=None, repairs=False, lost=3)
said += ticks(old, 13, 13, path=None, screen=None, repairs=False, lost=3,
              pictured=True)
said += ticks(old, 14, 18, path=None, screen=None, repairs=False, lost=3,
              pictured=True)
check("a computer before 22.0 (no piece counted, nothing told of its "
      "picture): its pictures said, and the first picture's line without "
      "what it is, five seconds on",
      said == [(12, "No picture after 12 s · 0 pictures whole, 3 lost · 0 "
                "key frames asked for · no word from their computer yet · "
                "nothing heard from the other side lately"),
               (18, "The first picture came within 13 s · nothing heard from "
                "the other side lately")], said)
check("…and Copy details says lost pieces are not asked for again",
      "not asked for again in this call" in old.details(
          20.0, numbers(path=None, screen=None, repairs=False)))
lines = old.end(30.0, numbers(path=None, screen=None, repairs=False,
                              lost=3))
check("…and its last line gives no share of pieces it never counted",
      lines == ["The session lasted 0:30 · 0 pictures came · 0 key frames "
                "asked for · nothing heard for 30 s"], lines)
counted = M.SessionAccount("there", 0.0, numbers(heard=100, again=5))
said = ticks(counted, 12, 12, heard=3220, again=50, keys=2,
             screen="secure")
check("pieces heard, none whole yet: how many in the session, how many "
      "asked again", said == [(12, "No picture after 12 s · 3120 pieces "
                               "heard, 45 asked again · 2 key frames asked "
                               "for · the screen: a Windows security screen, "
                               "which cannot be seen from afar · " + WAY)],
      said)
computer = M.SessionAccount("here", 0.0, numbers(
    bytes=5000, pictured=True, picture=PIC, pictures=10, screen=None))
said = ticks(computer, 0, 11, bytes=900000, pictured=True, picture=PIC,
             pictures=360, screen=None)
said += ticks(computer, 12, 30, bytes=900000, pictured=True, loss=0.012,
              picture=dict(PIC, top=4300), pictures=360, screen=None)
check("the computer: its screen going out as control began, said at once; "
      "its ceiling's move with what they lost at the last check",
      said == [(0, "The first picture went out at once · 2560x1440, 30 a "
                "second, H.264, up to 1500 kbit/s · " + WAY),
               (12, "The screen's ceiling moved from 1500 to 4300 kbit/s · "
                "1.2% lost at the last check")], said)
lines = computer.end(65.0, numbers(
    bytes=3_000_000, pictured=True, pictures=None, pieces=3000, again=24,
    extra=15, keys=2))
check("…its end, its screen's sender gone by then: the pictures it sent as "
      "last read, the share of pieces sent again and as parity, key frames "
      "asked of it, kbit/s on average from the bytes it sent",
      lines == ["The session lasted 1:05 · 350 pictures sent · 0.8% of pieces "
                "sent again · 0.5% sent as parity · 2 key frames asked for · "
                "369 kbit/s on average · " + WAY], lines)
quiet = M.SessionAccount("here", 0.0, numbers(screen=None))
said = ticks(quiet, 0, 40, screen=None)
check("…and no 'no picture' line on the computer's side",
      said == [] and quiet.end(40.0, numbers(screen=None))[0].startswith(
          "The session lasted 0:40 · 0 pictures sent"), said)
good = dict(PIC)
bad = [dict(PIC, c="vp8"), dict(PIC, w=0), dict(PIC, f=True),
       dict(PIC, kbps="900"), {k: v for k, v in PIC.items() if k != "top"},
       ["h264", 2560], None]
check("what their computer says it sends (\"pic\"), checked as read: a "
      "codec known, each number whole and in bounds, or nothing",
      M.sanitize_picture_word(good) == PIC and
      all(M.sanitize_picture_word(b) is None for b in bad) and
      M.sanitize_remote_state({"pic": good})["pic"] == PIC and
      M.sanitize_remote_state({"pic": bad[0]})["pic"] is None,
      [M.sanitize_picture_word(b) for b in bad])
check("Keys › Connection's words: the way and round trip, their picture as "
      "sent, kbit/s, the share asked again in the session; the way alone "
      "before more is known",
      M.remote_connection_words(numbers(picture=PIC, pieces=4000, again=12))
      == WAY + " · 2560x1440, 30 a second · 900 kbit/s · 0.3% of pieces "
      "asked again" and M.remote_connection_words(numbers()) == WAY and
      M.remote_connection_words(numbers(path=None, rtt=None)) ==
      "nothing heard from the other side lately")
words = M.RemoteAccessSheet._session_words({
    "who": "x", "kind": "away", "start": time.time() - 300,
    "end": time.time(), "summary": lines[0]})
check("a kept session: when, how long, how let in, and its last line",
      words.endswith(" · 5 min · by the access list\n" + lines[0]) and
      M.RemoteAccessSheet._session_words({"kind": "asked"}).endswith(
          "allowed here"), words)

print("\n22.1 (BW35): the way's limit holding the picture back, said quietly")
LIMITS = dict(relay_kbps=2000, relay_pps=1000)       # as relay 13.2 states
BY_RELAY = dict(PIC, top=1840, kbps=1790, by="relay")
BY_LINK = dict(PIC, top=500, kbps=480, by="ws")
RELAY_LINE = ("The picture is held at 1840 kbit/s by the relay's limit (2000 "
              "kbit/s and 1000 packets a second for each sender)")
LINK_LINE = ("The picture is held at 500 kbit/s: this call goes over the "
             "message link")


def held_said(said):
    return [(t, line) for t, line in said if line.startswith(
        "The picture is held")]


held = M.SessionAccount("there", 0.0, numbers(**LIMITS))
first = ticks(held, 0, 5, pictured=True, picture=dict(PIC, top=1000),
              **LIMITS)
said = ticks(held, 6, 30, pictured=True, picture=BY_RELAY, **LIMITS)
said += ticks(held, 31, 35, pictured=True, picture=dict(PIC, top=1840),
              **LIMITS)
said += ticks(held, 36, 50, pictured=True, picture=BY_RELAY, **LIMITS)
said += ticks(held, 51, 60, path="ws", pictured=True, picture=BY_LINK,
              **LIMITS)
said += ticks(held, 61, 70, path="ws", pictured=True, picture=BY_LINK,
              **LIMITS)
check("their computer says the relay's limit holds its picture back: one "
      "line, the ceiling and the relay's limits for each sender (the "
      "ceiling's own line does not say it again); not again while it holds, "
      "nor when it holds again later; once more when the message link "
      "holds it", len(first) == 1 and said == [
          (6, RELAY_LINE), (51, "The way changed: Over the message link · "
                                "142 ms"), (51, LINK_LINE)], said)
computer = M.SessionAccount("here", 0.0, numbers(bytes=5000, pictured=True,
                                                 picture=PIC))
said = ticks(computer, 0, 20, bytes=900000, pictured=True, pictures=360,
             picture=dict(PIC, top=640, by="relay"), relay_pps=150)
check("…the computer says it of its own screen too; a relay that states no "
      "kbit/s (before 13.2) is named without limits",
      held_said(said) == [(0, "The picture is held at 640 kbit/s by the "
                              "relay's limit")], held_said(said))
details = held.details(71.0, numbers(path="ws", pictured=True,
                                     picture=BY_LINK, **LIMITS))
check("…Copy details holds each line with its time, and says what holds it "
      "now", RELAY_LINE in details and LINK_LINE in details and
      "Now: Over the message link · 142 ms · 2560x1440, 30 a second · 480 "
      "kbit/s · held at 500 kbit/s over the message link" in details,
      details)
check("Keys › Connection: while their picture is held back, the ceiling and "
      "by what, after its kbit/s; nothing of it otherwise",
      M.remote_connection_words(numbers(picture=BY_RELAY, pieces=4000,
                                        again=12)) ==
      WAY + " · 2560x1440, 30 a second · 1790 kbit/s · held at 1840 kbit/s "
      "by the relay's limit · 0.3% of pieces asked again" and
      M.remote_connection_words(numbers(path="ws", picture=BY_LINK)) ==
      "Over the message link · 142 ms · 2560x1440, 30 a second · 480 kbit/s "
      "· held at 500 kbit/s over the message link" and
      M.remote_connection_words(numbers(picture=PIC)) ==
      WAY + " · 2560x1440, 30 a second · 900 kbit/s")
old_word = M.sanitize_remote_state({"pic": PIC})["pic"]
plain = M.SessionAccount("there", 0.0, numbers(**LIMITS))
said = ticks(plain, 0, 30, pictured=True, picture=old_word, **LIMITS)
check("a computer before 22.1 (its \"pic\" without \"by\"): its word as "
      "valid as before, and nothing said of a limit",
      old_word == PIC and held_said(said) == [] and
      "held at" not in M.remote_connection_words(numbers(picture=old_word)),
      (old_word, said))
odd_words = [M.sanitize_picture_word(dict(PIC, by=by)) for by in (
    "direct", "RELAY", "", None, 1, True, ["relay"], {"relay": 1})]
check("\"by\" taken only as \"relay\" or \"ws\": any other is dropped, and "
      "the picture's word kept",
      odd_words == [PIC] * 8 and
      M.sanitize_picture_word(BY_RELAY) == BY_RELAY and
      M.sanitize_remote_state({"pic": BY_LINK})["pic"] == BY_LINK,
      odd_words)


# ---- two apps --------------------------------------------------------------------------
class StandInRelay(threading.Thread):
    """The relay's call port: REG answered with the address seen; packets
    passed between the two ends of a tag."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.addr = self.sock.getsockname()
        self.ends, self.passed = {}, 0

    def run(self):
        self.sock.settimeout(0.1)
        while True:
            try:
                data, src = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except ConnectionResetError:    # Windows: an ICMP refusal from
                continue                    # an end that has gone
            except OSError:
                return
            tag = data[1:9]
            if data[0] == M.PKT_REG:
                self.ends.setdefault(tag, {})[data[9]] = src
                self.sock.sendto(struct.pack("!B8sBB", M.PKT_REG_OK, tag,
                                             data[9], 4) +
                                 socket.inet_aton(src[0]) +
                                 struct.pack("!HB", src[1], 1), src)
                continue
            ends = self.ends.get(tag, {})
            role = next((r for r, a in ends.items() if a == src), None)
            if role is not None and (1 - role) in ends:
                self.sock.sendto(data, ends[1 - role])
                self.passed += 1


class MailRelay:
    def __init__(self):
        self.mail, self._next = [], 1

    def post(self, sender, recipient, envelope, cid):
        self._next += 1
        self.mail.append({"id": self._next, "sender": sender,
                          "recipient": recipient, "envelope": envelope,
                          "client_msg_id": cid, "created_at": datetime.now(
                              timezone.utc).isoformat()})
        return self._next


class StubApi:
    clock_offset = 0.0

    def __init__(self, mail, keys, udp):
        self.mail, self.keys, self.udp = mail, keys, udp

    def features(self, fresh=False):    # 22.1: asked again as a call begins
        return {"blobs": True, "calls": True, "call_udp": self.udp[1]}

    def send_message(self, recipient, envelope, client_msg_id):
        return {"server_id": self.mail.post(self.keys.address, recipient,
                                            envelope, client_msg_id)}

    def call_ticket(self):
        return {"ticket": "ticket", "udp": self.udp[1]}

    def read(self, ids):
        return {"updated": len(ids)}

    def relay_now(self):
        return time.time()

    def local_time(self, at):
        return at

    def set_ticks(self, peer, on):
        return {}


def make_party(label, mail, udp):
    app = M.FextApp()
    app._dismiss_splash = lambda *_a: None
    app._probe_transport = lambda: None
    app.build()
    priv, _p, _a, _n = M.mine_identity()
    address = app.keys.add_identity(priv, label)
    app.keys.activate(address)
    app.keys.set_username(label)
    app.keys._data["identities"] = [app.keys.find(address)]
    app.crypto = M.CryptoEngine(app.keys)
    app.api = StubApi(mail, app.keys, udp)
    app.store = M.LocalStore(app.keys.store_path())
    app.worker = M.SyncWorker(app)
    # The computer's screen, shared at once (no capture here).
    app.start_call_video = lambda session, track, then: then("")
    app.stop_call_video = lambda track: None
    app.foreground = True
    return app


def pump(parties):
    from kivy.clock import Clock
    Clock.tick()
    while mail.mail:
        msg = mail.mail.pop(0)
        parties[msg["recipient"]].worker._ingest_message(msg)
    for p in parties.values():
        p._drain_ui_queue(0)


def settle(cond, timeout=8.0):
    return wait_until(cond, timeout, tick=lambda: pump(parties))


notices = []
M.desktop_notify = lambda title, text: notices.append((title, text)) or True
M.remote_control_possible = lambda: True        # Windows' or X11's here
relay = StandInRelay()
relay.start()
mail = MailRelay()
alice = make_party("alice", mail, relay.addr)   # the side that controls
bob = make_party("bob", mail, relay.addr)       # the computer
parties = {alice.keys.address: alice, bob.keys.address: bob}
A, B = alice.keys.address, bob.keys.address
for one, two in ((alice, bob), (bob, alice)):
    one.store.upsert_contact(two.keys.address, two.keys.username,
                             two.keys.public_key_hex)
for one, two in ((alice, B), (bob, A)):
    one.send_text(two, "hi")
settle(lambda: not mail.mail and alice.call_blocker(B) is None)

print("\nSomeone not listed: set aside, without a ring or a word back")
alice.open_conversation(B)
menus = []
real_menu = M.MenuSheet


class Menu:
    def __init__(self, items, title="", **_kw):
        menus.append([text for _i, text, *_r in items])

    def open(self):
        pass


M.MenuSheet = Menu
alice.conversation_screen.open_menu()
M.MenuSheet = real_menu
check("a chat's menu offers Connect to their computer",
      menus and "Connect to their computer" in menus[-1], menus)
alice.connect_remote(B)
settle(lambda: not mail.mail)
time.sleep(0.3)
pump(parties)
check("the offer says it is a remote session, and through the relay only",
      alice.call is not None and alice.call.remote and
      alice.call.engine is not None and
      not alice.call.engine.direct_allowed)
check("their computer, not listing alice, neither rings nor answers",
      bob.call is None and alice.call.state == "calling")
check("… and keeps a line of the try in the chat",
      any("tried to connect to this computer" in (m.get("body") or "")
          for m in bob.store.messages_for(A)))
alice.end_call()
settle(lambda: not mail.mail)

print("\nA remote session: answered by itself, its screen shared, controlled")
real_blocker = M.call_device_blocker
M.call_device_blocker = lambda: "No microphone"    # whatever this machine has
check("a computer without a microphone or speaker: no ordinary call, but "
      "a remote session needs neither",
      alice.call_blocker(B) is not None and
      alice.call_blocker(B, remote=True) is None)
M.call_device_blocker = real_blocker
M.remote_access_grant(B, A, 1)
from kivy.clock import Clock  # noqa: E402
settle(lambda: alice.call is None or alice.call.ended, 3)
Clock.tick()
alice.call = None
alice.connect_remote(B)
check("bob's computer answers by itself, alice controls it at once",
      settle(lambda: alice.controlling() and bob.call is not None and
             bob.call.lets), bob.call and (bob.call.state, bob.call.lets))
call_b, call_a = bob.call, alice.call
check("bob's side: no sound (no device opened), the relay only, muted",
      type(call_b.engine._audio) is M.CallAudio and
      not call_b.engine.direct_allowed and call_b.muted and
      call_b.session.me.screen and call_b.control_kind == "away")
check("alice's side: no sound either, and her ask said",
      type(call_a.engine._audio) is M.CallAudio and call_a.asks)
check("20.0: a session that hears nothing drops after twenty seconds on "
      "both sides, as before, where a call between people now waits two "
      "minutes: a computer that crashed comes back as a new program, "
      "which only a new session reaches",
      call_a.engine.drop_after == call_b.engine.drop_after ==
      M.REMOTE_DROP_SECONDS == 20 < M.CALL_DROP_SECONDS)
check("bob's computer says who is using it, in a notice and the red bar",
      notices and "alice" in notices[-1][1] and bob._call_overlay is not None
      and bob._call_overlay.remote_words.text ==
      "alice is controlling this computer" and
      bob._call_overlay.remote_band.opacity == 1, (notices, bob._call_overlay
                                                   and bob._call_overlay.
                                                   remote_words.text))


def overlay_words():
    view = alice._call_overlay
    return view and (view.remote_words.text, view.remote_button.text.lower(),
                     view.status.text[:14])


check("alice's call screen: a remote session, and how to let go",
      settle(lambda: overlay_words() == (
          "You are controlling bob's computer", "release", "Remote session"),
          3), overlay_words())
for kind, fields in ((MOVE, (1000, 2000)), (BUTTON, (1, 1, 1000, 2000)),
                     (BUTTON, (1, 0, 1000, 2000)), (TEXT, ("hello",)),
                     (KEY, (key("shift"), 1))):
    alice.send_remote_input(kind, fields)


def bob_done():
    engine = bob.call.engine if bob.call else None
    return engine.input_in.injector.done if engine and engine.input_in \
        else []


check("what alice does is done on bob's computer, in order",
      settle(lambda: len(bob_done()) >= 5, 4) and bob_done()[:5] == [
          ("move", 1000, 2000), ("button", 1, True, 1000, 2000),
          ("button", 1, False, 1000, 2000), ("text", "hello"),
          ("key", "shift", True)], bob_done())
class ShareSeen:
    """Bob's shared screen, as CURSOR30 asks it: with its pointer in it or
    not, where this capture can leave it out (`can`). (22.0, O: no coder
    or sender of its own to say what it sends.)"""
    can, drawn = True, []
    coders, senders = {}, {}

    def set_pointer(self, drawn):
        self.drawn.append(drawn)
        return self.can

    def set_plan(self, *_a):
        pass

    def ask_key(self, *_a):
        pass


share = ShareSeen()
bob.call_video = lambda create=True: share
M._REMOTE_TEST_POINTER.update(c="ibeam", x=100, y=200)
check("21.1 (CURSOR30): alice's side draws the pointer itself; bob's "
      "computer tells its shape, and where it is once something there "
      "moved it away from where alice put it",
      settle(lambda: alice.call.rc_pointer == ("ibeam", (100, 200)) and
             alice._call_overlay.remote.shape == "ibeam", 4) and
      bob.call.rc_pointer_here and bob.call.rc_pointer_out,
      (alice.call.rc_pointer, bob.call.rc_pointer_here))
check("…and that its picture has no pointer in it, so a computer's own "
      "pointer takes the shape",
      settle(lambda: (alice.call.rc_state or {}).get("pt") is True and
             not alice._call_overlay.remote.drawn_there, 4),
      alice.call.rc_state)
check("…its screen read without it", share.drawn and
      share.drawn[-1] is False, share.drawn[-3:])
M._REMOTE_TEST_POINTER.clear()             # a pointer it cannot tell
check("…a computer that cannot tell its pointer keeps it in the picture, "
      "and says so",
      settle(lambda: (alice.call.rc_state or {}).get("pt") is False and
             alice._call_overlay.remote.drawn_there and
             not bob.call.rc_pointer_out and share.drawn[-1] is True, 4),
      alice.call.rc_state)
M._REMOTE_TEST_POINTER.update(c="ibeam", x=100, y=200)
share.can = False                          # a capture that cannot
check("…and one whose capture cannot leave it out (a test picture, a "
      "Mac's) says its picture has it",
      settle(lambda: False, 1.0) or (
          not bob.call.rc_pointer_out and
          (alice.call.rc_state or {}).get("pt") is False and
          share.drawn[-1] is True), (bob.call.rc_pointer_out,
                                     share.drawn[-2:]))
share.can = True
M._REMOTE_TEST_POINTER.update(c="arrow", x=1000, y=2000)
held_by = bob.call.engine.input_in.injector
alice.release_control()
check("alice releases: bob's computer lets go of Shift, the session kept",
      settle(lambda: not bob.call.lets and not alice.controlling(), 4) and
      ("key", "shift", False) in held_by.done and
      M.remote_sessions() and M.remote_sessions()[0]["kind"] == "away")
check("…released: bob's computer stops telling its pointer",
      settle(lambda: not bob.call.rc_pointer_here, 4))
alice.toggle_control()
check("asked again: let in again by the list, without a question",
      settle(lambda: alice.controlling() and bob.call.lets, 4))
check("…asked again: told again", settle(lambda: bob.call.rc_pointer_here
                                        and bob.call.rc_pointer_out, 4))
M._REMOTE_TEST_POINTER.clear()
del bob.call_video
bob._call_overlay._remote_end()
check("Stop on bob's computer ends the whole session, and it is not placed "
      "again", settle(lambda: alice.call is None or alice.call.ended, 4) and
      bob.call.ended and alice.__dict__.get("_remote_retry") is None)

print("\nA session that drops is placed again, and answered again")
settle(lambda: False, 1.6)                  # the screens close
M.REMOTE_RETRY_EVERY = 0.3
placed = alice.connect_remote(B)


def call_states():
    """Each side's call, for a check that fails: (state, why, remote)."""
    return [(c.state, getattr(c, "why", None), c.remote) if c else None
            for c in (alice.call, bob.call)] + [
                placed, alice.call_blocker(B, remote=True)]


check("connected again", settle(lambda: alice.controlling(), 6),
      call_states())
first_call = alice.call
if first_call is not None:
    alice._on_call_engine(first_call.id, "lost", None)   # the network went
check("dropped: placed again by itself, and controlling again",
      settle(lambda: alice.call is not None and alice.call is not first_call
             and alice.controlling(), 10) and
      alice.__dict__.get("_remote_retry") is None, call_states())
M.REMOTE_RETRY_FOR = 0.0
said = []
alice._set_status = lambda text, *a, **k: said.append(text)
dropped = alice.call
if dropped is not None:
    alice._on_call_engine(dropped.id, "lost", None)
pump(parties)
check("past its ten minutes, it gives up and says so",
      alice.__dict__.get("_remote_retry") is None and
      any("not back" in t for t in said), said)
del alice._set_status
M.REMOTE_RETRY_FOR = 600.0
settle(lambda: bob.call is None or bob.call.ended, 4)
settle(lambda: False, 1.6)

print("\n22.0 (CURTAIN31): the curtain over bob's computer, with control")


class StandInCurtain:
    """RemoteCurtain as the app uses it, kept: its words; how often it was
    put up, renewed and taken down; what it says of itself (`state`,
    `why`, as RemoteCurtain.said and why)."""
    made = []

    def __init__(self, words, dlls=None, build=None):
        self.words, self.ups, self.renewals, self.downs = words, 0, 0, 0
        self.state, self.why = "up", ""
        StandInCurtain.made.append(self)

    def up(self):
        self.ups += 1

    def renew(self):
        self.renewals += 1

    def down(self):
        self.downs += 1

    def said(self):
        return self.state


def curtains():
    return StandInCurtain.made


real_curtain = (M.RemoteCurtain, M.remote_curtain_on, M.windows_lock,
                M.lock_after_session_due)
locked, told = [], []
M.RemoteCurtain, M.remote_curtain_on = StandInCurtain, lambda: True
M.windows_lock = lambda: locked.append(True)
M.lock_after_session_due = lambda: True
alice._set_status = lambda text, *_a, **_k: told.append(text)
alice.connect_remote(B)
check("bob's computer lets alice in: a curtain goes up over it, saying who "
      "uses it and since when",
      settle(lambda: alice.controlling() and bob.call is not None and
             bob.call.lets and curtains(), 8) and curtains()[-1].ups == 1 and
      curtains()[-1].words.startswith("In use from afar by alice since ") and
      curtains()[-1].words[-3] == ":", [(c.words, c.ups) for c in curtains()])
first = curtains()[-1] if curtains() else StandInCurtain("")
check("…renewed each second while control goes on (not renewed, it goes "
      "by itself)", settle(lambda: first.renewals >= 2, 4), first.renewals)
check("…alice is told it is up",
      settle(lambda: (alice.call.rc_state or {}).get("cu") == "up", 6) and
      any("curtain hides bob's screen" in t for t in told), told[-3:])
check("…and bob's computer's log of its sessions says so",
      any("the curtain is up" in line for line in M.remote_log_lines()))
first.state, first.why = "off", "desktop"       # Ctrl+Alt+Del there
check("taken down there (Ctrl+Alt+Del, the lock screen): alice is told, and "
      "bob's log says why",
      settle(lambda: (alice.call.rc_state or {}).get("cu") == "off", 8) and
      any("took its curtain down" in t for t in told) and
      any("the curtain went down: Windows' own screen came in front" in line
          for line in M.remote_log_lines()), told[-3:])
alice.release_control()
check("alice releases: the curtain is taken down at once",
      settle(lambda: not bob.call.lets, 4) and first.downs == 1, first.downs)
alice.toggle_control()
check("control begins again: a new curtain up",
      settle(lambda: bob.call.lets and len(curtains()) == 2, 4) and
      curtains()[-1].ups == 1, len(curtains()))
second = curtains()[-1]
bob.set_remote_curtain(False)
off_at_once = second.downs == 1 and len(curtains()) == 2
bob.set_remote_curtain(True)
M.save_pref("remote_curtain", False)        # (the setting, as it was)
check("Settings' switch turned off, then on, through the session: down at "
      "once, then up at once", off_at_once and len(curtains()) == 3 and
      curtains()[-1].ups == 1, (off_at_once, len(curtains())))
third = curtains()[-1]
bob._call_overlay._remote_end()                  # Stop, on bob's computer
check("Stop on bob's computer: the curtain goes with the session, and the "
      "computer locks once (Lock when the session ends)",
      settle(lambda: bob.call.ended, 4) and third.downs == 1 and
      locked == [True], (third.downs, locked))
settle(lambda: alice.call is None or alice.call.ended, 4)
settle(lambda: False, 1.6)                       # the screens close
alice.connect_remote(B)
check("…connected again: a curtain up again",
      settle(lambda: alice.controlling() and bob.call is not None and
             bob.call.lets and len(curtains()) == 4, 8), len(curtains()))
fourth = curtains()[-1]
if bob.call is not None:
    bob._on_call_engine(bob.call.id, "lost", None)      # the network went
check("the call lost on bob's side: the curtain goes with it, and the "
      "computer locks", fourth.downs == 1 and locked == [True, True] and
      bob.call.ended, (fourth.downs, locked))
alice.end_call()
settle(lambda: alice.call is None or alice.call.ended, 4)
downs = []
M.FextApp.on_stop(types.SimpleNamespace(
    guard_closed=lambda: None, _curtain_down=lambda: downs.append(True),
    worker=None, store=None))
check("…and the app closing takes it down too", downs == [True])
M.RemoteCurtain, M.remote_curtain_on, M.windows_lock, \
    M.lock_after_session_due = real_curtain
del alice._set_status
sheet = M.RemoteAccessSheet(bob)
# restrict: the row and what is in it (walk() alone goes on past it, to
# every row after it: Data saver, the checklist's; Devices run 69).
rows = [w for w in sheet.walk(restrict=True) if isinstance(w, M.ListRow)
        and w.title.text == "Curtain while used from afar"]
switches = [w for w in rows[0].walk(restrict=True)
            if isinstance(w, M.ToggleSwitch)] if rows else []
check("Settings › Remote access › This computer: Curtain while used from "
      "afar, a switch on Windows only, off unless turned on",
      bool(rows) is M.IS_WINDOWS and (not rows or (
          len(switches) == 1 and not switches[0].active)),
      f"{len(rows)} such rows (Windows: {M.IS_WINDOWS}); the switches in "
      f"it, on or off: {[s.active for s in switches]}")
if switches:
    switches[0].flip()
    kept = M.load_prefs().get("remote_curtain")
    switches[0].flip()
    check("…its switch kept", kept is True and
          M.load_prefs().get("remote_curtain") is False, kept)
settle(lambda: False, 1.6)

print("\nAn ordinary call: control asked, allowed here, ended by the screen")
voices = []
M.call_audio = lambda: voices.append(M.CallAudio()) or voices[-1]
M.remote_access_revoke(B, A)
asked = []
real_ask = M.ControlAskSheet


class AskSheet:
    def __init__(self, app, call):
        self.app, self.call = app, call
        asked.append(self)

    def open(self):
        pass

    def _answer(self, yes):
        real_ask._answer(self, yes)

    def dismiss(self):
        pass


M.ControlAskSheet = AskSheet
M.calls_possible_here = lambda: True      # a microphone, as if
alice.start_call(B)
lobby = alice.__dict__.get("_lobby")
if lobby is not None:
    lobby.join()
settle(lambda: bob.call is not None and bob.call.state == "incoming")
bob.answer_call()
lobby = bob.__dict__.get("_lobby")
if lobby is not None:
    lobby.join()
check("a voice call between them", settle(
    lambda: alice.call.state == "active" and bob.call.state == "active"),
    (alice.call.state, bob.call.state))
check("no Control offered before bob shares his screen",
      not alice.can_ask_control())
bob.toggle_call_screen()
check("bob shares it: Control offered to alice",
      settle(lambda: alice.can_ask_control(), 4))
alice.toggle_control()
check("alice asks: bob's computer asks him first",
      settle(lambda: bool(asked), 4) and not bob.call.lets)
asked[-1]._answer(True)
check("he allows it: alice controls his computer",
      settle(lambda: alice.controlling() and bob.call.lets, 4))
alice.send_remote_input(KEY, (key("ctrl"), 1))
check("her Ctrl is held there", settle(lambda: ("key", "ctrl", True) in
                                       bob_done(), 4), bob_done())
held_by = bob.call.engine.input_in.injector
bob.toggle_call_screen()
check("bob stops sharing his screen: control ends with it, Ctrl let go, "
      "alice told and asking no more",
      settle(lambda: not alice.controlling() and not alice.call.asks, 4) and
      not bob.call.lets and ("key", "ctrl", False) in held_by.done)
check("the session is kept as allowed here",
      M.remote_sessions()[0]["kind"] == "asked")
bob.toggle_call_screen()
settle(lambda: alice.can_ask_control(), 4)
alice.toggle_control()
settle(lambda: len(asked) == 2, 4)
asked[-1]._answer(False)
settle(lambda: False, 0.5)
check("Not now: nothing is controlled, alice still asking",
      not bob.call.lets and not alice.controlling() and alice.call.asks)
alice.end_call()
check("the call over: nothing left letting or asking",
      settle(lambda: bob.call is None or bob.call.ended, 4) and
      not bob.call.lets)
M.ControlAskSheet = real_ask

print("\nRemote access in Settings")
M.remote_access_grant(B, A, 7)
M.remote_session_kept(A, "away", time.time() - 600, time.time())
sheet = M.RemoteAccessSheet(bob)
texts = [w.text for w in sheet.walk() if hasattr(w, "text") and
         isinstance(getattr(w, "text"), str)]
check("the sheet lists alice, the checklist and the last session",
      any("alice" in t for t in texts) and
      any("Signs in by itself" in t for t in texts) and
      any("BEFORE YOU LEAVE" in t.upper() for t in texts) and
      any("10 min" in t for t in texts), texts[:12])
sheet._remove(A)
check("Remove takes her off the list", not M.remote_access_allows(B, A))
menus.clear()
M.MenuSheet = Menu
sheet._pick()
sheet._chosen(A)
bob.store.set_verified(A, True)
sheet._chosen(A)
M.MenuSheet = real_menu
check("adding: alice offered, verified first, then how long",
      len(menus) == 3 and "alice" in menus[0] and
      any("Verify" in t for t in menus[1]) and
      "Until I remove them" in menus[2], menus)
sheet._grant(A, 30)
check("granted for thirty days", abs(M.remote_access_list(B)[0]["until"] -
                                     (time.time() + 30 * 86400)) < 5)

print("\nA remote session for another identity on this computer")
# bob's computer holds a second identity, connected through its own link
# (IDCALLS): that identity's access list decides, not the one in use.
B2 = "Fbobtwo" + "5" * 27


class StandInLink:
    """Another identity's connection (IdentityLink), as far as an offer
    needs one: its keys, store and relay, and what it sends."""

    def __init__(self, address):
        self.keys = types.SimpleNamespace(address=address, username="bob2")
        self.store = M.LocalStore(os.path.join(os.environ["HOME"], "b2.db"))
        self.api, self.sent = None, []

    def _send_control_to(self, peer, ctl, text):
        self.sent.append((peer, ctl))


link = StandInLink(B2)
link.store.upsert_contact(A, "alice", alice.keys.public_key_hex)
bob.__dict__["_links"] = {B2: link}
switched, stopped, rang = [], [], []
bob._activate_identity = switched.append
bob._stop_link = stopped.append
bob._wait_call = lambda sender, sig, link=None: rang.append(sig) or True


def other_offer(n, rc=True, age=0.0):
    return M.sanitize_call_signal("call", dict(
        offer, id=f"{n:032x}", rc=rc, t=int(time.time() - age)))


bob._identity_call(B2, A, other_offer(1))
lines = [m["body"] for m in link.store.messages_for(A)]
check("not on that identity's list: set aside, no ring, a line in its "
      "chat", not switched and not rang and not M.take_call_offer(B2) and
      any("tried to connect" in t for t in lines), lines)
M.remote_access_grant(B2, A, 1)
bob._identity_call(B2, A, other_offer(2))
kept = M.take_call_offer(B2)
check("on its list: the app switches to it, which answers the offer kept "
      "for it, still a remote session",
      switched == [B2] and stopped == [B2] and not rang and kept and
      kept[0] == A and kept[1]["rc"] is True, (switched, kept))
bob.call = types.SimpleNamespace(ended=False)
bob._identity_call(B2, A, other_offer(3))
check("a call on here: busy, told through its connection",
      wait_until(lambda: link.sent, 3) and
      link.sent[-1][1]["why"] == "busy" and switched == [B2], link.sent)
bob.call = None
bob._identity_call(B2, A, other_offer(4, age=M.CALL_OFFER_MAX_AGE + 60))
check("an offer from while it was off: nothing", switched == [B2] and
      not M.take_call_offer(B2) and not rang)
bob._identity_call(B2, A, other_offer(5, rc=False))
check("an ordinary call for it still waits in the bar, as before",
      len(rang) == 1 and switched == [B2])
for name in ("_activate_identity", "_stop_link", "_wait_call"):
    del bob.__dict__[name]
bob.__dict__.pop("_links", None)

# ---- 19.0.1: for the long term (the owner's note of 22 November) ------------
print("\n19.0.1: one computer of several, and an old offer played again")
now = time.time()
here = M.device_id()
check("a computer has a number of its own, kept",
      len(here) == 16 and M.device_id() == here)
real_mark = M._machine_mark
M._machine_mark = lambda: "another machine"
copied = M.device_id()
M._machine_mark = real_mark
check("its data folder copied to another computer: a new number there",
      copied != here and len(copied) == 16)
M.save_pref("device", None)
here = M.device_id()
check("an offer naming this computer, or none, is for it",
      M.remote_offer_for_here({"t": now, "to": here}) and
      M.remote_offer_for_here({"t": now}))
check("one naming another computer of the identity is not",
      not M.remote_offer_for_here({"t": now, "to": "0" * 16}))
check("one signed eleven minutes ago, or ahead, or not at all, is not: "
      "whatever time the relay says it took it",
      not M.remote_offer_for_here({"t": now - 660}) and
      not M.remote_offer_for_here({"t": now + 660}) and
      not M.remote_offer_for_here({}))
check("a computer whose own clock drifted 20 minutes from the relay's (months "
      "alone) is judged by the relay's: a fresh offer is answered, an old one "
      "not", M.remote_offer_for_here({"t": now}, now=now + 1200,
                                     relay_now=now) and
      not M.remote_offer_for_here({"t": now - 660}, now=now + 1200,
                                  relay_now=now))
check("…and one whose clock agrees with the relay's is judged by its own",
      not M.remote_offer_for_here({"t": now - 660}, now=now,
                                  relay_now=now - 600))
check("the same offer is answered once", M.remote_offer_once("e" * 32) and
      not M.remote_offer_once("e" * 32))
check("the wire keeps a computer's number, a wrong one dropped",
      M.sanitize_call_signal("call", dict(offer, rc=True, to=here))["to"] ==
      here and "to" not in M.sanitize_call_signal(
          "call", dict(offer, rc=True, to=here + "0")) and
      "to" not in M.sanitize_call_signal("call", dict(offer, rc=False,
                                                      to=here)))
answer = M.sanitize_call_signal("answer", {
    "id": "a" * 32, "k": offer["k"], "c": [], "dev": here,
    "dn": "Home\nPC\x00" + "x" * 90})
check("…and its name, one printable line of 40 characters at most",
      answer["dev"] == here and "\n" not in answer["dn"] and
      len(answer["dn"]) == 40 and answer["dn"].startswith("Home PC"),
      answer)

print("\n19.0.1: the session names its computer")
M.REMOTE_RETRY_EVERY = 0.3
M.save_pref("remote_computers", None)
M.remote_access_grant(B, A, 7)
M.save_pref("device_name", "Home PC")
settle(lambda: alice.call is None or alice.call.ended, 3)
alice.call = None
alice.connect_remote(B)
check("connected, bob's computer said which it is, and alice keeps it",
      settle(lambda: alice.controlling() and bob.call.lets, 6) and
      [c["dev"] for c in M.remote_computers(A, B)] == [here] and
      M.remote_computers(A, B)[0]["n"] == "Home PC",
      M.remote_computers(A, B))
check("bob's computer tells alice its state: its screen usable, its name, "
      "the grant's end", settle(lambda: alice.call.rc_state is not None, 4)
      and alice.call.rc_state["s"] == "ok" and
      alice.call.rc_state["n"] == "Home PC" and
      abs(alice.call.rc_state["u"] - (now + 7 * 86400)) < 60,
      alice.call.rc_state)
check("alice's call screen: Keys while she controls",
      alice._call_overlay is not None and
      alice._call_overlay.keys_button.parent is not None)
os.environ["FEXT_REMOTE_SCREEN"] = "admin"
check("a window run as administrator in front: alice is told, under the "
      "band", settle(lambda: alice.call.rc_state["s"] == "admin", 8) and
      settle(lambda: "administrator" in
             alice._call_overlay.remote_note_words.text, 2) and
      alice._call_overlay.remote_note.opacity == 1,
      alice._call_overlay.remote_note_words.text)
os.environ["FEXT_REMOTE_SCREEN"] = "secure"
check("a Windows security screen: alice is told it cannot be used from "
      "afar", settle(lambda: "security screen" in
                     alice._call_overlay.remote_note_words.text, 8))
os.environ["FEXT_REMOTE_SCREEN"] = "ok"
check("usable again: the note now says the access ends within two weeks "
      "(its grant was for seven days)",
      settle(lambda: "ends" in alice._call_overlay.remote_note_words.text and
             "security" not in alice._call_overlay.remote_note_words.text, 8),
      alice._call_overlay.remote_note_words.text)
M.remote_access_grant(B, A, 0)
bob.call.__dict__.pop("rc_mine", None)    # read again now, not in 30 s
check("…and once it is until removed, its words go (21.1: what is left "
      "says no picture of the screen has come, as none does here)",
      settle(lambda: "ends" not in alice._call_overlay.remote_note_words.text
             and "screen" in alice._call_overlay.remote_note_words.text, 10),
      alice._call_overlay.remote_note_words.text)
alice._call_overlay.picture.frames = lambda _u, _t: tex     # one has come
alice._call_overlay.refresh_note()
check("…and with their picture shown, no note at all",
      not alice._call_overlay.remote_note_words.text and
      alice._call_overlay.remote_note.opacity == 0,
      alice._call_overlay.remote_note_words.text)
alice._call_overlay.picture.frames = alice.call_frames

print("\n19.0.1: Data saver, the keys, the programs, a restart")
alice.set_remote_saver(True)
check("Data saver on: bob's computer holds its screen to 1.5 Mbit/s",
      settle(lambda: bob.call.engine.screen_cap == M.REMOTE_SAVER_KBPS, 4))
alice.set_remote_saver(False)
check("…and off: no limit", settle(lambda: bob.call.engine.screen_cap == 0,
                                   4))

print("\n21.2: the picture's size and rate, as the side controlling asks")
engine_b = bob.call.engine
check("Auto, from a computer: up to 1440 lines asked, at the controlled "
      "computer's own rate", settle(lambda: engine_b.screen_ask == (1440, 0),
                                    6), engine_b.screen_ask)
alice.set_remote_view("remote_lines", 720)
alice.set_remote_view("remote_fps", 60)
check("720p at 60 a second chosen: bob's computer told at once",
      settle(lambda: engine_b.screen_ask == (720, 60), 4), engine_b.screen_ask)
check("...and its screen planned so, within its ceiling for them",
      settle(lambda: (engine_b._vplanned.get("s") or (0,))[::2] == (720, 60),
             6) and 0 < engine_b._vkbps["s"] <= M.screen_steps(720, 60)[0],
      (engine_b._vplanned, engine_b._vkbps))
alice.call.engine.send_rcmd({"op": "limit", "kbps": 0, "pt": 1, "h": 1000,
                             "f": "60"})
check("a size or a rate not offered is not taken: as before",
      settle(lambda: engine_b.screen_ask == (0, 0), 4), engine_b.screen_ask)
alice.set_remote_view("remote_lines", 0)
alice.set_remote_view("remote_fps", 0)
alice.set_remote_saver(True)
check("Auto with Data saver: 1080 lines, and 1.5 Mbit/s at most",
      settle(lambda: engine_b.screen_ask == (1080, 0) and
             engine_b.screen_cap == M.REMOTE_SAVER_KBPS, 4),
      (engine_b.screen_ask, engine_b.screen_cap))
alice.set_remote_saver(False)
alice.call.engine.send_rcmd({"op": "limit", "kbps": 0, "pt": 1})
check("a Ferritext before 21.2 asks neither: 1080 lines at the computer's "
      "own rate, as before", settle(lambda: engine_b.screen_ask == (0, 0), 4))
M.MenuSheet = Menu
sheet = M.RemoteKeysSheet(alice)
texts = [w.text for w in sheet.walk() if isinstance(getattr(w, "text", None),
                                                    str)]
check("Keys: Picture size and Frame rate, with Data saver",
      "Picture size" in texts and "Frame rate" in texts and
      "Data saver" in texts and
      any(t.startswith("Auto: up to 1440p") for t in texts), texts[-12:])
menus.clear()
M.choose_remote_lines(alice, lambda: None)
M.choose_remote_rate(alice, lambda: None)
check("...each a menu: Auto and the five sizes (22.0: a screen's own, up to "
      "4K), each with the most it takes while things move; Auto and three "
      "rates",
      menus == [["Auto · up to 1440p", "480p · up to 2.3 Mbit/s",
                 "720p · up to 4.3 Mbit/s", "1080p · up to 8 Mbit/s",
                 "1440p · up to 12.3 Mbit/s",
                 "Their screen's own, up to 2160p · up to 19.2 Mbit/s"],
                ["Auto · as their computer is set", "15 a second",
                 "30 a second", "60 a second"]], menus)
sheet = M.RemoteAccessSheet(bob)
texts = [w.text for w in sheet.walk() if isinstance(getattr(w, "text", None),
                                                    str)]
check("Settings › Remote access: the same, under Computers you control",
      any(t.upper() == "COMPUTERS YOU CONTROL" for t in texts) and
      "Picture size" in texts and "Frame rate" in texts, texts[:30])
M.MenuSheet = real_menu
start = len(bob_done())
alice.remote_keys(("ctrl", "shift", "escape"))
check("Task Manager's keys: each down in order, then up in reverse",
      settle(lambda: len(bob_done()) >= start + 6, 4) and
      bob_done()[start:start + 6] == [
          ("key", "ctrl", True), ("key", "shift", True),
          ("key", "escape", True), ("key", "escape", False),
          ("key", "shift", False), ("key", "ctrl", False)],
      bob_done()[start:])
check("20.0: bob's computer said how many keys it knows",
      settle(lambda: (alice.call.rc_state or {}).get("k") ==
             len(M.REMOTE_KEYS), 4), alice.call.rc_state)
start = len(bob_done())
alice.remote_keys(("ctrl", "slash"))
# 22.1: the whole chord, its keys up too, before the next step counts from
# here: build run 191 (public, 15 Dec) read this chord's late key-ups as the
# next step's, a slash that step had not sent
check("Ctrl+/ reaches it, each key down and then up",
      settle(lambda: bob_done()[start:start + 4] == [
          ("key", "ctrl", True), ("key", "slash", True),
          ("key", "slash", False), ("key", "ctrl", False)], 4),
      bob_done()[start:])
alice.call.rc_state = dict(alice.call.rc_state, k=M.REMOTE_KEYS_19)
start = len(bob_done())
alice.remote_keys(("ctrl", "slash"))
alice.remote_keys(("f5",))
check("a computer that knows only 19.0's keys is sent none beyond them "
      "(a packet with one would be refused whole), and the others still "
      "arrive", settle(lambda: ("key", "f5", False) in bob_done()[start:], 4)
      and not any(e[:2] == ("key", "slash") for e in bob_done()[start:]),
      bob_done()[start:])
M._REMOTE_TEST_PROGRAMS[:] = [
    {"w": 100 + n, "p": 10 + n, "t": f"Window {n}", "x": f"app{n}.exe",
     "a": n == 2, "h": n == 3} for n in range(8)]
shown = []
real_show = M.RemoteProgramsSheet.show
M.RemoteProgramsSheet.show = classmethod(
    lambda cls, app, programs: shown.append(programs))
alice.remote_programs()
check("Programs: bob's computer's windows, in two parts put together",
      settle(lambda: shown, 4) and [p["t"] for p in shown[-1]] ==
      [f"Window {n}" for n in range(8)] and shown[-1][2]["a"] and
      shown[-1][3]["h"], shown[-1:])
said = []
alice._set_status = lambda text, *a, **k: said.append(text)
alice.remote_ask({"op": "end", "w": 103, "p": 13})
check("one not answering ended, and the list asked for again",
      settle(lambda: len(shown) >= 2, 5) and
      103 not in [p["w"] for p in shown[-1]] and
      any("close" in t.lower() for t in said), (said, shown[-1:]))
alice.remote_ask({"op": "end", "w": 102, "p": 12})
check("one run as administrator: not closed, and why",
      settle(lambda: any("administrator" in t for t in said), 4) and
      102 in [p["w"] for p in M._REMOTE_TEST_PROGRAMS], said)

print("\n21.0 (NEXT29): End it, the clipboard either way, their log")
M._REMOTE_TEST_PROGRAMS.append({"w": 200, "p": 50, "t": "Frozen",
                                "x": "frozen.exe", "a": False, "h": True})
M._REMOTE_TEST_HUNG.update(w=200, p=50, x="frozen.exe")
os.environ["FEXT_REMOTE_SCREEN"] = "hung"
note = alice._call_overlay
check("a program that does not answer in front: said by name (not 'run as "
      "administrator'), with End it beside the words",
      settle(lambda: "frozen.exe does not answer" in
             note.remote_note_words.text, 8) and
      note.remote_note_end.opacity == 1 and not note.remote_note_end.disabled,
      note.remote_note_words.text)
band, end, words = note.remote_note, note.remote_note_end, \
    note.remote_note_words
words.text = "frozen.exe does not answer."    # one line, as on a computer
words.texture_update()
check("…the note's band as tall as End it, however short its words (on a "
      "computer, one line: End it stood out above and below it)",
      band.height >= end.height + M.dp(16) - 0.5,
      (band.height, end.height, words.height))
note._end_hung()
check("…End it ends it there, as Keys › Programs does",
      settle(lambda: 200 not in [p["w"] for p in M._REMOTE_TEST_PROGRAMS], 5),
      M._REMOTE_TEST_PROGRAMS)
M._REMOTE_TEST_HUNG.clear()
os.environ["FEXT_REMOTE_SCREEN"] = "ok"
check("…and once it is gone, the note and its button go too",
      settle(lambda: note.remote_note_end.opacity == 0, 8))
check("bob's computer kept it in its log: the screen's state, and what "
      "was ended", any("frozen.exe does not answer" in line
                       for line in M.remote_log_lines()) and
      any("ended a program" in line for line in M.remote_log_lines()),
      M.remote_log_lines()[-6:])


class FakeClipboard:
    """One clipboard for both sides (one process): what each side put in
    it, in order."""
    held, put = "", []

    @classmethod
    def copy(cls, text):
        cls.put.append(text)
        cls.held = text

    @classmethod
    def paste(cls):
        return cls.held


real_clipboard, M.Clipboard = M.Clipboard, FakeClipboard
FakeClipboard.held = "def f():\n    return '中文 ünïcode' * 3\n" + "x" * 2500
mine = FakeClipboard.held
alice.remote_clip_send()
check("Send my clipboard: alice's text, long and not only ASCII, in bob's "
      "computer's clipboard, whole (in pieces that each fit a word)",
      settle(lambda: FakeClipboard.put and FakeClipboard.put[-1] == mine and
             any("clipboard is on" in s for s in said), 6) and
      len(M.rcmd_text_parts(mine)) > 1, (len(FakeClipboard.put), said[-2:]))
FakeClipboard.held, FakeClipboard.put = "their words", []
alice.remote_clip_get()
check("Get theirs: bob's computer's clipboard, copied on alice's side",
      settle(lambda: FakeClipboard.put == ["their words"] and
             any("copied here" in s for s in said), 6),
      (FakeClipboard.put, said[-2:]))
M.Clipboard = real_clipboard
check("…both kept in bob's computer's log, by how long, never the words",
      any("put text in this computer's clipboard" in line
          for line in M.remote_log_lines()) and
      not any("their words" in line or "中文" in line
              for line in M.remote_log_lines()))
logs = []


class LogSheet:
    def __init__(self, _app, lines, name=None):
        logs.append((lines, name))

    def open(self):
        pass


real_log_sheet, M.RemoteLogSheet = M.RemoteLogSheet, LogSheet
alice.remote_log_ask()
check("What went wrong there: bob's computer's log, asked from afar, "
      "shown with its name",
      settle(lambda: logs, 5) and
      any("began a session" in line for line in logs[-1][0]) and
      logs[-1][1], logs[-1:])
M.RemoteLogSheet = real_log_sheet
before = len(M._REMOTE_TEST_RESTARTS)
waiting = alice.call.rc_waiting
alice.remote_ask({"op": "restart"})
check("Restart: bob's computer restarts, says who asked, and alice waits "
      "for it", settle(lambda: alice.call.restarting, 4) and
      len(M._REMOTE_TEST_RESTARTS) == before + 1 and
      "alice" in M._REMOTE_TEST_RESTARTS[-1] and
      M.load_prefs()["remote_restart"]["by"] == A and not waiting)
restarted = alice.call
bob.end_call()                      # it goes down
check("its call ends: alice keeps placing it, for longer, and says why",
      settle(lambda: alice.__dict__.get("_remote_retry") is not None, 4) and
      alice.__dict__["_remote_retry"]["restart"] and
      alice.__dict__["_remote_retry"]["to"] == here and
      any("restart and sign in" in t for t in said), said[-3:])
check("…and is controlling again once it answers",
      settle(lambda: alice.call is not restarted and alice.controlling(), 10)
      and alice.call.session.remote_to == here)
took = M.remote_restart_back(M.load_prefs()["remote_restart"]["at"] + 95)
check("its next start says how long it took, for Remote access",
      took is not None and abs(took - 95) < 1 and
      M.load_prefs()["remote_back"]["took"] == took and
      M.load_prefs().get("remote_restart") is None)
del alice._set_status
M.RemoteProgramsSheet.show = real_show
alice.end_call()
settle(lambda: bob.call is None or bob.call.ended, 4)
settle(lambda: False, 1.6)

print("\n22.0 (O): a session says what happened to it, on both sides")


class SentScreen:
    """Bob's screen as its coder says it codes it (no capture here)."""
    error, codec, plan = "", "h264", []

    def sent(self):
        return 2560, 1440, 30

    def set_plan(self, *_a):
        pass

    def ask_key(self, *_a):
        pass

    def preview(self, _box):
        return None

    def close(self):
        pass


def logged(words):
    return [line for line in M.remote_log_lines() if words in line]


real_wait, M.REMOTE_NO_PICTURE = M.REMOTE_NO_PICTURE, 2.0   # (12 s in use)
M.remote_log_clear()
settle(lambda: alice.call is None or alice.call.ended, 3)
alice.call = None
alice.connect_remote(B)
check("a session: an account on each side, from control's beginning",
      settle(lambda: alice.call is not None and bob.call is not None and
             "there" in alice.call.rc_accounts and
             "here" in bob.call.rc_accounts, 8),
      (alice.call and alice.call.rc_accounts,
       bob.call and bob.call.rc_accounts))
said = settle(lambda: logged("No picture after"), 6)
settle(lambda: False, 1.2)                     # (a tick more: not again)
check("no picture of bob's screen two seconds into control (twelve in "
      "use): alice's log says so, once: nothing of it heard, his screen "
      "usable, the way", said and len(logged("No picture after")) == 1 and
      "nothing of it heard" in logged("No picture after")[0] and
      "the screen: usable" in logged("No picture after")[0] and
      "Through the relay" in logged("No picture after")[0],
      M.remote_log_lines())
video_b, engine_b = bob.call_video(create=False), bob.call.engine
sender_b = types.SimpleNamespace(pictures=75, stop=lambda: None)
video_b.coders["s"], video_b.senders["s"] = SentScreen(), sender_b
with engine_b._vlock:
    engine_b._vbytes["s"] += 250_000             # its screen goes out
check("bob's screen goes out: his log says when, its size, rate, codec and "
      "ceiling, and the way, once",
      settle(lambda: logged("The first picture went out"), 4) and
      len(logged("The first picture went out")) == 1 and
      "2560x1440, 30 a second, H.264, up to " in
      logged("The first picture went out")[0] and
      "Through the relay" in logged("The first picture went out")[0],
      M.remote_log_lines())
check("…and his state word tells alice what his screen sends",
      settle(lambda: ((alice.call.rc_state or {}).get("pic") or {}).get("w")
             == 2560, 4) and alice.call.rc_state["pic"]["c"] == "h264" and
      alice.call.rc_state["pic"]["top"] > 0, alice.call.rc_state)
alice._call_frames[(B, "s")] = M.Texture.create(size=(64, 36))  # drawn
check("his screen drawn on alice's side: her log says after how long, and "
      "what it is as he said, once",
      settle(lambda: logged("The first picture came"), 4) and
      len(logged("The first picture came")) == 1 and
      "2560x1440, 30 a second, H.264, up to " in
      logged("The first picture came")[0], M.remote_log_lines())
keys_sheet = M.RemoteKeysSheet(alice)
keys_sheet.open()
row = keys_sheet.connection
check("Keys › Connection: the way and its round trip, his screen as it is "
      "sent, kbit/s", row.hint is not None and
      row.hint.text.startswith("Through the relay") and
      "2560x1440, 30 a second" in row.hint.text and
      "kbit/s" in row.hint.text, row.hint and row.hint.text)
engine_a = alice.call.engine
counts = engine_a.video.pieces(engine_a.video_who)
counts.known, counts.asked = counts.known + 4000, counts.asked + 12
check("…said again each second while Keys is open: pieces asked again "
      "show as they come", settle(lambda: "0.3% of pieces asked again" in
                                   row.hint.text, 4), row.hint.text)
# 22.1 (BW35): bob's engine says the relay's limit holds his screen back
# (test_video.py holds when it does)
engine_b.account = lambda real=engine_b.account: dict(real(), held="relay")
check("22.1: bob's screen held back by the relay's limit: his state word "
      "says so, alice's Keys › Connection says it after his kbit/s, and "
      "each side's log once (this relay states no kbit/s: no limits named)",
      settle(lambda: "by the relay's limit" in row.hint.text and
             len(logged("The picture is held at")) == 2, 6) and
      alice.call.rc_state["pic"].get("by") == "relay" and
      all(line.endswith("by the relay's limit")
          for line in logged("The picture is held at")),
      (row.hint.text, logged("The picture is held at")))
del engine_b.account
check("…no longer once his word does not say it; the line not said again",
      settle(lambda: "held at" not in row.hint.text, 6) and
      len(logged("The picture is held at")) == 2, row.hint.text)
engine_a.video.pictures += 40
real_clipboard, M.Clipboard = M.Clipboard, FakeClipboard
FakeClipboard.held, FakeClipboard.put = "", []
copy = next(w for w in row.walk(restrict=True) if isinstance(w, M.Btn))
copy.dispatch("on_release")
copied = FakeClipboard.held
M.Clipboard = real_clipboard
private = ["alice", "bob", A, B, "Home PC", here, "127.0.0.1",
           alice.keys.public_key_hex, bob.keys.public_key_hex,
           alice.call.pub, alice.call.their_key, alice.call.id,
           alice.call.tag] + M.local_ipv4s()
check("Copy details: the session's lines and counts on the clipboard",
      copied.startswith(f"Ferritext {M.APP_VERSION}: a session control") and
      all(words in copied for words in (
          "No picture after ", "The first picture came", "Now: Through "
          "the relay", "0.3% of pieces asked again", "the screen: usable",
          "Since it began: 40 pictures came; 4000 pieces heard, 12 asked "
          "again")), copied)
check("…and no name, address, key or network address in them",
      not [p for p in private if p and p in copied],
      [p for p in private if p and p in copied])
check("…and the line of the relay's limit holding his picture back (22.1)",
      "The picture is held at" in copied, copied)
keys_sheet.dismiss()
alice.release_control()
check("alice releases: each side's log says how the session went, once: "
      "bob's the pictures he sent, alice's those that came",
      settle(lambda: not bob.call.lets and logged("75 pictures sent") and
             logged("40 pictures came"), 4) and
      len(logged("The session lasted")) == 2 and
      "0.3% of pieces asked again" in logged("40 pictures came")[0] and
      "kbit/s on average" in logged("75 pictures sent")[0],
      M.remote_log_lines())
kept = M.remote_sessions()[0]
check("…bob's line kept with the session in his list, and shown there",
      logged("75 pictures sent")[0].endswith(kept.get("summary") or "-") and
      any(kept["summary"] in (getattr(w, "text", None) or "")
          for w in M.RemoteAccessSheet(bob).walk()), kept)
M.REMOTE_NO_PICTURE = real_wait
alice.end_call()
settle(lambda: bob.call is None or bob.call.ended, 4)
settle(lambda: False, 1.6)

print("\n19.0.1: another computer named, the app lock, the checklist")
fake = "1" * 16
M.remote_computer_seen(A, B, fake, "Office PC", now=time.time() + 5)
opened = []
real_pick = M.RemoteComputersSheet
M.RemoteComputersSheet = lambda app, peer, known: types.SimpleNamespace(
    open=lambda: opened.append([c["n"] for c in known]))
check("two computers known: alice is asked which",
      alice.connect_remote(B) is False and
      opened == [["Office PC", "Home PC"]], opened)
M.RemoteComputersSheet = real_pick
alice.connect_remote(B, to=fake, chosen=True)
settle(lambda: False, 1.5)
check("one named that is not bob's: bob's computer sets the offer aside",
      bob.call is None or bob.call.ended)
alice.end_call()
settle(lambda: not mail.mail)
settle(lambda: False, 1.0)
M.AppLock.turn_on("4321", 0)
alice.call = None
alice.connect_remote(B, to=here, chosen=True)
check("the app lock on: a session from afar finds Ferritext locked",
      settle(lambda: bob.call is not None and bob.call.lets, 6) and
      bob.locked, (bob.call and bob.call.lets, bob.locked))
M.AppLock.turn_off()
bob.unlocked()
alice.end_call()
settle(lambda: bob.call is None or bob.call.ended, 4)
rows = {key: (ok, words) for key, ok, _t, words in M.remote_checklist()}
check("Before you leave: what it takes, read from the computer",
      {"start", "keepup", "signin", "power", "tried", "back"} <= set(rows)
      and rows["tried"][0] is True and rows["back"][0] is True and
      "1 min 35 s" in rows["back"][1] and rows["power"][0] is None, rows)


class Reg:
    """winreg's calls the readers make, over a dict of keys."""
    HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER = "HKLM", "HKCU"

    def __init__(self, keys):
        self.keys = keys

    def OpenKey(self, root, path):
        if (root, path) not in self.keys:
            raise OSError(path)
        return Key(self.keys[(root, path)])

    @staticmethod
    def QueryValueEx(key, name):
        if name not in key:
            raise OSError(name)
        return key[name], 1


class Key(dict):
    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


WINLOGON = (r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon")
os.environ["USERNAME"] = "Bob"
check("Windows signs in by itself: netplwiz's setting for this person, or "
      "not", M.windows_signs_in_by_itself(Reg({("HKLM", WINLOGON): {
          "AutoAdminLogon": "1", "DefaultUserName": "bob"}})) is True and
      M.windows_signs_in_by_itself(Reg({("HKLM", WINLOGON): {
          "AutoAdminLogon": "1", "DefaultUserName": "someone"}})) is False
      and M.windows_signs_in_by_itself(Reg({("HKLM", WINLOGON): {
          "AutoAdminLogon": "0"}})) is False and
      M.windows_signs_in_by_itself(Reg({})) is False)
DESK = r"Control Panel\Desktop"
POLICY = r"Software\Policies\Microsoft\Windows\Control Panel\Desktop"
check("the screen saver that asks for sign-in, its minutes; a policy's word "
      "first; Dynamic lock; nothing",
      M.windows_screen_locks_itself(Reg({("HKCU", DESK): {
          "ScreenSaveActive": "1", "ScreenSaverIsSecure": "1",
          "ScreenSaveTimeOut": "600"}})) == 10 and
      M.windows_screen_locks_itself(Reg({("HKCU", DESK): {
          "ScreenSaveActive": "1", "ScreenSaverIsSecure": "1",
          "ScreenSaveTimeOut": "600"}, ("HKCU", POLICY): {
          "ScreenSaveActive": "0"}})) == 0 and
      M.windows_screen_locks_itself(Reg({("HKCU", (
          r"Software\Microsoft\Windows NT\CurrentVersion\Winlogon")): {
          "EnableGoodbye": 1}})) == -1 and
      M.windows_screen_locks_itself(Reg({})) == 0)

print("\n19.0.1: reminders before an access ends; what is read off the wire")
M.save_pref("remote_reminded", None)
M.remote_computer_seen(A, B, here, "Home PC", until=time.time() + 3 * 86400)
check("an access ending in three days: said once in the chat",
      alice.remote_reminders() == 1 and alice.remote_reminders() == 0 and
      any("ends" in (m.get("body") or "") and "Home PC" in m["body"]
          for m in alice.store.messages_for(B)))
check("…and again on its last day",
      alice.remote_reminders(time.time() + 2.5 * 86400) == 1 and
      alice.remote_reminders(time.time() + 2.6 * 86400) == 0)
state = M.sanitize_remote_state({"op": "state", "s": "evil", "n": "x" * 99,
                                 "dev": "zz", "u": True, "si": "yes",
                                 "cu": "torn", "pic": {"w": 1, "c": "vp9"}})
check("a computer's state, every field checked (one that does not say "
      "how many keys it knows knows 19.0's)",
      state == {"s": "ok", "n": "x" * 40, "dev": None, "u": None,
                "si": None, "k": M.REMOTE_KEYS_19, "sv": False,
                "pt": False, "cu": None, "hp": None, "pic": None} and
      M.sanitize_remote_state({"k": 81})["k"] == 81 and
      M.sanitize_remote_state({"k": 5})["k"] == M.REMOTE_KEYS_19, state)
check("a list of programs, every field checked, 30 at the most",
      len(M.sanitize_programs([{"w": 1, "p": 2, "t": "t", "x": "x"}] * 40))
      == 30 and M.sanitize_programs([{"w": "1", "p": 2}, None, 3]) == [])
check("a word too long, not JSON, or without a short op: refused",
      M.parse_rcmd(b"{}" + b" " * M.RCMD_BYTES) is None and
      M.parse_rcmd(b"\xff") is None and
      M.parse_rcmd(b'{"op": "' + b"x" * 20 + b'"}') is None and
      M.parse_rcmd(b'{"op": "list", "n": 1}') == {"op": "list", "n": 1})
check("a word only in its own role: a computer not let in does nothing it "
      "is asked", bob._remote_cmd(types.SimpleNamespace(
          lets=False, asks=False, engine=None), {"op": "restart", "n": 9})
      is None and len(M._REMOTE_TEST_RESTARTS) == before + 1)

print("\n19.0.1: one Ferritext at a time, and the watcher (keep running)")
base = tempfile.mkdtemp(prefix="fext-guard-")
first = M.hold_lock(Path(base) / "instance.lock")
check("one Ferritext holds its data folder; a second is refused",
      first is not None and M.hold_lock(Path(base) / "instance.lock") is None)
first.close()
check("…and it is free again once the first has gone",
      M.hold_lock(Path(base) / "instance.lock") is not None)
fake_app = Path(base) / "fake_app.py"
fake_app.write_text(
    "import json, os, sys, time\n"
    "base = sys.argv[1]\n"
    "mode = open(os.path.join(base, 'mode')).read().strip()\n"
    "open(os.path.join(base, 'starts'), 'a').write(f'{os.getpid()}\\n')\n"
    "json.dump({'pid': os.getpid(), 'cmd': [sys.executable, __file__, base],"
    " 'quit': False}, open(os.path.join(base, 'keepup.json'), 'w'))\n"
    "end = time.time() + 40\n"
    "while time.time() < end:\n"
    "    if mode == 'crash':\n"
    "        sys.exit(3)\n"
    "    if mode == 'beat':\n"
    "        open(os.path.join(base, 'keepup.beat'), 'w').write('1')\n"
    "    time.sleep(0.2)\n")
GUARD_ENV = dict(os.environ, FEXT_GUARD_QUICK="0.2,1.5,0.6,0.4,0.4,0.4")


def guard_dir(mode):
    folder = Path(tempfile.mkdtemp(prefix="fext-guard-"))
    (folder / "mode").write_text(mode)
    return folder


def starts(folder):
    try:
        return [int(n) for n in (folder / "starts").read_text().split()]
    except OSError:
        return []


def keepup_pid(folder):
    """The process keepup.json names, as the stand-in wrote it."""
    try:
        return json.loads((folder / "keepup.json").read_text()).get("pid")
    except (OSError, ValueError):
        return None


def stop(process):
    """A process of this test's, ended if it still runs, whatever a check
    said: a watcher left running starts its stand-in again and again under
    every suite after this one (Devices run 53: two, left by a failed check,
    slowed Windows' video messages until the job ended)."""
    if process.poll() is None:
        process.kill()
        process.wait()


def watcher(folder):
    return subprocess.Popen([sys.executable, sys.argv[1] if len(sys.argv)
                               > 1 else "main.py", M.GUARD_FLAG, str(folder)],
                              env=GUARD_ENV)


folder = guard_dir("crash")
(folder / "keepup.json").write_text(json.dumps({
    "pid": 999999, "cmd": [sys.executable, str(fake_app), str(folder)],
    "quit": False}))
guard = watcher(folder)
check("Ferritext gone without being closed (a crash): the watcher starts "
      "it again, and again", wait_until(lambda: len(starts(folder)) >= 2, 15),
      starts(folder))
second = watcher(folder)
check("a second watcher for the same folder ends at once",
      wait_until(lambda: second.poll() is not None, 10))
stop(second)
stop(guard)                     # the crash loop's watcher, done with
# Its person closes a Ferritext that runs: it says so in keepup.json, then
# ends. (Said to the crash loop above, a start of it could write keepup.json
# again just after, and the watcher never read the close: Devices run 53.)
folder = guard_dir("beat")
app = subprocess.Popen([sys.executable, str(fake_app), str(folder)])
wait_until(lambda: starts(folder) and keepup_pid(folder) == starts(folder)[0],
           10)
guard = watcher(folder)
wait_until(lambda: False, 1)                    # it looks, and leaves it be
before = starts(folder)
state = json.loads((folder / "keepup.json").read_text())
(folder / "keepup.json").write_text(json.dumps(dict(state, quit=True)))
for pid in before:
    try:
        os.kill(pid, 9)
    except OSError:
        pass
app.kill()
app.wait()
ended = wait_until(lambda: guard.poll() is not None, 10)
wait_until(lambda: False, 1)            # anything it started would be here
check("closed by its person: the watcher ends, and starts nothing more",
      ended and starts(folder) == before, starts(folder))
stop(guard)
folder = guard_dir("hang")
hung = subprocess.Popen([sys.executable, str(fake_app), str(folder)])
wait_until(lambda: starts(folder), 5)
(folder / "keepup.beat").write_text("1")          # its last beat, long ago
os.utime(folder / "keepup.beat", (time.time() - 100, time.time() - 100))
guard = watcher(folder)
check("Ferritext that stops answering (no beat): ended, then started again",
      wait_until(lambda: len(starts(folder)) >= 2, 20) and
      wait_until(lambda: hung.poll() is not None, 5), starts(folder))
(folder / "mode").write_text("beat")
count = len(starts(folder))
wait_until(lambda: False, 3)
check("one that answers is left alone",
      len(starts(folder)) <= count + 1 and guard.poll() is None,
      starts(folder))
data = json.loads((folder / "keepup.json").read_text())
(folder / "keepup.json").write_text(json.dumps(dict(data, quit=True)))
wait_until(lambda: guard.poll() is not None, 10)
stop(guard)
stop(hung)
for pid in starts(folder):
    try:
        os.kill(pid, 9)
    except OSError:
        pass
if os.name == "nt":
    # A one-file EXE runs an unpacked copy of itself, under the name it was
    # built with: a download renamed "… (1).exe" is known by that copy.
    M.guard_tell([r"C:\Downloads\Ferritext-19.0.1-windows (1).exe"], True)
    told = json.loads((M.DATA_DIR / "keepup.json").read_text("utf-8"))
    mine = M._process_image(os.getpid()) or ""
    check("Windows: keepup.json names the program file Ferritext runs, so "
          "that a renamed download is still known to the watcher",
          mine and told.get("image", "").lower() == mine.lower() and
          M._guard_alive(os.getpid(), told["cmd"], told["image"]), told)

# ---- the computer's own injector ------------------------------------------------------
os.environ.pop("FEXT_REMOTE_TEST", None)
print("\n21.1 (CURSOR30): Windows' pointer read (a stand-in user32)")


class PointerUser32:
    """GetCursorInfo, LoadCursorW and GetSystemMetrics for a desktop of
    two screens side by side (3840x1080 from x = -1920)."""

    def __init__(self):
        self.LoadCursorW = lambda _inst, number: 0x10000 + number
        self.shown, self.cursor, self.at = True, 0x10000 + 32513, (0, 539)

    def GetCursorInfo(self, ref):
        info = ref._obj
        info.flags = 1 if self.shown else 0
        info.hCursor = self.cursor
        info.ptScreenPos.x, info.ptScreenPos.y = self.at
        return 1

    def GetSystemMetrics(self, index):
        return {76: -1920, 77: 0, 78: 3840, 79: 1080}[index]


fake = PointerUser32()
M._WIN_POINTER.clear()
got = M.windows_pointer_now(fake)
check("an I-beam in the middle of a two-screen desktop: its name, and "
      "shares of the whole desktop as the injector counts them",
      got == ("ibeam", 32776, 32737), got)
fake.cursor, fake.at = 0x777, (1919, 1079)
got = M.windows_pointer_now(fake)
check("…a program's own pointer is an arrow; the far corner is 65535",
      got == ("arrow", 65535, 65535), got)
fake.shown = False
check("…hidden: \"none\"", M.windows_pointer_now(fake)[0] == "none")
M._WIN_POINTER.clear()
print("\n20.0: Windows' keys carry their scan codes (a stand-in user32)")

class User32:
    """SendInput and MapVirtualKeyW, kept: (virtual key, scan code,
    flags) of each key event sent."""
    SCANS = {0x0D: 0x1C, 0x24: 0x47, 0xA2: 0x1D, 0xBF: 0x35}

    def __init__(self):
        self.sent = []

    def MapVirtualKeyW(self, vk, kind):
        return self.SCANS.get(vk, 0) if kind == 0 else 0

    def SendInput(self, count, array, _size):
        self.sent += [(array[i].u.ki.wVk, array[i].u.ki.wScan,
                       array[i].u.ki.dwFlags) for i in range(count)]
        return count

fake = User32()
windows = M.WindowsInjector(fake)
windows.key("enter", True)
windows.key("home", False)
windows.key("ctrl", True)
windows.key("slash", True)
check("a named key goes with its scan code and its virtual key: a "
      "program reading either takes it (programs on SDL, games and "
      "virtual machines read the scan code, and took no key)",
      fake.sent == [(0x0D, 0x1C, 0), (0x24, 0x47, 0x0001 | 0x0002),
                    (0xA2, 0x1D, 0), (0xBF, 0x35, 0)], fake.sent)
del fake.sent[:]
windows.text("a\u20ac")
check("typed text stays Unicode presses, whatever the two keyboards",
      fake.sent == [(0, 0x61, 4), (0, 0x61, 6), (0, 0x20AC, 4),
                    (0, 0x20AC, 6)], fake.sent)

class Picture:
    """Their picture, for 21.2's keys below: the window's right two thirds."""
    on_drawn = None

    def rect(self):
        return (M.Window.width / 3, 0, M.Window.width * 2 / 3, M.Window.height)

    def unzoom(self):
        pass


if sys.platform.startswith("linux") and os.environ.get("DISPLAY") and \
        ctypes.util.find_library("Xtst"):
    print("\nX11: the pointer, a button, a key and typed text (Xvfb)")
    from kivy.core.window import Window
    from kivy.uix.textinput import TextInput
    x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + \
        [ctypes.POINTER(ctypes.c_ulong)] * 2 + \
        [ctypes.POINTER(ctypes.c_int)] * 4 + [ctypes.POINTER(ctypes.c_uint)]
    x11.XGetKeyboardMapping.restype = ctypes.POINTER(ctypes.c_ulong)
    x11.XGetKeyboardMapping.argtypes = [ctypes.c_void_p, ctypes.c_ubyte,
                                        ctypes.c_int,
                                        ctypes.POINTER(ctypes.c_int)]
    x11.XFree.argtypes = [ctypes.c_void_p]
    x11.XDisplayWidth.argtypes = x11.XDisplayHeight.argtypes = \
        [ctypes.c_void_p, ctypes.c_int]
    dpy = x11.XOpenDisplay(None)
    root = x11.XDefaultRootWindow(dpy)
    width, height = x11.XDisplayWidth(dpy, 0), x11.XDisplayHeight(dpy, 0)

    def pointer():
        r, c = ctypes.c_ulong(), ctypes.c_ulong()
        at = [ctypes.c_int() for _ in range(4)]
        mask = ctypes.c_uint()
        x11.XQueryPointer(dpy, root, ctypes.byref(r), ctypes.byref(c),
                          *(ctypes.byref(v) for v in at), ctypes.byref(mask))
        return at[0].value, at[1].value, mask.value

    real = M.X11Injector()
    check("the computer's own way in is X11's here",
          isinstance(M.remote_injector(), M.X11Injector))
    # The server takes the injector's requests on their own connection:
    # what this one reads back may come a moment before them.
    real.move(0, 0)
    wait_until(lambda: pointer()[:2] == (0, 0), 1)
    corner = pointer()
    real.move(65535, 65535)
    wait_until(lambda: pointer()[:2] == (width - 1, height - 1), 1)
    far = pointer()
    check("the pointer to either corner of the whole screen",
          corner[:2] == (0, 0) and far[:2] == (width - 1, height - 1),
          (corner, far, width, height))
    real.button(1, True, 32768, 32768)
    held = wait_until(lambda: pointer()[2] & 256, 1)
    pressed = pointer()
    real.button(1, False, 32768, 32768)
    check("the left button held, then let go",
          held and wait_until(lambda: not pointer()[2] & 256, 1) and
          abs(pressed[0] - (width - 1) / 2) <= 1, (pressed, pointer()))
    real.key("shift", True)
    shifted = wait_until(lambda: pointer()[2] & 1, 1)
    real.key("shift", False)
    check("Shift held, then let go", shifted and
          wait_until(lambda: not pointer()[2] & 1, 1))
    clicks = []
    Window.bind(on_mouse_down=lambda _w, x, y, b, _m: clicks.append(
        ("down", round(x), round(y), b)), on_mouse_up=lambda _w, x, y, b,
        _m: clicks.append(("up", round(x), round(y), b)))

    def tick():
        Clock.tick()
        Window.mainloop()               # the window's own events, read

    def share(x, y):
        """A point of the window as a share of the whole screen."""
        return (round((Window.left + x) * 65535 / (width - 1)),
                round((Window.top + y) * 65535 / (height - 1)))
    for _ in range(10):
        tick()
    real.button(1, True, *share(100, 50))
    real.button(1, False, *share(100, 50))
    wait_until(lambda: len(clicks) >= 2, 3, tick=tick)
    check("a click arrives in a window, where it was aimed",
          clicks[:2] == [("down", 100, 50, "left"), ("up", 100, 50, "left")],
          clicks)
    field = TextInput(size_hint=(None, None), size=Window.size)
    Window.add_widget(field)
    field.focus = True
    typed = "Hello, World! ö中ö文中"
    real.move(*share(30, 30))
    for _ in range(5):
        tick()
    real.text(typed)
    wait_until(lambda: field.text == typed, 3, tick=tick)
    check("typed text arrives in a window: capitals, signs, and letters the "
          "layout lacks, each on a spare key of its own",
          field.text == typed and len(set(real._mapped.values())) == 3,
          (field.text, real._mapped))
    spares = list(real._mapped.values())
    real.close()
    per = ctypes.c_int()

    def first_sym(code):
        syms = x11.XGetKeyboardMapping(dpy, code, 1, ctypes.byref(per))
        try:
            return syms[0]
        finally:
            x11.XFree(syms)
    check("closed: the spare keys put back as no key",
          spares and all(first_sym(code) == 0 for code in spares))
    Window.remove_widget(field)

    print("\n21.2: a controller's keys, pressed for real over their picture")
    # The owner (27 Nov): a computer controlling another typed nothing
    # there. Kivy hears what keys type only while something holds the
    # window's keyboard, and a text field here let go of it as it lost
    # focus; RemoteSurface now holds it while the pointer is over their
    # picture. Real presses (XTEST) into this window, through Kivy's own
    # events, to the events sent.
    sent = []
    surface = M.RemoteSurface(Picture(), lambda kind, fields: sent.append(
        (time.monotonic(), kind, tuple(fields))), size=Window.size)
    local = TextInput(size_hint=(None, None), size=(200, 60), pos=(10, 10))
    Window.add_widget(local)
    Window.add_widget(surface)
    keys = M.X11Injector()

    def settle(frames=4):
        for _ in range(frames):
            tick()

    def point(x):
        """The pointer to x across the window, moved so it is heard."""
        keys.move(*share(x + 4, Window.height // 2))
        settle(2)
        keys.move(*share(x, Window.height // 2))
        settle(3)

    def text_sent():
        return "".join(f[0] for _t, kind, f in sent if kind == TEXT)

    def keys_sent():
        return [(M.REMOTE_KEYS[f[0]], f[1]) for _t, kind, f in sent
                if kind == KEY]

    local.focus = True                # a field used here, as before a session
    settle()
    keys.text("hi")
    wait_until(lambda: local.text == "hi", 3, tick=tick)
    local.focus = False
    settle()
    surface.start()
    point(Window.width * 2 // 3)
    line = "Hello, World! 1+1=2 ~|\\ <x> é你"
    keys.text(line)
    wait_until(lambda: text_sent() == line, 5, tick=tick)
    check("after a text field here had focus, what is typed over their "
          "picture goes to them: capitals, digits, signs, letters the layout "
          "lacks", text_sent() == line and local.text == "hi",
          (text_sent(), local.text))
    check("…capitals with Shift held there and let go",
          ("shift", 1) in keys_sent() and keys_sent()[-1] == ("shift", 0),
          keys_sent()[:6])
    sent.clear()
    named = ("enter", "backspace", "tab", "escape", "left", "up", "home",
             "end", "delete", "pagedown", "f5")
    for name in named:
        keys.key(name, True)
        keys.key(name, False)
    wait_until(lambda: len(keys_sent()) == 2 * len(named), 3, tick=tick)
    check("the keys of moving about and editing, each down and up, in order",
          keys_sent() == [(n, d) for n in named for d in (1, 0)] and
          not text_sent(), (keys_sent(), text_sent()))
    sent.clear()
    keys.key("ctrl", True)
    keys.key("c", True)
    keys.key("c", False)
    keys.key("ctrl", False)
    wait_until(lambda: len(keys_sent()) == 4, 3, tick=tick)
    check("Ctrl+C goes as the shortcut's keys, not as typed text",
          keys_sent() == [("ctrl", 1), ("c", 1), ("c", 0), ("ctrl", 0)] and
          not text_sent(), (keys_sent(), text_sent()))
    sent.clear()
    local.focus = True                # a field here takes the keyboard and
    settle()                          # lets it go; the pointer stays over
    local.focus = False
    settle()
    keys.text("qw")
    wait_until(lambda: text_sent() == "qw", 3, tick=tick)
    check("a field here took the keyboard and let it go, the pointer still "
          "over their picture: the keyboard is held again, and what is typed "
          "goes to them", text_sent() == "qw" and not keys_sent(),
          (keys_sent(), text_sent()))
    sent.clear()
    point(Window.width // 6)
    keys.text("zz")
    keys.key("enter", True)
    keys.key("enter", False)
    settle(10)
    check("off their picture, the keys are this app's: none go to them",
          not [e for e in sent if e[1] in (KEY, TEXT)], sent)
    point(Window.width * 2 // 3)
    waits = []
    for n in range(40):               # at moments the frames do not know
        sent.clear()
        time.sleep((n * 7 % 17) / 1000)
        began = time.monotonic()
        keys.text("abcdefghij"[n % 10])
        wait_until(lambda: text_sent(), 2, tick=tick)
        if sent:
            waits.append((sent[0][0] - began) * 1000)
    waits.sort()
    middle = waits[len(waits) // 2] if waits else None
    slowest = waits[int(len(waits) * .95)] if waits else None
    print(f"  a key pressed to its event sent: median {middle:.1f} ms, "
          f"95% {slowest:.1f} ms ({len(waits)} keys; the wait is the next "
          "of 60 frames a second)" if waits else "  no key timed")
    check("each key goes within a few frames of its press",
          len(waits) == 40 and slowest < 100, waits[-3:])
    surface.stop()
    settle()
    local.focus = True
    settle()
    keys.text("ok")
    wait_until(lambda: local.text.endswith("ok"), 3, tick=tick)
    check("control ended: this app's own field takes typing again",
          local.text.endswith("ok"), local.text)
    keys.close()
    Window.remove_widget(surface)
    Window.remove_widget(local)
elif sys.platform == "win32":
    print("\nWindows: the cursor moved and read back (SendInput)")
    user32 = ctypes.windll.user32

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    real = M.WindowsInjector()
    check("the computer's own way in is Windows' here",
          isinstance(M.remote_injector(), M.WindowsInjector))
    left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    wide, high = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    real.move(0, 0)
    time.sleep(0.2)
    got = POINT()
    user32.GetCursorPos(ctypes.byref(got))
    real.move(32768, 32768)
    time.sleep(0.2)
    mid = POINT()
    user32.GetCursorPos(ctypes.byref(mid))
    check("the cursor to the desktop's corner and middle (every screen)",
          (got.x, got.y) == (left, top) and
          abs(mid.x - (left + wide / 2)) <= 2 and
          abs(mid.y - (top + high / 2)) <= 2,
          ((got.x, got.y), (mid.x, mid.y), (left, top, wide, high)))
    M._WIN_POINTER.clear()
    seen = M.windows_pointer_now()             # 21.1 (CURSOR30)
    check("21.1: the pointer read back where the injector put it, in the "
          "injector's shares, with a shape it is known by",
          seen is not None and seen[0] in M.POINTER_SHAPES and
          abs(seen[1] - 32768) <= 64 and abs(seen[2] - 32768) <= 64, seen)

    print("\n21.2: a controller's typing over their picture, as Windows "
          "gives it to the window (WM_CHAR)")
    # The owner's computers run Windows. Windows hands a window what keys
    # type as WM_CHAR, which SDL makes Kivy's typing only while something
    # holds the window's keyboard, as on X11 (above, real keys): a text
    # field here that lost focus let go of it. Posted to this window, they
    # need it in front of no other; the pointer is put over their picture
    # as SDL tells Kivy it moved.
    from kivy.core.window import Window
    from kivy.uix.textinput import TextInput
    user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                    ctypes.c_size_t, ctypes.c_ssize_t]

    def tick():
        Clock.tick()
        Window.mainloop()               # the window's own messages, read

    def settle(frames=4):
        for _ in range(frames):
            tick()

    def typed(text):
        hwnd = Window.get_window_info().window
        for char in text:               # each one of UTF-16's units
            user32.PostMessageW(hwnd, 0x0102, ord(char), 1)   # WM_CHAR

    settle(10)
    sent = []
    surface = M.RemoteSurface(Picture(), lambda kind, fields: sent.append(
        (kind, tuple(fields))), size=Window.size)
    local = TextInput(size_hint=(None, None), size=(200, 60), pos=(10, 10))
    Window.add_widget(local)
    Window.add_widget(surface)

    def text_sent():
        return "".join(f[0] for kind, f in sent if kind == TEXT)

    local.focus = True                # a field used here, as before a session
    settle()
    typed("hi")
    wait_until(lambda: local.text == "hi", 3, tick=tick)
    check("a text field here takes what Windows gives it as typed",
          local.text == "hi", local.text)
    local.focus = False
    settle()
    surface.start()
    Window.mouse_pos = (Window.width * 2 / 3, Window.height / 2)
    settle()
    line = "Hello, World! 1+1=2 ~|\\ <x> é你"
    typed(line)
    wait_until(lambda: text_sent() == line, 5, tick=tick)
    check("after a text field here had focus, what is typed over their "
          "picture goes to them", text_sent() == line and local.text == "hi",
          (text_sent(), local.text))
    sent.clear()
    local.focus = True                # a field here takes the keyboard and
    settle()                          # lets it go; the pointer stays over
    local.focus = False
    settle()
    typed("qw")
    wait_until(lambda: text_sent() == "qw", 3, tick=tick)
    check("a field here took the keyboard and let it go, the pointer still "
          "over their picture: what is typed goes to them",
          text_sent() == "qw", text_sent())
    sent.clear()
    Window.mouse_pos = (Window.width / 6, Window.height / 2)
    settle()
    typed("zz")
    settle(10)
    check("off their picture, what is typed is this app's: none goes to them",
          not text_sent(), text_sent())
    surface.stop()
    settle()
    local.focus = True
    settle()
    typed("ok")
    wait_until(lambda: local.text.endswith("ok"), 3, tick=tick)
    check("control ended: this app's own field takes typing again",
          local.text.endswith("ok"), local.text)
    Window.remove_widget(surface)
    Window.remove_widget(local)

    print("\n22.0 (CURTAIN31): the curtain over this Windows; the screen "
          "read beneath it (gdigrab)")
    NOTE = "  ! "       # lines tools/devices/run_suites.py copies to the log
    MAIN_PY = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "main.py")
    # Another Ferritext process's curtain, up until it is ended (or for a
    # minute at most, whatever happens here): it writes "up" and its
    # window's number to the file it is given.
    CURTAIN_PROCESS = (
        "import importlib.util, sys, time\n"
        "spec = importlib.util.spec_from_file_location('fext_curtain', "
        "sys.argv[1])\n"
        "M = importlib.util.module_from_spec(spec)\n"
        # Registered before it runs, as every loader of main.py here does:
        # 23.0's dataclasses look their module up in sys.modules.
        "sys.modules['fext_curtain'] = M\n"
        "spec.loader.exec_module(M)\n"
        "cover = M.RemoteCurtain('In use from afar by a check')\n"
        "cover.up()\n"
        "end = time.monotonic() + 60\n"
        "while cover.said() is None and time.monotonic() < end:\n"
        "    time.sleep(0.1)\n"
        "open(sys.argv[2], 'w').write(f'{cover.said()} {cover.hwnd or 0}')\n"
        "while time.monotonic() < end:\n"
        "    cover.renew()\n"
        "    time.sleep(1)\n")
    # Each step waits a bounded time and says what it saw: nothing here
    # can hang the job, and the curtain is taken down whatever happens.
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    H = ctypes.c_void_p
    u32.IsWindow.argtypes = u32.IsWindowVisible.argtypes = [H]
    u32.GetWindowRect.argtypes = [H, ctypes.POINTER(wintypes.RECT)]
    u32.GetClientRect.argtypes = [H, ctypes.POINTER(wintypes.RECT)]
    u32.ClientToScreen.argtypes = [H, ctypes.POINTER(wintypes.POINT)]
    u32.GetWindowDisplayAffinity.argtypes = [H,
                                             ctypes.POINTER(wintypes.DWORD)]
    u32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u32.GetSystemMetrics.argtypes = [ctypes.c_int]
    u32.GetSystemMetrics.restype = ctypes.c_int
    u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    u32.GetAsyncKeyState.restype = ctypes.c_short
    u32.WindowFromPoint.argtypes = [wintypes.POINT]
    u32.WindowFromPoint.restype = H
    u32.GetClassNameW.argtypes = [H, ctypes.c_wchar_p, ctypes.c_int]
    u32.GetClassNameW.restype = ctypes.c_int
    u32.GetWindowThreadProcessId.argtypes = [H,
                                             ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    for name in ("IsWindow", "IsWindowVisible", "GetWindowRect",
                 "GetClientRect", "ClientToScreen", "GetWindowDisplayAffinity",
                 "GetCursorPos"):
        getattr(u32, name).restype = wintypes.BOOL
    desk = tuple(u32.GetSystemMetrics(n) for n in (76, 77, 78, 79))

    def grabbed():
        """The whole desktop as gdigrab reads it (the screen's own reader
        on Windows): (blue, green, red) on a 16x12 grid; None if no picture
        came."""
        av = M._pyav()
        if av is None:
            return None
        try:
            box = av.open("desktop", format="gdigrab",
                          options={"framerate": "5", "draw_mouse": "0"})
        except Exception as exc:                  # said, not raised
            print(f"{NOTE}gdigrab did not open: {exc}", flush=True)
            return None
        try:
            frame = next(box.decode(video=0)).reformat(format="bgra")
        except Exception as exc:                  # said, not raised
            print(f"{NOTE}gdigrab gave no picture: {exc}", flush=True)
            return None
        finally:
            box.close()
        plane = frame.planes[0]
        data, line = bytes(plane), plane.line_size
        spots = [(frame.height * j // 13) * line + (frame.width * i // 17) * 4
                 for j in range(1, 13) for i in range(1, 17)]
        return [tuple(data[spot:spot + 3]) for spot in spots]

    def alike(one, two) -> float:
        return sum(a == b for a, b in zip(one, two)) / max(1, len(one))

    def common(seen) -> str:
        """A picture's most common colours, for a check's detail."""
        from collections import Counter
        return str(Counter(seen).most_common(3)) if seen else "no picture"

    def under(x: int, y: int) -> str:
        """The window at a point of the screen, for the log."""
        found = u32.WindowFromPoint(wintypes.POINT(x, y))
        kind, pid = ctypes.create_unicode_buffer(64), wintypes.DWORD()
        u32.GetClassNameW(H(found), kind, 64)
        u32.GetWindowThreadProcessId(H(found), ctypes.byref(pid))
        return (f"window {found} of class {kind.value!r}, process "
                f"{pid.value} (this one: {os.getpid()})")

    hwnd = Window.get_window_info().window
    corner, inside = wintypes.POINT(), wintypes.RECT()
    u32.ClientToScreen(H(hwnd), ctypes.byref(corner))
    u32.GetClientRect(H(hwnd), ctypes.byref(inside))
    middle = (corner.x + inside.right // 2, corner.y + inside.bottom // 2)
    at = (round((middle[0] - desk[0]) * 65535 / max(1, desk[2] - 1)),
          round((middle[1] - desk[1]) * 65535 / max(1, desk[3] - 1)))
    colour, Window.clearcolor = Window.clearcolor, (1, 0, 1, 1)   # magenta:
    settle(10)                                           # not the curtain's
    clicks = []

    def clicked(_w, _x, _y, button, _m):
        clicks.append(button)
    Window.bind(on_mouse_down=clicked)
    real = M.WindowsInjector()

    def click() -> bool:
        clicks.clear()
        real.button(1, True, *at)
        real.button(1, False, *at)
        return wait_until(lambda: bool(clicks), 3, tick=tick)
    without = click()
    settle(4)
    before = grabbed()
    if M.windows_build() < M.CURTAIN_BUILD:
        print(f"  (Windows build {M.windows_build()}: before 10 2004, no "
              "curtain goes up here)")
    else:
        real.key("shift", True)               # held there as it rises
        held = bool(wait_until(lambda: u32.GetAsyncKeyState(0xA0) & 0x8000,
                               2))
        cover = M.RemoteCurtain("In use from afar by a check since 00:00")
        cover.up()
        try:
            rose = wait_until(lambda: cover.said() is not None, 10)
            check("the curtain goes up here", rose and cover.said() == "up",
                  f"it said {cover.said()!r} ({cover.why or 'no reason'}); "
                  f"Windows build {M.windows_build()}")
            let_go = bool(wait_until(
                lambda: not u32.GetAsyncKeyState(0xA0) & 0x8000, 3))
            check("…a Shift held there as it rose is let go (its hook "
                  "would drop the letting go)", held and let_go,
                  f"Shift read as held before it rose: {held}; let go "
                  f"after: {let_go}")
            if cover.said() == "up":
                box, kept = wintypes.RECT(), wintypes.DWORD()
                u32.GetWindowRect(H(cover.hwnd), ctypes.byref(box))
                u32.GetWindowDisplayAffinity(H(cover.hwnd),
                                             ctypes.byref(kept))
                shown = bool(u32.IsWindowVisible(H(cover.hwnd)))
                where = (box.left, box.top, box.right - box.left,
                         box.bottom - box.top)
                check("…shown over every screen, and kept out of copies of "
                      "the screen (WDA_EXCLUDEFROMCAPTURE)",
                      shown and where == desk and kept.value == 0x11,
                      f"shown {shown}; at {where}, the screens at {desk}; "
                      f"its affinity {kept.value:#x}")
                time.sleep(0.5)                     # drawn and composed
                during = grabbed()
                same = alike(before or [], during or [])
                check("gdigrab reads the screen beneath it: the same picture "
                      "as without it, not the curtain",
                      before and during and same >= 0.9 and
                      len(set(before)) > 1,
                      f"{same:.0%} of {len(before or [])} points alike; "
                      f"before it, most of all {common(before)}; with it "
                      f"{common(during)}")
                real.move(16384, 16384)
                time.sleep(0.3)
                point = wintypes.POINT()
                u32.GetCursorPos(ctypes.byref(point))
                check("…the session's pointer moves under it (its input is "
                      "flagged as put in, which the hooks let through)",
                      abs(point.x - (desk[0] + desk[2] // 4)) <= 3 and
                      abs(point.y - (desk[1] + desk[3] // 4)) <= 3,
                      f"the pointer at {(point.x, point.y)}, sent to a "
                      f"quarter of the screens at {desk}")
                if without:
                    through = click()
                    if not through:
                        print(f"{NOTE}the click under the curtain went to "
                              f"{under(*middle)}", flush=True)
                    check("…and its click goes through it to the window "
                          "beneath", through, f"clicks heard: {clicks}")
                else:
                    print(f"{NOTE}a click did not reach this window even "
                          "without the curtain: its going through is not "
                          f"checked here (at the point: {under(*middle)})",
                          flush=True)
            began = time.monotonic()
            cover.down()
            cover.join(3)
            took = time.monotonic() - began
            gone_now = not u32.IsWindow(H(cover.hwnd or 0))
            check("down at once: its window gone",
                  gone_now and cover.said() in ("off", "no") and took < 2,
                  f"its window gone: {gone_now}; it said {cover.said()!r} "
                  f"({cover.why}); {took:.2f} s")
        finally:
            cover.down()
            real.key("shift", False)
        told = Path(tempfile.mkdtemp(prefix="fext-curtain-")) / "up.txt"
        heard = told.with_name("process.log")
        # main.py imported as desktop/test_winservice.py imports it: no
        # window, and Kivy's sizes given. Without them Kivy asks a window
        # for the screen's density, finds none and ends the process
        # (Devices run 69).
        alone = dict(os.environ, KIVY_WINDOW="none", KIVY_DPI="160",
                     KIVY_METRICS_DENSITY="1", KIVY_METRICS_FONTSCALE="1")
        with open(heard, "w", encoding="utf-8") as out:
            other = subprocess.Popen(
                [sys.executable, "-c", CURTAIN_PROCESS, MAIN_PY, str(told)],
                env=alone, stdout=out, stderr=subprocess.STDOUT)
        try:
            wait_until(lambda: other.poll() is not None or (
                told.exists() and len(told.read_text().split()) == 2), 90)
            written = told.read_text().split() if told.exists() else []
            state, number = written if len(written) == 2 else ("", "0")
            window = H(int(number))
            there = state == "up" and bool(u32.IsWindow(window))
            ended = other.poll()
            other.kill()
            try:
                other.wait(15)
            except subprocess.TimeoutExpired:      # the check below says so
                pass
            freed = there and wait_until(lambda: not u32.IsWindow(window), 5)
            check("a process with its curtain up, ended: the curtain gone "
                  "with it (a crash frees the computer)", freed,
                  f"it said {(state or 'nothing')!r}, window {number}, up "
                  f"there: {there}" + ("" if ended is None else
                                       f"; it had ended by itself, {ended}"))
            if not freed:
                lines = heard.read_text("utf-8", "replace").splitlines()
                print(f"{NOTE}that process's last lines:\n" + "\n".join(
                    NOTE + line[:240] for line in lines[-15:]), flush=True)
        finally:
            if other.poll() is None:
                other.kill()
    Window.unbind(on_mouse_down=clicked)
    Window.clearcolor = colour
else:
    print("\n(no X11 with XTEST, and not Windows: the real injector is not "
          "tried here)")

passed = sum(1 for _n, ok in RESULTS if ok)
print(f"\n{passed}/{len(RESULTS)} passed")
os._exit(0 if passed == len(RESULTS) else 1)
