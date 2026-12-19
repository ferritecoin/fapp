#!/usr/bin/env python3
"""A stand-in for Ferrite Core, for the client's and the relay's tests (23.0).

It answers JSON-RPC as Ferrite Core 3.3.0 does, with the six calls of the
OP_RETURN index of Ferrite Core 4.0 (`doc/opreturn-index.md`), over an
in-memory chain that the test moves with its own hands. Every transaction
it is sent is read and checked by a parser and a verifier of its own:
nothing here comes from the app's main.py, so the two check each other.

Writing a test with it
----------------------

    from fake_node import FakeNode

    node = FakeNode()                  # regtest, the index on, user "user", password "pass"
    url = node.start()                 # "http://127.0.0.1:<a free port>/"
    node.mine(101)                     # 101 blocks: the first coinbase may now be spent
    txid, vout = node.fund(script, 50_000)   # a coin of 50,000 sat for `script`, 1 confirmation
    # ... the code under test talks JSON-RPC 1.0 to `url` (basic auth) ...
    node.mine()                        # one block: what waits in the mempool is confirmed
    assert any(m == "sendrawtransaction" for m, _p in node.calls)
    node.stop()

Amounts are whole satoshi in Python; over RPC they are FEC with 8 places,
as Ferrite Core writes them. A `script` is bytes, hex, or an address of the
node's network. Blocks are made at once, with no proof of work; hashes are
SHA-256d of a header of the stand-in's own making. The constructor takes
CONTRACT.md's arguments: `auth` is a (user, password) pair or None, and
`cookie_dir` makes start() write `<cookie_dir>/.cookie` as Ferrite Core
does (`__cookie__:` and 64 hex digits, new at each start, removed at
stop); both are taken when both are given. `whitelist` (and refuse())
apply to every user. Each answer closes its connection.

The hands (Python calls, not RPC)
---------------------------------

  mine(n=1, to_script=None) -> [block hashes]
      Mines n blocks with everything in the mempool. The coinbase pays the
      subsidy and the fees to `to_script` (default: a stranger's P2PKH).
  fund(script, sat, coinbase=False, confirmations=1) -> (txid, vout)
      A coin for `script` from outside: a transaction from a stranger (its
      input spends a coin the stand-in invents, outside its coin set), or
      with coinbase=True a block whose coinbase pays it. The coin's block
      holds nothing else; confirmations=0 leaves the transaction waiting.
  post(data, paid_by_script=None, confirmations=1) -> txid
      An OP_RETURN of `data` (bytes, or text as UTF-8; one push, shortest
      form) from outside, paid by a coin of `paid_by_script` (default: the
      stranger); no change. Any size: a miner took it, so the datacarrier
      limit does not apply.
  reorg(depth)
      The newest `depth` blocks are replaced by as many others (a coinbase
      each, nothing else): their transactions go back to the mempool where
      they are still valid, as Ferrite Core does. The height stays.
  behind(blocks)
      The node knows `blocks` more headers than blocks: the network mined
      that many more blocks, which the node has not connected
      (getblockchaininfo: headers ahead of blocks, initialblockdownload).
      Its own height does not change. behind(0) catches up: it connects
      them. While behind, mine(), fund() and post() extend the network's
      chain and the node stays that many blocks behind.
  refuse(method)
      As -rpcwhitelist: that method answers HTTP 403, alone or in a batch.
  slow(method, seconds)
      Each call of that method waits `seconds` first (0: no wait). For
      scantxoutset only "start" waits, holding Ferrite Core's one scan at a
      time: another start meanwhile gets -8, "status" and "abort" answer.
  calls
      Every (method, params) it was sent, after authentication.

Beyond CONTRACT.md: index_behind(blocks) (the index has not recorded the
node's newest blocks yet: `waiting` "pending", "confirming" in the list,
gettxopreturns' second message); the attributes url, cookie_path,
stranger_script and coinbase_maturity; FakeNode.encode_cursor. stop() and
start() again are a restart: a new cookie, a new epoch of the list.

What it checks (testmempoolaccept, sendrawtransaction)
------------------------------------------------------

In Ferrite Core's order and words: the decode (-22); the transaction's
form; standardness (version, sizes, push-only scriptSigs, standard
outputs, dust at 30,000 sat a kB, one OP_RETURN of at most `datacarrier`
bytes of script); final; already in the mempool; conflicts with the
mempool (no replacement, as Ferrite's default); missing or spent inputs
(-25); coinbase maturity; value in and out; the fee floor of 1 sat a byte;
chains of at most 25 unconfirmed; then each P2PKH input's script and
signature (legacy signature hash of every hash type, strict DER, low S,
NULLFAIL, minimal pushes, a clean stack), reported as Ferrite Core reports
them ("mandatory-script-verify-flag-failed (...)" or
"non-mandatory-script-verify-flag (...)"). -26 for a refusal, -25 for
missing inputs and a fee above maxfeerate, -27 for a transaction already in
the chain.

What it does not imitate
------------------------

Proof of work, peers, MWEB (a transaction with MWEB data does not decode),
a txindex (getrawtransaction finds a confirmed transaction only with its
block's hash, as Ferrite Core without -txindex), fee estimation (always
"Insufficient data"), replacement, mempool expiry and size limits, the
index's gaps, backfill and failures, a payer that is looked up later (rows
are final at once), HTTP keep-alive. Spends of anything but P2PKH are
refused with the stand-in's own reason ("stand-in-checks-p2pkh-only"). A
coinbase can be spent after 100 blocks (4.0's coinbasematurity and the
app's rule; 3.3.0 allows 10: set `coinbase_maturity`). RPC help texts are
their first line only. scantxoutset reads addr() and raw() descriptors.

Shapes come from Ferrite Core 3.3.0 (src/rpc/blockchain.cpp,
rawtransaction.cpp, mining.cpp, net.cpp, server.cpp, request.cpp,
src/httprpc.cpp, src/validation.cpp, src/policy/policy.cpp,
src/script/interpreter.cpp) and from the 4.0 branch's src/rpc/opreturn.cpp,
src/opreturn/script.h and cursor.h; each place names its file.
"""
import base64
import hashlib
import hmac
import http.server
import json
import os
import secrets
import struct
import threading
import time
from decimal import Decimal, InvalidOperation

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

__all__ = ["FakeNode", "RpcError", "Amount", "opreturn_facts", "parse_tx",
           "address_to_script", "script_to_address", "descriptor_checksum",
           "ripemd160"]

# ---- constants (src/amount.h, src/policy/policy.h, src/validation.h) ----

COIN = 100_000_000
MAX_MONEY = 60_221_400 * COIN              # amount.h
DUST_RELAY_FEE = 30_000                     # sat a kB, policy.h
MIN_RELAY_FEE = 1_000                       # sat a kB: 1 sat a byte, validation.h
MAX_RAW_FEE_RATE = 1_000 * COIN             # sat a kB, node/transaction.h
MAX_STANDARD_TX_WEIGHT = 400_000
MIN_STANDARD_TX_NONWITNESS_SIZE = 82
MAX_STANDARD_SIGOPS_COST = 80_000 // 5
ANCESTOR_LIMIT = DESCENDANT_LIMIT = 25
ANCESTOR_SIZE_LIMIT = DESCENDANT_SIZE_LIMIT = 101_000
EXTRA_DESCENDANT_TX_SIZE_LIMIT = 10_000
MIN_BLOCKS_TO_KEEP = 288                    # a pruned node keeps these
MAX_SCRIPT_SIZE = 10_000
MAX_ELEMENT_SIZE = 520
MAX_STACK_SIZE = 1_000
SEQUENCE_FINAL = 0xFFFFFFFF
LOCKTIME_THRESHOLD = 500_000_000
MEMPOOL_HEIGHT = 0x7FFFFFFF
BLOCK_BITS = 0x207FFFFF                     # regtest's: work 2 a block
BLOCK_VERSION = 0x20000000
GENESIS_TIME = 1796083200
SECP_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141

# The index's limits (4.0's src/rpc/opreturn.h and opreturn/cursor.h).
MAX_COUNT = 1000
MAX_HEIGHT_ARG = 2147483647
MAX_SINCE = 9007199254740991
MAX_MAXSCAN = 1_000_000
MAX_ANSWER_BYTES = 1_048_576
MAX_ANSWER_REMOVALS = 1000
MAX_NEEDLE_SIZE = 256
MAX_DATA_SIZE_ARG = 1_000_000
SEARCHED_SCRIPT_BYTES = 65_536
LIST_SCRIPT_HEAD = 4096
REMEMBERED_REMOVALS = 4096
MINED_AFTER = 30                            # seconds before "mined"
CURSOR_ROW_ASC_DONE = 0xFFFFFFFF
CURSOR_ROW_DESC_DONE = 0

NETWORKS = {
    # chainparams.cpp and chainparamsbase.cpp; P2SH addresses are written
    # with the second prefix (key_io.cpp's DestinationEncoder).
    "main": {"p2pkh": 36, "p2sh": 5, "p2sh2": 35, "hrp": "fec",
             "mweb_hrp": "fecmweb", "halving": 301107},
    "test": {"p2pkh": 111, "p2sh": 196, "p2sh2": 35, "hrp": "tfec",
             "mweb_hrp": "tfecmweb", "halving": 301107},
    "regtest": {"p2pkh": 111, "p2sh": 196, "p2sh2": 58, "hrp": "rfec",
                "mweb_hrp": "tmweb", "halving": 150},
}


# ---- hashes ----

def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def hash256(data: bytes) -> bytes:
    return sha256(sha256(data))


_RMD_RL = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
           7, 4, 13, 1, 10, 6, 15, 3, 12, 0, 9, 5, 2, 14, 11, 8,
           3, 10, 14, 4, 9, 15, 8, 1, 2, 7, 0, 6, 13, 11, 5, 12,
           1, 9, 11, 10, 0, 8, 12, 4, 13, 3, 7, 15, 14, 5, 6, 2,
           4, 0, 5, 9, 7, 12, 2, 10, 14, 1, 3, 8, 11, 6, 15, 13]
_RMD_RR = [5, 14, 7, 0, 9, 2, 11, 4, 13, 6, 15, 8, 1, 10, 3, 12,
           6, 11, 3, 7, 0, 13, 5, 10, 14, 15, 8, 12, 4, 9, 1, 2,
           15, 5, 1, 3, 7, 14, 6, 9, 11, 8, 12, 2, 10, 0, 4, 13,
           8, 6, 4, 1, 3, 11, 15, 0, 5, 12, 2, 13, 9, 7, 10, 14,
           12, 15, 10, 4, 1, 5, 8, 7, 6, 2, 13, 14, 0, 3, 9, 11]
_RMD_SL = [11, 14, 15, 12, 5, 8, 7, 9, 11, 13, 14, 15, 6, 7, 9, 8,
           7, 6, 8, 13, 11, 9, 7, 15, 7, 12, 15, 9, 11, 7, 13, 12,
           11, 13, 6, 7, 14, 9, 13, 15, 14, 8, 13, 6, 5, 12, 7, 5,
           11, 12, 14, 15, 14, 15, 9, 8, 9, 14, 5, 6, 8, 6, 5, 12,
           9, 15, 5, 11, 6, 8, 13, 12, 5, 12, 13, 14, 11, 8, 5, 6]
_RMD_SR = [8, 9, 9, 11, 13, 15, 15, 5, 7, 7, 8, 11, 14, 14, 12, 6,
           9, 13, 15, 7, 12, 8, 9, 11, 7, 7, 12, 7, 6, 15, 13, 11,
           9, 7, 15, 11, 8, 6, 6, 14, 12, 13, 5, 14, 13, 13, 7, 5,
           15, 5, 8, 11, 14, 14, 6, 14, 6, 9, 12, 9, 12, 5, 15, 8,
           8, 5, 12, 9, 12, 5, 14, 6, 8, 13, 6, 5, 15, 13, 11, 11]
_RMD_KL = [0x00000000, 0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC, 0xA953FD4E]
_RMD_KR = [0x50A28BE6, 0x5C4DD124, 0x6D703EF3, 0x7A6D76E9, 0x00000000]


def _ripemd160_py(data: bytes) -> bytes:
    """RIPEMD-160 in Python, for a Python whose OpenSSL lacks it."""
    mask = 0xFFFFFFFF

    def rol(x, n):
        return ((x << n) | (x >> (32 - n))) & mask

    def f(j, x, y, z):
        if j < 16:
            return x ^ y ^ z
        if j < 32:
            return (x & y) | (~x & z) & mask
        if j < 48:
            return ((x | (~y & mask)) ^ z) & mask
        if j < 64:
            return (x & z) | (y & (~z & mask))
        return (x ^ (y | (~z & mask))) & mask

    msg = data + b"\x80" + b"\x00" * ((55 - len(data)) % 64) \
        + struct.pack("<Q", (8 * len(data)) & 0xFFFFFFFFFFFFFFFF)
    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    for start in range(0, len(msg), 64):
        x = struct.unpack("<16I", msg[start:start + 64])
        al, bl, cl, dl, el = h
        ar, br, cr, dr, er = h
        for j in range(80):
            r = j // 16
            t = (rol((al + f(j, bl, cl, dl) + x[_RMD_RL[j]] + _RMD_KL[r])
                     & mask, _RMD_SL[j]) + el) & mask
            al, el, dl, cl, bl = el, dl, rol(cl, 10), bl, t
            t = (rol((ar + f(79 - j, br, cr, dr) + x[_RMD_RR[j]]
                      + _RMD_KR[r]) & mask, _RMD_SR[j]) + er) & mask
            ar, er, dr, cr, br = er, dr, rol(cr, 10), br, t
        t = (h[1] + cl + dr) & mask
        h[1] = (h[2] + dl + er) & mask
        h[2] = (h[3] + el + ar) & mask
        h[3] = (h[4] + al + br) & mask
        h[4] = (h[0] + bl + cr) & mask
        h[0] = t
    return struct.pack("<5I", *h)


def ripemd160(data: bytes) -> bytes:
    try:
        return hashlib.new("ripemd160", data).digest()
    except ValueError:                       # OpenSSL 3 without the legacy provider
        return _ripemd160_py(data)


def hash160(data: bytes) -> bytes:
    return ripemd160(sha256(data))


def _rev_hex(h: bytes) -> str:
    """A hash as RPC prints it (uint256::GetHex: the bytes reversed)."""
    return h[::-1].hex()


def _hex_rev(s: str) -> bytes:
    return bytes.fromhex(s)[::-1]


# ---- reading and writing bytes (src/serialize.h) ----

class _Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise ValueError("end of data")
        out = self.data[self.pos:self.pos + n]
        self.pos += n
        return out

    def unpack(self, fmt: str):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def compact(self) -> int:
        """ReadCompactSize: canonical only, at most 0x02000000."""
        first = self.unpack("<B")
        if first < 253:
            n = first
        elif first == 253:
            n = self.unpack("<H")
            if n < 253:
                raise ValueError("non-canonical ReadCompactSize()")
        elif first == 254:
            n = self.unpack("<I")
            if n < 0x10000:
                raise ValueError("non-canonical ReadCompactSize()")
        else:
            n = self.unpack("<Q")
            if n < 0x100000000:
                raise ValueError("non-canonical ReadCompactSize()")
        if n > 0x02000000:
            raise ValueError("ReadCompactSize(): size too large")
        return n

    def var_bytes(self) -> bytes:
        return self.take(self.compact())


def compact_size(n: int) -> bytes:
    if n < 253:
        return bytes([n])
    if n <= 0xFFFF:
        return b"\xfd" + struct.pack("<H", n)
    if n <= 0xFFFFFFFF:
        return b"\xfe" + struct.pack("<I", n)
    return b"\xff" + struct.pack("<Q", n)


# ---- scripts (src/script/script.h, script.cpp, standard.cpp) ----

OP_0, OP_PUSHDATA1, OP_PUSHDATA2, OP_PUSHDATA4 = 0x00, 0x4C, 0x4D, 0x4E
OP_1NEGATE, OP_RESERVED, OP_1, OP_16 = 0x4F, 0x50, 0x51, 0x60
OP_RETURN, OP_DUP, OP_EQUAL, OP_EQUALVERIFY = 0x6A, 0x76, 0x87, 0x88
OP_HASH160, OP_CODESEPARATOR, OP_CHECKSIG = 0xA9, 0xAB, 0xAC
OP_CHECKSIGVERIFY, OP_CHECKMULTISIG, OP_CHECKMULTISIGVERIFY = 0xAD, 0xAE, 0xAF
OP_NOP10 = 0xB9

_OP_NAMES = {0x61: "OP_NOP", 0x62: "OP_VER", 0x63: "OP_IF", 0x64: "OP_NOTIF",
             0x65: "OP_VERIF", 0x66: "OP_VERNOTIF", 0x67: "OP_ELSE",
             0x68: "OP_ENDIF", 0x69: "OP_VERIFY", 0x6A: "OP_RETURN",
             0x6B: "OP_TOALTSTACK", 0x6C: "OP_FROMALTSTACK", 0x6D: "OP_2DROP",
             0x6E: "OP_2DUP", 0x6F: "OP_3DUP", 0x70: "OP_2OVER",
             0x71: "OP_2ROT", 0x72: "OP_2SWAP", 0x73: "OP_IFDUP",
             0x74: "OP_DEPTH", 0x75: "OP_DROP", 0x76: "OP_DUP", 0x77: "OP_NIP",
             0x78: "OP_OVER", 0x79: "OP_PICK", 0x7A: "OP_ROLL", 0x7B: "OP_ROT",
             0x7C: "OP_SWAP", 0x7D: "OP_TUCK", 0x7E: "OP_CAT",
             0x7F: "OP_SUBSTR", 0x80: "OP_LEFT", 0x81: "OP_RIGHT",
             0x82: "OP_SIZE", 0x83: "OP_INVERT", 0x84: "OP_AND", 0x85: "OP_OR",
             0x86: "OP_XOR", 0x87: "OP_EQUAL", 0x88: "OP_EQUALVERIFY",
             0x89: "OP_RESERVED1", 0x8A: "OP_RESERVED2", 0x8B: "OP_1ADD",
             0x8C: "OP_1SUB", 0x8D: "OP_2MUL", 0x8E: "OP_2DIV",
             0x8F: "OP_NEGATE", 0x90: "OP_ABS", 0x91: "OP_NOT",
             0x92: "OP_0NOTEQUAL", 0x93: "OP_ADD", 0x94: "OP_SUB",
             0x95: "OP_MUL", 0x96: "OP_DIV", 0x97: "OP_MOD", 0x98: "OP_LSHIFT",
             0x99: "OP_RSHIFT", 0x9A: "OP_BOOLAND", 0x9B: "OP_BOOLOR",
             0x9C: "OP_NUMEQUAL", 0x9D: "OP_NUMEQUALVERIFY",
             0x9E: "OP_NUMNOTEQUAL", 0x9F: "OP_LESSTHAN",
             0xA0: "OP_GREATERTHAN", 0xA1: "OP_LESSTHANOREQUAL",
             0xA2: "OP_GREATERTHANOREQUAL", 0xA3: "OP_MIN", 0xA4: "OP_MAX",
             0xA5: "OP_WITHIN", 0xA6: "OP_RIPEMD160", 0xA7: "OP_SHA1",
             0xA8: "OP_SHA256", 0xA9: "OP_HASH160", 0xAA: "OP_HASH256",
             0xAB: "OP_CODESEPARATOR", 0xAC: "OP_CHECKSIG",
             0xAD: "OP_CHECKSIGVERIFY", 0xAE: "OP_CHECKMULTISIG",
             0xAF: "OP_CHECKMULTISIGVERIFY", 0xB0: "OP_NOP1",
             0xB1: "OP_CHECKLOCKTIMEVERIFY", 0xB2: "OP_CHECKSEQUENCEVERIFY",
             0xB3: "OP_NOP4", 0xB4: "OP_NOP5", 0xB5: "OP_NOP6",
             0xB6: "OP_NOP7", 0xB7: "OP_NOP8", 0xB8: "OP_NOP9",
             0xB9: "OP_NOP10", 0xBA: "OP_CHECKSIGADD",
             0xFF: "OP_INVALIDOPCODE"}
