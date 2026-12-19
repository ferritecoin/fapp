#!/usr/bin/env python3
"""Desktop launch smoke test with REAL Kivy (no stubs of Kivy).

Runs the shipped client through its actual startup path, as a fresh
install: what App.run() does before its loop (App._run_prepare: build(),
Kivy's own key handler on the window, on_start), then _post_build() and
the first-run dialog, on a real window. The loading screen is taken off by
hand and the relay is never asked. This is the desktop equivalent of "does
it survive initial launch".

22.1.1: then Back, as a started app hears it (Kivy's own handler first):
one page back each time, and out of the app only from the chat list.
23.0: on a phone, Back over the first-run dialog leaves for the home screen
too, the dialog kept; over a chat, Back over a sheet that must be answered
does nothing.
"""
import os, sys, tempfile, time, traceback

os.environ.setdefault("KIVY_WINDOW", "sdl2")
if sys.platform.startswith("linux"):     # xvfb-run's X display
    os.environ.setdefault("SDL_VIDEODRIVER", "x11")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("KIVY_AUDIO", "sdl2")
os.environ.setdefault("KIVY_NO_ARGS", "1")
os.environ["KIVY_NO_CONSOLELOG"] = "1"
HOME = tempfile.mkdtemp(prefix="fext-desktop-")
os.environ["HOME"] = HOME                         # a FRESH install
os.environ["USERPROFILE"] = HOME                 # Path.home() on Windows
os.environ["FEXT_LANG"] = "en"          # the English the checks read

CLIENT = sys.argv[1]
RESULTS = []
def check(n, c, d=""):
    RESULTS.append((n, bool(c), d))
    print(("  [PASS] " if c else "  [FAIL] ") + n + (f" — {d}" if d and not c else ""))

import importlib.util
spec = importlib.util.spec_from_file_location("fext_desktop", CLIENT)
mod = importlib.util.module_from_spec(spec)
sys.modules["fext_desktop"] = mod
try:
    spec.loader.exec_module(mod)
    check("client imports under real Kivy", True)
except Exception as e:
    check("client imports under real Kivy", False, f"{type(e).__name__}: {e}")
    traceback.print_exc(); sys.exit(1)

check("desktop platform detected (not mobile)", mod.IS_MOBILE is False,
      f"IS_MOBILE={mod.IS_MOBILE}")
check("data dir is the user's home, not a sandbox",
      str(mod.DATA_DIR) == os.path.join(HOME, ".fext"), str(mod.DATA_DIR))
check("desktop request timeout applied (12s, not the 20s mobile value)",
      mod.REQUEST_TIMEOUT == 12, str(mod.REQUEST_TIMEOUT))

# crypto works with the DESKTOP cryptography (the HKDF backend fix must be
# compatible in both directions, not just on the phone)
try:
    keys = mod.IdentityManager()
    priv, _p, _a, _n = mod.mine_identity()
    keys.add_identity(priv, "desktop")
    crypto = mod.CryptoEngine(keys)
    peer_priv, _q, _r, _s = mod.mine_identity()
    peer_pub = mod.pub_to_compressed(mod.priv_to_pub(peer_priv)).hex()
    env, _sent = crypto.build_envelope("desktop round trip", peer_pub)
    import cryptography
    check(f"seal works on desktop cryptography {cryptography.__version__} "
          f"(HKDF backend fix is version-agnostic)", True)
except Exception as e:
    check("seal works on desktop cryptography", False, f"{type(e).__name__}: {e}")
# ...and that identity removed again: the launch below is a fresh
# install's first start (with it left on disk, the app opened the sheet
# that asks an identity for its username, not the first-run dialog).
spare = mod.IdentityManager()
for ident in spare.identities:
    spare.remove_identity(ident["address"])

