#!/usr/bin/env python3
"""The wallet, the global chat and Settings › Ferritecoin (23.0), in the app
started as a real start does.

    xvfb-run -a python3 desktop/test_wallet.py main.py

The app is started as App.run() starts it (App._run_prepare, as
desktop/smoke_desktop.py does), with an identity on its disk, its sync
worker left out and its relay a stub in this file: an HTTP server on
127.0.0.1 that answers /api/health, the directory's lookup and relay
14.0's chain routes (CONTRACT.md §4) as the test sets them, and records
each request with its signature's headers. One's own node is
desktop/fake_node.py, the stand-in for Ferrite Core, reached through
NodeChain on the main network; the server's, the stub relay through
RelayChain. The device's keystore is a stand-in too (no system keystore
is needed). The pages are driven as a person drives them: rows and
buttons released, Back pressed as Kivy's window loop delivers it. Nothing
in this round builds, signs or sends a transaction: the suite checks that
no page asked to.
"""
import base64
import hashlib
import hmac
import http.server
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
from pathlib import Path

os.environ.setdefault("KIVY_WINDOW", "sdl2")
if sys.platform.startswith("linux"):     # xvfb-run's X display
    os.environ.setdefault("SDL_VIDEODRIVER", "x11")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("KIVY_AUDIO", "sdl2")
os.environ["KIVY_NO_ARGS"] = "1"
os.environ["KIVY_NO_CONSOLELOG"] = "1"
HOME = tempfile.mkdtemp(prefix="fext-wallet-")
os.environ["HOME"] = HOME
os.environ["USERPROFILE"] = HOME
os.environ["FEXT_LANG"] = "en"          # the English the checks read
os.environ.pop("FEXT_SHOW_ANDROID_SETTINGS", None)

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("  [PASS] " if cond else "  [FAIL] ") + name
          + (f" — {detail}" if detail and not cond else ""), flush=True)


def section(title):
    print(f"\n{title}", flush=True)


# =============================================================================
#  The stub relay: started before main.py is read (it reads its address once)
# =============================================================================
class StubRelay:
    """The relay's routes this suite needs, answered as the test sets them
    (`answers`: a path to a function of the query, giving (status, body)),
    each request kept with its signature's headers."""

    def __init__(self):
        self.requests, self.answers, self.directory = [], {}, {}

    def start(self):
        relay = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self, method):
                parts = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(parts.query))
                relay.requests.append({
                    "method": method, "path": parts.path, "query": query,
                    "address": self.headers.get("X-Client-Address"),
                    "signature": self.headers.get("X-Auth-Signature")})
                found = relay.answers.get(parts.path)
                if parts.path == "/api/health":
                    status, body = 200, {"ok": True}
                elif parts.path == "/api/users/lookup":
                    known = relay.directory.get(query.get("address"))
                    status, body = (200, known) if known else (404, {
                        "error": {"code": "not_found",
                                  "message": "no such user"}})
                elif found is not None:
                    status, body = found(query)
                else:
                    status, body = 404, {"error": {"code": "not_found",
                                                   "message": "not found"}}
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self._answer("GET")

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self._answer("POST")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                      Handler)
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def chain_asked(self):
        return [r for r in self.requests if r["path"].startswith(
            "/api/chain/")]


RELAY = StubRelay()
os.environ["FEXT_SERVER_URL"] = RELAY.start()

CLIENT = sys.argv[1] if len(sys.argv) > 1 else "main.py"
spec = importlib.util.spec_from_file_location("fext_wallet", CLIENT)
M = importlib.util.module_from_spec(spec)
sys.modules["fext_wallet"] = M
spec.loader.exec_module(M)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_node import FakeNode                                  # noqa: E402
from kivy.base import EventLoop                                 # noqa: E402
from kivy.core.clipboard import Clipboard                       # noqa: E402
from kivy.core.window import Window                             # noqa: E402
from kivy.metrics import dp                                     # noqa: E402

SEALED = {}


class Keystore:
    """This suite's stand-in for the device's keystore: what it seals is
    kept here, and prefs.json holds only its reference."""
    there = True

    @classmethod
    def available(cls):
        return cls.there

    @staticmethod
    def seal(secret):
        SEALED["ref:test"] = bytes(secret)
        return "ref:test"

    @staticmethod
    def open(sealed):
        if sealed not in SEALED:
            raise M.BackupError("gone")
        return SEALED[sealed]


M.DeviceKeystore = Keystore
left = []                       # each time the app left for the home screen
M.android_move_to_back = lambda: left.append(1) or True
# The sync worker is left out: the stub relay carries no messages.
M.FextApp._start_worker = lambda self: setattr(self, "worker", None)
THREADS = []                    # the threads the sources were asked on
for cls in (M.NodeChain, M.RelayChain):
    for name in ("status", "coins", "posts", "test"):
        real = getattr(cls, name, None)
        if real is None:
            continue

        def seen(self, *a, _real=real, **k):
            THREADS.append(threading.current_thread().name)
            return _real(self, *a, **k)
        setattr(cls, name, seen)


def tick(seconds=0.3):
    """The app's loop, as App.run() turns it: the clock and a frame."""
    end = time.time() + seconds
    while time.time() < end:
        EventLoop.idle()
        time.sleep(0.005)


def wait_until(cond, seconds=15.0):
    end = time.time() + seconds
    while time.time() < end:
        EventLoop.idle()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.01)
    return False


def walk(root):
    for child in root.children:
        yield child
        yield from walk(child)


