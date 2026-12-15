#!/usr/bin/env python3
"""A call's pictures (17.0): the ladder and a room's three sizes, pieces
and how they are put back together, coding and decoding through PyAV,
the camera and screen as FFmpeg reads them, and the pictures drawn in a
call's tiles.

    xvfb-run -a python3 desktop/test_video.py main.py

Needs PyAV (desktop/requirements-exe.txt; the Windows EXE has it). Without
it, only what a computer without video says is checked. FEXT_VIDEO_TEST
gives FFmpeg's moving test picture for the camera and the screen.
"""
import importlib.util
import os
import random
import socket
import sys
import tempfile
import threading
import time
import types

os.environ.setdefault("KIVY_NO_ARGS", "1")
os.environ["KIVY_NO_CONSOLELOG"] = "1"
if sys.platform.startswith("linux"):     # xvfb-run's X display
    os.environ.setdefault("SDL_VIDEODRIVER", "x11")
os.environ["HOME"] = tempfile.mkdtemp(prefix="fext-video-")
os.environ["USERPROFILE"] = os.environ["HOME"]   # Path.home() on Windows
os.environ["FEXT_LANG"] = "en"
os.environ["FEXT_VIDEO_TEST"] = "1"

_spec = importlib.util.spec_from_file_location(
    "fext_video", sys.argv[1] if len(sys.argv) > 1 else "main.py")
M = importlib.util.module_from_spec(_spec)
sys.modules["fext_video"] = M
_spec.loader.exec_module(M)
from kivy.base import EventLoop                                # noqa: E402
M_SOURCE = open(_spec.origin, encoding="utf-8").read()

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("  [PASS] " if cond else "  [FAIL] ") + name
          + (f" — {detail}" if detail and not cond else ""))


def finish():
    passed = sum(1 for _n, ok in RESULTS if ok)
    print(f"\n  {passed}/{len(RESULTS)} passed")
    sys.stdout.flush()
    os._exit(0 if passed == len(RESULTS) else 1)


def pump(seconds=0.05):
    end = time.time() + seconds
    while True:
        EventLoop.idle()
        if time.time() >= end:
            break
        time.sleep(0.005)


print("\nThe ladder and a room's sizes")
ladder = [(r.name, r.short, r.fps, r.kbps, r.sound) for r in M.VIDEO_LADDER]
check("the ladder as decided (19.0, V3): 360p24 at 0.5 Mbit/s, 720p30 "
      "at 2.5, 1080p30 at 4.5, 1080p60 at 8, each with its sound",
      ladder == [("360p", 360, 24, 500, "standard"),
                 ("480p", 480, 24, 1000, "standard"),
                 ("720p", 720, 30, 2500, "high"),
                 ("1080p", 1080, 30, 4500, "high"),
                 ("1080p60", 1080, 60, 8000, "ultra")], ladder)
check("a shared screen: 1080 lines at 30 frames a second (was 15), 8 "
      "Mbit/s its ceiling",
      (M.VIDEO_SCREEN.short, M.VIDEO_SCREEN.fps, M.VIDEO_SCREEN.kbps) ==
      (1080, 30, 8000))
check("HEVC and AV1 take two thirds of H.264's bits for the same rung",
      (M.video_kbps(8000, "h264"), M.video_kbps(8000, "hevc"),
       M.video_kbps(4500, "av1")) == (8000, 5333, 3000))
check("720p unless chosen otherwise", M.video_ceiling().name == "720p")
M.save_pref("video_quality", "1080p60")
check("...and as chosen", M.video_ceiling().name == "1080p60")
M.save_pref("video_quality", "720p")
layers = M.video_layers(M.VIDEO_LADDER[2])
check("a room's three sizes of 720p30: 180p15, 360p30, 720p30 at "
      "208, 625, 2500 kbit/s",
      layers == ((180, 15, 208), (360, 30, 625), (720, 30, 2500)), layers)
print("\nA computer's camera asked for what the call wants (19.0, V1)")
top = M.camera_tries("dshow", M.VIDEO_LADDER[4])
check("1080p60: the camera asked for 1920x1080 at 60, then at 30, then "
      "1280x720 at 30, each compressed (MJPEG) first; then as it comes",
      [(t.get("video_size"), t.get("framerate"), t.get("vcodec"))
       for t in top] ==
      [("1920x1080", "60", "mjpeg"), ("1920x1080", "60", None),
       ("1920x1080", "30", "mjpeg"), ("1920x1080", "30", None),
       ("1280x720", "30", "mjpeg"), ("1280x720", "30", None),
       (None, None, None)] and all(t["rtbufsize"] == "128M" for t in top),
      top)
low = M.camera_tries("v4l2", M.VIDEO_LADDER[2])
check("720p (Linux): 1280x720 at 30, compressed first, then as it comes; "
      "no 1080 asked",
      [(t.get("video_size"), t.get("input_format")) for t in low] ==
      [("1280x720", "mjpeg"), ("1280x720", None), (None, None)], low)
mac = M.camera_tries("avfoundation", M.VIDEO_LADDER[3])
check("a Mac: its own pixel format, no MJPEG to ask for",
      [t.get("video_size") for t in mac] == ["1920x1080", "1280x720", None]
      and all(t["pixel_format"] == "uyvy422" for t in mac), mac)
M.save_pref("camera_gave", {"Desk camera": [1280, 720, 30]})
M.save_pref("video_camera", "Desk camera")
check("Settings says what the camera gave, beside a quality it cannot "
      "give; nothing beside one it can",
      M.camera_gave("Desk camera") == (1280, 720, 30) and
      "1280x720" in M.camera_note(M.VIDEO_LADDER[3]) and
      M.camera_note(M.VIDEO_LADDER[2]) == "",
      M.camera_note(M.VIDEO_LADDER[3]))
M.save_pref("camera_gave", {})
M.save_pref("video_camera", None)
java = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                        "android", "VideoCall.java"), encoding="utf-8").read()
check("a phone's camera opens at the call's size and rate (VideoCall.java, "
      "read here, compiled by CI): the size nearest it, never wider than "
      "1920; a rate range that reaches 60 for 1080p60",
      "public VideoCall(Activity activity, int shortSide, int fps)" in java
      and "this(activity, 720, 30);" in java and
      "pickSize(map == null ? null" in java and
      "int tw = shortSide * 16 / 9, th = shortSide;" in java and
      "if (range.getUpper() != fps)" in java)
check("...and its coder is asked for the high profile, at the level the size "
      "needs, and a constant bitrate where it offers them, else set up as "
      "before",
      "CodecProfileLevel\n                            .AVCProfileHigh" in java
      and "BITRATE_MODE_CBR" in java and
      "layer.encoder.configure(format, null, null," in java and
      "catch (Exception refused)" in java)
check("...which a call asks for with Settings' quality; a video message's "
      "camera opens as before",
      "AndroidVideoCoder(video_ceiling())" in M_SOURCE and
      "_video_call_java()(activity, want.short, want.fps)" in M_SOURCE)
check("a screen's thumbnail moves at 5 frames a second",
      M.video_layers(M.VIDEO_SCREEN)[0][1] == 5)
check("a picture's size: its shape kept, both sides even, never larger",
      M.video_size(1280, 720, 360) == (640, 360) and
      M.video_size(720, 1280, 360) == (360, 640) and
      M.video_size(641, 361, 1080) == (640, 360), M.video_size(641, 361, 1080))
check("drawn to fill a tile or whole inside it; rows a multiple of 4",
      M.video_fit(1280, 720, 300, 300, True) == (532, 300) and
      M.video_fit(1280, 720, 300, 300, False) == (300, 168) and
      M.video_fit(640, 360, 2000, 2000, True) == (640, 360))
check("the best codec every receiver decodes",
      M.pick_video_codec(["av1", "hevc", "h264"],
                         [["hevc", "h264"], ["av1", "hevc", "h264"]])
      == "hevc" and
      M.pick_video_codec(["h264"], [["av1", "hevc", "h264"]]) == "h264" and
      M.pick_video_codec(["hevc"], [["h264"]]) is None)

print("\nPieces, and pictures put back together")
data = bytes(range(256)) * 10
pieces = M.video_pieces(data)
check("a picture cut into pieces of 1000 bytes, put back whole",
      [len(p) for p in pieces] == [1000, 1000, 560] and
      b"".join(pieces) == data)
a = M.VideoAssembler()
now = time.monotonic()
got = [a.put(0, i, 3, 1, M.VIDEO_KEY if i == 0 else 0, p, now)
       for i, p in enumerate(pieces)]
check("a key frame whole when its last piece comes",
      got[:2] == [None, None] and got[2] == (1, True, data) and
      not a.need_key)
check("a piece seen before, or of a picture handed on, is ignored",
      a.put(0, 1, 3, 1, 0, pieces[1], now) is None)
check("the next picture, in one piece", a.put(1, 0, 1, 1, 0, b"x", now) ==
      (1, False, b"x"))
a.put(2, 0, 2, 1, 0, b"a", now)                 # its second piece is lost
check("a later picture whole first: the one before given up, and only a "
      "key frame from then on",
      a.put(3, 0, 1, 1, 0, b"y", now) is None and a.need_key and
      a.lost == 1)
check("...the key frame decoded", a.put(4, 0, 1, 1, M.VIDEO_KEY, b"k", now)
      == (1, True, b"k") and not a.need_key)
a.put(5, 0, 2, 1, 0, b"a", now)
a.expire(now + 1)
check("a picture that waited too long is given up",
      a.need_key and a.lost == 2 and a.put(5, 1, 2, 1, 0, b"b", now) is None)
b = M.VideoAssembler()
check("a stream joined in the middle starts at its first key frame",
      b.put(500, 0, 1, 1, 0, b"d", now) is None and
      b.put(501, 0, 1, 1, M.VIDEO_KEY, b"k", now) == (1, True, b"k") and
      b.lost == 0)

print("\nWhat a 1-to-1 call's picture may take")
eng = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                   on_event=lambda *_a: None, relay_pps=150)
eng.path, eng.packet_ms = "relay", 10
old_relay = eng._video_budget()
eng.relay_pps, eng.relay_kbps, eng.packet_ms = 1000, 8000, 5    # 13.2's
new_relay = eng._video_budget()
eng.path = "direct"
check("through a relay that takes 150 packets a second (13.0), what the "
      "sound leaves (30 pieces, 240 kbit/s), not the ladder's least it "
      "would drop; through 13.2, 6,240; straight, no limit",
      (old_relay, new_relay, eng._video_budget()) == (240, 6240, None),
      (old_relay, new_relay))
eng.sock.close()
M.save_pref("video_quality", "1080p60")


def relayed(decoders):
    """A 1080p60 camera's first plan through relay 13.2, drawn at 1080."""
    plans = []
    eng = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                       on_event=lambda kind, value: plans.append(value)
                       if kind == "video_plan" else None,
                       relay_pps=1000, relay_kbps=8000)
    eng.path, eng.packet_ms = "relay", 5
    eng.media = {"flags": 2, "shows": {}}
    eng.their_media = {"shows": {"v": (1920, 1080), "s": (0, 0)},
                       "whole": 0, "lost": 0, "decoders": decoders}
    eng._adapt_video(100.0)
    eng.sock.close()
    return plans[-1] if plans else None


h264 = relayed(["h264"])
had = M._VIDEO_CAN.get("hw")
M._VIDEO_CAN["hw"] = ("hevc",)          # as on a computer with the chip
hevc = relayed(["hevc", "h264"])
if had is None:
    M._VIDEO_CAN.pop("hw", None)
else:
    M._VIDEO_CAN["hw"] = had
check("through relay 13.2 (6,240 kbit/s for a picture): 1080p60's 8 Mbit/s "
      "does not fit in H.264, 1080p30's 4.5 does; in HEVC 1080p60 does, "
      "at two thirds (5,333; where PyAV is, which codes it)",
      h264 == ("v", (1080, 30, 4500), "h264") and (
          hevc == ("v", (1080, 60, 5333), "hevc") or M._pyav() is None),
      (h264, hevc))
M.save_pref("video_quality", "720p")

print("\nA 1-to-1 camera the other side does not draw (17.2, NEXTCALLS)")
plans = []
eng = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                   on_event=lambda kind, value: plans.append(value)
                   if kind == "video_plan" else None)
eng.path, eng.media = "direct", {"flags": 2, "shows": {}}   # camera on


def drawn_at(size, now):
    eng.their_media = {"shows": {"v": size, "s": (0, 0)}, "whole": 0,
                       "lost": 0, "decoders": ["h264"]}
    eng._adapt_video(now)
    return plans[-1][1][0] if plans else None


big = drawn_at((1280, 720), 100.0)
hidden = drawn_at((0, 0), 103.0)
back = drawn_at((1280, 720), 106.0)
check("drawn at 720 lines it goes at 720p; not drawn, at the least rung "
      "(360p); drawn again, at 720p at once, not a rung every six seconds",
      (big, hidden, back) == (720, 360, 720), (big, hidden, back))
eng.sock.close()

print("\n21.2.1: a screen while nothing is heard from the other side")
plans = []
eng = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                   on_event=lambda kind, value: plans.append(value)
                   if kind == "video_plan" else None)
eng.media, eng.screen_ask = {"flags": 4, "shows": {}}, (1440, 30)
eng.their_media = {"shows": {"v": (0, 0), "s": (2560, 1440)}, "whole": 0,
                   "lost": 0, "decoders": ["h264"]}
eng.path = "ws"
eng._adapt_video(100.0)
on_ws = plans[-1][1][2]
eng.path = None                     # as _tick sets it after 2.5 s unheard
steps = []
for at in (102.0, 104.0, 106.0, 108.0):   # four checks, counts unchanged
    eng._adapt_video(at)
    steps.append(eng._sstep)
check("over the WebSocket, and with nothing heard for 2.5 s, the ladder's "
      "least (500 kbit/s), not 1440's 12,300 (21.2.0's \"Reconnecting…\" "
      "for good)", on_ws == M.VIDEO_LADDER[0].kbps and
      plans[-1][1][2] == M.VIDEO_LADDER[0].kbps, plans)
check("...and a step down each check while nothing is heard (silence is "
      "loss), not up as if clean", steps == [1, 2, 3, 4], steps)
seen = []
eng._adapt_video = lambda now: seen.append(eng.path)
eng.keys = types.SimpleNamespace(seal=lambda *_a: b"")
eng._send_ws = lambda *_a: True
eng._rx["ws"] = 200.0
eng._tick(200.0)
check("...and the tick the first packet comes in, the plan already sees "
      "the way it came by", seen == ["ws"], seen)
eng.sock.close()

print("\n22.1 (BW35): what holds a shared screen's ceiling")


def held_screen(path, relay_kbps=2000, relay_pps=1000):
    """A call's engine sharing its screen (1,440 lines, 30 a second) with a
    peer that repairs, the way `path`, the relay stating `relay_kbps` and
    `relay_pps` (13.2's: 1,000) for each sender; its checks made by hand,
    two seconds apart: check(fill) is the next, after `fill` of the
    screen's ceiling went out meanwhile (a coder filling it sends all of
    it), and gives what the engine's account says holds the screen back
    ("held"), and the ceiling then."""
    engine = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                          on_event=lambda *_a: None, relay_pps=relay_pps,
                          relay_kbps=relay_kbps)
    engine.path, engine.media = path, {"flags": 4, "shows": {}}
    engine.screen_ask = (1440, 30)
    seen = {"at": 100.0, "known": 0}

    def check_at(fill):
        seen["known"] += 500                    # clean: none missed
        engine.their_media = {"shows": {"v": (0, 0), "s": (2560, 1440)},
                              "whole": 0, "lost": 0, "decoders": ["h264"],
                              "repairs": True, "pieces": (seen["known"], 0)}
        engine._vbytes["s"] += int(fill * engine._vkbps.get("s", 0) *
                                   1000 / 8 * 2.0)
        engine._adapt_video(seen["at"])
        seen["at"] += 2.0
        return engine.account()["held"], engine._vkbps["s"]
    return engine, check_at


eng, check_at = held_screen("relay")
room = eng._video_room()
start = next(k for k in M.screen_steps(1440, 30) if k <= M.SCREEN_START)
went = [check_at(1.0) for _ in range(2 + M.SCREEN_HELD_CHECKS)]
accounted = eng.account()
check(f"through a relay stating 2,000 kbit/s, a coder filling its ceiling: "
      f"the screen begins at SCREEN_START's step ({start}), its ceiling is "
      f"the room the relay's limit leaves ({room} kbit/s) from the second "
      f"check, and it is held \"relay\" only once filled for "
      f"SCREEN_HELD_CHECKS ({M.SCREEN_HELD_CHECKS}) checks running (what "
      f"went out before the second filled the ceiling before it); the "
      f"account names the relay's limits too",
      room == 2000 - eng.kbps - 64 and
      went == [(None, start)] + [(None, room)] * M.SCREEN_HELD_CHECKS +
      [("relay", room)] and accounted["ceiling"] == room and
      (accounted["relay_kbps"], accounted["relay_pps"]) == (2000, 1000),
      went)
ended = [check_at(0.2)] + [check_at(1.0) for _ in range(M.SCREEN_HELD_CHECKS)]
check("...it ends at the first check the picture does not fill it, and is "
      "held again only after SCREEN_HELD_CHECKS checks filled running",
      [held for held, _top in ended] ==
      [None] * M.SCREEN_HELD_CHECKS + ["relay"], ended)
eng.media["flags"] = 0                    # the share ends while it is held
ended = check_at(1.0)
eng.media["flags"] = 4
again = check_at(1.0)
check("...a share that ends while held is held no more, and one begun "
      "again in the same call does not begin held",
      ended[0] is None and again[0] is None, (ended, again))
eng.sock.close()
eng, check_at = held_screen("relay")
still = [check_at(0.2) for _ in range(8)]
check("...a desktop that sends a fifth of the ceiling, under the same "
      "ceiling: held back by nothing", [held for held, _top in still] ==
      [None] * 8 and still[-1][1] == room, still)
eng.sock.close()
eng, check_at = held_screen("relay", relay_kbps=100000, relay_pps=20000)
roomy = [check_at(1.0) for _ in range(8)]
check("a relay stating 100,000 kbit/s (and 20,000 packets a second; at "
      "13.2's 1,000 its packets alone leave 7,440 kbit/s, under a 1,440-line "
      "screen's top): the screen rises to its own top, held by nothing",
      [held for held, _top in roomy] == [None] * 8 and
      roomy[-1][1] == M.screen_top(1440, 30), roomy)
eng.sock.close()
eng, check_at = held_screen("ws")
linked = [check_at(1.0) for _ in range(1 + M.SCREEN_HELD_CHECKS)]
check("over the message link: the ladder's least from the first check, "
      "held \"ws\" once filled for SCREEN_HELD_CHECKS checks running",
      linked == [(None, M.VIDEO_LADDER[0].kbps)] * M.SCREEN_HELD_CHECKS +
      [("ws", M.VIDEO_LADDER[0].kbps)], linked)
eng.sock.close()
never = []
for path in ("direct", None):
    eng, check_at = held_screen(path)
    never.append([check_at(1.0)[0] for _ in range(8)])
    eng.sock.close()
check("straight between the devices (no budget), or with no way heard (its "
      "own words say so): never held", never == [[None] * 8] * 2, never)

print("\n22.0 (D): a computer draws a picture near its own size from its "
      "decoder's rows; a screen's own size (NATIVE32)")
import logging                                                # noqa: E402
import math                                                   # noqa: E402
on_computer = (M.IS_ANDROID, M.IS_MOBILE)
check("2160 lines is a size a computer may ask a screen at (Their "
      "screen's own); Auto stays 1440",
      2160 in M.REMOTE_LINES and 2160 in M.remote_line_choices() and
      M.remote_lines_auto() == 1440,
      (M.remote_line_choices(), M.remote_lines_auto()))
offered, real_sheet = [], M.MenuSheet
M.MenuSheet = lambda items, title="": types.SimpleNamespace(
    open=lambda: offered.append([label for _icon, label, _do in items]))
M.choose_remote_lines(None, lambda: None)
M.save_pref("remote_lines", 2160)
M.IS_ANDROID = M.IS_MOBILE = True
on_phone = (M.remote_line_choices(), M.remote_lines())
M.choose_remote_lines(None, lambda: None)
M.IS_ANDROID, M.IS_MOBILE = on_computer
M.MenuSheet = real_sheet
check("...offered in Picture size with the most it takes: 19.2 Mbit/s "
      "(SCREEN_MOST), not the rule's 22.6",
      M.screen_steps(2160, 30)[0] == 22600 and offered[0][-1] ==
      "Their screen's own, up to 2160p · up to 19.2 Mbit/s", offered[:1])
check("...not on a phone, which draws a computer's screen smaller: not "
      "offered, and Auto where it was chosen",
      on_phone == ((480, 720, 1080, 1440), 0) and
      not any("2160" in label for label in offered[1]), (on_phone, offered))
word = M.remote_limit_word()
M.save_pref("remote_lines", 1440)
plain_word = M.remote_limit_word()
M.save_pref("remote_lines", None)
asked = types.SimpleNamespace(screen_cap=0, screen_ask=(0, 0))
M.FextApp._remote_here(None, types.SimpleNamespace(
    engine=asked, rc_pointer_here=True), "limit", word)
from_22 = asked.screen_ask
M.FextApp._remote_here(None, types.SimpleNamespace(
    engine=asked, rc_pointer_here=True), "limit",
    {"op": "limit", "kbps": 0, "pt": 1, "h": 1440, "f": 0})
check("the word asks a computer for 2160 in \"hn\" and says 1440 in \"h\" "
      "(a Ferritext before 22.0 takes a size it does not know as none: "
      "1080); a computer reads 2160 from it, and 1440 from an older "
      "controller's", word["h"] == 1440 and word["hn"] == 2160 and
      "hn" not in plain_word and from_22 == (2160, 0) and
      asked.screen_ask == (1440, 0), (word, plain_word, from_22))
plans = []
eng = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                   on_event=lambda kind, value: plans.append(value)
                   if kind == "video_plan" else None)
eng.path, eng.screen_ask = "direct", (2160, 30)
eng._plan_screen(0.0, "h264", time.monotonic())
eng.sock.close()
check("asked 2160 lines: planned so, at 19.2 Mbit/s",
      plans[-1:] == [("s", (2160, 30, M.SCREEN_MOST), "h264")], plans[-1:])
check("...a smaller screen sends its own size's top (screen_top, the plan's "
      "cap in it): 1440 lines 12.3 Mbit/s at 30 and 18.6 at 60, 1080 lines "
      "8.0 and 12.1; in HEVC two thirds",
      [M.screen_top(n, f) for n in (1440, 1080) for f in (30, 60)] ==
      [12300, 18600, 8000, 12100] and M.screen_top(2160, 30, "hevc") ==
      15066 and M.screen_top(1440, 30, "hevc") == 8200,
      [M.screen_top(n, f) for n in (2160, 1440, 1080) for f in (30, 60)])
check("a computer's graphics chip starts unknown: its pictures RGB, as "
      "21.2.2, until it has proved itself", M.YuvPicture.usable is None,
      M.YuvPicture.usable)