# --- the real launch ------------------------------------------------------
from kivy.clock import Clock
state = {"built": False, "error": None}
try:
    app = mod.FextApp()
    # Neither waits for the Clock here: the loading screen is taken off by
    # hand below (_splash_gone), and a test asks no relay.
    app._dismiss_splash = lambda *_a: None
    app._probe_transport = lambda: None
    # What App.run() does before its loop: build(), the root put on the
    # window, Kivy's own key handler bound to it (after the app's: so it
    # hears a key first), and on_start.
    app._run_prepare()
    root = app.root
    state["built"] = root is not None
    # Since v8.0.2 the root is a FloatLayout holding the ScreenManager and
    # the loading screen stacked over it; the app itself talks to .manager.
    check("App.run()'s start (build(), Kivy's key handler, on_start) "
          "constructs the UI (root + ScreenManager) and shows it",
          root is not None and hasattr(app.manager, "current") and
          root in mod.Window.children)
    check("both screens registered",
          {s.name for s in app.manager.screens} >= {"chats", "conversation"},
          str([s.name for s in app.manager.screens]))
    check("loading screen is stacked over the app",
          isinstance(app.splash, mod.SplashOverlay)
          and app.splash in root.children,
          f"splash={app.splash}")
    check("loading screen fades out in 100ms",
          abs(mod.SplashOverlay.FADE - 0.1) < 1e-9,
          str(mod.SplashOverlay.FADE))
    check("loading screen carries the wordmark",
          any("by koh-gt" in getattr(w, "text", "")
              for w in app.splash.walk()),
          "wordmark not found")
    mark = next(w for w in app.splash.walk()
                if "Messenger" in getattr(w, "text", ""))
    mark.width = mark.parent.width          # as the column lays it out
    mark.texture_update()
    drawn = [" ".join(word.text for word in line.words)
             for line in mark._label._cached_lines]
    check("...both of its lines: \"Messenger\" is drawn, not dropped for "
          "want of a pixel", drawn == ["Ferrite Text", "Messenger"],
          str(drawn))
    # The loading screen follows the theme: white with the plain mark on a
    # light phone, as the launcher icon; on a dark one the theme's ground
    # and the mark on its white plate, so a phone at night is not lit up.
    seen = {}
    for theme in ("light", "black", "dark"):
        mod.apply_theme(theme)
        shown = mod.SplashOverlay()
        seen[theme] = (shown.ground, shown.logo.source if shown.logo else "")
    mod.apply_theme(app._theme_name)
    check("the loading screen is white with the plain mark in the light "
          "theme, and the theme's own ground with the mark on its plate in "
          "the dark ones",
          seen["light"][0] == "#FFFFFF" and
          seen["light"][1].endswith("ferritext_logo.png") and
          seen["black"][0] == mod.THEMES["black"]["bg"] == "#000000" and
          seen["dark"][0] == mod.THEMES["dark"]["bg"] and
          all(seen[t][1].endswith("ferritext_logo_dark.png")
              for t in ("black", "dark")) and
          mod.LOGO_FILE_DARK.exists(), str(seen))
    # the loading screen hands over to the first-run dialog when it goes
    app._splash_gone()
    check("loading screen is removed once it has faded",
          app.splash is None and len(root.children) == 1,
          f"children={len(root.children)}")
    check("first-run path runs without error (welcome dialog opens)",
          [w.first_run for w in mod.Window.children
           if isinstance(w, mod.NewIdentityModal)] == [True],
          str(mod.Window.children))
    check("app is branded Ferritext", mod.APP_NAME == "Ferritext",
          mod.APP_NAME)
    check("identity payload still carries the original wire tag",
          mod.WIRE_APP_TAG == "FEXT", mod.WIRE_APP_TAG)
    check("the mark ships with the client", mod.LOGO_FILE.exists(),
          str(mod.LOGO_FILE))
except Exception as e:
    state["error"] = e
    check("the app starts as App.run() starts it", False,
          f"{type(e).__name__}: {e}")
    traceback.print_exc()

# --- 22.1.1: Back, as a started app hears it -----------------------------
# kivy.app.App, once started, hears the window's keys itself, and before
# the app's own handler does: F1 calls the app's open_settings(), Esc and
# Android's Back its close_settings(). Until 22.1.1 the app's Settings
# page had those two names, and every Back on a page left the app (the
# owner's phones). Keys are pressed here as Kivy's window loop delivers
# them, and leaving for the home screen is recorded.
print("\nBack, as a started app hears it (22.1.1)")
from kivy.app import App
from kivy.uix.settings import Settings as KivySettings
ours = [c for c in mod.FextApp.__mro__
        if c is not App and not issubclass(App, c)]   # FextApp and its mixins
