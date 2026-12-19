#!/usr/bin/env python3
"""The owner's check of a real Ferrite Core (23.0; PLAN_V23 section 10).

    python desktop/node_check.py main.py --network regtest --folder DIR
    python desktop/node_check.py main.py --network regtest --url URL \
        --user NAME
    python desktop/node_check.py main.py --network main --folder DIR \
        [--pay-self SAT]

It proves, on a node no working session can run, that Ferrite Core takes
what the app's own chain core builds and signs. The node is reached as
the app reaches one (NodeChain): its folder's ferrite.conf and cookie, or
an address and a user whose password comes from the environment
(FEXT_NODE_PASSWORD) or a prompt, never from the command line.

On regtest: every call the app makes; blocks mined to a fresh key
(generatetoaddress, on regtest only); a payment and an 80-byte post built
and signed by the app's chain core, taken by testmempoolaccept, sent,
mined and read back (the coin set, and the post through the OP_RETURN
index when the node keeps it); a coin scan timed.

On mainnet: only calls that read. With --pay-self SAT, one payment of SAT
satoshi from the key's address to itself, sent only after "yes" is typed.
The key comes from the environment (FEXT_CHECK_KEY, hex or WIF): it is
never printed and never written.

Each answer's shape (and on regtest the answer itself) is saved to a JSON
file (--shapes) for the stand-in node's recorded answers. At the end, a
report: each step passed or failed, in plain words. --dry-run checks the
arguments and says what would be done, without reaching the node.
"""
import argparse
import getpass
import importlib.util
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path


def load_app(path):
    """main.py as a module, with no window (as the phone's service imports
    it): its chain core and NodeChain, nothing of the messenger started.
    What its import says goes to a file, shown only if the import fails,
    so the report stays readable."""
    os.environ.update({"KIVY_WINDOW": "none", "KIVY_DPI": "160",
                       "KIVY_METRICS_DENSITY": "1",
                       "KIVY_METRICS_FONTSCALE": "1", "KIVY_NO_ARGS": "1",
                       "KIVY_NO_CONSOLELOG": "1", "KIVY_NO_FILELOG": "1"})
    os.environ.setdefault("KIVY_HOME", tempfile.mkdtemp(prefix="nodecheck-"))
    spec = importlib.util.spec_from_file_location("fext_node_check", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["fext_node_check"] = module
    sys.stdout.flush()
    sys.stderr.flush()
    saved = os.dup(2), sys.stdout, sys.stderr
    with tempfile.TemporaryFile() as said:
        os.dup2(said.fileno(), 2)
        try:
            spec.loader.exec_module(module)
        except BaseException:
            os.dup2(saved[0], 2)
            said.seek(0)
            sys.__stderr__.write(said.read().decode("utf-8", "replace"))
            raise
        finally:
            os.dup2(saved[0], 2)
            os.close(saved[0])
            sys.stdout, sys.stderr = saved[1], saved[2]
    logging.getLogger().setLevel(logging.WARNING)   # the report, not logs
    logging.getLogger("kivy").setLevel(logging.CRITICAL + 1)
    return module


def arguments(argv):
    # Before argparse, which would repeat an argument it does not know.
    for given in argv:
        if given.split("=")[0] in ("--password", "--pass", "--key", "--wif"):
            raise SystemExit(f"{given.split('=')[0]} is never an argument: "
                             "use the environment (FEXT_NODE_PASSWORD, "
                             "FEXT_CHECK_KEY)")
    parser = argparse.ArgumentParser(
        prog="node_check.py",
        description="Check a real Ferrite Core with Ferritext's own chain "
                    "code. The password comes from FEXT_NODE_PASSWORD or a "
                    "prompt; on mainnet the key from FEXT_CHECK_KEY.")
    parser.add_argument("main", help="the app's main.py")
    parser.add_argument("--network", required=True,
                        choices=("regtest", "main"))
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--folder", help="the node's data folder (default: "
                       "Ferrite Core's own on this computer)")
    where.add_argument("--url", help="the node's address, "
                       "http://host:port/")
    parser.add_argument("--user", default="",
                        help="with --url: the RPC user (rpcauth)")
    parser.add_argument("--pay-self", type=int, metavar="SAT",
                        help="mainnet: pay SAT satoshi from the key's address "
                        "to itself, after a typed yes")
    parser.add_argument("--shapes", help="where to save the answers' shapes "
                        "(default: node_shapes_<network>.json here)")
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--dry-run", action="store_true",
                        help="check the arguments and say what would be "
                        "done, without reaching the node")
    args = parser.parse_args(argv)
    if args.user and not args.url:
        parser.error("--user goes with --url")
    if args.pay_self is not None:
        if args.network != "main":
            parser.error("--pay-self is for mainnet: regtest pays itself "
                         "anyway")
        if args.pay_self <= 0:
            parser.error("--pay-self takes a number of satoshi above 0")
    args.shapes = args.shapes or f"node_shapes_{args.network}.json"
    return args


