#!/usr/bin/env python3
"""The two ways to the chain (23.0): NodeChain, RelayChain, schema 16, and
where a node is found.

    python3 desktop/test_chain_source.py main.py [old_main.py]

Runs without a display. NodeChain talks to a small JSON-RPC 1.0 server in
this file (RecordedNode) that answers in Ferrite Core 3.3.0's shapes, as
its source has them (each answer names the file it comes from), and in
the OP_RETURN index's, as doc/opreturn-index.md (branch fec-v4.0.0-fext at
78a34ad) records them from a regtest node. It is not a node: it checks
nothing it is sent; desktop/fake_node.py (package F) is the stand-in that
does. RelayChain talks to a stub of ApiClient that gives the relay's
routes' answers and errors. The optional second argument is a previous
release's main.py: it must open a database of schema 16.
"""
import base64
import contextlib
import copy
import decimal
import http.server
import importlib.util
import io
import json
import os
import re
import socket
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

os.environ.update({"KIVY_WINDOW": "none", "KIVY_DPI": "160",
                   "KIVY_METRICS_DENSITY": "1", "KIVY_METRICS_FONTSCALE": "1",
                   "KIVY_NO_ARGS": "1", "KIVY_NO_CONSOLELOG": "1",
                   "KIVY_NO_FILELOG": "1"})
HOME = tempfile.mkdtemp(prefix="fext-chainsrc-")
os.environ["HOME"] = HOME
os.environ["USERPROFILE"] = HOME
os.environ["FEXT_SERVER_HOST"] = "127.0.0.1:1"     # never a real relay
# A proxy in the environment must not carry the node's password away:
# NodeChain ignores it (this one would refuse every connection).
os.environ["HTTP_PROXY"] = os.environ["http_proxy"] = "http://127.0.0.1:9"
os.environ.pop("NO_PROXY", None)
os.environ.pop("no_proxy", None)

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("  [PASS] " if cond else "  [FAIL] ") + name
          + (f" — {detail}" if detail and not cond else ""))


def section(title):
    print(f"\n{title}")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


M = load(Path(sys.argv[1] if len(sys.argv) > 1 else "main.py").resolve(),
         "fext_chainsrc_main")
OLD = load(sys.argv[2], "fext_chainsrc_old") if len(sys.argv) > 2 else None
D = decimal.Decimal


def raises(fn, *args, **kw):
    """The ChainError's kind (or "ValueError") a call raises, else None."""
    try:
        fn(*args, **kw)
    except M.ChainError as exc:
        return exc.kind
    except ValueError:
        return "ValueError"
    return None


def error_of(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except M.ChainError as exc:
        return exc
    return None


# =============================================================================
#  Recorded answers
# =============================================================================
BEST = "24c05c38f04a83123f13f04d2d24525d459d7a807b48a8c57f1bb882c71fc5ea"
KEY = 0x5EED * 104729 + 77
PUB = M.pub_to_compressed(M.priv_to_pub(KEY))
ADDR = M.address_from_pub_bytes(PUB)               # main: F…
SCRIPT = M.address_script(ADDR, M.CHAIN_PARAMS["main"])
REG_ADDR = M.b58check_encode(111, M.hash160(PUB))  # the same key, regtest


def blockchaininfo(**more):
    """src/rpc/blockchain.cpp, getblockchaininfo (3.3.0)."""
    found = {
        "chain": "main", "blocks": 103, "headers": 103, "bestblockhash": BEST,
        "difficulty": D("4.656542373906925E-10"), "mediantime": 1797549880,
        "verificationprogress": 1, "initialblockdownload": False,
        "chainwork": "00" * 31 + "d0", "size_on_disk": 31441,
        "pruned": False,
        "softforks": {
            "bip34": {"type": "buried", "active": True, "height": 1},
            "bip66": {"type": "buried", "active": True, "height": 1},
            "bip65": {"type": "buried", "active": True, "height": 1},
            "csv": {"type": "buried", "active": True, "height": 1},
            "segwit": {"type": "buried", "active": True, "height": 1},
            "taproot": {"type": "bip8", "bip8": {
                "status": "active", "start_height": 0,
                "timeout_height": 99999999, "since": 0},
                "height": 0, "active": True},
            "mweb": {"type": "bip9", "bip9": {
                "status": "active", "start_time": 1601450001,
                "timeout": 9223372036854775807, "since": 432},
                "height": 432, "active": True},
            "mwebkernel": {"type": "bip9", "bip9": {
                "status": "active", "start_time": -1,
                "timeout": 9223372036854775807, "since": 0},
                "height": 0, "active": True}},
        "warnings": ""}
    found.update(more)
    return found


NETWORKINFO = {     # src/rpc/net.cpp, getnetworkinfo (3.3.0)
    "version": 3030000, "subversion": "/Ferrite:3.3.0/",
    "protocolversion": 70017, "localservices": "0000000000000409",
    "localservicesnames": ["NETWORK", "WITNESS", "NETWORK_LIMITED"],
    "localrelay": True, "timeoffset": 0, "networkactive": True,
    "connections": 8, "connections_in": 0, "connections_out": 8,
    "networks": [], "relayfee": D("0.00001000"),
    "incrementalfee": D("0.00001000"), "localaddresses": [], "warnings": ""}
MEMPOOLINFO = {     # src/rpc/blockchain.cpp, MempoolInfoToJSON
    "loaded": True, "size": 0, "bytes": 0, "usage": 64,
    "maxmempool": 300000000,
    "mempoolminfee": D("0.00001000"), "minrelaytxfee": D("0.00001000"),
    "unbroadcastcount": 0}
NO_ESTIMATE = {     # src/rpc/mining.cpp, estimatesmartfee on a quiet chain
    "errors": ["Insufficient data or no feerate found"], "blocks": 0}
OPRETURNINFO = {    # opreturn-index.md at 78a34ad, getopreturninfo
    "state": "running", "synced": True, "initialblockdownload": False,
    "pruned": False, "tip": {"height": 103, "hash": BEST},
    "node_tip": {"height": 103, "hash": BEST}, "lowest_height": 0,
    "gaps": [], "gaps_truncated": False, "rows": 3, "transactions": 3,
    "blocks": 2, "size_on_disk": 62343, "max_size": 0, "read_errors": 0,
    "sequence": 111, "mempool": {"enabled": True, "epoch": "22ea24c1fc6c6e61",
                                 "transactions": 0, "rows": 0, "dropped": 0,
                                 "sequence": 19}}
ROW_102 = {         # opreturn-index.md at 78a34ad, listopreturns asc "" 1
    "txid": "7c9e2865869a664b49323c65ec353a3db9173e5ba45c2120893df99dc7aa8467",
    "vout": 0, "height": 102,
    "blockhash": "9b4f44a337323f73bf2fceaf94b27233a81a5609fb4849821462dcfd2a"
                 "1230f3",
    "blocktime": 1797549880, "blockindex": 1, "value": D("0.00000000"),
    "script_size": 74, "data_size": 72, "flags": ["push_only", "utf8"],
    "inputs": 1, "outputs": 2, "opreturns": 1, "vsize": 193,
    "fee": D("0.00003860"),
    "paid_by": {"type": "script",
                "address": "rfec1q0thp2qufxm524eqgrnrf0dt03mv60vkdrs5aec",
                "script": "00147aee15038936e8aae4081cc697b56f8ed9a7b2cd"},
    "data": "7b2270223a226665632d3230222c226f70223a226465706c6f79222c22746963"
            "6b223a2246455854222c226d6178223a223630323231343030222c226c696d22"
            "3a2233343631227d"}
ROW_103 = dict(ROW_102, **{   # gettxopreturns 6412bd48…, as a row
    "txid": "6412bd4862ef313b9080b5564cf05e2a793250c8bf14b6b260588a4ad3946f23",
    "height": 103, "blockhash": BEST, "blocktime": 1797550069,
    "script_size": 55, "data_size": 53, "vsize": 174, "fee": D("0.00003480"),
    "paid_by": {"type": "script",
                "address": "rfec1q4w42yhk6hyhhwcudhy43c5cg77hujf8kz8zauq",
                "script": "0014abaaa25edab92f77638db92b1c5308f7afc924f6"},
    "data": "7b2270223a226665632d3230222c226f70223a226d696e74222c227469636b22"
            "3a2246455854222c22616d74223a2233343631227d"})
MEMPOOL_ROWS = [    # opreturn-index.md at 78a34ad, getmempoolopreturns 0 100 1
    {"txid": "02647e7d46919a68a280e9563d2811c4e7bb7e6ee9d3d6e93c4e3eae2fad"
             "a3da",
     "vout": 1, "sequence": 2, "time": 1797550502, "state": "unconfirmed",
     "pegin": False, "truncated": False, "value": D("0.00000000"),
     "script_size": 14, "data_size": 12, "flags": ["push_only", "utf8"],
     "inputs": 1, "outputs": 2, "opreturns": 1, "vsize": 133,
     "fee": D("0.00002660"),
     "paid_by": {"type": "script",
                 "address": "rfec1qzft4hsx4c6ql8j9jhz93wvrle9weu4576n9lzw",
                 "script": "001412575bc0d5c681f3c8b2b88b17307fc95d9e569e"},
     "data": "6d65737361676520666f7572"},
    {"txid": "5a4581ee62c8300ab040237965ea47f31a440a28a42a3277589a7c1ee3a5"
             "c439",
     "vout": 0, "sequence": 3, "time": 1797550521, "state": "unconfirmed",
     "pegin": False, "truncated": False, "value": D("0.00000000"),
     "script_size": 13, "data_size": 11, "flags": ["push_only", "utf8"],
     "inputs": 1, "outputs": 2, "opreturns": 1, "vsize": 132,
     "paid_by": {"type": "pending"}, "data": "48656c6c6f20616761696e"}]
CURSOR = "010000000066000000009b4f44a337323f73bf2fceaf94b27233a81a5609fb484" \
         "9821462dcfd2a1230f3"


class RpcFault(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def method_not_found(_params):        # src/rpc/server.cpp
    raise RpcFault(-32601, "Method not found")


class RecordedNode:
    """JSON-RPC 1.0 over HTTP on 127.0.0.1, as Ferrite Core's httprpc.cpp
    answers it: basic auth (a user, or the cookie it writes), 401 with
    WWW-Authenticate, 403 for a method its whitelist leaves out (a batch
    refused whole), a singleton's error with HTTP 500 (404 for -32601),
    a batch with HTTP 200. `answers` maps a method to a function of its
    params; `raw` (status, bytes) answers the next request instead."""

    def __init__(self, user="fextrelay", password="pw", cookie_dir=None,
                 whitelist=None):
        self.user, self.password, self.cookie_dir = user, password, cookie_dir
        self.whitelist = whitelist
        self.requests, self.raw = [], None
        self.answers = {
            "getblockchaininfo": lambda p: blockchaininfo(),
            "getnetworkinfo": lambda p: NETWORKINFO,
            "getmempoolinfo": lambda p: MEMPOOLINFO,
            "estimatesmartfee": lambda p: NO_ESTIMATE,
            "getopreturninfo": lambda p: OPRETURNINFO,
            "getbestblockhash": lambda p: BEST}
        if cookie_dir:
            self.new_cookie()

    def new_cookie(self):
        """A new cookie, as the node writes one at every start."""
        self.cookie = "__cookie__:" + os.urandom(32).hex()
        Path(self.cookie_dir, ".cookie").write_text(self.cookie)

    def start(self):
        node = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body=b"", auth=False):
                self.send_response(status)
                if auth:
                    self.send_header("WWW-Authenticate",
                                     'Basic realm="jsonrpc"')
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                given = self.headers.get("Authorization", "")
                good = {"Basic " + base64.b64encode(
                    f"{node.user}:{node.password}".encode()).decode()}
                if node.cookie_dir:
                    good.add("Basic " + base64.b64encode(
                        node.cookie.encode()).decode())
                if given not in good:
                    return self.reply(401, auth=True)
                request = json.loads(body)
                node.requests.append(request)
                if node.raw is not None:
                    status, raw, node.raw = node.raw[0], node.raw[1], None
                    return self.reply(status, raw)
                calls = request if isinstance(request, list) else [request]
                if node.whitelist is not None and any(
                        c["method"] not in node.whitelist for c in calls):
                    return self.reply(403)
                replies = [node.run(c) for c in calls]
                if isinstance(request, list):
                    return self.reply(200, dumps(replies))
                status = 200 if replies[0]["error"] is None else (
                    404 if replies[0]["error"]["code"] == -32601 else 500)
                self.reply(status, dumps(replies[0]))

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                      Handler)
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}/"

    def run(self, call):
        answer = self.answers.get(call["method"], method_not_found)
        try:
            result = answer(call["params"])
        except RpcFault as fault:
            return {"result": None, "error": {"code": fault.code,
                                              "message": fault.message},
                    "id": call["id"]}
        return {"result": result, "error": None, "id": call["id"]}

    def methods(self):
        found = []
        for request in self.requests:
            for call in request if isinstance(request, list) else [request]:
                found.append(call["method"])
        return found

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def dumps(found):
    """JSON as the node writes it: amounts as numbers with 8 places."""
    text = json.dumps(found, default=lambda o: f"@@{o}@@")
    return re.sub(r'"@@(-?[0-9.E+-]+)@@"', r"\1", text).encode()