taken = {n for c in ours for n in vars(c)
         if not n.startswith("__") and hasattr(App, n)}
# Kivy's App calls these itself: a name goes in here only knowingly.
meant = {"build", "on_start", "on_stop", "on_pause", "on_resume",
         "open_settings", "close_settings"}
check("the app's class takes no name of Kivy's App but the ones it "
      "means to (22.1.1: its Settings page had two of them, and Kivy "
      "called them on every Back)", taken == meant, str(sorted(taken ^ meant)))

left = []                       # each time the app left for the home screen
mod.android_move_to_back = lambda: left.append(1) or True


def tick(seconds=0.4):
    end = time.time() + seconds
    while time.time() < end:
        Clock.tick()
        time.sleep(0.01)


def press(key=27, scancode=41, phone=False):
    """A key as Kivy's window loop delivers it (window_sdl2.py): on_key_down
    first, and on_keyboard only when nothing took that. Back is Esc's 27.
    23.0, `phone`: heard with the module made a phone, as
    test_navigation.py makes one (Android 5.0), until the key is handled."""
    was = mod.IS_ANDROID, list(mod._SDK)
    if phone:
        mod.IS_ANDROID, mod._SDK[:] = True, [21]
    try:
        if not mod.Window.dispatch("on_key_down", key, scancode, None, []):
            mod.Window.dispatch("on_keyboard", key, scancode, None, [])
    finally:
        mod.IS_ANDROID, mod._SDK[:] = was
    tick(0.5)


def sheets():
    return [w for w in mod.Window.children if isinstance(w, mod.ModalView)]


def welcome_open():
    """The first start's dialog is open (it must be answered)."""
    return any(isinstance(w, mod.NewIdentityModal) and w.first_run
               for w in sheets())


def back_from(name, go, expect):
    """`go` opens a page; one Back must take the app to `expect`."""
    go()
    tick(0.5)
    before = app.manager.current
    left.clear()
    press()
    check(f"{name}: one Back, to {expect}, the app not left",
          before != expect and app.manager.current == expect and not left,
          f"{before} -> {app.manager.current}, left the app: {bool(left)}")