SOFTWARE = ("llvmpipe (LLVM 20.1.2, 256 bits)", "softpipe",
            "Google SwiftShader", "zink Vulkan 1.3(llvmpipe (LLVM 15.0.7))",
            "ANGLE (Microsoft, Microsoft Basic Render Driver Direct3D11 "
            "vs_5_0 ps_5_0, D3D11)", "D3D12 (Microsoft Basic Render Driver)",
            "GDI Generic", "Apple Software Renderer")
check("...one drawn in software is refused by its name (in a virtual "
      "machine, a remote desktop: there rows cost 2.2 to 2.7 times RGB)",
      all(M.rows_refused(name).startswith("drawn in software")
          for name in SOFTWARE), [M.rows_refused(name) for name in SOFTWARE])


def screen_coded(width, height):
    """A width × height screen asked for 2160 lines at its plan's top (30 a
    second): the size and ceiling its coder is made with."""
    coder = M.FfmpegVideoCoder(M.VideoSource(
        "screen", "Test picture", "lavfi",
        f"testsrc2=size={width}x{height}:rate=30", ({},)))
    coder.set_plan([(0, 2160, 30, M.screen_top(2160, 30))], "h264")
    coded = []
    for _ in range(20):
        coded += coder.poll(1.0)
        if coded:
            break
    made = coder._coders.get(0)
    coder.close()
    return made and (made[0].size, made[0].kbps)


def apart(pixels, rgb, w, h):
    """(PSNR in dB, the largest difference) of a picture drawn and read back
    (RGBA, its lowest row first) against RGB rows (the top row first)."""
    total = most = 0
    for r in range(h):
        drawn = pixels[(h - 1 - r) * w * 4:(h - r) * w * 4]
        row = rgb[r * w * 3:(r + 1) * w * 3]
        for c in range(w):
            for k in range(3):
                d = drawn[c * 4 + k] - row[c * 3 + k]
                total += d * d
                most = max(most, abs(d))
    mse = total / (w * h * 3)
    return (10 * math.log10(255 ** 2 / mse) if mse else math.inf), most


#: A picture whose every sample says where it is (Y, U, V by column and row).
SAMPLES = (lambda x, y: x + 3 * y, lambda x, y: 40 + x + 5 * y,
           lambda x, y: 90 + 2 * x + y)


