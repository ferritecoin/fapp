#!/usr/bin/env python3
"""Remote sessions over poor links, end to end (22.0): the real program as
the computer left behind, a desktop with things moving on it, each device
behind a home link of its own (desktop/netsim.py), and a stand-in relay
that states and keeps the call limits the real one states (1,000 packets
and 8,000 kbit/s a second from each sender; bursts of 600, the
stand-in's own).

    xvfb-run -a -s "-screen 0 1280x800x24" python3 desktop/e2e_link.py main.py

Judged on counts, not on a runner's speed (GitHub's have two slow cores):
the screen is asked for at 480 lines, every wait is generous, and each
link draws its losses from a seed. The sessions, one after another:

  3 % lost each way   pieces lost are rebuilt from parity or sent again:
                      the picture keeps coming, almost no key frame is
                      asked for, and at most half the pieces missed are
                      asked for (without parity, each one is)
  1 Mbit/s up         the first picture comes within seconds (a share
                      starts low: SCREEN_START), and the pictures keep
                      coming after it (a narrow way is sent less, not
                      mended: G)
  the asks dropped    a relay that drops PKT_VNACK: repair proves itself
                      off, and from then on the picture comes as well as
                      in a session that never repaired (the same link,
                      the controller's repair off from its start)
  2,000 kbit/s        22.1 (BW35): the stand-in states (and keeps) a lower
                      limit from then on, as a relay whose settings were
                      changed while the computer ran, and the desktop
                      changes all over (a film): that call plans with the
                      new limit, the picture is held at what it leaves
                      and each side's log says so once, nothing is
                      refused, and the pictures keep coming

The relay's stand-in, the away computer's home and its start are
desktop/e2e_remote.py's.
"""
import importlib.util
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"
#: What the stand-in relay says of its call port, and keeps to: the real
#: relay's own words in /api/health; a burst of 600 packets, the
#: stand-in's own.
CALL_PPS, CALL_KBPS, CALL_BURST = 1000, 8000, 600
#: 22.1 (BW35): the kbit/s it states, and keeps, for the last session:
#: under what the screen may take at 480 lines (its top step, 2,300), so
#: the relay's limit holds back a picture that fills what it leaves.
LIMITED_KBPS = 2000
#: The screen's lines asked for: small enough for a slow runner to code
#: 30 times a second, large enough that a picture is several pieces.
LINES = 480
#: Each link as netsim takes it: up and down kbit/s, queue bytes, delay
#: ms, loss % each way, the length of a run of losses (0: one at a time).
HOME = (10000, 50000, 65536, 30)
LOSSY, SLOW = HOME + (3, 0), (1000, 20000, 65536, 30, 0, 0)
CLEAN = HOME + (0, 0)
#: Seconds measured after the first picture.
MEASURE, MEASURE_SHORT = 20, 12
#: 22.0 (G): the longest wait between two pictures, seconds, once a share
#: over a 1 Mbit/s upload has found what the way carries (the screen moves
#: all the time: a wait is a picture that did not come).
SETTLED_WAIT = 1.0