def sheets():
    return [w for w in Window.children if isinstance(w, M.ModalView)]


def top_sheet():
    """The sheet over the others (the window's newest child)."""
    found = sheets()
    return found[0] if found else None


def chinese(text):
    return any("\u4e00" <= c <= "\u9fff" for c in text)


def close_sheets():
    for sheet in sheets():
        sheet.dismiss(animation=False)
    tick(0.2)


def texts(root):
    """Every label's words under `root` (capitals as drawn)."""
    found = []
    for w in walk(root):
        if isinstance(w, (M.Label, M.CapsLabel)) and getattr(w, "text", ""):
            found.append(w.text)
        elif isinstance(w, M.SelectableText):
            found.append(w.text)
    return found


def row(root, title, kind=None):
    """The row (ListRow, DrawerRow) titled `title` under `root`."""
    for w in walk(root):
        if isinstance(w, kind or (M.ListRow, M.DrawerRow)) and \
                getattr(getattr(w, "title", None), "text", None) == title:
            return w
    raise LookupError(f"no row {title!r}")


def titles_in(root):
    """The titles of the rows under `root`, top to bottom."""
    return [w.title.text for w in walk(root)
            if isinstance(w, M.ListRow)][::-1]


def button(root, words):
    for w in walk(root):
        if isinstance(w, M.Btn) and w.text == words.upper():
            return w
    raise LookupError(f"no button {words!r}")


def release(widget, settle=0.3):
    widget.dispatch("on_release")
    tick(settle)


def press_back(phone=False):
    """Back as Kivy's window loop delivers it (smoke_desktop.py's)."""
    was = M.IS_ANDROID, list(M._SDK)
    if phone:
        M.IS_ANDROID, M._SDK[:] = True, [21]
    try:
        if not Window.dispatch("on_key_down", 27, 41, None, []):
            Window.dispatch("on_keyboard", 27, 41, None, [])
    finally:
        M.IS_ANDROID, M._SDK[:] = was
    tick(0.5)


def prefs_text():
    return Path(HOME, ".fext", "prefs.json").read_text("utf-8")


def menu_row(title):
    """A row of the menu (NavDrawer), opened over the chat list."""
    app.open_drawer()
    tick(0.6)
    try:
        return row(app.drawer.column, title, M.DrawerRow)
    except LookupError:
        return None


def no_trace(words):
    return not any(w in words for w in ("Traceback", "Error", "Exception",
                                        "ChainError", "<", "detail"))


# =============================================================================
#  The people, the chain
# =============================================================================
keys = M.IdentityManager()
priv, *_ = M.mine_identity()
ME = keys.add_identity(priv, "Personal")
keys.activate(ME)
keys.set_username("kit")
MAIN = M.CHAIN_PARAMS["main"]
MINE = M.address_script(ME, MAIN)
POSTER_KEY = 0x5EED * 7919 + 11
POSTER_PUB = M.pub_to_compressed(M.priv_to_pub(POSTER_KEY))
POSTER = M.address_from_pub_bytes(POSTER_PUB)
POSTER_SCRIPT = M.address_script(POSTER, MAIN)
RELAY.directory[POSTER] = {"address": POSTER, "username": "pat",
                           "public_key": POSTER_PUB.hex()}
# Someone whose post only the server's page shows: their name comes from the
# directory there, never from one's own node.
QUINN_PUB = M.pub_to_compressed(M.priv_to_pub(0x5EED * 7919 + 13))
QUINN = M.address_from_pub_bytes(QUINN_PUB)
RELAY.directory[QUINN] = {"address": QUINN, "username": "quinn",
                          "public_key": QUINN_PUB.hex()}

node = FakeNode(network="main")
NODE_URL = node.start()
STRANGER = M.script_address(node.stranger_script, MAIN)
node.mine(3)
node.fund(MINE, 1_250_000_000)                       # 12.5 FEC, in a block
node.fund(MINE, 5_000_000_000, coinbase=True, confirmations=3)  # 50, mined
node.fund(MINE, 70_000_000, confirmations=0)         # 0.7, waiting
LINK = "https://example.org/ferrite?x=1"
node.post(f"Hello from the chain. See {LINK} for more.")
node.post('{"p":"fec-20","op":"mint","tick":"FEXT","amt":"3461"}')
node.post(bytes([0, 1, 2, 3, 250]))                  # data that is not text
LONG = "The ridge path " + "and the long way round " * 30
node.post(LONG)
node.post("Pat writes here too", paid_by_script=POSTER_SCRIPT)
node.post("A post waiting for a block", confirmations=0)
M.save_pref("chain", {"source": "node", "node": {
    "url": NODE_URL, "user": "user", "folder": "", "network": "main"},
    "global_chat": False})
M.save_node_password("pass")

# =============================================================================
section("Starting as a real start does")
app = M.FextApp()
app._dismiss_splash = lambda *_a: None
app._probe_transport = lambda: None
try:
    app._run_prepare()
    Window.size = (dp(400), dp(820))
    app._splash_gone()
    tick(1.0)
    check("App.run()'s start builds the app, with the wallet's and the "
          "global chat's pages among its screens",
          {"wallet", "global_chat"} <= set(app.manager.screen_names) and
          app.root in Window.children, str(app.manager.screen_names))
    check("...the identity on disk is the one in use, its relay client the "
          "stub's", app.keys.address == ME and app.api is not None and
          app.manager.current == "chats")
except Exception as exc:
    check("the app starts as App.run() starts it", False,
          f"{type(exc).__name__}: {exc}")
    traceback.print_exc()
    os._exit(1)

