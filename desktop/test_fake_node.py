#!/usr/bin/env python3
"""The stand-in node's own suite (23.0): desktop/fake_node.py.

    python3 desktop/test_fake_node.py main.py

main.py's path is taken as the other suites take it, and not used: the
stand-in is the second implementation the app's transactions are checked
against, so this suite builds and signs its transactions with code of its
own (`cryptography` for the keys), and reads the chain over RPC as a
client does:

  * the stand-in's pieces against Ferrite Core's own data: its signature
    hash against sighash.json, its P2PKH verifier against tx_valid.json,
    addresses of a regtest node, descriptor checksums, OP_RETURN facts;
  * the RPC server: a password, a cookie, 401, 403, 405, -32601, batches,
    named arguments, a slow call;
  * a payment that passes, and a transaction for each refusal, each with
    Ferrite Core's code and text;
  * the OP_RETURN index followed as its document's "Following the chain"
    says, through new blocks and reorganisations; pages newest first; the
    `waiting` answers; searches; a block's proof;
  * the list of unconfirmed outputs through a confirmation and a replaced
    block, a restart, "confirming" and "reorg";
  * the chain's calls; `behind`; a pruned node; an older node; mainnet.

The vectors are Ferrite Core's own (src/test/data, MIT licence), read
from desktop/vectors/: all 500 cases of sighash.json, and the cases of
tx_valid.json that spend P2PKH outputs only.
"""
import hashlib
import json
import re
import sys
import tempfile
import time
from pathlib import Path

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fake_node as F  # noqa: E402  (the module under test)

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("  [PASS] " if cond else "  [FAIL] ") + name
          + (f" — {detail}" if detail and not cond else ""), flush=True)


# ---- the suite's own transactions (nothing from the stand-in or the app) ----

N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


def sha(b):
    return hashlib.sha256(b).digest()


def dsha(b):
    return sha(sha(b))


def h160(b):
    try:
        return hashlib.new("ripemd160", sha(b)).digest()
    except ValueError:                       # no RIPEMD-160 in this OpenSSL
        return F.ripemd160(sha(b))


def varint(n):
    if n < 0xFD:
        return bytes([n])
    if n <= 0xFFFF:
        return b"\xfd" + n.to_bytes(2, "little")
    return b"\xfe" + n.to_bytes(4, "little")


def push(b):
    if len(b) < 0x4C:
        return bytes([len(b)]) + b
    if len(b) <= 0xFF:
        return b"\x4c" + bytes([len(b)]) + b
    return b"\x4d" + len(b).to_bytes(2, "little") + b


def op_return(data):
    return b"\x6a" + push(data)