def closed_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# =============================================================================
section("NodeChain: signing in")
node = RecordedNode()
URL = node.start()
chain = M.NodeChain(URL, "fextrelay", "pw")
status = chain.status()
check("a user and password sign in, and status reads the node",
      status["network"] == "main" and status["height"] == 103 and
      status["version"] == 3030000 and status["subversion"] ==
      "/Ferrite:3.3.0/" and status["fee_rate"] == 1 and status["synced"])
check("...in one batch of the five calls, positional, with ids of its own",
      len(node.requests) == 1 and isinstance(node.requests[0], list) and
      [c["method"] for c in node.requests[0]] == [
          "getblockchaininfo", "getnetworkinfo", "getmempoolinfo",
          "estimatesmartfee", "getopreturninfo"] and
      all(isinstance(c["params"], list) and isinstance(c["id"], int)
          for c in node.requests[0]) and
      node.requests[0][3]["params"] == [6])
check("read with a proxy in the environment that refuses everything: "
      "NodeChain uses none (the password goes nowhere else)",
      status["height"] == 103 and
      os.environ.get("HTTP_PROXY") == "http://127.0.0.1:9")
check("with the index running, the rules are 4.0's",
      status["rules"].name == "4.0" and status["index"] == {
          "state": "running", "synced": True, "tip": 103} and
      status["softforks"] == sorted(blockchaininfo()["softforks"]))
check("a wrong password is auth",
      raises(M.NodeChain(URL, "fextrelay", "no").status) == "auth")
check("no sign-in at all is auth", raises(M.NodeChain(URL).status) == "auth")
check("repr shows no password", "pw" not in repr(chain))
node.stop()

folder = Path(tempfile.mkdtemp(prefix="node-"))
node = RecordedNode(user="", password="", cookie_dir=folder)
URL = node.start()
cookie_chain = M.NodeChain(URL, cookie_path=str(folder / ".cookie"))
check("the node's cookie signs in", cookie_chain.status()["height"] == 103)
node.new_cookie()
check("a new cookie (the node started again) is read at the next call",
      cookie_chain.status()["height"] == 103)
check("a cookie that is not there is auth, saying why",
      raises(M.NodeChain(URL, cookie_path=str(folder / "none")).status) ==
      "auth" and "server=1" in error_of(M.NodeChain(
          URL, cookie_path=str(folder / "none")).status).message)
node.stop()
check("a node that is not there is unreachable",
      raises(M.NodeChain(f"http://127.0.0.1:{closed_port()}/", "u",
                         "p").status) == "unreachable")
check("a node's address that is not one is refused before any call",
      raises(M.NodeChain, "ftp://x/") == "ValueError" and
      raises(M.NodeChain, "http://h:1/", network="signet") == "ValueError")


# =============================================================================
section("NodeChain: what a node can and cannot do")
node = RecordedNode()
URL = node.start()
chain = M.NodeChain(URL, "fextrelay", "pw")
node.answers["getopreturninfo"] = method_not_found
status = chain.status()
check("3.3.0 without the index: index null, rules 3.3",
      status["index"] is None and status["rules"].name == "3.3" and
      status["rules"].can_send and not status["rules"].can_read_posts)
check("posts from a node without the index: no_index",
      raises(chain.posts) == "no_index")
node.answers["getopreturninfo"] = lambda p: dict(OPRETURNINFO,
                                                 state="failed")
check("an index that has failed does not serve: rules 3.3",
      chain.status()["rules"].name == "3.3")
node.answers["getopreturninfo"] = lambda p: {"state": 7}
check("an index answer the app cannot read is read as none",
      chain.status()["index"] is None)
node.answers["getopreturninfo"] = lambda p: OPRETURNINFO
node.answers["getnetworkinfo"] = lambda p: dict(
    NETWORKINFO, version=4000000, protocolversion=70016,
    subversion="/Ferrite:4.0.0/")
node.answers["getblockchaininfo"] = lambda p: blockchaininfo(softforks={
    k: v for k, v in blockchaininfo()["softforks"].items()
    if k != "mwebkernel"})
check("the 2024 branch that says 4.0.0 without mwebkernel: old",
      chain.status()["rules"].name == "old")