class Report:
    """The steps, each passed or failed, in plain words."""

    def __init__(self):
        self.steps = []

    def add(self, what, ok, words=""):
        self.steps.append((what, bool(ok), words))
        print(("  [PASS] " if ok else "  [FAIL] ") + what +
              (f": {words}" if words else ""), flush=True)
        return ok

    def end(self):
        failed = [s for s in self.steps if not s[1]]
        print(f"\n{len(self.steps) - len(failed)} of {len(self.steps)} "
              "steps passed." + (" Failed: " + "; ".join(
                  s[0] for s in failed) if failed else ""))
        return not failed


def shape_of(value):
    """A value's shape: types by name, an object's keys, a list's first."""
    if isinstance(value, dict):
        return {k: shape_of(v) for k, v in value.items()}
    if isinstance(value, list):
        return [shape_of(value[0])] if value else []
    return type(value).__name__


def plain(value):
    """An answer as JSON can hold it: amounts as their exact text."""
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    if type(value).__name__ == "Decimal":
        return str(value)
    return value


def recording_node(M, samples):
    """NodeChain that keeps each call and its answer (no credentials)."""

    class Recording(M.NodeChain):
        answers = {}

        def _post(self, payload, timeout=None):
            found = super()._post(payload, timeout)
            calls = payload if isinstance(payload, list) else [payload]
            replies = found if isinstance(found, list) else [found]
            for call, reply in zip(calls, replies):
                if isinstance(reply, dict):
                    entry = {"params": call["params"],
                             "shape": shape_of(reply.get("result")),
                             "error": reply.get("error")}
                    if samples:
                        entry["answer"] = plain(reply.get("result"))
                    self.answers.setdefault(call["method"], []).append(entry)
            return found
    return Recording


def node_settings(M, args):
    if args.url:
        password = os.environ.get("FEXT_NODE_PASSWORD", "")
        return {"url": args.url, "user": args.user, "password": password,
                "cookie_path": "", "found": True}
    folder = args.folder or M.default_node_folder()
    return M.node_settings_from_folder(folder, args.network)


def the_key(M):
    """The key FEXT_CHECK_KEY holds (hex or WIF), or None; never shown."""
    text = os.environ.get("FEXT_CHECK_KEY", "")
    if not text:
        return None
    try:
        return M.parse_private_key(text)
    except ValueError:
        raise SystemExit("FEXT_CHECK_KEY holds no key (hex or WIF)") \
            from None