# =============================================================================
section("The wallet, from one's own node (NodeChain to the stand-in)")
found = menu_row("Wallet")
titles = [w.title.text for w in app.drawer.column.children[::-1]
          if isinstance(w, M.DrawerRow)]
check("the menu has Wallet beside Settings (and no Global chat while it "
      "is off)", found is not None and "Wallet" in titles and
      titles[titles.index("Wallet") + 1] == "Settings" and
      "Global chat" not in titles, str(titles))
release(found, 0.6)
screen = app.wallet_screen
check("its row opens the Wallet page", app.manager.current == "wallet")
check("...it is read at once: the balance comes",
      wait_until(lambda: app.chain.coins is not None))
tick(0.3)
check("the balance: what is in blocks, a coinbase among it, in FEC",
      screen.amount.text == "62.5 FEC", screen.amount.text)
check("...and what waits for a block, said apart",
      "and 0.7 FEC waiting for a block" in screen.waiting.text,
      screen.waiting.text)
tip = app.chain.status["height"]
mined = next((c for c in app.chain.coins or () if c["coinbase"]), None)
check("...the newly mined coin said, with the block it can be spent from "
      "(100 after its own)", mined is not None and
      f"50 FEC of it newly mined: it can be spent from block "
      f"{mined['height'] + 100}" in screen.waiting.text,
      repr(screen.waiting.text))
check("the source's state in a line: whose node, up to date, the height",
      screen.state_line.text == f"Your own Ferrite Core: up to date, "
      f"block {tip}", screen.state_line.text)
check("the coins: one in a block, the coinbase, the waiting one (height "
      "0), whole satoshi from the node",
      sorted((c["sat"], c["height"] > 0, c["coinbase"])
             for c in app.chain.coins) == [
          (70_000_000, False, False), (1_250_000_000, True, False),
          (5_000_000_000, True, True)], str(app.chain.coins))
check("every call ran on a worker thread of the app, never the screen's",
      THREADS and all(t.startswith("chain-") for t in THREADS),
      str(THREADS))
shown = [w for w in walk(screen.receive) if isinstance(w, M.SelectableText)]
check("Receive: the identity's address in full, in text that can be "
      "selected", len(shown) == 1 and shown[0].text == ME and
      shown[0].readonly)
Clipboard.copy("")
release(row(screen.receive, "Copy address"))
check("...Copy address copies it", Clipboard.paste() == ME,
      repr(Clipboard.paste()))
release(row(screen.receive, "Copy link"))
check("...Copy link copies ferrite:<address>",
      Clipboard.paste() == "ferrite:" + ME, repr(Clipboard.paste()))
codes = [w for w in walk(screen.receive) if isinstance(w, M.KivyImage)]
check("...its code, drawn as the profile draws the identity's (the same "
      "texture)", len(codes) == 1 and codes[0].texture is
      M.qr_texture(ME))
check("...and the line that says whoever pays it sees whose it is",
      "Whoever pays it can see the name it belongs to: @kit." in
      texts(screen.receive))
asked = len(node.calls)
release(next(w for w in walk(screen.appbar) if isinstance(w, M.IconButton)
             and w.label == "Refresh"))
check("the page's Refresh asks again",
      wait_until(lambda: len(node.calls) > asked and
                 not app.chain.busy("wallet")))
check("...and it is asked again every 30 seconds while it shows",
      app.chain._timer is not None and app.chain._timer.timeout == 30.0)
asked = len(node.calls)
app.chain._tick(0)
check("...a turn of that timer asks the node again",
      wait_until(lambda: len(node.calls) > asked and
                 not app.chain.busy("wallet")))
sent = [m for m, _p in node.calls if m in ("sendrawtransaction",
                                           "testmempoolaccept")]
check("nothing was built, signed or sent: the node was never offered a "
      "transaction", not sent, str(sent))

node.stop()
release(next(w for w in walk(screen.appbar) if isinstance(w, M.IconButton)
             and w.label == "Refresh"))
check("one's own node stopped: the page says so in plain words, never a "
      "trace", wait_until(lambda: app.chain.trouble is not None) and
      screen.state_line.text == "Your Ferrite Core does not answer. Is it "
      "running, with server=1 in its ferrite.conf?" and
      no_trace(screen.state_line.text), screen.state_line.text)
check("...the balance last read stays", screen.amount.text == "62.5 FEC")
offer = [w for w in walk(screen.offer) if isinstance(w, M.ListRow)]
check("...and it offers the server, without changing the source itself",
      [w.title.text for w in offer] == ["Use the Ferritext server instead"]
      and M.chain_settings()["source"] == "node")
NODE_URL = node.start()                  # started again, on a new port
old = FakeNode(network="main", version=3020000)
OLD_URL = old.start()
old.fund(MINE, 300_000)
M.save_chain_settings(node={"url": OLD_URL})
app.chain.reset()
screen.show()
check("an old node (before 3.3.0): the balance shows, and the rules' "
      "words say what it lacks", wait_until(
          lambda: app.chain.status is not None) and
      screen.amount.text == "0.003 FEC" and
      "Your Ferrite Core is older than 3.3.0: the balance shows; sending "
      "will need 3.3.0 or later" in screen.state_line.text,
      screen.state_line.text)
old.stop()
M.save_chain_settings(node={"url": NODE_URL})
app.chain.reset()

# =============================================================================
section("Back, one page at a time")
left.clear()
press_back()
check("Back on the Wallet: one page back, to the chat list, the app not "
      "left", app.manager.current == "chats" and not left)