_DISABLED = {0x7E, 0x7F, 0x80, 0x81, 0x83, 0x84, 0x85, 0x86, 0x8D, 0x8E,
             0x95, 0x96, 0x97, 0x98, 0x99}


def get_op(script: bytes, pc: int):
    """(opcode, pushed bytes, next position), or None when a push runs past
    the end (GetScriptOp)."""
    if pc >= len(script):
        return None
    op = script[pc]
    pc += 1
    data = b""
    if op <= OP_PUSHDATA4:
        if op < OP_PUSHDATA1:
            size = op
        else:
            width = {OP_PUSHDATA1: 1, OP_PUSHDATA2: 2, OP_PUSHDATA4: 4}[op]
            if len(script) - pc < width:
                return None
            size = int.from_bytes(script[pc:pc + width], "little")
            pc += width
        if len(script) - pc < size:
            return None
        data = script[pc:pc + size]
        pc += size
    return op, data, pc


def _ops(script: bytes):
    """Every (opcode, data); stops at the first push that runs past the end."""
    pc = 0
    while pc < len(script):
        got = get_op(script, pc)
        if got is None:
            return
        op, data, pc = got
        yield op, data


def push_bytes(data: bytes) -> bytes:
    """`CScript() << data`: the shortest push of these bytes."""
    n = len(data)
    if n < OP_PUSHDATA1:
        return bytes([n]) + data
    if n <= 0xFF:
        return bytes([OP_PUSHDATA1, n]) + data
    if n <= 0xFFFF:
        return bytes([OP_PUSHDATA2]) + struct.pack("<H", n) + data
    return bytes([OP_PUSHDATA4]) + struct.pack("<I", n) + data


def script_num(n: int) -> bytes:
    """CScriptNum::serialize."""
    if n == 0:
        return b""
    neg, n = n < 0, abs(n)
    out = bytearray()
    while n:
        out.append(n & 0xFF)
        n >>= 8
    if out[-1] & 0x80:
        out.append(0x80 if neg else 0)
    elif neg:
        out[-1] |= 0x80
    return bytes(out)


def push_int(n: int) -> bytes:
    """`CScript() << int64`."""
    if n == 0:
        return bytes([OP_0])
    if n == -1 or 1 <= n <= 16:
        return bytes([n + 0x50])
    return push_bytes(script_num(n))


def _script_num_value(data: bytes) -> int:
    """CScriptNum(data, false).getint(), as ScriptToAsmStr reads small pushes."""
    if not data:
        return 0
    value = int.from_bytes(data, "little")
    if data[-1] & 0x80:
        value = -(value & ~(0x80 << (8 * (len(data) - 1))))
    return max(-0x80000000, min(0x7FFFFFFF, value))


def is_push_only(script: bytes, start: int = 0) -> bool:
    pc = start
    while pc < len(script):
        got = get_op(script, pc)
        if got is None or got[0] > OP_16:
            return False
        pc = got[2]
    return True


def has_valid_ops(script: bytes) -> bool:
    pc = 0
    while pc < len(script):
        got = get_op(script, pc)
        if got is None or got[0] > OP_NOP10 or len(got[1]) > MAX_ELEMENT_SIZE:
            return False
        pc = got[2]
    return True


def is_unspendable(script: bytes) -> bool:
    return (len(script) > 0 and script[0] == OP_RETURN) or len(script) > MAX_SCRIPT_SIZE


def witness_program(script: bytes):
    """(version, program) of a witness program (CScript::IsWitnessProgram)."""
    if not 4 <= len(script) <= 42:
        return None
    if script[0] != OP_0 and not OP_1 <= script[0] <= OP_16:
        return None
    if script[1] + 2 != len(script):
        return None
    return (0 if script[0] == OP_0 else script[0] - 0x50), script[2:]


def _pubkey_len(pub: bytes) -> int:
    """CPubKey::GetLen of the first byte: 33, 65 or 0."""
    if not pub:
        return 0
    if pub[0] in (2, 3):
        return 33
    if pub[0] in (4, 6, 7):
        return 65
    return 0


def solver(script: bytes):
    """(type name, solutions) as Solver and GetTxnOutputType name them."""
    if len(script) == 23 and script[0] == OP_HASH160 and script[1] == 20 \
            and script[22] == OP_EQUAL:
        return "scripthash", [script[2:22]]
    wp = witness_program(script)
    if wp is not None:
        version, program = wp
        if version == 0 and len(program) == 20:
            return "witness_v0_keyhash", [program]
        if version == 0 and len(program) == 32:
            return "witness_v0_scripthash", [program]
        if version == 1 and len(program) == 32:
            return "witness_v1_taproot", [bytes([version]), program]
        if version == 9 and len(program) == 32:
            return "witness_mweb_pegin", [program]
        if version == 8 and len(program) == 32:
            return "witness_mweb_hogaddr", [program]
        if version != 0:
            return "witness_unknown", [bytes([version]), program]
        return "nonstandard", []
    if len(script) >= 1 and script[0] == OP_RETURN and is_push_only(script, 1):
        return "nulldata", []
    for size in (65, 33):
        if len(script) == size + 2 and script[0] == size and script[-1] == OP_CHECKSIG:
            key = script[1:-1]
            if _pubkey_len(key) == size:
                return "pubkey", [key]
    if len(script) == 25 and script[:3] == b"\x76\xa9\x14" and script[23:] == b"\x88\xac":
        return "pubkeyhash", [script[3:23]]
    multi = _match_multisig(script)
    if multi is not None:
        required, keys = multi
        return "multisig", [bytes([required])] + keys + [bytes([len(keys)])]
    return "nonstandard", []


def _match_multisig(script: bytes):
    if not script or script[-1] != OP_CHECKMULTISIG:
        return None
    got = get_op(script, 0)
    if got is None or not OP_1 <= got[0] <= OP_16:
        return None
    required, pc, keys = got[0] - 0x50, got[2], []
    op = None
    while True:
        got = get_op(script, pc)
        if got is None:
            return None
        op, data, pc = got
        if data and _pubkey_len(data) == len(data) and op <= OP_PUSHDATA4:
            keys.append(data)
            continue
        break
    if not OP_1 <= op <= OP_16 or len(keys) != op - 0x50 or len(keys) < required:
        return None
    return (required, keys) if pc + 1 == len(script) else None


def sigop_count(script: bytes, accurate: bool) -> int:
    """CScript::GetSigOpCount(fAccurate)."""
    n, last = 0, 0xFF
    for op, _data in _ops(script):
        if op in (OP_CHECKSIG, OP_CHECKSIGVERIFY):
            n += 1
        elif op in (OP_CHECKMULTISIG, OP_CHECKMULTISIGVERIFY):
            n += (last - 0x50) if accurate and OP_1 <= last <= OP_16 else 20
        last = op
    return n


def script_to_asm(script: bytes, sighash_decode: bool = False) -> str:
    """ScriptToAsmStr (src/core_write.cpp)."""
    parts, pc = [], 0
    names = {1: "ALL", 0x81: "ALL|ANYONECANPAY", 2: "NONE",
             0x82: "NONE|ANYONECANPAY", 3: "SINGLE", 0x83: "SINGLE|ANYONECANPAY"}
    while pc < len(script):
        got = get_op(script, pc)
        if got is None:
            parts.append("[error]")
            break
        op, data, pc = got
        if op <= OP_PUSHDATA4:
            if len(data) <= 4:
                parts.append(str(_script_num_value(data)))
            elif sighash_decode and not is_unspendable(script) \
                    and is_valid_signature_encoding(data) and data[-1] in names:
                parts.append(data[:-1].hex() + "[" + names[data[-1]] + "]")
            else:
                parts.append(data.hex())
        elif op == OP_1NEGATE:
            parts.append("-1")
        elif op == OP_RESERVED:
            parts.append("OP_RESERVED")
        elif OP_1 <= op <= OP_16:
            parts.append(str(op - 0x50))
        else:
            parts.append(_OP_NAMES.get(op, "OP_UNKNOWN"))
    return " ".join(parts)