if state["error"] is None:
    try:
        tick(0.6)
        left.clear()
        press()
        check("a fresh install: Back leaves its first-run dialog open (it "
              "must be answered), the chat list beneath, the app not left",
              welcome_open() and app.manager.current == "chats" and not left,
              f"{sheets()}, {app.manager.current}, left the app: {bool(left)}")
        # 23.0 (WELCOMEBACK38): a phone's Back there leaves for the home
        # screen, as it does from the chat list with nothing over it; the
        # dialog is kept for the return. (A computer's Esc, above: nothing.)
        left.clear()
        press(phone=True)
        check("...on a phone, Back there leaves for the home screen, once, "
              "as from the chat list; the dialog stays open for the return, "
              "the chat list beneath (23.0)",
              left == [1] and welcome_open() and
              app.manager.current == "chats" and
              len(sheets()) == 1 and not mod.IS_ANDROID,
              f"left {len(left)} times, {sheets()}, {app.manager.current}")
        left.clear()                    # the next check counts from none
        # The emulators' own check of it, in their state: a fresh install,
        # and Settings as a phone shows it (a computer's asks for the
        # identity's address: its Remote access row).
        said = []
        os.environ["FEXT_SHOW_ANDROID_SETTINGS"] = "1"
        mod._selftest_back_page(lambda *words: said.append(words))
        del os.environ["FEXT_SHOW_ANDROID_SETTINGS"]
        tick(0.4)
        check("the emulators' back-page check closes the first-run dialog "
              "for itself and opens Settings (with no identity yet), and "
              "says nothing before Back",
              not sheets() and app.manager.current == "settings" and
              not said, f"{sheets()}, {app.manager.current}, {said}")
        press()                         # 0.5 s pass in it
        early = list(said)
        end = time.time() + 5           # a slow runner says it later
        while not said and time.time() < end:
            tick(0.1)
        check("...Back: one step, to the chat list, the app not left; a "
              "second later (not at once) it says PASS, and the first-run "
              "dialog is open again",
              not early and [w[:2] for w in said] == [("back-page", "PASS")]
              and app.manager.current == "chats" and not left and
              welcome_open(), f"{early}, {said}, {app.manager.current}, "
              f"left the app: {bool(left)}, {sheets()}")
        # An identity and someone to talk to, given as test_navigation's
        # make_party gives them; the first-run dialog put away.
        priv, _p, _a, _n = mod.mine_identity()
        address = app.keys.add_identity(priv, "smoke")
        app.keys.activate(address)
        app.keys.set_username("smoke")
        app.crypto = mod.CryptoEngine(app.keys)
        app.store = mod.LocalStore(app.keys.store_path())
        peer_priv, _q, _r, _s = mod.mine_identity()
        peer = mod.address_from_priv(peer_priv)
        app.store.upsert_contact(peer, "pat", mod.pub_to_compressed(
            mod.priv_to_pub(peer_priv)).hex())
        for sheet in sheets():
            sheet.dismiss(animation=False)
        tick(0.3)

        def profile():
            app.open_settings_page()
            tick(0.4)
            app.open_profile()

        def chat_info():
            app.open_conversation(peer)
            tick(0.4)
            app.open_chat_info()

        back_from("Settings, opened from the chat list",
                  app.open_settings_page, "chats")
        back_from("the profile, opened from Settings", profile, "settings")
        back_from("...then Settings", lambda: None, "chats")
        back_from("a chat", lambda: app.open_conversation(peer), "chats")
        back_from("a chat's info page", chat_info, "conversation")
        back_from("...then the chat", lambda: None, "chats")
        # 23.0: over any page but the outermost, a sheet that must be
        # answered keeps a phone's Back in the app, and the page beneath
        # as it is: the sheet that asks a name again (the relay has
        # forgotten it) over a chat.
        app.open_conversation(peer)
        tick(0.4)
        mod.RegisterModal(app).open()
        tick(0.4)
        left.clear()
        press(phone=True)
        check("a sheet that must be answered, over a chat: on a phone Back "
              "neither leaves the app nor takes the chat away beneath it; "
              "the sheet stays open (23.0)",
              not left and app.manager.current == "conversation" and
              [type(w) for w in sheets()] == [mod.RegisterModal],
              f"left {len(left)} times, {sheets()}, {app.manager.current}")
        for sheet in sheets():
            sheet.dismiss(animation=False)
        app.go_back_to_chats()
        tick(0.4)
        app.open_drawer()
        tick(0.6)
        opened = app.drawer is not None and app.drawer.is_open
        left.clear()
        press()
        tick(0.3)
        check("the menu open: one Back closes it, the page stays, the app "
              "not left", opened and not app.drawer.is_open and
              app.manager.current == "chats" and not left,
              f"opened {opened}, open {app.drawer.is_open}, "
              f"{app.manager.current}, left the app: {bool(left)}")
        left.clear()
        press()
        check("the chat list with nothing open: Back leaves for the home "
              "screen, once", left == [1] and app.manager.current == "chats",
              f"left {len(left)} times, {app.manager.current}")
        pages = []                      # each page shown from here on

        def shown(_manager, name):
            pages.append(name)

        app.manager.bind(current=shown)
        left.clear()
        press(282, 58)                  # F1
        check("F1, Kivy's own settings key, opens nothing and changes no "
              "page", not pages and not sheets() and not left and
              app.manager.current == "chats" and not any(
                  isinstance(w, KivySettings) for w in mod.Window.children),
              f"pages shown {pages}, {sheets()}")
        app.open_conversation(peer)
        tick(0.5)
        pages.clear()
        answers = (app.open_settings(), app.close_settings())
        tick(0.4)
        app.manager.unbind(current=shown)
        check("Kivy's own open_settings() and close_settings() answer "
              "False and change nothing while a chat is open",
              answers == (False, False) and not pages and not sheets() and
              app.manager.current == "conversation" and not any(
                  isinstance(w, KivySettings) for w in mod.Window.children),
              f"answers {answers}, pages shown {pages}")
    except Exception as e:
        check("Back, as a started app hears it, runs without error", False,
              f"{type(e).__name__}: {e}")
        traceback.print_exc()

ok = sum(1 for _n, c, _d in RESULTS if c)
print(f"\n  {ok}/{len(RESULTS)} passed")
sys.exit(0 if ok == len(RESULTS) else 1)