check("...and its timer ends once the page is gone",
      app.chain._tick(0) is False and app.chain._timer is None)

# =============================================================================
section("The wallet, from the server (RelayChain to the stub relay)")
STATUS = {"network": "main", "height": 1000, "headers": 1000,
          "synced": True, "pruned": False, "prune_height": 0, "fee_rate": 1,
          "version": 3030000, "subversion": "/Ferrite:3.3.0/",
          "protocolversion": 70017, "softforks": ["mweb", "mwebkernel"],
          "index": {"state": "running", "synced": True, "tip": 1000}}
paid = M.Tx(inputs=[M.TxIn("9f" * 32, 3)], outputs=[
    M.TxOut(77_000, b"\x6a\x00"), M.TxOut(250_000_000, MINE)])
mined = M.Tx(inputs=[M.TxIn("00" * 32, 0xFFFFFFFF, b"\x02\xe8\x03")],
             outputs=[M.TxOut(5_000_000_000, MINE)])
waits = M.Tx(inputs=[M.TxIn("8e" * 32, 1)], outputs=[
    M.TxOut(100_000_000, MINE)])


def coin(tx, vout, height):
    raw = M.tx_bytes(tx)
    # A lie about the amount and the kind, which the app overrules.
    return {"txid": M.tx_id(raw), "vout": vout, "sat": 1, "height": height,
            "coinbase": False, "script": MINE.hex(), "raw": raw.hex()}


RELAY.answers.update({
    "/api/chain/status": lambda q: (200, STATUS),
    "/api/chain/coins": lambda q: (200, {"coins": [
        coin(paid, 1, 990), coin(mined, 0, 950), coin(waits, 0, 0)],
        "tip": 1000})})
M.save_chain_settings(source="server")
app.chain.reset()
app.open_wallet()
check("from the server: the balance read from each coin's own "
      "transaction (the relay's word on an amount is not taken)",
      wait_until(lambda: app.chain.coins is not None) and
      app.wallet_screen.amount.text == "52.5 FEC" and
      "and 1 FEC waiting for a block" in app.wallet_screen.waiting.text,
      app.wallet_screen.amount.text + " / " +
      app.wallet_screen.waiting.text)
check("...the server named as the source, up to date",
      app.wallet_screen.state_line.text ==
      "The Ferritext server: up to date, block 1000",
      app.wallet_screen.state_line.text)
routes = RELAY.chain_asked()
check("...its routes asked signed by this identity, for its own address",
      routes and all(r["address"] == ME and r["signature"] for r in routes)
      and {r["query"].get("address") for r in routes
           if r["path"] == "/api/chain/coins"} == {ME})
for label, answer, words in (
        ("no node beside the server", (503, {"error": {
            "code": "no_node", "message": "no node"}}),
         "This server has no Ferrite Core beside it"),
        ("an older relay, without the chain's routes", (404, {"error": {
            "code": "not_found", "message": "not found"}}),
         "This server is older than the wallet: it needs relay 14.0"),
        ("no answer at all", (502, {"error": {
            "code": "bad_gateway", "message": "x"}}),
         "The server could not be reached")):
    RELAY.answers["/api/chain/status"] = lambda q, a=answer: a
    app.wallet_screen.refresh(by_hand=True)
    check(f"{label}: said in plain words", wait_until(
        lambda w=words: app.wallet_screen.state_line.text == w) and
        not [w for w in walk(app.wallet_screen.offer)
             if isinstance(w, M.ListRow)],
          app.wallet_screen.state_line.text)
RELAY.answers["/api/chain/status"] = lambda q: (200, dict(
    STATUS, version=3020000))
app.wallet_screen.refresh(by_hand=True)
check("an old node beside the server: the rules' words, translated by "
      "name", wait_until(lambda: "This server's Ferrite Core is older than "
                         "3.3.0" in app.wallet_screen.state_line.text),
      app.wallet_screen.state_line.text)
RELAY.answers["/api/chain/status"] = lambda q: (200, STATUS)
check("nothing was sent through the server either",
      not [r for r in RELAY.requests if r["method"] == "POST"])
app.close_wallet()
tick(0.4)

# =============================================================================
section("Settings › Ferritecoin")
app.open_settings_page()
tick(0.6)
heads = [w.caps.text for w in app.settings_screen.body.children[::-1]
         if isinstance(w, M.SectionHead)]
check("a section of its own, after Backup and before Experimental",
      "FERRITECOIN" in heads and heads.index("FERRITECOIN") ==
      heads.index("BACKUP") + 1 and heads.index("EXPERIMENTAL") ==
      heads.index("FERRITECOIN") + 1, str(heads))
card = app.settings_screen.chain_card
check("from the server: where the chain is read, and the global chat's "
      "switch, off", [w.title.text for w in card.children[::-1]
                      if isinstance(w, M.ListRow)] == [
          "Where to read the chain", "Global chat"] and
      not app.settings_screen.chat_switch.active)
release(row(card, "Where to read the chain"))
choice = top_sheet()
check("...a computer may choose its own Ferrite Core",
      titles_in(choice) == ["Ferritext server", "My own Ferrite Core"],
      str(titles_in(choice)))
release(row(choice, "My own Ferrite Core"), 0.6)
card = app.settings_screen.chain_card
check("chosen: kept in prefs.json, and the node's rows shown",
      M.chain_settings()["source"] == "node" and
      [w.title.text for w in card.children[::-1]
       if isinstance(w, M.ListRow)] == [
          "Where to read the chain", "On this computer",
          "On another computer", "Test", "Copy the lines", "Global chat"])