node.answers["getnetworkinfo"] = lambda p: NETWORKINFO
node.answers["getblockchaininfo"] = lambda p: blockchaininfo(
    pruned=True, pruneheight=1234, automatic_pruning=True,
    prune_target_size=576716800, headers=110, initialblockdownload=False)
status = chain.status()
check("a pruned node, behind its headers",
      status["pruned"] and status["prune_height"] == 1234 and
      status["headers"] == 110 and not status["synced"])
node.answers["getblockchaininfo"] = lambda p: blockchaininfo()
node.answers["estimatesmartfee"] = lambda p: {"feerate": D("0.00012345"),
                                              "blocks": 6}
node.answers["getmempoolinfo"] = lambda p: dict(
    MEMPOOLINFO, mempoolminfee=D("0.00002000"))
check("the fee a byte: the estimate or the node's floor, whichever is "
      "higher, rounded up", chain.status()["fee_rate"] == 13)
node.answers["estimatesmartfee"] = lambda p: NO_ESTIMATE
check("no estimate on a quiet chain: the floor",
      chain.status()["fee_rate"] == 2)
node.answers["getmempoolinfo"] = lambda p: MEMPOOLINFO
node.whitelist = set(M.NODE_CALLS) - {"getopreturninfo"}
check("a whitelist without the index's call: the batch is asked again "
      "without it, and the index is none",
      chain.status()["index"] is None and
      [c["method"] for c in node.requests[-1]] == [
          "getblockchaininfo", "getnetworkinfo", "getmempoolinfo",
          "estimatesmartfee"])
node.whitelist = set(M.NODE_CALLS) - {"scantxoutset"}
check("a call the whitelist refuses is refused (HTTP 403)",
      raises(chain.coins, ADDR) == "refused")
node.whitelist = {"getnetworkinfo"}
check("a whitelist that refuses the status's calls: refused",
      raises(chain.status) == "refused")
node.whitelist = None
node.answers["getblockchaininfo"] = lambda p: (_ for _ in ()).throw(
    RpcFault(-28, "Loading block index..."))
check("a node still starting (-28) is unreachable for now",
      raises(chain.status) == "unreachable")
node.answers["getblockchaininfo"] = lambda p: blockchaininfo()


# =============================================================================
section("NodeChain: coins")
COIN_A = "a1" * 32
COIN_B = "b2" * 32
COIN_C = "c3" * 32


def scan(params):                     # src/rpc/blockchain.cpp, scantxoutset
    assert params[0] == "start" and params[1] == [f"addr({ADDR})"], params
    return {"success": True, "txouts": 9001, "height": 103,
            "bestblock": BEST, "unspents": [
                {"txid": COIN_B, "vout": 1, "scriptPubKey": SCRIPT.hex(),
                 "desc": f"addr({ADDR})#4wmn6vkp", "amount": D("12.5"),
                 "height": 7},
                {"txid": COIN_A, "vout": 0, "scriptPubKey": SCRIPT.hex(),
                 "desc": f"addr({ADDR})#4wmn6vkp",
                 "amount": D("0.00005460"), "height": 50},
                {"txid": COIN_C, "vout": 2, "scriptPubKey": SCRIPT.hex(),
                 "desc": f"addr({ADDR})#4wmn6vkp", "amount": D("1"),
                 "height": 60}],
            "total_amount": D("13.5000546")}


def txout(params):                    # src/rpc/blockchain.cpp, gettxout
    txid = params[0]
    if txid not in (COIN_A, COIN_B):
        return None          # COIN_C: spent by a waiting transaction
    value = {COIN_A: D("0.00005460"), COIN_B: D("12.50000000")}[txid]
    return {"bestblock": BEST, "confirmations": 97, "value": value,
            "scriptPubKey": {"asm": "OP_DUP OP_HASH160 … OP_CHECKSIG",
                             "hex": SCRIPT.hex(), "reqSigs": 1,
                             "type": "pubkeyhash", "addresses": [ADDR]},
            "coinbase": txid == COIN_B}


node.answers["scantxoutset"] = scan
node.answers["gettxout"] = txout
node.answers["getrawmempool"] = lambda p: []      # nothing waiting
coins = chain.coins(ADDR)
check("scantxoutset, the waiting ones' list, then gettxout for each in "
      "one batch", node.methods()[-5:] == [
          "scantxoutset", "getrawmempool", "gettxout", "gettxout",
          "gettxout"] and isinstance(node.requests[-1], list))
check("the coins, oldest first, in whole satoshi read exactly; a coinbase "
      "said; a coin a waiting payment spends left out",
      coins == [
          {"txid": COIN_B, "vout": 1, "sat": 1_250_000_000, "height": 7,
           "coinbase": True, "script": SCRIPT.hex(), "raw": ""},
          {"txid": COIN_A, "vout": 0, "sat": 5460, "height": 50,
           "coinbase": False, "script": SCRIPT.hex(), "raw": ""}])
check("an address that is not one is refused before the node is asked",
      raises(chain.coins, "F" + "1" * 30) == "ValueError" and
      raises(chain.coins, "addr(x)") == "ValueError")
busy = {"n": 0}


def busy_scan(params):
    busy["n"] += 1
    if busy["n"] < 3:
        raise RpcFault(-8, 'Scan already in progress, use action "abort" or '
                           '"status"')
    return scan(params)


node.answers["scantxoutset"] = busy_scan
check("a scan already running: asked again a moment later",
      len(chain.coins(ADDR)) == 2 and busy["n"] == 3)
node.answers["scantxoutset"] = scan

# 23.0 (package U): the waiting ones, from the node's own list of waiting
# transactions: getrawmempool, then getrawtransaction's verbose answer
# (src/rpc/rawtransaction.cpp, TxToUniv) for each one not read before.
WAIT_A, WAIT_B, WAIT_C, GONE = "d5" * 32, "e6" * 32, "f7" * 32, "a8" * 32
ELSEWHERE = M.address_script(M.b58check_encode(36, b"\x07" * 20),
                             M.CHAIN_PARAMS["main"])


def verbose_tx(txid, outputs):
    return {"txid": txid, "hash": txid, "version": 2, "size": 225,
            "vsize": 225, "weight": 900, "locktime": 0,
            "vin": [{"txid": "9f" * 32, "vout": 0,
                     "scriptSig": {"asm": "", "hex": ""},
                     "sequence": 4294967295}],
            "vout": [{"value": value, "n": n, "scriptPubKey": {
                "asm": "OP_DUP OP_HASH160 … OP_CHECKSIG", "hex": paid.hex(),
                "reqSigs": 1, "type": "pubkeyhash"}}
                for n, (value, paid) in enumerate(outputs)],
            "hex": "02000000"}


POOL = {WAIT_A: verbose_tx(WAIT_A, [(D("0.25"), ELSEWHERE),
                                    (D("0.50000000"), SCRIPT)]),
        WAIT_B: verbose_tx(WAIT_B, [(D("3"), ELSEWHERE)]),
        WAIT_C: verbose_tx(WAIT_C, [(D("0.1"), SCRIPT)])}
READ, SPENT = [], set()


def pooled(params):
    READ.append(params[0])
    if params[1] is not True or params[0] not in POOL:
        raise RpcFault(-5, "No such mempool transaction. Use -txindex or "
                           "provide a block hash to enable blockchain "
                           "transaction queries. Use gettransaction for "
                           "wallet transactions.")
    return POOL[params[0]]


def pool_txout(params):               # a waiting output: confirmations 0
    if params[0] not in POOL:
        return txout(params)
    if (params[0], params[1]) in SPENT:
        return None
    value = POOL[params[0]]["vout"][params[1]]["value"]
    return {"bestblock": BEST, "confirmations": 0, "value": value,
            "scriptPubKey": POOL[params[0]]["vout"][params[1]][
                "scriptPubKey"], "coinbase": False}


node.answers["getrawtransaction"] = pooled
node.answers["gettxout"] = pool_txout
node.answers["getrawmempool"] = lambda p: [WAIT_B, WAIT_A]
coins = chain.coins(ADDR)
waiting_a = {"txid": WAIT_A, "vout": 1, "sat": 50_000_000, "height": 0,
             "coinbase": False, "script": SCRIPT.hex(), "raw": ""}
check("a payment waiting for a block: its output to the address is a coin "
      "of height 0, after those in blocks; the rest of it, and another "
      "waiting payment to someone else, are not",
      [c["txid"] for c in coins] == [COIN_B, COIN_A, WAIT_A] and
      coins[-1] == waiting_a, str(coins))
check("...each waiting transaction read once, by getrawtransaction "
      "(verbose), in one batch", READ == [WAIT_B, WAIT_A] and any(
          isinstance(r, list) and [c["method"] for c in r] ==
          ["getrawtransaction"] * 2 and r[0]["params"] == [WAIT_B, True]
          for r in node.requests[-4:]))