def regtest(M, chain, report, args):
    """Every call; coins mined to a fresh key; a payment and a post made by
    the chain core, taken, sent, mined and read back."""
    params = M.CHAIN_PARAMS["regtest"]
    status = chain.status()
    report.add("The node is on regtest", status["network"] == "regtest",
               status["network"])
    if status["network"] != "regtest":
        return
    for what, ok, words in chain.test():
        report.add(f"Test: {what}", ok, words)
    key = int.from_bytes(os.urandom(32), "big") % (M._N - 1) + 1
    pub = M.pub_to_compressed(M.priv_to_pub(key))
    mine = M.b58check_encode(params.p2pkh, M.hash160(pub))
    script = M.address_script(mine, params)
    other_key = int.from_bytes(os.urandom(32), "big") % (M._N - 1) + 1
    other_pub = M.pub_to_compressed(M.priv_to_pub(other_key))
    other = M.b58check_encode(params.p2pkh, M.hash160(other_pub))

    def sign(message):
        return M.ecdsa_sign(message, key)
    # 102 blocks: the first two coinbases have the 100 blocks the app
    # waits for (4.0's rule, kept on every network).
    mined = chain._rpc("generatetoaddress", [102, mine], timeout=300,
                       extra=True)
    report.add("Mined 102 blocks to a fresh key", isinstance(mined, list) and
               len(mined) == 102)
    status = chain.status()
    tip = status["height"]
    started = time.monotonic()
    coins = chain.coins(mine)
    report.add("Its coins read by scantxoutset, then gettxout",
               len(coins) >= 2 and all(c["coinbase"] for c in coins),
               "%d coins in %d ms" % (len(coins),
                                      (time.monotonic() - started) * 1000))
    rules = status["rules"]
    tx, fee = M.build_payment(coins, M.address_script(other, params),
                              100_000_000, status["fee_rate"], script, tip)
    raw = M.tx_bytes(M.tx_sign(tx, sign, pub))
    tried = chain._rpc("testmempoolaccept", [[raw.hex()]])
    report.add("A payment of 1 FEC, built and signed by the chain core, "
               "taken by testmempoolaccept", tried and tried[0].get(
                   "allowed") is True, str(tried and tried[0].get(
                       "reject-reason", "")) or "%d bytes, fee %d sat" % (
                   len(raw), fee))
    paid = chain.send(raw)
    report.add("...sent", paid == M.tx_id(raw), paid)
    spent = {(i.txid, i.vout) for i in tx.inputs}
    left = [c for c in coins if (c["txid"], c["vout"]) not in spent]
    text = ("Ferritext checks Ferrite Core: a post of 80 bytes, %d. " %
            int(time.time())).encode()
    data = (text + b"." * 80)[:rules.data_bytes]
    post_tx, post_fee = M.build_post(left, data, status["fee_rate"], script,
                                     tip, rules.data_bytes)
    post_raw = M.tx_bytes(M.tx_sign(post_tx, sign, pub))
    tried = chain._rpc("testmempoolaccept", [[post_raw.hex()]])
    report.add(f"A post of {len(data)} bytes, taken by testmempoolaccept",
               tried and tried[0].get("allowed") is True,
               str(tried and tried[0].get("reject-reason", "")) or
               "%d bytes, fee %d sat" % (len(post_raw), post_fee))
    posted = chain.send(post_raw)
    report.add("...sent", posted == M.tx_id(post_raw), posted)
    waiting = chain.tx(paid, tip)
    report.add("The payment waits", waiting["state"] == "waiting")
    chain._rpc("generatetoaddress", [1, mine], timeout=120, extra=True)
    state = chain.tx(paid, tip)
    report.add("...mined: in a block", state["state"] == "confirmed" and
               state["height"] == tip + 1, str(state))
    theirs = chain.coins(other)
    report.add("The coin set holds the payment",
               [(c["txid"], c["sat"]) for c in theirs] ==
               [(paid, 100_000_000)])
    ours = chain.coins(mine)
    report.add("...and its change, not the coins it spent",
               any(c["txid"] == paid for c in ours) and
               not any((c["txid"], c["vout"]) in spent for c in ours))
    if rules.can_read_posts:
        found = chain._rpc("gettxopreturns", [posted, 1])
        rows = found.get("rows") if isinstance(found, dict) else None
        report.add("The post read back by gettxopreturns",
                   bool(rows) and rows[0].get("data") == data.hex())
        for _wait in range(20):           # the index follows the tip closely
            page = chain.posts()
            if any(p["txid"] == posted for p in page["posts"]):
                break
            time.sleep(0.5)
        report.add("...and on the global chat's first page",
                   any(p["txid"] == posted for p in page["posts"]))
    else:
        report.add("The post read back (the OP_RETURN index is off: "
                   "opreturnindex=1)", False, rules.reason)