# ---- addresses (src/base58.cpp, bech32.cpp, key_io.cpp) ----

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58check_encode(payload: bytes) -> str:
    data = payload + hash256(payload)[:4]
    n = int.from_bytes(data, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + out


def b58check_decode(text: str, max_len: int):
    if not text or any(c not in _B58 for c in text):
        return None
    n = 0
    for c in text:
        n = n * 58 + _B58.index(c)
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    data = b"\0" * (len(text) - len(text.lstrip("1"))) + body
    if len(data) < 4 or len(data) - 4 > max_len:
        return None
    payload, check = data[:-4], data[-4:]
    return payload if hash256(payload)[:4] == check else None


_BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_BECH32M_CONST = 0x2BC830A3


def _bech32_polymod(values) -> int:
    gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for v in values:
        top = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ v
        for i in range(5):
            if (top >> i) & 1:
                chk ^= gen[i]
    return chk


def _hrp_expand(hrp: str):
    return [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]


def bech32_encode(hrp: str, data, m: bool) -> str:
    const = _BECH32M_CONST if m else 1
    poly = _bech32_polymod(_hrp_expand(hrp) + list(data) + [0] * 6) ^ const
    check = [(poly >> 5 * (5 - i)) & 31 for i in range(6)]
    return hrp + "1" + "".join(_BECH32[d] for d in list(data) + check)


def bech32_decode(text: str, limit: int = 90):
    """(hrp, data, "bech32" or "bech32m"), or None (bech32::Decode)."""
    if len(text) > limit or any(ord(c) < 33 or ord(c) > 126 for c in text):
        return None
    if text.lower() != text and text.upper() != text:
        return None
    text = text.lower()
    pos = text.rfind("1")
    if pos < 1 or pos + 7 > len(text):
        return None
    if any(c not in _BECH32 for c in text[pos + 1:]):
        return None
    hrp, data = text[:pos], [_BECH32.index(c) for c in text[pos + 1:]]
    check = _bech32_polymod(_hrp_expand(hrp) + data)
    kind = "bech32" if check == 1 else "bech32m" if check == _BECH32M_CONST else None
    return (hrp, data[:-6], kind) if kind else None


def convert_bits(data, frombits: int, tobits: int, pad: bool):
    acc = bits = 0
    out, maxv = [], (1 << tobits) - 1
    for value in data:
        acc = (acc << frombits) | value
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            out.append((acc >> bits) & maxv)
    if pad:
        if bits:
            out.append((acc << (tobits - bits)) & maxv)
    elif bits >= frombits or (acc << (tobits - bits)) & maxv:
        return None
    return out


def decode_address(text: str, network: str):
    """("script", bytes), ("mweb", None) or None, as DecodeDestination."""
    params = NETWORKS[network]
    payload = b58check_decode(text, 21)
    if payload is not None and len(payload) == 21:
        if payload[0] == params["p2pkh"]:
            return "script", b"\x76\xa9\x14" + payload[1:] + b"\x88\xac"
        if payload[0] in (params["p2sh"], params["p2sh2"]):
            return "script", b"\xa9\x14" + payload[1:] + b"\x87"
    dec = bech32_decode(text)
    if dec and dec[0] == params["hrp"] and dec[1]:
        _hrp, data, kind = dec
        version = data[0]
        if (version == 0) != (kind == "bech32"):
            return None
        program = convert_bits(data[1:], 5, 8, False)
        if program is None:
            return None
        program = bytes(program)
        if version == 0 and len(program) not in (20, 32):
            return None
        if version > 16 or not 2 <= len(program) <= 40:
            return None
        op = OP_0 if version == 0 else 0x50 + version
        return "script", bytes([op, len(program)]) + program
    dec = bech32_decode(text, limit=10_000)
    if dec and dec[2] == "bech32" and dec[0] == params["mweb_hrp"]:
        body = convert_bits(dec[1][1:], 5, 8, False)
        if body is not None and len(body) == 66:
            return "mweb", None
    return None


def address_to_script(text: str, network: str = "regtest"):
    got = decode_address(text, network)
    return got[1] if got and got[0] == "script" else None


def script_to_address(script: bytes, network: str = "regtest"):
    """The address of a script (ExtractDestination + EncodeDestination), or
    None. A pay-to-public-key script has the address of its key's hash."""
    params = NETWORKS[network]
    kind, sol = solver(script)
    if kind == "pubkey":
        return b58check_encode(bytes([params["p2pkh"]]) + hash160(sol[0]))
    if kind == "pubkeyhash":
        return b58check_encode(bytes([params["p2pkh"]]) + sol[0])
    if kind == "scripthash":
        return b58check_encode(bytes([params["p2sh2"]]) + sol[0])
    if kind in ("witness_v0_keyhash", "witness_v0_scripthash"):
        return bech32_encode(params["hrp"], [0] + convert_bits(sol[0], 8, 5, True), False)
    if kind in ("witness_unknown", "witness_v1_taproot"):
        version, program = sol[0][0], sol[1]
        if not 1 <= version <= 16 or not 2 <= len(program) <= 40:
            return None
        return bech32_encode(params["hrp"], [version] + convert_bits(program, 8, 5, True), True)
    return None


# ---- descriptors (src/script/descriptor.cpp) ----

_DESC_INPUT = ("0123456789()[],'/*abcdefgh@:$%{}"
               "IJKLMNOPQRSTUVWXYZ&+-.;<=>?!^_|~"
               "ijklmnopqrstuvwxyzABCDEFGH`#\"\\ ")


def _desc_polymod(c: int, val: int) -> int:
    c0 = c >> 35
    c = ((c & 0x7FFFFFFFF) << 5) ^ val
    for bit, g in enumerate((0xF5DEE51989, 0xA9FDCA3312, 0x1BAB10E32D,
                             0x3706B1677A, 0x644D626FFD)):
        if c0 & (1 << bit):
            c ^= g
    return c


def descriptor_checksum(desc: str) -> str:
    """DescriptorChecksum: 8 characters, or "" for a character it does not take."""
    c, cls, count = 1, 0, 0
    for ch in desc:
        pos = _DESC_INPUT.find(ch)
        if pos < 0:
            return ""
        c = _desc_polymod(c, pos & 31)
        cls = cls * 3 + (pos >> 5)
        count += 1
        if count == 3:
            c = _desc_polymod(c, cls)
            cls = count = 0
    if count:
        c = _desc_polymod(c, cls)
    for _ in range(8):
        c = _desc_polymod(c, 0)
    c ^= 1
    return "".join(_BECH32[(c >> (5 * (7 - j))) & 31] for j in range(8))


def _infer_descriptor(script: bytes, network: str) -> str:
    """InferDescriptor with no keys known, as scantxoutset writes it."""
    kind, sol = solver(script)
    if kind == "pubkey":
        body = "pk(%s)" % sol[0].hex()
    elif kind == "multisig":
        body = "multi(%d,%s)" % (sol[0][0], ",".join(k.hex() for k in sol[1:-1]))
    else:
        address = script_to_address(script, network)
        body = "addr(%s)" % address if address else "raw(%s)" % script.hex()
    return body + "#" + descriptor_checksum(body)


# ---- transactions (src/primitives/transaction.h, core_read.cpp) ----

class TxIn:
    __slots__ = ("txid", "vout", "script", "sequence", "witness")

    def __init__(self, txid, vout, script=b"", sequence=SEQUENCE_FINAL, witness=None):
        self.txid, self.vout, self.script = txid, vout, script
        self.sequence, self.witness = sequence, list(witness or [])


class TxOut:
    __slots__ = ("value", "script")

    def __init__(self, value, script):
        self.value, self.script = value, script


class Tx:
    """A transaction: txids are display hex, amounts whole satoshi."""

    def __init__(self, version=2, inputs=None, outputs=None, locktime=0):
        self.version, self.locktime = version, locktime
        self.inputs, self.outputs = list(inputs or []), list(outputs or [])

    @property
    def has_witness(self) -> bool:
        return any(inp.witness for inp in self.inputs)

    def serialize(self, witness: bool = True) -> bytes:
        wit = witness and self.has_witness
        out = [struct.pack("<i", self.version)]
        if wit:
            out.append(b"\x00\x01")
        out.append(compact_size(len(self.inputs)))
        for inp in self.inputs:
            out.append(_hex_rev(inp.txid) + struct.pack("<I", inp.vout)
                       + compact_size(len(inp.script)) + inp.script
                       + struct.pack("<I", inp.sequence))
        out.append(compact_size(len(self.outputs)))
        for o in self.outputs:
            out.append(struct.pack("<q", o.value) + compact_size(len(o.script)) + o.script)
        if wit:
            for inp in self.inputs:
                out.append(compact_size(len(inp.witness)))
                out.extend(compact_size(len(item)) + item for item in inp.witness)
        out.append(struct.pack("<I", self.locktime))
        return b"".join(out)

    @property
    def txid(self) -> str:
        return _rev_hex(hash256(self.serialize(False)))

    @property
    def wtxid(self) -> str:
        return _rev_hex(hash256(self.serialize(True)))

    @property
    def size(self) -> int:
        return len(self.serialize(True))

    @property
    def base_size(self) -> int:
        return len(self.serialize(False))

    @property
    def weight(self) -> int:
        return self.base_size * 3 + self.size

    @property
    def vsize(self) -> int:
        return (self.weight + 3) // 4

    @property
    def is_coinbase(self) -> bool:
        return len(self.inputs) == 1 and self.inputs[0].txid == "00" * 32 \
            and self.inputs[0].vout == 0xFFFFFFFF


def _decode_tx(raw: bytes, allow_witness: bool):
    """UnserializeTransaction; None unless it reads every byte."""
    r = _Reader(raw)
    try:
        version = r.unpack("<i")

        def inputs():
            out = []
            for _ in range(r.compact()):
                txid = _rev_hex(r.take(32))
                vout = r.unpack("<I")
                out.append(TxIn(txid, vout, r.var_bytes(), r.unpack("<I")))
            return out

        def outputs():
            return [TxOut(r.unpack("<q"), r.var_bytes()) for _ in range(r.compact())]

        flags, vin, vout = 0, inputs(), []
        if not vin and allow_witness:
            flags = r.unpack("<B")
            if flags:
                vin, vout = inputs(), outputs()
        else:
            vout = outputs()
        if flags & 1 and allow_witness:
            flags ^= 1
            for inp in vin:
                inp.witness = [r.var_bytes() for _ in range(r.compact())]
            if not any(inp.witness for inp in vin):
                return None                  # "Superfluous witness record"
        if flags:
            return None                      # MWEB (8) or unknown data
        locktime = r.unpack("<I")
    except (ValueError, struct.error):
        return None
    if r.pos != len(raw):
        return None
    return Tx(version, vin, vout, locktime)


def _scripts_sane(tx: Tx) -> bool:
    """CheckTxScriptsSanity."""
    if not tx.is_coinbase:
        for inp in tx.inputs:
            if not has_valid_ops(inp.script) or len(inp.script) > MAX_SCRIPT_SIZE:
                return False
    return all(has_valid_ops(o.script) and len(o.script) <= MAX_SCRIPT_SIZE
               for o in tx.outputs)


def parse_tx(raw: bytes):
    """DecodeTx (src/core_read.cpp): the witness form first, then the
    legacy one; a Tx, or None."""
    extended = _decode_tx(raw, True)
    if extended is not None and _scripts_sane(extended):
        return extended
    legacy = _decode_tx(raw, False)
    if legacy is not None and _scripts_sane(legacy):
        return legacy
    return extended if extended is not None else legacy


# ---- signatures and P2PKH (src/script/interpreter.cpp, src/pubkey.cpp) ----

_SCRIPT_ERRORS = {
    "EVAL_FALSE": "Script evaluated without error but finished with a false/empty top stack element",
    "EQUALVERIFY": "Script failed an OP_EQUALVERIFY operation",
    "SCRIPT_SIZE": "Script is too big",
    "PUSH_SIZE": "Push value size limit exceeded",
    "STACK_SIZE": "Stack size limit exceeded",
    "BAD_OPCODE": "Opcode missing or not understood",
    "INVALID_STACK_OPERATION": "Operation not valid with the current stack size",
    "SIG_HASHTYPE": "Signature hash type missing or not understood",
    "SIG_DER": "Non-canonical DER signature",
    "MINIMALDATA": "Data push larger than necessary",
    "SIG_HIGH_S": "Non-canonical signature: S value is unnecessarily high",
    "SIG_NULLFAIL": "Signature must be zero for failed CHECK(MULTI)SIG operation",
    "PUBKEYTYPE": "Public key is neither compressed or uncompressed",
    "CLEANSTACK": "Stack size must be exactly one after execution",
    "WITNESS_UNEXPECTED": "Witness provided for non-witness script",
    "SIG_FINDANDDELETE": "Signature is found in scriptCode",
}


def _step_op(script: bytes, pc: int):
    """GetScriptOp's walk: (ok, opcode, position). A failed read leaves the
    position after what it consumed, as Ferrite Core's iterator does."""
    if pc >= len(script):
        return False, None, pc
    op = script[pc]
    pc += 1
    if op <= OP_PUSHDATA4:
        size = op
        if op >= OP_PUSHDATA1:
            width = {OP_PUSHDATA1: 1, OP_PUSHDATA2: 2, OP_PUSHDATA4: 4}[op]
            if len(script) - pc < width:
                return False, op, pc
            size = int.from_bytes(script[pc:pc + width], "little")
            pc += width
        if len(script) - pc < size:
            return False, op, pc
        pc += size
    return True, op, pc


def _serialize_script_code(code: bytes) -> bytes:
    """SerializeScriptCode: the length without the OP_CODESEPARATORs, then
    the bytes between them, up to where a malformed push stops the walk."""
    separators, pc = 0, 0
    while True:
        ok, op, pc = _step_op(code, pc)
        if not ok:
            break
        separators += op == OP_CODESEPARATOR
    out, pc, begin = bytearray(compact_size(len(code) - separators)), 0, 0
    while True:
        ok, op, pc = _step_op(code, pc)
        if not ok:
            break
        if op == OP_CODESEPARATOR:
            out += code[begin:pc - 1]
            begin = pc
    if begin != len(code):
        out += code[begin:pc]
    return bytes(out)


def legacy_sighash(script_code: bytes, tx: Tx, index: int, hashtype: int) -> bytes:
    """SignatureHash for SigVersion::BASE, every hash type, with the
    SIGHASH_SINGLE quirk: the 32 bytes that sign (uint256 order)."""
    one = b"\x01" + b"\x00" * 31
    if index >= len(tx.inputs):
        return one
    base = hashtype & 0x1F
    single, none, anyone = base == 3, base == 2, bool(hashtype & 0x80)
    if single and index >= len(tx.outputs):
        return one
    code = _serialize_script_code(script_code)
    out = [struct.pack("<i", tx.version)]
    picked = [index] if anyone else range(len(tx.inputs))
    out.append(compact_size(len(picked)))
    for k in picked:
        inp = tx.inputs[k]
        out.append(_hex_rev(inp.txid) + struct.pack("<I", inp.vout))
        out.append(code if k == index else b"\x00")
        seq = 0 if k != index and (single or none) else inp.sequence
        out.append(struct.pack("<I", seq))
    count = 0 if none else (index + 1 if single else len(tx.outputs))
    out.append(compact_size(count))
    for k in range(count):
        if single and k != index:
            out.append(struct.pack("<q", -1) + b"\x00")
        else:
            o = tx.outputs[k]
            out.append(struct.pack("<q", o.value) + compact_size(len(o.script)) + o.script)
    out.append(struct.pack("<I", tx.locktime) + struct.pack("<i", hashtype))
    return hash256(b"".join(out))


def is_valid_signature_encoding(sig: bytes) -> bool:
    """BIP 66 (IsValidSignatureEncoding), the hash type byte included."""
    if len(sig) < 9 or len(sig) > 73 or sig[0] != 0x30 or sig[1] != len(sig) - 3:
        return False
    len_r = sig[3]
    if 5 + len_r >= len(sig):
        return False
    len_s = sig[5 + len_r]
    if len_r + len_s + 7 != len(sig) or sig[2] != 0x02 or len_r == 0:
        return False
    if sig[4] & 0x80 or (len_r > 1 and sig[4] == 0 and not sig[5] & 0x80):
        return False
    if sig[len_r + 4] != 0x02 or len_s == 0 or sig[len_r + 6] & 0x80:
        return False
    if len_s > 1 and sig[len_r + 6] == 0 and not sig[len_r + 7] & 0x80:
        return False
    return True


def parse_der_lax(der: bytes):
    """(r, s) as ecdsa_signature_parse_der_lax reads them (an overflowing
    value makes both 0), or None."""
    n, pos = len(der), 0

    def length():
        nonlocal pos
        if pos == n:
            return None
        lenbyte = der[pos]
        pos += 1
        if not lenbyte & 0x80:
            return lenbyte
        lenbyte -= 0x80
        if lenbyte > n - pos:
            return None
        while lenbyte > 0 and der[pos] == 0:
            pos += 1
            lenbyte -= 1
        if lenbyte >= 8:
            return None
        value = 0
        while lenbyte > 0:
            value = (value << 8) + der[pos]
            pos += 1
            lenbyte -= 1
        return value

    if pos == n or der[pos] != 0x30:
        return None
    pos += 1
    if pos == n:
        return None
    lenbyte = der[pos]
    pos += 1
    if lenbyte & 0x80:
        lenbyte -= 0x80
        if lenbyte > n - pos:
            return None
        pos += lenbyte
    values = []
    for _ in range(2):
        if pos == n or der[pos] != 0x02:
            return None
        pos += 1
        size = length()
        if size is None or size > n - pos:
            return None
        values.append(der[pos:pos + size].lstrip(b"\x00"))
        pos += size
    r, s = values
    if len(r) > 32 or len(s) > 32:
        return 0, 0
    r, s = int.from_bytes(r, "big"), int.from_bytes(s, "big")
    return (0, 0) if r >= SECP_N or s >= SECP_N else (r, s)


def _sig_encoding_error(sig: bytes, standard: bool):
    """CheckSignatureEncoding with the standard flags (DERSIG, LOW_S,
    STRICTENC) or without them; a script error's name, or None."""
    if not sig or not standard:
        return None
    if not is_valid_signature_encoding(sig):
        return "SIG_DER"
    rs = parse_der_lax(sig[:-1])
    if rs is None or rs[1] > SECP_N // 2:
        return "SIG_HIGH_S"
    if not 1 <= (sig[-1] & 0x7F) <= 3:
        return "SIG_HASHTYPE"
    return None


def _pubkey_strict_ok(pub: bytes) -> bool:
    """IsCompressedOrUncompressedPubKey (STRICTENC)."""
    if len(pub) < 33:
        return False
    if pub[0] == 4:
        return len(pub) == 65
    return pub[0] in (2, 3) and len(pub) == 33


def ecdsa_verify(pub: bytes, r: int, s: int, msg32: bytes) -> bool:
    """CPubKey::Verify after the lax parse: S normalised, SECP256K1."""
    if not (1 <= r < SECP_N and 1 <= s < SECP_N) or _pubkey_len(pub) != len(pub):
        return False
    if pub[0] in (6, 7):                     # hybrid: parity must match
        if (pub[0] == 7) != bool(pub[64] & 1):
            return False
        pub = b"\x04" + pub[1:]
    if s > SECP_N // 2:
        s = SECP_N - s
    try:
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256K1(), pub)
        key.verify(utils.encode_dss_signature(r, s), msg32,
                   ec.ECDSA(utils.Prehashed(hashes.SHA256())))
        return True
    except (ValueError, InvalidSignature):
        return False


def _check_minimal_push(data: bytes, op: int) -> bool:
    if not data:
        return op == OP_0
    if len(data) == 1 and 1 <= data[0] <= 16:
        return False
    if len(data) == 1 and data[0] == 0x81:
        return False
    if len(data) <= 75:
        return op == len(data)
    if len(data) <= 255:
        return op == OP_PUSHDATA1
    if len(data) <= 65535:
        return op == OP_PUSHDATA2
    return True


def _find_and_delete(script: bytes, pattern: bytes):
    """FindAndDelete: (the script without `pattern` at opcode boundaries,
    how many were found)."""
    if not pattern:
        return script, 0
    result, found, pc, pc2 = bytearray(), 0, 0, 0
    while True:
        result += script[pc2:pc]
        while len(script) - pc >= len(pattern) and script[pc:pc + len(pattern)] == pattern:
            pc += len(pattern)
            found += 1
        pc2 = pc
        got = get_op(script, pc)
        if got is None:
            break
        pc = got[2]
    if found:
        result += script[pc2:]
        return bytes(result), found
    return script, 0


def _cast_to_bool(data: bytes) -> bool:
    for i, b in enumerate(data):
        if b:
            return not (i == len(data) - 1 and b == 0x80)
    return False


def run_p2pkh(tx: Tx, index: int, spk: bytes, standard: bool):
    """VerifyScript of a P2PKH input under the standard flags or the
    mandatory ones (P2SH only): a script error's name, or None. The caller
    has made sure the scriptSig is push-only (IsStandardTx)."""
    script_sig, stack = tx.inputs[index].script, []
    if len(script_sig) > MAX_SCRIPT_SIZE:
        return "SCRIPT_SIZE"
    pc = 0
    while pc < len(script_sig):
        got = get_op(script_sig, pc)
        if got is None:
            return "BAD_OPCODE"
        op, data, pc = got
        if len(data) > MAX_ELEMENT_SIZE:
            return "PUSH_SIZE"
        if op <= OP_PUSHDATA4:
            if standard and not _check_minimal_push(data, op):
                return "MINIMALDATA"
            stack.append(data)
        elif op == OP_1NEGATE or OP_1 <= op <= OP_16:
            stack.append(script_num(op - 0x50))
        else:                                # OP_RESERVED executed
            return "BAD_OPCODE"
        if len(stack) > MAX_STACK_SIZE:
            return "STACK_SIZE"
    # OP_DUP OP_HASH160 <20> OP_EQUALVERIFY OP_CHECKSIG
    if not stack:
        return "INVALID_STACK_OPERATION"
    stack.append(stack[-1])
    if len(stack) > MAX_STACK_SIZE:
        return "STACK_SIZE"
    stack[-1] = hash160(stack[-1])
    stack.append(spk[3:23])
    if len(stack) > MAX_STACK_SIZE:
        return "STACK_SIZE"
    if stack.pop() != stack.pop():
        return "EQUALVERIFY"
    if len(stack) < 2:
        return "INVALID_STACK_OPERATION"
    sig, pub = stack[-2], stack[-1]
    code, found = _find_and_delete(spk, push_bytes(sig))
    if found and standard:                   # SCRIPT_VERIFY_CONST_SCRIPTCODE
        return "SIG_FINDANDDELETE"
    err = _sig_encoding_error(sig, standard)
    if err:
        return err
    if standard and not _pubkey_strict_ok(pub):
        return "PUBKEYTYPE"
    ok = False
    if sig:
        rs = parse_der_lax(sig[:-1])
        if rs is not None:
            ok = ecdsa_verify(pub, rs[0], rs[1], legacy_sighash(code, tx, index, sig[-1]))
    if not ok and standard and sig:          # NULLFAIL
        return "SIG_NULLFAIL"
    stack[-2:] = [b"\x01" if ok else b""]
    if not stack or not _cast_to_bool(stack[-1]):
        return "EVAL_FALSE"
    if standard and len(stack) != 1:         # CLEANSTACK
        return "CLEANSTACK"
    if standard and tx.inputs[index].witness:
        return "WITNESS_UNEXPECTED"
    return None


# ---- OP_RETURN facts (4.0's src/opreturn/script.cpp) ----

FLAG_NAMES = ["push_only", "parse_error", "empty", "utf8", "multi_push",
              "number_push", "over_83"]


def _is_utf8(data: bytes) -> bool:
    """RFC 3629: no overlong forms, no surrogates, nothing above U+10FFFF."""
    try:
        data.decode("utf-8", "strict")
        return True
    except UnicodeDecodeError:
        return False


def opreturn_facts(script: bytes):
    """(flags in the order of their bits, data) of an OP_RETURN script, as
    the index's ParseOpReturn finds them; None for another script."""
    if not script or script[0] != OP_RETURN:
        return None
    pushes, data, non_push, cut, number = 0, bytearray(), False, False, False
    pc, size = 1, len(script)
    while pc < size:
        op = script[pc]
        pc += 1
        if op <= OP_PUSHDATA4:
            n = op
            if op >= OP_PUSHDATA1:
                width = {OP_PUSHDATA1: 1, OP_PUSHDATA2: 2, OP_PUSHDATA4: 4}[op]
                if size - pc < width:
                    cut = True
                    break
                n = int.from_bytes(script[pc:pc + width], "little")
                pc += width
            if size - pc < n:
                cut = True
                break
            if not non_push and op != OP_0:
                data += script[pc:pc + n]
                pushes += 1
            pc += n
        elif op <= OP_16:
            if op != OP_RESERVED:
                number = True
        else:
            non_push = True
    flags = set()
    if not non_push and not cut:
        flags.add("push_only")
        if pushes > 1:
            flags.add("multi_push")
        if number:
            flags.add("number_push")
    else:
        data = bytearray(script[1:])
    if _is_utf8(bytes(data)):
        flags.add("utf8")
    if cut:
        flags.add("parse_error")
    if not data:
        flags.add("empty")
    if size > 83:
        flags.add("over_83")
    return [f for f in FLAG_NAMES if f in flags], bytes(data)


def witness_commitment_index(tx: Tx) -> int:
    """GetWitnessCommitmentIndex: the last output of a coinbase that holds
    the witness commitment; -1 for none."""
    if not tx.is_coinbase:
        return -1
    found = -1
    for i, o in enumerate(tx.outputs):
        if len(o.script) >= 38 and o.script[:6] == b"\x6a\x24\xaa\x21\xa9\xed":
            found = i
    return found


# ---- merkle trees (src/consensus/merkle.cpp, src/merkleblock.cpp) ----