READ.clear()
node.answers["getrawmempool"] = lambda p: [WAIT_B, WAIT_A, WAIT_C]
coins = chain.coins(ADDR)
check("asked again: only a new one is read; the others are known",
      READ == [WAIT_C] and [(c["txid"], c["height"]) for c in coins] == [
          (COIN_B, 7), (COIN_A, 50), (WAIT_A, 0), (WAIT_C, 0)])
SPENT.add((WAIT_C, 0))
check("a waiting coin that another waiting payment spends is left out",
      [c["txid"] for c in chain.coins(ADDR)] == [COIN_B, COIN_A, WAIT_A])
READ.clear()
node.answers["getrawmempool"] = lambda p: [WAIT_A, GONE]
check("one that leaves the list before it is read is passed over",
      [c["txid"] for c in chain.coins(ADDR)] == [COIN_B, COIN_A, WAIT_A]
      and READ == [GONE] and set(chain._pool) == {WAIT_A})
node.answers["getrawmempool"] = lambda p: []
check("one in a block, or gone, is forgotten: nothing waits",
      len(chain.coins(ADDR)) == 2 and chain._pool == {})
for label, bad in (
        ("a value as text", dict(POOL[WAIT_A], vout=[dict(
            POOL[WAIT_A]["vout"][1], value="0.5")])),
        ("another id", dict(POOL[WAIT_A], txid=WAIT_B)),
        ("outputs not a list", dict(POOL[WAIT_A], vout={})),
        ("a script not hex", dict(POOL[WAIT_A], vout=[dict(
            POOL[WAIT_A]["vout"][1], scriptPubKey={"hex": "xyz"})]))):
    node.answers["getrawmempool"] = lambda p: [WAIT_A]
    node.answers["getrawtransaction"] = lambda p, b=bad: b
    check(f"a waiting transaction with {label}: bad_answer",
          raises(chain.coins, ADDR) == "bad_answer")
    chain._pool.clear()
node.answers["getrawtransaction"] = pooled
node.answers["getrawmempool"] = lambda p: [WAIT_A]
node.answers["gettxout"] = lambda p: dict(pool_txout(p), coinbase=True) \
    if p[0] == WAIT_A else txout(p)
check("a waiting coin the node calls a coinbase: bad_answer",
      raises(chain.coins, ADDR) == "bad_answer")
node.answers["gettxout"] = txout
node.answers["getrawmempool"] = lambda p: []


# =============================================================================
section("NodeChain: sending")
TO = M.address_script(M.b58check_encode(36, bytes(20)), M.CHAIN_PARAMS["main"])
tx, _fee = M.build_payment([dict(c, raw="") for c in coins], TO, 100_000, 1,
                           SCRIPT, 500)
RAW = M.tx_bytes(M.tx_sign(tx, lambda m: M.ecdsa_sign(m, KEY), PUB))
TXID = M.tx_id(RAW)
verdict = {"txid": TXID, "allowed": True, "vsize": len(RAW),
           "fees": {"base": D("0.00000226")}}
node.answers["testmempoolaccept"] = lambda p: [verdict]   # rawtransaction.cpp
node.answers["sendrawtransaction"] = lambda p: TXID
check("testmempoolaccept, then sendrawtransaction: the id",
      chain.send(RAW) == TXID and node.methods()[-2:] == [
          "testmempoolaccept", "sendrawtransaction"] and
      node.requests[-2]["params"] == [[RAW.hex()]] and
      node.requests[-1]["params"] == [RAW.hex()])
for reason, words in (("min relay fee not met, 100 < 226",
                       "The fee is lower than the node takes"),
                      ("missing-inputs",
                       "A coin it spends is spent already, or not known yet"),
                      ("dust", "An amount is too small to be passed on"),
                      ("something-new", "The node refused it")):
    node.answers["testmempoolaccept"] = lambda p, r=reason: [
        {"txid": TXID, "allowed": False, "reject-reason": r}]
    found = error_of(chain.send, RAW)
    check(f"testmempoolaccept refuses ({reason.split(',')[0]}): rejected, in "
          "plain words, never the node's own", found and found.kind ==
          "rejected" and found.message == words and
          reason not in found.message)
node.answers["testmempoolaccept"] = lambda p: [
    {"txid": TXID, "allowed": False,
     "reject-reason": "txn-already-in-mempool"}]
check("a transaction the node holds already: its id comes back",
      chain.send(RAW) == TXID)
node.answers["testmempoolaccept"] = lambda p: [verdict]
for code, message, words in (
        (-26, "mandatory-script-verify-flag-failed (Signature must be zero "
              "for failed CHECK(MULTI)SIG operation)",
         "Its signatures are not valid"),
        (-25, "bad-txns-inputs-missingorspent",
         "A coin it spends is spent already, or not known yet"),
        (-27, "Transaction already in block chain",
         "It is in a block already")):
    node.answers["sendrawtransaction"] = lambda p, c=code, m=message: (
        _ for _ in ()).throw(RpcFault(c, m))
    found = error_of(chain.send, RAW)
    check(f"sendrawtransaction answers {code}: rejected, with the reason in "
          "plain words", found and found.kind == "rejected" and
          found.message == words and found.detail.get("code") == code)
node.answers["sendrawtransaction"] = lambda p: "00" * 32
check("an id that is not the transaction's: bad_answer",
      raises(chain.send, RAW) == "bad_answer")
node.answers["sendrawtransaction"] = lambda p: TXID


# =============================================================================
section("NodeChain: a transaction's state")


def rawtx(params):                    # rawtransaction.cpp, getrawtransaction
    txid = params[0]
    if txid == TXID:
        return {"txid": TXID, "hash": TXID, "version": 2, "size": len(RAW),
                "vsize": len(RAW), "weight": 4 * len(RAW), "locktime": 0,
                "vin": [], "vout": [], "hex": RAW.hex()}
    raise RpcFault(-5, "No such mempool transaction. Use -txindex or provide "
                       "a block hash to enable blockchain transaction "
                       "queries. Use gettransaction for wallet transactions.")


HASHES = {h: f"{h:064x}" for h in range(0, 104)}


def block(params):                    # blockchain.cpp, getblock verbosity 1
    hashed, verbosity = params
    height = int(hashed, 16)
    if height == 95:
        raise RpcFault(-1, "Block not available (pruned data)")
    return {"hash": hashed, "confirmations": 104 - height, "height": height,
            "version": 536870912, "merkleroot": "00" * 32,
            "tx": [f"{height:02x}" * 32] + ([MINED] if height == 101 else []),
            "time": 1797549880, "nTx": 1, "previousblockhash": "00" * 32}


MINED = "d4" * 32
node.answers["getrawtransaction"] = rawtx
node.answers["getblockhash"] = lambda p: HASHES[p[0]]
node.answers["getblock"] = block
check("waiting: the node has it among its waiting ones",
      chain.tx(TXID, 100) == {"state": "waiting", "height": 0,
                              "confirmations": 0})
check("in a block: found looking through the blocks since it was sent",
      chain.tx(MINED, 98) == {"state": "confirmed", "height": 101,
                              "confirmations": 3})
check("...in batches of the blocks' hashes, then of the blocks",
      node.methods()[-1] == "getblock" and isinstance(node.requests[-1],
                                                      list))
check("not known: neither waiting nor in a block looked through (a pruned "
      "block skipped)", chain.tx("e5" * 32, 90) == {
          "state": "unknown", "height": 0, "confirmations": 0})
check("an id or a height that is not one is refused before any call",
      raises(chain.tx, "xy", 1) == "ValueError" and
      raises(chain.tx, TXID, -1) == "ValueError")


# =============================================================================
section("NodeChain: the global chat from the node's index")


def listed(params):                   # opreturn-index.md, listopreturns
    order, cursor, count = params
    assert order == "desc", params
    if cursor == "dead":
        raise RpcFault(-5, "Cursor block is not in the active chain")
    if cursor == "":
        return {"tip": {"height": 103, "hash": BEST},
                "range": {"from": 102, "to": 103},
                "rows": [ROW_103, ROW_102][:count], "gaps": [], "more": True,
                "next": CURSOR}
    return {"tip": {"height": 103, "hash": BEST}, "rows": [], "gaps": [],
            "more": False}


node.answers["listopreturns"] = listed
node.answers["getmempoolopreturns"] = lambda p: {
    "epoch": "ca20f110b3f62cbf", "resync": False, "transactions": 2,
    "dropped": 0, "rows": MEMPOOL_ROWS, "removed": [], "more": False,
    "next": 3}