def mainnet(M, chain, report, args):
    """Only calls that read; with --pay-self, one payment to self."""
    status = chain.status()
    report.add("The node is on the main network", status["network"] == "main",
               status["network"])
    if status["network"] != "main":
        return
    rules = status["rules"]
    report.add("Version and rules", rules.can_send, "%s: rules %s%s" % (
        status["subversion"], rules.name,
        ": " + rules.reason if rules.reason else ""))
    report.add("Blocks", status["synced"], "%d of %d headers" % (
        status["height"], status["headers"]))
    for method, params in (
            ("getblockchaininfo", []), ("getnetworkinfo", []),
            ("getmempoolinfo", []), ("estimatesmartfee", [6]),
            ("getbestblockhash", []), ("getblockhash", [0]),
            ("gettxout", ["00" * 32, 0]), ("getrawtransaction", ["00" * 32]),
            ("getrawmempool", []), ("getopreturninfo", []),
            ("listopreturns", ["desc", "", 1]),
            ("getmempoolopreturns", [9007199254740991, 1, 0]),
            ("gettxopreturns", ["00" * 32])):
        allowed, words = chain._probe(method, params)
        report.add(f"Call {method}", allowed, words)
    key = the_key(M)
    params = M.CHAIN_PARAMS["main"]
    if key is None:
        started = time.monotonic()
        chain._scan_raw()
        report.add("A coin scan", True, "%d ms" % (
            (time.monotonic() - started) * 1000))
        return
    pub = M.pub_to_compressed(M.priv_to_pub(key))
    mine = M.address_from_pub_bytes(pub)
    script = M.address_script(mine, params)
    started = time.monotonic()
    coins = chain.coins(mine)
    report.add("A coin scan of the key's address", True, "%d coins, %s FEC, "
               "%d ms" % (len(coins), M.sat_to_fec(sum(c["sat"]
                                                      for c in coins)),
                          (time.monotonic() - started) * 1000))
    if not args.pay_self:
        return
    tx, fee = M.build_payment(coins, script, args.pay_self,
                              status["fee_rate"], script, status["height"])
    raw = M.tx_bytes(M.tx_sign(tx, lambda m: M.ecdsa_sign(m, key), pub))
    print(f"\nTo send: {M.sat_to_fec(args.pay_self)} FEC from {mine} to "
          f"itself; fee {M.sat_to_fec(fee)} FEC ({len(raw)} bytes); "
          f"{len(tx.inputs)} coin(s) spent.")
    if input('Type "yes" to send it: ').strip() != "yes":
        report.add("The payment to self", False, "not sent: no yes")
        return
    paid = chain.send(raw)
    report.add("The payment to self, taken and sent", paid == M.tx_id(raw),
               paid)
    report.add("...waiting for a block", chain.tx(paid, status["height"])[
        "state"] in ("waiting", "confirmed"), "look again later with the "
               "app, or getrawtransaction " + paid)


def main(argv):
    args = arguments(argv)
    M = load_app(Path(args.main).resolve())
    settings = node_settings(M, args)
    if args.url and args.user and not settings["password"] and \
            not args.dry_run:
        settings["password"] = getpass.getpass(f"Password of {args.user}: ")
    key_given = bool(os.environ.get("FEXT_CHECK_KEY"))
    if args.network == "main" and args.pay_self and not key_given:
        raise SystemExit("--pay-self needs the key in FEXT_CHECK_KEY")
    if args.dry_run:
        if key_given:
            the_key(M)                         # refused here if not a key
        print(f"Network: {args.network}")
        print(f"Node: {settings['url']} ("
              + ("user " + settings["user"] if settings["user"] else
                 "cookie " + settings["cookie_path"]) + ")" +
              ("" if settings["found"] else ": no such folder"))
        print("Would: " + (
            "run every call, mine 103 blocks to a fresh key, send a payment "
            "and an 80-byte post made by the chain core, read them back"
            if args.network == "regtest" else
            "run the calls that read" + (
                f", then pay {args.pay_self} sat to the key's own address "
                "after a typed yes" if args.pay_self else "")))
        print(f"Shapes to: {args.shapes}")
        return 0
    chain = recording_node(M, samples=args.network == "regtest")(
        settings["url"], settings["user"], settings["password"],
        settings["cookie_path"], args.network, args.timeout)
    report = Report()
    print(f"Checking {settings['url']} on {args.network}\n")
    try:
        (regtest if args.network == "regtest" else mainnet)(
            M, chain, report, args)
    except M.ChainError as exc:
        report.add("The node answered", False, f"{exc.kind}: {exc.message}")
    except ValueError as exc:
        report.add("The chain core", False, str(exc))
    Path(args.shapes).write_text(json.dumps(
        {"network": args.network, "answers": chain.answers}, indent=1,
        sort_keys=True))
    print(f"\nThe answers' shapes are in {args.shapes}.")
    return 0 if report.end() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