def merkle_root(hashes):
    """hashes in internal byte order."""
    level = list(hashes)
    if not level:
        return b"\x00" * 32
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [hash256(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]


def partial_merkle_tree(txids, matches) -> bytes:
    """CPartialMerkleTree serialized: nTransactions, vHash, vBits."""
    n = len(txids)

    def width(height):
        return (n + (1 << height) - 1) >> height

    def calc(height, pos):
        if height == 0:
            return txids[pos]
        left = calc(height - 1, pos * 2)
        right = calc(height - 1, pos * 2 + 1) if pos * 2 + 1 < width(height - 1) else left
        return hash256(left + right)

    bits, out_hashes = [], []

    def build(height, pos):
        parent = any(matches[p] for p in range(pos << height, min((pos + 1) << height, n)))
        bits.append(parent)
        if height == 0 or not parent:
            out_hashes.append(calc(height, pos))
        else:
            build(height - 1, pos * 2)
            if pos * 2 + 1 < width(height - 1):
                build(height - 1, pos * 2 + 1)

    height = 0
    while width(height) > 1:
        height += 1
    build(height, 0)
    packed = bytearray((len(bits) + 7) // 8)
    for i, bit in enumerate(bits):
        packed[i // 8] |= bit << (i % 8)
    return (struct.pack("<I", n) + compact_size(len(out_hashes)) + b"".join(out_hashes)
            + compact_size(len(packed)) + bytes(packed))


# ---- JSON as UniValue writes it ----

class Amount(int):
    """Satoshi written as FEC with 8 places (ValueFromAmount)."""


class Float(float):
    """A double as UniValue writes it (precision 16)."""


class JsonNum:
    """A JSON number with a fraction or an exponent, kept as its text, so
    that a call can refuse it as UniValue does."""
    __slots__ = ("text",)

    def __init__(self, text):
        self.text = text


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _json(value) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, Amount):
        sign = "-" if value < 0 else ""
        return "%s%d.%08d" % (sign, abs(value) // COIN, abs(value) % COIN)
    if isinstance(value, float):
        return format(value, ".16g")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, JsonNum):
        return value.text
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, dict):
        return "{" + ",".join(_json(str(k)) + ":" + _json(v) for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_json(v) for v in value) + "]"
    raise TypeError("cannot write %r" % (value,))


def _reply(result, error, rid) -> dict:
    """JSONRPCReplyObj (src/rpc/request.cpp)."""
    return {"result": None if error is not None else result, "error": error, "id": rid}


def _json_type(v) -> str:
    """uvTypeName."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, dict):
        return "object"
    if isinstance(v, list):
        return "array"
    if isinstance(v, str):
        return "string"
    return "number"


def _type_check(params, types):
    """RPCTypeCheck: -3 "Expected type X, got Y"."""
    for i, want in enumerate(types):
        if i >= len(params):
            break
        if want is not None and _json_type(params[i]) != want:
            raise RpcError(-3, "Expected type %s, got %s" % (want, _json_type(params[i])))


def _get_int(v) -> int:
    """UniValue::get_int: std::runtime_error, which RPC turns into -1."""
    if isinstance(v, bool) or not isinstance(v, (int, JsonNum)):
        raise RpcError(-1, "JSON value is not an integer as expected")
    if isinstance(v, JsonNum) or not -2 ** 31 <= v < 2 ** 31:
        raise RpcError(-1, "JSON integer out of range")
    return v


def _is_number(v) -> bool:
    return isinstance(v, (int, JsonNum)) and not isinstance(v, bool)


def _get_bool(v) -> bool:
    if not isinstance(v, bool):
        raise RpcError(-1, "JSON value is not a boolean as expected")
    return v


def _get_str(v) -> str:
    if not isinstance(v, str):
        raise RpcError(-1, "JSON value is not a string as expected")
    return v


def _is_hex(text: str) -> bool:
    return bool(text) and len(text) % 2 == 0 and all(c in "0123456789abcdefABCDEF" for c in text)


def _parse_hash_v(v, name: str) -> str:
    """ParseHashV: the hash in lower-case display hex."""
    text = _get_str(v)
    if not _is_hex(text):
        raise RpcError(-8, "%s must be hexadecimal string (not '%s')" % (name, text))
    if len(text) != 64:
        raise RpcError(-8, "%s must be of length %d (not %d, for '%s')" % (name, 64, len(text), text))
    return text.lower()


def _amount_from_value(v) -> int:
    """AmountFromValue: FEC with at most 8 places, as a number or a string."""
    if isinstance(v, bool) or not isinstance(v, (int, JsonNum, str)):
        raise RpcError(-3, "Amount is not a number or string")
    text = v.text if isinstance(v, JsonNum) else str(v)
    try:
        if not text or text.strip() != text or "_" in text:
            raise InvalidOperation
        d = Decimal(text) * COIN
        if d != d.to_integral_value() or abs(d) >= 10 ** 18:
            raise InvalidOperation
    except InvalidOperation:
        raise RpcError(-3, "Invalid amount")
    sat = int(d)
    if not 0 <= sat <= MAX_MONEY:
        raise RpcError(-3, "Amount out of range")
    return sat


def _format_money(sat: int) -> str:
    """FormatMoney (src/util/moneystr.cpp): trailing zeros trimmed to two."""
    text = "%d.%08d" % (abs(sat) // COIN, abs(sat) % COIN)
    while text.endswith("0") and text[-3].isdigit():
        text = text[:-1]
    return ("-" if sat < 0 else "") + text


def _fee_for(rate_per_kb: int, size: int) -> int:
    """CFeeRate::GetFee."""
    fee = rate_per_kb * size // 1000
    if fee == 0 and size and rate_per_kb > 0:
        fee = 1
    return fee


def dust_threshold(script: bytes) -> int:
    """GetDustThreshold at 30,000 sat a kB (src/policy/policy.cpp)."""
    if is_unspendable(script):
        return 0
    size = 8 + len(compact_size(len(script))) + len(script)
    size += (32 + 4 + 1 + 107 // 4 + 4) if witness_program(script) else (32 + 4 + 1 + 107 + 4)
    return _fee_for(DUST_RELAY_FEE, size)


def _is_standard_script(script: bytes, datacarrier: int) -> bool:
    kind, sol = solver(script)
    if kind == "nonstandard":
        return False
    if kind == "multisig":
        m, n = sol[0][0], sol[-1][0]
        return 1 <= n <= 3 and 1 <= m <= n
    if kind == "nulldata":
        return len(script) <= datacarrier
    return True


def _p2pkh_script(pub: bytes) -> bytes:
    return b"\x76\xa9\x14" + hash160(pub) + b"\x88\xac"


def opreturn_script(data: bytes) -> bytes:
    """OP_RETURN and one push of `data` in its shortest form."""
    return bytes([OP_RETURN]) + (push_bytes(data) if data else b"")


# ---- the chain's parts ----

class Coin:
    __slots__ = ("value", "script", "height", "coinbase", "outside")

    def __init__(self, value, script, height, coinbase=False, outside=False):
        self.value, self.script, self.height = value, script, height
        self.coinbase, self.outside = coinbase, outside


class Block:
    __slots__ = ("hash", "height", "prev", "time", "nonce", "txs", "merkle",
                 "undo", "rows", "connected_once")

    def __init__(self, prev, height, time_, nonce, txs):
        self.prev, self.height, self.time, self.nonce = prev, height, time_, nonce
        self.txs = txs
        self.merkle = merkle_root([_hex_rev(t.txid) for t in txs])
        header = (struct.pack("<i", BLOCK_VERSION) + (_hex_rev(prev) if prev else b"\0" * 32)
                  + self.merkle + struct.pack("<III", time_, BLOCK_BITS, nonce))
        self.hash = _rev_hex(hash256(header))
        self.undo, self.rows, self.connected_once = None, [], False

    def header(self) -> bytes:
        return (struct.pack("<i", BLOCK_VERSION) + (_hex_rev(self.prev) if self.prev else b"\0" * 32)
                + self.merkle + struct.pack("<III", self.time, BLOCK_BITS, self.nonce))

    def serialize(self, witness=True) -> bytes:
        return (self.header() + compact_size(len(self.txs))
                + b"".join(t.serialize(witness) for t in self.txs))


class _Brief:
    """What every row of a transaction says of it (TxBrief)."""
    __slots__ = ("txid", "n_in", "n_out", "n_rows", "vsize", "fee",
                 "paid_by_kind", "paid_by", "block_time")


class _Row:
    __slots__ = ("height", "n", "block", "txpos", "vout", "value", "script",
                 "flags", "data", "brief", "tx")


class _Entry:
    """A mempool entry."""
    __slots__ = ("tx", "txid", "fee", "vsize", "weight", "time", "height",
                 "parents", "coins", "outside", "via_rpc", "sigop_cost")


class _ListEntry:
    """An entry of the list of unconfirmed OP_RETURN outputs."""
    __slots__ = ("txid", "sequence", "first_seen", "state", "conf_height",
                 "conf_hash", "conf_since", "brief", "outputs")


# ---- the node ----

_INDEX_CALLS = ("getopreturninfo", "listopreturns", "searchopreturns",
                "getblockopreturns", "gettxopreturns", "getmempoolopreturns")

# Each call's argument names, the required ones first (the RPC tables).
_ARGS = {
    "getblockchaininfo": ([], 0), "getnetworkinfo": ([], 0),
    "getmempoolinfo": ([], 0), "getbestblockhash": ([], 0),
    "getblockcount": ([], 0), "getblockhash": (["height"], 1),
    "getblock": (["blockhash", "verbosity|verbose"], 1),
    "scantxoutset": (["action", "scanobjects"], 1),
    "gettxout": (["txid", "n", "include_mempool"], 2),
    "getrawtransaction": (["txid", "verbose", "blockhash"], 1),
    "getrawmempool": (["verbose", "mempool_sequence"], 0),
    "estimatesmartfee": (["conf_target", "estimate_mode"], 1),
    "testmempoolaccept": (["rawtxs", "maxfeerate"], 1),
    "sendrawtransaction": (["hexstring", "maxfeerate"], 1),
    "generatetoaddress": (["nblocks", "address", "maxtries"], 2),
    "getopreturninfo": ([], 0),
    "listopreturns": (["order", "cursor", "count", "from_height", "to_height", "verbosity"], 1),
    "searchopreturns": (["filter", "order", "cursor", "count", "from_height",
                         "to_height", "verbosity", "maxscan"], 2),
    "getblockopreturns": (["blockhash", "verbosity"], 1),
    "gettxopreturns": (["txid", "verbosity"], 1),
    "getmempoolopreturns": (["since", "count", "verbosity"], 0),
}


class _Refusal(Exception):
    """A transaction refused: Ferrite Core's TxValidationState."""

    def __init__(self, reason, debug="", missing=False):
        super().__init__(reason)
        self.reason, self.debug, self.missing = reason, debug, missing

    def text(self) -> str:
        return self.reason + (", " + self.debug if self.debug else "")


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return                           # a client that gave up (its timeout)
        super().handle_error(request, client_address)


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_POST(self):
        self.server.node._serve(self)

    def _not_post(self):
        self.server.node._send(self, 405, b"JSONRPC server handles only POST requests")

    do_GET = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _not_post


class FakeNode:
    """See the module's docstring."""

    def __init__(self, network="regtest", index=True, datacarrier=83,
                 version=3030000, protocolversion=70017, softforks=("mwebkernel",),
                 whitelist=None, auth=("user", "pass"), cookie_dir=None, pruned=False):
        if network not in NETWORKS:
            raise ValueError("network must be main, test or regtest")
        self.network, self.index, self.datacarrier = network, bool(index), int(datacarrier)
        self.version, self.protocolversion = int(version), int(protocolversion)
        self.softforks = tuple(softforks)
        self.whitelist = None if whitelist is None else set(whitelist)
        self.auth, self.cookie_dir, self.pruned = auth, cookie_dir, bool(pruned)
        self.coinbase_maturity = 100
        self.calls = []
        self.url = None
        self.cookie_path = None
        self._cookie = None
        self._slow = {}
        self._scan_slot = threading.Lock()
        self._scan_abort = False
        self._lock = threading.RLock()
        self._server = self._thread = None
        self._started_once = False
        self._counter = 0
        # The stranger: a key of the stand-in's own, the default payer.
        secret = int.from_bytes(sha256(b"fake node: the stranger"), "big") % SECP_N
        key = ec.derive_private_key(secret, ec.SECP256K1())
        from cryptography.hazmat.primitives import serialization
        self._stranger_pub = key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.CompressedPoint)
        self.stranger_script = _p2pkh_script(self._stranger_pub)
        # The chain: every block made, the network's best chain, the node's.
        self._blocks = {}
        self._net = []
        self._chain = []
        self._lag = 0
        self._index_lag = 0
        self._index_tip = -1                 # the highest height the index recorded
        self._index_sequence = 1
        self._utxo = {}
        self._outside = {}                   # the coins outside transactions spend
        self._outside_txids = set()
        self._mempool = {}
        self._mempool_sequence = 1
        self._spends = {}                    # outpoint -> the mempool txid spending it
        self._new_list(first=True)
        genesis_cb = Tx(1, [TxIn("00" * 32, 0xFFFFFFFF, push_int(486604799) + push_bytes(
            b"fake node genesis"))], [TxOut(100 * COIN, push_bytes(self._uncompressed())
                                             + bytes([OP_CHECKSIG]))])
        genesis = Block(None, 0, GENESIS_TIME, 2, [genesis_cb])
        self._blocks[genesis.hash] = genesis
        self._net.append(genesis.hash)
        self._genesis_txid = genesis_cb.txid
        self._sync()

    # ---- the test's hands ----

    def start(self) -> str:
        with self._lock:
            if self._server is not None:
                return self.url
            if self._started_once:           # a restart: the list starts again
                self._new_list(first=False)
            self._started_once = True
            server = _Server(("127.0.0.1", 0), _Handler)
            server.node = self
            self._server = server
            self.url = "http://127.0.0.1:%d/" % server.server_address[1]
            if self.cookie_dir is not None:
                self._write_cookie()
            self._thread = threading.Thread(target=server.serve_forever,
                                            name="fake-node", daemon=True)
            self._thread.start()
            return self.url

    def stop(self) -> None:
        server, thread = self._server, self._thread
        if server is None:
            return
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        with self._lock:
            self._server = self._thread = None
            if self.cookie_path and os.path.exists(self.cookie_path):
                os.remove(self.cookie_path)  # DeleteAuthCookie at shutdown

    def mine(self, n=1, to_script=None) -> list:
        to_script = self._script_arg(to_script) if to_script is not None else self.stranger_script
        hashes = []
        with self._lock:
            for _ in range(int(n)):
                txs = self._template()
                block = self._new_block(self._net[-1], to_script, txs)
                self._net.append(block.hash)
                hashes.append(block.hash)
                self._sync()
        return hashes

    def fund(self, script, sat, coinbase=False, confirmations=1):
        script, sat = self._script_arg(script), self._sat_arg(sat)
        confirmations = int(confirmations)
        with self._lock:
            if coinbase:
                if confirmations < 1:
                    raise ValueError("a coinbase is in a block: confirmations must be at least 1")
                block = self._new_block(self._net[-1], script, [], value=sat)
                self._net.append(block.hash)
                self._extend_empty(confirmations - 1)
                self._sync()
                return block.txs[0].txid, 0
            tx = self._outside_tx([TxOut(sat, script)], self.stranger_script)
            self._place_outside(tx, confirmations)
            return tx.txid, 0

    def post(self, data, paid_by_script=None, confirmations=1) -> str:
        if isinstance(data, str):
            data = data.encode("utf-8")
        payer = self._script_arg(paid_by_script) if paid_by_script is not None else self.stranger_script
        with self._lock:
            tx = self._outside_tx([TxOut(0, opreturn_script(bytes(data)))], payer)
            self._place_outside(tx, int(confirmations))
            return tx.txid

    def reorg(self, depth) -> None:
        depth = int(depth)
        with self._lock:
            if not 1 <= depth <= len(self._net) - 1:
                raise ValueError("depth must be from 1 to the height")
            fork = self._net[-depth - 1]
            del self._net[-depth:]
            prev = fork
            for _ in range(depth):
                block = self._new_block(prev, self.stranger_script, [])
                self._net.append(block.hash)
                prev = block.hash
            self._sync()

    def behind(self, blocks) -> None:
        blocks = int(blocks)
        if blocks < 0:
            raise ValueError("blocks must not be negative")
        with self._lock:
            if blocks > self._lag:
                self._extend_empty(blocks - self._lag)
            self._lag = blocks
            self._sync()

    def index_behind(self, blocks) -> None:
        """Beyond CONTRACT.md: the index has not recorded the node's newest
        `blocks` blocks yet (0: it is at the node's tip)."""
        with self._lock:
            self._index_lag = max(0, int(blocks))
            self._sync()

    def refuse(self, method) -> None:
        with self._lock:
            if self.whitelist is None:
                self.whitelist = set(_ARGS)
            self.whitelist.discard(method)

    def slow(self, method, seconds) -> None:
        with self._lock:
            if seconds and seconds > 0:
                self._slow[method] = float(seconds)
            else:
                self._slow.pop(method, None)

    # ---- helpers of the hands ----

    def _uncompressed(self) -> bytes:
        point = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256K1(), self._stranger_pub)
        from cryptography.hazmat.primitives import serialization
        return point.public_bytes(serialization.Encoding.X962,
                                  serialization.PublicFormat.UncompressedPoint)

    def _script_arg(self, script) -> bytes:
        """bytes, hex, or an address of the node's network."""
        if isinstance(script, str):
            if not script or _is_hex(script):
                return bytes.fromhex(script)
            got = decode_address(script, self.network)
            if got is None or got[0] != "script":
                raise ValueError("neither a script in hex nor an address of %s" % self.network)
            return got[1]
        return bytes(script)

    @staticmethod
    def _sat_arg(sat) -> int:
        if isinstance(sat, bool) or not isinstance(sat, int):
            raise TypeError("amounts are whole satoshi (int)")
        if not 0 <= sat <= MAX_MONEY:
            raise ValueError("amount out of range")
        return sat

    def _next(self) -> int:
        self._counter += 1
        return self._counter

    def _outside_tx(self, outputs, payer: bytes) -> Tx:
        """A transaction from outside: one input spending a coin of `payer`
        that the stand-in invents, the fee 1 sat a byte."""
        n = self._next()
        prev = _rev_hex(hash256(b"fake node: outside coin %d" % n))
        r, s = bytearray(sha256(b"r%d" % n)), bytearray(sha256(b"s%d" % n))
        r[0] = (r[0] & 0x3F) | 1             # strict DER without padding, low S
        s[0] = (s[0] & 0x3F) | 1
        dummy_sig = b"\x30\x44\x02\x20" + bytes(r) + b"\x02\x20" + bytes(s) + b"\x01"
        tx = Tx(2, [TxIn(prev, 0, push_bytes(dummy_sig) + push_bytes(self._stranger_pub),
                         0xFFFFFFFE)], outputs, 0)
        fee = tx.vsize
        self._outside[(prev, 0)] = Coin(sum(o.value for o in outputs) + fee, payer, None,
                                        outside=True)
        self._outside_txids.add(tx.txid)
        return tx

    def _place_outside(self, tx: Tx, confirmations: int):
        if confirmations < 0:
            raise ValueError("confirmations must not be negative")
        if confirmations == 0:
            self._add_to_mempool(tx, outside=True, via_rpc=False)
            return
        fee = self._outside[(tx.inputs[0].txid, 0)].value - sum(o.value for o in tx.outputs)
        block = self._new_block(self._net[-1], self.stranger_script, [tx], fees=fee)
        self._net.append(block.hash)
        self._extend_empty(confirmations - 1)
        self._sync()

    def _extend_empty(self, n: int):
        for _ in range(n):
            block = self._new_block(self._net[-1], self.stranger_script, [])
            self._net.append(block.hash)

    def _subsidy(self, height: int) -> int:
        halvings = height // NETWORKS[self.network]["halving"]
        return 0 if halvings >= 64 else (100 * COIN) >> halvings

    def _mtp(self, block_hash) -> int:
        """GetMedianTimePast: the median of the last 11 blocks' times."""
        times, h = [], block_hash
        while h is not None and len(times) < 11:
            b = self._blocks[h]
            times.append(b.time)
            h = b.prev
        times.sort()
        return times[len(times) // 2]

    def _new_block(self, prev_hash, to_script: bytes, txs, value=None, fees=None) -> Block:
        """A block on `prev_hash`: a coinbase with the height, the witness
        commitment, and `txs` (miner.cpp's CreateNewBlock)."""
        prev = self._blocks[prev_hash]
        height = prev.height + 1
        if fees is None:
            fees = sum(self._mempool[t.txid].fee for t in txs if t.txid in self._mempool)
        coinbase = Tx(2, [TxIn("00" * 32, 0xFFFFFFFF, push_int(height) + push_int(self._next()),
                               SEQUENCE_FINAL, [b"\x00" * 32])],
                      [TxOut(self._subsidy(height) + fees if value is None else value, to_script)], 0)
        wtxids = [b"\x00" * 32] + [_hex_rev(t.wtxid) for t in txs]
        commitment = hash256(merkle_root(wtxids) + b"\x00" * 32)
        coinbase.outputs.append(TxOut(0, b"\x6a\x24\xaa\x21\xa9\xed" + commitment))
        time_ = max(self._mtp(prev_hash) + 1, int(time.time()))
        block = Block(prev_hash, height, time_, self._counter & 0xFFFFFFFF, [coinbase] + list(txs))
        self._blocks[block.hash] = block
        return block

    def _template(self):
        """The mempool in an order a block can hold: parents first."""
        pending = set()
        for h in self._net[len(self._chain):]:
            pending.update(t.txid for t in self._blocks[h].txs[1:])
        order = sorted(self._mempool.values(),
                       key=lambda e: (len(self._ancestors(e.txid)), -e.fee * 10 ** 9 // max(e.vsize, 1),
                                      e.time, e.txid))
        return [e.tx for e in order if e.txid not in pending]

    # ---- the node follows the network ----

    def _sync(self):
        """Makes the node's chain the network's, but for its newest `lag`
        blocks: disconnects and connects, then puts the transactions of the
        blocks it left back into the mempool (UpdateMempoolForReorg)."""
        target = self._net[:len(self._net) - self._lag]
        common = 0
        while common < min(len(target), len(self._chain)) and target[common] == self._chain[common]:
            common += 1
        returned, left = [], len(self._chain) > common
        while len(self._chain) > common:
            returned = self._disconnect_tip().txs[1:] + returned
        for h in target[common:]:
            self._connect(self._blocks[h])
        if left:
            in_chain = {t.txid for h in self._chain[common:] for t in self._blocks[h].txs}
            for tx in returned:
                if tx.txid not in in_chain and tx.txid not in self._mempool:
                    self._readd(tx)
            self._remove_for_reorg()
        for txid in list(self._orphaned):    # left a block, and no mempool took it
            self._list_gone(txid)
        self._index_catch_up()

    def _connect(self, block: Block):
        undo = []
        for pos, tx in enumerate(block.txs):
            spent = []
            if pos:
                for inp in tx.inputs:
                    key = (inp.txid, inp.vout)
                    coin = self._utxo.pop(key, None)
                    if coin is None:
                        coin = self._outside.get(key)
                    if coin is None:
                        raise AssertionError("a block spends a coin the node lacks: %s:%d" % key)
                    spent.append(coin)
            undo.append(spent)
            if block.height == 0:
                continue                     # the genesis coinbase is no coin
            for n, out in enumerate(tx.outputs):
                if not is_unspendable(out.script):
                    self._utxo[(tx.txid, n)] = Coin(out.value, out.script, block.height, pos == 0)
        block.undo = undo
        block.rows = self._block_rows(block)
        block.connected_once = True
        self._chain.append(block.hash)
        # removeForBlock: the block's transactions leave, and what conflicts.
        listed = []
        for tx in block.txs[1:]:
            if tx.txid in self._mempool:
                self._remove_entry(tx.txid)
                if tx.txid in self._list:
                    listed.append(tx.txid)
                continue
            for inp in tx.inputs:
                other = self._spends.get((inp.txid, inp.vout))
                if other is not None:
                    self._remove_recursive(other, "conflict")
        for txid in self._orphaned_in_block(block):
            listed.append(txid)
        for txid in listed:
            self._list_confirming(txid, block)

    def _disconnect_tip(self) -> Block:
        block = self._blocks[self._chain[-1]]
        for pos in range(len(block.txs) - 1, -1, -1):
            tx = block.txs[pos]
            for n in range(len(tx.outputs)):
                self._utxo.pop((tx.txid, n), None)
            if pos:
                for inp, coin in zip(tx.inputs, block.undo[pos]):
                    if not coin.outside:
                        self._utxo[(inp.txid, inp.vout)] = coin
        self._chain.pop()
        if block.height <= self._index_tip:
            self._index_tip = block.height - 1
            self._index_sequence += 1
        for entry in self._list.values():
            if entry.state == "confirming" and entry.conf_hash == block.hash:
                self._orphaned.add(entry.txid)
        return block

    def _orphaned_in_block(self, block):
        """List entries whose block left the chain and that a new block holds."""
        found = [t.txid for t in block.txs[1:] if t.txid in self._orphaned]
        for txid in found:
            self._orphaned.discard(txid)
        return found

    def _index_catch_up(self):
        target = len(self._chain) - 1 - self._index_lag
        if self._index_tip > target:         # lag grew: the index cannot unwind
            target = self._index_tip
        while self._index_tip < target:
            self._index_tip += 1
            self._index_sequence += 1
            block = self._blocks[self._chain[self._index_tip]]
            for entry in list(self._list.values()):
                if entry.state == "confirming" and entry.conf_hash == block.hash:
                    self._list_remove(entry.txid, "confirmed", block.hash)

    # ---- the mempool ----

    def _coin(self, txid: str, vout: int, outside=False):
        """A coin for a mempool transaction (CCoinsViewMemPool): unspent in
        the chain, or an output of a mempool transaction."""
        coin = self._utxo.get((txid, vout))
        if coin is not None:
            return coin
        entry = self._mempool.get(txid)
        if entry is not None and vout < len(entry.tx.outputs):
            out = entry.tx.outputs[vout]
            return Coin(out.value, out.script, MEMPOOL_HEIGHT)
        if outside:
            return self._outside.get((txid, vout))
        return None

    def _ancestors(self, txid: str) -> set:
        seen, todo = set(), list(self._mempool[txid].parents) if txid in self._mempool else []
        while todo:
            t = todo.pop()
            if t in seen or t not in self._mempool:
                continue
            seen.add(t)
            todo.extend(self._mempool[t].parents)
        return seen

    def _children(self, txid: str):
        return [e.txid for e in self._mempool.values() if txid in e.parents]

    def _descendants(self, txid: str) -> set:
        seen, todo = set(), self._children(txid)
        while todo:
            t = todo.pop()
            if t not in seen:
                seen.add(t)
                todo.extend(self._children(t))
        return seen

    def _add_to_mempool(self, tx: Tx, outside: bool, via_rpc: bool, fee=None, coins=None):
        if coins is None:
            coins = [self._coin(i.txid, i.vout, outside=True) for i in tx.inputs]
        if fee is None:
            fee = sum(c.value for c in coins) - sum(o.value for o in tx.outputs)
        e = _Entry()
        e.tx, e.txid, e.fee, e.coins = tx, tx.txid, fee, coins
        e.sigop_cost = self._sigop_cost(tx, coins)
        e.weight = tx.weight
        e.vsize = (max(e.weight, e.sigop_cost * 20) + 3) // 4
        e.time, e.height = int(time.time()), len(self._chain) - 1
        e.parents = {i.txid for i in tx.inputs if i.txid in self._mempool}
        e.outside, e.via_rpc = outside, via_rpc
        self._mempool[e.txid] = e
        for inp in tx.inputs:
            self._spends[(inp.txid, inp.vout)] = e.txid
        self._mempool_sequence += 1
        self._list_added(e)

    def _remove_entry(self, txid: str):
        e = self._mempool.pop(txid)
        for inp in e.tx.inputs:
            if self._spends.get((inp.txid, inp.vout)) == txid:
                del self._spends[(inp.txid, inp.vout)]
        for other in self._mempool.values():
            other.parents.discard(txid)
        self._mempool_sequence += 1

    def _remove_recursive(self, txid: str, reason: str):
        for t in [txid] + sorted(self._descendants(txid)):
            if t in self._mempool:
                self._remove_entry(t)
                self._list_remove(t, reason)

    def _readd(self, tx: Tx) -> bool:
        """A transaction of a block that left the chain, back into the
        mempool if it is still valid there (no fee checks, as with
        bypass_limits)."""
        outside = tx.txid in self._outside_txids
        coins = []
        for inp in tx.inputs:
            if (inp.txid, inp.vout) in self._spends:
                return False
            coin = self._coin(inp.txid, inp.vout, outside=outside)
            if coin is None:
                return False
            coins.append(coin)
        if not outside:
            tip = len(self._chain) - 1
            for coin in coins:
                if coin.coinbase and tip + 1 - coin.height < self.coinbase_maturity:
                    return False
            if not self._is_final(tx):
                return False
        self._add_to_mempool(tx, outside, via_rpc=False, coins=coins)
        return True

    def _remove_for_reorg(self):
        """removeForReorg: what spends a coin that is gone or not mature."""
        tip = len(self._chain) - 1
        for txid in list(self._mempool):
            e = self._mempool.get(txid)
            if e is None:
                continue
            bad = False
            for inp in e.tx.inputs:
                coin = self._coin(inp.txid, inp.vout, outside=e.outside)
                if coin is None or (coin.coinbase and not e.outside
                                    and tip + 1 - coin.height < self.coinbase_maturity):
                    bad = True
            if bad:
                self._remove_recursive(txid, "reorg")

    def _is_final(self, tx: Tx) -> bool:
        """IsFinalTx for the next block, with the median time past."""
        if tx.locktime == 0:
            return True
        tip = len(self._chain) - 1
        limit = tip + 1 if tx.locktime < LOCKTIME_THRESHOLD else self._mtp(self._chain[-1])
        if tx.locktime < limit:
            return True
        return all(i.sequence == SEQUENCE_FINAL for i in tx.inputs)

    def _sigop_cost(self, tx: Tx, coins) -> int:
        """GetTransactionSigOpCost with the standard flags."""
        cost = sum(sigop_count(i.script, False) for i in tx.inputs) * 4
        cost += sum(sigop_count(o.script, False) for o in tx.outputs) * 4
        if tx.is_coinbase:
            return cost
        for inp, coin in zip(tx.inputs, coins):
            if coin is None:
                continue
            prev = coin.script
            redeem = None
            if solver(prev)[0] == "scripthash" and is_push_only(inp.script):
                pushes = [d for _op, d in _ops(inp.script)]
                if pushes:
                    redeem = pushes[-1]
                    cost += sigop_count(redeem, True) * 4
            for program_script in (prev, redeem):
                wp = witness_program(program_script) if program_script else None
                if wp and wp[0] == 0:
                    if len(wp[1]) == 20:
                        cost += 1
                    elif len(wp[1]) == 32 and inp.witness:
                        cost += sigop_count(inp.witness[-1], True)
        return cost

    def _check_tx(self, tx: Tx):
        """AcceptToMemoryPool's checks in its order (validation.cpp's
        MemPoolAccept::PreChecks, PolicyScriptChecks): the fee, or a
        _Refusal."""
        # CheckTransaction (consensus/tx_check.cpp)
        if not tx.inputs:
            raise _Refusal("bad-txns-vin-empty")
        if not tx.outputs:
            raise _Refusal("bad-txns-vout-empty")
        if tx.base_size * 4 > 4_000_000:
            raise _Refusal("bad-txns-oversize")
        total = 0
        for o in tx.outputs:
            if o.value < 0:
                raise _Refusal("bad-txns-vout-negative")
            if o.value > MAX_MONEY:
                raise _Refusal("bad-txns-vout-toolarge")
            total += o.value
            if total > MAX_MONEY:
                raise _Refusal("bad-txns-txouttotal-toolarge")
        outpoints = [(i.txid, i.vout) for i in tx.inputs]
        if len(set(outpoints)) != len(outpoints):
            raise _Refusal("bad-txns-inputs-duplicate")
        if tx.is_coinbase:
            if not 2 <= len(tx.inputs[0].script) <= 100:
                raise _Refusal("bad-cb-length")
            raise _Refusal("coinbase")
        if any(i.txid == "00" * 32 and i.vout == 0xFFFFFFFF for i in tx.inputs):
            raise _Refusal("bad-txns-prevout-null")
        # IsStandardTx (policy/policy.cpp)
        if not 1 <= tx.version <= 2:
            raise _Refusal("version")
        if tx.weight > MAX_STANDARD_TX_WEIGHT:
            raise _Refusal("tx-size")
        for inp in tx.inputs:
            if len(inp.script) > 1650:
                raise _Refusal("scriptsig-size")
            if not is_push_only(inp.script):
                raise _Refusal("scriptsig-not-pushonly")
        data_outputs = 0
        for o in tx.outputs:
            if not _is_standard_script(o.script, self.datacarrier):
                raise _Refusal("scriptpubkey")
            if solver(o.script)[0] == "nulldata":
                data_outputs += 1
            elif o.value < dust_threshold(o.script):
                raise _Refusal("dust")
        if data_outputs > 1:
            raise _Refusal("multi-op-return")
        if tx.base_size < MIN_STANDARD_TX_NONWITNESS_SIZE:
            raise _Refusal("tx-size-small")
        if not self._is_final(tx):
            raise _Refusal("non-final")
        if tx.txid in self._mempool:
            raise _Refusal("txn-already-in-mempool")
        for inp in tx.inputs:                # no replacement (-mempoolreplacement=0)
            if (inp.txid, inp.vout) in self._spends:
                raise _Refusal("txn-mempool-conflict")
        coins = []
        for inp in tx.inputs:
            coin = self._coin(inp.txid, inp.vout)
            if coin is None:
                if any((tx.txid, n) in self._utxo for n in range(len(tx.outputs))):
                    raise _Refusal("txn-already-known")
                raise _Refusal("bad-txns-inputs-missingorspent", missing=True)
            coins.append(coin)
        if not self._sequence_locks_ok(tx, coins):
            raise _Refusal("non-BIP68-final")
        # Consensus::CheckTxInputs (consensus/tx_verify.cpp)
        spend_height = len(self._chain)
        value_in = 0
        for coin in coins:
            if coin.coinbase and spend_height - coin.height < self.coinbase_maturity:
                raise _Refusal("bad-txns-premature-spend-of-coinbase",
                               "tried to spend coinbase at depth %d" % (spend_height - coin.height))
            value_in += coin.value
            if not 0 <= coin.value <= MAX_MONEY or value_in > MAX_MONEY:
                raise _Refusal("bad-txns-inputvalues-outofrange")
        if value_in < total:
            raise _Refusal("bad-txns-in-belowout", "value in (%s) < value out (%s)"
                           % (_format_money(value_in), _format_money(total)))
        fee = value_in - total
        # AreInputsStandard, IsWitnessStandard (policy/policy.cpp)
        for inp, coin in zip(tx.inputs, coins):
            kind = solver(coin.script)[0]
            if kind in ("nonstandard", "witness_unknown"):
                raise _Refusal("bad-txns-nonstandard-inputs")
            if kind == "scripthash":
                pushes = [d for _op, d in _ops(inp.script)]
                if not pushes or sigop_count(pushes[-1], True) > 15:
                    raise _Refusal("bad-txns-nonstandard-inputs")
        if tx.has_witness:
            for inp, coin in zip(tx.inputs, coins):
                if not inp.witness:
                    continue
                prev = coin.script
                if solver(prev)[0] == "scripthash":
                    pushes = [d for _op, d in _ops(inp.script)]
                    prev = pushes[-1] if pushes else b""
                if witness_program(prev) is None:
                    raise _Refusal("bad-witness-nonstandard")
        sigop_cost = self._sigop_cost(tx, coins)
        if sigop_cost > MAX_STANDARD_SIGOPS_COST:
            raise _Refusal("bad-txns-too-many-sigops", "%d" % sigop_cost)
        vsize = (max(tx.weight, sigop_cost * 20) + 3) // 4
        min_fee = _fee_for(MIN_RELAY_FEE, vsize)
        if fee < min_fee:
            raise _Refusal("min relay fee not met", "%d < %d" % (fee, min_fee))
        parents = sorted({i.txid for i in tx.inputs if i.txid in self._mempool},
                         key=_hex_rev)
        err = self._chain_limits(parents, vsize, ANCESTOR_LIMIT, DESCENDANT_LIMIT, 0)
        if err and (vsize > EXTRA_DESCENDANT_TX_SIZE_LIMIT or self._chain_limits(
                parents, vsize, 2, DESCENDANT_LIMIT + 1, EXTRA_DESCENDANT_TX_SIZE_LIMIT)):
            raise _Refusal("too-long-mempool-chain", err)
        # PolicyScriptChecks: the standard flags, then the mandatory ones.
        for i, coin in enumerate(coins):
            if solver(coin.script)[0] != "pubkeyhash":
                raise _Refusal("stand-in-checks-p2pkh-only",
                               "input %d spends a %s coin" % (i, solver(coin.script)[0]))
            err = run_p2pkh(tx, i, coin.script, standard=True)
            if err:
                if run_p2pkh(tx, i, coin.script, standard=False) is None:
                    raise _Refusal("non-mandatory-script-verify-flag (%s)" % _SCRIPT_ERRORS[err])
                raise _Refusal("mandatory-script-verify-flag-failed (%s)" % _SCRIPT_ERRORS[err])
        return fee, vsize, coins

    def _chain_limits(self, parents, vsize, limit_anc, limit_desc, extra_size):
        """CalculateMemPoolAncestors (txmempool.cpp): the error, or None."""
        staged = []
        for p in parents:
            staged.append(p)
            if len(staged) + 1 > limit_anc:
                return "too many unconfirmed parents [limit: %u]" % limit_anc
        ancestors, total = set(), vsize
        while staged:
            stage = staged.pop(0)
            ancestors.add(stage)
            e = self._mempool[stage]
            total += e.vsize
            desc = self._descendants(stage)
            desc_size = e.vsize + sum(self._mempool[d].vsize for d in desc)
            if desc_size + vsize > DESCENDANT_SIZE_LIMIT + extra_size:
                return "exceeds descendant size limit for tx %s [limit: %u]" % (
                    stage, DESCENDANT_SIZE_LIMIT + extra_size)
            if len(desc) + 1 + 1 > limit_desc:
                return "too many descendants for tx %s [limit: %u]" % (stage, limit_desc)
            if total > ANCESTOR_SIZE_LIMIT:
                return "exceeds ancestor size limit [limit: %u]" % ANCESTOR_SIZE_LIMIT
            for parent in sorted(e.parents, key=_hex_rev):
                if parent not in ancestors and parent not in staged:
                    staged.append(parent)
                    staged.sort(key=_hex_rev)
                if len(staged) + len(ancestors) + 1 > limit_anc:
                    return "too many unconfirmed ancestors [limit: %u]" % limit_anc
        return None

    def _sequence_locks_ok(self, tx: Tx, coins) -> bool:
        """CheckSequenceLocks for the next block (BIP 68)."""
        if (tx.version & 0xFFFFFFFF) < 2:
            return True
        tip = len(self._chain) - 1
        min_height = min_time = -1
        for inp, coin in zip(tx.inputs, coins):
            if inp.sequence & (1 << 31):
                continue
            height = tip + 1 if coin.height in (MEMPOOL_HEIGHT, None) else coin.height
            if inp.sequence & (1 << 22):
                anchor = self._chain[max(min(height - 1, tip), 0)]
                min_time = max(min_time, self._mtp(anchor) + ((inp.sequence & 0xFFFF) << 9) - 1)
            else:
                min_height = max(min_height, height + (inp.sequence & 0xFFFF) - 1)
        return min_height < tip + 1 and min_time < self._mtp(self._chain[-1])

    # ---- the index's rows (4.0's src/opreturn) ----

    def _brief(self, tx: Tx, spent, n_rows: int, block_time) -> _Brief:
        b = _Brief()
        b.txid, b.n_in, b.n_out, b.n_rows = tx.txid, len(tx.inputs), len(tx.outputs), n_rows
        b.vsize, b.block_time = tx.vsize, block_time
        if tx.is_coinbase:
            b.paid_by_kind, b.paid_by, b.fee = "coinbase", b"", None
        else:
            b.paid_by_kind, b.paid_by = "script", spent[0].script
            b.fee = sum(c.value for c in spent) - sum(o.value for o in tx.outputs)
        return b

    @staticmethod
    def _row_outputs(tx: Tx):
        skip = witness_commitment_index(tx)
        return [n for n, o in enumerate(tx.outputs)
                if o.script[:1] == bytes([OP_RETURN]) and n != skip]

    def _block_rows(self, block: Block):
        rows, n = [], 0
        for pos, tx in enumerate(block.txs):
            outs = self._row_outputs(tx)
            if not outs:
                continue
            brief = self._brief(tx, block.undo[pos], len(outs), block.time)
            for vout in outs:
                r = _Row()
                r.height, r.n, r.block, r.txpos, r.vout = block.height, n, block.hash, pos, vout
                r.value, r.script = tx.outputs[vout].value, tx.outputs[vout].script
                r.flags, r.data = opreturn_facts(r.script)
                r.brief, r.tx = brief, tx
                rows.append(r)
                n += 1
        return rows

    # ---- the list of unconfirmed OP_RETURN outputs ----

    def _new_list(self, first: bool):
        self._epoch = secrets.randbits(64)
        self._list = {}
        self._removals = []
        self._forgotten_up_to = 0
        self._list_sequence = 0
        self._orphaned = set()
        if not first:
            self._index_sequence = 1
            for e in sorted(self._mempool.values(), key=lambda e: (e.time, e.txid)):
                self._list_added(e)

    def _list_change(self, entry: _ListEntry):
        self._list_sequence += 1
        entry.sequence = self._list_sequence

    def _list_added(self, e: _Entry):
        outs = self._row_outputs(e.tx)
        if not outs:
            return
        entry = self._list.get(e.txid)
        if entry is not None:                # back from a block that left
            self._orphaned.discard(e.txid)
            entry.state, entry.conf_height, entry.conf_hash = "unconfirmed", None, None
            self._list_change(entry)
            return
        entry = _ListEntry()
        entry.txid, entry.first_seen, entry.state = e.txid, e.time, "unconfirmed"
        entry.conf_height = entry.conf_hash = entry.conf_since = None
        entry.brief = self._brief(e.tx, e.coins, len(outs), None)
        entry.outputs = [(n, e.tx.outputs[n]) for n in outs]
        self._list[e.txid] = entry
        self._list_change(entry)

    def _list_confirming(self, txid: str, block: Block):
        entry = self._list.get(txid)
        if entry is None:
            return
        entry.state, entry.conf_height, entry.conf_hash = "confirming", block.height, block.hash
        entry.conf_since = time.time()
        self._list_change(entry)

    def _list_remove(self, txid: str, reason: str, block_hash=None):
        if self._list.pop(txid, None) is None:
            return
        self._orphaned.discard(txid)
        self._list_sequence += 1
        self._removals.append((txid, self._list_sequence, reason, block_hash))
        if len(self._removals) > REMEMBERED_REMOVALS:
            self._forgotten_up_to = self._removals.pop(0)[1]

    def _list_gone(self, txid: str):
        entry = self._list.get(txid)
        if entry is not None and txid not in self._mempool and entry.state == "confirming" \
                and entry.conf_hash not in self._chain:
            self._list_remove(txid, "gone")
        self._orphaned.discard(txid)

    def _list_tick(self):
        """"mined": a block holds it, but the index had not recorded the
        block 30 seconds later."""
        now = time.time()
        for entry in list(self._list.values()):
            if entry.state == "confirming" and now - entry.conf_since >= MINED_AFTER:
                self._list_remove(entry.txid, "mined", entry.conf_hash)

    # ---- the RPC server (src/httprpc.cpp, src/rpc/server.cpp) ----

    def _write_cookie(self):
        """GenerateAuthCookie: "__cookie__:" and 64 hex digits, written to
        .cookie.tmp and renamed over .cookie."""
        os.makedirs(self.cookie_dir, exist_ok=True)
        self._cookie = "__cookie__:" + secrets.token_hex(32)
        path = os.path.join(self.cookie_dir, ".cookie")
        with open(path + ".tmp", "w", encoding="ascii") as f:
            f.write(self._cookie)
        os.replace(path + ".tmp", path)
        self.cookie_path = path

    def _authorized(self, header: str):
        if not header.startswith("Basic "):
            return None
        try:
            pair = base64.b64decode(header[6:].strip(), validate=False).decode("utf-8", "replace")
        except (ValueError, TypeError):
            return None
        user = pair.split(":", 1)[0] if ":" in pair else ""
        accepted = []
        if self.auth:
            accepted.append("%s:%s" % tuple(self.auth))
        if self._cookie:
            accepted.append(self._cookie)
        for good in accepted:
            if hmac.compare_digest(pair.encode("utf-8"), good.encode("utf-8")):
                return user
        return None

    @staticmethod
    def _send(h, status: int, body: bytes = b"", content_type=None, headers=()):
        h.send_response(status)
        if content_type:
            h.send_header("Content-Type", content_type)
        for k, v in headers:
            h.send_header(k, v)
        h.send_header("Content-Length", str(len(body)))
        h.send_header("Connection", "close")
        h.end_headers()
        h.wfile.write(body)
        h.close_connection = True

    def _serve(self, h):
        length = int(h.headers.get("Content-Length") or 0)
        body = h.rfile.read(length) if length > 0 else b""
        header = h.headers.get("Authorization")
        challenge = [("WWW-Authenticate", 'Basic realm="jsonrpc"')]
        if header is None:
            return self._send(h, 401, headers=challenge)
        if self._authorized(header) is None:
            time.sleep(0.25)                 # deters guessing, as Ferrite Core does
            return self._send(h, 401, headers=challenge)
        try:
            request = json.loads(body.decode("utf-8"), parse_float=JsonNum,
                                 parse_constant=self._no_constant)
        except (ValueError, UnicodeDecodeError):
            return self._error_reply(h, RpcError(-32700, "Parse error"), None)
        if isinstance(request, dict):
            rid = request.get("id")
            method = request.get("method")
            if isinstance(method, str):
                with self._lock:
                    self.calls.append((method, request.get("params", [])))
                    refused = self.whitelist is not None and method not in self.whitelist
                if refused:
                    return self._send(h, 403)
            try:
                result = self._execute(request)
            except RpcError as e:
                return self._error_reply(h, e, rid)
            body = (_json(_reply(result, None, rid)) + "\n").encode("utf-8")
            return self._send(h, 200, body, "application/json")
        if isinstance(request, list):
            with self._lock:
                whitelist = None if self.whitelist is None else set(self.whitelist)
                for item in request:
                    if isinstance(item, dict) and isinstance(item.get("method"), str):
                        self.calls.append((item["method"], item.get("params", [])))
            if whitelist is not None:
                for item in request:
                    if not isinstance(item, dict):
                        return self._error_reply(h, RpcError(-32600, "Invalid Request object"), None)
                    if not isinstance(item.get("method"), str):
                        return self._error_reply(
                            h, RpcError(-32700, "JSON value is not a string as expected"), None)
                    if item["method"] not in whitelist:
                        return self._send(h, 403)
            replies = []
            for item in request:
                rid = item.get("id") if isinstance(item, dict) else None
                try:
                    replies.append(_reply(self._execute(item), None, rid))
                except RpcError as e:
                    replies.append(_reply(None, {"code": e.code, "message": e.message}, rid))
            body = (_json(replies) + "\n").encode("utf-8")
            return self._send(h, 200, body, "application/json")
        return self._error_reply(h, RpcError(-32700, "Top-level object parse error"), None)

    @staticmethod
    def _no_constant(name):
        raise ValueError(name)

    def _error_reply(self, h, e: RpcError, rid):
        status = 400 if e.code == -32600 else 404 if e.code == -32601 else 500
        body = (_json(_reply(None, {"code": e.code, "message": e.message}, rid)) + "\n").encode("utf-8")
        self._send(h, status, body, "application/json")

    def _execute(self, request):
        """JSONRPCRequest::parse and CRPCTable::execute."""
        if not isinstance(request, dict):
            raise RpcError(-32600, "Invalid Request object")
        method = request.get("method")
        if method is None:
            raise RpcError(-32600, "Missing method")
        if not isinstance(method, str):
            raise RpcError(-32600, "Method must be a string")
        params = request.get("params")
        if params is None:
            params = []
        elif not isinstance(params, (list, dict)):
            raise RpcError(-32600, "Params must be an array or object")
        handler = getattr(self, "_rpc_" + method, None)
        if handler is None or method not in _ARGS or (method in _INDEX_CALLS and not self.index):
            raise RpcError(-32601, "Method not found")
        names, required = _ARGS[method]
        if isinstance(params, dict):
            params = self._named(params, names)
        if not required <= len(params) <= len(names):
            raise RpcError(-1, self._usage(method))
        scan = method == "scantxoutset" and params[0] == "start"
        if scan:
            # CoinsViewScanReserver: one scan at a time, which a slow scan shows.
            _type_check(params, ["string", "array"])
            if not self._scan_slot.acquire(blocking=False):
                raise RpcError(-8, 'Scan already in progress, use action "abort" or "status"')
            self._scan_abort = False
        try:
            delay = self._slow.get(method)
            if delay and (scan or method != "scantxoutset"):   # status and abort answer at once
                time.sleep(delay)
            with self._lock:
                try:
                    return handler(list(params))
                except RpcError:
                    raise
                except Exception as e:       # a fault of the stand-in: say so
                    raise RpcError(-32603, "stand-in fault in %s: %s: %s"
                                   % (method, type(e).__name__, e))
        finally:
            if scan:
                self._scan_slot.release()

    @staticmethod
    def _named(params: dict, names):
        """transformNamedArguments."""
        out, holes, left = [], 0, dict(params)
        for pattern in names:
            found = None
            for name in pattern.split("|"):
                if name in left:
                    found = left.pop(name)
                    break
            else:
                holes += 1
                continue
            out.extend([None] * holes)
            holes = 0
            out.append(found)
        if left:
            raise RpcError(-8, "Unknown named parameter " + next(iter(left)))
        return out

    @staticmethod
    def _usage(method: str) -> str:
        """The first line of the call's help, which Ferrite Core answers
        (whole) to a wrong number of arguments."""
        names, required = _ARGS[method]
        parts = [method]
        for i, name in enumerate(names):
            name = name.split("|")[0]
            parts.append(name if i < required else "( %s )" % name)
        return " ".join(parts) + "\n"

    # ---- the chain's calls (src/rpc/blockchain.cpp) ----

    def _tip(self) -> Block:
        return self._blocks[self._chain[-1]]

    def _active(self, block_hash) -> bool:
        b = self._blocks.get(block_hash)
        return b is not None and b.height < len(self._chain) and self._chain[b.height] == block_hash

    def _have_data(self, block: Block) -> bool:
        if not block.connected_once:
            return False                     # a header the node has not downloaded
        if self.pruned and block.height < len(self._chain) - MIN_BLOCKS_TO_KEEP:
            return False
        return True

    def _rpc_getblockcount(self, p):
        return len(self._chain) - 1

    def _rpc_getbestblockhash(self, p):
        return self._chain[-1]

    def _rpc_getblockhash(self, p):
        height = _get_int(p[0])
        if not 0 <= height < len(self._chain):
            raise RpcError(-8, "Block height out of range")
        return self._chain[height]

    def _rpc_getblockchaininfo(self, p):
        tip = self._tip()
        headers = len(self._net) - 1
        out = {"chain": self.network, "blocks": tip.height, "headers": headers,
               "bestblockhash": tip.hash, "difficulty": Float(4.656542373906925e-10),
               "mediantime": self._mtp(tip.hash),
               "verificationprogress": Float(1.0 if not self._lag else tip.height / max(headers, 1)),
               "initialblockdownload": self._lag > 0,
               "chainwork": "%064x" % (2 * (tip.height + 1)),
               "size_on_disk": sum(len(self._blocks[h].serialize()) for h in self._chain
                                   if self._have_data(self._blocks[h])),
               "pruned": self.pruned}
        if self.pruned:
            out["pruneheight"] = max(0, len(self._chain) - MIN_BLOCKS_TO_KEEP)
            out["automatic_pruning"] = True
            out["prune_target_size"] = 550 * 1024 * 1024
        softforks = {}
        for name in self.softforks:
            if name in ("bip34", "bip66", "bip65", "csv", "segwit"):
                softforks[name] = {"type": "buried", "active": True, "height": 0}
            else:
                softforks[name] = {"type": "bip9",
                                   "bip9": {"status": "active", "start_time": -1,
                                            "timeout": 9223372036854775807, "since": 0},
                                   "height": 0, "active": True}
        out["softforks"] = softforks
        out["warnings"] = ""
        return out

    def _rpc_getnetworkinfo(self, p):
        """src/rpc/net.cpp; no peers."""
        v = self.version
        if v % 100 == 0:
            text = "%d.%d.%d" % (v // 1000000, (v // 10000) % 100, (v // 100) % 100)
        else:
            text = "%d.%d.%d.%d" % (v // 1000000, (v // 10000) % 100, (v // 100) % 100, v % 100)
        services = 1 | 8 | 1024 | (1 << 23) | (1 << 24)
        names = ["NETWORK", "WITNESS", "NETWORK_LIMITED", "MWEB_LIGHT_CLIENT", "MWEB"]
        if self.pruned:
            services &= ~1
            names.remove("NETWORK")
        return {"version": v, "subversion": "/FerriteCore:%s/" % text,
                "protocolversion": self.protocolversion,
                "localservices": "%016x" % services, "localservicesnames": names,
                "localrelay": True, "timeoffset": 0, "networkactive": True,
                "connections": 0, "connections_in": 0, "connections_out": 0,
                "networks": [{"name": n, "limited": False, "reachable": n != "onion",
                              "proxy": "", "proxy_randomize_credentials": False}
                             for n in ("ipv4", "ipv6", "onion")],
                "relayfee": Amount(MIN_RELAY_FEE), "incrementalfee": Amount(1000),
                "localaddresses": [], "warnings": ""}

    def _rpc_getmempoolinfo(self, p):
        return {"loaded": True, "size": len(self._mempool),
                "bytes": sum(e.vsize for e in self._mempool.values()),
                "usage": sum(e.tx.size * 3 + 256 for e in self._mempool.values()),
                "maxmempool": 300_000_000, "mempoolminfee": Amount(MIN_RELAY_FEE),
                "minrelaytxfee": Amount(MIN_RELAY_FEE),
                "unbroadcastcount": sum(1 for e in self._mempool.values() if e.via_rpc)}

    def _rpc_estimatesmartfee(self, p):
        """src/rpc/mining.cpp: a quiet chain gives no estimate."""
        _type_check(p, ["number", "string"])
        target = _get_int(p[0])
        if target < 1 or target > 1008:
            raise RpcError(-8, "Invalid conf_target, must be between 1 and 1008")
        if len(p) > 1 and p[1] is not None and p[1].lower() not in ("unset", "economical", "conservative"):
            raise RpcError(-8, 'Invalid estimate_mode parameter, must be one of: '
                               '"unset", "economical", "conservative"')
        return {"errors": ["Insufficient data or no feerate found"], "blocks": 0}

    def _script_json(self, script: bytes, include_hex=True) -> dict:
        """ScriptPubKeyToUniv (src/core_write.cpp)."""
        kind, sol = solver(script)
        out = {"asm": script_to_asm(script)}
        if include_hex:
            out["hex"] = script.hex()
        if kind in ("nonstandard", "nulldata", "pubkey", "witness_mweb_pegin", "witness_mweb_hogaddr"):
            out["type"] = kind
            return out
        if kind == "multisig":
            addrs = [b58check_encode(bytes([NETWORKS[self.network]["p2pkh"]]) + hash160(k))
                     for k in sol[1:-1]]
            out["reqSigs"], out["type"], out["addresses"] = sol[0][0], kind, addrs
            return out
        address = script_to_address(script, self.network)
        if address is None:
            out["type"] = kind
            return out
        out["reqSigs"], out["type"], out["addresses"] = 1, kind, [address]
        return out

    def _tx_json(self, tx: Tx) -> dict:
        """TxToUniv with the hex, as getrawtransaction and getblock write it."""
        vin = []
        for inp in tx.inputs:
            item = {"ismweb": False}
            if tx.is_coinbase:
                item["coinbase"] = inp.script.hex()
            else:
                item["txid"], item["vout"] = inp.txid, inp.vout
                item["scriptSig"] = {"asm": script_to_asm(inp.script, True), "hex": inp.script.hex()}
            if inp.witness:
                item["txinwitness"] = [w.hex() for w in inp.witness]
            item["sequence"] = inp.sequence
            vin.append(item)
        vout = [{"ismweb": False, "value": Amount(o.value), "n": n,
                 "scriptPubKey": self._script_json(o.script)} for n, o in enumerate(tx.outputs)]
        return {"txid": tx.txid, "hash": tx.wtxid, "version": tx.version & 0xFFFFFFFF,
                "size": tx.size, "vsize": tx.vsize, "weight": tx.weight,
                "locktime": tx.locktime, "vin": vin, "vout": vout,
                "hex": tx.serialize(True).hex()}

    def _rpc_getblock(self, p):
        block_hash = _parse_hash_v(p[0], "blockhash")
        verbosity = 1
        if len(p) > 1 and p[1] is not None:
            verbosity = _get_int(p[1]) if _is_number(p[1]) else (1 if _get_bool(p[1]) else 0)
        block = self._blocks.get(block_hash)
        if block is None:
            raise RpcError(-5, "Block not found")
        if not block.connected_once:
            raise RpcError(-1, "Block not found on disk")
        if not self._have_data(block):
            raise RpcError(-1, "Block not available (pruned data)")
        if verbosity <= 0:
            return block.serialize().hex()
        active = self._active(block_hash)
        out = {"hash": block.hash,
               "confirmations": len(self._chain) - block.height if active else -1,
               "strippedsize": len(block.serialize(False)), "size": len(block.serialize()),
               "weight": len(block.serialize(False)) * 3 + len(block.serialize()),
               "height": block.height, "version": BLOCK_VERSION,
               "versionHex": "%08x" % BLOCK_VERSION, "merkleroot": _rev_hex(block.merkle),
               "tx": [self._tx_json(t) if verbosity >= 2 else t.txid for t in block.txs],
               "time": block.time, "mediantime": self._mtp(block.hash), "nonce": block.nonce,
               "bits": "%08x" % BLOCK_BITS, "difficulty": Float(4.656542373906925e-10),
               "chainwork": "%064x" % (2 * (block.height + 1)), "nTx": len(block.txs)}
        if block.prev:
            out["previousblockhash"] = block.prev
        if active and block.height + 1 < len(self._chain):
            out["nextblockhash"] = self._chain[block.height + 1]
        return out

    def _rpc_gettxout(self, p):
        txid = _parse_hash_v(p[0], "txid")
        n = _get_int(p[1])
        include_mempool = True if len(p) < 3 or p[2] is None else _get_bool(p[2])
        key = (txid, n & 0xFFFFFFFF)
        if include_mempool:
            coin = self._coin(*key)
            if coin is None or key in self._spends:
                return None
        else:
            coin = self._utxo.get(key)
            if coin is None:
                return None
        tip = self._tip()
        return {"bestblock": tip.hash,
                "confirmations": 0 if coin.height == MEMPOOL_HEIGHT else tip.height - coin.height + 1,
                "value": Amount(coin.value), "scriptPubKey": self._script_json(coin.script),
                "coinbase": coin.coinbase}

    def _rpc_getrawtransaction(self, p):
        """src/rpc/rawtransaction.cpp, without -txindex."""
        txid = _parse_hash_v(p[0], "parameter 1")
        if txid == self._genesis_txid:
            raise RpcError(-5, "The genesis block coinbase is not considered an ordinary "
                               "transaction and cannot be retrieved")
        verbose = False
        if len(p) > 1 and p[1] is not None:
            verbose = _get_int(p[1]) != 0 if _is_number(p[1]) else _get_bool(p[1])
        block = None
        if len(p) > 2 and p[2] is not None:
            block_hash = _parse_hash_v(p[2], "parameter 3")
            block = self._blocks.get(block_hash)
            if block is None:
                raise RpcError(-5, "Block hash not found")
        tx = None
        if block is not None:
            if not self._have_data(block):
                raise RpcError(-1, "Block not available")
            tx = next((t for t in block.txs if t.txid == txid), None)
            if tx is None:
                raise RpcError(-5, "No such transaction found in the provided block. "
                                   "Use gettransaction for wallet transactions.")
        else:
            entry = self._mempool.get(txid)
            if entry is None:
                raise RpcError(-5, "No such mempool transaction. Use -txindex or provide a block "
                                   "hash to enable blockchain transaction queries. Use "
                                   "gettransaction for wallet transactions.")
            tx = entry.tx
        if not verbose:
            return tx.serialize(True).hex()
        out = {}
        if block is not None:
            out["in_active_chain"] = self._active(block.hash)
        out.update(self._tx_json(tx))
        if block is not None:
            out["blockhash"] = block.hash
            if self._active(block.hash):
                out["confirmations"] = len(self._chain) - block.height
                out["time"] = out["blocktime"] = block.time
            else:
                out["confirmations"] = 0
        return out

    def _rpc_getrawmempool(self, p):
        verbose = False if not p or p[0] is None else _get_bool(p[0])
        with_sequence = False if len(p) < 2 or p[1] is None else _get_bool(p[1])
        if verbose and with_sequence:
            raise RpcError(-8, "Verbose results cannot contain mempool sequence values.")

        def score(e):                        # DepthAndScore: depth, fee rate, txid
            return (len(self._ancestors(e.txid)) + 1,
                    -e.fee / max(e.vsize, 1), [-b for b in _hex_rev(e.txid)])

        entries = sorted(self._mempool.values(), key=score)
        if not verbose:
            txids = [e.txid for e in entries]
            if with_sequence:
                return {"txids": txids, "mempool_sequence": self._mempool_sequence}
            return txids
        out = {}
        for e in entries:
            anc = self._ancestors(e.txid)
            desc = self._descendants(e.txid)
            anc_fee = e.fee + sum(self._mempool[a].fee for a in anc)
            desc_fee = e.fee + sum(self._mempool[d].fee for d in desc)
            replaceable = any(i.sequence <= 0xFFFFFFFD for i in e.tx.inputs) or any(
                any(i.sequence <= 0xFFFFFFFD for i in self._mempool[a].tx.inputs) for a in anc)
            out[e.txid] = {
                "fees": {"base": Amount(e.fee), "modified": Amount(e.fee),
                         "ancestor": Amount(anc_fee), "descendant": Amount(desc_fee)},
                "vsize": e.vsize, "weight": e.weight, "mwebweight": 0,
                "fee": Amount(e.fee), "modifiedfee": Amount(e.fee), "time": e.time,
                "height": e.height, "descendantcount": len(desc) + 1,
                "descendantsize": e.vsize + sum(self._mempool[d].vsize for d in desc),
                "descendantmwebweight": 0, "descendantfees": desc_fee,
                "ancestorcount": len(anc) + 1,
                "ancestorsize": e.vsize + sum(self._mempool[a].vsize for a in anc),
                "ancestormwebweight": 0, "ancestorfees": anc_fee, "wtxid": e.tx.wtxid,
                "depends": sorted(e.parents),
                "spentby": sorted(self._children(e.txid), key=_hex_rev),
                "bip125-replaceable": replaceable, "unbroadcast": e.via_rpc}
        return out

    def _rpc_scantxoutset(self, p):
        _type_check(p, ["string", "array"])
        action, running = p[0], self._scan_slot.locked() and p[0] != "start"
        if action == "status":
            return {"progress": 0} if running else None
        if action == "abort":
            if running:
                self._scan_abort = True
            return running
        if action != "start":
            raise RpcError(-8, "Invalid command")
        if len(p) < 2 or p[1] is None:
            raise RpcError(-1, "scanobjects argument is required for the start action")
        needles = set()
        for item in p[1]:
            if isinstance(item, str):
                desc = item
            elif isinstance(item, dict):
                if item.get("desc") is None:
                    raise RpcError(-8, "Descriptor needs to be provided in scan object")
                desc = _get_str(item["desc"])
            else:
                raise RpcError(-8, "Scan object needs to be either a string or an object")
            needles.add(self._descriptor_script(desc))
        found = sorted(((k, c) for k, c in self._utxo.items() if c.script in needles),
                       key=lambda kc: (_hex_rev(kc[0][0]), kc[0][1]))
        if self._scan_abort:                 # "abort" came while it waited
            found = []
        tip = self._tip()
        return {"success": not self._scan_abort,
                "txouts": 0 if self._scan_abort else len(self._utxo), "height": tip.height,
                "bestblock": tip.hash,
                "unspents": [{"txid": k[0], "vout": k[1], "scriptPubKey": c.script.hex(),
                              "desc": _infer_descriptor(c.script, self.network),
                              "amount": Amount(c.value), "height": c.height} for k, c in found],
                "total_amount": Amount(sum(c.value for _k, c in found))}

    def _descriptor_script(self, desc: str) -> bytes:
        """Parse with an optional checksum; addr() and raw() only."""
        if desc.count("#") > 1:
            raise RpcError(-5, "Multiple '#' symbols")
        body, _, check = desc.partition("#")
        if "#" in desc and len(check) != 8:
            raise RpcError(-5, "Expected 8 character checksum, not %u characters" % len(check))
        computed = descriptor_checksum(body)
        if not computed:
            raise RpcError(-5, "Invalid characters in payload")
        if "#" in desc and check != computed:
            raise RpcError(-5, "Provided checksum '%s' does not match computed checksum '%s'"
                           % (check, computed))
        if body.startswith("addr(") and body.endswith(")"):
            got = decode_address(body[5:-1], self.network)
            if got is None or got[0] != "script":
                raise RpcError(-5, "Address is not valid")
            return got[1]
        if body.startswith("raw(") and body.endswith(")"):
            if not _is_hex(body[4:-1]):
                raise RpcError(-5, "Raw script is not hex")
            return bytes.fromhex(body[4:-1])
        raise RpcError(-5, "stand-in reads addr() and raw() descriptors only")

    # ---- sending (src/rpc/rawtransaction.cpp, src/node/transaction.cpp) ----

    def _max_fee_rate(self, p):
        if len(p) > 1 and p[1] is not None:
            return _amount_from_value(p[1])
        return MAX_RAW_FEE_RATE

    def _rpc_testmempoolaccept(self, p):
        _type_check(p, ["array", None])
        if len(p[0]) != 1:
            raise RpcError(-8, "Array must contain exactly one raw transaction for now")
        raw = _get_str(p[0][0])
        tx = parse_tx(bytes.fromhex(raw)) if _is_hex(raw) else None
        if tx is None:
            raise RpcError(-22, "TX decode failed. Make sure the tx has at least one input.")
        rate = self._max_fee_rate(p)
        result = {"txid": tx.txid}
        try:
            fee, _vsize, _coins = self._check_tx(tx)
        except _Refusal as r:
            result["allowed"] = False
            result["reject-reason"] = "missing-inputs" if r.missing else r.reason
            return [result]
        max_fee = _fee_for(rate, tx.vsize) if rate else 0
        if max_fee and fee > max_fee:
            result["allowed"] = False
            result["reject-reason"] = "max-fee-exceeded"
            return [result]
        result["allowed"] = True
        result["vsize"] = tx.vsize
        result["fees"] = {"base": Amount(fee)}
        return [result]

    def _rpc_sendrawtransaction(self, p):
        _type_check(p, ["string", None])
        raw = p[0]
        tx = parse_tx(bytes.fromhex(raw)) if _is_hex(raw) else None
        if tx is None:
            raise RpcError(-22, "TX decode failed. Make sure the tx has at least one input.")
        rate = self._max_fee_rate(p)
        if any((tx.txid, n) in self._utxo for n in range(len(tx.outputs))):
            raise RpcError(-27, "Transaction already in block chain")
        if tx.txid not in self._mempool:
            try:
                fee, _vsize, coins = self._check_tx(tx)
            except _Refusal as r:
                raise RpcError(-25 if r.missing else -26, r.text())
            max_fee = _fee_for(rate, tx.vsize) if rate else 0
            if max_fee and fee > max_fee:
                raise RpcError(-25, "Fee exceeds maximum configured by user (e.g. -maxtxfee, maxfeerate)")
            self._add_to_mempool(tx, outside=False, via_rpc=True, fee=fee, coins=coins)
        return tx.txid

    def _rpc_generatetoaddress(self, p):
        """src/rpc/mining.cpp. Off regtest no block is found in maxtries."""
        n = _get_int(p[0])
        if len(p) > 2 and p[2] is not None:
            _get_int(p[2])
        got = decode_address(_get_str(p[1]), self.network)
        if got is None or got[0] != "script":
            raise RpcError(-5, "Error: Invalid address")
        if self.network != "regtest":
            return []
        return self.mine(max(n, 0), got[1])

    # ---- the index's calls (4.0's src/rpc/opreturn.cpp) ----

    def _live_tip(self) -> int:
        return min(self._index_tip, len(self._chain) - 1)

    def _rows_upto(self, live_tip: int):
        rows = []
        for h in self._chain[:live_tip + 1]:
            rows.extend(self._blocks[h].rows)
        return rows

    def _paid_by_json(self, brief: _Brief) -> dict:
        if brief.paid_by_kind == "script":
            out = {"type": "script"}
            address = script_to_address(brief.paid_by, self.network)
            if address:
                out["address"] = address
            out["script"] = brief.paid_by.hex()
            return out
        return {"type": brief.paid_by_kind}

    def _row_json(self, r: _Row, verbosity: int) -> dict:
        """RowToUniv."""
        b = r.brief
        out = {"txid": b.txid, "vout": r.vout, "height": r.height, "blockhash": r.block,
               "blocktime": b.block_time, "blockindex": r.txpos, "value": Amount(r.value),
               "script_size": len(r.script), "data_size": len(r.data), "flags": list(r.flags),
               "inputs": b.n_in, "outputs": b.n_out, "opreturns": b.n_rows, "vsize": b.vsize}
        if b.fee is not None:
            out["fee"] = Amount(b.fee)
        out["paid_by"] = self._paid_by_json(b)
        if verbosity >= 1:
            out["data"] = r.data.hex()
        if verbosity >= 2:
            out["script"] = r.script.hex()
        return out

    @staticmethod
    def _read_whole(v, lo: int, hi: int):
        """ReadWholeNumber: a JSON number without a fraction or exponent."""
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            return None
        return v

    def _parse_count(self, v):
        if v is None:
            return 100
        got = self._read_whole(v, 1, MAX_COUNT)
        if got is None:
            raise RpcError(-8, "count must be a whole number from 1 to %d" % MAX_COUNT)
        return got

    def _parse_verbosity(self, v):
        if v is None:
            return 1
        got = self._read_whole(v, 0, 2)
        if got is None:
            raise RpcError(-8, "verbosity must be 0, 1 or 2")
        return got

    def _parse_heights(self, lo, hi):
        message = ("from_height and to_height must be whole numbers from 0 to %d, and "
                   "from_height must not be above to_height" % MAX_HEIGHT_ARG)
        start, end = 0, None
        if lo is not None:
            start = self._read_whole(lo, 0, MAX_HEIGHT_ARG)
            if start is None:
                raise RpcError(-8, message)
        if hi is not None:
            end = self._read_whole(hi, 0, MAX_HEIGHT_ARG)
            if end is None or end < start:
                raise RpcError(-8, message)
        return start, end

    @staticmethod
    def _parse_order(v) -> bool:
        if v == "asc":
            return False
        if v == "desc":
            return True
        raise RpcError(-8, 'order must be "asc" or "desc"')

    @staticmethod
    def encode_cursor(desc: bool, height: int, row: int, block_hash: str) -> str:
        """The 42 bytes of opreturn/cursor.h as 84 hex digits."""
        return ("01" + ("01" if desc else "00") + "%08x" % max(height, 0) + "%08x" % row
                + block_hash.lower())

    @staticmethod
    def _decode_cursor(text: str):
        if len(text) != 84 or not _is_hex(text):
            return None
        raw = bytes.fromhex(text)
        if raw[0] != 1 or raw[1] & 0xFE:
            return None
        height = int.from_bytes(raw[2:6], "big")
        if height > MAX_HEIGHT_ARG:
            return None
        return bool(raw[1] & 1), height, int.from_bytes(raw[6:10], "big"), raw[10:].hex()

    def _parse_cursor(self, v, desc: bool):
        """ParseCursor: None, ("cursor", (h, row, hash)) or ("hash", hash)."""
        if v is None or v == "":
            return None
        if not isinstance(v, str):
            raise RpcError(-8, "cursor is not valid")
        got = self._decode_cursor(v)
        if got is not None:
            if got[0] != desc:
                raise RpcError(-8, "order does not match the cursor")
            return "cursor", got[1:]
        if len(v) == 64 and _is_hex(v):
            return "hash", v.lower()
        raise RpcError(-8, "cursor is not valid")

    def _check_cursor(self, arg, desc: bool):
        """CheckCursor: (behind, the cursor as passed or None)."""
        if arg is None:
            return False, None
        if arg[0] == "cursor":
            height, row, block_hash = arg[1]
            passed = (height, row, block_hash)
        else:
            block_hash, height, passed = arg[1], None, None
            known = self._blocks.get(block_hash)
            if known is not None:
                height = known.height
                passed = (height, CURSOR_ROW_DESC_DONE if desc else CURSOR_ROW_ASC_DONE, block_hash)
        if height is not None and height < len(self._chain) and self._chain[height] == block_hash:
            return False, passed
        known = self._blocks.get(block_hash)
        if known is not None and height is not None and known.height == height \
                and self._descends_from_tip(known):
            return True, passed              # the node has not connected it yet
        if arg[0] == "cursor" and known is None and height > len(self._chain) - 1:
            return True, passed              # it lost its newest blocks
        raise RpcError(-5, "Cursor block is not in the active chain")

    def _descends_from_tip(self, block: Block) -> bool:
        h = block.hash
        while h is not None:
            b = self._blocks[h]
            if b.height == len(self._chain) - 1:
                return h == self._chain[-1]
            h = b.prev
        return False

    def _page(self, desc, start, lo, hi, count, verbosity, search=None):
        """PageReader over a snapshot without gaps or pending rows."""
        page = {"rows": [], "dealt": False, "dealt_end": 0, "position": start, "more": False,
                "scanned": 0, "partial": 0}
        h0, n0 = start
        if desc:
            first = h0 - 1 if n0 == CURSOR_ROW_DESC_DONE else h0
        else:
            first = h0 + 1 if n0 == CURSOR_ROW_ASC_DONE else h0
        page["first"] = first
        if (desc and first < lo) or (not desc and first > hi):
            return page
        rows = [r for r in self._rows_upto(self._live_tip())
                if (lo <= r.height <= first if desc else first <= r.height <= hi)]
        if desc:
            rows = [r for r in reversed(rows) if (r.height, r.n) < start]
        else:
            rows = [r for r in rows if (r.height, r.n) > start]
        used = 0

        def deal(height):
            if page["dealt"]:
                page["dealt_end"] = min(page["dealt_end"], height) if desc else max(page["dealt_end"], height)
            else:
                page["dealt_end"], page["dealt"] = height, True

        for r in rows:
            if search is not None:
                match = self._examine(search["filter"], r)
                if match != "yes":
                    if match == "unknown":
                        page["partial"] += 1
                    deal(r.height)
                    page["position"] = (r.height, r.n)
                    page["scanned"] += 1
                    if page["scanned"] >= search["maxscan"]:
                        page["more"] = True
                        return page
                    continue
            cost = ((len(r.script) if verbosity >= 1 else 0) + (len(r.data) if verbosity >= 2 else 0)
                    + (len(r.brief.paid_by) if r.brief.paid_by_kind == "script" else 0))
            if page["rows"] and used + cost > MAX_ANSWER_BYTES:
                page["more"] = True
                return page
            used += cost
            deal(r.height)
            page["position"] = (r.height, r.n)
            page["rows"].append(r)
            if search is not None:
                page["scanned"] += 1
            if len(page["rows"]) >= count:
                page["more"] = True
                return page
            if search is not None and page["scanned"] >= search["maxscan"]:
                page["more"] = True
                return page
        end = lo if desc else hi
        deal(end)
        page["position"] = (end, CURSOR_ROW_DESC_DONE if desc else CURSOR_ROW_ASC_DONE)
        return page

    def _list_answer(self, p, search=None):
        """listopreturns, and with a filter searchopreturns (AnswerFromOneChain)."""
        offset = 1 if search is not None else 0
        desc = self._parse_order(p[offset] if len(p) > offset else None)
        cursor = self._parse_cursor(p[offset + 1] if len(p) > offset + 1 else None, desc)
        count = self._parse_count(p[offset + 2] if len(p) > offset + 2 else None)
        lo, to = self._parse_heights(p[offset + 3] if len(p) > offset + 3 else None,
                                     p[offset + 4] if len(p) > offset + 4 else None)
        verbosity = self._parse_verbosity(p[offset + 5] if len(p) > offset + 5 else None)
        if search is not None:
            search["maxscan"] = 100_000
            if len(p) > 7 and p[7] is not None:
                got = self._read_whole(p[7], 1, MAX_MAXSCAN)
                if got is None:
                    raise RpcError(-8, "maxscan must be a whole number from 1 to %d" % MAX_MAXSCAN)
                search["maxscan"] = got
        behind, passed = self._check_cursor(cursor, desc)
        live_tip = self._live_tip()
        node_height = len(self._chain) - 1
        answer = {}
        if live_tip >= 0:
            answer["tip"] = {"height": live_tip, "hash": self._chain[live_tip]}
        if behind:
            answer.update({"rows": [], "gaps": [],
                           "waiting": {"reason": "node_behind", "height": node_height + 1}})
            if search is not None:
                answer.update({"scanned": 0, "partial": 0})
            answer["more"] = False
            if passed:
                answer["next"] = self.encode_cursor(desc, *passed)
            return answer
        hi = min(to if to is not None else MAX_HEIGHT_ARG, live_tip)
        if desc:
            start = (hi, 0xFFFFFFFF)
            if passed:
                start = min(start, (passed[0], passed[1]))
        else:
            start = (lo - 1, CURSOR_ROW_ASC_DONE)
            if passed:
                start = max(start, (passed[0], passed[1]))
        page = self._page(desc, start, lo, hi, count, verbosity, search)
        if page["dealt"]:
            answer["range"] = {"from": page["dealt_end"] if desc else page["first"],
                               "to": page["first"] if desc else page["dealt_end"]}
        answer["rows"] = [self._row_json(r, verbosity) for r in page["rows"]]
        answer["gaps"] = []
        waiting = None
        if not desc and not page["more"] and not (to is not None and to <= live_tip):
            height = max(page["first"], live_tip + 1)
            if not (height > node_height or (to is not None and height > to)):
                waiting = height
        if waiting is not None:
            answer["waiting"] = {"reason": "pending", "height": waiting}
        if search is not None:
            answer["scanned"], answer["partial"] = page["scanned"], page["partial"]
        answer["more"] = page["more"]
        position = None
        if desc:
            if page["more"]:
                position = page["position"]
        elif page["dealt"]:
            position = page["position"]
        elif passed:
            answer["next"] = self.encode_cursor(desc, *passed)
        else:
            position = (min(lo - 1, live_tip), CURSOR_ROW_ASC_DONE)
        if position is not None and position[0] >= 0:
            answer["next"] = self.encode_cursor(desc, position[0], position[1],
                                                self._chain[position[0]])
        return answer

    def _rpc_getopreturninfo(self, p):
        self._list_tick()
        live_tip = self._live_tip()
        node_tip = len(self._chain) - 1
        rows = self._rows_upto(live_tip)
        out = {"state": "running", "synced": live_tip == node_tip,
               "initialblockdownload": self._lag > 0, "pruned": self.pruned}
        if live_tip >= 0:
            out["tip"] = {"height": live_tip, "hash": self._chain[live_tip]}
        out["node_tip"] = {"height": node_tip, "hash": self._chain[-1]}
        if live_tip >= 0:
            out["lowest_height"] = 0
        out.update({"gaps": [], "gaps_truncated": False, "rows": len(rows),
                    "transactions": len({r.brief.txid for r in rows}),
                    "blocks": len({r.block for r in rows}),
                    "size_on_disk": 16384 + sum(len(r.script) + 96 for r in rows),
                    "max_size": 1024 * 1024 * 1024 if self.pruned else 0,
                    "read_errors": 0, "sequence": self._index_sequence,
                    "mempool": {"enabled": True, "epoch": "%016x" % self._epoch,
                                "transactions": len(self._list),
                                "rows": sum(len(e.outputs) for e in self._list.values()),
                                "dropped": 0, "sequence": self._list_sequence}})
        return out

    def _rpc_listopreturns(self, p):
        return self._list_answer(p)

    def _rpc_searchopreturns(self, p):
        filt = self._parse_filter(p[0])
        return self._list_answer(p, {"filter": filt})

    def _parse_filter(self, value):
        """ParseFilter: the keys first, then their values in the help's order."""
        keys = ["contains", "prefix", "text", "paid_by", "min_data_size", "max_data_size",
                "flags", "not_flags"]
        if not isinstance(value, dict) or not value:
            raise RpcError(-8, "filter must be an object with at least one key")
        if any(k not in keys for k in value):
            raise RpcError(-8, "filter has an unknown or repeated key")
        bytes_msg = ("contains and prefix must be hex strings of 1 to %d bytes, and text a "
                     "string of 1 to %d bytes" % (MAX_NEEDLE_SIZE, MAX_NEEDLE_SIZE))
        out = {"contains": []}
        for key in ("contains", "prefix"):
            if key in value:
                v = value[key]
                if not isinstance(v, str) or not _is_hex(v) or len(v) > 2 * MAX_NEEDLE_SIZE:
                    raise RpcError(-8, bytes_msg)
                if key == "contains":
                    out["contains"].append(bytes.fromhex(v))
                else:
                    out["prefix"] = bytes.fromhex(v)
        if "text" in value:
            v = value["text"]
            if not isinstance(v, str) or not 1 <= len(v.encode("utf-8")) <= MAX_NEEDLE_SIZE:
                raise RpcError(-8, bytes_msg)
            out["contains"].append(v.encode("utf-8"))
        if "paid_by" in value:
            v = value["paid_by"]
            got = decode_address(v, self.network) if isinstance(v, str) else None
            if got is not None and got[0] == "mweb":
                raise RpcError(-5, "paid_by is an MWEB address, which no transparent input spends")
            if got is not None:
                out["paid_by"] = got[1]
            elif isinstance(v, str) and _is_hex(v) and len(v) <= 20_000:
                out["paid_by"] = bytes.fromhex(v)
            else:
                raise RpcError(-5, "paid_by is not a valid address or hex script")
        sizes_msg = ("min_data_size and max_data_size must be whole numbers from 0 to %d, and "
                     "min_data_size must not be above max_data_size" % MAX_DATA_SIZE_ARG)
        lo, hi = 0, 0xFFFFFFFF
        for key in ("min_data_size", "max_data_size"):
            if key in value:
                got = self._read_whole(value[key], 0, MAX_DATA_SIZE_ARG)
                if got is None:
                    raise RpcError(-8, sizes_msg)
                if key == "min_data_size":
                    lo = got
                else:
                    hi = got
        if lo > hi:
            raise RpcError(-8, sizes_msg)
        out["min"], out["max"] = lo, hi
        flags_msg = ("flags and not_flags must be non-empty arrays holding only: "
                     + ", ".join(FLAG_NAMES))
        for key in ("flags", "not_flags"):
            if key in value:
                v = value[key]
                if not isinstance(v, list) or not v or any(f not in FLAG_NAMES for f in v):
                    raise RpcError(-8, flags_msg)
                out[key] = set(v)
        return out

    @staticmethod
    def _examine(filt, r: _Row) -> str:
        """Examine: "yes", "no" or "unknown" (data beyond the searched head)."""
        if "paid_by" in filt and (r.brief.paid_by_kind != "script" or r.brief.paid_by != filt["paid_by"]):
            return "no"
        if not filt["min"] <= len(r.data) <= filt["max"]:
            return "no"
        if "flags" in filt and not filt["flags"] <= set(r.flags):
            return "no"
        if "not_flags" in filt and filt["not_flags"] & set(r.flags):
            return "no"
        if "prefix" in filt or filt["contains"]:
            head = opreturn_facts(r.script[:SEARCHED_SCRIPT_BYTES])[1] \
                if len(r.script) > SEARCHED_SCRIPT_BYTES else r.data
            whole = len(head) == len(r.data)
            if "prefix" in filt and not head.startswith(filt["prefix"]):
                return "no" if whole or len(head) >= len(filt["prefix"]) else "unknown"
            for needle in filt["contains"]:
                if needle not in head:
                    return "no" if whole else "unknown"
        return "yes"

    def _rpc_getblockopreturns(self, p):
        if not isinstance(p[0], str) or len(p[0]) != 64 or not _is_hex(p[0]):
            raise RpcError(-8, "blockhash must be 64 hex digits")
        block_hash = p[0].lower()
        verbosity = self._parse_verbosity(p[1] if len(p) > 1 else None)
        block = self._blocks.get(block_hash)
        if block is None:
            raise RpcError(-5, "Block not found")
        if not self._active(block_hash):
            raise RpcError(-5, "Block is not in the active chain")
        recorded = block.height <= self._live_tip()
        out = {"hash": block.hash, "height": block.height, "time": block.time,
               "confirmations": len(self._chain) - block.height, "nTx": len(block.txs),
               "recorded": recorded}
        rows = []
        if recorded:
            out["opreturns"] = len(block.rows)
            used = 0
            for r in block.rows[:MAX_COUNT]:
                cost = ((len(r.script) if verbosity >= 1 else 0) + (len(r.data) if verbosity >= 2 else 0)
                        + (len(r.brief.paid_by) if r.brief.paid_by_kind == "script" else 0))
                if rows and used + cost > MAX_ANSWER_BYTES:
                    break
                used += cost
                rows.append(r)
        else:
            out["reason"] = "pending"
        out["rows"] = [self._row_json(r, verbosity) for r in rows]
        more = bool(rows) and len(rows) < len(block.rows)
        out["more"] = more
        if more:
            out["next"] = self.encode_cursor(False, block.height, rows[-1].n, block.hash)
        if verbosity >= 2 and recorded and block.rows:
            txids = [_hex_rev(t.txid) for t in block.txs]
            holders = {r.brief.txid for r in block.rows}
            out["proof"] = (block.header() + partial_merkle_tree(
                txids, [t.txid in holders for t in block.txs])).hex()
        return out

    def _prevout_json(self, coin, coinbase_input: bool) -> dict:
        if coinbase_input:
            return {"state": "none"}
        out = {"state": "known", "value": Amount(coin.value)}
        address = script_to_address(coin.script, self.network)
        if address:
            out["address"] = address
        out["script"] = coin.script.hex()
        out["script_size"] = len(coin.script)
        if coin.height not in (None, MEMPOOL_HEIGHT):
            out["height"] = coin.height
        out["coinbase"] = coin.coinbase
        return out

    def _tx_view_json(self, tx: Tx, coins, verbosity, block=None, txpos=None, brief=None) -> dict:
        """TxViewToUniv."""
        out = {"txid": tx.txid,
               "confirmations": len(self._chain) - block.height if block else 0}
        if block is not None:
            out.update({"height": block.height, "blockhash": block.hash,
                        "blocktime": block.time, "blockindex": txpos})
        outs = self._row_outputs(tx)
        out.update({"version": tx.version, "locktime": tx.locktime, "size": tx.size,
                    "weight": tx.weight, "coinbase": tx.is_coinbase, "hogex": False,
                    "pegin": False, "inputs": len(tx.inputs), "outputs": len(tx.outputs),
                    "opreturns": len(outs), "vsize": tx.vsize})
        if brief.fee is not None:
            out["fee"] = Amount(brief.fee)
        out["paid_by"] = self._paid_by_json(brief)
        rows, used = [], len(brief.paid_by) if brief.paid_by_kind == "script" else 0
        more = False
        for n in outs:
            if len(rows) >= MAX_COUNT:
                more = True
                break
            script = tx.outputs[n].script
            flags, data = opreturn_facts(script)
            cost = (len(script) if verbosity >= 1 else 0) + (len(data) if verbosity >= 2 else 0)
            if rows and used + cost > MAX_ANSWER_BYTES:
                more = True
                break
            used += cost
            row = {"vout": n, "value": Amount(tx.outputs[n].value), "script_size": len(script),
                   "data_size": len(data), "flags": flags}
            if verbosity >= 1:
                row["data"] = data.hex()
            if verbosity >= 2:
                row["script"] = script.hex()
            rows.append(row)
        out["rows"], out["more"] = rows, more
        if verbosity >= 2:
            out["hex"] = tx.serialize(False).hex()
            out["prevouts"] = [self._prevout_json(c, tx.is_coinbase) for c in coins[:1000]] \
                if not tx.is_coinbase else [{"state": "none"}]
        return out

    def _rpc_gettxopreturns(self, p):
        if not isinstance(p[0], str) or len(p[0]) != 64 or not _is_hex(p[0]):
            raise RpcError(-8, "txid must be 64 hex digits")
        txid = p[0].lower()
        verbosity = self._parse_verbosity(p[1] if len(p) > 1 else None)
        for r in self._rows_upto(self._live_tip()):
            if r.brief.txid == txid:
                block = self._blocks[r.block]
                return self._tx_view_json(r.tx, block.undo[r.txpos], verbosity, block, r.txpos, r.brief)
        entry = self._mempool.get(txid)
        if entry is not None and self._row_outputs(entry.tx):
            # The coins as they are now: a parent may have been mined meanwhile.
            coins = [self._coin(i.txid, i.vout, outside=entry.outside) or old
                     for i, old in zip(entry.tx.inputs, entry.coins)]
            brief = self._brief(entry.tx, coins, 0, None)
            return self._tx_view_json(entry.tx, coins, verbosity, brief=brief)
        if self._live_tip() != len(self._chain) - 1:
            raise RpcError(-5, "No such transaction with OP_RETURN outputs in the OP_RETURN index "
                               "or the mempool; the OP_RETURN index has not read every block yet, "
                               "see getopreturninfo")
        raise RpcError(-5, "No such transaction with OP_RETURN outputs in the OP_RETURN index or "
                           "the mempool")

    def _rpc_getmempoolopreturns(self, p):
        since = 0
        if p and p[0] is not None:
            since = self._read_whole(p[0], 0, MAX_SINCE)
            if since is None:
                raise RpcError(-8, "since must be a whole number from 0 to %d" % MAX_SINCE)
        count = self._parse_count(p[1] if len(p) > 1 else None)
        verbosity = self._parse_verbosity(p[2] if len(p) > 2 else None)
        self._list_tick()
        resync = since > 0 and (since < self._forgotten_up_to or since > self._list_sequence)
        entries, removals, nxt, more = [], [], since, False
        if resync:
            more = self._list_sequence > 0
            nxt = 0
        else:
            changed = sorted((e for e in self._list.values() if e.sequence > since),
                             key=lambda e: e.sequence)
            gone = [] if since == 0 else [r for r in self._removals if r[1] > since]
            outputs = used = 0
            i = j = 0
            while i < len(changed) or j < len(gone):
                if j >= len(gone) or (i < len(changed) and changed[i].sequence < gone[j][1]):
                    e = changed[i]
                    cost = sum(self._list_output_bytes(e, o, verbosity) for o in e.outputs)
                    if since and entries and (outputs + len(e.outputs) > count
                                              or used + cost > MAX_ANSWER_BYTES):
                        break
                    outputs += len(e.outputs)
                    used += cost
                    entries.append(e)
                    nxt = e.sequence
                    i += 1
                else:
                    if len(removals) >= MAX_ANSWER_REMOVALS:
                        break
                    removals.append(gone[j])
                    nxt = gone[j][1]
                    j += 1
            more = i < len(changed) or j < len(gone)
            if not more:
                nxt = self._list_sequence
        rows = []
        for e in entries:
            for n, out in e.outputs:
                rows.append(self._list_row_json(e, n, out, verbosity))
        removed = []
        for txid, seq, reason, block_hash in removals:
            item = {"txid": txid, "sequence": seq, "reason": reason}
            if reason in ("confirmed", "mined"):
                item["blockhash"] = block_hash
            removed.append(item)
        return {"epoch": "%016x" % self._epoch, "resync": resync,
                "transactions": len(self._list), "dropped": 0, "rows": rows,
                "removed": removed, "more": more, "next": nxt}

    @staticmethod
    def _list_output_bytes(e: _ListEntry, item, verbosity) -> int:
        _n, out = item
        kept = min(len(out.script), LIST_SCRIPT_HEAD)
        data_size = len(opreturn_facts(out.script)[1])
        return ((len(e.brief.paid_by) if e.brief.paid_by_kind == "script" else 0)
                + (kept if verbosity >= 1 else 0) + (min(data_size, kept) if verbosity >= 2 else 0))

    def _list_row_json(self, e: _ListEntry, n: int, out: TxOut, verbosity) -> dict:
        """MempoolRowToUniv."""
        flags, data = opreturn_facts(out.script)
        head = out.script[:LIST_SCRIPT_HEAD]
        row = {"txid": e.txid, "vout": n, "sequence": e.sequence, "time": e.first_seen,
               "state": e.state}
        if e.state == "confirming":
            row["height"], row["blockhash"] = e.conf_height, e.conf_hash
        row.update({"pegin": False, "truncated": len(out.script) > len(head),
                    "value": Amount(out.value), "script_size": len(out.script),
                    "data_size": len(data), "flags": flags, "inputs": e.brief.n_in,
                    "outputs": e.brief.n_out, "opreturns": e.brief.n_rows,
                    "vsize": e.brief.vsize})
        if e.brief.fee is not None:
            row["fee"] = Amount(e.brief.fee)
        row["paid_by"] = self._paid_by_json(e.brief)
        if verbosity >= 1:
            row["data"] = (data if len(head) == len(out.script) else
                           self._head_data(head, flags)).hex()
        if verbosity >= 2:
            row["script"] = head.hex()
        return row

    @staticmethod
    def _head_data(head: bytes, whole_flags) -> bytes:
        """ParseOpReturnPrefix's data: the pushes the head holds, or every
        byte after OP_RETURN."""
        if "push_only" not in whole_flags:
            return head[1:]
        data, pc = bytearray(), 1
        while pc < len(head):
            op = head[pc]
            pc += 1
            if op > OP_PUSHDATA4:
                continue
            n = op
            if op >= OP_PUSHDATA1:
                width = {OP_PUSHDATA1: 1, OP_PUSHDATA2: 2, OP_PUSHDATA4: 4}[op]
                if len(head) - pc < width:
                    break
                n = int.from_bytes(head[pc:pc + width], "little")
                pc += width
            if op != OP_0:
                data += head[pc:pc + n]
            pc += n
        return bytes(data)