page = chain.posts()
check("the first page: rows of listopreturns \"desc\", newest first, as "
      "posts", [p["txid"] for p in page["posts"]] == [ROW_103["txid"],
                                                      ROW_102["txid"]] and
      page["posts"][1] == {
          "txid": ROW_102["txid"], "vout": 0, "height": 102,
          "blockhash": ROW_102["blockhash"], "time": 1797549880,
          "data": ROW_102["data"], "flags": ["push_only", "utf8"],
          "paid_by": "rfec1q0thp2qufxm524eqgrnrf0dt03mv60vkdrs5aec",
          "hidden": False} and page["next"] == CURSOR)
check("...and the waiting ones, newest first; a payer not looked up yet "
      "has no address", [p["txid"] for p in page["waiting"]] == [
          MEMPOOL_ROWS[1]["txid"], MEMPOOL_ROWS[0]["txid"]] and
      page["waiting"][0]["paid_by"] == "" and
      page["waiting"][0]["height"] == 0 and
      page["waiting"][0]["blockhash"] == "" and
      page["waiting"][1]["time"] == 1797550502)
check("its words: the post kinds the chain core reads",
      [M.post_kind(bytes.fromhex(p["data"])) for p in page["posts"]] ==
      ["token", "token"] and M.clean_post(bytes.fromhex(
          page["waiting"][0]["data"])) == "Hello again")
older = chain.posts(CURSOR, 10)
check("the page below: the cursor passed as it came, no waiting ones",
      node.requests[-1]["params"] == ["desc", CURSOR, 10] and
      older == {"posts": [], "next": None, "waiting": []})
check("a cursor whose block left the chain: the newest page again",
      chain.posts("dead")["posts"][0]["txid"] == ROW_103["txid"])
node.answers["getmempoolopreturns"] = lambda p: (_ for _ in ()).throw(
    RpcFault(-1, "The list of unconfirmed OP_RETURN outputs is off"))
check("the list of waiting ones switched off: none",
      chain.posts()["waiting"] == [])
long_row = dict(ROW_102, data="61" * 5000)
node.answers["listopreturns"] = lambda p: {"rows": [long_row], "more": False}
check("a post's data is kept to its first 2,000 bytes, as the relay keeps "
      "it", chain.posts()["posts"][0]["data"] == "61" * 2000)
node.answers["listopreturns"] = lambda p: {"rows": [dict(
    ROW_102, flags=["utf8", "a_later_flag", "Not A Flag!"])], "more": False}
check("a flag not known is kept as a word or dropped, never a failure (the "
      "index's rules for clients)",
      chain.posts()["posts"][0]["flags"] == ["utf8", "a_later_flag"])
check("a cursor or a limit that is not one is refused before any call",
      raises(chain.posts, "not a cursor!") == "ValueError" and
      raises(chain.posts, None, 0) == "ValueError" and
      raises(chain.posts, None, 1001) == "ValueError")
node.answers["listopreturns"] = listed


# =============================================================================
section("NodeChain: answers that are not well formed")
CASES = [   # (what is wrong, the call, its answer, the source's call)
    ("not an object", "getblockchaininfo", lambda p: [], "status"),
    ("blocks as text", "getblockchaininfo",
     lambda p: blockchaininfo(blocks="103"), "status"),
    ("another network (signet)", "getblockchaininfo",
     lambda p: blockchaininfo(chain="signet"), "status"),
    ("initialblockdownload as a number", "getblockchaininfo",
     lambda p: blockchaininfo(initialblockdownload=0), "status"),
    ("pruned without pruneheight", "getblockchaininfo",
     lambda p: blockchaininfo(pruned=True), "status"),
    ("version as true", "getnetworkinfo",
     lambda p: dict(NETWORKINFO, version=True), "status"),
    ("no subversion", "getnetworkinfo", lambda p: {
        k: v for k, v in NETWORKINFO.items() if k != "subversion"}, "status"),
    ("a fee as text", "getmempoolinfo",
     lambda p: dict(MEMPOOLINFO, mempoolminfee="1"), "status"),
    ("a negative fee", "estimatesmartfee",
     lambda p: {"feerate": D("-1")}, "status"),
    ("unspents not a list", "scantxoutset",
     lambda p: dict(scan(p), unspents={}), "coins"),
    ("a fraction of a satoshi", "scantxoutset", lambda p: dict(
        scan(p), unspents=[dict(scan(p)["unspents"][0],
                                amount=D("0.000000001"))]), "coins"),
    ("another script", "scantxoutset", lambda p: dict(
        scan(p), unspents=[dict(scan(p)["unspents"][0],
                                scriptPubKey="76a9")]), "coins"),
    ("an id not hex", "scantxoutset", lambda p: dict(
        scan(p), unspents=[dict(scan(p)["unspents"][0], txid="zz" * 32)]),
     "coins"),
    ("a value not the scan's", "gettxout",
     lambda p: dict(txout(p) or {}, value=D("99")), "coins"),
    ("not an object", "gettxout", lambda p: [], "coins"),
    ("another txid", "testmempoolaccept",
     lambda p: [dict(verdict, txid="00" * 32)], "send"),
    ("not a list", "testmempoolaccept", lambda p: {"allowed": True}, "send"),
    ("two answers", "testmempoolaccept", lambda p: [verdict, verdict],
     "send"),
    ("another txid", "getrawtransaction", lambda p: {"txid": "00" * 32},
     "tx"),
    ("rows not a list", "listopreturns", lambda p: {"rows": {}}, "posts"),
    ("data not hex", "listopreturns",
     lambda p: {"rows": [dict(ROW_102, data="xyz")]}, "posts"),
    ("no txid", "listopreturns",
     lambda p: {"rows": [dict(ROW_102, txid=None)]}, "posts"),
    ("flags not a list of words", "listopreturns",
     lambda p: {"rows": [dict(ROW_102, flags="utf8")]}, "posts"),
    ("an address with markup", "listopreturns", lambda p: {"rows": [dict(
        ROW_102, paid_by={"type": "script", "address": "<b>x</b>"})]},
     "posts"),
    ("next not text", "listopreturns",
     lambda p: {"rows": [], "more": True, "next": 5}, "posts"),
    ("a time as text", "getmempoolopreturns",
     lambda p: {"rows": [dict(MEMPOOL_ROWS[0], time="now")]}, "posts")]
CALLS = {"status": lambda: chain.status(), "coins": lambda: chain.coins(ADDR),
         "send": lambda: chain.send(RAW), "tx": lambda: chain.tx(TXID, 1),
         "posts": lambda: chain.posts()}
for label, method, answer, call in CASES:
    kept = node.answers[method]
    node.answers[method] = answer
    found = raises(CALLS[call])
    node.answers[method] = kept
    check(f"{method} answers {label}: {call}() says bad_answer",
          found == "bad_answer", str(found))
for status_code, body, kind in (
        (200, b"not json", "bad_answer"), (200, b'{"result": 1}',
                                           "bad_answer"),
        (200, b'{"result": 1, "error": null, "id": 999999}', "bad_answer"),
        (502, b"", "bad_answer"), (503, b"", "unreachable"),
        (200, b'{"result": NaN, "error": null, "id": 1}', "bad_answer")):
    node.raw = (status_code, body)
    check(f"an answer of HTTP {status_code} {body[:20]!r}: {kind}",
          raises(chain.status) == kind)
check("the node was never asked a call outside Appendix B's list",
      set(node.methods()) <= set(M.NODE_CALLS), str(sorted(set(
          node.methods()) - set(M.NODE_CALLS))))


# =============================================================================
section("NodeChain: the Test")
node.whitelist = set(M.NODE_CALLS) - {"sendrawtransaction", "getrawmempool"}
node.answers["getopreturninfo"] = lambda p: OPRETURNINFO
node.answers["scantxoutset"] = lambda p: {
    "success": True, "txouts": 9001, "height": 103, "bestblock": BEST,
    "unspents": [], "total_amount": D("0")} if p[0] == "start" else None
node.answers["getrawmempool"] = lambda p: []
for name in ("gettxopreturns",):
    node.answers[name] = lambda p: (_ for _ in ()).throw(RpcFault(
        -5, "No such transaction with OP_RETURN outputs in the OP_RETURN "
            "index or the mempool"))
asked = len(node.requests)
report = {what: (ok, words) for what, ok, words in chain.test()}
check("the report: reached, the version and its rules, the network, "
      "blocks, pruned or not, the index",
      report["Reached the node"][0] and report["Version"] == (
          True, "/Ferrite:3.3.0/ (version 3030000, protocol 70017): rules "
                "4.0") and report["Network"] == (True, "main") and
      report["Blocks"] == (True, "103 of 103 headers") and
      report["Pruned"] == (True, "not pruned") and
      report["OP_RETURN index"] == (True, "running, at block 103"))
check("each call: allowed, or refused by the whitelist",
      report["Call sendrawtransaction"] == (
          False, "refused by the node's whitelist") and
      report["Call getrawmempool"][0] is False and
      all(report[f"Call {m}"] == (True, "allowed") for m in M.NODE_CALLS
          if m not in ("sendrawtransaction", "getrawmempool")))