release(row(card, "On this computer"))
folder_sheet = top_sheet()
check("its folder: Ferrite Core's usual one offered, typed as the app's "
      "folders are typed on a computer",
      isinstance(folder_sheet, M.NodeFolderSheet) and
      folder_sheet.folder.text == M.default_node_folder())
folder_sheet.folder.text = os.path.join(HOME, "no-such-folder")
release(button(folder_sheet, "Use this folder"))
check("...a folder that is not there is refused, in words",
      folder_sheet.status.text.startswith("There is no folder") and
      folder_sheet in sheets())
NODE_DIR = Path(HOME, "ferrite-data")
NODE_DIR.mkdir()
folder_sheet.folder.text = str(NODE_DIR)
release(button(folder_sheet, "Use this folder"), 0.5)
check("...one that is: kept, the node on another computer let go",
      M.chain_settings()["node"]["folder"] == str(NODE_DIR) and
      M.chain_settings()["node"]["url"] == "" and
      M.make_chain_source(app).url == "http://127.0.0.1:9573/")
release(row(app.settings_screen.chain_card, "On another computer"))
address_sheet = top_sheet()
address_sheet.url.text = "8.8.8.8"
address_sheet.user.text = "fext"
address_sheet.password.text = "s3cret-pw"
release(button(address_sheet, "Use this node"))
check("a node on another computer whose address is not a home network's: "
      "asked once more (its password would cross unsealed)",
      address_sheet in sheets() and "not on a home network" in
      address_sheet.status.text and
      M.chain_settings()["node"]["url"] == "")
address_sheet.url.text = "192.168.1.20"
release(button(address_sheet, "Use this node"), 0.2)
check("...a home address: kept, as NodeChain takes it, with its user",
      wait_until(lambda: address_sheet not in sheets()) and
      M.chain_settings()["node"]["url"] == "http://192.168.1.20:9573/" and
      M.chain_settings()["node"]["user"] == "fext")
check("...the password kept by the keystore, never in prefs.json",
      M.node_password() == "s3cret-pw" and "s3cret-pw" not in prefs_text()
      and json.loads(prefs_text())["chain_secret"] == "ref:test")
made = M.make_chain_source(app)
check("...and the source made with it",
      isinstance(made, M.NodeChain) and made.url ==
      "http://192.168.1.20:9573/" and made.user == "fext" and
      made._password == "s3cret-pw")
Keystore.there = False
M.save_node_password("")
release(row(app.settings_screen.chain_card, "On another computer"))
address_sheet = top_sheet()
check("no keystore on this computer: the sheet says the password is "
      "asked each time and kept nowhere",
      any("no keystore" in t for t in texts(address_sheet)))
address_sheet.password.text = "only-this-run"
release(button(address_sheet, "Use this node"), 0.2)
check("...typed, it is held for this run only: never in prefs.json",
      wait_until(lambda: address_sheet not in sheets()) and
      app.chain.password == "only-this-run" and
      "only-this-run" not in prefs_text() and M.node_password() == "" and
      M.make_chain_source(app)._password == "only-this-run")
app.chain.password = ""
app.chain.reset()
check("...the next run, the page asks for it in words, and offers to type "
      "it", app.chain.needs_password())
Keystore.there = True
M.save_chain_settings(node={"url": NODE_URL, "user": "user", "folder": ""})
M.save_node_password("pass")
app.chain.reset()
app.settings_screen.show()
tick(0.3)
release(row(app.settings_screen.chain_card, "Test"))
test_sheet = top_sheet()
check("Test: NodeChain.test() on a worker thread, its report as rows",
      wait_until(lambda: test_sheet.status.text == "Every check passed")
      and THREADS[-1].startswith("chain-"), test_sheet.status.text)
report = {w.title.text: w.hint.text for w in walk(test_sheet.rows)
          if isinstance(w, M.ListRow)}
check("...what, passed or not, and the detail in plain words",
      report.get("Reached the node", "").startswith("answered in ") and
      report.get("Network") == "main" and
      report.get("Pruned") == "not pruned" and
      report.get("Call scantxoutset") == "allowed" and
      report.get("OP_RETURN index", "").startswith("running, at block"),
      str(report))
close_sheets()
Clipboard.copy("")
release(row(app.settings_screen.chain_card, "Copy the lines"), 0.2)
lines_sheet = None
check("Copy the lines: copied, and shown",
      wait_until(lambda: isinstance(top_sheet(), M.NodeLinesSheet)) and
      Clipboard.paste().startswith("# Ferritext"))
lines = Clipboard.paste().splitlines()
auth = next((x for x in lines if x.startswith("rpcauth=")), "")
user, _sep, rest = auth[len("rpcauth="):].partition(":")
salt, _sep, digest = rest.partition("$")
kept = M.node_password()
check("...rpcauth as Ferrite Core's rpcauth.py makes it: the user, a salt "
      "and the HMAC-SHA-256 of a fresh password, which the keystore keeps",
      user == "user" and len(salt) == 32 and kept and kept != "pass" and
      digest == hmac.new(salt.encode(), kept.encode(),
                         hashlib.sha256).hexdigest(), auth)
check("...rpcwhitelist: the user, with Appendix B's calls and no other",
      f"rpcwhitelist=user:{','.join(M.NODE_CALLS)}" in lines and
      len(M.NODE_CALLS) == 17)