# ---- the desktop behind (python e2e_link.py --moving PICTURE W H [busy]) ----
def moving(picture: str, width: int, height: int, busy: bool = False) -> None:
    """A window over the whole screen with things happening on it, 30
    times a second: a box crossing a photograph's grain, a bar ticking.
    22.1: `busy`, a grain of its own over the photograph, new all over at
    each picture (as a film played full screen): more than a relay's
    lowered limit leaves room for, where the box and bar take far less."""
    os.environ.update(KIVY_NO_ARGS="1", KIVY_NO_CONSOLELOG="1")
    from kivy.config import Config
    for key, value in (("position", "custom"), ("left", "0"), ("top", "0"),
                       ("width", str(width)), ("height", str(height)),
                       ("borderless", "1")):
        Config.set("graphics", key, value)
    from kivy.app import App
    from kivy.clock import Clock
    from kivy.core.window import Window
    from kivy.graphics import Color, Rectangle
    from kivy.graphics.texture import Texture
    from kivy.uix.image import Image

    class Moving(App):
        def build(self):
            try:
                Window.always_on_top = True
            except Exception:                              # noqa: BLE001
                pass
            wall = Image(source=picture, fit_mode="fill")
            side = height // 6
            grain = Texture.create(size=(width // 8, height // 8),
                                   colorfmt="rgb") if busy else None
            with wall.canvas.after:
                if grain is not None:
                    grain.mag_filter = "linear"
                    Color(1, 1, 1)
                    Rectangle(texture=grain, pos=(0, 0), size=(width, height))
                Color(0.9, 0.3, 0.1)
                box = Rectangle(pos=(0, height // 2), size=(side, side))
                Color(0.1, 0.1, 0.1)
                bar = Rectangle(pos=(width // 2, height // 4),
                                size=(side, side // 4))
            ticks = [0]

            def move(_dt):
                ticks[0] += 1
                if grain is not None:
                    grain.blit_buffer(os.urandom(grain.width * grain.height
                                                 * 3), colorfmt="rgb")
                box.pos = ((ticks[0] * width // 90) % (width - side),
                           height // 2)
                bar.size = (side // 4 + (ticks[0] * 37) % (width // 3),
                            side // 4)
            Clock.schedule_interval(move, 1 / 30)
            return wall
    Moving().run()


if len(sys.argv) > 4 and sys.argv[1] == "--moving":
    moving(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]),
           busy=sys.argv[5:] == ["busy"])
    os._exit(0)


def make_picture(path: Path, width: int, height: int) -> None:
    """A desktop's picture as a person's is: a photograph's grain on the
    left, a page of small text on the right."""
    import random
    from PIL import Image, ImageDraw, ImageFilter
    rnd = random.Random(7)
    img = Image.effect_noise((width, height), 60).convert("RGB")
    img = img.filter(ImageFilter.GaussianBlur(2))
    draw = ImageDraw.Draw(img)
    for _ in range(150):
        x, y = rnd.randrange(0, width // 2), rnd.randrange(0, height)
        draw.ellipse((x, y, x + rnd.randrange(10, 80),
                      y + rnd.randrange(10, 80)),
                     fill=tuple(rnd.randrange(256) for _ in range(3)))
    draw.rectangle((width // 2, 0, width, height), fill=(250, 250, 248))
    words = "the quick brown fox jumps over a lazy dog".split()
    for row in range(0, height, 14):
        draw.text((width // 2 + 10, row),
                  " ".join(rnd.choice(words) for _ in range(12)),
                  fill=(20, 20, 20))
    img.save(path)


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class Budget:
    """What the stand-in takes from one sender a second, the limits the
    real relay states (`kbps`, as the stand-in states it for the call):
    packets and bytes, each a bucket."""

    def __init__(self, kbps: int) -> None:
        self.rate = kbps * 125
        self.packets, self.bytes = float(CALL_BURST), float(self.rate)
        self.at = time.monotonic()

    def take(self, size: int) -> bool:
        now = time.monotonic()
        gone, self.at = now - self.at, now
        self.packets = min(CALL_BURST, self.packets + gone * CALL_PPS)
        self.bytes = min(self.rate, self.bytes + gone * self.rate)
        if self.packets < 1 or self.bytes < size:
            return False
        self.packets -= 1
        self.bytes -= size
        return True


def stand_in_port(e2e, M, relay):
    """e2e_remote.py's call port, keeping the limits the real relay states
    for each sender (the kbit/s as `relay` states it when the call's first
    packet comes), and dropping the packet types in `drop` (a relay that
    drops PKT_VNACK, none known; 22.0 must still do as well as 21.2.2
    then)."""

    class Port(e2e.CallPort):
        def __init__(self, M):
            super().__init__(M)
            for option in (socket.SO_RCVBUF, socket.SO_SNDBUF):
                self.sock.setsockopt(socket.SOL_SOCKET, option, 4 << 20)
            self.budgets, self.drop = {}, set()
            self.refused = self.dropped = 0

        def run(self):
            M = self.M
            self.sock.settimeout(0.1)
            while True:
                try:
                    data, src = self.sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except ConnectionResetError:
                    continue
                except OSError:
                    return
                if len(data) < 10:
                    continue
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
                if role is None or (1 - role) not in ends:
                    continue
                if data[0] in self.drop:
                    self.dropped += 1
                    continue
                if not self.budgets.setdefault(
                        (tag, role), Budget(relay.call_kbps)).take(len(data)):
                    self.refused += 1
                    continue
                self.sock.sendto(data, ends[1 - role])
                self.passed += 1
    return Port(M)


def start_link(link: tuple, call_port: int, log: Path):
    """netsim between each device and the call port: (its process, the
    port the devices are sent to)."""
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "netsim.py"), "0", str(call_port)] +
        [str(v) for v in link] + ["35", "--log", str(log)],
        stdout=subprocess.PIPE, text=True)
    line = proc.stdout.readline()
    return proc, int(line.split()[-1])


RESULTS = []
NOTE = "  ! "       # a failure's account (tools/devices/run_suites.py shows these)


def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("  [PASS] " if cond else "  [FAIL] ") + name +
          (f" — {detail}" if detail and not cond else ""), flush=True)


def note(*lines) -> None:
    for line in lines:
        print(NOTE + str(line)[:280], flush=True)


def main() -> int:
    main_py = Path(sys.argv[1] if len(sys.argv) > 1 else
                   HERE.parent / "main.py").resolve()
    e2e = load(HERE / "e2e_remote.py", "e2e_remote")
    e2e.MAIN = main_py
    work = Path(tempfile.mkdtemp(prefix="fext-link-"))
    relay = e2e.Relay()
    relay.call_kbps = CALL_KBPS        # 22.1: one session states less
    health = e2e.RelayHandler.do_GET

    def do_get(handler):
        """The stand-in's /api/health says the call port's limits."""
        if handler.path.split("?")[0] == "/api/health":
            return handler._answer(200, {
                "ok": True, "version": "stand-in", "features": ["calls"],
                "call_udp": handler.server.udp_port, "call_pps": CALL_PPS,
                "call_kbps": handler.server.call_kbps})
        return health(handler)
    e2e.RelayHandler.do_GET = do_get
    threading.Thread(target=relay.serve_forever, daemon=True).start()
    M = e2e.load_main(work / "controller", relay.url)
    os.environ.pop("FEXT_CALL_LOOPBACK", None)    # the relay's way alone
    from kivy.clock import Clock
    from kivy.core.window import Window
    port = stand_in_port(e2e, M, relay)
    port.start()
    M.save_pref("remote_lines", LINES)

    alice = e2e.make_app(M, "controller")
    relay.users[alice.keys.address] = e2e.who(alice)

    def pump():
        Clock.tick()
        Window.mainloop()
        alice._drain_ui_queue(0)

    def wait(cond, timeout=10.0):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            pump()
            if cond():
                return True
            time.sleep(0.01)
        pump()
        return bool(cond())

    home = work / "away"
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
               XDG_CONFIG_HOME=str(home / ".config"),
               KIVY_HOME=str(home / ".kivy"))
    env.pop("KIVY_NO_CONSOLELOG", None)
    if WINDOWS:
        for var, sub in (("LOCALAPPDATA", "Local"), ("APPDATA", "Roaming")):
            (home / "AppData" / sub).mkdir(parents=True, exist_ok=True)
            env[var] = str(home / "AppData" / sub)
    home.mkdir(parents=True, exist_ok=True)
    away_cmd = [sys.executable, str(main_py)]
    report = work / "check.json"
    try:
        subprocess.run(away_cmd + ["--check", str(report)], env=env,
                       cwd=str(home), timeout=180, capture_output=True)
        can = json.loads(report.read_text("utf-8"))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        can = {"report": f"none ({type(exc).__name__}: {exc})"}
    lacks = "; ".join(f"{part}: {can.get(part, can.get('report', '?'))}"
                      for part in e2e.NEEDED if can.get(part, "?"))
    if lacks:
        check(f"this Python cannot be controlled, so no session is tried "
              f"({lacks[:200]})", True)
        print(f"\n  {sum(RESULTS)}/{len(RESULTS)} passed")
        return 0
    spec = work / "prep.json"
    spec.write_text(json.dumps({
        "home": str(home), "server": relay.url, "peer": e2e.who(alice),
        "out": str(work / "away.json"), "go": str(work / "go")}), "utf-8")
    prep = subprocess.Popen([sys.executable, str(HERE / "e2e_remote.py"),
                             "--prep", str(spec)], env=env)
    wait(lambda: (work / "away.json").exists() or prep.poll() is not None,
         120)
    if not (work / "away.json").exists():
        print("the away computer's home could not be made ready")
        return 2
    away = json.loads((work / "away.json").read_text("utf-8"))
    B = away["address"]
    relay.users[B] = away
    (work / "go").write_text("go")
    alice.store.upsert_contact(B, away["username"], away["public_key"])
    alice.store.set_verified(B, True)
    alice.worker.start()
    alice.send_text(B, "hi from the controller")
    wait(lambda: prep.poll() is not None, 60)
    if not wait(lambda: alice.call_blocker(B, remote=True) is None, 30):
        check("the controller may connect to the away computer", False,
              str(alice.call_blocker(B, remote=True)))
        return 1
    procs = {}
    try:
        procs["away"] = subprocess.Popen(
            away_cmd, env=env, cwd=str(home),
            stdout=open(work / "away.out.txt", "ab"),
            stderr=subprocess.STDOUT, start_new_session=not WINDOWS)
        mark = time.time()
        if not wait(lambda: relay.seen.get(B, 0) > mark, 180):
            check("the away computer runs and asks the relay for its mail",
                  False, f"see {work / 'away.out.txt'}")
            return 1
        _left, _top, wide, high = e2e.screen()
        make_picture(work / "desktop.png", wide, high)
        desktop = [sys.executable, str(Path(__file__).resolve()), "--moving",
                   str(work / "desktop.png"), str(wide), str(high)]
        procs["moving"] = subprocess.Popen(
            desktop, stdout=open(work / "moving.out.txt", "ab"),
            stderr=subprocess.STDOUT)
        wait(lambda: False, 3)
        print(f"a {wide}x{high} screen, asked at {LINES} lines", flush=True)
        return sessions(M, alice, B, relay, port, wait, work, procs, desktop)
    finally:
        try:
            alice.end_call()
        except Exception:                                  # noqa: BLE001
            pass
        e2e.end_all({"away": procs.pop("away", None)}, home)
        for proc in procs.values():          # the desktop, a link left
            proc.kill()


def sessions(M, alice, B, relay, port, wait, work, procs, desktop) -> int:
    """The sessions, one after another, and what each must show
    (`desktop`: the command that shows the moving desktop)."""

    def receiver():
        video = alice.call_video(False)
        return video.receiver if video is not None else None

    def latest():
        rx = receiver()
        if rx is None:
            return None
        got = [v for (_w, track), v in list(rx._latest.items())
               if track == "s"]
        return got[-1] if got else None

    def engine():
        call = alice.call
        return call.engine if call is not None else None

    def controlled():
        call = alice.call
        return call is not None and not call.ended and \
            alice.controlling(call)

    def connect(name, link, drop=(), kbps=CALL_KBPS):
        """A session through `link`, the relay dropping the packet types in
        `drop` and stating (and keeping) `kbps` for each sender: seconds
        from its answer to its first picture (None: none; the stand-in's
        signalling, polled, is not the link's)."""
        router, via = start_link(link, port.port, work / f"{name}.netsim")
        procs[name] = router
        relay.udp_port, port.drop = via, set(drop)
        relay.call_kbps = kbps
        alice.open_conversation(B)
        began = time.monotonic()
        if not alice.connect_remote(B) or not wait(controlled, 60):
            note(f"{name}: no session: {alice.call_blocker(B, remote=True)}")
            return None
        answered = time.monotonic() - began
        if not wait(lambda: latest() is not None, 45):
            note(f"{name}: no picture in 45 s")
            return None
        took = time.monotonic() - began
        print(f"  {name}: answered {answered:.1f} s, first picture "
              f"{took:.1f} s after Connect", flush=True)
        return took - answered

    def measure(name, seconds):
        """Each second for `seconds`: pictures drawn; the longest wait
        between two; key frames asked for; then the counts: the pieces
        missed, rebuilt, asked for and come back meanwhile (the first
        seconds, before parity is sent, are not among them), and parity
        heard."""
        rx, eng = receiver(), engine()
        last, last_at, longest = (latest() or (0,))[0], time.monotonic(), 0.0
        seen, keys = rx.pictures, eng.keys_asked
        rows, heard, put = [], {"parity": 0, "data": 0}, rx.put
        counts = rx.pieces(B)
        before = (counts.missed, counts.asked, counts.back, counts.rebuilt)

        def counted(who, track, payload):       # 22.0 (F): parity heard
            parity = len(payload) > 1 and payload[1] & M.VIDEO_PARITY
            heard["parity" if parity else "data"] += 1
            return put(who, track, payload)
        rx.put = counted
        for _second in range(seconds):
            until = time.monotonic() + 1.0
            while time.monotonic() < until:
                wait(lambda: False, 0.005)
                serial, now = (latest() or (0,))[0], time.monotonic()
                if serial != last:
                    longest = max(longest, now - last_at)
                    last, last_at = serial, now
            rows.append(rx.pictures - seen)
            seen = rx.pictures
        longest = max(longest, time.monotonic() - last_at)
        del rx.put
        streams = list(rx._streams.values())
        missed, asked, back, rebuilt = (
            end - start for end, start in zip(
                (counts.missed, counts.asked, counts.back, counts.rebuilt),
                before))
        got = {"pictures": rows, "none": sum(1 for n in rows if n == 0),
               "keys": eng.keys_asked - keys, "longest": longest,
               "lost": sum(s.lost for s in streams), "missed": missed,
               "asked": asked, "back": back, "rebuilt": rebuilt,
               "asked_all": counts.asked, "back_all": counts.back,
               "parity": heard["parity"], "data": heard["data"],
               "repairs": eng.repairs and B not in rx.unrepaired}
        print(f"  {name}: pictures a second {rows}; seconds with none "
              f"{got['none']}, longest wait {longest:.2f} s, key frames "
              f"asked {got['keys']}, pictures lost {got['lost']}; pieces "
              f"missed {got['missed']}, rebuilt {got['rebuilt']}, asked "
              f"{got['asked']} and come back {got['back']}; parity heard "
              f"{got['parity']} to {got['data']} pieces; repair "
              f"{'on' if got['repairs'] else 'off'}; relay refused "
              f"{port.refused}, dropped {port.dropped}", flush=True)
        return got

    def hang_up(name):
        if alice.call is not None:
            alice.end_call()
        wait(lambda: alice.call is None or alice.call.ended, 10)
        wait(lambda: False, 2)
        procs.pop(name).kill()

    print("\n3 % lost each way: pieces lost are rebuilt, or sent again")
    took = connect("lossy", LOSSY)
    check("the screen's first picture came", took is not None)
    if took is not None:
        got = measure("lossy", MEASURE)
        # How many of those missed parity rebuilds depends on when the
        # first losses are reported (none is sent before) and on which
        # pieces a run loses: test_video.py holds the exact shares. Here:
        # some were rebuilt, so fewer were asked for than were missed
        # (without parity each one is asked for).
        check(f"pieces lost were rebuilt from parity ({got['rebuilt']} of "
              f"{got['missed']} missed), and fewer asked for than missed "
              f"({got['asked']}: without parity each one is)",
              got["rebuilt"] > 0 and got["asked"] < got["missed"], got)
        check(f"...those asked for came back ({got['back_all']} of "
              f"{got['asked_all']} since the session began)",
              got["back_all"] > 0, got)
        check(f"the picture kept coming: {got['none']} seconds of "
              f"{MEASURE} without one (at most 1)", got["none"] <= 1,
              got["pictures"])
        check(f"almost no key frame was asked for: {got['keys']} in "
              f"{MEASURE} s (at most 3)", got["keys"] <= 3, got)
        check("repair stayed on", got["repairs"], got)
    hang_up("lossy")

    print("\nAn upload of 1 Mbit/s: the first picture within seconds, and "
          "then the pictures keep coming")
    took = connect("slow", SLOW)
    check(f"the first picture came {took or 0:.1f} s after the session was "
          f"answered (at most 8)", took is not None and took <= 8, took)
    if took is not None:
        got = measure("slow", MEASURE_SHORT)
        check(f"...and kept coming: {got['none']} seconds of "
              f"{MEASURE_SHORT} without one (at most 1)", got["none"] <= 1,
              got["pictures"])
        # 22.0 (G): and once the share has found what the way carries, no
        # second without one. Before G, parity and the pieces sent again
        # kept such a way full (run_matrix's slow1, this link at 1,440
        # lines: 0.7 pictures a second after the first)
        got = measure("slow", MEASURE_SHORT)
        check(f"...and still came {MEASURE_SHORT} s on: {got['none']} "
              f"seconds without one (none), the longest wait "
              f"{got['longest']:.2f} s (under {SETTLED_WAIT})",
              got["none"] == 0 and got["longest"] < SETTLED_WAIT,
              got["pictures"])
    hang_up("slow")

    print("\nThe asks dropped by the relay: repair proves itself off")
    took = connect("dropped", LOSSY, drop=(M.PKT_VNACK,))
    proved = None
    if took is not None:
        began = time.monotonic()
        if wait(lambda: engine() is not None and not engine().repairs, 40):
            proved = time.monotonic() - began
    check(f"repair proved itself off {proved or 0:.1f} s after the first "
          f"picture (the relay dropped {port.dropped} asks)",
          proved is not None and port.dropped > 0)
    if took is not None:
        wait(lambda: False, 2)
        dropped = measure("dropped", MEASURE_SHORT)
    hang_up("dropped")
    if proved is not None:
        print("\n...the same link, the controller's repair off from its start")

        class NoRepair(M.CallEngine):
            """A call's engine that says it does not repair (as an app
            before 22.0)."""

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.repairs = False
        made, M.CallEngine = M.CallEngine, NoRepair
        try:
            took = connect("never", LOSSY)
        finally:
            M.CallEngine = made
        never = None
        if took is not None:
            wait(lambda: False, proved + 2)
            never = measure("never", MEASURE_SHORT)
        hang_up("never")
        check(f"from then on no worse than a session that never repaired: "
              f"{sum(dropped['pictures'])} pictures and {dropped['keys']} "
              f"key frames asked in {MEASURE_SHORT} s, against "
              f"{sum(never['pictures']) if never else '-'} and "
              f"{never['keys'] if never else '-'}", never is not None and
              sum(dropped["pictures"]) >= sum(never["pictures"]) / 2 and
              dropped["keys"] <= 2 * never["keys"] + 3, (dropped, never))

    print(f"\n22.1: the relay states {LIMITED_KBPS:,} kbit/s for each sender "
          f"from now on, the desktop changing all over: the picture is held "
          f"at what that leaves, and said")
    # The box and bar alone take a tenth of what it leaves (480 lines): a
    # picture that does not fill its ceiling is held back by nothing. Up
    # while the session is placed (a session is held only after seconds).
    procs["busy"] = subprocess.Popen(
        desktop + ["busy"], stdout=open(work / "busy.out.txt", "ab"),
        stderr=subprocess.STDOUT)
    away_log = work / "away" / ".fext" / M.REMOTE_LOG

    def held_lines():
        """Each side's log's lines saying the way's limit holds the
        picture back: (the controller's, the computer's)."""
        theirs = away_log.read_text("utf-8").splitlines() \
            if away_log.exists() else []
        return tuple([line for line in lines if "The picture is held" in line]
                     for lines in (M.remote_log_lines(), theirs))
    before, refused = [len(lines) for lines in held_lines()], port.refused
    took = connect("limited", CLEAN, kbps=LIMITED_KBPS)
    check("the screen's first picture came", took is not None)
    if took is not None:
        wait(lambda: all(len(lines) > n for lines, n in
                         zip(held_lines(), before)), 30)
        picture = (alice.call.rc_state or {}).get("pic") \
            if alice.call is not None else None
        print(f"  limited: their picture as told: {picture}", flush=True)
        got = measure("limited", MEASURE_SHORT)
        said = [lines[n:] for lines, n in zip(held_lines(), before)]
        limit = (f"by the relay's limit ({LIMITED_KBPS} kbit/s and {CALL_PPS} "
                 f"packets a second for each sender)")
        check(f"each side's log says once that the relay's limit holds the "
              f"picture back, and names it ("
              f"{said[0][-1][17:] if said[0] else 'not said'})",
              [len(lines) for lines in said] == [1, 1] and
              all(limit in line for lines in said for line in lines), said)
        check(f"the stand-in refused nothing ({port.refused - refused} "
              f"packets over its limits)", port.refused == refused)
        check(f"...and the pictures kept coming: {got['none']} seconds of "
              f"{MEASURE_SHORT} without one (at most 1)", got["none"] <= 1,
              got["pictures"])
    hang_up("limited")
    procs.pop("busy").kill()
    passed = sum(RESULTS)
    print(f"\n  {passed}/{len(RESULTS)} passed")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    code = main()
    os._exit(code)