check("the probes are harmless: nothing is sent, no scan of anyone's coins",
      node.requests[-1]["method"] == "scantxoutset" and
      node.requests[-1]["params"] == ["start", ["raw(6a)"]] and
      all(r["params"] in (["00"], [["00"]]) for r in node.requests[asked:]
          if isinstance(r, dict) and r["method"] in (
              "sendrawtransaction", "testmempoolaccept")))
check("one coin scan, timed", report["Coin scan"][0] and
      report["Coin scan"][1].endswith(" ms"))
node.whitelist = None
node.answers["getopreturninfo"] = method_not_found
for name in ("listopreturns", "getmempoolopreturns", "gettxopreturns"):
    node.answers[name] = method_not_found
report = {what: (ok, words) for what, ok, words in chain.test()}
check("a node without the index: the report says what it needs",
      report["OP_RETURN index"] == (
          False, "not kept: opreturnindex=1 gives the global chat") and
      report["Call listopreturns"][0] is False and
      "without the OP_RETURN index" in report["Call listopreturns"][1])
node.stop()
report = M.NodeChain(f"http://127.0.0.1:{closed_port()}/", "u", "p").test()
check("a node that is not there: one line, unreachable",
      len(report) == 1 and report[0][0] == "Reached the node" and
      report[0][1] is False)


# =============================================================================
section("desktop/node_check.py: the owner's check, as far as it can go here")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import node_check as NC                                        # noqa: E402


def exits(argv):
    try:
        NC.arguments(argv)
    except SystemExit:
        return True
    return False


check("its arguments: a network named; --folder or --url, not both; "
      "--user with --url; --pay-self on mainnet and above 0; a password or "
      "a key never taken as an argument",
      exits(["main.py"]) and exits(["main.py", "--network", "testnet"]) and
      exits(["main.py", "--network", "main", "--folder", "a", "--url",
             "http://x:1/"]) and
      exits(["main.py", "--network", "main", "--user", "u"]) and
      exits(["main.py", "--network", "regtest", "--pay-self", "5"]) and
      exits(["main.py", "--network", "main", "--pay-self", "0"]) and
      exits(["main.py", "--network", "main", "--password=hunter2"]) and
      exits(["main.py", "--network", "main", "--key", "x"]) and
      not exits(["main.py", "--network", "main", "--url",
                 "http://127.0.0.1:9573/", "--user", "u", "--pay-self",
                 "1000"]) and
      NC.arguments(["m", "--network", "regtest"]).shapes ==
      "node_shapes_regtest.json")
node = RecordedNode()
URL = node.start()
node.answers.update({
    "getblockhash": lambda p: BEST, "gettxout": txout,
    "getrawtransaction": rawtx, "getrawmempool": lambda p: [],
    "listopreturns": listed, "getmempoolopreturns": lambda p: {
        "epoch": "ca20f110b3f62cbf", "resync": True, "transactions": 0,
        "dropped": 0, "rows": [], "removed": [], "more": False, "next": 0},
    "gettxopreturns": lambda p: (_ for _ in ()).throw(RpcFault(-5, "none")),
    "scantxoutset": scan})
checker = NC.recording_node(M, samples=False)(URL, "fextrelay", "pw", "",
                                               "main", 15)
os.environ["FEXT_CHECK_KEY"] = f"{KEY:064x}"
said = io.StringIO()
with contextlib.redirect_stdout(said):
    steps = NC.Report()
    NC.mainnet(M, checker, steps, NC.arguments(["m", "--network", "main"]))
os.environ.pop("FEXT_CHECK_KEY")
check("on mainnet it reads, every step passing against recorded answers, "
      "and asks nothing that sends or mines",
      steps.steps and all(ok for _w, ok, _d in steps.steps) and
      not set(node.methods()) & {"sendrawtransaction", "testmempoolaccept",
                                 "generatetoaddress"},
      str([s for s in steps.steps if not s[1]]))
check("...the key's address scanned; the key never shown",
      any(w == "A coin scan of the key's address" and "2 coins" in d
          for w, _ok, d in steps.steps) and f"{KEY:064x}" not in
      said.getvalue() and str(KEY) not in said.getvalue())
check("...each answer's shape kept for the stand-in, not the answer itself "
      "(mainnet)", checker.answers["getblockchaininfo"][0]["shape"][
          "blocks"] == "int" and "answer" not in
      checker.answers["getblockchaininfo"][0])
check("a shape names types only: NC.shape_of",
      NC.shape_of({"a": [{"b": D("1.5")}], "c": None}) ==
      {"a": [{"b": "Decimal"}], "c": "NoneType"} and
      NC.plain({"v": D("0.00001000")}) == {"v": "0.00001000"})
node.stop()


# =============================================================================
section("RelayChain: the relay's routes through a stub of ApiClient")
ApiError = M.ApiClient.ApiError


class StubApi:
    """ApiClient's three methods RelayChain uses, answering the routes."""

    def __init__(self):
        self.routes, self.calls = {}, []

    def _auth_headers(self, context):
        self.calls.append(("sign", context))
        return {"X-Auth-Context": context}

    def _get(self, path, params, headers=None):
        self.calls.append(("GET", path, dict(params), headers))
        return self.answer(path, params)

    def _post_signed(self, path, body, context_prefix):
        self.calls.append(("POST", path, body, context_prefix))
        return self.answer(path, body)

    def answer(self, path, args):
        found = self.routes[path]
        found = found(args) if callable(found) else found
        if isinstance(found, BaseException):
            raise found
        return copy.deepcopy(found)


api = StubApi()
relay = M.RelayChain(api)
STATUS = {"network": "main", "height": 103, "headers": 103, "synced": True,
          "pruned": False, "prune_height": 0, "fee_rate": 1,
          "version": 3030000, "subversion": "/Ferrite:3.3.0/",
          "protocolversion": 70017, "softforks": ["mweb", "mwebkernel"],
          "index": {"state": "running", "synced": True, "tip": 103}}
api.routes["/api/chain/status"] = STATUS
status = relay.status()
check("status: the route's answer, checked, with the rules added",
      {k: v for k, v in status.items() if k != "rules"} == STATUS and
      status["rules"].name == "4.0")
check("...a GET signed with the fixed context \"chain\"",
      api.calls[-2] == ("sign", "chain") and api.calls[-1][:2] == (
          "GET", "/api/chain/status") and api.calls[-1][3] == {
          "X-Auth-Context": "chain"})
for field, value in (("fee_rate", 0), ("height", -1), ("network", "x"),
                     ("softforks", "mwebkernel"), ("index", {"state": 1}),
                     ("synced", "yes"), ("version", 1.5)):
    api.routes["/api/chain/status"] = dict(STATUS, **{field: value})
    check(f"a status with a bad {field}: bad_answer",
          raises(relay.status) == "bad_answer")
api.routes["/api/chain/status"] = dict(STATUS, subversion="/x\x1b[31m/")
check("a status's words keep printable ASCII only",
      relay.status()["subversion"] == "/x?[31m/")

# Previous transactions that pay the identity: made with the chain core.
paying = M.Tx(inputs=[M.TxIn("9f" * 32, 3)], outputs=[
    M.TxOut(77_000, b"\x6a\x00"), M.TxOut(250_000, SCRIPT)])
PAY_RAW = M.tx_bytes(paying)
mined = M.Tx(inputs=[M.TxIn("00" * 32, 0xFFFFFFFF, b"\x01\x67")],
             outputs=[M.TxOut(5_000_000_000, SCRIPT)])
MINED_RAW = M.tx_bytes(mined)
other = M.Tx(inputs=[M.TxIn("8e" * 32, 0)], outputs=[M.TxOut(9, TO)])
COINS = {"coins": [
    {"txid": M.tx_id(PAY_RAW), "vout": 1, "sat": 999_999_999, "height": 80,
     "coinbase": True, "script": SCRIPT.hex(), "raw": PAY_RAW.hex()},
    {"txid": M.tx_id(MINED_RAW), "vout": 0, "sat": 5_000_000_000,
     "height": 3, "coinbase": False, "script": SCRIPT.hex(),
     "raw": MINED_RAW.hex()},
    {"txid": "77" * 32, "vout": 1, "sat": 250_000, "height": 81,
     "coinbase": False, "script": SCRIPT.hex(), "raw": PAY_RAW.hex()},
    {"txid": M.tx_id(M.tx_bytes(other)), "vout": 0, "sat": 9, "height": 82,
     "coinbase": False, "script": TO.hex(), "raw": M.tx_bytes(other).hex()},
    {"txid": M.tx_id(PAY_RAW), "vout": 0, "sat": 77_000, "height": 80,
     "coinbase": False, "script": SCRIPT.hex(), "raw": PAY_RAW.hex()},
    {"txid": M.tx_id(PAY_RAW), "vout": 1, "sat": 1, "height": 80,
     "coinbase": False, "script": SCRIPT.hex(), "raw": ""},
    {"txid": "nothex", "vout": 0}], "tip": 103}