check("...rpcallowip, and the lines that make it reachable (server, "
      "rpcbind beside 127.0.0.1)",
      any(x.startswith("rpcallowip=") and "/" in x for x in lines) and
      "server=1" in lines and "rpcbind=127.0.0.1" in lines and
      "rpcbind=127.0.0.1" == lines[2])
check("...the password in neither the lines nor prefs.json",
      kept not in Clipboard.paste() and kept not in prefs_text())
made = M.node_conf_lines("ferritext", "pw", "192.168.1.20",
                         "192.168.1.0/24").splitlines()
check("...for a node at a home address: bound there and on 127.0.0.1, "
      "open to this computer's network alone",
      made[1:4] == ["server=1", "rpcbind=127.0.0.1", "rpcbind=192.168.1.20"]
      and "rpcallowip=192.168.1.0/24" in made and
      "rpcwhitelistdefault=0" in made and "opreturnindex=1" in made)
check("a node's address as a person types it, as NodeChain takes it",
      [M.node_url_typed(t) for t in (
          "192.168.1.20", "nas.local:19573", "http://10.0.0.5:9573/",
          "https://[fd00::5]", "ftp://x", "http://u:p@h/", "h/path", "")] ==
      ["http://192.168.1.20:9573/", "http://nas.local:19573/",
       "http://10.0.0.5:9573/", "https://[fd00::5]:9573/", "", "", "", ""])
check("...and which are a home network's (taken without asking)",
      [M.node_host_private(u) for u in (
          "http://192.168.1.20:9573/", "http://10.1.2.3:9573/",
          "http://127.0.0.1:9573/", "http://nas.local:9573/",
          "http://8.8.8.8:9573/", "http://example.org:9573/")] ==
      [True, True, True, True, False, False])
close_sheets()
M.save_node_password("pass")
app.chain.reset()
release(app.settings_screen.chat_switch)
words = top_sheet() if sheets() else None
check("the global chat's switch: its words first, the switch still off",
      isinstance(words, M.GlobalChatWordsSheet) and
      not M.chain_settings()["global_chat"] and
      not app.settings_screen.chat_switch.active)
said = " ".join(texts(words))
check("...public and permanent, tied to the address that paid; the server "
      "may hide some, one's own node nothing",
      "public and permanent" in said and "address that paid for it" in said
      and "this server may hide some" in said and "nothing is hidden" in
      said)
release(button(words, "Turn it on"), 0.6)
check("...turned on once they are read; kept in prefs.json",
      M.chain_settings()["global_chat"] is True and
      app.settings_screen.chat_switch.active)
os.environ["FEXT_SHOW_ANDROID_SETTINGS"] = "1"
app.settings_screen.show()
tick(0.3)
card = app.settings_screen.chain_card
phone_rows = [w for w in card.children[::-1] if isinstance(w, M.ListRow)]
check("Settings as a phone shows them: the server alone, one line saying "
      "a phone's own node comes later",
      [w.title.text for w in phone_rows] == ["Where to read the chain",
                                             "Global chat"] and
      phone_rows[0].hint.text == "The Ferritext server. A phone's own node "
      "comes in a later version.", str([w.title.text for w in phone_rows]))
del os.environ["FEXT_SHOW_ANDROID_SETTINGS"]
M.IS_ANDROID = True
check("...and a phone reads the chain from the server whatever was "
      "chosen", isinstance(M.make_chain_source(app), M.RelayChain) and
      not app.chain.node())
M.IS_ANDROID = False
app.settings_screen.show()
tick(0.2)
check("the settings kept: prefs.json's chain, as CONTRACT.md §5 has it",
      json.loads(prefs_text())["chain"] == {
          "source": "node", "node": {"url": NODE_URL, "user": "user",
                                     "folder": "", "network": "main"},
          "global_chat": True}, prefs_text())
press_back()
check("Back on Settings: one page back", app.manager.current == "chats")

# =============================================================================
section("The global chat, from one's own node")
LOOKUPS = len([r for r in RELAY.requests if r["path"] == "/api/users/lookup"])
found = menu_row("Global chat")
check("switched on: Global chat is a row of the menu", found is not None)
release(found, 0.6)
chat = app.global_chat_screen
check("...it opens the page", app.manager.current == "global_chat")
check("...read at once", wait_until(lambda: chat.read and chat.posts))
tick(0.5)
words = texts(chat.body)
check("the source said at the top: from your own node, unmoderated",
      words and words[-1] == "From your own node, unmoderated", str(words))
rows = [w for w in chat.body.children[::-1] if isinstance(w, M.PostRow)]
check("the waiting post first, marked waiting",
      rows and rows[0].text == "A post waiting for a block" and
      "WAITING" in texts(rows[0]) and
      "waiting for a block" in " ".join(texts(rows[0])))
check("...then the rest, newest first, each with its block",
      [r.post["height"] for r in rows[1:]] == sorted(
          (r.post["height"] for r in rows[1:]), reverse=True) and
      all(f"block {r.post['height']}" in " ".join(texts(r))
          for r in rows[1:]))


def pat_row():
    return next((r for r in chat.body.children if isinstance(r, M.PostRow)
                 and r.text == "Pat writes here too"), None)


tick(0.5)
check("paid for by, from one's own node: the address, shortened, for "
      "whoever is not a contact",
      all(any(t.startswith("paid for by F") and t.endswith("…")
              for t in texts(r)) for r in rows if r.post["paid_by"]))
check("...and the server's directory is never asked who paid (it would "
      "learn which posts are read)",
      len([r for r in RELAY.requests
           if r["path"] == "/api/users/lookup"]) == LOOKUPS)