class Key:
    def __init__(self, secret, compressed=True):
        self.priv = ec.derive_private_key(secret, ec.SECP256K1())
        fmt = (serialization.PublicFormat.CompressedPoint if compressed
               else serialization.PublicFormat.UncompressedPoint)
        self.pub = self.priv.public_key().public_bytes(serialization.Encoding.X962, fmt)
        self.script = b"\x76\xa9\x14" + h160(self.pub) + b"\x88\xac"

    def rs(self, digest):
        try:                                 # RFC 6979 where cryptography has it: runs repeat
            algorithm = ec.ECDSA(utils.Prehashed(hashes.SHA256()), deterministic_signing=True)
        except TypeError:
            algorithm = ec.ECDSA(utils.Prehashed(hashes.SHA256()))
        r, s = utils.decode_dss_signature(self.priv.sign(digest, algorithm))
        return r, (N - s if s > N // 2 else s)


def der(r, s, pad_r=False):
    def integer(x, pad):
        b = x.to_bytes((x.bit_length() + 7) // 8, "big") or b"\x00"
        if b[0] & 0x80:
            b = b"\x00" + b
        if pad:
            b = b"\x00" + b
        return b"\x02" + bytes([len(b)]) + b
    body = integer(r, pad_r) + integer(s, False)
    return b"\x30" + bytes([len(body)]) + body


def tx_bytes(version, ins, outs, locktime):
    out = version.to_bytes(4, "little", signed=True) + varint(len(ins))
    for i in ins:
        out += bytes.fromhex(i["txid"])[::-1] + i["vout"].to_bytes(4, "little")
        out += varint(len(i["script"])) + i["script"] + i["seq"].to_bytes(4, "little")
    out += varint(len(outs))
    for value, script in outs:
        out += value.to_bytes(8, "little", signed=True) + varint(len(script)) + script
    return out + locktime.to_bytes(4, "little")


def sighash(version, ins, outs, locktime, index, code, hashtype):
    """The legacy signature hash, written here from its definition."""
    base, anyone = hashtype & 0x1F, hashtype & 0x80
    if base == 3 and index >= len(outs):
        return b"\x01" + b"\x00" * 31
    picked = [index] if anyone else list(range(len(ins)))
    blanked = []
    for k in picked:
        seq = ins[k]["seq"] if k == index or base not in (2, 3) else 0
        blanked.append({"txid": ins[k]["txid"], "vout": ins[k]["vout"],
                        "script": code if k == index else b"", "seq": seq})
    if base == 2:
        kept = []
    elif base == 3:
        kept = [(-1, b"")] * index + [outs[index]]
    else:
        kept = list(outs)
    return dsha(tx_bytes(version, blanked, kept, locktime) + hashtype.to_bytes(4, "little", signed=True))


def build(inputs, outputs, version=2, locktime=0, hashtypes=None, seq=0xFFFFFFFF, script_sig=None,
          bad_digest=False, high_s=False, pad_r=False, sign_type=None):
    """inputs: [(txid, vout, key)], outputs: [(sat, script)] -> (raw hex, txid).
    Each input is signed as P2PKH of its key; script_sig(i, sig, key) may
    write the scriptSig otherwise."""
    ins = [{"txid": t, "vout": v, "script": b"", "seq": seq} for t, v, _k in inputs]
    for i, (_t, _v, key) in enumerate(inputs):
        ht = hashtypes[i] if hashtypes else 1
        digest = sighash(version, ins, outputs, locktime, i, key.script,
                         ht if sign_type is None else sign_type)
        if bad_digest:
            digest = sha(digest)
        r, s = key.rs(digest)
        if high_s:
            s = N - s
        sig = der(r, s, pad_r) + bytes([ht & 0xFF])
        ins[i]["script"] = script_sig(i, sig, key) if script_sig else push(sig) + push(key.pub)
    raw = tx_bytes(version, ins, outputs, locktime)
    return raw.hex(), dsha(raw)[::-1].hex()


def settle(make, fee_of_size):
    """make(fee, nudge) -> raw hex, for a fee that must be fee_of_size(its own
    size). A signature's length follows what it signs, so the loop can cycle
    between two sizes: a nudge (the lock time; every sequence is final)
    breaks the cycle. -> (raw hex, fee)."""
    for nudge in range(50):
        fee, seen = fee_of_size(200), set()
        while fee not in seen:
            seen.add(fee)
            raw = make(fee, nudge)
            if fee_of_size(len(raw) // 2) == fee:
                return raw, fee
            fee = fee_of_size(len(raw) // 2)
    raise RuntimeError("the size did not settle")


def pay(coin, key, outputs, change_key=None, rate=1, **kw):
    """Spends one coin (txid, vout, sat) of `key`: `outputs`, then the change
    at exactly `rate` sat a byte. -> (raw hex, txid, fee)."""
    txid, vout, value = coin
    change_script = (change_key or key).script

    def make(fee, nudge):
        change = value - sum(v for v, _s in outputs) - fee
        return build([(txid, vout, key)], list(outputs) + [(change, change_script)],
                     locktime=nudge, **kw)[0]
    raw, fee = settle(make, lambda size: size * rate)
    return raw, dsha(bytes.fromhex(raw))[::-1].hex(), fee


class RpcFail(Exception):
    def __init__(self, code, message, status):
        super().__init__("%s %s" % (code, message))
        self.code, self.message, self.status = code, message, status


class Rpc:
    def __init__(self, url, auth=("user", "pass")):
        self.url, self.auth = url, auth

    def post(self, payload, auth="default", timeout=10, raw=None):
        auth = self.auth if auth == "default" else auth
        data = raw if raw is not None else json.dumps(payload)
        return requests.post(self.url, data=data, auth=auth, timeout=timeout,
                             headers={"Content-Type": "application/json"})

    def call(self, method, *params, timeout=10):
        r = self.post({"id": "t", "method": method, "params": list(params)}, timeout=timeout)
        body = r.json()
        if body["error"] is not None:
            raise RpcFail(body["error"]["code"], body["error"]["message"], r.status_code)
        return body["result"]

    def fails(self, method, *params):
        try:
            self.call(method, *params)
        except RpcFail as e:
            return e
        return None


def refusal(rpc, raw, *extra):
    """sendrawtransaction's error as (code, message), or ("sent", txid)."""
    try:
        return "sent", rpc.call("sendrawtransaction", raw, *extra)
    except RpcFail as e:
        return e.code, e.message


def tma(rpc, raw, *extra):
    return rpc.call("testmempoolaccept", [raw], *extra)[0]


KEY_A = Key(0xA11CE)
KEY_B = Key(0xB0B, compressed=False)
KEY_C = Key(0xC0FFEE)


# ---- the vectors (Ferrite Core's src/test/data, MIT; desktop/vectors/) ----

VECTORS = HERE / "vectors"
SIGHASH_CASES = json.loads((VECTORS / "sighash.json").read_text("utf-8"))[1:]  # tx, script, input, type, answer
P2PKH_ASM = re.compile(r"^DUP HASH160 0x14 0x([0-9a-f]{40}) EQUALVERIFY CHECKSIG$")
TX_VALID_P2PKH = [  # tx_valid.json's cases that spend P2PKH outputs only: [[txid, vout, hash160]], tx
    [[[p[0], p[1], P2PKH_ASM.match(p[2]).group(1)] for p in case[0]], case[1]]
    for case in json.loads((VECTORS / "tx_valid.json").read_text("utf-8"))
    if isinstance(case[0], list) and all(P2PKH_ASM.match(p[2]) for p in case[0])]


def section(title):
    print("\n" + title, flush=True)


# ============================================================ the pieces

section("The stand-in's pieces against Ferrite Core's own data")

bad = []
for raw, script, idx, ht, want in SIGHASH_CASES:
    tx = F.parse_tx(bytes.fromhex(raw))
    got = F.legacy_sighash(bytes.fromhex(script), tx, idx, ht)[::-1].hex() if tx else None
    if got != want:
        bad.append(want[:12])
check("its legacy signature hash gives Ferrite Core's answer to all %d cases of sighash.json "
      "(every hash type, negative ones, OP_CODESEPARATOR, malformed scripts)" % len(SIGHASH_CASES),
      len(SIGHASH_CASES) == 500 and not bad, bad[:5])

ran, mandatory_ok, standard_errors = 0, True, set()
for prevs, raw in TX_VALID_P2PKH:
    tx = F.parse_tx(bytes.fromhex(raw))
    for i, inp in enumerate(tx.inputs):
        if not F.is_push_only(inp.script):
            continue                         # a scriptSig with other opcodes: not P2PKH's form
        h = [p[2] for p in prevs if p[0] == inp.txid and p[1] == inp.vout][0]
        spk = bytes.fromhex("76a914" + h + "88ac")
        ran += 1
        mandatory_ok &= F.run_p2pkh(tx, i, spk, standard=False) is None
        standard_errors.add(F.run_p2pkh(tx, i, spk, standard=True))
check("its P2PKH verifier takes the %d push-only P2PKH spends of tx_valid.json under the "
      "mandatory flags (lax DER, a high S normalised)" % ran, ran >= 8 and mandatory_ok)
check("... and under the standard flags refuses their old encodings, as Ferrite Core's "
      "policy does (Non-canonical DER, high S)", {"SIG_DER", "SIG_HIGH_S"} <= standard_errors,
      standard_errors)

REGTEST_ADDRESSES = [  # from a regtest node: doc/opreturn-index.md at 78a34ad, key_io_valid.json
    ("rfec1q0thp2qufxm524eqgrnrf0dt03mv60vkdrs5aec", "00147aee15038936e8aae4081cc697b56f8ed9a7b2cd"),
    ("rfec1q4w42yhk6hyhhwcudhy43c5cg77hujf8kz8zauq", "0014abaaa25edab92f77638db92b1c5308f7afc924f6"),
    ("rfec1qzft4hsx4c6ql8j9jhz93wvrle9weu4576n9lzw", "001412575bc0d5c681f3c8b2b88b17307fc95d9e569e"),
    ("mpWvR79tSrA5xeziB6mjNYWdaVRwBpgnUP", "76a91462b790654f809d32202587c6a43456ffc1965d8388ac"),
    ("mtJ7NFSGv2WuwsigXhQymzMhxFh9uANCTY", "76a9148c2bcd075a332c4eafaf30876ca9e7a091d037de88ac"),
    ("QgDNrG4nJpE4VV7PcFMFhkTgwAHWxWS7pj", "a914d71bee7a1395c10c9ca9a7f53ac086b53e74369d87"),
    ("QfS38XTvXmuNFeyS8orinxHkDkonMDS1ih", "a914ce88c090d0ee540cab7e2d2286f686434d33d61987"),
]
check("regtest addresses of Ferrite Core (P2PKH m/n, P2SH Q, bech32 rfec1q) read to their "
      "scripts and written back",
      all(F.address_to_script(a, "regtest") == bytes.fromhex(s)
          and F.script_to_address(bytes.fromhex(s), "regtest") == a for a, s in REGTEST_ADDRESSES))
p2tr = bytes.fromhex("5120") + bytes(range(32))
check("a witness v1 address is bech32m, and reads back; a v0 address with a bech32m "
      "checksum is refused",
      F.address_to_script(F.script_to_address(p2tr, "regtest"), "regtest") == p2tr
      and F.address_to_script(F.bech32_encode("rfec", [0] + F.convert_bits(bytes(20), 8, 5, True), True),
                              "regtest") is None)
check("an address of another network is refused (main's on regtest)",
      F.address_to_script(F.script_to_address(KEY_A.script, "main"), "regtest") is None
      and F.script_to_address(KEY_A.script, "main").startswith("F"))
check("descriptor checksums as Ferrite Core's tests give them (descriptor_tests.cpp, "
      "test_framework/address.py)",
      F.descriptor_checksum("sh(multi(2,[00000000/111'/222]xprvA1RpRA33e1JQ7ifknakTFpgNXPmW2YvmhqLQ"
                            "YMmrj4xJXXWYpDPS3xz7iAxn8L39njGVyuoseXzU6rcxFLJ8HFsTjSyQbLYnMpCqE2VbFWc,"
                            "xprv9uPDJpEQgRQfDcW7BkF7eTya6RPxXeJCqCJGHuCJ4GiRVLzkTXBAJMu2qaMWPrS7AAN"
                            "Yqdq6vcBcBUdJCVVFceUvJFjaPdGZ2y9WACViL4L/0))") == "ggrsrxfy"
      and F.descriptor_checksum("addr(rltc1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq"
                                "e9kxtl)") == "xm6azk0m")
try:
    agree = all(F._ripemd160_py(bytes(range(n))) == hashlib.new("ripemd160", bytes(range(n))).digest()
                for n in range(0, 140, 7))
except ValueError:                           # this OpenSSL has none to compare with
    agree = True
check("RIPEMD-160 in Python (for an OpenSSL without it) gives the known answer for 'abc' and "
      "agrees with hashlib's", agree and F._ripemd160_py(b"abc").hex()
      == "8eb208f7e05d987a9b044a8e98c6b087f15a0bfc")

FACTS = [  # script, flags, data: as the index's parser finds them (4.0's opreturn/script.h)
    ("6a0b68656c6c6f20776f726c64", ["push_only", "utf8"], b"hello world"),
    ("6a", ["push_only", "empty", "utf8"], b""),
    ("6a0005776f726c64", ["push_only", "utf8"], b"world"),
    ("6a02686902796f", ["push_only", "utf8", "multi_push"], b"hiyo"),
    ("6a51026869", ["push_only", "utf8", "number_push"], b"hi"),
    ("6a4c00026869", ["push_only", "utf8", "multi_push"], b"hi"),
    ("6a05ab", ["parse_error"], bytes.fromhex("05ab")),
    ("6a76026869", ["utf8"], bytes.fromhex("76026869")),
    ("6a02fffe", ["push_only"], b"\xff\xfe"),
    ("6a4c52" + "61" * 82, ["push_only", "utf8", "over_83"], b"a" * 82),
    ("6a02eda080", [], bytes.fromhex("02eda080")),
    ("6a03eda080", ["push_only"], bytes.fromhex("eda080")),
]
wrong = [s for s, flags, data in FACTS
         if F.opreturn_facts(bytes.fromhex(s)) != ([f for f in F.FLAG_NAMES if f in flags], data)]
check("OP_RETURN facts: data joined from pushes, OP_0 adds nothing, multi_push (an empty "
      "PUSHDATA1 counts), number_push, parse_error, not push-only, not UTF-8 (a surrogate "
      "too), over_83, empty", not wrong, wrong)
DOC_CURSOR = "9b4f44a337323f73bf2fceaf94b27233a81a5609fb4849821462dcfd2a1230f3"
check("cursors are laid out as the document's examples: version, order, height, row, block",
      F.FakeNode.encode_cursor(False, 102, 0, DOC_CURSOR) == "010000000066000000009b4f44a3" + DOC_CURSOR[8:]
      and F.FakeNode.encode_cursor(False, 102, 0xFFFFFFFF, DOC_CURSOR)
      == "010000000066ffffffff" + DOC_CURSOR
      and F.FakeNode._decode_cursor("01000000006fffffffff3b0cc412d8956890b357bd14602a48ac14f9ef3a16efdb"
                                    "965b7cddadbe6c0b26")[:3] == (False, 111, 0xFFFFFFFF))
check("dust limits at 30,000 sat a kB: P2PKH 5,460, P2SH 5,400, P2WPKH 2,940, P2WSH 3,300, "
      "OP_RETURN 0",
      [F.dust_threshold(bytes.fromhex(s)) for s in
       ("76a914" + "00" * 20 + "88ac", "a914" + "00" * 20 + "87", "0014" + "00" * 20,
        "0020" + "00" * 32, "6a")] == [5460, 5400, 2940, 3300, 0])

# ============================================================ the server

section("The RPC server: a password, a cookie, refusals, batches")

work = Path(tempfile.mkdtemp(prefix="fake-node-"))
node = F.FakeNode(cookie_dir=str(work / "regtest"))
url = node.start()
rpc = Rpc(url)
check("start() gives a URL on 127.0.0.1 and a free port", url.startswith("http://127.0.0.1:")
      and url.endswith("/"))
check("the user and password of `auth` are taken (getblockcount 0 at the start)",
      rpc.call("getblockcount") == 0)
cookie = (work / "regtest" / ".cookie").read_text("ascii")
check("a .cookie is written in cookie_dir as Ferrite Core writes it: __cookie__ and 64 hex digits",
      cookie.startswith("__cookie__:") and len(cookie) == 11 + 64
      and node.cookie_path == str(work / "regtest" / ".cookie"))
by_cookie = Rpc(url, tuple(cookie.split(":", 1)))
check("the cookie's user and password are taken", by_cookie.call("getbestblockhash") ==
      rpc.call("getbestblockhash"))
r = rpc.post({"id": 1, "method": "getblockcount", "params": []}, auth=None)
check("no Authorization: HTTP 401 with WWW-Authenticate: Basic realm=\"jsonrpc\"",
      r.status_code == 401 and r.headers.get("WWW-Authenticate") == 'Basic realm="jsonrpc"')
t0 = time.time()
r = rpc.post({"id": 1, "method": "getblockcount", "params": []}, auth=("user", "wrong"))
check("a wrong password: HTTP 401, after Ferrite Core's 250 ms", r.status_code == 401
      and time.time() - t0 >= 0.24)
check("GET: HTTP 405 (JSON-RPC answers POST only)",
      requests.get(url, auth=("user", "pass"), timeout=5).status_code == 405)
r = rpc.post(None, raw="{not json")
check("a body that is not JSON: HTTP 500, -32700 Parse error",
      r.status_code == 500 and r.json()["error"] == {"code": -32700, "message": "Parse error"})
r = rpc.post(None, raw="42")
check("a number as the request: -32700 Top-level object parse error",
      r.json()["error"]["message"] == "Top-level object parse error")
r = rpc.post({"id": 7, "method": "nosuchcall", "params": []})
check("an unknown method: HTTP 404, -32601 Method not found, the id answered",
      r.status_code == 404 and r.json() == {"result": None, "error": {"code": -32601,
                                            "message": "Method not found"}, "id": 7})
r = rpc.post({"id": 8, "method": "getblockcount", "params": "x"})
check("params neither array nor object: HTTP 400, -32600",
      r.status_code == 400 and r.json()["error"]["code"] == -32600)
r = rpc.post({"id": 9, "params": []})
check("no method: HTTP 400, -32600 Missing method",
      r.status_code == 400 and r.json()["error"]["message"] == "Missing method")
e = rpc.fails("getblockhash")
check("a required argument left out: -1 and the call's help (its first line)",
      e is not None and e.code == -1 and e.message.startswith("getblockhash height"))
r = rpc.post({"id": 10, "method": "getblockhash", "params": {"height": 0}})
check("named arguments are taken", r.json()["result"] == rpc.call("getbestblockhash"))
r = rpc.post({"id": 11, "method": "getblockhash", "params": {"tallness": 0}})
check("an unknown named argument: -8 Unknown named parameter",
      r.json()["error"] == {"code": -8, "message": "Unknown named parameter tallness"})
r = rpc.post([{"id": 1, "method": "getblockcount", "params": []},
              {"id": 2, "method": "nosuchcall", "params": []},
              {"id": 3, "method": "getmempoolinfo", "params": []}])
body = r.json()
check("a batch: HTTP 200, one answer for each request in order, an error in its place",
      r.status_code == 200 and [x["id"] for x in body] == [1, 2, 3] and body[0]["result"] == 0
      and body[1]["error"]["code"] == -32601 and body[2]["result"]["size"] == 0)
check("`calls` holds every (method, params) the stand-in was sent, batches included",
      ("nosuchcall", []) in node.calls and ("getmempoolinfo", []) in node.calls
      and ("getblockhash", {"height": 0}) in node.calls)
node.refuse("getblock")
r = rpc.post({"id": 1, "method": "getblock", "params": ["00" * 32]})
check("refuse(): the method answers HTTP 403, as -rpcwhitelist does", r.status_code == 403)
r = rpc.post([{"id": 1, "method": "getblockcount", "params": []},
              {"id": 2, "method": "getblock", "params": ["00" * 32]}])
check("... a batch that holds it answers HTTP 403 whole", r.status_code == 403)
check("... and the other methods still answer", rpc.call("getblockcount") == 0)
node.slow("getblockcount", 0.6)
t0 = time.time()
rpc.call("getblockcount")
slow_took = time.time() - t0
try:
    rpc.call("getblockcount", timeout=0.2)
    timed_out = False
except requests.exceptions.Timeout:
    timed_out = True
node.slow("getblockcount", 0)
t0 = time.time()
rpc.call("getblockcount")
check("slow(): each call of the method waits first (a client's timeout fires); slow(m, 0) "
      "ends it", slow_took >= 0.6 and timed_out and time.time() - t0 < 0.5)
node.stop()
try:
    requests.post(url, json={}, timeout=2)
    refused = False
except requests.exceptions.ConnectionError:
    refused = True
check("stop(): the port refuses connections and the .cookie is removed",
      refused and not (work / "regtest" / ".cookie").exists())
url = node.start()
cookie2 = (work / "regtest" / ".cookie").read_text("ascii")
check("start() again: a new cookie, the old one refused",
      cookie2 != cookie and Rpc(url, tuple(cookie.split(":", 1))).post(
          {"id": 1, "method": "getblockcount", "params": []}).status_code == 401)
node.stop()

only_cookie = F.FakeNode(auth=None, cookie_dir=str(work / "only"))
u = only_cookie.start()
token = tuple((work / "only" / ".cookie").read_text("ascii").split(":", 1))
check("auth=None with a cookie_dir: the cookie is taken, a user and password are not",
      Rpc(u, token).call("getblockcount") == 0
      and Rpc(u).post({"id": 1, "method": "getblockcount", "params": []}).status_code == 401)
only_cookie.stop()

APPENDIX_B = ["getblockchaininfo", "getnetworkinfo", "getmempoolinfo", "getbestblockhash",
              "getblockhash", "getblock", "scantxoutset", "gettxout", "getrawtransaction",
              "getrawmempool", "estimatesmartfee", "testmempoolaccept", "sendrawtransaction",
              "getopreturninfo", "listopreturns", "getmempoolopreturns", "gettxopreturns"]
listed = F.FakeNode(whitelist=APPENDIX_B, index=False)
rl = Rpc(listed.start())
r = rl.post({"id": 1, "method": "getblockcount", "params": []})
check("a whitelist (Appendix B's): a call off the list answers 403", r.status_code == 403)
e = rl.fails("listopreturns", "asc")
check("index=False: the index's calls answer -32601 Method not found, also when the "
      "whitelist names them", e is not None and e.code == -32601 and e.status == 404)
listed.stop()
bare = F.FakeNode(index=False)
rb = Rpc(bare.start())
missing = [m for m in F._INDEX_CALLS if (rb.fails(m) or RpcFail(0, "", 0)).code != -32601]
check("index=False: all six index calls answer -32601", not missing, missing)
STATUS = ["getblockchaininfo", "getnetworkinfo", "getmempoolinfo", "estimatesmartfee", "getopreturninfo"]


def status_batch(r):
    return r.post([{"id": i, "method": m, "params": [6] if m == "estimatesmartfee" else []}
                   for i, m in enumerate(STATUS)]).json()


answers = status_batch(rb)
check("the status batch (PLAN_V23 4.2) on a node without the index: four answers and -32601 "
      "for getopreturninfo", [a["error"] is None for a in answers] == [True] * 4 + [False]
      and answers[4]["error"]["code"] == -32601)
bare.stop()
full = F.FakeNode()
answers = status_batch(Rpc(full.start()))
check("... and with it: five answers in order", [a["id"] for a in answers] == list(range(5))
      and all(a["error"] is None for a in answers) and answers[4]["result"]["state"] == "running")
full.stop()

# ============================================================ sending

section("Sending: one that passes, and one for each refusal")

node = F.FakeNode()
rpc = Rpc(node.start())
coins = [node.fund(KEY_A.script, 10_000_000) + (10_000_000,) for _ in range(8)]
coins = [(t, v, s) for t, v, s in coins]

raw, txid, fee = pay(coins[0], KEY_A, [(5_000_000, KEY_B.script)])
size = len(raw) // 2
got = tma(rpc, raw)
check("a P2PKH payment at 1 sat a byte: testmempoolaccept allowed, its vsize and fee",
      got == {"txid": txid, "allowed": True, "vsize": size, "fees": {"base": fee / 1e8}}, got)
check("... sendrawtransaction answers its txid", rpc.call("sendrawtransaction", raw) == txid)
info = rpc.call("getmempoolinfo")
check("... it waits in the mempool (getrawmempool, getmempoolinfo size and bytes)",
      txid in rpc.call("getrawmempool") and info["size"] == 1 and info["bytes"] == size)
out = rpc.call("gettxout", txid, 0)
check("... gettxout sees its output with 0 confirmations (include_mempool), not without",
      out["confirmations"] == 0 and out["value"] == 0.05
      and out["scriptPubKey"]["addresses"] == [F.script_to_address(KEY_B.script, "regtest")]
      and rpc.call("gettxout", txid, 0, False) is None)
check("... getrawtransaction gives its bytes while it waits", rpc.call("getrawtransaction", txid) == raw)
mined = node.mine()[0]
got = rpc.call("getrawtransaction", txid, True, mined)
check("... mined: getrawtransaction with its block's hash, 1 confirmation, in the active chain",
      got["confirmations"] == 1 and got["in_active_chain"] and got["blockhash"] == mined
      and got["hex"] == raw)
address_b = F.script_to_address(KEY_B.script, "regtest")
scan = rpc.call("scantxoutset", "start", ["addr(%s)" % address_b])
unspent = scan["unspents"][0] if scan["unspents"] else {}
check("... scantxoutset addr(...) finds the coin in Ferrite Core's shape, its desc with a "
      "valid checksum",
      scan["success"] and scan["height"] == rpc.call("getblockcount") and len(scan["unspents"]) == 1
      and unspent.get("txid") == txid and unspent.get("vout") == 0 and unspent.get("amount") == 0.05
      and unspent.get("scriptPubKey") == KEY_B.script.hex()
      and unspent.get("desc") == "addr(%s)#%s" % (address_b, F.descriptor_checksum("addr(%s)" % address_b))
      and scan["total_amount"] == 0.05, scan)
again = rpc.call("scantxoutset", "start", [unspent.get("desc", "")])
e = rpc.fails("scantxoutset", "start", [unspent.get("desc", "x")[:-1] + "q"])
check("... its desc is taken back, and a wrong checksum is refused (-5)",
      again["unspents"] == scan["unspents"] and e is not None and e.code == -5
      and "does not match computed checksum" in e.message)

raw, txid, fee = pay(coins[1], KEY_A, [(1_000_000, KEY_C.script)])
low, short = settle(                         # a satoshi under its own size
    lambda f, nudge: build([(coins[1][0], 0, KEY_A)], [(1_000_000, KEY_C.script), (
        coins[1][2] - 1_000_000 - f, KEY_A.script)], locktime=nudge)[0], lambda size: size - 1)
check("the fee at exactly 1 sat a byte is taken; one satoshi less is refused: -26 "
      "'min relay fee not met, F < S'",
      tma(rpc, raw)["allowed"] and refusal(rpc, low) == (-26, "min relay fee not met, %d < %d"
                                                         % (short, len(low) // 2)))
check("... testmempoolaccept gives the reason alone", tma(rpc, low) == {
    "txid": F.parse_tx(bytes.fromhex(low)).txid, "allowed": False,
    "reject-reason": "min relay fee not met"})


def one_output(coin, value, script, key=KEY_A, **kw):
    return build([(coin[0], coin[1], key)], [(value, script)], **kw)[0]


P2WPKH = b"\x00\x14" + h160(KEY_C.pub)
P2SH = b"\xa9\x14" + h160(b"\x51") + b"\x87"
edges = {"P2PKH": (KEY_C.script, 5460), "P2SH": (P2SH, 5400), "P2WPKH": (P2WPKH, 2940),
         "P2WSH": (b"\x00\x20" + sha(b"\x51"), 3300)}
dust_ok = True
for name, (script, limit) in edges.items():
    at = build([(coins[2][0], 0, KEY_A)], [(limit, script), (9_000_000, KEY_A.script)])[0]
    under = build([(coins[2][0], 0, KEY_A)], [(limit - 1, script), (9_000_000, KEY_A.script)])[0]
    dust_ok &= tma(rpc, at)["allowed"] and refusal(rpc, under) == (-26, "dust")
check("dust: an output at its limit is taken, one satoshi under is refused: -26 'dust' "
      "(P2PKH 5,460, P2SH 5,400, P2WPKH 2,940, P2WSH 3,300)", dust_ok)

data80 = build([(coins[2][0], 0, KEY_A)], [(0, op_return(b"x" * 80)), (9_000_000, KEY_A.script)])[0]
data81 = build([(coins[2][0], 0, KEY_A)], [(0, op_return(b"x" * 81)), (9_000_000, KEY_A.script)])[0]
two = build([(coins[2][0], 0, KEY_A)], [(0, op_return(b"a")), (0, op_return(b"b")),
                                        (9_000_000, KEY_A.script)])[0]
check("OP_RETURN: 80 bytes (a script of 83) are taken; 81 refused: -26 'scriptpubkey'",
      tma(rpc, data80)["allowed"] and refusal(rpc, data81) == (-26, "scriptpubkey"))
check("two OP_RETURN outputs: -26 'multi-op-return'", refusal(rpc, two) == (-26, "multi-op-return"))
narrow = F.FakeNode(datacarrier=40)
rn = Rpc(narrow.start())
nc = narrow.fund(KEY_A.script, 10_000_000)
fits = build([(nc[0], 0, KEY_A)], [(0, op_return(b"y" * 38)), (9_000_000, KEY_A.script)])[0]
over = build([(nc[0], 0, KEY_A)], [(0, op_return(b"y" * 39)), (9_000_000, KEY_A.script)])[0]
check("datacarrier=40: a script of 40 bytes is taken, 41 refused",
      tma(rn, fits)["allowed"] and refusal(rn, over) == (-26, "scriptpubkey"))
narrow.stop()

base = [(coins[3][0], 0, KEY_A)]
pay_c = [(9_000_000, KEY_C.script)]
MANDATORY = "mandatory-script-verify-flag-failed (%s)"
OPTIONAL = "non-mandatory-script-verify-flag (%s)"
check("a signature over another hash: -26 " + MANDATORY % "Signature must be zero for failed "
      "CHECK(MULTI)SIG operation",
      refusal(rpc, build(base, pay_c, bad_digest=True)[0]) == (
          -26, MANDATORY % "Signature must be zero for failed CHECK(MULTI)SIG operation"))
check("another key's signature and public key: -26 " + MANDATORY % "Script failed an "
      "OP_EQUALVERIFY operation",
      refusal(rpc, build([(coins[3][0], 0, KEY_C)], pay_c,
                         script_sig=lambda i, s, k: push(s) + push(k.pub))[0]) == (
          -26, MANDATORY % "Script failed an OP_EQUALVERIFY operation"))
check("a high S: -26 " + OPTIONAL % "Non-canonical signature: S value is unnecessarily high",
      refusal(rpc, build(base, pay_c, high_s=True)[0]) == (
          -26, OPTIONAL % "Non-canonical signature: S value is unnecessarily high"))
check("an R padded with a zero (not strict DER): -26 " + OPTIONAL % "Non-canonical DER signature",
      refusal(rpc, build(base, pay_c, pad_r=True)[0]) == (-26, OPTIONAL % "Non-canonical DER signature"))
check("an undefined hash type (4): -26 " + OPTIONAL % "Signature hash type missing or not understood",
      refusal(rpc, build(base, pay_c, hashtypes=[4])[0]) == (
          -26, OPTIONAL % "Signature hash type missing or not understood"))
check("the signature pushed with OP_PUSHDATA1: -26 " + OPTIONAL % "Data push larger than necessary",
      refusal(rpc, build(base, pay_c, script_sig=lambda i, s, k: b"\x4c" + bytes([len(s)]) + s
                         + push(k.pub))[0]) == (-26, OPTIONAL % "Data push larger than necessary"))
check("an extra push before the signature: -26 " + OPTIONAL % "Stack size must be exactly one "
      "after execution",
      refusal(rpc, build(base, pay_c, script_sig=lambda i, s, k: b"\x51" + push(s) + push(k.pub))[0])
      == (-26, OPTIONAL % "Stack size must be exactly one after execution"))
check("an opcode in the scriptSig: -26 'scriptsig-not-pushonly'",
      refusal(rpc, build(base, pay_c, script_sig=lambda i, s, k: push(s) + push(k.pub) + b"\x61")[0])
      == (-26, "scriptsig-not-pushonly"))
check("a signature that is not there (an empty push): -26 " + MANDATORY % "Script evaluated "
      "without error but finished with a false/empty top stack element",
      refusal(rpc, build(base, pay_c, script_sig=lambda i, s, k: b"\x00" + push(k.pub))[0])
      == (-26, MANDATORY % "Script evaluated without error but finished with a false/empty top "
                           "stack element"))

two_in = [(coins[4][0], 0, KEY_A), (coins[5][0], 0, KEY_A)]
two_out = [(9_000_000, KEY_C.script), (9_000_000, KEY_A.script)]
kinds = {"ALL": 1, "NONE": 2, "SINGLE": 3, "ALL|ANYONECANPAY": 0x81, "NONE|ANYONECANPAY": 0x82,
         "SINGLE|ANYONECANPAY": 0x83}
taken = [k for k, ht in kinds.items()
         if tma(rpc, build(two_in, two_out, hashtypes=[ht, ht])[0])["allowed"]]
check("every hash type that legacy rules define is taken (two inputs, two outputs): "
      + ", ".join(kinds), taken == list(kinds), taken)
check("... and a signature made for one hash type and labelled another is refused",
      refusal(rpc, build(two_in, two_out, hashtypes=[1, 1], sign_type=2)[0])[0] == -26)

b_coin = node.fund(KEY_B.script, 10_000_000)
check("a P2PKH coin of an uncompressed key is spent", tma(rpc, build(
    [(b_coin[0], 0, KEY_B)], [(9_990_000, KEY_C.script)])[0])["allowed"])

ghost = build([("ab" * 32, 0, KEY_A)], pay_c)[0]
check("an input that does not exist: -25 'bad-txns-inputs-missingorspent'; testmempoolaccept "
      "'missing-inputs'", refusal(rpc, ghost) == (-25, "bad-txns-inputs-missingorspent")
      and tma(rpc, ghost)["reject-reason"] == "missing-inputs")
first, first_id = build([(coins[6][0], 0, KEY_A)], [(9_000_000, KEY_C.script)])
second = build([(coins[6][0], 0, KEY_A)], [(8_000_000, KEY_C.script)])[0]
rpc.call("sendrawtransaction", first)
check("a second spend of a coin a waiting transaction spends: -26 'txn-mempool-conflict'",
      refusal(rpc, second) == (-26, "txn-mempool-conflict"))
check("the same transaction again: sendrawtransaction answers its txid; testmempoolaccept "
      "'txn-already-in-mempool'", rpc.call("sendrawtransaction", first) == first_id
      and tma(rpc, first)["reject-reason"] == "txn-already-in-mempool")
child, child_id = build([(first_id, 0, KEY_C)], [(8_990_000, KEY_A.script)])
check("a transaction that spends a waiting one's output is taken (the mempool's coins)",
      rpc.call("sendrawtransaction", child) == child_id)
entry = rpc.call("getrawmempool", True)[child_id]
check("getrawmempool verbose: the child depends on its parent; counts and fees as Ferrite "
      "Core's entry", entry["depends"] == [first_id] and entry["ancestorcount"] == 2
      and entry["fees"]["base"] == 0.0001 and entry["vsize"] == len(child) // 2
      and rpc.call("getrawmempool", True)[first_id]["spentby"] == [child_id])
node.mine()
check("a spend of a coin already spent in a block: -25 'bad-txns-inputs-missingorspent'",
      refusal(rpc, second) == (-25, "bad-txns-inputs-missingorspent"))
check("a transaction already in the chain: -27 'Transaction already in block chain'",
      refusal(rpc, child) == (-27, "Transaction already in block chain"))
check("more out than in: -26 'bad-txns-in-belowout, value in (0.10) < value out (0.20)'",
      refusal(rpc, build([(coins[7][0], 0, KEY_A)], [(20_000_000, KEY_C.script)])[0])
      == (-26, "bad-txns-in-belowout, value in (0.10) < value out (0.20)"))
check("bytes that are no transaction: -22 'TX decode failed. Make sure the tx has at least "
      "one input.'", refusal(rpc, "00ff") == (-22, "TX decode failed. Make sure the tx has at "
                                                   "least one input."))
check("version 3: -26 'version'", refusal(rpc, build([(coins[7][0], 0, KEY_A)], pay_c,
                                                     version=3)[0]) == (-26, "version"))
tip = rpc.call("getblockcount")
check("a lock time 10 blocks ahead: -26 'non-final'",
      refusal(rpc, build([(coins[7][0], 0, KEY_A)], pay_c, locktime=tip + 10,
                         seq=0xFFFFFFFE)[0]) == (-26, "non-final"))
dear, _tid, dear_fee = pay(coins[7], KEY_A, [(1_000_000, KEY_C.script)], rate=2)
check("maxfeerate 0.00001 FEC a kB and a fee of 2 sat a byte: -25 'Fee exceeds maximum "
      "configured by user (e.g. -maxtxfee, maxfeerate)'; testmempoolaccept 'max-fee-exceeded'",
      refusal(rpc, dear, 0.00001) == (-25, "Fee exceeds maximum configured by user (e.g. "
                                           "-maxtxfee, maxfeerate)")
      and tma(rpc, dear, "0.00001")["reject-reason"] == "max-fee-exceeded"
      and tma(rpc, dear)["allowed"])
w_coin = node.fund(P2WPKH, 10_000_000)
check("a coin that is not P2PKH: refused with the stand-in's own reason (it verifies P2PKH "
      "only)", refusal(rpc, build([(w_coin[0], 0, KEY_C)], pay_c,
                                  script_sig=lambda i, s, k: b"")[0])[1].startswith(
                                      "stand-in-checks-p2pkh-only"))

cb = node.fund(KEY_A.script, 50 * 10 ** 8, coinbase=True)
cb_height = rpc.call("getblockcount")
node.mine(98)
young = build([(cb[0], 0, KEY_A)], [(49 * 10 ** 8, KEY_C.script)])[0]
check("a coinbase 98 blocks under the tip (depth 99): -26 'bad-txns-premature-spend-of-coinbase, "
      "tried to spend coinbase at depth 99'",
      refusal(rpc, young) == (-26, "bad-txns-premature-spend-of-coinbase, tried to spend "
                                   "coinbase at depth 99"))
node.mine()
check("... one block later (depth 100) it is spent", refusal(rpc, young)[0] == "sent")
check("gettxout says a coinbase is one", rpc.call("gettxout", cb[0], 0) is None
      and node.fund(KEY_C.script, 6000, coinbase=True) and rpc.call(
          "gettxout", rpc.call("getblock", rpc.call("getbestblockhash"))["tx"][0], 0)["coinbase"])

chain_coin = node.fund(KEY_A.script, 100_000_000)
prev, value, results = (chain_coin[0], 0), 100_000_000, []
for n in range(26):
    value -= 1000
    raw_n, tid_n = build([(prev[0], prev[1], KEY_A)], [(value, KEY_A.script)])
    results.append(refusal(rpc, raw_n))
    prev = (tid_n, 0)
check("25 unconfirmed in a chain are taken; the 26th: -26 'too-long-mempool-chain, too many "
      "unconfirmed ancestors [limit: 25]'",
      all(r[0] == "sent" for r in results[:25])
      and results[25] == (-26, "too-long-mempool-chain, too many unconfirmed ancestors [limit: 25]"),
      results[24:])
node.stop()

# ============================================================ the index

section("The OP_RETURN index, followed as its document's 'Following the chain' says")


def expected_rows(r):
    """Every OP_RETURN output of the active chain, the coinbase's witness
    commitment excepted, read from the blocks."""
    out = set()
    for h in range(r.call("getblockcount") + 1):
        bh = r.call("getblockhash", h)
        block = r.call("getblock", bh, 2)
        for pos, tx in enumerate(block["tx"]):
            scripts = [o["scriptPubKey"]["hex"] for o in tx["vout"]]
            commit = -1
            if pos == 0:
                for n, s in enumerate(scripts):
                    if len(s) >= 76 and s.startswith("6a24aa21a9ed"):
                        commit = n
            for n, s in enumerate(scripts):
                if s.startswith("6a") and n != commit:
                    out.add((bh, tx["txid"], n))
    return out


class Follower:
    """The document's follower: order "asc", the same from_height, the next
    of the answer before; error -5 answered with the stored blocks' hashes,
    newest first; each answer stored whole with its cursor."""

    def __init__(self, r, count=2, from_height=0):
        self.r, self.count, self.from_height = r, count, from_height
        self.rows, self.cursor, self.errors5, self.twice = {}, "", 0, 0
        self.waiting = None

    def page(self, cursor):
        return self.r.call("listopreturns", "asc", cursor, self.count, self.from_height)

    def recover(self):
        stored = sorted({(v[0], k[0]) for k, v in self.rows.items()}, reverse=True)
        for height, blockhash in stored:
            try:
                return self.page(blockhash), blockhash, height
            except RpcFail as e:
                if e.code != -5:
                    raise
        return self.page(""), "", -1

    def step(self):
        cursor, keep = self.cursor, None
        try:
            answer = self.page(cursor)
        except RpcFail as e:
            if e.code != -5:
                raise
            self.errors5 += 1
            answer, cursor, keep = self.recover()
        if keep is not None:
            self.rows = {k: v for k, v in self.rows.items() if v[0] <= keep}
        for row in answer["rows"]:
            key = (row["blockhash"], row["txid"], row["vout"])
            self.twice += key in self.rows
            self.rows[key] = (row["height"], row)
        self.cursor = answer.get("next", cursor)
        self.waiting = answer.get("waiting")
        return answer["more"]

    def follow(self):
        for _ in range(1000):
            if not self.step():
                return
        raise RuntimeError("the follower did not finish")


node = F.FakeNode()
rpc = Rpc(node.start())
node.mine(3)
alpha = node.post(b"alpha")
paid = node.fund(KEY_A.script, 50_000_000)
multi_raw, multi_id = build([(paid[0], 0, KEY_A)],
                            [(0, b"\x6a" + push(b"one") + push(b"two") + b"\x51"),
                             (49_990_000, KEY_A.script)])
rpc.call("sendrawtransaction", multi_raw)
node.mine()
burn_block = node.mine(to_script=op_return(b"coinbase burns"))[0]
by_a = node.post("paid by A", paid_by_script=KEY_A.script)
node.post(b"\xff\xfe not text")
node.mine(2)
want = expected_rows(rpc)
follower = Follower(rpc)
follower.follow()
check("a follower with pages of 2 holds every OP_RETURN output of the chain, each once",
      set(follower.rows) == want and not follower.twice and len(want) == 5,
      (len(follower.rows), len(want)))
rows = {k[1]: v[1] for k, v in follower.rows.items()}
check("the coinbase's witness commitment is never a row; a coinbase that pays an OP_RETURN is "
      "one, paid by 'coinbase', with its value and no fee",
      not any(v[1]["paid_by"]["type"] == "coinbase" and v[1]["value"] == 0 for v in follower.rows.values())
      and any(v[1]["blockhash"] == burn_block and v[1]["paid_by"] == {"type": "coinbase"}
              and v[1]["value"] == 100.0 and "fee" not in v[1] for v in follower.rows.values()))
row = rows[multi_id]
check("a row in Ferrite Core's shape: flags push_only, utf8, multi_push, number_push; paid_by "
      "the coin's script and address; fee and vsize",
      list(row) == ["txid", "vout", "height", "blockhash", "blocktime", "blockindex", "value",
                    "script_size", "data_size", "flags", "inputs", "outputs", "opreturns", "vsize",
                    "fee", "paid_by", "data"]
      and row["flags"] == ["push_only", "utf8", "multi_push", "number_push"]
      and row["data"] == b"onetwo".hex() and row["blockindex"] == 1 and row["inputs"] == 1
      and row["outputs"] == 2 and row["paid_by"] == {
          "type": "script", "address": F.script_to_address(KEY_A.script, "regtest"),
          "script": KEY_A.script.hex()} and row["fee"] == 0.0001
      and row["vsize"] == len(multi_raw) // 2, row)
check("a post from outside paid by A's coin says so in paid_by",
      rows[by_a]["paid_by"]["script"] == KEY_A.script.hex())
check("data that is not UTF-8 has no utf8 flag", "utf8" not in [
    v[1] for v in follower.rows.values() if v[1]["data"].startswith("fffe")][0]["flags"])
check("each answer's next is a cursor of 84 hex digits naming a block of the chain",
      len(follower.cursor) == 84 and follower.cursor[20:] == rpc.call("getbestblockhash"))
gamma = node.post(b"gamma")
node.mine()
delta = node.post(b"delta", confirmations=2)
follower.follow()
want = expected_rows(rpc)
check("new blocks: the follower goes on from its cursor and holds them too, each once",
      set(follower.rows) == want and not follower.twice)
old_tip_hash = rpc.call("getbestblockhash")
old_gamma_block = [k[0] for k in follower.rows if k[1] == gamma][0]
node.reorg(4)
e = rpc.fails("listopreturns", "asc", follower.cursor, 2)
check("reorg(4): a cursor in a block that left the chain gets -5 'Cursor block is not in the "
      "active chain'", e is not None and e.code == -5
      and e.message == "Cursor block is not in the active chain")
check("... the height did not change; the old tip is a block of another branch "
      "(getblock confirmations -1)", rpc.call("getblock", old_tip_hash)["confirmations"] == -1)
follower.follow()
want = expected_rows(rpc)
check("... the follower steps back block by block, drops what it stored above, and holds the "
      "chain's outputs exactly", follower.errors5 == 1 and set(follower.rows) == want
      and not follower.twice and all(k[1] not in (gamma, delta) for k in follower.rows))
pool = rpc.call("getrawmempool")
check("... the replaced blocks' transactions are back in the mempool", gamma in pool and delta in pool)
node.mine()
follower.follow()
want = expected_rows(rpc)
again = [k for k in follower.rows if k[1] == gamma]
check("... mined again, they come once more, under the new block's hash",
      set(follower.rows) == want and not follower.twice and again and again[0][0] != old_gamma_block)

pages, cursor = [], ""
for _ in range(50):
    answer = rpc.call("listopreturns", "desc", cursor, 3)
    pages.append(answer)
    if "next" not in answer:
        break
    cursor = answer["next"]
heights = [r["height"] for p in pages for r in p["rows"]]
check("newest first (order desc): pages of 3 down to the bottom, next given while more, none "
      "at the bottom", heights == sorted(heights, reverse=True) and len(heights) == len(want)
      and all(p["more"] == ("next" in p) for p in pages) and not pages[-1]["more"])
first = pages[0]
check("a desc answer's range and tip", first["tip"]["height"] == rpc.call("getblockcount")
      and first["range"]["to"] == first["tip"]["height"])
top = rpc.call("getblockcount")
made_up = F.FakeNode.encode_cursor(False, top + 5, 0xFFFFFFFF, "ab" * 32)
answer = rpc.call("listopreturns", "asc", made_up)
check("a cursor above the tip whose block the node does not know: an empty page, waiting "
      "node_behind at the next height, the same cursor as next",
      answer["rows"] == [] and answer["waiting"] == {"reason": "node_behind", "height": top + 1}
      and answer["next"] == made_up and answer["more"] is False)
end = rpc.call("listopreturns", "asc", follower.cursor)
check("at the tip: no rows, no waiting, more false, next the same block",
      end["rows"] == [] and "waiting" not in end and not end["more"] and end["next"] == follower.cursor)
node.index_behind(2)
late = node.post(b"late", confirmations=2)
info = rpc.call("getopreturninfo")
check("index_behind(2): getopreturninfo's tip is 2 below node_tip, synced false",
      info["tip"]["height"] == info["node_tip"]["height"] - 2 and info["synced"] is False)
follower.follow()
check("... the follower's answer waits: pending, at the first height not read",
      follower.waiting == {"reason": "pending", "height": info["tip"]["height"] + 1})
e = rpc.fails("gettxopreturns", late)
check("... gettxopreturns of a post in a block not read: -5, the message that says so",
      e is not None and e.code == -5 and e.message.endswith(
          "the OP_RETURN index has not read every block yet, see getopreturninfo"))
node.index_behind(0)
follower.follow()
check("... caught up: the follower has the post, synced again",
      any(k[1] == late for k in follower.rows) and rpc.call("getopreturninfo")["synced"])
bad_args = [
    (("listopreturns", "up"), 'order must be "asc" or "desc"'),
    (("listopreturns", "asc", "xyz"), "cursor is not valid"),
    (("listopreturns", "asc", F.FakeNode.encode_cursor(True, 1, 0, "ab" * 32)),
     "order does not match the cursor"),
    (("listopreturns", "asc", "", 0), "count must be a whole number from 1 to 1000"),
    (("listopreturns", "asc", "", 1001), "count must be a whole number from 1 to 1000"),
    (("listopreturns", "asc", "", 2, 5, 2), "from_height and to_height must be whole numbers from "
                                            "0 to 2147483647, and from_height must not be above to_height"),
    (("listopreturns", "asc", "", 2, 0, None, 3), "verbosity must be 0, 1 or 2"),
]
wrong = [a for a, m in bad_args if (rpc.fails(*a) or RpcFail(0, "", 0)).message != m]
r = rpc.post({"id": 1, "method": "listopreturns", "params": ["asc", "", 1.5]})
check("argument errors: -8 with the document's constant texts (order, cursor, the order of a "
      "cursor, count, heights, verbosity; 1.5 is no whole number)",
      not wrong and r.json()["error"] == {"code": -8, "message": "count must be a whole number "
                                                                 "from 1 to 1000"}, wrong)

block = rpc.call("getblockopreturns", burn_block, 2)
proof = bytes.fromhex(block.get("proof", ""))


def proof_txids(blob):
    """CMerkleBlock read here: the header's hash, the root its partial tree
    gives, and the txids it marks."""
    head, n_tx = blob[:80], int.from_bytes(blob[80:84], "little")
    pos, count = 84, blob[84]
    pos += 1
    hashes_ = [blob[pos + 32 * i: pos + 32 * (i + 1)] for i in range(count)]
    pos += 32 * count
    nbytes = blob[pos]
    bits = [(blob[pos + 1 + i // 8] >> (i % 8)) & 1 for i in range(nbytes * 8)]
    width = lambda h: (n_tx + (1 << h) - 1) >> h  # noqa: E731
    height = 0
    while width(height) > 1:
        height += 1
    state = {"b": 0, "h": 0}
    matched = []

    def walk(h, p):
        bit = bits[state["b"]]
        state["b"] += 1
        if h == 0 or not bit:
            got = hashes_[state["h"]]
            state["h"] += 1
            if h == 0 and bit:
                matched.append(got[::-1].hex())
            return got
        left = walk(h - 1, p * 2)
        right = walk(h - 1, p * 2 + 1) if p * 2 + 1 < width(h - 1) else left
        return dsha(left + right)
    root = walk(height, 0)
    return dsha(head)[::-1].hex(), root == head[36:68], matched


hash_, root_ok, matched = proof_txids(proof) if proof else ("", False, [])
check("getblockopreturns: recorded, its rows, and at verbosity 2 a proof whose header is the "
      "block's and whose partial tree gives its merkle root and marks the rows' transactions",
      block["recorded"] and block["opreturns"] == 1 and hash_ == burn_block and root_ok
      and matched == [block["rows"][0]["txid"]], (hash_ == burn_block, root_ok, matched))
e1 = rpc.fails("getblockopreturns", "xyz")
e2 = rpc.fails("getblockopreturns", "ab" * 32)
e3 = rpc.fails("getblockopreturns", old_tip_hash)
check("getblockopreturns' errors: -8 blockhash must be 64 hex digits, -5 Block not found, "
      "-5 Block is not in the active chain",
      (e1.code, e1.message) == (-8, "blockhash must be 64 hex digits")
      and (e2.code, e2.message) == (-5, "Block not found")
      and (e3.code, e3.message) == (-5, "Block is not in the active chain"))
tx_view = rpc.call("gettxopreturns", multi_id, 2)
check("gettxopreturns of a confirmed post: its place, rows, the hex whose hash is its txid, "
      "and the coin it spends",
      tx_view["confirmations"] >= 1 and tx_view["rows"][0]["vout"] == 0
      and dsha(bytes.fromhex(tx_view["hex"]))[::-1].hex() == multi_id
      and tx_view["prevouts"] == [{"state": "known", "value": 0.5, "address": F.script_to_address(
          KEY_A.script, "regtest"), "script": KEY_A.script.hex(), "script_size": 25,
          "height": tx_view["height"] - 1, "coinbase": False}], tx_view.get("prevouts"))
waiting_post = node.post(b"not yet", confirmations=0)
check("gettxopreturns of a waiting post: 0 confirmations, no block",
      rpc.call("gettxopreturns", waiting_post)["confirmations"] == 0
      and "blockhash" not in rpc.call("gettxopreturns", waiting_post))
e = rpc.fails("gettxopreturns", "cd" * 32)
check("gettxopreturns of no such transaction: -5 'No such transaction with OP_RETURN outputs in "
      "the OP_RETURN index or the mempool'", e.code == -5 and e.message == (
          "No such transaction with OP_RETURN outputs in the OP_RETURN index or the mempool"))
found = rpc.call("searchopreturns", {"text": "alpha"}, "asc")
check("searchopreturns text: the one post that holds it, scanned all, partial 0",
      [r["txid"] for r in found["rows"]] == [alpha] and found["scanned"] == len(expected_rows(rpc))
      and found["partial"] == 0, found)
found = rpc.call("searchopreturns", {"paid_by": F.script_to_address(KEY_A.script, "regtest")}, "asc")
check("searchopreturns paid_by an address: the posts its coins paid for",
      sorted(r["txid"] for r in found["rows"]) == sorted([multi_id, by_a]))
found = rpc.call("searchopreturns", {"flags": ["multi_push"], "prefix": b"one".hex()}, "asc")
check("searchopreturns flags and prefix", [r["txid"] for r in found["rows"]] == [multi_id])
lean = rpc.call("listopreturns", "asc", "", 1000, 0, None, 0)["rows"]
fat = rpc.call("listopreturns", "asc", "", 1000, 0, None, 2)["rows"]
check("listopreturns verbosity 0 has neither data nor script; verbosity 2 both, of the sizes "
      "the row gives", lean and all("data" not in r and "script" not in r for r in lean)
      and all(r["script"].startswith("6a") and len(r["script"]) == 2 * r["script_size"]
              and len(r["data"]) == 2 * r["data_size"] for r in fat) and len(fat) == len(lean))
back = rpc.call("searchopreturns", {"min_data_size": 4, "max_data_size": 5}, "desc")
check("searchopreturns newest first, by data size", [r["data_size"] for r in back["rows"]]
      and all(4 <= r["data_size"] <= 5 for r in back["rows"])
      and [r["height"] for r in back["rows"]] == sorted([r["height"] for r in back["rows"]], reverse=True))
part = rpc.call("searchopreturns", {"text": "zzz"}, "asc", "", 10, 0, None, 1, 2)
check("searchopreturns with maxscan 2: more, 2 scanned, next past the cursor",
      part["more"] and part["scanned"] == 2 and part["rows"] == [] and len(part["next"]) == 84)
errors = [rpc.fails("searchopreturns", {}, "asc"), rpc.fails("searchopreturns", {"bogus": 1}, "asc"),
          rpc.fails("searchopreturns", {"flags": []}, "asc"),
          rpc.fails("searchopreturns", {"paid_by": "zz"}, "asc")]
check("searchopreturns' errors: an empty filter, an unknown key, empty flags (-8); a payer "
      "that is neither address nor script (-5)",
      [(x.code, x.message.split(" ")[0]) for x in errors] == [
          (-8, "filter"), (-8, "filter"), (-8, "flags"), (-5, "paid_by")])
info = rpc.call("getopreturninfo")
check("getopreturninfo in its shape: running, synced, rows of the chain, the list's counters",
      info["state"] == "running" and info["synced"] and info["rows"] == len(expected_rows(rpc))
      and info["mempool"]["enabled"] and len(info["mempool"]["epoch"]) == 16
      and info["mempool"]["transactions"] == 1 and info["gaps"] == [] and info["max_size"] == 0)
node.stop()

# ============================================================ the mempool list

section("The list of unconfirmed OP_RETURN outputs")


class Unconfirmed:
    """The document's client of getmempoolopreturns."""

    def __init__(self, r):
        self.r, self.copy, self.epoch, self.since = r, {}, None, 0
        self.removed, self.resyncs = [], 0

    def step(self):
        answer = self.r.call("getmempoolopreturns", self.since, 1000, 1)
        if self.since > 0 and (answer["resync"] or answer["epoch"] != self.epoch):
            self.copy, self.since = {}, 0
            self.resyncs += 1
            return True
        self.epoch = answer["epoch"]
        for removal in answer["removed"]:
            for key in [k for k in self.copy if k[0] == removal["txid"]]:
                del self.copy[key]
            self.removed.append(removal)
        for row in answer["rows"]:
            self.copy[(row["txid"], row["vout"])] = row
        self.since = answer["next"]
        return answer["more"]

    def follow(self):
        while self.step():
            pass


node = F.FakeNode()
rpc = Rpc(node.start())
client = Unconfirmed(rpc)
client.follow()
check("since 0 on an empty list: no rows, no removals, an epoch of 16 hex digits",
      client.copy == {} and len(client.epoch) == 16)
msg = node.post(b"waiting message", confirmations=0)
client.follow()
row = client.copy.get((msg, 0), {})
check("a waiting post: its row, unconfirmed, with its payer, fee and data",
      row.get("state") == "unconfirmed" and row.get("paid_by", {}).get("type") == "script"
      and row.get("data") == b"waiting message".hex() and "fee" in row
      and list(row)[:7] == ["txid", "vout", "sequence", "time", "state", "pegin", "truncated"], row)
first_block = node.mine()[0]
client.follow()
check("mined: it leaves the list as confirmed, with the block's hash",
      client.copy == {} and client.removed[-1] == {"txid": msg, "sequence": client.since,
                                                   "reason": "confirmed", "blockhash": first_block})
node.reorg(1)
client.follow()
back = client.copy.get((msg, 0), {})
check("its block replaced: the mempool takes it back, and it joins the list again, unconfirmed",
      back.get("state") == "unconfirmed" and back.get("sequence", 0) > row.get("sequence", 0))
second_block = node.mine()[0]
client.follow()
check("mined again: confirmed once more, with the new block's hash",
      client.copy == {} and client.removed[-1]["blockhash"] == second_block != first_block)
e1, e2 = rpc.fails("getmempoolopreturns", -1), rpc.fails("getmempoolopreturns", 0, 0)
e3 = rpc.fails("gettxopreturns", "abc")
check("argument errors of the list and of gettxopreturns: -8 with the document's texts",
      (e1.code, e1.message) == (-8, "since must be a whole number from 0 to 9007199254740991")
      and (e2.code, e2.message) == (-8, "count must be a whole number from 1 to 1000")
      and (e3.code, e3.message) == (-8, "txid must be 64 hex digits"))
answer = rpc.call("getmempoolopreturns", client.since + 50)
check("a since above the list's last change: resync, no change, next 0, more",
      answer["resync"] and answer["rows"] == [] and answer["next"] == 0 and answer["more"])
several = [node.post(b"page %d" % i, confirmations=0) for i in range(3)]
since, seen, steps = client.since, [], 0
while True:
    answer = rpc.call("getmempoolopreturns", since, 1, 0)
    steps += 1
    seen += [r["txid"] for r in answer["rows"]]
    since = answer["next"]
    if not answer["more"]:
        break
check("after a since above 0, count 1 pages the changes one transaction at a time (more, next), "
      "verbosity 0 without data", seen == several and steps == 3
      and all("data" not in r for r in rpc.call("getmempoolopreturns", 0, 1, 0)["rows"]))
whole = rpc.call("getmempoolopreturns", 0, 1)
check("since 0 answers the whole list whatever count says, more false, next the last change",
      len(whole["rows"]) == 3 and not whole["more"] and whole["next"] == since)
node.mine()
client.follow()
node.post(b"another", confirmations=0)
node.stop()
rpc = Rpc(node.start())
client.r = rpc
client.follow()
check("a restart: a new epoch; the client forgets its copy, reads from 0, and holds the list",
      client.resyncs == 1 and len(client.copy) == 1)
node.index_behind(1)
pending = node.post(b"confirming", confirmations=0)
held = node.mine()[0]
client.follow()
row = client.copy.get((pending, 0), {})
check("index_behind(1): a mined post stays, confirming, with its block's height and hash",
      row.get("state") == "confirming" and row.get("blockhash") == held
      and row.get("height") == rpc.call("getblockcount"))
node.index_behind(0)
client.follow()
check("... the index catches up: it leaves as confirmed", (pending, 0) not in client.copy
      and client.removed[-1]["reason"] == "confirmed")
cb = node.fund(KEY_A.script, 10 ** 8, coinbase=True)
node.mine(100)
spender = build([(cb[0], 0, KEY_A)], [(0, op_return(b"from a coinbase")),
                                      (99_990_000, KEY_A.script)])
rpc.call("sendrawtransaction", spender[0])
client.follow()
node.reorg(101)
client.follow()
check("a waiting post whose coin a reorganisation took away leaves as 'reorg'",
      client.removed[-1]["txid"] == spender[1] and client.removed[-1]["reason"] == "reorg"
      and spender[1] not in rpc.call("getrawmempool"))
node.stop()

# ============================================================ the chain's calls

section("The chain's calls; behind; pruned; an older node; mainnet")

node = F.FakeNode()
rpc = Rpc(node.start())
node.mine(5)
info = rpc.call("getblockchaininfo")
check("getblockchaininfo in Ferrite Core's shape (regtest, blocks = headers, mwebkernel)",
      info["chain"] == "regtest" and info["blocks"] == info["headers"] == 5
      and not info["initialblockdownload"] and info["pruned"] is False
      and "mwebkernel" in info["softforks"] and info["bestblockhash"] == rpc.call("getbestblockhash"))
node.behind(3)
info = rpc.call("getblockchaininfo")
check("behind(3): headers 3 ahead of blocks, initial block download, the height unchanged",
      info["blocks"] == 5 and info["headers"] == 8 and info["initialblockdownload"]
      and info["verificationprogress"] < 1)
node.mine()
info = rpc.call("getblockchaininfo")
check("... mining while behind: the network moves on, the node stays 3 behind",
      info["blocks"] == 6 and info["headers"] == 9)
node.behind(0)
info = rpc.call("getblockchaininfo")
check("behind(0): the node connects them and is synced", info["blocks"] == info["headers"] == 9
      and not info["initialblockdownload"])
net = rpc.call("getnetworkinfo")
check("getnetworkinfo: 3.3.0's version, subversion and protocol",
      net["version"] == 3030000 and net["subversion"] == "/FerriteCore:3.3.0/"
      and net["protocolversion"] == 70017)
check("estimatesmartfee on a quiet chain: no estimate, as Ferrite Core says it",
      rpc.call("estimatesmartfee", 6) == {"errors": ["Insufficient data or no feerate found"],
                                          "blocks": 0})
body = rpc.post({"id": 1, "method": "getmempoolinfo", "params": []}).text
check("getmempoolinfo's floor, written as FEC with 8 places: 0.00001000 (1 sat a byte)",
      '"minrelaytxfee":0.00001000' in body and '"mempoolminfee":0.00001000' in body)
paid = node.fund(KEY_A.script, 123_456_789)
block_hash = rpc.call("getbestblockhash")
e = rpc.fails("getrawtransaction", paid[0])
check("getrawtransaction of a confirmed transaction without its block: -5, no -txindex",
      e.code == -5 and e.message.startswith("No such mempool transaction. Use -txindex"))
got = rpc.call("getrawtransaction", paid[0], 1, block_hash)
check("... with its block's hash: found, 123456789 sat as 1.23456789",
      got["vout"][0]["value"] == 1.23456789 and got["confirmations"] == 1
      and '"value":1.23456789' in rpc.post({"id": 1, "method": "getrawtransaction",
                                           "params": [paid[0], True, block_hash]}).text)
raw_block = bytes.fromhex(rpc.call("getblock", block_hash, 0))
check("getblock verbosity 0: the block's bytes, whose header hashes to its hash",
      dsha(raw_block[:80])[::-1].hex() == block_hash)
e = rpc.fails("getblockhash", 99)
check("getblockhash above the tip: -8 Block height out of range",
      (e.code, e.message) == (-8, "Block height out of range"))
address_a = F.script_to_address(KEY_A.script, "regtest")
by_address = node.fund(F.script_to_address(KEY_C.script, "regtest"), 4321)
check("the hands take an address where they take a script",
      rpc.call("gettxout", by_address[0], 0)["scriptPubKey"]["hex"] == KEY_C.script.hex())
made = rpc.call("generatetoaddress", 2, address_a)
scan = rpc.call("scantxoutset", "start", ["addr(%s)" % address_a])
check("generatetoaddress mines to an address; its coinbases are A's coins",
      len(made) == 2 and sum(1 for u in scan["unspents"] if u["amount"] == 100.0) == 2)
e = rpc.fails("generatetoaddress", 1, "not-an-address")
check("generatetoaddress to no address: -5 Error: Invalid address",
      (e.code, e.message) == (-5, "Error: Invalid address"))
sent = pay((paid[0], 0, 123_456_789), KEY_A, [(100_000_000, KEY_C.script)])
rpc.call("sendrawtransaction", sent[0])
seqd = rpc.call("getrawmempool", False, True)
e = rpc.fails("getrawmempool", True, True)
check("getrawmempool with mempool_sequence: txids and the sequence; verbose with it: -8",
      seqd["txids"] == [sent[1]] and isinstance(seqd["mempool_sequence"], int)
      and (e.code, e.message) == (-8, "Verbose results cannot contain mempool sequence values."))
check("gettxout of a coin a waiting transaction spends: null (include_mempool); without the "
      "mempool it is there", rpc.call("gettxout", paid[0], 0) is None
      and rpc.call("gettxout", paid[0], 0, False)["value"] == 1.23456789)
full = rpc.call("getblock", block_hash, 2)
named = rpc.post({"id": 1, "method": "getblock", "params": {"blockhash": block_hash, "verbose": 1}})
check("getblock verbosity 2: each transaction in getrawtransaction's shape with its hex; the "
      "old name 'verbose' is taken", full["tx"][1]["txid"] == paid[0]
      and dsha(bytes.fromhex(full["tx"][1]["hex"]))[::-1].hex() == paid[0]
      and full["tx"][1]["vout"][0]["scriptPubKey"]["type"] == "pubkeyhash"
      and named.json()["result"]["tx"][1] == paid[0])
check("scantxoutset status and abort with no scan running: null and false; another action: "
      "-8 Invalid command", rpc.call("scantxoutset", "status") is None
      and rpc.call("scantxoutset", "abort") is False
      and (rpc.fails("scantxoutset", "go") or RpcFail(0, "", 0)).message == "Invalid command")
node.slow("scantxoutset", 2.0)
import threading  # noqa: E402
first = {}
runner = threading.Thread(target=lambda: first.update(
    rpc.call("scantxoutset", "start", ["addr(%s)" % address_a], timeout=10)))
runner.start()
for _ in range(500):                         # until the first scan holds the slot
    if node._scan_slot.locked():
        break
    time.sleep(0.01)
second = rpc.fails("scantxoutset", "start", ["addr(%s)" % address_a])
progress = rpc.call("scantxoutset", "status")
aborted = rpc.call("scantxoutset", "abort")
runner.join()
node.slow("scantxoutset", 0)
check("one scan at a time: a second start while one runs gets -8 'Scan already in progress, "
      "use action \"abort\" or \"status\"'; status gives its progress; abort ends it unsuccessful",
      second is not None and (second.code, second.message) == (
          -8, 'Scan already in progress, use action "abort" or "status"')
      and progress == {"progress": 0} and aborted is True and first.get("success") is False)
node.stop()

old = F.FakeNode(version=4000000, protocolversion=70016, softforks=())
ro = Rpc(old.start())
net, chain = ro.call("getnetworkinfo"), ro.call("getblockchaininfo")
check("an older node as constructed: version 4.0.0, protocol 70016, no mwebkernel",
      net["subversion"] == "/FerriteCore:4.0.0/" and net["protocolversion"] == 70016
      and chain["softforks"] == {})
old.stop()

pruned = F.FakeNode(pruned=True)
rp = Rpc(pruned.start())
early = pruned.post(b"early words")
early_block = rp.call("getbestblockhash")
pruned.mine(300)
info = rp.call("getblockchaininfo")
e = rp.fails("getblock", early_block)
e2 = rp.fails("getrawtransaction", early, False, early_block)
kept = rp.call("listopreturns", "asc", "", 10)
check("pruned: getblockchaininfo says so with its pruneheight; an old block's data is gone "
      "(-1 Block not available (pruned data)); the index keeps its rows",
      info["pruned"] and info["pruneheight"] == info["blocks"] - 287 == 14 and info["automatic_pruning"]
      and (e.code, e.message) == (-1, "Block not available (pruned data)")
      and (e2.code, e2.message) == (-1, "Block not available")
      and [r["txid"] for r in kept["rows"]] == [early]
      and rp.call("getopreturninfo")["pruned"] and "NETWORK" not in rp.call(
          "getnetworkinfo")["localservicesnames"])
pruned.stop()

main = F.FakeNode(network="main")
rm = Rpc(main.start())
address_main = F.script_to_address(KEY_A.script, "main")
main.fund(KEY_A.script, 777)
check("network main: chain main, F addresses (prefix 36) scanned, generatetoaddress finds no "
      "block (no proof of work here)",
      rm.call("getblockchaininfo")["chain"] == "main" and address_main.startswith("F")
      and rm.call("scantxoutset", "start", ["addr(%s)" % address_main])["total_amount"] == 0.00000777
      and rm.call("generatetoaddress", 1, address_main) == [])
main.stop()

passed = sum(1 for _n, c in RESULTS if c)
print(f"\n  {passed}/{len(RESULTS)} passed")
sys.exit(0 if passed == len(RESULTS) else 1)