def known_frame(av, w, h):
    """SAMPLES as an FFmpeg picture, each row padded as FFmpeg pads it."""
    frame = av.VideoFrame(w, h, "yuv420p")
    for plane, (cw, ch), at in zip(frame.planes, ((w, h), (w // 2, h // 2),
                                                  (w // 2, h // 2)), SAMPLES):
        data = bytearray(plane.buffer_size)
        for y in range(ch):
            data[y * plane.line_size:y * plane.line_size + cw] = bytes(
                at(x, y) % 256 for x in range(cw))
        plane.update(bytes(data))
    return frame


def known_rows(w, h):
    """SAMPLES as YuvPicture draws them, built here a byte at a time: every
    row of Y, then for each two rows one row of U beside one of V."""
    y, u, v = SAMPLES
    return bytes(y(x, r) % 256 for r in range(h) for x in range(w)) + \
        b"".join(bytes(u(x, r) % 256 for x in range(w // 2)) +
                 bytes(v(x, r) % 256 for x in range(w // 2))
                 for r in range(h // 2))


class Said(logging.Handler):
    """What the app's log said, line by line."""

    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class Handing:
    """A VideoReceiver's newest picture, as a computer's decoder hands it."""
    got = None

    def latest(self, _who, _track):
        return self.got

    def show(self, *_a):
        pass

    def stop(self):
        pass


class Shown:
    """A tile: its size, and how often it was drawn afresh."""

    def __init__(self, size):
        self.size, self.refreshed, self.canvas = size, 0, self

    def refresh(self):
        self.refreshed += 1

    def ask_update(self):
        pass


def computer_rows(av):
    """What needs PyAV: a computer's rows (their bytes, when they are handed
    on, their colours, a tile showing them), what reads RGB, and screens
    coded at their own size."""
    from fractions import Fraction
    padded, whole = known_frame(av, 90, 50), known_frame(av, 128, 8)
    check("a decoded picture's own rows as YuvPicture draws them, byte for "
          "byte: Y, then U beside V, without FFmpeg's padding (rows of 90 "
          "in 96, and of 128 unpadded)",
          [p.line_size for p in padded.planes] != [90, 45, 45] and
          M.i420_rows(padded) == known_rows(90, 50) and
          M.i420_rows(whole) == known_rows(128, 8))
    lossless = av.CodecContext.create("libx264", "w")
    lossless.width, lossless.height, lossless.pix_fmt = 90, 50, "yuv420p"
    lossless.time_base = Fraction(1, 30)
    lossless.options = {"qp": "0", "preset": "ultrafast",
                        "tune": "zerolatency"}
    padded.pts = 0
    stream = [bytes(p) for p in lossless.encode(padded)] + \
        [bytes(p) for p in lossless.encode(None)]

    def handed(box, rows=True):
        dec, got = M.FfmpegDecoder("h264", rows=rows), None
        for data in stream:
            got = dec.decode(data, box, False) or got
        return got
    unknown = handed((90, 50))
    check("...a chip not yet proved: a call's decoder hands a picture its "
          "tile shows whole as RGB, as 21.2.2", unknown[1:] == (88, 50, "rgb"),
          unknown[1:])
    said, asked, real_refused = Said(), [], M.rows_refused
    M.log.addHandler(said)
    M.rows_refused = lambda chip: asked.append(chip) or real_refused(chip)
    for _ in range(2):                 # two calls' pictures set up
        M.CallVideo("me", {}, on_key=lambda *a: None,
                    on_failed=lambda *a: None).close()
    M.rows_refused = real_refused
    M.log.removeHandler(said)
    chip = M.glGetString(M.GL_RENDERER).decode("utf-8", "replace")
    soft = any(word in chip.lower() for word in M.CHIPS_IN_SOFTWARE)
    verdicts = [line for line in said.lines
                if line.startswith("video: pictures")]
    check(f"this computer's chip ({chip}) is proved once a run, as a call's "
          f"pictures are first set up, the verdict said once: "
          f"{'refused, drawn in software' if soft else 'rows'}",
          asked == [chip] and len(verdicts) == 1 and
          M.YuvPicture.usable is (not soft) and
          (not soft or "drawn in software" in verdicts[0]),
          (asked, verdicts, M.YuvPicture.usable))
    real_shader, real_init = M.YUV_SHADER, M.YuvPicture.__init__
    M.YUV_SHADER = real_shader.replace("1.596 * v", "1.2 * v")   # red weak
    wrong = M.rows_refused("Intel(R) UHD Graphics 620")
    M.YUV_SHADER = real_shader

    def no_shader(self, *_a):
        raise RuntimeError("the picture's shader did not compile")
    M.YuvPicture.__init__ = no_shader
    raised = M.rows_refused("Intel(R) UHD Graphics 620")
    M.YuvPicture.__init__ = real_init
    card = M.rows_refused("NVIDIA GeForce RTX 3060/PCIe/SSE2")
    check("a chip that colours the proof's rows otherwise than FFmpeg's RGB "
          "is refused, as one that cannot draw them at all or reads nothing "
          "back; one that draws its blocks (black, white, grey, colours) as "
          "FFmpeg does proves itself (this chip, under a card's name)",
          wrong.startswith("coloured wrongly") and
          raised.startswith("not drawn from rows") and
          M.proof_apart(b"", b"", 64, 32).startswith("0 bytes") and
          card == "", (wrong, raised, card))
    M.YuvPicture.usable = True      # 22.0: as for a chip that proved itself
    own = handed((90, 50))
    check("...and so through a call's decoder on a computer (coded without "
          "loss): (rows, 90, 50, \"i420\")", own is not None and
          own[1:] == (90, 50, "i420") and own[0] == known_rows(90, 50),
          own and own[1:])

    # A test picture of FFmpeg's (colours, words), coded as a call codes it.
    with av.open("testsrc2=size=320x180:rate=30", format="lavfi") as test:
        picture = next(test.decode(video=0))
    coder = M.FfmpegEncoder("h264", 320, 180, 30, 2000, screen=True)
    stream[:] = [data for data, _key in coder.encode(picture, True)]
    coder.close()
    sizes = {share: handed((320 * share, 180 * share))[1:]
             for share in (2.0, 1.0, 0.75, 0.74)}
    check("rows where its tile shows it at 3/4 of its size or more (larger "
          "too: the chip scales it); RGB FFmpeg scaled, below",
          sizes == {2.0: (320, 180, "i420"), 1.0: (320, 180, "i420"),
                    0.75: (320, 180, "i420"), 0.74: (236, 132, "rgb")},
          sizes)
    M.YuvPicture.usable = False
    refused = handed((320, 180))
    M.YuvPicture.usable = True
    check("...RGB where the chip refused the shader, as before; and from a "
          "video message's decoder (not a call's)",
          refused[1:] == (320, 180, "rgb") and
          handed((320, 180), rows=False)[1:] == (320, 180, "rgb"),
          (refused[1:], handed((320, 180), rows=False)[1:]))
    tagged = []
    for change in ({"colorspace": 1}, {"color_range": 2}):
        frame = known_frame(av, 90, 50)
        for name, value in change.items():
            setattr(frame, name, value)
        tagged.append(M.rows_drawable(frame, 90))
    others = [M.rows_drawable(av.VideoFrame(w, h, fmt), w)
              for w, h, fmt in ((91, 51, "yuv420p"), (90, 50, "yuvj420p"),
                                (90, 50, "yuv420p10le"))]
    check("...and for a picture the chip would colour otherwise than "
          "FFmpeg (said to be BT.709, or full range; 4:2:0 at full range, "
          "10 bits) or of an odd size",
          M.rows_drawable(known_frame(av, 90, 50), 90) and
          tagged == [False, False] and others == [False] * 3,
          (tagged, others))
    check("a call's receiver on a computer decodes with the call's decoder",
          M.VideoReceiver(on_key=lambda *a: None)._decoder is
          M.ffmpeg_call_decoder)
    rows, rgb = handed((320, 180)), handed((320, 180), rows=False)
    yuv = M.YuvPicture(320, 180)
    yuv.draw(rows[0])
    db, most = apart(yuv.texture.pixels, rgb[0], 320, 180)
    check(f"the chip colours the rows as FFmpeg made RGB of them: "
          f"{db:.1f} dB between the two (40 or more), at most {most} apart",
          db >= 40 and most <= 8, (db, most))
    check("whatever reads a picture's colours (a call's recording) still "
          "gets RGB: the rows made RGB by FFmpeg, byte for byte as a tile "
          "had it",
          M.picture_rgb(rows, (320, 180)) == rgb[:3])
    recorded = M.picture_rgb((bytes(1920 * 1080 * 3 // 2), 1920, 1080,
                              "i420"), M.CallRecorder.SIZE)
    check("...no larger than the recording; RGB as it came, RGBA none, as "
          "before", recorded[1:] == (1280, 720) and
          len(recorded[0]) == 1280 * 720 * 3 and
          M.picture_rgb((b"x" * 12, 2, 2, "rgb"), (8, 8)) == (
              b"x" * 12, 2, 2) and
          M.picture_rgb((bytes(16), 2, 2, "rgba"), (8, 8)) is None,
          recorded[1:])
    textures, shown = {}, []
    layer = M.CallVideo("me", textures, on_key=lambda *a: None,
                        on_failed=lambda *a: None)
    layer.receiver.stop()
    layer.receiver = Handing()
    tile = Shown((320, 180))
    layer.view = {("ann", "s"): tile}
    smaller = handed((160, 90), rows=False)
    for n, got in enumerate((rows, smaller, rows), 1):
        layer.receiver.got = (n,) + tuple(got)
        layer.tick()
        shown.append(textures.get(("ann", "s")))
    held = layer._yuv.get(("ann", "s"))
    layer.close()
    check("a computer's tile shows its rows as a phone's (YuvPicture); made "
          "smaller, RGB again and the rows' picture let go; larger, rows in "
          "a picture made anew",
          tuple(shown[0].size) == (320, 180) and
          tuple(shown[1].size) == (160, 90) and
          shown[1].colorfmt == "rgb" and shown[2] is not shown[1] and
          shown[2] is not shown[0] and
          held is not None and held.texture is shown[2] and
          tile.refreshed == 3, (shown, tile.refreshed))
    big, own_size = screen_coded(3840, 2160), screen_coded(2560, 1440)
    check("NATIVE32: asked 2160 lines, a 3840x2160 screen is coded at its "
          "own size, at 19.2 Mbit/s", big == ((3840, 2160), M.SCREEN_MOST),
          big)
    check("...a 2560x1440 screen at its own, with its own 12.3 Mbit/s (not "
          "the 10.4 of 2160's ceiling in proportion)",
          own_size == ((2560, 1440), 12300), own_size)
    M.YuvPicture.usable = None          # as a computer's starts


if M._pyav() is None:
    print("  (no PyAV here: a computer's rows, and its screen coded at its "
          "own size, are checked where it is)")
else:
    computer_rows(M._pyav())

print("\n22.0 (E): a still screen costs little")


def still_screen_checks():
    """22.0 (E), on its own: a screen settled only till x264 has nothing
    left to sharpen; each capture compared with the last, every byte; a
    screen long still looked at SCREEN_STILL_RATE times a second, input
    waking it at once; the engine's hook for that input."""

    class Plane(bytes):
        """A capture's plane as PyAV holds it: its bytes, buffer_size."""
        @property
        def buffer_size(self):
            return len(self)

    class Picture:
        """A 2560x1440 capture (its planes small: only compared here),
        one byte of it changed at `at`."""
        width, height = 2560, 1440

        def __init__(self, at=None):
            data = bytearray(range(256)) * 64
            if at is not None:
                data[at] ^= 1
            self.planes = (Plane(bytes(data)),)

    class Ticking:
        """A screen as FFmpeg's grab reads it: a fresh capture each 1/30 s
        (`reads`: those poll took), showing `picture`."""
        error, gave = "", None

        def __init__(self, picture):
            self.picture, self.reads = picture, 0

        def start(self):
            pass

        def stop(self):
            pass

        def next_frame(self, after, _timeout):
            serial = int(time.monotonic() * 30)
            if serial <= after:
                time.sleep(max(0.0, (after + 1) / 30 - time.monotonic()))
                serial = after + 1
            self.reads += 1
            return serial, self.picture

    class Desk(M.DeskCapture, Ticking):
        """The service's helper (never started here): read as Ticking."""

        def __init__(self, picture):
            M.DeskCapture.__init__(self, M.VideoSource(
                "screen", "helper", M.DESK_SOURCE, "", ()))
            Ticking.__init__(self, picture)

        start, next_frame = Ticking.start, Ticking.next_frame

    script = {"sizes": [0]}

    class X264:
        """x264 as poll sees it: each picture's bytes from the script (the
        last again and again once it runs out)."""
        name, codec, cost, preset = "libx264", "h264", 0.0, 0

        def __init__(self, codec, width, height, fps, kbps, screen=False,
                     preset=0):
            self.size, self.fps, self.kbps = (width, height), fps, kbps

        def set_kbps(self, kbps):
            self.kbps = kbps

        def close(self):
            pass

        def encode(self, _frame, key):
            sizes = script["sizes"]
            return [(bytes(sizes.pop(0) if len(sizes) > 1 else sizes[0]),
                     key)]

    def screen_coder(capture):
        made = M.capture_for
        M.capture_for = lambda _source: capture
        try:
            coder = M.FfmpegVideoCoder(M.VideoSource(
                "screen", "test", "x11grab", ":0", ({"framerate": "30"},)))
        finally:
            M.capture_for = made
        coder.set_plan([(0, 1440, 30, 12300)], "h264")
        return coder

    def polled(coder, seconds):
        out, until = [], time.monotonic() + seconds
        while time.monotonic() < until:
            out += [len(p[3]) for p in coder.poll(0.2)]
        return out

    kept = M.FfmpegEncoder, M.SCREEN_STILL
    M.FfmpegEncoder = X264
    try:
        # x264's own pictures of a still 1,440-line screen are 70 to 500
        # bytes (SCREEN_TRIFLE: 200 bytes and 0.06 a macroblock, 1,064).
        screen = Ticking(Picture())
        coder = screen_coder(screen)
        script["sizes"] = [90000, 900, 700, 650, 300, 300]
        first = polled(coder, 0.6)
        script["sizes"] = [5000, 800, 640, 290, 290]
        screen.picture = Picture(at=7)
        changed = polled(coder, 0.6)
        check("a screen that stops changing is coded till x264 has nothing "
              "left to sharpen (a picture the size of the one before, a "
              "trifle), then not at all; at its next change the same",
              first == [90000, 900, 700, 650, 300, 300] and
              changed == [5000, 800, 640, 290, 290], (first, changed))
        script["sizes"] = [6000, 2000, 2000, 2000]
        screen.picture = Picture(at=9)
        large = polled(coder, 0.4)
        script["sizes"] = [50000]
        screen.picture = Picture(at=11)
        filler = polled(coder, M.SCREEN_SETTLE + 0.3)
        check("...pictures the same size but no trifle (2,000 bytes) go on; "
              "a chip's coder, its pictures all the same with its filler, "
              "codes the whole SCREEN_SETTLE as before",
              len(large) >= 6 and 15 <= len(filler) <= 45,
              (len(large), len(filler)))
        coder.close()

        coder = screen_coder(Ticking(Picture()))
        seen = [coder._changed(Picture()), coder._changed(Picture()),
                coder._changed(Picture(at=0)),
                coder._changed(Picture(at=256 * 64 - 1)),
                coder._changed(Picture(at=256 * 64 - 1))]
        words = M.capture_words
        M.capture_words = lambda _frame: None
        try:
            coder._last = None
            crc = [coder._changed(Picture()), coder._changed(Picture()),
                   coder._changed(Picture(at=5000))]
        finally:
            M.capture_words = words
        check("each capture is compared with the last one looked at, every "
              "byte (numpy where it is: 1.3 ms for 1,440 lines; else their "
              "CRC-32s): the same is no change, one byte first or last is",
              seen == [True, False, True, True, False] and
              crc == [True, False, True], (seen, crc))
        coder.close()

        M.SCREEN_STILL = 0.6
        screen = Ticking(Picture())
        coder = screen_coder(screen)
        script["sizes"] = [300]
        polled(coder, M.SCREEN_STILL + 0.3)
        reads = screen.reads
        polled(coder, 1.0)
        slow = screen.reads - reads
        check(f"a screen still for SCREEN_STILL ({M.SCREEN_STILL:g} s here) "
              f"with no input is looked at {M.SCREEN_STILL_RATE} times a "
              "second, not 30", M.SCREEN_STILL_RATE - 2 <= slow <=
              M.SCREEN_STILL_RATE + 1, slow)
        timer = threading.Timer(0.01, coder.input_came)
        timer.start()
        waited = time.monotonic()
        coder.poll(0.2)                 # its look due 0.1 s after the last
        waited = time.monotonic() - waited
        reads = screen.reads
        polled(coder, 0.5)
        fast = screen.reads - reads
        check("...input from the side controlling it cuts the wait short "
              "(the next look at once) and brings the full rate back",
              waited < 0.08 and fast >= 12, (round(waited, 3), fast))
        polled(coder, M.SCREEN_STILL + 0.2)
        late = []
        for at in (0.0, 0.03, 0.07):      # after the last look
            script["sizes"] = [4000, 300]
            time.sleep(at)
            screen.picture = Picture(at=len(late) + 20)
            began = time.monotonic()
            while not [p for p in coder.poll(0.2) if len(p[3]) == 4000]:
                pass
            late.append(time.monotonic() - began)
            polled(coder, M.SCREEN_STILL + 0.2)
        check("...and a change that no input caused is coded by the next "
              f"look: {max(late) * 1000:.0f} ms at the most (one look's "
              f"{1000 / M.SCREEN_STILL_RATE:.0f}, and a capture's)",
              max(late) <= 1 / M.SCREEN_STILL_RATE + 1 / 30 + 0.07,
              [round(t, 3) for t in late])
        coder.close()

        desk = Desk(Picture())
        coder = screen_coder(desk)
        polled(coder, M.SCREEN_STILL + 0.3)
        was_still = desk.still
        coder.input_came()
        coder.poll(0.2)
        check("...the service's helper reads it SCREEN_STILL_RATE times a "
              "second meanwhile, and its rate again at once on input",
              was_still and not desk.still and desk._sooner.is_set(),
              (was_still, desk.still))
        coder.close()
    finally:
        M.FfmpegEncoder, M.SCREEN_STILL = kept

    eng = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 1, None, "",
                       on_event=lambda *_a: None)
    eng.lets = True
    eng.input_in = M.InputIn(M.RemoteInjector())
    woke = []
    eng.on_input = lambda: woke.append(1)
    packet = M.pack_input([(1, M.INPUT_MOVE, (5, 6))], 0, 0)
    eng._take_input(packet)
    eng._take_input(packet)                   # sent again: nothing new
    eng._take_input(M.pack_input([(2, M.INPUT_MOVE, (7, 8))], 0, 0))
    check("the engine calls on_input once their input was done here (its "
          "coder looks at the screen at once), not for a packet with "
          "nothing new", len(woke) == 2 and
          len(eng.input_in.injector.done) == 2, (woke,
                                                 eng.input_in.injector.done))
    eng.sock.close()


still_screen_checks()

print("\n21.2.2: a large picture's pieces paced, a call's socket widened")


class Planned:
    """A coder that hands out one picture, of `size` bytes, once."""

    def __init__(self, size, kbps):
        self.plan = [(0, 1440, 30, kbps)]
        self.size = size

    def poll(self, _timeout):
        size, self.size = self.size, 0
        return [(0, "h264", True, bytes(size))] if size else []


def sent_at(size, kbps):
    """When each piece of one picture of `size` bytes went, from the first."""
    times = []
    sender = M.VideoSender("s", Planned(size, kbps),
                           lambda *_a: times.append(time.monotonic()))
    sender._send(sender.coder.poll(0))
    return [t - times[0] for t in times]


key = sent_at(230 * M.VIDEO_PIECE_BYTES, 8000)      # a 1440-line key frame
typing = sent_at(20 * M.VIDEO_PIECE_BYTES, 8000)
want = (230 - M.VIDEO_BURST) * M.VIDEO_PIECE_BYTES / (
    8000 * 125 * M.VIDEO_PACE)
check("a key frame of 230 pieces at an 8 Mbit/s plan: its first "
      f"{M.VIDEO_BURST} at once, the rest at 1.5 times the plan "
      f"({want * 1000:.0f} ms in all, not a burst a socket or the relay "
      "drops the end of)",
      len(key) == 230 and key[M.VIDEO_BURST - 1] < 0.01 and
      0.8 * want <= key[-1] <= want + 0.05,
      (len(key), key[M.VIDEO_BURST - 1], key[-1]))
check("...typing's small picture (20 pieces) goes at once",
      len(typing) == 20 and typing[-1] < 0.01, typing[-1:])
plain = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
wide = M.call_socket()
check("a call's socket asks for 1 MB each way (more than the system's "
      "own, where the system allows it)",
      all(wide.getsockopt(socket.SOL_SOCKET, o) >=
          plain.getsockopt(socket.SOL_SOCKET, o)
          for o in (socket.SO_RCVBUF, socket.SO_SNDBUF)) and
      not wide.getblocking(),
      [wide.getsockopt(socket.SOL_SOCKET, o) for o in
       (socket.SO_RCVBUF, socket.SO_SNDBUF)])
plain.close()
wide.close()

print("\nSomeone leaving while new tiles are shown")
survived = []
for _attempt in range(3):
    recv = M.VideoReceiver(on_key=lambda *a: None)
    recv.start()
    done = threading.Event()

    def new_tiles(recv=recv, done=done):
        n = 0
        while not done.is_set():
            recv.show((f"tile{n}", 1), "v", (10, 10))
            n += 1
    shower = threading.Thread(target=new_tiles)
    shower.start()
    for i in range(3000):
        if not recv.is_alive():
            break
        recv.forget(("gone", i))
    time.sleep(0.2)
    done.set()
    shower.join()
    survived.append(recv.is_alive())
    recv.stop()
check("the pictures' thread goes on (it forgets the one who left while the "
      "screen adds tiles)", all(survived), survived)

print("\nA phone's codecs, when Java cannot be asked (17.1)")
asked = []
saved = M.IS_ANDROID, M.android_video_codecs, M._video_call_java
M.IS_ANDROID = True
M._VIDEO_CAN.pop("dec", None)
M.android_video_codecs = lambda which: asked.append(which) or None
first = M.video_decoders()
M.android_video_codecs = lambda which: asked.append(which) or ["hevc", "h264"]
second = M.video_decoders()
check("a phone whose Java could not be asked has no video for now, and is "
      "asked again: that answer is not kept", first == [] and
      second == ["hevc", "h264"] and len(asked) == 2, (first, second, asked))


class OlderJava:
    @staticmethod
    def codecs(encoders):
        return "hevc"            # a VideoCall that left H.264 out


M.IS_ANDROID, M.android_video_codecs = saved[0], saved[1]
M._video_call_java = lambda: OlderJava
check("...and H.264 is always among a phone's codecs, which every phone "
      "codes", M.android_video_codecs("decoders") == ["hevc", "h264"])
M._video_call_java = saved[2]
M._VIDEO_CAN.pop("dec", None)

print("\nA phone's decoder, and the self-test's camera check (17.2.1)")
# These are of the decoder's pictures as text, RGBA made in Java: what a
# video message's player asks for, and from 18.2 what a call falls back
# to where the phone's chip cannot draw I420 rows.
PICTURE = "4:2:" + M.b64e(bytes(32))        # 4 × 2 RGBA, as Java gives it


class StandInDecoder:
    """VideoCall.Decoder's decode, in Python: `room` pictures in at once,
    each done `cost` seconds after the one before it, handed out on a
    later call; "!" when there is no room (and full() says so, 22.0).
    `offered`: every picture handed in, taken or not."""

    def __init__(self, room=2, cost=0.01):
        self.room, self.cost = room, cost
        self.queue, self.ready, self.done_at, self.handed = [], [], 0.0, []
        self.made, self.offered, self.no_room = 0, 0, False

    def pictures(self):
        return self.made

    @staticmethod
    def refused():
        return "no room in the decoder"

    def full(self):
        return self.no_room

    def decode(self, b64, w, h, fill):
        now = time.monotonic()
        while self.queue and self.done_at <= now:
            self.queue.pop(0)
            self.ready.append(PICTURE)
            self.made += 1
            self.done_at += self.cost
        if b64:
            self.offered += 1
            self.no_room = len(self.queue) >= self.room
            if self.no_room:
                return "!"
            if not self.queue:
                self.done_at = now + self.cost
            self.queue.append(b64)
            self.handed.append(b64)
        out = self.ready[-1] if self.ready else ""
        self.ready.clear()
        return out


class StandInCoder:
    """The camera's 24 pictures, as AndroidVideoCoder.poll gives them: the
    first a key frame (a phone's next is 10 s later)."""
    error = ""

    def __init__(self):
        self.frames = [(0, "h264", i == 0, bytes([i]) * 50)
                       for i in range(24)]

    def set_plan(self, plan, codec):
        pass

    def poll(self, wait):
        out, self.frames = self.frames, []
        return out

    def close(self):
        pass


def phone_decoder(java, rows=False):
    dec = object.__new__(M.AndroidVideoDecoder)   # no Java to make one
    dec._java, dec.codec, dec.rows = java, "h264", rows
    return dec


TRIES, WAIT = M.AndroidVideoDecoder.ROOM_TRIES, M.AndroidVideoDecoder.ROOM_WAIT
java = StandInDecoder()
dec = phone_decoder(java)
first = dec.decode(b"key", (4, 2), False)
java.queue = ["a", "b"]                            # the decoder busy
java.done_at = time.monotonic() + 60
began = time.monotonic()
try:
    dec.decode(b"next", (4, 2), False)
    refused = False
except ValueError:
    refused = True
waited = time.monotonic() - began
check("a picture the phone's decoder has no room for is handed in again, "
      "a few ms apart (22.0); with still no room after the last try it is "
      "refused as a damaged one is, so the call waits for a key frame",
      first is None and refused and java.handed == [M.b64e(b"key")] and
      java.offered == 1 + TRIES + 1 and TRIES * WAIT <= waited < 1.0,
      (java.offered, waited))
java.queue, java.ready = [], [PICTURE]
check("...and nothing handed in gives what came out late",
      dec.decode(b"", (4, 2), False) == (bytes(32), 4, 2, "rgba") and
      java.handed == [M.b64e(b"key")])
java = StandInDecoder(room=1, cost=0.025)
dec = phone_decoder(java)
dec.decode(b"one", (4, 2), False)                  # in; done 25 ms on
got = dec.decode(b"two", (4, 2), False)            # no room until then
check("22.0: one the decoder has no room for while it is still busy with "
      "the one before goes in a few ms later, and the picture it made "
      "meanwhile comes back",
      java.handed == [M.b64e(b"one"), M.b64e(b"two")] and
      got == (bytes(32), 4, 2, "rgba") and 2 < java.offered < 2 + TRIES,
      (java.handed, got, java.offered))


class DamagedDecoder(StandInDecoder):
    """A decoder that refuses every picture as damaged: room is not why."""

    @staticmethod
    def refused():
        return "java.lang.IllegalStateException"

    def decode(self, b64, w, h, fill):
        self.offered += bool(b64)
        return "!" if b64 else ""


java = DamagedDecoder()
try:
    phone_decoder(java).decode(b"bad", (4, 2), False)
    why = ""
except ValueError as exc:
    why = str(exc)
check("...a damaged one is refused at once, and never handed in again",
      java.offered == 1 and why == "java.lang.IllegalStateException",
      (java.offered, why))

said = []
verdict = M._selftest_camera(lambda *a: said.append(a) or a[1],
                             StandInCoder(),
                             phone_decoder(StandInDecoder(cost=0.5)), pace=0)
check("the self-test's camera, handed over all at once as 17.2.0's was: "
      "a refusal, then nothing but the next key frame, and it fails, "
      "saying why the decoder refused",
      verdict == "FAIL" and
      " 1 refused (no room in the decoder)" in said[-1][2], said)
said.clear()
verdict = M._selftest_camera(lambda *a: said.append(a) or a[1],
                             StandInCoder(), phone_decoder(StandInDecoder()),
                             pace=0.025)
check("...at a call's pace every picture comes back, the last ones waited "
      "for", verdict == "PASS" and said[-1][2] ==
      "24 coded, 24 decoded, 0 refused", said)
said.clear()
verdict = M._selftest_camera(lambda *a: said.append(a) or a[1],
                             StandInCoder(),
                             phone_decoder(StandInDecoder(cost=0.06)),
                             pace=1 / 24)
check("22.0: a decoder slower than the pictures come (Android 16's "
      "emulator, Devices run 68: \"no room in the decoder\", 7 of 26 "
      "decoded) is waited for, and every picture comes back",
      verdict == "PASS" and said[-1][2] == "24 coded, 24 decoded, 0 refused",
      said)
said.clear()
M.AndroidVideoDecoder.ROOM_TRIES = 0                  # as before 22.0
try:
    verdict = M._selftest_camera(lambda *a: said.append(a) or a[1],
                                 StandInCoder(),
                                 phone_decoder(StandInDecoder(cost=0.06)),
                                 pace=1 / 24)
finally:
    M.AndroidVideoDecoder.ROOM_TRIES = TRIES
check("...where a picture given up at once failed it, as on that run",
      verdict == "FAIL" and "1 refused (no room in the decoder)" in
      said[-1][2], said)


class PairsDecoder(StandInDecoder):
    """An emulator's decoder (Devices runs 22 and 23, API 36): slower than
    the pace, so two pictures are done between one ask and the next."""

    def decode(self, b64, w, h, fill):
        if b64:
            self.handed.append(b64)
        done = len(self.handed) - self.made
        if done < 2 and b64:
            return ""
        self.made += done
        return PICTURE if done else ""


said.clear()
verdict = M._selftest_camera(lambda *a: said.append(a) or a[1],
                             StandInCoder(), phone_decoder(PairsDecoder()),
                             pace=0.005)
check("a decoder that makes two pictures between asks lost none: the "
      "self-test counts what was decoded, not what was handed out to draw "
      "(18.1; it failed an emulator on \"17 decoded\" of 24)",
      verdict == "PASS" and said[-1][2] ==
      "24 coded, 24 decoded, 0 refused, 12 drawn", said)



print("\nA phone's pictures as the decoder's own rows (18.2)")
import re                                                     # noqa: E402
from pathlib import Path                                      # noqa: E402
M.YuvPicture.usable = True        # a phone's, as it starts (22.0: not a
#                                   computer's, which starts unknown)
W, H = 64, 48
RED, BLUE = (81, 90, 240), (41, 240, 110)           # Y, U, V (BT.601)


def i420(top, foot):
    """A W × H picture of two halves as VideoCall.i420 packs it: its
    size, the rows of Y, then for each two rows U beside V."""
    y = bytes([top[0]]) * (W * H // 2) + bytes([foot[0]]) * (W * H // 2)
    under = b"".join(
        bytes([c[1]]) * (W // 2) + bytes([c[2]]) * (W // 2)
        for c in [top] * (H // 4) + [foot] * (H // 4))
    return M.struct.pack("!HH", W, H) + y + under


class RowsDecoder:
    """VideoCall.Decoder's planes, in Python: bytes in, the last
    picture's rows out (none where it is not drawn; one byte: refused)."""

    def __init__(self):
        self.calls, self.busy = [], False

    def planes(self, data, draw, most):
        self.calls.append((data, draw, most))
        if self.busy and data:              # no room for a picture handed in
            return bytes(1)
        return i420(RED, BLUE) if draw else b""

    @staticmethod
    def refused():
        return "no room in the decoder"

    def full(self):
        return self.busy

    def decode(self, *_a):
        raise AssertionError("the text path, though rows can be drawn")


class SoonFreeRows(RowsDecoder):
    """22.0: no room for a picture's first two tries, then room."""

    def __init__(self):
        super().__init__()
        self.left = 2

    def planes(self, data, draw, most):
        self.busy = bool(data) and self.left > 0
        self.left -= self.busy
        return super().planes(data, draw, most)


java = RowsDecoder()
dec = phone_decoder(java, rows=True)
got = dec.decode(b"coded", (360, 640), True)
check("a call's decoder on a phone is handed bytes and gives its rows back as "
      "bytes: no text, and the shorter side wanted said",
      java.calls == [(b"coded", True, 360)] and got is not None and
      got[1:] == (W, H, "i420") and len(got[0]) == W * H * 3 // 2,
      (java.calls, got and got[1:]))
check("...a picture decoded and not drawn copies nothing",
      dec.decode(b"late", None, True) is None and
      java.calls[-1] == (b"late", False, 0))
java.busy = True
try:
    dec.decode(b"next", (360, 640), True)
    refused = ""
except ValueError as exc:
    refused = str(exc)
check("...and one it still has no room for after its last try (22.0) is "
      "refused as before, saying why",
      refused == "no room in the decoder" and
      [c[0] for c in java.calls].count(b"next") == 1 + TRIES, refused)
java = SoonFreeRows()
got = phone_decoder(java, rows=True).decode(b"next", (360, 640), True)
check("...one it has room for a few ms later goes in, its rows back",
      got is not None and got[1:] == (W, H, "i420") and
      [c[0] for c in java.calls].count(b"next") == 3,
      [c[0] for c in java.calls])
check("rows that are not the size their header says are no picture",
      M.unpack_planes(i420(RED, BLUE)[:-1]) is None and
      M.unpack_planes(b"") is None and
      M.unpack_planes(bytes(4)) is None)
rows = M.unpack_planes(i420(RED, BLUE))[0]
picture = M.YuvPicture(W, H)
picture.draw(rows)
pixels = picture.texture.pixels


def pixel(col, row):                   # row 0: the texture's lowest row
    at = (row * W + col) * 4
    return tuple(pixels[at:at + 3])


def near(colour, wanted):
    return all(abs(a - b) <= 6 for a, b in zip(colour, wanted))


check("the graphics chip makes the colours of them (BT.601): red is red, "
      "blue is blue, at the size of the picture",
      tuple(picture.texture.size) == (W, H) and
      near(pixel(5, H - 2), (255, 0, 0)) and
      near(pixel(W - 5, 2), (0, 0, 255)),
      (pixel(5, H - 2), pixel(W - 5, 2)))
check("...the right way up for a tile to show as it is: the picture's "
      "top half above its lower half, and no flip asked for",
      near(pixel(W // 2, H - 4), (255, 0, 0)) and
      near(pixel(W // 2, 3), (0, 0, 255)) and
      tuple(picture.texture.tex_coords) ==
      (0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0))
check("...and no plane bleeds into its neighbour at the picture's edges",
      all(near(pixel(c, H - 1), (255, 0, 0)) and
          near(pixel(c, 0), (0, 0, 255)) for c in (0, W // 2 - 1,
                                                  W // 2, W - 1)),
      [pixel(c, r) for r in (H - 1, 0) for c in (0, W // 2, W - 1)])


class RowsReceiver:
    """A VideoReceiver's latest, for a CallVideo's tick."""
    serial = 1

    def latest(self, _who, _track):
        return (self.serial, rows, W, H, "i420")

    def show(self, *_a):
        pass

    def stop(self):
        pass


class Tile:
    size = (W, H)
    refreshed = asked = 0

    def refresh(self):
        self.refreshed += 1

    class canvas:                                   # noqa: N801
        @staticmethod
        def ask_update():
            Tile.asked += 1


textures = {}
layer = M.CallVideo("me", textures, on_key=lambda *a: None,
                    on_failed=lambda *a: None)
layer.receiver.stop()
layer.receiver = RowsReceiver()
tile = Tile()
layer.view = {("ann", "v"): tile}
layer.tick()
first = textures.get(("ann", "v"))
layer.receiver.serial = 2
layer.tick()
check("a call shows them in the tile's own texture: made at the first "
      "picture, drawn into at the next",
      first is not None and tuple(first.size) == (W, H) and
      textures[("ann", "v")] is first and tile.refreshed == 1 and
      Tile.asked == 1, (first, tile.refreshed, Tile.asked))
real_picture = M.YuvPicture.__init__


def no_shader(self, *_a):
    raise RuntimeError("the picture's shader did not compile")


M.YuvPicture.__init__ = no_shader
layer.view = {("bea", "v"): tile}
layer.tick()                                        # must not raise
M.YuvPicture.__init__ = real_picture
check("a chip that refuses the shader is said once, and the phone's "
      "decoders are asked for RGBA as before from then on",
      ("bea", "v") not in textures and M.YuvPicture.usable is False)
text_java = StandInDecoder()
text_java.ready = [PICTURE]
check("...as text, the way 18.1 did it",
      phone_decoder(text_java, rows=True).decode(b"", (4, 2), False) ==
      (bytes(32), 4, 2, "rgba"))
M.YuvPicture.usable = True
layer.close()
said.clear()
drawer = threading.Thread(target=lambda: M._selftest_draw(
    lambda *a: said.append(a) or a[1]))
drawer.start()                # the check waits; the UI thread draws
while drawer.is_alive():
    M.Clock.tick()
    time.sleep(0.01)
check("the self-test has the device's own chip draw red over blue and "
      "reads it back (the emulators run it)",
      len(said) == 1 and said[0][:2] == ("video-draw", "PASS") and
      "red drawn (25" in said[0][2], said)
said.clear()
M.YuvPicture.__init__ = no_shader
drawer = threading.Thread(target=lambda: M._selftest_draw(
    lambda *a: said.append(a) or a[1]))
drawer.start()
while drawer.is_alive():
    M.Clock.tick()
    time.sleep(0.01)
M.YuvPicture.__init__ = real_picture
check("...and fails, saying why, on one that refuses",
      said[0][:2] == ("video-draw", "FAIL") and "shader" in said[0][2],
      said)


print("\n21.0 (NEXT29): each picture drawn as it comes")


class RgbaReceiver(RowsReceiver):
    def latest(self, _who, _track):
        return (self.serial, bytes(W * H * 4), W, H, "rgba")


layer = M.CallVideo("me", {}, on_key=lambda *a: None,
                    on_failed=lambda *a: None)
layer._clock.cancel()             # its 30 ticks a second: the push alone
layer.DRAW_MOST = 10              # a slow cap, to see it hold: each of the
#                                   clock's ticks here waits a 60th itself
layer.receiver.stop()
layer.receiver = RgbaReceiver()
layer.view = {("ann", "v"): Tile()}
layer.receiver.serial = 5
layer._soon()                     # (the receiver's thread) one is ready
M.Clock.tick()
first = layer._drawn.get(("ann", "v"))
M.Clock.tick()                    # the clock's time is its last tick's
layer._ticked = time.monotonic()  # as if one were drawn just now
layer.receiver.serial = 6
layer._soon()                     # and the next at once
M.Clock.tick()
soon = layer._drawn.get(("ann", "v"))
time.sleep(1.2 / layer.DRAW_MOST)
M.Clock.tick()
check("a picture ready is drawn at the UI thread's next frame (it waited "
      "for the next of 30 ticks a second), the one after it no sooner "
      "than DRAW_MOST a second allows",
      first == 5 and soon == 5 and layer._drawn.get(("ann", "v")) == 6,
      (first, soon, layer._drawn))
check("...a computer draws 60 a second at most, a phone 30",
      M.CallVideo.DRAW_MOST == (30 if M.IS_MOBILE else 60))
layer.close()


class OnePicture:
    codec = "h264"

    def decode(self, _data, box, _fill):
        return (bytes(W * H * 4), W, H, "rgba")


pings = []
receiver = M.VideoReceiver(lambda *a: None, decoder=lambda _c: OnePicture(),
                           on_picture=lambda: pings.append(1))
receiver.show("ann", "v", (W, H))
receiver._decode("ann", "v", "h264", b"a picture")
check("...the receiver says so as each one is decoded",
      pings == [1] and receiver.latest("ann", "v")[0] == 1, pings)


class BothWays(RowsDecoder):
    """A phone's decoder asked either way, as the self-test compares
    them: rows, or text."""
    asked = []

    def planes(self, data, draw, most):
        BothWays.asked.append("rows")
        return super().planes(data, draw, most)

    def decode(self, b64, w, h, fill):
        BothWays.asked.append("text")
        return PICTURE

    def close(self):
        pass


real_maker = M.android_video_decoder
M.android_video_decoder = lambda codec, rows=False: phone_decoder(
    BothWays(), rows)
told = M._selftest_paths([(0, "h264", True, b"k"), (0, "h264", False, b"p")],
                         pace=0)
M.android_video_decoder = real_maker
check("...and it times a picture both ways on the device, for the log: "
      "the rows' way and 18.1's text, each with a decoder of its own",
      re.fullmatch(r"a picture for a phone's tile: \d+\.\d ms as rows, "
                   r"\d+\.\d ms as text", told) and
      BothWays.asked == ["rows", "rows", "text", "text"] and
      M.YuvPicture.usable is True, (told, BothWays.asked))
java_source = (Path(sys.argv[1]).resolve().parent / "android" /
               "VideoCall.java").read_text(encoding="utf-8")
check("VideoCall.java (compiled by CI alone) has the rows' side of it: "
      "bytes in and out, the picture's crop, and no sum for any pixel",
      "public byte[] planes(byte[] data, boolean draw, int most)"
      in java_source and "static byte[] i420(Image image, int most)"
      in java_source and "image.getCropRect()" in java_source and
      "out = i420(image, most);" in java_source)

print("\nA phone's camera, which way up (18.1)")
# VideoCall.java is compiled by CI alone; its turns are read here.
import re                                                     # noqa: E402
from pathlib import Path                                      # noqa: E402

java = (Path(__file__).resolve().parent.parent / "android"
        / "VideoCall.java").read_text("utf-8")
check("the self-test's count of pictures decoded is Android's decoder's "
      "own: one for each picture it releases, drawn or not",
      "pictures++;" in java.split("class Decoder")[1] and
      "public int pictures()" in java)


def java_rule(name):
    """What the one-line method `name` returns, as Python."""
    body = re.search(r"\b%s\([^)]*\) \{\s*return (.+?);\s*\}" % name,
                     java, re.S).group(1)
    body = re.sub(r"(\w+) \? (.+?) : (.+)", r"(\2) if \1 else (\3)", body)
    return lambda **names: eval(body, {}, names)      # the file's own text


sent, lying = java_rule("sentTurn"), java_rule("lying")
# Android's rule for an upright picture: the camera's own turn (which the
# matrix it hands over has made already), and how the phone is held, the
# other way round for a front camera.
wrong = [(camera, front, held)
         for camera in (0, 90, 180, 270) for front in (False, True)
         for held in (0, 90, 180, 270)
         if (camera + sent(front=front, held=held)) % 360 !=
         (camera + (-held if front else held)) % 360]
check("the picture sent is turned by how the phone is held alone: with "
      "the turn Android has made already, that is Android's own rule for "
      "an upright picture, for every camera", not wrong, wrong)
check("...so a phone held upright sends an upright picture, and one "
      "turned on its side a lying one, upright still",
      lying(sensor=90, turn=sent(front=False, held=0)) and
      lying(sensor=270, turn=sent(front=True, held=0)) and
      not lying(sensor=90, turn=sent(front=False, held=90)) and
      not lying(sensor=270, turn=sent(front=True, held=270)))
check("...the camera's own turn is not made a second time (18.0.2: a "
      "picture on its side, squeezed), and the front camera's mirroring "
      "is taken out of what is sent and kept in this phone's own tile",
      "draw(sentTurn(), front)" in java and
      "draw(shownTurn(), false)" in java and
      "Matrix.setRotateM(pos, 0, -turn" in java and
      not re.search(r"sensor[^;]*\+ turn \+ 360", java))


class TurnedCoder(StandInCoder):
    def facts(self):
        return "front camera, sensor 270, held 0, page 0, from 1280x720: " \
               "352x640"


said.clear()
M._selftest_camera(lambda *a: said.append(a) or a[1], TurnedCoder(),
                   phone_decoder(StandInDecoder()), pace=0.025)
check("the self-test says which camera, its turns and the size coded",
      said[-1][2].endswith("0 refused; front camera, sensor 270, held 0, "
                           "page 0, from 1280x720: 352x640"), said)

print("\nA device that falls behind shows fewer pictures, not older "
      "ones (18.1)")


class CountingDecoder:
    """A phone's decoder as the receiver uses it: what it was given, and
    for what tile. `after`: how many asks later a picture comes out."""
    codec, hands_out_late = "h264", True

    def __init__(self, after=0):
        self.given, self.after, self.wait = [], after, None

    def decode(self, data, box, fill):
        self.given.append((bytes(data), box))
        if box is None:
            return None
        if data:
            self.wait = self.after
        if self.wait is None or self.wait > 0:
            self.wait = None if self.wait is None else self.wait - 1
            return None
        self.wait = None
        return (b"rgba", box[0], box[1], "rgba")


def whole_picture(number, key=False):
    flags = M.VIDEO_KEY if key else 0
    return M._VIDEO_PIECE.pack(1, flags | M.VIDEO_START, number, 0, 1) + b"p"


made = CountingDecoder()
behind = M.VideoReceiver(on_key=lambda *a: None, decoder=lambda codec: made)
behind.show("ann", "v", (360, 640))
now = time.monotonic()
behind._piece("ann", "v", whole_picture(0, key=True), now, 0.0)
first = behind.latest("ann", "v")
behind._piece("ann", "v", whole_picture(1), now, M.VIDEO_LATE + 0.2)
check("a picture in time is decoded for its tile and shown",
      first is not None and made.given[0] == (b"p", (360, 640)), made.given)
check("...one that waited longer than a picture may is decoded, as the "
      "next one needs it, and not made ready for the screen: nothing "
      "older than the last is shown",
      made.given[1] == (b"p", None) and behind.latest("ann", "v") == first,
      made.given)
behind._piece("ann", "v", whole_picture(2), now, 0.01)
check("...and the next in time is shown again",
      behind.latest("ann", "v")[0] == first[0] + 1)
check("...the one too late is counted, for the call's meter (18.2)",
      behind.late == 1, behind.late)
# 20.0: a device on which even decoding alone is too slow (an older
# phone): every picture was late, none was drawn, the picture stood still.
asked, strained = [], []
old_phone = M.VideoReceiver(on_key=lambda *a: asked.append(a),
                            decoder=lambda codec: CountingDecoder(),
                            on_strain=lambda: strained.append(1))
old_phone.show("ann", "v", (360, 640))
old_phone._piece("ann", "v", whole_picture(0, key=True), now, 0.0)
shown = old_phone.latest("ann", "v")
for n in range(5):                      # five more wait behind this one
    old_phone.put("ann", "v", whole_picture(2 + n))
old_phone.put("bob", "v", whole_picture(0, key=True))    # another's
old_phone._piece("ann", "v", whole_picture(1), now, old_phone.SKIP + 0.1)
check("a second behind, what waits of that picture is let go (another "
      "person's is kept) and a key frame asked for at once",
      old_phone._inbox.qsize() == 1 and asked == [("ann", "v", 0)] and
      old_phone.skips == 1 and old_phone.latest("ann", "v") == shown,
      (old_phone._inbox.qsize(), asked, old_phone.skips))
old_phone._piece("ann", "v", whole_picture(8), now + 0.1, 0.0)
check("...the pictures that follow wait for the key frame",
      old_phone.latest("ann", "v") == shown)
old_phone._piece("ann", "v", whole_picture(9, key=True), now + 0.2, 0.0)
check("...which is shown as it comes: the picture moves again, from now",
      old_phone.latest("ann", "v")[0] == shown[0] + 1 and
      old_phone.ease == 1 and not strained)
old_phone._piece("ann", "v", whole_picture(10), now + 5,
                 old_phone.SKIP + 0.1)
check("let go twice within half a minute: a picture half the size is "
      "asked for, and whoever says what this device shows is told",
      old_phone.ease == 2 and strained == [1] and old_phone.skips == 2,
      (old_phone.ease, strained))
old_phone._piece("ann", "v", whole_picture(11, key=True), now + 6, 0.0)
for at in (40, 45, 80, 85, 120, 125):
    old_phone._piece("ann", "v", whole_picture(at), now + at,
                     old_phone.SKIP + 0.1)
    old_phone._piece("ann", "v", whole_picture(at + 1, key=True),
                     now + at + 1, 0.0)
check("...a quarter at the least, however often after that",
      old_phone.ease == 4 and len(strained) == 2, (old_phone.ease, strained))
slow = CountingDecoder(after=2)
asking = M.VideoReceiver(on_key=lambda *a: None, decoder=lambda codec: slow)
asking.show("ann", "v", (360, 640))
asking._piece("ann", "v", whole_picture(0, key=True), now, 0.0)
check("a phone's decoder, which hands a picture out a moment after it is "
      "given one, is asked again at once while nothing else waits: the "
      "picture is shown now, not with the next one",
      asking.latest("ann", "v") is not None and
      [g[0] for g in slow.given] == [b"p", b"", b""], slow.given)
slow.given.clear()
asking.put("ann", "v", whole_picture(5))         # another already waits
asking._piece("ann", "v", whole_picture(1), now, 0.0)
check("...with another picture waiting, that one is not kept waiting",
      [g[0] for g in slow.given] == [b"p"], slow.given)
real_android = M.IS_ANDROID
M.IS_ANDROID = True
try:
    box = M.video_box((1080, 2200), "v")
    check("a phone asks for, and draws, another's camera at 360 lines at "
          "the most, a shared screen at 720, in the tile's shape",
          box[0] == 360 and abs(box[1] - 2200 / 3) < 0.01 and
          M.video_box((1080, 2200), "s")[0] == 720 and
          M.video_box((300, 500), "v") == (300, 500) and
          M.video_layer_for(1000) == 1 and M.video_layer_for(150) == 0,
          box)
    # 18.2: the phone's owner may raise it (Settings › Calls).
    M.save_pref("phone_picture", 480)
    check("...or what its owner chose: 480 lines of a camera, a shared "
          "screen as before, a room's picture still the middle size",
          M.phone_picture() == 480 and
          M.video_box((1080, 2200), "v")[0] == 480 and
          M.video_box((1080, 2200), "s")[0] == 720 and
          M.video_layer_for(1000) == 1)
    M.save_pref("phone_picture", 720)
    check("...at 720 a room's largest picture too",
          M.video_box((1080, 2200), "v")[0] == 720 and
          M.video_layer_for(1000) == 2 and M.video_layer_for(150) == 0)
    M.save_pref("phone_picture", 1080)
    check("...and a size it does not offer is not taken: 360",
          M.phone_picture() == 360 and
          M.video_box((1080, 2200), "v")[0] == 360)
finally:
    M.IS_ANDROID = real_android
    M.save_pref("phone_picture", None)
check("...a computer, which turns pictures over in time, as large as "
      "its tile", M.video_box((1080, 2200), "v") == (1080, 2200) and
      M.video_layer_for(1000) == 2)
check("...and a phone's decoder and coder give their pictures up at "
      "once: the decoder asked not to hold any back, the coders' taken "
      "a moment after each picture",
      "KEY_LOW_LATENCY" in java and
      "handler.postDelayed(takeCoded, 8)" in java)
decoder = java.split("class Decoder")[1]
check("...and its first picture, the key frame, waits for a decoder just "
      "started (Devices run 25: refused after 2 ms, and no picture after "
      "it could be decoded); once (22.0): handed in again after no room, "
      "2 ms as the rest, Python waiting between",
      "long waitUs = at == 0 && !full ? 100000 : 2000;" in decoder and
      "codec.dequeueInputBuffer(waitUs)" in decoder and
      "full = in < 0;" in decoder and "public boolean full()" in decoder and
      # at first, and after a fault (both ways): a fault is not no room
      decoder.count("full = false;") == 3 and
      "public String refused()" in decoder and
      decoder.count("!feed(data)") == 2)     # the text's way and the rows'
check("...asked only where the decoder says it can, and made again "
      "without if it still refuses: one asked for what it cannot do "
      "decoded nothing at all (Devices run 24, Android 11)",
      "FEATURE_LowLatency" in decoder and
      decoder.index("started(mime, true)") <
      decoder.index("catch (Exception refused)") <
      decoder.index("started(mime, false)") and
      "codec.release();\n                throw error;" in decoder)

sound = (Path(__file__).resolve().parent.parent / "android"
         / "CallAudio.java").read_text("utf-8")
check("a phone's speaker (18.1) is asked for Android's low-latency path, "
      "holds 40 ms of sound to begin with, not all it can, and is given "
      "more only when it runs dry twice in a second",
      "PERFORMANCE_MODE_LOW_LATENCY" in sound and
      "setBufferSizeInFrames(\n                    Math.min(depthMost, "
      "rateHz * 40 / 1000))" in sound and
      "gaps - gapsThen >= 2" in sound and "tune();" in sound)

if M._pyav() is None:
    print("\nNo PyAV here: what a computer without it says")
    check("the camera says what is missing",
          "PyAV" in M.call_video_why_not("v"))
    finish()

print("\nCoding and decoding (PyAV)")
check("this computer decodes H.264, HEVC and AV1 and codes H.264",
      M.video_decoders() == ["av1", "hevc", "h264"] and
      M.video_encoders() == ["h264"],
      (M.video_decoders(), M.video_encoders()))
source = M.video_sources("camera")[0]
coder = M.FfmpegVideoCoder(source)
coder.set_plan([(layer,) + spec for layer, spec in enumerate(layers)],
               "h264")
pictures, t0 = [], time.monotonic()
while time.monotonic() - t0 < 2.0:
    pictures += coder.poll(0.5)
by_layer = {n: [p for p in pictures if p[0] == n] for n in range(3)}
rates = {n: len(v) / 2.0 for n, v in by_layer.items()}
check("the camera coded at three sizes at once, each at its own rate",
      13 <= rates[0] <= 17 and 26 <= rates[1] <= 32 and 26 <= rates[2] <= 32,
      rates)
check("each size starts with a key frame, and has no other unasked",
      all(v and v[0][2] and not any(p[2] for p in v[1:])
          for v in by_layer.values()))
coder.ask_key(2)
later = []
while not later:
    later = [p for p in coder.poll(0.5) if p[0] == 2]
check("a key frame when asked", later[0][2])
dec = M.FfmpegDecoder("h264")
out = None
for _layer, _c, _k, data in by_layer[2]:
    out = dec.decode(data, (640, 360), True) or out
check("decoded and drawn at its tile's size", out is not None and
      out[1:] == (640, 360, "rgb") and len(out[0]) == 640 * 360 * 3,
      out and out[1:])
odd = M.FfmpegDecoder("h264")
for _layer, _c, _k, data in by_layer[1]:
    got = odd.decode(data, (100, 75), True)
check("a size whose rows FFmpeg pads comes out unpadded",
      got is not None and len(got[0]) == got[1] * got[2] * 3, got and got[1:])
kbits = {n: sum(len(p[3]) for p in v) * 8 / 2000 for n, v in by_layer.items()}
check("each size near its bitrate (kbit/s, the first second's key frame "
      "included)", kbits[2] < 2500 * 1.6 and kbits[1] < 625 * 1.6 and
      kbits[0] < 208 * 2.2, {n: round(k) for n, k in kbits.items()})
preview = coder.preview((160, 120))
check("this device's own picture, small, for its tile",
      preview is not None and preview[2:4] == (212, 120), preview and
      preview[2:4])

print("\nThe coder (19.0, V2)")
check("what is really sent, for the call's meter: the largest size, at the "
      "rate the camera gives",
      coder.sent() == (1280, 720, 30) and coder.capture.gave ==
      (1280, 720, 30), (coder.sent(), coder.capture.gave))
used = coder._coders[2][0]
check("a graphics chip's H.264 coders tried first; here (no chip) each "
      "failed and is not tried again; x264 codes",
      used.name == "libx264" and {"h264_nvenc", "h264_qsv", "h264_amf",
                                  "h264_videotoolbox"} <=
      M._VIDEO_CAN.get("bad", set()), (used.name, M._VIDEO_CAN.get("bad")))
sps = next((nal for _l, _c, key, data in by_layer[2] if key
            for nal in M.annexb_nals(data) if nal[0] & 0x1F == 7), b"")
check("x264's high profile (18.2: baseline) and its best setting first",
      sps[1:2] == bytes([100]) and used.preset == 0 and
      M.X264_PRESETS[0] == "veryfast", sps[1:2])
held, now = coder._coders[2], time.monotonic()
held[0].cost = 0.9 / held[0].fps
coder._pace(2, held, now)
waited = coder._coders[2] is held
coder._pace(2, held, now + 1.1)
faster = coder._coders[2][0]
check("a computer too slow for it (a picture in more than half its frame's "
      "time, for a second) steps to the next faster setting, remembered "
      "for that size",
      waited and faster is not used and faster.preset == 1 and
      M._VIDEO_CAN["x264"][((1280, 720), 30)] == 1)
quick = coder._coders[2]
quick[0].cost = 0.1 / quick[0].fps
coder._pace(2, quick, now + 2.0)
coder._pace(2, quick, now + 2.0 + M.X264_PATIENCE + 0.1)
check("...and back to the better one after a while with time to spare",
      coder._coders[2][0].preset == 0)
coder.close()
frame = M.VideoCapture(M.video_sources("screen")[0])
frame.start()
still = frame.next_frame(0, 3.0)[1]
frame.stop()
spent = {}
for screen in (True, False):
    enc = M.FfmpegEncoder("h264", 1920, 1080, 30, 8000, screen=screen)
    sizes = [len(d) for n in range(30)
             for d, _k in enc.encode(still, n == 0)]
    spent[screen] = sum(sizes[1:])
check("a shared screen is coded for its quality under its ceiling: a still "
      "screen costs a few kilobytes a second, where a fixed bitrate spends "
      "its whole budget on it",
      spent[True] * 5 < spent[False] and spent[True] < 60000, spent)

print("\nA shared screen over mobile data (19.0.1, MOBILE191)")
check("a shared screen's coder holds a quarter of a second of its ceiling "
      "(19.0: a whole second), a camera's a second",
      M.FfmpegEncoder("h264", 1920, 1080, 30, 8000,
                      screen=True).ctx.rc_buffer_size == 2_000_000 and
      M.FfmpegEncoder("h264", 1280, 720, 30, 2500).ctx.rc_buffer_size ==
      2_500_000)
grab = M.VideoCapture(M.video_sources("screen")[0])
grab.start()
first = grab.next_frame(0, 3.0)
time.sleep(0.2)
second = grab.next_frame(first[0], 3.0)[1]
grab.stop()
first = first[1]
check("two captures of a moving screen differ by their signature, the same "
      "one does not", M.frame_signature(first) != M.frame_signature(second)
      and M.frame_signature(first) == M.frame_signature(first))


class StillCapture:
    """A screen that changes only when the test says (its `frame`)."""

    def __init__(self, frame):
        self.frame, self.serial, self.gave, self.error = frame, 0, None, ""

    def next_frame(self, _serial, _timeout):
        time.sleep(1 / 30)
        self.serial += 1
        return self.serial, self.frame

    def stop(self):
        pass


def still_coder(kind, frame):
    coder = M.FfmpegVideoCoder(M.video_sources(kind)[0])
    coder.capture.stop()
    coder.capture = StillCapture(frame)
    coder.set_plan([(0, 1080, 30, 8000)], "h264")
    return coder


coder = still_coder("screen", first)


def polled(seconds):
    """What the coder sends while the screen is polled for `seconds`."""
    out, until = [], time.monotonic() + seconds
    while time.monotonic() < until:
        out += coder.poll(0.5)
    return out


opened = coder.poll(0.5)
settling = polled(M.SCREEN_SETTLE + 0.3)
unchanged = polled(0.7)
coder.capture.frame = second
changed = coder.poll(0.5)
check("a screen that stops changing is coded on for a second at the most "
      "(sharpened; 22.0: till x264 has nothing left to sharpen), then sends "
      "nothing; a change is sent at once, without a key frame",
      len(opened) == 1 and opened[0][2] and 2 <= len(settling) <= 45 and
      not any(p[2] for p in settling) and not unchanged and
      len(changed) == 1 and not changed[0][2],
      (len(opened), len(settling), len(unchanged), [p[2] for p in changed]))
polled(M.SCREEN_SETTLE + 0.3)
coder.ask_key(0)
owed = coder.poll(0.5)
check("a key frame asked for (a picture lost there) is sent though nothing "
      "changed", len(owed) == 1 and owed[0][2])
polled(M.SCREEN_SETTLE + 0.3)
coder._coders[0][2] = time.monotonic() - M.VIDEO_SCREEN_KEY_EVERY - 1
still_due = polled(0.3)
coder.capture.frame = first
due = coder.poll(0.5)
check("its own key frame, once due, waits for a change to send",
      not still_due and len(due) == 1 and due[0][2])
coder.close()
camera = still_coder("camera", first)
coded = [p for _ in range(10) for p in camera.poll(0.5)]
camera.close()
check("a camera is coded every frame, still or not, as before",
      len(coded) >= 9, len(coded))


class Quiet:
    """A decoder that takes every picture and shows none."""
    codec, hands_out_late = "h264", False

    def decode(self, data, box, fill):
        return None


asked_keys = []
recv = M.VideoReceiver(on_key=lambda *a: asked_keys.append(a),
                       decoder=lambda codec: Quiet())
now = time.monotonic()
recv._piece("ann", "s", whole_picture(0, key=True), now, 0.0)
recv._piece("ann", "s", whole_picture(1), now + 0.1, 0.0)
stream = recv._streams[("ann", "s", 0)]
recv._check(now + 120)
recv._piece("ann", "s", whole_picture(2), now + 120, 0.0)
check("still for two minutes, the stream goes on with the next picture: no "
      "key frame asked for (19.0 started again after two seconds, and asked)",
      recv._streams[("ann", "s", 0)] is stream and not stream.need_key and
      not asked_keys and stream.whole == 3, (stream.whole, asked_keys))
recv._piece("ann", "s", whole_picture(9), now + 240, 0.0)
check("…but after a gap where pictures are missing, a key frame first",
      recv._streams[("ann", "s", 0)] is not stream)
recv._check(now + 240 + M.VideoReceiver.GONE + 1)
check("a stream silent for ten minutes is let go",
      ("ann", "s", 0) not in recv._streams)

print("\n21.1: a key frame a viewer can start from (the owner's phone saw no "
      "picture of a PC)")


def ffmpeg_option(coder, option):
    """Whether FFmpeg's `coder` has `option` (None: its libraries not found
    beside PyAV's): an option FFmpeg does not know is ignored unsaid."""
    import ctypes
    import glob
    import av
    base = os.path.dirname(av.__file__)
    found = glob.glob(os.path.join(base, "..", "av.libs", "*")) + \
        glob.glob(os.path.join(base, "*.so*")) + \
        glob.glob(os.path.join(base, "*.dll"))
    util = [p for p in found if "avutil" in os.path.basename(p)]
    codec = [p for p in found if "avcodec" in os.path.basename(p)]
    if not util or not codec:
        return None
    util = ctypes.CDLL(util[0], mode=getattr(ctypes, "RTLD_GLOBAL", 0))
    lib = ctypes.CDLL(codec[0])
    lib.avcodec_find_encoder_by_name.restype = ctypes.c_void_p
    lib.avcodec_find_encoder_by_name.argtypes = [ctypes.c_char_p]
    lib.avcodec_alloc_context3.restype = ctypes.c_void_p
    lib.avcodec_alloc_context3.argtypes = [ctypes.c_void_p]
    util.av_opt_find.restype = ctypes.c_void_p
    util.av_opt_find.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                 ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
    found_coder = lib.avcodec_find_encoder_by_name(coder.encode())
    if not found_coder:
        return None
    ctx = lib.avcodec_alloc_context3(found_coder)
    return bool(util.av_opt_find(ctx, option.encode(), None, 0, 1))


known = {}
for family, coder in (("nvenc", "h264_nvenc"), ("qsv", "h264_qsv"),
                      ("amf", "h264_amf")):
    for option in M._FFMPEG_OPTIONS[family]:
        known[(coder, option)] = ffmpeg_option(coder, option)
asked_idr = {c: M._FFMPEG_OPTIONS[f].get(o) for f, c, o in (
    ("nvenc", "h264_nvenc", "forced-idr"), ("qsv", "h264_qsv", "forced_idr"),
    ("amf", "h264_amf", "forced_idr"))}
if None in known.values():
    print("  (FFmpeg's libraries not found beside PyAV here: its options not "
          "looked up)")
check("a graphics chip's coder (NVIDIA, Intel, AMD) is told to make an IDR "
      "when a key frame is asked for, each option one FFmpeg knows by that "
      "name (FFmpeg ignores, unsaid, one it does not)",
      set(asked_idr.values()) == {"1"} and
      all(v is not False for v in known.values()), (asked_idr, known))


class Packet:
    def __init__(self, key):
        self.is_keyframe = key


class ChipContext:
    """A chip's coder as FFmpeg's context: `keys` says, for each picture
    handed in, the packets that come out (and at the end, the rest)."""

    def __init__(self, *keys):
        self.keys = list(keys)

    def encode(self, frame):
        return [Packet(k) for k in self.keys.pop(0)]


import av                                                  # noqa: E402

M.FfmpegEncoder._prove(av, ChipContext([True], [True], []), 64, 48)
check("a chip's coder is used once it makes a key frame when asked (its "
      "second picture, asked, a key frame like its first)", True)
try:
    M.FfmpegEncoder._prove(av, ChipContext([True], [False], []), 64, 48)
    refused = False
except RuntimeError:
    refused = True
late_ok = True
try:
    M.FfmpegEncoder._prove(av, ChipContext([], [True], [True]), 64, 48)
except RuntimeError:
    late_ok = False
check("...one whose picture asked to be a key frame is not one is not used "
      "(x264 is), and one a picture behind is used", refused and late_ok)


class NoKeys:
    """A chip's coder that makes no key frame when asked (21.0's nvenc)."""
    name, codec, fps, preset = "h264_nvenc", "h264", 30, 0

    def __init__(self, size):
        self.size, self.kbps, self.cost, self.closed = size, 8000, 0.0, False

    def set_kbps(self, kbps):
        self.kbps = kbps

    def encode(self, frame, key):
        return [(b"\x00\x00\x00\x01\x41" + bytes(16), False)]

    def close(self):
        self.closed = True


coder = still_coder("screen", first)
began = coder.poll(0.5)
fake = NoKeys(coder._coders[0][0].size)
coder._coders[0][0] = fake
given = []
for _ in range(M.FfmpegVideoCoder.KEY_OWED_MOST):  # the viewer asks again
    coder.ask_key(0)
    given += coder.poll(0.5)
bad = M._VIDEO_CAN.get("bad", set())
coder.ask_key(0)
after = coder.poll(0.5)
check(f"in a session, a coder asked for a key frame that hands out "
      f"{M.FfmpegVideoCoder.KEY_OWED_MOST} pictures, none a key frame, is "
      f"put aside (and a chip's not used again this run); the next picture "
      f"is a key frame from another",
      began and began[0][2] and not any(p[2] for p in given) and
      fake.closed and "h264_nvenc" in bad and after and after[0][2] and
      coder._coders[0][0].name == "libx264",
      ([p[2] for p in given], fake.closed, sorted(bad), after[:1]))
bad.discard("h264_nvenc")
x264 = [p for _ in range(4) for p in (coder.ask_key(0) or coder.poll(0.5))]
check("...x264, asked, gives a key frame each time and is kept",
      len(x264) == 4 and all(p[2] for p in x264) and
      coder._coders[0][0].name == "libx264")
coder.close()

class Shows(Quiet):
    """A decoder that shows each picture it takes."""

    def decode(self, data, box, fill):
        return (b"\0" * 12, 2, 2, "rgb")


asks = []
waiting = M.VideoReceiver(on_key=lambda *a: asks.append(a),
                          decoder=lambda codec: Shows())
waiting.show("bob", "s", (800, 600), False)
since = waiting._shown[("bob", "s")]
for later in (1.0, 1.6, 2.0, 3.2, 4.7, 7.0, 10.7):
    waiting._check(since + later)
asked_then = len(asks)
waiting._piece("bob", "s", whole_picture(0, key=True), since + 10.8, 0.0)
for later in (23.0, 35.0):
    waiting._check(since + later)
check("a picture shown and none come yet is asked for after 1.5 s, then "
      "twice as long between asks (3, 6, … 12 s: a still screen whose "
      "first picture was lost sent nothing more); no more once one is "
      "decoded", asked_then == 3 and len(asks) == 3 and
      asks[0] == ("bob", "s", 0), asks)
blind = M.VideoReceiver(on_key=lambda *a: asks.append(a),
                        decoder=lambda codec: Quiet())
blind.show("ann", "s", (800, 600), False)
since = blind._shown[("ann", "s")]
blind._piece("ann", "s", whole_picture(0, key=True), since + 0.1, 0.0)
before = len(asks)
blind._check(since + 1.6)
check("...a picture taken in that showed nothing does not count: still "
      "asked for (a decoder waiting for a key frame of its own)",
      len(asks) == before + 1, asks[before:])
blind.show("ann", "s", None)
check("...and hidden, then shown again, it is watched again",
      ("ann", "s") not in blind._decoded and ("ann", "s") not in
      blind._shown)

big = M.VideoAssembler()
now = time.monotonic()
taken = big.put(0, 0, M.VIDEO_MAX_PIECES + 1, 1, M.VIDEO_KEY, b"x", now)
check("a picture of more pieces than a stream carries is lost, and a key "
      "frame wanted (it was dropped unsaid: nothing was asked for)",
      taken is None and big.lost == 1 and big.wants_key and
      big.put(1, 0, 1, 1, M.VIDEO_KEY | M.VIDEO_START, b"k", now) ==
      (1, True, b"k"))
check("a shared screen is at most 3840 across (a phone's decoder takes "
      "4K): three screens side by side are scaled down whole",
      M.video_size(5760, 1080, 1080, M.SCREEN_LONGEST) == (3840, 720) and
      M.video_size(1920, 1080, 1080, M.SCREEN_LONGEST) == (1920, 1080))
java = (Path(sys.argv[1] if len(sys.argv) > 1 else "main.py").resolve()
        .parent / "android" / "VideoCall.java").read_text("utf-8")
check("a phone's decoder is given room for the largest picture a stream "
      "carries, and says so when a picture is larger still",
      "KEY_MAX_INPUT_SIZE, MOST_IN" in java and
      "MOST_IN = 1 << 20" in java and
      1 << 20 >= M.VIDEO_MAX_PIECES * M.VIDEO_PIECE_BYTES and
      "the decoder's room" in java)
plans = []
eng = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                   on_event=lambda kind, value: plans.append(value)
                   if kind == "video_plan" else None)
eng.path, eng.media = "direct", {"flags": 4, "shows": {}}
eng.their_media = {"shows": {"v": (0, 0), "s": (1280, 720)}, "whole": 0,
                   "lost": 0, "decoders": ["h264"]}


def adapt(at, whole=0, lost=0, rtt=None):
    eng.their_media.update(whole=whole, lost=lost)
    eng.rtt_ms = rtt
    eng._adapt_video(at)
    return plans[-1] if plans else None


first_plan = adapt(100.0)
check("a screen drawn at 720 lines (a phone) is still sent at its own "
      "1080 (x264 codes a screen best at its own size), its ceiling 8 "
      "Mbit/s to start", first_plan == ("s", (1080, 30, 8000), "h264"),
      first_plan)
lossy = adapt(102.1, whole=90, lost=10)
check("pictures lost there: a step lower (5 Mbit/s)",
      lossy == ("s", (1080, 30, 5000), "h264"), lossy)
eng.screen_cap = 1500
capped = adapt(104.2, whole=190, lost=10)
check("Data saver there: 1.5 Mbit/s at the most",
      capped == ("s", (1080, 30, 1500), "h264"), capped)
eng.screen_cap = 0
adapt(106.3, whole=290, lost=10, rtt=40)
queued = adapt(108.4, whole=390, lost=10, rtt=300)
check("the way's delay grown from 40 to 300 ms (a queue filling): a step "
      "lower before anything is lost", queued == ("s", (1080, 30, 3000),
                                                     "h264"), queued)
for n in range(3):
    adapt(110.5 + 2.1 * n, whole=490 + 100 * n, lost=10, rtt=45)
check("six clean seconds: a step back up",
      plans[-1] == ("s", (1080, 30, 5000), "h264"), plans[-1])
eng.sock.close()

print("\nSent, received, decoded (threads)")
received = M.VideoReceiver(on_key=lambda *a: asked.append(a))
asked = []
received.start()
received.show("ann", "v", (320, 180))
sent = []
coder = M.FfmpegVideoCoder(source)
coder.set_plan([(1, 360, 30, 500)], "h264")
sender = M.VideoSender("v", coder, lambda layer, flags, payload: (
    sent.append((layer, flags, len(payload))),
    received.put("ann", "v", payload)))
sender.start()
time.sleep(1.5)
sender.stop()
coder.close()
time.sleep(0.2)
latest = received.latest("ann", "v")
check("pieces at most 1,010 bytes, the first of each picture marked",
      sent and max(n for _l, _f, n in sent) <= 1010 and
      sent[0][1] & M.VIDEO_START and sent[0][1] & M.VIDEO_KEY)
check("the other side draws the newest picture", latest is not None and
      latest[2:] == (320, 180, "rgb") and received.pictures >= 35,
      (latest and latest[2:], received.pictures))
check("...and asked for no key frame", asked == [], asked)
received.put("ann", "v", sent and M._VIDEO_PIECE.pack(1, 1, 99999, 0, 2) +
             b"\0" * 10)
received.put("ann", "v", M._VIDEO_PIECE.pack(1, 1, 100001, 0, 1) + b"\0")
time.sleep(0.3)
check("a lost picture asks for a key frame, once", asked[:1] ==
      [("ann", "v", 1)] and len(asked) == 1, asked)
received.stop()

print("\nA group call's pictures, engine to engine")
key_a, key_b = os.urandom(32), os.urandom(32)
room = "a1b2c3d4e5f60718"
events = []
engine_a = M.RoomEngine(room, 0, None, "", key_a, lambda *e: events.append(e),
                        audio_factory=M.CallAudio)
engine_b = M.RoomEngine(room, 1, None, "", key_b, lambda *e: events.append(e),
                        audio_factory=M.CallAudio)
# Each one's "relay" is the other: what a room's relay passes on, sent
# straight (relay 13.2's choice of sizes is the private relay suite's).
engine_a.relay = ("127.0.0.1", engine_b.sock.getsockname()[1])
engine_b.relay = ("127.0.0.1", engine_a.sock.getsockname()[1])
engine_a.relay_ok = engine_b.relay_ok = True
engine_b.set_voice(0, key_a)
seen_b = M.VideoReceiver(on_key=lambda *a: None)
seen_b.start()
seen_b.show(0, "v", (480, 270))
engine_b.video = seen_b
engine_a.start()
engine_b.start()
coder = M.FfmpegVideoCoder(source)
coder.set_plan([(0,) + layers[0], (2,) + layers[2]], "h264")
sender = M.VideoSender("v", coder, engine_a.video_emit("v"))
sender.start()
time.sleep(2.0)
got_b = seen_b.latest(0, "v")
check("member 1 draws member 0's camera, sealed with 0's own key",
      got_b is not None and got_b[2:] == (480, 270, "rgb") and
      seen_b.pictures >= 25, (got_b and got_b[2:], seen_b.pictures))
sizes = {k[2] for k in seen_b._streams}
check("both sizes sent came, each its own stream", sizes == {0, 2}, sizes)
wrong = M.RoomEngine(room, 1, None, "", key_b, lambda *e: None,
                     audio_factory=M.CallAudio)
wrong.set_voice(0, os.urandom(32))
wrong.video = M.VideoReceiver(on_key=lambda *a: None)
head = M._ROOM_VHEAD.pack(M.ROOM_MEDIA, bytes.fromhex(room), 0, 0x76, 0, 1, 0)
wrong._set_voice(0, os.urandom(32))
wrong._picture(head + os.urandom(64))
check("a picture sealed with another key is refused",
      wrong.received == 0 and wrong.video._inbox.empty())
sender.stop()
coder.close()
engine_a.stop()
engine_b.stop()
seen_b.stop()

print("\nA 1-to-1 call's pictures, engine to engine")
M.YuvPicture.usable = True        # 22.0: a chip that proved itself (this
#                                   machine's, drawn in software, would not)
call_id, call_tag = os.urandom(16).hex(), os.urandom(8)
secret = os.urandom(32)
ev = {0: [], 1: []}
pair = {}
for role in (0, 1):
    pair[role] = M.CallEngine(call_id, call_tag, role, None, "",
                              on_event=lambda k, v, r=role: ev[r].append((k, v)),
                              audio_factory=M.CallAudio)
    pair[role].set_keys(M.CallKeys(secret, call_id, call_tag,
                                   caller=role == 0))
pair[0].add_candidates(pair[1].candidates())
pair[1].add_candidates(pair[0].candidates())
seen = {r: M.VideoReceiver(on_key=lambda *a, r=r: pair[r].ask_video_key(a[1]))
        for r in (0, 1)}
for role in (0, 1):
    seen[role].start()
    pair[role].video, pair[role].video_who = seen[role], "other"
    pair[role].start()
for _ in range(100):
    if pair[0].path == "direct" and pair[1].path == "direct":
        break
    time.sleep(0.03)
pair[0].set_media(True, True, False)               # 0's camera on
pair[1].set_media(True, False, False, shows={"v": (480, 270)})
seen[1].show("other", "v", (480, 270))
time.sleep(1.5)
media = pair[0].their_media
check("each side says what it sends and where it draws the other's "
      "camera; the other hears it", media is not None and
      media["shows"]["v"] == (480, 270) and pair[1].their_media["camera"]
      and media["decoders"] == M.video_decoders(), media)
plans = [v for k, v in ev[0] if k == "video_plan"]
check("the sender picks a rung the other side draws it at, no more: "
      "360p (its tile is 270 lines)",
      plans and plans[-1][0] == "v" and plans[-1][1] == (360, 24, 500) and
      plans[-1][2] == "h264", plans)
check("...and its sound steps down with it, to Standard's 96 kbit/s",
      pair[0]._ceiling == 96)
coder = M.FfmpegVideoCoder(source)
coder.set_plan([(0,) + plans[-1][1]], plans[-1][2])
sender = M.VideoSender("v", coder, pair[0].video_emit("v"))
sender.start()
time.sleep(1.5)
got = seen[1].latest("other", "v")
check("the other side draws the picture, sealed with the call's keys (22.0: "
      "its tile 3/4 of it, as the decoder's own rows)",
      got is not None and got[2:] == (640, 360, "i420") and
      seen[1].pictures >= 25, (got and got[2:], seen[1].pictures))
keys_before = len([1 for k, _v in ev[0] if k == "video_key"])
pair[1].ask_video_key("v")
time.sleep(0.3)
check("a key frame asked for reaches the sender",
      len([1 for k, _v in ev[0] if k == "video_key"]) == keys_before + 1)
sender.stop()
coder.close()
for role in (0, 1):
    pair[role].stop()
    seen[role].stop()

print("\n21.1: a still screen whose first picture is lost, engine to engine")
call_id, call_tag = os.urandom(16).hex(), os.urandom(8)
ev = {0: [], 1: []}
pair = {}
for role in (0, 1):
    pair[role] = M.CallEngine(call_id, call_tag, role, None, "",
                              on_event=lambda k, v, r=role: ev[r].append((k, v)),
                              audio_factory=M.CallAudio)
    pair[role].set_keys(M.CallKeys(secret, call_id, call_tag,
                                   caller=role == 0))
pair[0].add_candidates(pair[1].candidates())
pair[1].add_candidates(pair[0].candidates())
viewer = M.VideoReceiver(on_key=lambda *a: pair[1].ask_video_key(a[1]))
lost_pieces = []
taken = viewer.put


first_seen = []


def lossy(who, track, payload):
    """The way loses every piece of the screen's first picture, and of the
    pictures that sharpen it for a second after (SCREEN_SETTLE): after
    them a still screen (a locked one) sends nothing at all."""
    if track == "s":
        first_seen[:] = first_seen or [time.monotonic()]
        if time.monotonic() - first_seen[0] < M.SCREEN_SETTLE + 0.3:
            lost_pieces.append(1)
            return
    taken(who, track, payload)


viewer.put = lossy
viewer.start()
pair[1].video, pair[1].video_who = viewer, "other"
for role in (0, 1):
    pair[role].start()
for _ in range(100):
    if pair[0].path == "direct" and pair[1].path == "direct":
        break
    time.sleep(0.03)
pair[0].set_media(True, False, True)                # 0 shares its screen
viewer.show("other", "s", (960, 540), False)
screen_coder = still_coder("screen", first)
screen_sender = M.VideoSender("s", screen_coder, pair[0].video_emit("s"))
screen_sender.start()
answered, until = 0, time.monotonic() + 8.0
while time.monotonic() < until and viewer.latest("other", "s") is None:
    asked = [1 for k, v in ev[0] if k == "video_key" and v == "s"]
    for _ in asked[answered:]:
        screen_coder.ask_key()                  # as CallVideo.ask_key does
    answered = len(asked)
    time.sleep(0.05)
check("its first pictures lost on the way (the first and its second of "
      "sharpening), a still screen sends nothing more, and the viewer asks "
      "for one after 1.5 s: the picture comes (it waited for good: the "
      "owner's phone, a locked PC)",
      lost_pieces and answered >= 1 and
      viewer.latest("other", "s") is not None,
      (len(lost_pieces), answered, viewer.pictures))
screen_sender.stop()
screen_coder.close()
for role in (0, 1):
    pair[role].stop()
viewer.stop()

print("\nRecording a call (F13)")
keys = M.IdentityManager()
priv, *_ = M.mine_identity()
keys.activate(keys.add_identity(priv, "rec"))
key = M.recording_key(keys)
check("off until turned on in Settings; a recording key of this identity's "
      "own", not M.call_recording_allowed() and len(key) == 32 and
      key == M.recording_key(keys))
cam = M.FfmpegVideoCoder(source)
seen_frames = []


def stage_picture():
    got = cam.preview((640, 360))
    return got[1:4] if got else None


rec = M.CallRecorder(key, M.ROOM_PCM, "Allotment", stage_picture)
rec.start()
import array  # noqa: E402
hum = array.array("h", [6000 if i % 96 < 48 else -6000
                        for i in range(M.ROOM_PCM.frame_bytes // 2)])
for _ in range(400):                         # 2 s of sound, in 5 ms frames
    rec.played(hum.tobytes())
    rec.mic(bytes(M.ROOM_PCM.frame_bytes))
    time.sleep(0.005)
rec.stop()
rec.join(timeout=30)
cam.close()
head = M.recording_header(rec.path) if rec.path else {}
check("sealed into the recordings, its title and length in the clear",
      rec.path is not None and rec.path.suffix == M.RECORDING_SUFFIX and
      head.get("title") == "Allotment" and 1 <= head.get("seconds", 0) <= 4,
      (rec.error, head))
raw = rec.path.read_bytes() if rec.path else b""
check("...and nothing of it readable without the key",
      b"ftyp" not in raw and b"mdat" not in raw)
plain = M.open_recording(rec.path, key, M.DATA_DIR / "cache" / "out.mp4")
with M._pyav().open(str(plain)) as played:
    kinds = sorted(st.type for st in played.streams)
    length = float(played.duration or 0) / 1e6
check("unsealed with it: an MP4 of the picture and the sound, as long as "
      "the call", kinds == ["audio", "video"] and 1.5 <= length <= 4.0,
      (kinds, length))
other = M.IdentityManager()
priv2, *_ = M.mine_identity()
other.activate(other.add_identity(priv2, "other"))
try:
    M.open_recording(rec.path, M.recording_key(other),
                     M.DATA_DIR / "cache" / "x.mp4")
    refused = False
except M.BackupError:
    refused = True
check("another identity's key opens nothing", refused and
      not (M.DATA_DIR / "cache" / "x.mp4").exists())
session = M.new_group_call("g:" + "ab" * 16, keys.address, video=False)
them = M.CallMember(other.address)
them.recording = True
session.update_member(them.state())
check("one who records says so in their state; the others are told once",
      them.state().get("rec") is True and session.recording() and
      session.recording_news == [other.address])

print("\n21.1 (SCREEN60, CURSOR30): the screen's rate, and its pointer left out")
M.save_pref("remote_smooth", None)
was = M.screen_fps()
M.save_pref("remote_smooth", True)
check("a shared screen is read 30 times a second; 60 with Settings › "
      "Remote access › Smoother screen", was == 30 and M.screen_fps() == 60)
os.environ.pop("FEXT_VIDEO_TEST")
found = M.video_sources("screen")          # this X display's (xvfb)
os.environ["FEXT_VIDEO_TEST"] = "1"
check("...FFmpeg's grab asked for 60 first, then 30 and 15 where it will "
      "not open", found and found[0].options == (
          {"framerate": "60"}, {"framerate": "30"}, {"framerate": "15"}),
      found and found[0].options)
check("...the service's helper reads it as often (not started here)",
      M.DeskCapture(found[0]).fps == 60)
plans = []
planner = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                       on_event=lambda k, v: plans.append((k, v)),
                       audio_factory=M.CallAudio)
planner.path = "direct"                  # no limit from the way
planner._plan_screen(0.0, "h264", time.monotonic())
check("...and a 1-to-1 call's plan for it says 60 a second",
      plans and plans[-1][0] == "video_plan" and plans[-1][1][1][1] == 60,
      plans)
M.save_pref("remote_smooth", False)
grab = M.FfmpegVideoCoder(found[0])
grab.set_pointer(False)                  # any thread asks; poll applies it
opened = grab.capture
grab._apply_pointer()
check("CURSOR30: the screen read without its pointer (the side controlling "
      "draws its own): FFmpeg's grab opened again without it",
      grab.pointer is False and grab.capture is not opened and
      all(o.get("draw_mouse") == "0" for o in grab.source.options),
      grab.source.options)
grab.set_pointer(True)
grab._apply_pointer()
check("...and with it again once that ends",
      all(o.get("draw_mouse") == "1" for o in grab.source.options))
grab.close()
desk = M.DeskCapture(found[0])
grab = types.SimpleNamespace(capture=desk, source=found[0], pointer=True,
                             _pointer_wanted=False)
M.FfmpegVideoCoder._apply_pointer(grab)
check("...the service's helper is told, without opening anything again",
      desk.pointer is False and grab.capture is desk)

print("\n21.2: the size and rate a side controlling it asks for, and the bits")
check("1080 lines at 30 a second keep 19.0.1's steps, 8 Mbit/s down to 0.6",
      M.screen_steps(1080, 30) == M.SCREEN_STEPS, M.screen_steps(1080, 30))
tops = {(n, f): M.screen_steps(n, f)[0] for n in M.REMOTE_LINES
        for f in M.REMOTE_RATES}
share = (1440 / 1080) ** 1.5 * 2 ** .6        # 1440 lines, 60 a second
check("each size and rate its own ceiling: more for more lines and more "
      "pictures, each step the same share of it (to 100 kbit/s)",
      tops[(480, 30)] < tops[(720, 30)] < tops[(1080, 30)] <
      tops[(1440, 30)] and tops[(1080, 15)] < tops[(1080, 30)] <
      tops[(1080, 60)] and all(
          0 <= b * share - a < 100 for a, b in zip(
              M.screen_steps(1440, 60), M.SCREEN_STEPS)),
      (tops, M.screen_steps(1440, 60)))
plans.clear()
planner._vplanned.clear()
planner.screen_ask = (1440, 60)
planner._plan_screen(0.0, "h264", time.monotonic())
check("asked 1440 lines at 60 a second: planned so, at that ceiling",
      plans[-1][1][1] == (1440, 60, tops[(1440, 60)]), plans[-1:])
planner.screen_cap = M.REMOTE_SAVER_KBPS
planner._plan_screen(0.0, "h264", time.monotonic())
check("...Data saver's limit still holds", plans[-1][1][1][2] ==
      M.REMOTE_SAVER_KBPS, plans[-1:])
planner.screen_cap, planner.screen_ask = 0, (0, 0)
planner._vplanned.clear()
planner._plan_screen(0.0, "h264", time.monotonic())
check("asked nothing (a Ferritext before 21.2): 1080 lines, 8 Mbit/s, the "
      "computer's own rate", plans[-1][1][1] == (1080, M.screen_fps(), 8000),
      plans[-1:])
for prefs, want in (({}, (1440, 0)), ({"remote_saver": True}, (1080, 0)),
                    ({"remote_lines": 720, "remote_fps": 15}, (720, 15)),
                    ({"remote_lines": 999, "remote_fps": 25}, (1440, 0))):
    for key in ("remote_saver", "remote_lines", "remote_fps"):
        M.save_pref(key, prefs.get(key))
    word = M.remote_limit_word()
    if (word["h"], word["f"]) != want:
        break
check("the word a computer controlling asks with: Auto 1440 lines, 1080 "
      "with Data saver, what was chosen, Auto for a choice not offered",
      (word["h"], word["f"]) == want and word["op"] == "limit", (prefs, word))
for key in ("remote_saver", "remote_lines", "remote_fps"):
    M.save_pref(key, None)
real_android, real_mobile = M.IS_ANDROID, M.IS_MOBILE
M.IS_ANDROID = M.IS_MOBILE = True
boxes = []
for lines in (0, 480, 1440):
    M.save_pref("remote_lines", lines or None)
    boxes.append(tuple(round(v) for v in M.video_box((2560, 1440), "s")))
M.IS_ANDROID, M.IS_MOBILE = real_android, real_mobile
M.save_pref("remote_lines", None)
check("a phone draws a computer's screen at 720 lines, as before (Auto, or "
      "less chosen; its decoder still gives a 1080-line picture whole), or "
      "at the size chosen above that", boxes == [
          (1280, 720), (1280, 720), (2560, 1440)], boxes)
grab = M.FfmpegVideoCoder(found[0])
opened = grab.capture
grab.set_plan([(0, 1080, 15, 3000)], "h264")
grab._apply_rate()
check("asked 15 a second: FFmpeg's grab opened again at 15 (less read and "
      "compared), 30 and 15 behind it", grab.capture is not opened and
      [o["framerate"] for o in grab.source.options] == ["15", "30"] and
      grab._rate == 15, grab.source.options)
grab.set_plan([(0, 1080, 60, 3000)], "h264")
grab._apply_rate()
check("...asked 60: opened again at 60", [o["framerate"] for o in
                                          grab.source.options] ==
      ["60", "30", "15"], grab.source.options)
again = grab.capture
grab.set_plan([(0, 720, 60, 2000)], "h264")
grab._apply_rate()
check("...a new size at the same rate opens nothing again",
      grab.capture is again)
grab.close()
desk = M.DeskCapture(found[0])
held = types.SimpleNamespace(capture=desk, source=found[0], _rate=desk.fps,
                             plan=[(0, 1080, 15, 3000)],
                             _lock=threading.Lock())
M.FfmpegVideoCoder._apply_rate(held)
check("...the service's helper is told its rate", desk.fps == 15)
test = M.FfmpegVideoCoder(M.video_sources("screen")[0])     # 1920x1080
test.set_plan([(0, 1440, 30, tops[(1440, 30)])], "h264")
coded = []
for _ in range(20):
    coded += test.poll(1.0)
    if coded:
        break
made = test._coders.get(0)
test.close()
check("asked 1440 lines of a 1080-line screen: its own 1080 sent (never "
      "more), at 1080's ceiling, not 1440's", made is not None and
      made[0].size == (1920, 1080) and made[0].kbps == tops[(1080, 30)],
      made and (made[0].size, made[0].kbps))

print("\n22.0 (T): a piece lost is sent again")
entries = [(7, 3, 2), (8, 0, M.VNACK_ALL)]
packed = M.pack_vnack(M.ROOM_TRACK["s"], entries)
check("an ask (PKT_VNACK, 0x0B): the track's byte, then each entry's "
      "picture, first piece and how many (VNACK_ALL: every piece); read "
      "back as sent", M.PKT_VNACK == 0x0B and len(packed) == 17 and
      M.unpack_vnack(packed) == (M.ROOM_TRACK["s"], entries),
      M.unpack_vnack(packed))
check("...VNACK_MOST (64) entries at the most; a longer ask, or one "
      "malformed, is not read",
      len(M.pack_vnack(0x73, [(n, 0, 1) for n in range(99)])) == 1 + 64 * 8
      and M.unpack_vnack(b"s" + bytes(8 * 65)) is None and
      M.unpack_vnack(b"s" + bytes(7)) is None and
      M.unpack_vnack(b"s") is None and M.unpack_vnack(b"") is None)
check("the media state's \"repairs\" bit is 128, after 19.0's three",
      M.CALL_MEDIA_FLAGS["repairs"] == 128)

KEY = M.VIDEO_KEY
HELD = M.VideoAssembler
t0 = 100.0
a = HELD(repair=True)
a.gather(0, 0, 3, 1, KEY, b"a", t0)
a.gather(0, 2, 3, 1, KEY, b"c", t0)                 # its piece 1 lost
soon = a.asks(t0 + 0.005, 0.1)
later = a.asks(t0 + HELD.REORDER, 0.1)
check("a piece missing is asked for once one sent after it has been heard "
      "for REORDER (10 ms: a way may swap two packets), not before",
      soon == [] and later == [(0, 1, 1)], (soon, later))
waits = a.gather(1, 0, 1, 1, 0, b"x", t0 + 0.02)
not_yet = a.asks(t0 + 0.05, 0.1)
again = a.asks(t0 + HELD.REORDER + 0.151, 0.1)
check("a later picture whole waits while one before it is not; the piece "
      "is asked for again after 1.5 round trips (150 ms here), not before",
      waits == [] and not_yet == [] and again == [(0, 1, 1)],
      (waits, not_yet, again))
ready = a.gather(0, 1, 3, 1, KEY, b"b", t0 + 0.2)
check("it comes again: both pictures handed on together, in order",
      ready == [(1, True, b"abc"), (1, False, b"x")] and a.lost == 0 and
      not a.need_key and not a.waiting, ready)
check("...counted each once: 4 pieces known, 1 missed, 1 asked for, 1 come "
      "back", (a.counts.known, a.counts.missed, a.counts.asked,
               a.counts.back) == (4, 1, 1, 1),
      (a.counts.known, a.counts.missed, a.counts.asked, a.counts.back))
b = HELD(repair=True)
b.gather(0, 0, 1, 1, KEY, b"k", t0)
b.gather(2, 0, 1, 1, 0, b"y", t0)                    # 1: none of it came
whole_ask = b.asks(t0 + 0.02, 0.0)
ready = b.gather(1, 1, 2, 1, 0, b"2", t0 + 0.1) + \
    b.gather(1, 0, 2, 1, 0, b"1", t0 + 0.1)
check("a picture none of which came is asked for whole (VNACK_ALL); once "
      "it comes, it and the one waiting behind it go on",
      whole_ask == [(1, 0, M.VNACK_ALL)] and
      ready == [(1, False, b"12"), (1, False, b"y")], (whole_ask, ready))
check("...each of its pieces counted missed, asked for and come back",
      (b.counts.missed, b.counts.asked, b.counts.back) == (2, 2, 2),
      (b.counts.missed, b.counts.asked, b.counts.back))
c = HELD(repair=True)
for i in range(3):
    c.gather(0, i, 5, 1, KEY, b"t", t0)              # its last two lost
quiet = c.asks(t0 + 0.03, 0.1)
tail = c.asks(t0 + HELD.TAIL, 0.1)
check("a picture's last pieces lost: asked for once the stream has been "
      "quiet for TAIL (40 ms), not before", quiet == [] and
      tail == [(0, 3, 2)], (quiet, tail))
d = HELD(repair=True)
d.gather(0, 0, 1, 1, KEY, b"k", t0)
d.gather(1, 0, 2, 1, 0, b"p", t0)                    # its second piece lost
over = d.gather(2, 0, 1, 1, KEY, b"K", t0 + 0.05)
check("a whole key frame goes on at once; what waited before it is given "
      "up, neither a lost picture nor a need for a key",
      over == [(1, True, b"K")] and d.lost == 0 and not d.need_key and
      not d.waiting, (over, d.lost))


def given_up(rtt, after):
    """A stream whose picture 1 has missed a piece for `after` seconds, at
    `rtt`, once it has looked."""
    e = HELD(repair=True)
    e.gather(0, 0, 1, 1, KEY, b"k", t0)
    e.gather(1, 0, 2, 1, 0, b"p", t0)
    e.gather(2, 0, 1, 1, 0, b"q", t0)
    e.expire_held(t0 + after, rtt)
    return e


edges = [(rtt, given_up(rtt, limit - 0.02).lost,
          given_up(rtt, limit + 0.02).lost)
         for rtt, limit in ((0.01, 0.4), (0.1, 0.6), (0.3, 1.4), (0.5, 1.5))]
check("a picture missing is given up after four round trips and 0.2 s, "
      "within 0.4 and 1.5 s: 0.4, 0.6, 1.4, 1.5 s at 10, 100, 300, 500 ms",
      all(before == 0 and after == 1 for _rtt, before, after in edges),
      edges)
e = given_up(0.1, 0.62)
check("...lost, a key frame wanted, and what waited behind it skipped "
      "until one comes", e.lost == 1 and e.need_key and e.wants_key and
      e.skipped == 1 and not e.waiting)
f = HELD(repair=True)
f.gather(0, 0, 1, 1, KEY, b"k", t0)
f.gather(1, 0, 2, 1, 0, b"p", t0)
f.expire_held(t0 + 1.0, 0.0)                         # a key frame needed
f.gather(2, 0, 2, 1, 0, b"x", t0 + 1.0)
f.gather(3, 0, 2, 1, KEY, b"y", t0 + 1.0)
f.gather(4, 0, 1, 1, 0, b"z", t0 + 1.0)
only_key = f.asks(t0 + 1.02, 0.0)
check("while a key frame is needed, only what may be one is asked for "
      "(no other picture can be decoded)", only_key == [(3, 1, 1)],
      only_key)
g = HELD(repair=True)
g.gather(0, 0, 1, 1, KEY, b"k", t0)
g.gather(1, 0, 2, 1, 0, b"p", t0)                    # waits for its piece
for n in range(2, HELD.HOLD_MOST + 1):
    g.gather(n, 0, 1, 1, 0, b"x", t0)
waited = (g.lost, len(g._open))
g.gather(HELD.HOLD_MOST + 1, 0, 1, 1, 0, b"x", t0)
check(f"HOLD_MOST ({HELD.HOLD_MOST}) pictures wait at the most; one more is "
      "far behind: given up, a key frame wanted", waited ==
      (0, HELD.HOLD_MOST) and g.lost >= 1 and g.wants_key and
      len(g._open) <= 1, (waited, g.lost, len(g._open)))
w = HELD(repair=True)
for n in range(3000):                                # 100 s at 30 a second
    w.gather(n, 0, 1, 1, KEY if n == 0 else 0, b"x", t0 + n / 30)
check("a stream whose pictures all come whole (never waiting, so never "
      "asking) keeps no more of where its newest piece moved than asks "
      "needs: two marks, not one a piece", len(w._marks) <= 2 and
      not w.waiting and w.whole == 3000, (len(w._marks), w.whole))
h = HELD(repair=True)
h.gather(0, 0, 1, 1, KEY, b"k", t0)
at = t0
for n in (1, 3, 5):
    h.gather(n + 1, 0, 1, 1, 0, b"x", at)            # n never comes
    h.asks(at + 0.02, 0.0)
    h.expire_held(at + 0.5, 0.0)
    at += 1.0
proved = (h.counts.unanswered, h.unheard)
i = HELD(repair=True)
i.gather(0, 0, 2, 1, KEY, b"k", t0)
i.gather(1, 0, 1, 1, 0, b"x", t0)
i.asks(t0 + 0.02, 0.0)
i.gather(0, 1, 2, 1, KEY, b"K", t0 + 0.1)            # came back
at = t0 + 1.0
for n in (2, 4, 6):
    i.gather(n + 1, 0, 1, 1, 0, b"x", at)
    i.asks(at + 0.02, 0.0)
    i.expire_held(at + 0.5, 0.0)
    at += 1.0
check(f"REPAIR_PROOF ({M.REPAIR_PROOF}) pictures asked for and given up, "
      "none come back: the stream knows its asks go unanswered; one piece "
      "ever come back, and it never does", proved == (3, True) and
      i.counts.unanswered == 3 and not i.unheard,
      (proved, i.counts.unanswered))
j = M.VideoAssembler()
j.put(0, 0, 2, 1, KEY, b"a", t0)
j.set_repair(True)
mid = j.repair
j.put(0, 1, 2, 1, KEY, b"b", t0)
j.set_repair(True)
check("repair turned on between pictures only (what is under way is 21.2.2's "
      "to finish)", not mid and j.repair)
j.gather(1, 0, 2, 1, 0, b"p", t0)
j.set_repair(False)
check("...and off: what waited given up, a key frame needed, the stream "
      "21.2.2's again", not j.repair and j.lost == 1 and j.need_key and
      not j.waiting and j.put(2, 0, 1, 1, KEY, b"k", t0) == (1, True, b"k"))


class Seen:
    """A decoder that says whether it was asked to draw each picture."""
    codec = "h264"

    def decode(self, data, box, fill):
        drawn.append(box is not None)
        return (b"\0" * 24, 4, 2, "rgb") if box is not None else None


def piece(number, index, count, flags=0, data=b"d"):
    return M._VIDEO_PIECE.pack(1, flags, number, index, count) + data


drawn, asked_pieces, keys_for = [], [], []
rx = M.VideoReceiver(on_key=lambda *a: keys_for.append(a),
                     decoder=lambda codec: Seen())
rx.show("ann", "s", (4, 2), False)
rx.repair_for("ann", lambda track, ask: asked_pieces.append((track, ask)))
now = time.monotonic()
for number, index, count, flags in ((0, 0, 1, KEY), (1, 0, 2, 0),
                                    (2, 0, 1, 0), (3, 0, 1, 0)):
    rx._piece("ann", "s", piece(number, index, count, flags), now)
rx._repair(now + 0.02)
check("a receiver told that its sender repairs (repair_for) asks for what "
      "it misses through the asker given, not for a key frame",
      asked_pieces == [("s", [(1, 1, 1)])] and keys_for == [] and
      rx._waiting, (asked_pieces, keys_for))
before = len(drawn)
rx._piece("ann", "s", piece(1, 1, 2), now + 0.1)
check("the piece come back: three pictures handed on together, the first "
      "two decoded and not drawn (late: catching up costs decoding only), "
      "the last drawn", drawn[before:] == [False, False, True] and
      rx.late == 2 and rx.pictures == 2, (drawn[before:], rx.late))
check("...counted for the engine: 5 pieces known, 1 missed, asked for and "
      "come back", (rx.pieces("ann").known, rx.pieces("ann").missed,
                    rx.pieces("ann").asked, rx.pieces("ann").back) ==
      (5, 1, 1, 1), (rx.pieces("ann").known, rx.pieces("ann").missed))
said = Said()
M.log.addHandler(said)
rx2 = M.VideoReceiver(on_key=lambda *a: None, decoder=lambda codec: Seen())
rx2.repair_for("ann", lambda track, ask: None)
rx2._piece("ann", "s", piece(0, 0, 1, KEY), now)
at = now + 1.0
for n in (1, 3, 5):
    rx2._piece("ann", "s", piece(n + 1, 0, 1), at)    # n never comes
    rx2._repair(at + 0.02)
    rx2._repair(at + 0.5)
    at += 1.0
stream = rx2._streams[("ann", "s", 0)]
check(f"{M.REPAIR_PROOF} pictures asked for, given up, none come back: "
      "asked for no more in this call (said once), its streams as 21.2.2's",
      "ann" in rx2.unrepaired and not stream.repair and
      sum("no longer repaired" in s for s in said.lines) == 1,
      said.lines[-2:])
M.log.removeHandler(said)
rx2._piece("ann", "s", piece(11, 0, 1, KEY), at)
check("...and stays so (its next piece taken as 21.2.2 takes it)",
      not rx2._streams[("ann", "s", 0)].repair)
plain = M.VideoReceiver(on_key=lambda *a: None, decoder=lambda codec: Seen())
plain._piece("bob", "s", piece(0, 0, 1, KEY), now)
check("a receiver not told (a room's members, an app before 22.0): its "
      "streams 21.2.2's", not plain._streams[("bob", "s", 0)].repair and
      not plain._waiting)
live = M.VideoReceiver(on_key=lambda *a: None, decoder=lambda codec: Seen())
heard_asks = []
live.repair_for("cy", lambda track, ask: heard_asks.append(time.monotonic()))
live.start()
live.put("cy", "s", piece(0, 0, 1, KEY))
live.put("cy", "s", piece(1, 1, 2))                  # its first piece lost
gap_at = time.monotonic()
until = gap_at + 1.0
while not heard_asks and time.monotonic() < until:
    time.sleep(0.002)
live.stop()
check("its thread looks every ASK_EVERY (10 ms) while a stream waits: the "
      "ask goes within a tenth of a second, not at the next 0.1 s check",
      heard_asks and heard_asks[0] - gap_at < 0.1,
      heard_asks and heard_asks[0] - gap_at)

print("\n22.0 (T): what was sent kept, and sent again")
kept = M.KeptPieces()
kept.keep(1, 0, 2, b"a", 10.0)
kept.keep(1, 1, 2, b"b", 10.0)
kept.keep(2, 0, 1, b"c", 11.0)
first = kept.again([(1, 0, M.VNACK_ALL)], 10.06, 0.05)
twice = kept.again([(1, 0, 1)], 10.07, 0.05)
gone_not = kept.again([(3, 0, 1), (2, 1, 1)], 11.1, 0.05)
check("pieces kept by track, picture and piece; asked for, sent again; not "
      "again within half a round trip; one not sent yet, not at all (and "
      "no key frame for it)", first == ([b"a", b"b"], False) and
      twice == ([], False) and gone_not == ([], False),
      (first, twice, gone_not))
counted = [kept.again([(1, 0, 1)], 10.0 + n, 0.05)[0] for n in (1, 2, 3)]
check(f"...{M.VIDEO_RESENDS} times at the most", counted == [[b"a"], [b"a"],
                                                            []], counted)
kept.keep(3, 0, 1, b"d", 12.5)
check(f"...kept {M.VIDEO_KEEP:.0f} s: one asked for after that is gone, and "
      "a key frame is the way", kept.again([(1, 1, 1)], 12.6, 0.05) ==
      ([], True))
big_kept = M.KeptPieces()
for n in range(M.VIDEO_KEEP_BYTES // 1000 + 10):
    big_kept.keep(n, 0, 1, bytes(1000), 20.0)
check(f"...and {M.VIDEO_KEEP_BYTES >> 20} MB a track at the most",
      big_kept._bytes <= M.VIDEO_KEEP_BYTES and
      big_kept.again([(0, 0, 1)], 20.1, 0.0)[1], big_kept._bytes)
restarted = M.KeptPieces()
restarted.keep(500, 0, 1, b"old", 30.0)
restarted.keep(0, 0, 1, b"new", 30.1)
check("...a sender started again (numbered from 0): what it kept before "
      "is let go", list(restarted._pictures) == [0])

call_id, call_tag, secret = os.urandom(16).hex(), os.urandom(8), \
    os.urandom(32)
told, out = [], []
sender = M.CallEngine(call_id, call_tag, 0, None, "",
                      on_event=lambda k, v: told.append((k, v)))
sender.keys = M.CallKeys(secret, call_id, call_tag, caller=True)
theirs_keys = M.CallKeys(secret, call_id, call_tag, caller=False)
sender._paths = lambda now: ["relay"]
sender._emit = lambda path, packet, to=None: out.append(packet)
their_state = {"shows": {"v": (0, 0), "s": (1280, 720)}, "whole": 0,
               "lost": 0, "decoders": ["h264"], "repairs": True,
               "pieces": (0, 0)}
sender.their_media = dict(their_state)
emit = sender.video_emit("s")
for i in range(3):
    emit(0, 0, M._VIDEO_PIECE.pack(1, 0, 7, i, 3) + bytes([i]) * 10)
opened = [theirs_keys.open(p) for p in out]
check("to a peer that repairs, each piece sent is kept, and counted (a "
      "plain count for the session's account)",
      len(sender._kept["s"]._pictures[7][1]) == 3 and
      sender.pieces_sent == 3 and all(opened), sender.pieces_sent)
sender.rtt_ms, sender._vkbps["s"] = 100, 8000
now = time.monotonic()
sender._asked(M.pack_vnack(0x73, [(7, 1, 1)]), now + 0.06)
sender._send_repairs(now + 0.06)
again = [theirs_keys.open(p) for p in out[3:]]
check("a piece asked for (PKT_VNACK heard) is sent again, sealed anew: a "
      "sequence number of its own, which the other side opens (a packet "
      "sealed once cannot go twice: theirs refuses a number seen)",
      len(again) == 1 and again[0] is not None and
      again[0][0] == M.PKT_VIDEO and again[0][3] == opened[1][3] and
      again[0][1] != opened[1][1] and theirs_keys.open(out[1]) is None and
      sender.pieces_resent == 1, again)
sender._kept["s"].keep(9, 0, 1, b"x", now)
sender._kept["s"]._pictures.pop(7)                  # as after VIDEO_KEEP
for later in (0.1, 0.2, 0.7):
    sender._asked(M.pack_vnack(0x73, [(7, 0, 1)]), now + later)
check("a piece asked for that is no longer kept: a key frame made instead "
      "(as PKT_VKEY), twice a second at the most",
      told.count(("video_key", "s")) == 2 and sender.keys_theirs == 2, told)
burst_due = []
sender.their_media = dict(their_state)
for n in range(20, 120):
    sender._kept["s"].keep(n, 0, 1, bytes(M.VIDEO_PIECE_BYTES), now)
sender._resend["s"].clear()
sender._asks = 0
for n in range(20, 120, 10):
    sender._asked(M.pack_vnack(0x73, [(m, 0, 1) for m in range(n, n + 10)]),
                  now + 1.0)
sent_before = len(out)
began = time.perf_counter()
sender._send_repairs(now + 1.0)
took = time.perf_counter() - began
at_once = len(out) - sent_before
sender._send_repairs(now + 1.03)
then = len(out) - sent_before - at_once
check(f"pieces sent again go through a bucket of their own: "
      f"{M.VIDEO_BURST} at once, then {M.REPAIR_SHARE:.0%} of the track's "
      f"plan (8 Mbit/s: 15 a 30 ms); the rest waits, and the engine's "
      f"thread does not ({took * 1000:.1f} ms)",
      M.VIDEO_BURST - 1 <= at_once <= M.VIDEO_BURST and 14 <= then <= 16
      and took < 0.05 and sender._resend["s"], (at_once, then))
sender._asks_at, sender._asks = now + 2.0, 0
for n in range(M.REPAIR_ASKS + 5):
    sender._asked(M.pack_vnack(0x73, [(999, 0, 1)]), now + 2.0)
check(f"...and {M.REPAIR_ASKS} asks a second are read at the most",
      sender._asks == M.REPAIR_ASKS)
sender.their_media = dict(their_state, repairs=False)
sender._repairs_changed()
out.clear()
emit(0, 0, M._VIDEO_PIECE.pack(1, 0, 8, 0, 1) + b"z")
sender._asked(M.pack_vnack(0x73, [(8, 0, 1)]), time.monotonic() + 1)
sender._send_repairs(time.monotonic() + 1)
check("to a peer before 22.0 (no repairs bit): nothing kept, an ask not "
      "read, the piece sent once (21.2.2's)", len(out) == 1 and
      not sender._kept["s"]._pictures and not sender._resend["s"])

print("\n22.0 (T): a picture too large for a receiver")
sender.their_media = dict(their_state)
did = []
coder = types.SimpleNamespace(
    plan=[(0, 1440, 30, 8000)],
    ask_key=lambda layer=None: did.append(("key", layer)),
    put_aside=lambda layer: did.append(("aside", layer)))
too_big = bytes((M.VIDEO_MAX_PIECES + 1) * M.VIDEO_PIECE_BYTES)
pictures = M.VideoSender("s", coder, emit)
out.clear()
pictures._send([(0, "h264", True, too_big)])
check(f"a picture of more than VIDEO_MAX_PIECES ({M.VIDEO_MAX_PIECES}) "
      "pieces, to a peer that repairs: none of it sent (no receiver takes "
      "it), the coder asked for a key frame, its number left to the next",
      out == [] and did == [("key", 0)] and pictures._numbers[0] == 0 and
      pictures.pictures == 0, (len(out), did))
step = sender._jobs.get_nowait()
step()
check("...and its ceiling a step down at once (the next check is now)",
      "s" in sender._vdown and sender._vadapted == 0.0)
pictures._send([(0, "h264", True, too_big)])
check("...twice running: the coder put aside if a chip's (put_aside)",
      did[-1] == ("aside", 0), did)
pictures._send([(0, "h264", False, b"small")])
check("...a picture that fits goes, numbered on from there",
      pictures._numbers[0] == 1 and len(out) == 1)


class Chip:
    def __init__(self, name):
        self.name, self.closed = name, False

    def close(self):
        self.closed = True


for name in ("h264_nvenc", "libx264"):
    held_coder = types.SimpleNamespace(_coders={0: [Chip(name)]})
    M.FfmpegVideoCoder.put_aside(held_coder, 0)
    if name == "h264_nvenc":
        aside = (not held_coder._coders, name in M._VIDEO_CAN.get("bad", ()))
        M._VIDEO_CAN.get("bad", set()).discard(name)
check("FfmpegVideoCoder.put_aside: a chip's coder put aside, not used again "
      "this run; x264 kept (it keeps to its VBV)",
      aside == (True, True) and held_coder._coders, aside)
sender.their_media = dict(their_state, repairs=False)
out.clear()
pictures._send([(0, "h264", True, too_big)])
check("to a peer before 22.0, sent as 21.2.2 sends it (its receiver gives "
      "it up and asks for a key frame)",
      len(out) == M.VIDEO_MAX_PIECES + 1, len(out))
check(f"a screen's ceiling never above {M.SCREEN_MOST} kbit/s, where "
      f"SCREEN_VBV of a second is {M.VIDEO_MAX_PIECES} pieces",
      M.SCREEN_MOST * 1000 * M.SCREEN_VBV / 8 == M.VIDEO_MAX_PIECES *
      M.VIDEO_PIECE_BYTES)
plans = []
tall = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                    on_event=lambda k, v: plans.append(v)
                    if k == "video_plan" else None)
tall.path, tall.screen_ask = "direct", (2160, 60)
tall._plan_screen(0.0, "h264", 100.0)
check("...a screen asked at 2,160 lines, 60 a second (its steps from 34 "
      "Mbit/s): planned at that ceiling", plans[-1][1][2] == M.SCREEN_MOST,
      plans[-1:])
tall.sock.close()
sender.sock.close()

print("\n22.0 (T): the rate, with a peer that repairs and with one before")


def planner(flags):
    """A call's engine planning this side's screen (flags 4) or camera
    (2), straight to the other side, and its checks: each `checked(...)`
    is the next, 2 s on, with `known` more of this side's pieces they knew
    of, `missed` of them not from their first sending, `sent` kbit/s of
    the track meanwhile; what it planned."""
    plans = []
    engine = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                          on_event=lambda k, v: plans.append(v)
                          if k == "video_plan" else None)
    engine.path, engine.media = "direct", {"flags": flags, "shows": {}}
    engine.screen_ask = (1080, 30)
    track = "s" if flags == 4 else "v"
    seen = {"at": 100.0, "known": 0, "missed": 0}

    def checked(known=500, missed=0, repairs=True, sent=0, whole=0, lost=0):
        seen["known"] += known
        seen["missed"] += missed
        engine.their_media = dict(
            their_state, repairs=repairs, whole=whole, lost=lost,
            pieces=(seen["known"], seen["missed"]),
            shows={"v": (1280, 720), "s": (1920, 1080)})
        engine._vbytes[track] += int(sent * 1000 / 8 * 2.0)
        engine._adapt_video(seen["at"])
        seen["at"] += 2.0
        return plans[-1][1][2] if track == "s" else plans[-1][1][0]
    return engine, checked


steps = M.screen_steps(1080, 30)
rate, checked = planner(4)
start = next(i for i, kbps in enumerate(steps) if kbps <= M.SCREEN_START)
begun = [checked(known=0)] + [checked() for _ in range(start)]
check(f"a share to a peer that repairs starts at the highest step no more "
      f"than SCREEN_START ({M.SCREEN_START} kbit/s: {steps[start]} at 1,080 "
      f"lines, its key frames small enough for a home router's queue), and "
      f"goes up a step each clean check", start > 0 and
      begun == [steps[start - n] for n in range(start + 1)], begun)
held_at = [checked(missed=20), checked(missed=10)]
check("2 to 10 % of the pieces not from their first sending: held (a "
      "lossy way is not a narrow one)", held_at == [steps[0], steps[0]],
      held_at)
down = checked(missed=105, sent=6000)
check(f"21 % of them, 6 Mbit/s sent: down to the highest step under 0.85 x "
      f"0.79 x 6,000 kbit/s ({steps[2]})", down == steps[2], down)
one = checked(missed=55, sent=10000)
check("...one step at the least", one == steps[3], one)
back = [checked() for _ in range(14)]
lifted = checked()
check(f"once one was not clean, up only after three clean checks, as before, "
      f"and not to a step the way could not carry in the last "
      f"{M.REPAIR_RETRY:.0f} s (each try stopped the picture on a narrow "
      f"upload)", back == [steps[3]] * 14 and lifted == steps[2],
      (back, lifted))
few = [checked(known=30, missed=1), checked(known=30)]
check(f"a check of fewer than REPAIR_SAMPLE ({M.REPAIR_SAMPLE}) pieces (a "
      "still screen): held when any was missed, else clean",
      rate._vclean["s"] == 1 and few == [steps[2], steps[2]], few)
rate._too_large("s")
small = checked(known=40)
check("a picture too large (refused): a step down at once",
      small == steps[3] and not rate._vdown, small)
check("...their share of this side's pieces at the last check, kept for "
      "the session's account", rate.their_loss == 0.0)
rate.sock.close()
old, checked = planner(4)
older = [checked(known=0, repairs=False),
         checked(known=0, repairs=False, whole=95, lost=5),
         checked(known=0, repairs=False, whole=195, lost=5),
         checked(known=0, repairs=False, whole=295, lost=5),
         checked(known=0, repairs=False, whole=395, lost=5)]
check("with a peer before 22.0, 21.2.2's rule in every number: the highest "
      "step first, a step down at 5 % of pictures lost, up after six clean "
      "seconds", older == [steps[0], steps[1], steps[1], steps[1],
                           steps[0]] and old.their_loss == 0.0, older)
old.sock.close()
cam, checked = planner(2)
rungs = [checked(known=0), checked(missed=20), checked(missed=110, sent=1600)]
check("a camera to a peer that repairs: its rung held at 4 %, down at 22 % "
      "to the highest under 0.85 x 0.78 x what was sent (1.6 Mbit/s: 480p; "
      "no parity to leave room for: G, a way that did not carry what was "
      "sent sends none)", rungs == [720, 720, 480] and cam._parity_k == 0,
      rungs)
cam.sock.close()

print("\n22.0 (T): the media state, older apps, the input, the counts")
media_out = []
state = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                     on_event=lambda k, v: None)
state._send = lambda ptype, payload: media_out.append((ptype, payload))
state._say_media(1000.0)
payload = media_out[-1][1]
old_view = M._CALL_MEDIA.unpack_from(payload)
check("PKT_MEDIA: 21.2.2's 18 bytes as they were (an app before 22.0 reads "
      "those alone), the repairs bit among the flags, then the two counts, "
      "then (G) the pictures sent of camera and screen",
      len(payload) == M._CALL_MEDIA.size + 16 and old_view[0] & 128 and
      M._CALL_MEDIA_PIECES.unpack_from(payload, M._CALL_MEDIA.size) ==
      (0, 0) and M._CALL_MEDIA_TOLD.unpack_from(
          payload, M._CALL_MEDIA.size + 8) == (0, 0), payload)
state._heard_media(M._CALL_MEDIA.pack(4, 1, 0, 0, 0, 0, 5, 1))
check("an app before 22.0's media state (18 bytes, no repairs bit): no "
      "counts, not repairing", state.their_media["pieces"] is None and
      not state.their_media["repairs"] and not state._repairing())
state._heard_media(M._CALL_MEDIA.pack(4 | 128, 1, 0, 0, 0, 0, 5, 1) +
                   M._CALL_MEDIA_PIECES.pack(900, 12))
check("a 22.0 app's: its counts of this side's pieces, and repairing",
      state.their_media["pieces"] == (900, 12) and state._repairing())
state.video = M.VideoReceiver(on_key=lambda *a: None)
state.video.unrepaired.add(state.video_who)
state._say_media(1001.0)
check("this side's asks proved unanswered: it no longer says it repairs "
      "(so neither side asks or keeps), and its receiver is told",
      not state.repairs and not media_out[-1][1][0] & 128 and
      state.video_who not in state.video._askers and
      not state._repairing())
state.sock.close()
sent_times = []
tick = {"now": 10.0}
inp = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                   on_event=lambda k, v: None)


def input_sent():
    sent_times.append(round(tick["now"], 3))
    inp._input_sent = tick["now"]


inp._send_input_now = input_sent
inp.controlling, inp._input_until, inp._input_sent = True, 11.0, 10.0
for n in range(1, 101):                   # each turn of the loop
    tick["now"] = 10.0 + n * 0.021
    inp._resend_input(tick["now"])
soon = [t for t in sent_times if t < 10.1]
rest = [t for t in sent_times if 10.1 <= t < 11.0]
after = [t for t in sent_times if t >= 11.0]
check("the input packet again at each turn of the loop (20 ms) for a "
      "tenth of a second after an event (a click lost waited 100 ms), ten "
      "times a second for the rest of it, then twice a second",
      soon == [10.021, 10.042, 10.063, 10.084] and len(rest) == 8 and
      len(after) == 2, sent_times)
inp.sock.close()

print("\n22.0 (T): engine to engine, pieces lost on the way")


class Pictures:
    """A coder handing out a picture of three pieces 30 times a second,
    the first and each one asked for a key frame."""

    def __init__(self):
        self.plan, self.key, self.at = [(0, 1080, 30, 3000)], True, 0.0
        self.made = 0

    def ask_key(self, layer=None):
        self.key = True

    def poll(self, _timeout):
        time.sleep(max(0.0, self.at + 1 / 30 - time.monotonic()))
        self.at = time.monotonic()
        key, self.key = self.key, False
        self.made += 1
        return [(0, "h264", key, bytes([self.made % 256]) * 2500)]


def engines_with_loss(viewer_repairs, parity=None):
    """A screen shared from engine 0 to engine 1 for two seconds, the way
    losing the first sending of every third picture's second piece:
    (pictures made, the viewer's stream, key frames asked, pieces lost on
    the way, the sender's engine). 22.0 (F): `parity`, the sender's group
    size for each picture (none by default)."""
    call_id, call_tag = os.urandom(16).hex(), os.urandom(8)
    ev = {0: [], 1: []}
    pair, coder = {}, Pictures()

    def heard(role, kind, value):
        ev[role].append((kind, value))
        if role == 0 and kind == "video_key":    # as CallVideo.ask_key
            coder.ask_key()
    for role in (0, 1):
        pair[role] = M.CallEngine(
            call_id, call_tag, role, None, "", audio_factory=M.CallAudio,
            on_event=lambda k, v, r=role: heard(r, k, v))
        pair[role].set_keys(M.CallKeys(secret, call_id, call_tag,
                                       caller=role == 0))
    pair[1].repairs = viewer_repairs
    pair[0].add_candidates(pair[1].candidates())
    pair[1].add_candidates(pair[0].candidates())
    viewer = M.VideoReceiver(on_key=lambda *a: pair[1].ask_video_key(a[1]),
                             decoder=lambda codec: Seen())
    viewer.show("other", "s", (4, 2), False)
    lost_once, taken = set(), viewer.put

    def lossy(who, track, payload):
        _cid, flags, number, index, _count = \
            M._VIDEO_PIECE.unpack_from(payload)
        if number % 3 == 1 and index == 1 and number not in lost_once \
                and not flags & M.VIDEO_PARITY:
            lost_once.add(number)
            return
        taken(who, track, payload)
    viewer.put = lossy
    viewer.start()
    pair[1].video, pair[1].video_who = viewer, "other"
    for role in (0, 1):
        pair[role].start()
    for _ in range(100):
        if pair[0].path == "direct" and pair[1].path == "direct":
            break
        time.sleep(0.03)
    pair[0].set_media(True, False, True)            # 0 shares its screen
    pair[1].set_media(True, False, False, shows={"s": (4, 2)})
    for _ in range(100):
        if "s" in pair[0]._vkbps:
            break
        time.sleep(0.03)
    sending = M.VideoSender("s", coder, pair[0].video_emit("s"), parity)
    sending.start()
    time.sleep(2.0)
    sending.stop()
    time.sleep(0.5)
    keys = len([1 for k, _v in ev[0] if k == "video_key"])
    stream = viewer._streams.get(("other", "s", 0))
    for role in (0, 1):
        pair[role].stop()
    viewer.stop()
    return coder.made, stream, keys, len(lost_once), pair[0]


made, stream, keys, lost_on_way, sending_engine = engines_with_loss(True)
check(f"both sides repair: of {made} pictures, the way lost a piece of "
      f"{lost_on_way}; each sent again and come, every picture whole, no "
      f"key frame asked for but the first's", stream is not None and
      stream.repair and stream.lost == 0 and stream.whole >= made - 2 and
      keys == 0 and sending_engine.pieces_resent >= lost_on_way - 1 and
      sending_engine.pieces_resent > 0,
      (made, stream and (stream.whole, stream.lost), keys,
       sending_engine.pieces_resent))
made, stream, keys, lost_on_way, sending_engine = engines_with_loss(False)
check(f"a viewer before 22.0 (no repairs bit): as 21.2.2, nothing kept or "
      f"sent again, a picture lost for each piece lost ({lost_on_way}), and "
      f"key frames asked for", stream is not None and not stream.repair and
      stream.lost >= lost_on_way - 1 and keys >= 1 and
      sending_engine.pieces_resent == 0 and
      not sending_engine._kept["s"]._pictures,
      (made, stream and (stream.whole, stream.lost), keys))

print("\n22.0 (F): parity sent ahead")
rnd = random.Random(22)


def cut(count):
    """A picture's bytes, random, cut into `count` pieces, the last short."""
    return rnd.randbytes((count - 1) * M.VIDEO_PIECE_BYTES +
                         rnd.randrange(1, M.VIDEO_PIECE_BYTES))


def through(data, size, lost=(), parity_lost=(), parity_first=False):
    """A picture (a key frame, number 5) and its parity in groups of
    `size` into a stream that repairs, the data pieces in `lost` and the
    parity pieces in `parity_lost` lost on the way: (what it handed on,
    the stream)."""
    pieces = M.video_pieces(data)
    sends = [(i, 0, p) for i, p in enumerate(pieces) if i not in lost]
    extra = [(j, M.VIDEO_PARITY, p)
             for j, p in enumerate(M.parity_pieces(pieces, size))
             if j not in parity_lost]
    stream, ready = HELD(repair=True), []
    for index, flag, payload in (extra + sends if parity_first
                                 else sends + extra):
        ready += stream.gather(5, index, len(pieces), 1, KEY | flag,
                               payload, t0)
    return ready, stream


two = M.video_pieces(bytes(range(256)) * 4 + b"xyz")
pair_parity = M.parity_pieces(two, 2)
single = M.parity_pieces(two, 1)
alone = M.parity_pieces([b"tiny"], 10)
check("a parity piece (VIDEO_PARITY 0x20): how many groups and the last "
      "piece's length, then the XOR of its group's pieces, each padded with "
      "zeros to VIDEO_PIECE_BYTES (a picture of one piece: to its length)",
      M.VIDEO_PARITY == 0x20 and len(pair_parity) == 1 and
      pair_parity[0][:3] == M._PARITY_HEAD.pack(1, 27) and
      pair_parity[0][3:] == bytes(
          x ^ y for x, y in zip(two[0], two[1].ljust(1000, b"\0"))) and
      [p[3:] for p in single] == [two[0], two[1].ljust(1000, b"\0")] and
      alone == [M._PARITY_HEAD.pack(1, 4) + b"tiny"],
      (len(pair_parity), [len(p) for p in single], alone))
check("...read back as made; one that cannot be (its group past how many, "
      "more groups than pieces, a parity of the wrong length) is not read",
      M.parity_read(0, 2, pair_parity[0]) == (1, 27, pair_parity[0][3:]) and
      M.parity_read(1, 2, pair_parity[0]) is None and
      M.parity_read(0, 2, M._PARITY_HEAD.pack(3, 27) + bytes(1000)) is None
      and M.parity_read(0, 2, pair_parity[0][:-1]) is None and
      M.parity_read(0, 2, b"\x01") is None)
wrong = []
for count in range(1, 13):
    data = cut(count)
    for size in range(1, 13):
        for lost in range(count):
            ready, stream = through(data, size, lost={lost})
            if ready != [(1, True, data)] or stream.counts.rebuilt != 1:
                wrong.append((count, size, lost))
check("a picture of 1 to 12 pieces, its last short, in groups of 1 to 12: "
      "any one piece lost is rebuilt from its group's parity, byte for "
      "byte, at once (nothing asked, nothing waited for)", not wrong,
      wrong[:5])
wrong, tried = [], 0
for _ in range(30):
    count = rnd.randrange(1, M.VIDEO_MAX_PIECES + 1)
    data = cut(count)
    for size in (1, 2, 3, 5, 10, 25, M.VIDEO_MAX_PIECES):
        groups = min(255, -(-count // size))
        lost = {rnd.choice(range(j, count, groups)) for j in range(groups)}
        ready, stream = through(data, size, lost=lost)
        tried += 1
        if ready != [(1, True, data)] or stream.counts.rebuilt != len(lost):
            wrong.append((count, size, len(lost)))
check(f"...random pictures of 1 to 600 pieces, in groups of 1 to 600 (255 "
      f"groups at the most): one piece lost in every group at once, each "
      f"rebuilt ({tried} pictures)", not wrong, wrong[:5])
data = cut(20)                       # groups of 5: four, piece i in i mod 4
ready, stream = through(data, 5, lost={0, 4, 9})
asked = stream.asks(t0 + HELD.TAIL, 0.1)
check("...two lost in one group: neither rebuilt; once its parity has had "
      "its time one is asked for, not both (the parity rebuilds the other "
      "once it is back: asked for too, it would come twice); the other "
      "group's one rebuilt; both counted missed",
      ready == [] and stream.counts.rebuilt == 1 and asked == [(5, 0, 1)]
      and (stream.counts.missed, stream.counts.asked) == (3, 1),
      (ready, asked, stream.counts.missed, stream.counts.asked))
back = stream.gather(5, 0, 20, 1, KEY, M.video_pieces(data)[0], t0 + 0.2)
check("...it come back: the other rebuilt from the parity at once, the "
      "picture whole, nothing counted twice", back == [(1, True, data)] and
      stream.counts.rebuilt == 2 and stream.counts.missed == 3, back)
data = cut(30)                       # groups of 5: six
ready, stream = through(data, 5, lost=set(range(10, 16)))
check("...a run of G lost in a row (6 here) is one a group: all rebuilt",
      ready == [(1, True, data)] and stream.counts.rebuilt == 6)
data = cut(12)
first = HELD(repair=True)
nothing = first.gather(5, 0, 12, 1, KEY | M.VIDEO_PARITY,
                       M.parity_pieces(M.video_pieces(data), 4)[0], t0)
said = first._open[5].pieces is not None and \
    len(first._open[5].pieces) == 12 and first.key_coming
ready, stream = through(data, 4, lost={3}, parity_first=True)
check("a parity piece may be the first heard of its picture: it says how "
      "many pieces (and that a key frame is on its way); the rest come, one "
      "lost, rebuilt", nothing == [] and said and
      ready == [(1, True, data)], ready)
quiet = HELD(repair=True)
d1, d2 = cut(3), cut(6)
p1, p2 = M.video_pieces(d1), M.video_pieces(d2)
par2 = M.parity_pieces(p2, 3)         # two groups: 0, 2, 4 and 1, 3, 5
for i, part in enumerate(p1):
    quiet.gather(0, i, 3, 1, KEY, part, t0)
quiet.gather(0, 0, 3, 1, KEY | M.VIDEO_PARITY, M.parity_pieces(p1, 3)[0], t0)
for i in (0, 1, 3, 4, 5):            # its piece 2 lost
    quiet.gather(1, i, 6, 1, 0, p2[i], t0 + 0.01)
early = quiet.asks(t0 + 0.01 + HELD.REORDER, 0.1)
done = quiet.gather(1, 0, 6, 1, M.VIDEO_PARITY, par2[0], t0 + 0.03) + \
    quiet.gather(1, 1, 6, 1, M.VIDEO_PARITY, par2[1], t0 + 0.03)
later = quiet.asks(t0 + 0.03 + HELD.TAIL, 0.1)
counted = (quiet.counts.known, quiet.counts.missed, quiet.counts.asked,
           quiet.counts.rebuilt)
check("no double repair: while parity is coming, a piece lost is not asked "
      "for before its picture's parity has had its time; the parity "
      "rebuilds it, and nothing is ever asked for",
      early == [] and later == [] and done == [(1, False, d2)], (early, later))
check("...counted: known and missed (not from its first sending, so the "
      "sender goes on seeing the loss), rebuilt, not asked",
      counted == (9, 1, 0, 1), counted)
for i in (0, 1, 3, 4, 5):            # its piece 2 lost again,
    quiet.gather(2, i, 6, 1, 0, p2[i], t0 + 0.05)
quiet.gather(2, 1, 6, 1, M.VIDEO_PARITY, par2[1], t0 + 0.05)   # and parity 0
lost_too = quiet.asks(t0 + 0.05 + HELD.REORDER, 0.1)
check("...its group's parity lost too: asked for once its picture's last "
      "parity piece has been heard REORDER ago", lost_too == [(2, 2, 1)],
      lost_too)
plain_stream = HELD(repair=True)
for i in (0, 1, 3, 4, 5):
    plain_stream.gather(1, i, 6, 1, KEY, p2[i], t0)
check("...with no parity coming (T alone), the same loss is asked for "
      "after REORDER, as before", plain_stream.asks(t0 + HELD.REORDER, 0.1)
      == [(1, 2, 1)])
drawn.clear()
no_parity = M.VideoReceiver(on_key=lambda *a: None,
                            decoder=lambda codec: Seen())
no_parity.show("dee", "s", (4, 2), False)
one = cut(1)
no_parity._piece("dee", "s", piece(
    0, 0, 1, KEY | M.VIDEO_PARITY, M.parity_pieces([one], 3)[0]), t0)
after_parity = (no_parity.pictures, len(drawn),
                len(no_parity._streams[("dee", "s", 0)]._open))
no_parity._piece("dee", "s", piece(0, 0, 1, KEY, one), t0)
check("a stream that does not repair (a room's, an app before 22.0, repair "
      "proved off) never takes a parity piece for a picture's: alone it "
      "makes nothing (a picture of one piece's parity is that piece, with "
      "a head), and the piece itself then decodes as before",
      after_parity == (0, 0, 0) and no_parity.pictures == 1, after_parity)
sizes = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                     on_event=lambda k, v: None)
chosen = [sizes._parity_size(s) for s in
          (0.0, 0.0, 0.004, 0.02, 0.05, 0.001, 0.001, 0.001, 0.0)]
check(f"the group size by their share reported: none on a clean way; "
      f"{M.PARITY_GROUPS[0][1]}, {M.PARITY_GROUPS[1][1]}, "
      f"{M.PARITY_GROUPS[2][1]} as it rises; none again once under "
      f"{M.PARITY_OFF:.1%} for {M.PARITY_CLEAN} checks running",
      chosen == [0, 0, 10, 5, 3, 10, 10, 0, 0], chosen)
sizes._parity_k = 5
asks_size = sizes.video_parity("s")
sizes.their_media = dict(their_state, repairs=False)
with_old = asks_size()
sizes.their_media = dict(their_state)
check("...what each picture's sender asks (video_parity): 0 with a peer "
      "that does not repair, whatever their share", with_old == 0 and
      asks_size() == 5 and sizes._parity_size(None) == 0)
sizes.sock.close()
roomy = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                     on_event=lambda k, v: told.append((k, v)))
roomy.path, roomy.media = "relay", {"flags": 4, "shows": {}}
roomy.relay_pps, roomy.relay_kbps = 1000, 8000
roomy.their_media = dict(their_state)
roomy._parity_k, roomy.their_loss = 5, 0.03
budget, room = roomy._video_budget(), roomy._video_room()
roomy.screen_ask, roomy._sfps, roomy._sstep = (1440, 30), 30, 0
roomy._vplanned["s"], roomy._vkbps["s"] = (1440, "h264", 30), 12300
told.clear()
roomy._plan_screen(0.0, "h264", 100.0, 0.0)
planned = told[-1][1][1][2] if told else None
roomy.their_media = dict(their_state, repairs=False)
as_before = roomy._video_room()
check(f"room on the way: with a peer that repairs the plan leaves room "
      f"for its parity (one in 5) and the pieces sent again (3 % lately), "
      f"within the budget ({budget} kbit/s through the relay: {room}); the "
      f"screen at its top is planned at that; an older peer's as before",
      room == int(budget / 1.23) and planned == room and
      as_before == budget, (budget, room, planned, as_before))
roomy.sock.close()
flags_sent = []
plain_coder = types.SimpleNamespace(plan=[], ask_key=lambda layer=None: None)
M.VideoSender("s", plain_coder, lambda layer, flags, payload:
              flags_sent.append(flags))._send([(0, "h264", True,
                                                bytes(5000))])
room_flags = list(flags_sent)
flags_sent.clear()
M.VideoSender("s", plain_coder, lambda layer, flags, payload:
              flags_sent.append(flags), lambda: 5)._send(
    [(0, "h264", True, bytes(5000))])
check("a sender given no group size (a room's) sends no parity; one given "
      "it (a 1-to-1 call's) sends each picture's after its pieces, through "
      "the same pace",
      len(room_flags) == 5 and not any(f & M.VIDEO_PARITY
                                       for f in room_flags) and
      len(flags_sent) == 6 and flags_sent[-1] & M.VIDEO_PARITY and
      not any(f & M.VIDEO_PARITY for f in flags_sent[:5]), flags_sent)
sender.their_media = dict(their_state)
before_sent, before_parity = sender.pieces_sent, sender.pieces_parity
emit(0, M.VIDEO_PARITY, M._VIDEO_PIECE.pack(
    1, M.VIDEO_PARITY, 30, 0, 2) + M._PARITY_HEAD.pack(1, 5) + bytes(1000))
check("parity sent is counted (pieces_parity, among pieces_sent: the "
      "session's account), and never kept to be sent again",
      sender.pieces_parity == before_parity + 1 and
      sender.pieces_sent == before_sent + 1 and
      30 not in sender._kept["s"]._pictures)
counting = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                        on_event=lambda k, v: None)
counting._send = lambda ptype, payload: None
counting.video = M.VideoReceiver(on_key=lambda *a: None)
counting.video.pieces(counting.video_who).rebuilt = 7
counting._say_media(2000.0)
check("...and the pieces this side's receiver rebuilt (pieces_rebuilt), "
      "each second", counting.pieces_rebuilt == 7)
counting.sock.close()
rising, _checked = planner(6)                 # screen and camera
steps_at, camera_at = [], []
for n in range(8):
    rising.their_media = dict(
        their_state, pieces=(500 * (n + 1), 0),
        shows={"v": (1280, 720), "s": (1920, 1080)})
    before = rising._vcamera
    rising._adapt_video(100.0 + n)
    steps_at.append(rising._sstep)
    if rising._vcamera != before:
        camera_at.append(100 + n)
check("a share rising is checked each second (their counts come each "
      "second): from SCREEN_START to its top in 4 s, not 8; then every two "
      "seconds again; the camera every two seconds throughout",
      steps_at == [4, 3, 2, 1, 0, 0, 0, 0] and
      camera_at == [100, 102, 104, 106] and rising._vadapted == 106.0,
      (steps_at, camera_at, rising._vadapted))
rising.sock.close()
made, stream, keys, lost_on_way, sending_engine = engines_with_loss(
    True, parity=lambda: 3)
check(f"engine to engine with parity: of {made} pictures the way lost a "
      f"piece of {lost_on_way}; each rebuilt, none sent again, every "
      f"picture whole, no key frame asked for",
      stream is not None and stream.repair and stream.lost == 0 and
      stream.whole >= made - 2 and keys == 0 and lost_on_way > 0 and
      stream.counts.rebuilt >= lost_on_way - 1 and
      sending_engine.pieces_resent <= 1 and
      sending_engine.pieces_parity >= made - 2,
      (made, stream and (stream.whole, stream.lost, stream.counts.rebuilt),
       keys, sending_engine.pieces_resent, sending_engine.pieces_parity))

print("\n22.0 (G): a narrow way")


def way():
    """A call's engine sharing its screen (1,440 lines, 30 a second) with
    a peer that repairs, the way's own round trip 130 ms, its checks made
    by hand: check(at, known, missed, sent, rtt): their counts grown by
    `known` and `missed`, `sent` kbit/s of the screen since the last, the
    round trip now `rtt` ms; the screen's planned kbit/s after it."""
    events = []
    engine = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                          on_event=lambda k, v: events.append((k, v)))
    engine.path, engine.media = "direct", {"flags": 4, "shows": {}}
    engine.screen_ask = (1440, 30)
    engine._log["rtt"] = [130.0] * 10          # pings before the pictures
    seen = {"known": 0, "missed": 0, "at": None}

    def check(at, known=500, missed=0, sent=0, rtt=130.0):
        seen["known"] += known
        seen["missed"] += missed
        engine.their_media = dict(
            their_state, pieces=(seen["known"], seen["missed"]),
            shows={"v": (0, 0), "s": (2560, 1440)})
        took = at - (seen["at"] if seen["at"] is not None else at - 1.0)
        engine._vbytes["s"] += int(sent * 1000 / 8 * took)
        seen["at"] = at
        engine.rtt_ms = rtt
        engine._adapt_video(at)
        return engine._vkbps.get("s")
    return engine, check, events


steps = M.screen_steps(1440, 30)
eng, check_at, events = way()
rise = [check_at(100.0, known=0), check_at(101.0), check_at(102.0, rtt=175),
        check_at(103.0), check_at(104.0), check_at(105.0), check_at(107.0)]
check(f"a share rising holds once the round trip stands above its least by "
      f"RISE_HOLD ({M.RISE_HOLD[0]:.0%} and {M.RISE_HOLD[1]} ms: 175 against "
      f"130), and does not try the step above for REPAIR_RETRY: on a 3 Mbit/s "
      f"upload that kept it at {steps[3]} kbit/s, where {steps[2]} broke it",
      rise == [steps[4], steps[3]] + [steps[3]] * 5 and
      eng._sbarred[0] == 2 and not eng._srising, rise)
eng.sock.close()
eng, check_at, events = way()
for at in (100.0, 101.0):
    check_at(at, known=0 if at == 100.0 else 500)
check_at(102.0, missed=10)                  # 2 %: held, the rise over
eng._kept["s"].keep(50, 0, 1, b"old", 103.0)
eng._resend["s"].append(b"waiting")
check_at(104.0, missed=200, sent=steps[3])
lossy = (eng._vkbps["s"], [k for k, _v in events[-2:]],
         eng._kept["s"].again([(50, 0, M.VNACK_ALL)], 104.1, 0.0))
check(f"a share of 40 % at its least delay: a lossy way, not a narrow one: "
      f"down to what was carried ({lossy[0]} kbit/s), and still mended (what "
      f"was kept is sent again when asked for)",
      lossy[0] < steps[3] and lossy[1][-1] == "video_plan" and
      lossy[2] == ([b"old"], False), lossy)
eng.sock.close()
eng, check_at, events = way()
for at in (100.0, 101.0):
    check_at(at, known=0 if at == 100.0 else 500)
check_at(102.0, missed=10)
k_lossy = eng._parity_k
eng._kept["s"].keep(50, 0, 1, b"old", 103.0)
eng._resend["s"].append(b"waiting")
events.clear()
check_at(104.0, missed=100, sent=steps[3], rtt=400.0)
asked_old = eng._kept["s"].again([(50, 0, M.VNACK_ALL)], 104.1, 0.0)
check(f"a share of 20 % with the round trip high (400 ms against 130): the "
      f"way did not carry it. The ceiling down ({eng._vkbps['s']} kbit/s), "
      f"what was kept and what waited to go again let go, and one key frame "
      f"made at the new ceiling (after the plan)",
      [k for k, _v in events] == ["video_plan", "video_key"] and
      eng._vkbps["s"] < steps[3] and not eng._resend["s"] and
      asked_old == ([], False), (events, asked_old))
check(f"...asks for what was let go neither answered nor taken for gone (a "
      f"key frame each): its picture's turn is over; and no parity while "
      f"the way is narrow, nor for PARITY_NARROW ({M.PARITY_NARROW}) checks "
      f"after (it was {k_lossy} at 2 %)",
      eng._parity_k == 0 and eng._pnarrow == M.PARITY_NARROW and
      k_lossy == 5, (eng._parity_k, eng._pnarrow, k_lossy))
events.clear()
check_at(105.0, missed=100, rtt=400.0)
settling = list(events)
check_at(107.0, missed=100, sent=steps[4], rtt=400.0)
check(f"...for RESTART_SETTLE ({M.RESTART_SETTLE:.0f} s) and two round trips "
      f"after, what their share and the delay say is still the past's: not "
      f"taken down again; then it is (and started again)",
      settling == [] and [k for k, _v in events] == ["video_plan",
                                                    "video_key"], events)
sizes = [eng._parity_size(0.02) for _ in range(M.PARITY_NARROW + 1)]
check(f"...then their share's parity again, PARITY_NARROW checks on: "
      f"{sizes} at 2 %", sizes == [0] * M.PARITY_NARROW + [5], sizes)
eng.sock.close()
eng, check_at, events = way()
for at in (100.0, 101.0):
    check_at(at, known=0 if at == 100.0 else 500)
check_at(102.0, missed=10)
events.clear()
check_at(104.0, missed=10, rtt=400.0)
check("a way whose delay has grown (400 ms against 130), their share 2 %: "
      "narrow too, no parity; a step down, but not started again (that "
      "takes a share at REPAIR_DOWN or more: what was sent not carried)",
      eng._parity_k == 0 and [k for k, _v in events] == ["video_plan"] and
      eng._vkbps["s"] < steps[3], (eng._parity_k, events))
eng.sock.close()
cam, checked = planner(2)
cam._log["rtt"] = [130.0] * 10
heard_by, cam_events = cam._on_event, []
cam._on_event = lambda k, v: (cam_events.append((k, v)), heard_by(k, v))
checked(known=0)
checked(missed=20)
cam._kept["v"].keep(3, 0, 1, b"old", 103.0)
cam.rtt_ms = 400.0
del cam_events[:]
checked(missed=110, sent=1600)
kinds = [k for k, _v in cam_events if k.startswith("video_")]
check("a camera too: its rung down for a share of 22 % with the round trip "
      "high, started again (what was kept let go, one key frame after the "
      "plan)", kinds == ["video_plan", "video_key"] and
      cam_events[-1] == ("video_key", "v") and not cam._kept["v"]._pictures,
      cam_events)
cam.sock.close()
eng, check_at, events = way()
eng._vplanned["s"], eng._sstep = (1440, "h264", 30), len(M.SCREEN_STEPS) - 1
eng._vkbps["s"], eng._sfps = steps[-1], 30
check_at(100.0, known=0)
below = [check_at(102.0, missed=100, sent=steps[-1], rtt=400.0),
         check_at(103.0, rtt=400.0),          # settling: held
         check_at(104.0, rtt=400.0)]          # the delay still grown
below += [check_at(float(at)) for at in range(105, 111)]   # clean
first = min(int(steps[-1] * M.REPAIR_FILL), int(M.REPAIR_FILL * 0.8 *
                                                 steps[-1]))
less, ups = int(first * M.REPAIR_FILL), []
while int((ups[-1] if ups else less) / M.REPAIR_FILL) < steps[-1]:
    ups.append(int((ups[-1] if ups else less) / M.REPAIR_FILL))
want = [first, first, less] + ups + [ups[-1]] * (6 - len(ups))
check(f"the last step ({steps[-1]} kbit/s) not carried either: the ceiling "
      f"below it, at what the way carried ({first}); held while what their "
      f"share and the delay say is the past's; REPAIR_FILL less with the "
      f"delay still grown after ({less}); then up REPAIR_FILL at each clean "
      f"check, a second apart, but not onto the last step while the way "
      f"could not carry it lately (REPAIR_RETRY)", below == want,
      (below, want))
eng._sbarred = (eng._sbarred[0], 0.0)              # its REPAIR_RETRY over
back = check_at(111.0)
check("...and back on the steps once that is over (the plan as it was: "
      "within a tenth of the last step's, as any plan is left)",
      eng._sbelow is None and abs(back - steps[-1]) <= steps[-1] // 10,
      back)
eng.sock.close()
least = way()
least[0]._vplanned["s"], least[0]._sstep = (1440, "h264", 30), \
    len(M.SCREEN_STEPS) - 1
least[0]._vkbps["s"], least[0]._sfps = steps[-1], 30
least[1](100.0, known=0)
floor = [least[1](100.0 + 2 * n, missed=400, sent=200, rtt=400.0)
         for n in range(1, 8)]
check(f"...never below SCREEN_LEAST ({M.SCREEN_LEAST} kbit/s)",
      min(floor) == M.SCREEN_LEAST, floor)
least[0].sock.close()
end = HELD(repair=True)
for n in range(5):
    end.gather(n, 0, 1, 1, KEY if n == 0 else 0, b"p%d" % n, t0 + n / 30)
end.told(6, t0 + 1.0)                    # picture 5 lost whole, then still
too_soon = end.asks(t0 + 1.01, 0.1)
asked = end.asks(t0 + 1.0 + HELD.TAIL, 0.1)
mended = end.gather(5, 0, 1, 1, 0, b"p5", t0 + 1.2)
check("the stream's end told (PKT_MEDIA: pictures sent): the last picture "
      "lost whole before the screen went still is asked for whole once the "
      "word is TAIL old (it went after them), and mended",
      too_soon == [] and asked == [(5, 0, M.VNACK_ALL)] and
      mended == [(1, False, b"p5")], (too_soon, asked, mended))
end.told(3, t0 + 2.0)                    # its sender begun again
end.told(6, t0 + 2.0)                    # what was heard
end.told(500, t0 + 2.0)                  # far past: another numbering's
check(f"...told of numbers begun again (below what was heard, or more than "
      f"HOLD_MOST ({HELD.HOLD_MOST}) past it: another numbering's), or of "
      f"what was heard: nothing", not end._open and end.done == 5 and
      not end.wants_key and end.asks(t0 + 3.0, 0.1) == [] and
      end._told is None, (end._open, end.done, end._told))
plain_end = HELD()
plain_end.put(0, 0, 1, 1, KEY, b"p", t0)
plain_end.told(9, t0 + 1.0)
check("...a stream that does not repair is told nothing",
      not plain_end._open and plain_end.done == 0)
told_to = []
tellee = M.CallEngine(os.urandom(16).hex(), os.urandom(8), 0, None, "",
                      on_event=lambda k, v: None)
tellee.video = types.SimpleNamespace(
    told=lambda who, track, count: told_to.append((track, count)),
    repair_for=lambda who, ask: None, rtt=0.0)
media_22 = M._CALL_MEDIA.pack(4 | 128, 1, 0, 0, 0, 0, 5, 1) + \
    M._CALL_MEDIA_PIECES.pack(900, 12)
tellee._heard_media(M._CALL_MEDIA.pack(4, 1, 0, 0, 0, 0, 5, 1) +
                    M._CALL_MEDIA_PIECES.pack(0, 0) +
                    M._CALL_MEDIA_TOLD.pack(3, 4))
before_g = list(told_to)
tellee._heard_media(media_22)
t_era = list(told_to)
tellee._heard_media(media_22 + M._CALL_MEDIA_TOLD.pack(7, 42))
check("an app before G tells nothing (its PKT_MEDIA ends after the pieces' "
      "counts), one that does not repair is not listened to; a 22.0 app's "
      "pictures sent go to the receiver, track by track",
      before_g == [] and t_era == [] and told_to == [("v", 7), ("s", 42)],
      told_to)
tellee.sock.close()
sender.their_media = dict(their_state)
for i in range(2):
    emit(0, 0, M._VIDEO_PIECE.pack(1, 0, 60, i, 2) + b"x")
emit(0, M.VIDEO_PARITY, M._VIDEO_PIECE.pack(1, M.VIDEO_PARITY, 61, 0, 2) +
     M._PARITY_HEAD.pack(1, 1) + bytes(1000))
check("...and this side tells how many it sent: a picture counted once its "
      "last piece went (parity is no picture's piece)",
      sender._vpictures["s"] == 61, sender._vpictures)
sender.video_emit("s")
check("...from none again for a new sender of it (its numbers begin again)",
      sender._vpictures == {"v": 0, "s": 0}, sender._vpictures)


class Still(Pictures):
    """Pictures as Pictures makes them, then none: the screen goes still
    after `last` of them (at `still_at`)."""

    def __init__(self, last):
        super().__init__()
        self.last, self.still_at = last, None

    def poll(self, timeout):
        if self.made >= self.last:
            time.sleep(timeout)
            return []
        made = super().poll(timeout)
        if self.made == self.last:
            self.still_at = time.monotonic()
        return made


def engines_still_end():
    """A screen shared engine to engine, still after 20 pictures, the way
    losing the last two whole: (the viewer's stream, pictures made, the
    pictures lost on the way, the pieces sent again, key frames asked for,
    seconds from the screen going still to the last picture handed on)."""
    call_id, call_tag = os.urandom(16).hex(), os.urandom(8)
    pair, coder, keys = {}, Still(20), []

    def heard(role, kind):
        if role == 0 and kind == "video_key":      # as CallVideo.ask_key
            keys.append(kind)
            coder.ask_key()
    for role in (0, 1):
        pair[role] = M.CallEngine(
            call_id, call_tag, role, None, "", audio_factory=M.CallAudio,
            on_event=lambda k, v, r=role: heard(r, k))
        pair[role].set_keys(M.CallKeys(secret, call_id, call_tag,
                                       caller=role == 0))
    pair[0].add_candidates(pair[1].candidates())
    pair[1].add_candidates(pair[0].candidates())
    viewer = M.VideoReceiver(on_key=lambda *a: pair[1].ask_video_key(a[1]),
                             decoder=lambda codec: Seen())
    viewer.show("other", "s", (4, 2), False)
    lost, taken = set(), viewer.put

    def lossy(who, track, payload):
        number = M._VIDEO_PIECE.unpack_from(payload)[2]
        if number >= coder.last - 2 and (number, payload) not in lost:
            lost.add((number, payload))         # their first sending only
            return
        taken(who, track, payload)
    viewer.put = lossy
    viewer.start()
    pair[1].video, pair[1].video_who = viewer, "other"
    for role in (0, 1):
        pair[role].start()
    for _ in range(100):
        if pair[0].path == "direct" and pair[1].path == "direct":
            break
        time.sleep(0.03)
    pair[0].set_media(True, False, True)
    pair[1].set_media(True, False, False, shows={"s": (4, 2)})
    for _ in range(100):
        if "s" in pair[0]._vkbps and pair[0]._repairing():
            break
        time.sleep(0.03)
    sending = M.VideoSender("s", coder, pair[0].video_emit("s"))
    sending.start()
    mended, until = None, time.monotonic() + 3.5
    while mended is None and time.monotonic() < until:
        stream = viewer._streams.get(("other", "s", 0))
        if stream is not None and stream.done == coder.last - 1:
            mended = time.monotonic() - coder.still_at
        time.sleep(0.005)
    sending.stop()
    stream = viewer._streams.get(("other", "s", 0))
    for role in (0, 1):
        pair[role].stop()
    viewer.stop()
    return (stream, coder.made, {n for n, _p in lost}, pair[0].pieces_resent,
            len(keys), mended)


stream, made, lost_whole, resent, keys, mended = engines_still_end()
check(f"engine to engine: a screen still after {made} pictures whose last "
      f"two ({sorted(lost_whole)}) the way lost whole: told by PKT_MEDIA "
      f"(each second), asked for and mended "
      f"{mended if mended is None else round(mended, 2)} s after the screen "
      f"went still ({resent} pieces sent again), nothing given up, no key "
      f"frame asked for",
      stream is not None and stream.repair and stream.done == made - 1 and
      stream.lost == 0 and resent >= 6 and lost_whole == {18, 19} and
      keys == 0 and mended is not None and mended < 1.2,
      (made, stream and (stream.done, stream.whole, stream.lost),
       lost_whole, resent, keys, mended))

print("\n22.0: a share stopped while a picture is coded is no fault of its "
      "coder")
# close() puts the coders away while the sending thread may be inside one:
# the picture then fails to code. It was logged as a fault at every
# session's end, and a chip's coder was marked as failing for the run.
ended = M.FfmpegVideoCoder(source)
ended.capture.stop()


class EachTime:
    """A capture with a new picture whenever asked: the check does not wait
    on the test picture's own pace (a slow runner gave it none in time)."""
    error, gave = "", None

    def __init__(self):
        self.serial = 0
        self.frame = M._pyav().VideoFrame(1280, 720, "yuv420p")

    def next_frame(self, after, timeout):
        self.serial += 1
        return self.serial, self.frame

    def stop(self):
        pass


ended.capture = EachTime()
ended.set_plan([(0, 360, 30, 500)], "h264")
for _try in range(50):
    if ended.poll(0.2):
        break
    time.sleep(1 / 30)
real = ended._coders[0][0]


class PutAway:
    """A chip's coder as close() leaves it under a poll."""
    name, size, codec, fps = "check_nvenc", real.size, real.codec, real.fps
    kbps, preset, cost = real.kbps, 0, 0.0

    def set_kbps(self, kbps):
        pass

    def encode(self, frame, key):
        ended._closed = True                    # close() came meanwhile
        raise AttributeError("'NoneType' object has no attribute 'encode'")

    def close(self):
        pass


ended._coders[0][0] = PutAway()
said, warn = [], M.log.warning
M.log.warning = lambda *a, **k: said.append(a)
try:
    for _try in range(50):
        got = ended.poll(0.2)
        if ended._closed:
            break
        time.sleep(1 / 30)                 # the next picture's turn
finally:
    M.log.warning = warn
check("nothing is logged as a coding fault, nothing sent, and the chip's "
      "coder is not marked as failing",
      ended._closed and got == [] and not said and
      "check_nvenc" not in M._VIDEO_CAN.get("bad", set()),
      (ended._closed, got, said, M._VIDEO_CAN.get("bad")))
M._VIDEO_CAN.get("bad", set()).discard("check_nvenc")
real.close()
ended.close()

finish()