app.store.upsert_contact(POSTER, "pat", POSTER_PUB.hex())
chat.refresh(by_hand=True)
check("...a contact's name still shows, from this device",
      wait_until(lambda: pat_row() is not None and
                 "paid for by @pat" in texts(pat_row())),
      str(texts(pat_row())) if pat_row() else "")
rows = [w for w in chat.body.children[::-1] if isinstance(w, M.PostRow)]
token = next((r for r in rows if r.kind == "token"), None)
check("a token's post: a compact card of its op, tick and amt",
      token is not None and "FEC-20 TOKEN · MINT" in texts(token) and
      "FEXT · 3461" in texts(token))
check("data that is not text is left out (Show raw shows it)",
      not any(r.kind == "other" for r in rows))
long_row = next((r for r in rows if r.text and r.text.startswith(
    "The ridge path")), None)
check("a long post folded after 500 characters, with Show all",
      long_row is not None and len(long_row.body_label.text) <= 502 and
      long_row.body_label.text.endswith("…") and
      button(long_row, "Show all"))
release(button(long_row, "Show all"), 0.4)
long_row = next(r for r in chat.body.children if isinstance(r, M.PostRow)
                and r.text and r.text.startswith("The ridge path"))
check("...Show all: the whole of it",
      long_row.body_label.text == M.clean_post(LONG.encode()))
linked = next(r for r in chat.body.children if isinstance(r, M.PostRow)
              and r.text and LINK in r.text)
label = linked.body_label
check("a link in a post is a link", label.markup and LINK in label.text)
label.dispatch("on_ref_press", "0")
tick(0.4)
check("...tapped, it asks before leaving the app (where it leads, Open, "
      "Copy), as a link in a chat does",
      isinstance(top_sheet(), M.LinkSheet) and top_sheet().url == LINK)
close_sheets()
pat_row = next(r for r in chat.body.children if isinstance(r, M.PostRow)
               and r.text == "Pat writes here too")
release(pat_row)
menu = top_sheet()
check("a post's menu: copy, and mute whoever paid for it",
      isinstance(menu, M.MenuSheet) and {"Copy the text",
                                         "Mute this address"} <=
      {w.title.text for w in walk(menu) if isinstance(w, M.ListRow)})
release(row(menu, "Mute this address"), 0.6)
check("...muted: their posts left out, for this person only, kept in "
      "schema 16's chain_state",
      app.store.chain_mutes() == [POSTER] and not any(
          isinstance(r, M.PostRow) and r.post["paid_by"] == POSTER
          for r in chat.body.children) and chat.left_out == 1)
release(next(w for w in walk(chat.appbar) if isinstance(w, M.IconButton)
             and w.label == "More"))
page_menu = top_sheet()
check("the page's menu counts what is left out, and offers the undo",
      isinstance(page_menu, M.GlobalChatMenu) and
      row(page_menu, "Muted addresses").hint.text.startswith(
          "1 post on this page left out"))
release(row(page_menu, "Muted addresses"), 0.4)
mutes = top_sheet()
check("...the muted addresses, each with its name",
      isinstance(mutes, M.ChainMutesSheet) and
      [w.title.text for w in walk(mutes) if isinstance(w, M.ListRow)] ==
      ["@pat"])
release(row(mutes, "@pat"), 0.6)
check("...one tapped: unmuted, its posts back",
      app.store.chain_mutes() == [] and any(
          isinstance(r, M.PostRow) and r.post["paid_by"] == POSTER
          for r in chat.body.children))
close_sheets()
release(next(w for w in walk(chat.appbar) if isinstance(w, M.IconButton)
             and w.label == "More"))
release(next(w for w in walk(top_sheet()) if isinstance(w, M.ToggleSwitch)),
        0.4)
rows = [w for w in chat.body.children[::-1] if isinstance(w, M.PostRow)]
raw_words = " ".join(" ".join(texts(r)) for r in rows)
check("Show raw: each row's transaction, output, block and data in hex",
      app.chain.raw and all(f"{r.post['txid']}:{r.post['vout']}" in
                            raw_words for r in rows) and
      "00010203fa" in raw_words)
check("...and data that is not text, said so",
      any(r.kind == "other" and "Data that is not text (5 bytes)" in
          texts(r) for r in rows))
close_sheets()
chat.set_raw(False)
for n in range(52):
    node.post(f"Post number {n}")
chat.refresh(by_hand=True)
check("a page at a time: 50 posts and the waiting ones, then Older",
      wait_until(lambda: len(chat.posts) == 50 and chat.next) and
      button(chat.body, "Older"), f"{len(chat.posts)} {chat.next!r}")
release(button(chat.body, "Older"), 0.2)
check("...Older loads the next page under them",
      wait_until(lambda: len(chat.posts) > 50 and not app.chain.busy(
          "older")) and len(chat.posts) == len({(p["txid"], p["vout"])
                                                 for p in chat.posts}))
kept = app.store.chain_page(app.chain.key())
check("the page last read is kept (chain_posts), one source's",
      kept is not None and len(kept["posts"]) == 50 and
      app.store.chain_page("server") is None)
node.stop()
press_back()
check("Back on the global chat: one page back, the app not left",
      app.manager.current == "chats" and not left)