api.routes["/api/chain/coins"] = COINS
coins = relay.coins(ADDR)
check("coins: each read from its own previous transaction; the relay's "
      "word on an amount and a coinbase is not taken",
      coins == [
          {"txid": M.tx_id(PAY_RAW), "vout": 1, "sat": 250_000, "height": 80,
           "coinbase": False, "script": SCRIPT.hex(), "raw": PAY_RAW.hex()},
          {"txid": M.tx_id(MINED_RAW), "vout": 0, "sat": 5_000_000_000,
           "height": 3, "coinbase": True, "script": SCRIPT.hex(),
           "raw": MINED_RAW.hex()}])
check("...a coin whose bytes are not its id's, one paying another address, "
      "one whose output is not the address's, one without its bytes and "
      "one not well formed are left out", len(coins) == 2)
check("...asked for the address, signed as every GET",
      api.calls[-1][:3] == ("GET", "/api/chain/coins", {"address": ADDR}))
check("the same key's regtest address pays the same script: its coins are "
      "read the same way", relay.coins(REG_ADDR) == coins and
      api.calls[-1][2] == {"address": REG_ADDR})
api.routes["/api/chain/coins"] = {"coins": {}, "tip": 103}
check("coins not in a list: bad_answer", raises(relay.coins, ADDR) ==
      "bad_answer")
api.routes["/api/chain/send"] = lambda body: {"txid": M.tx_id(
    bytes.fromhex(body["raw"]))}
check("send: the raw bytes posted, signed chain.send.<the body's hash>",
      relay.send(RAW) == TXID and api.calls[-1] == (
          "POST", "/api/chain/send", {"raw": RAW.hex()}, "chain.send"))
api.routes["/api/chain/send"] = {"txid": "00" * 32}
check("send answered with another id: bad_answer",
      raises(relay.send, RAW) == "bad_answer")
api.routes["/api/chain/tx"] = {"state": "confirmed", "height": 101,
                               "confirmations": 3}
check("tx: the route's state, checked",
      relay.tx(TXID, 99) == {"state": "confirmed", "height": 101,
                             "confirmations": 3} and
      api.calls[-1][2] == {"txid": TXID, "since": 99})
api.routes["/api/chain/tx"] = {"state": "lost", "height": 1,
                               "confirmations": 0}
check("a state not known: bad_answer", raises(relay.tx, TXID, 1) ==
      "bad_answer")
hidden = {"txid": "ab" * 32, "vout": 0, "height": 100, "blockhash": BEST,
          "time": 1797549880, "data": "68656c6c6f", "flags": ["utf8"],
          "paid_by": "Fq7…", "hidden": True}
api.routes["/api/chain/posts"] = {"posts": [dict(hidden, paid_by=""), {
    "txid": "cd" * 32, "vout": 1, "height": 99, "blockhash": BEST,
    "time": 1797549000, "data": "6869", "flags": ["push_only", "utf8"],
    "paid_by": ADDR, "hidden": False}], "next": "k:99:1", "waiting": []}
page = relay.posts(limit=20)
check("posts: the page, checked; a hidden post keeps no data",
      page["posts"][0]["hidden"] and page["posts"][0]["data"] == "" and
      page["posts"][1]["paid_by"] == ADDR and page["next"] == "k:99:1" and
      api.calls[-1][2] == {"limit": 20})
relay.posts("k:99:1", 5)
check("...the page below by its cursor",
      api.calls[-1][2] == {"limit": 5, "before": "k:99:1"})
api.routes["/api/chain/posts"] = {"posts": [hidden], "next": None,
                                  "waiting": []}
check("a post paid by something that is not an address: bad_answer",
      raises(relay.posts) == "bad_answer")


def fails_with(error):
    def answer(_args):
        return error
    return answer


for route, error, kind, words in (
        ("status", ApiError(404, "not_found", "no such route"), "old_relay",
         "older"),
        ("status", ApiError(503, "no_node", "no node"), "no_node",
         "Ferrite Core"),
        ("posts", ApiError(503, "no_index", "no index"), "no_index",
         "OP_RETURN index"),
        ("send", ApiError(422, "rejected", "min relay fee not met, 1 < 226"),
         "rejected", "The fee is lower than the node takes"),
        ("send", ApiError(403, "restricted", "payments stopped",
                          {"until": 1797559999}), "refused", "stopped"),
        ("send", ApiError(503, "paused", "paused"), "unreachable", "paused"),
        ("coins", ApiError(403, "not_yours", "not yours"), "refused",
         "own address"),
        ("status", ApiError(200, "bad_response", "not JSON"), "bad_answer",
         ""),
        ("status", ApiError(401, "bad_signature", "no"), "auth", ""),
        ("status", ApiError(500, "internal", "oops"), "unreachable", ""),
        ("status", M.requests.ConnectionError("down"), "unreachable", "")):
    api.routes[f"/api/chain/{route}"] = fails_with(error)
    call = {"status": lambda: relay.status(),
            "posts": lambda: relay.posts(),
            "send": lambda: relay.send(RAW),
            "coins": lambda: relay.coins(ADDR)}[route]
    found = error_of(call)
    check(f"{route} answered {getattr(error, 'status', 'no connection')} "
          f"{getattr(error, 'code', '')}: {kind}", found and found.kind == kind
          and words in found.message, found and found.message)
api.routes["/api/chain/send"] = fails_with(
    ApiError(403, "restricted", "stopped", {"until": 1797559999}))
check("...a restriction's end is kept in its detail",
      error_of(lambda: relay.send(RAW)).detail.get("until") == 1797559999)


# =============================================================================
section("Schema 16: the chain's tables")
DB = Path(tempfile.mkdtemp(prefix="fext-db16-"))


def user_version(path):
    con = sqlite3.connect(path)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def tables(path):
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        con.close()


path = DB / "fifteen.db"
store = M.LocalStore(path)
store.upsert_contact("Fec" + "P" * 31, "pal", "02" + "ab" * 32)
store.close()
con = sqlite3.connect(path)
for table in ("chain_tx", "chain_posts", "chain_state"):
    con.execute(f"DROP TABLE {table}")
con.execute("PRAGMA user_version = 15")
con.commit()
con.close()
check("a database of schema 15 (no chain tables)",
      user_version(path) == 15 and "chain_posts" not in tables(path))
store = M.LocalStore(path)
check("opened by 23.0: schema 16, the three tables added, nothing lost",
      M.LocalStore.SCHEMA_VERSION == 16 and user_version(path) == 16 and
      {"chain_tx", "chain_posts", "chain_state"} <= tables(path) and
      store.get_contact("Fec" + "P" * 31)["username"] == "pal")
check("a database never read has no page kept", store.chain_page("server")
      is None)
page = {"posts": [
    {"txid": "ab" * 32, "vout": 0, "height": 102, "blockhash": BEST,
     "time": 1797549880, "data": "6869", "flags": ["push_only", "utf8"],
     "paid_by": ADDR, "hidden": False},
    {"txid": "cd" * 32, "vout": 1, "height": 101, "blockhash": BEST,
     "time": 1797549000, "data": "", "flags": [], "paid_by": "",
     "hidden": True}],
    "next": CURSOR, "waiting": [
        {"txid": "ef" * 32, "vout": 0, "height": 0, "blockhash": "",
         "time": 1797550000, "data": "21", "flags": ["utf8"], "paid_by": "",
         "hidden": False}]}
store.keep_chain_page("node:http://127.0.0.1:19443/", page)
check("the page last read is kept and read back as it was given",
      store.chain_page("node:http://127.0.0.1:19443/") == page)
check("...for its source only", store.chain_page("server") is None)
store.keep_chain_page("server", dict(page, waiting=[dict(
    page["posts"][0], height=0, blockhash="")]))
check("a post both in a block and waiting is kept once, as in its block",
      store.chain_page("server")["waiting"] == [] and
      store.chain_page("server")["posts"] == page["posts"])
store.keep_chain_page("server", {"posts": page["posts"][:1], "next": None,
                                 "waiting": []})
check("another source's page empties the one before",
      store.chain_page("node:http://127.0.0.1:19443/") is None and
      store.chain_page("server") == {"posts": page["posts"][:1],
                                     "next": None, "waiting": []})
store.set_chain_mute("Fq" + "1" * 30, True)
store.set_chain_mute("rfec1qexample", True)
store.set_chain_mute("Fq" + "1" * 30, True)
check("the person's mutes: kept once each, sorted",
      store.chain_mutes() == ["Fq" + "1" * 30, "rfec1qexample"])