app.open_global_chat()
tick(0.3)
check("opened again with the node stopped: the kept page at once, and the "
      "trouble said", len([w for w in app.global_chat_screen.body.children
                           if isinstance(w, M.PostRow)]) >= 50 and
      wait_until(lambda: app.global_chat_screen.trouble is not None) and
      "Your Ferrite Core does not answer. Is it running, with server=1 in "
      "its ferrite.conf?" in texts(app.global_chat_screen.body))
offered = [w for w in walk(app.global_chat_screen.body)
           if isinstance(w, M.ListRow)]
check("...the server offered; tapped, the choice is the person's",
      offered and offered[0].title.text == "Use the Ferritext server "
      "instead" and M.chain_settings()["source"] == "node")
RELAY.answers["/api/chain/posts"] = lambda q: (200, {
    "posts": [
        {"txid": "ab" * 32, "vout": 0, "height": 999, "blockhash": "cd" * 32,
         "time": 1797549880, "data": "", "flags": [], "paid_by": POSTER,
         "hidden": True},
        {"txid": "ef" * 32, "vout": 1, "height": 998, "blockhash": "cd" * 32,
         "time": 1797549000, "data": b"From the server".hex(),
         "flags": ["utf8"], "paid_by": "", "hidden": False},
        {"txid": "fe" * 32, "vout": 0, "height": 997, "blockhash": "cd" * 32,
         "time": 2 ** 40, "data": b"A time no calendar holds".hex(),
         "flags": ["utf8"], "paid_by": "", "hidden": False},
        {"txid": "aa" * 32, "vout": 0, "height": 996, "blockhash": "cd" * 32,
         "time": 1797548000, "data": b"Quinn on the server".hex(),
         "flags": ["utf8"], "paid_by": QUINN, "hidden": False}],
    "next": None, "waiting": []})
release(offered[0], 0.4)
chat = app.global_chat_screen
check("...the server now: its label, and its page",
      M.chain_settings()["source"] == "server" and wait_until(
          lambda: chat.read and any(p["hidden"] for p in chat.posts)) and
      "From this server" in texts(chat.body))
tick(0.3)
hidden = [r for r in chat.body.children if isinstance(r, M.PostRow)
          and r.kind == "hidden"]
check("on the server's page the directory is asked who paid: a name",
      wait_until(lambda: any(
          isinstance(r, M.PostRow) and r.text == "Quinn on the server" and
          "paid for by @quinn" in texts(r) for r in chat.body.children)) and
      QUINN in {r["query"].get("address") for r in RELAY.requests
                if r["path"] == "/api/users/lookup"})
check("a post the server hides reads \"Hidden by this server\"",
      len(hidden) == 1 and "Hidden by this server" in texts(hidden[0]))
late = [r for r in chat.body.children if isinstance(r, M.PostRow) and
        r.text == "A time no calendar holds"]
check("...a post whose time no calendar holds (the answer's checks take "
      "up to 2**40) is shown, with its block alone",
      len(late) == 1 and "block 997" in texts(late[0]) and
      M.post_when(2 ** 40) == "")
check("...and the node's page was let go: one source's page at a time",
      app.store.chain_page("server") is not None and
      app.store.chain_page(f"node:{NODE_URL}") is None)
RELAY.answers["/api/chain/posts"] = lambda q: (503, {"error": {
    "code": "no_index", "message": "no index"}})
chat.refresh(by_hand=True)
check("the server's node without the index: said in plain words",
      wait_until(lambda: "This server's Ferrite Core keeps no OP_RETURN "
                 "index: the global chat needs it" in texts(chat.body)))
press_back()

# =============================================================================
section("The rules' words and the errors, in the app's languages")
M.LANG.load("zh-CN")
check("the rules' words are the app's phrases, chosen by the rules' name: "
      "translated", chinese(M.chain_rule_words(M.CHAIN_RULE_ROWS["3.3"],
                                                True)) and
      chinese(M.chain_rule_words(M.CHAIN_RULE_ROWS["old"], False)) and
      M.chain_rule_words(M.CHAIN_RULE_ROWS["4.0"], True) == "")
check("...and every way a source fails is said in phrases of the app",
      all(chinese(M.chain_trouble(M.ChainError(kind), mine))
          for kind in ("unreachable", "auth", "refused", "no_node",
                       "old_relay", "no_index", "bad_answer")
          for mine in (True, False)))
M.LANG.load("en")
import ast                                                      # noqa: E402
tree = ast.parse(Path(CLIENT).read_text("utf-8"))
told = {call.args[1].value for cls in ast.walk(tree)
        if isinstance(cls, ast.ClassDef) and cls.name == "NodeChain"
        for call in ast.walk(cls) if isinstance(call, ast.Call) and
        getattr(call.func, "id", "") == "ChainError" and
        len(call.args) > 1 and isinstance(call.args[1], ast.Constant)}
check("every error NodeChain words is one of the app's phrases, so the "
      "Test's report is never left in English",
      len(told) >= 10 and told <= M.TEST_WORDS, str(told - M.TEST_WORDS))
M.LANG.load("zh-CN")
shown = M.test_row_words("Blocks", "103 of 103 headers")
check("...and its rows made with numbers are translated too",
      chinese(shown[0]) and chinese(shown[1]) and "103" in shown[1] and
      chinese(M.test_row_words("Version", "/Ferrite:3.3.0/ (version 3030000"
                               ", protocol 70017): rules 3.3: The global "
                               "chat needs")[1]))
M.LANG.load("en")

# =============================================================================
failed = [name for name, ok in RESULTS if not ok]
print(f"\n  {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
sys.stdout.flush()
try:
    node.stop()
except Exception:
    pass
os._exit(1 if failed else 0)