store.set_chain_mute("rfec1qexample", False)
check("...and taken back", store.chain_mutes() == ["Fq" + "1" * 30])
store._db.execute("INSERT INTO chain_tx (txid, kind, at) VALUES (?, ?, ?)",
                  (TXID, "pay", 1.0))
store._db.commit()
row = dict(store._db.execute("SELECT * FROM chain_tx").fetchone())
check("chain_tx's every other column has its default",
      row == {"txid": TXID, "kind": "pay", "sat": 0, "fee": 0, "other": "",
              "peer": "", "cid": "", "height": 0, "at": 1.0, "raw": ""})
store.close()
M.LocalStore(path).close()
check("opened again: still 16, the page and the mutes kept",
      user_version(path) == 16 and M.LocalStore(path).chain_mutes() ==
      ["Fq" + "1" * 30])
keys = M.IdentityManager()
priv, _pub, address, _n = M.mine_identity()
keys.add_identity(priv, "chain")
keys.activate(address)
held = M.LocalStore(keys.store_path())
held.set_chain_mute(ADDR, True)
held.close()
keys.remove_identity(address)
check("removed with the identity, as its other tables are",
      not M.IdentityManager.store_path_for(address).exists())
if OLD is not None:
    try:
        old = OLD.LocalStore(path)
        old.upsert_contact("Fec" + "Q" * 31, "later", "02" + "cd" * 32)
        old.close()
        check("the previous release opens a database of schema 16, and "
              "leaves it at 16", user_version(path) == 16)
        again = M.LocalStore(path)
        check("...and 23.0 reads it afterwards, the chain's rows kept",
              again.chain_mutes() == ["Fq" + "1" * 30] and
              again.get_contact("Fec" + "Q" * 31)["username"] == "later")
        again.close()
    except Exception as exc:                      # noqa: BLE001
        check("the previous release opens a database of schema 16", False,
              f"{type(exc).__name__}: {exc}")


# =============================================================================
section("Where a node is: its folder and ferrite.conf")


def folder_with(conf=None, cookie_for=None):
    where = Path(tempfile.mkdtemp(prefix="ferrite-"))
    if conf is not None:
        (where / "ferrite.conf").write_text(conf)
    return where


where = folder_with()
found = M.node_settings_from_folder(str(where), "main")
check("a folder without ferrite.conf: the default port and the cookie in "
      "the folder", found == {"url": "http://127.0.0.1:9573/", "user": "",
                              "password": "", "cookie_path": str(
                                  where / ".cookie"), "found": True})
found = M.node_settings_from_folder(str(where), "regtest")
check("on regtest: its port, and its cookie in the regtest folder",
      found["url"] == "http://127.0.0.1:19443/" and
      found["cookie_path"] == str(where / "regtest" / ".cookie"))
check("on testnet: testnet4's folder and port",
      M.node_settings_from_folder(str(where), "test")["cookie_path"] ==
      str(where / "testnet4" / ".cookie") and
      M.node_settings_from_folder(str(where), "test")["url"] ==
      "http://127.0.0.1:19573/")
where = folder_with("server=1\nrpcuser=ferriterpc\nrpcpassword=same on "
                    "every install\ndatacarriersize=10000\n")
found = M.node_settings_from_folder(str(where), "main")
check("rpcuser and rpcpassword (as 2.1.1 to 3.3.0 wrote them): those, and "
      "no cookie", found["user"] == "ferriterpc" and
      found["password"] == "same on every install" and
      found["cookie_path"] == "")
where = folder_with("""# a comment
rpcport=1111            # the top's: the main network's only
rpcuser=top
rpcpassword=toppass
[test]
rpcport=2222
[regtest]
rpcuser=reg
rpcpassword=regpass
rpcport=3333
rpcport=4444
""")
check("the sections: the top's port for main only; a section's for its "
      "network; the first of two wins",
      M.node_settings_from_folder(str(where), "main")["url"] ==
      "http://127.0.0.1:1111/" and
      M.node_settings_from_folder(str(where), "test")["url"] ==
      "http://127.0.0.1:2222/" and
      M.node_settings_from_folder(str(where), "regtest")["url"] ==
      "http://127.0.0.1:3333/")
check("a section's sign-in before the top's; the top's where it has none",
      (M.node_settings_from_folder(str(where), "regtest")["user"],
       M.node_settings_from_folder(str(where), "regtest")["password"]) ==
      ("reg", "regpass") and
      M.node_settings_from_folder(str(where), "test")["user"] == "top")
where = folder_with("regtest.rpcport=5555\nrpcpassword=abc#def\n"
                    "[main]\nrpcport=nonsense\ngarbage line\n")
found = M.node_settings_from_folder(str(where), "regtest")
check("section.name=value, and a '#' in a password ends it as the node's "
      "reader does", found["url"] == "http://127.0.0.1:5555/" and
      found["password"] == "abc" and found["user"] == "")
found = M.node_settings_from_folder(str(where), "main")
check("a port that is not a number: the default", found["url"] ==
      "http://127.0.0.1:9573/")
where = folder_with("rpccookiefile=mine\n[test]\nrpccookiefile=/abs/cookie\n")
check("a cookie file of its own: relative, in the network's folder; "
      "absolute, as it is",
      M.node_settings_from_folder(str(where), "regtest")["cookie_path"] ==
      str(where / "regtest" / "mine") and
      M.node_settings_from_folder(str(where), "test")["cookie_path"] ==
      str(Path("/abs/cookie")))
gone = M.node_settings_from_folder(str(where / "not here"), "main")
check("a folder that is not there: said, with the defaults",
      gone["found"] is False and gone["url"] == "http://127.0.0.1:9573/" and
      gone["cookie_path"].endswith(".cookie"))
check("a network that is not one is refused",
      raises(M.node_settings_from_folder, str(where), "signet") ==
      "ValueError")
check("the default folder on this computer",
      M.default_node_folder() == str(Path.home() / ".ferrite")
      if sys.platform.startswith("linux") else True)


# =============================================================================
section("The person's choice of source")


class App:
    api = None


app = App()
app.api = StubApi()
M.save_pref("chain", None)
check("nothing chosen: the server",
      isinstance(M.make_chain_source(app), M.RelayChain) and
      M.chain_settings() == {"source": "server", "node": {
          "url": "", "user": "", "folder": "", "network": "main"},
          "global_chat": False})
check("the server with no relay client yet: none",
      M.make_chain_source(App()) is None)
where = folder_with("[regtest]\nrpcport=19555\n")
M.save_pref("chain", {"source": "node", "node": {
    "folder": str(where), "network": "regtest"}, "global_chat": True})
made = M.make_chain_source(app)
check("one's own node by its folder: NodeChain with its port and cookie",
      isinstance(made, M.NodeChain) and made.url ==
      "http://127.0.0.1:19555/" and made.cookie_path == str(
          where / "regtest" / ".cookie") and made.network == "regtest" and
      M.chain_settings()["global_chat"] is True)
SEALED = {}


class Keystore:
    """This test's stand-in for the device's keystore."""

    @staticmethod
    def seal(secret):
        SEALED["ref"] = secret
        return "ref:test"

    @staticmethod
    def open(sealed):
        return SEALED["ref"]


M.DeviceKeystore = Keystore
M.save_node_password("s3cret")
check("a node's password is kept by the keystore, never in prefs.json",
      "s3cret" not in Path(HOME, ".fext", "prefs.json").read_text() and
      M.node_password() == "s3cret")
M.save_pref("chain", {"source": "node", "node": {
    "url": "http://192.168.1.20:9573/", "user": "fext", "network": "main"}})
made = M.make_chain_source(app)
check("a node on another computer: its address, its user, the kept "
      "password", isinstance(made, M.NodeChain) and made.url ==
      "http://192.168.1.20:9573/" and made.user == "fext" and
      made._password == "s3cret" and made.cookie_path == "")
M.save_pref("chain", {"source": "node", "node": {"url": "javascript:x"}})
check("a node's address that is not one: none, never the server instead",
      M.make_chain_source(app) is None)
M.IS_ANDROID = True
M.save_pref("chain", {"source": "node", "node": {"folder": str(where)}})
check("on a phone: the server (23.0 offers it only)",
      isinstance(M.make_chain_source(app), M.RelayChain))
M.IS_ANDROID = False
M.save_pref("chain", {"source": "node", "node": "x", "global_chat": "yes"})
check("settings not well formed are read as the defaults",
      M.chain_settings()["node"]["network"] == "main" and
      M.chain_settings()["global_chat"] is False)
M.save_node_password("")
check("a password forgotten", M.node_password() == "")


# =============================================================================
failed = [name for name, ok in RESULTS if not ok]
print(f"\n  {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
sys.stdout.flush()
os._exit(1 if failed else 0)
