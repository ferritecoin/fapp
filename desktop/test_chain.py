#!/usr/bin/env python3
"""The chain core (23.0): Ferrite Core's own vectors, BIP 173's, and the
app's transactions checked by a P2PKH check written here.

    python3 desktop/test_chain.py main.py

Runs without a display (main.py imports with no window). It reads, from
desktop/vectors/ (Ferrite Core 3.3.0's test data, MIT, see the README
there): every case of sighash.json, the 16 cases of tx_valid.json that
spend a P2PKH-style output (each signature read with der_decode and
verified with the app's verifiers over tx_sighash, by a small script
evaluator below), and base58_encode_decode.json. BIP 173's valid and
invalid strings are written in below from the BIP's text as known to its
writer (they are not copied from a file). Then the app against itself:
every builder both ways; a payment and a post built, signed and checked
input by input by this file's own P2PKH check (its own parser and
SIGHASH_ALL, the `cryptography` package's ECDSA, and BIP 66's DER rules
written from the BIP); sizes; fee, dust and coinbase edges; amounts;
the rules; a post's cleaning and kind; and that the chain core's section
names nothing outside itself and the crypto core.
"""
import builtins
import hashlib
import importlib.util
import json
import os
import re
import symtable
import sys
import tempfile
from pathlib import Path

os.environ.update({"KIVY_WINDOW": "none", "KIVY_DPI": "160",
                   "KIVY_METRICS_DENSITY": "1", "KIVY_METRICS_FONTSCALE": "1",
                   "KIVY_NO_ARGS": "1", "KIVY_NO_CONSOLELOG": "1",
                   "KIVY_NO_FILELOG": "1"})
os.environ["HOME"] = tempfile.mkdtemp(prefix="fext-chain-")
os.environ["USERPROFILE"] = os.environ["HOME"]
os.environ["FEXT_SERVER_HOST"] = "127.0.0.1:1"     # never a real relay

from cryptography.exceptions import InvalidSignature           # noqa: E402
from cryptography.hazmat.primitives import hashes              # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec       # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import \
    Prehashed                                                  # noqa: E402

MAIN = Path(sys.argv[1] if len(sys.argv) > 1 else "main.py").resolve()
VECTORS = Path(__file__).resolve().parent / "vectors"
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("  [PASS] " if cond else "  [FAIL] ") + name
          + (f" — {detail}" if detail and not cond else ""))


def check_each(name, results):
    """One check for each (label, ok) of a list of vectors, said in one
    line: the failures' labels, if any."""
    bad = [label for label, ok in results if not ok]
    for label, ok in results:
        RESULTS.append((f"{name}: {label}", bool(ok)))
    print(("  [PASS] " if not bad else "  [FAIL] ") +
          f"{name}: {len(results) - len(bad)} of {len(results)}" +
          (f" — failed: {bad[:8]}" if bad else ""))


def refused(fn, *args, **kw):
    """The ValueError's words when fn refuses, else None."""
    try:
        fn(*args, **kw)
    except ValueError as exc:
        return str(exc) or "ValueError"
    return None


def section(title):
    print(f"\n{title}")


spec = importlib.util.spec_from_file_location("fext_chain_main", MAIN)
M = importlib.util.module_from_spec(spec)
sys.modules["fext_chain_main"] = M
spec.loader.exec_module(M)
MAINNET, REGTEST = M.CHAIN_PARAMS["main"], M.CHAIN_PARAMS["regtest"]
N = M._N

# =============================================================================
section("Ferrite Core's sighash.json: the legacy signature hash")
cases = json.loads((VECTORS / "sighash.json").read_text())[1:]
results, trips = [], []
for n, (raw, script, index, hashtype, want) in enumerate(cases):
    tx = M.tx_parse(raw)
    got = M.tx_sighash(tx, index, bytes.fromhex(script), hashtype)
    results.append((f"#{n}", got[::-1].hex() == want))
    trips.append((f"#{n}", M.tx_bytes(tx) == bytes.fromhex(raw) and
                   M.tx_id(raw) == hashlib.sha256(hashlib.sha256(
                       bytes.fromhex(raw)).digest()).digest()[::-1].hex()))
check("sighash.json holds its 500 cases", len(cases) == 500)
check_each("sighash.json: each case's hash", results)
check_each("sighash.json: each transaction read and written back", trips)
check("its cases cover every hash type: ALL, NONE, SINGLE, each with "
      "ANYONECANPAY, and others",
      {h & 0x1F for _r, _s, _i, h, _w in cases} >= {1, 2, 3} and
      any(h & 0x80 for _r, _s, _i, h, _w in cases) and
      any((h & 0x1F) not in (1, 2, 3) for _r, _s, _i, h, _w in cases))


# =============================================================================
section("Ferrite Core's tx_valid.json: the cases that spend a P2PKH output")
OPS = {"0": 0x00, "FALSE": 0x00, "PUSHDATA1": 0x4C, "PUSHDATA2": 0x4D,
       "1NEGATE": 0x4F, "NOP": 0x61, "DROP": 0x75, "DUP": 0x76,
       "EQUAL": 0x87, "EQUALVERIFY": 0x88, "HASH160": 0xA9,
       "CODESEPARATOR": 0xAB, "CHECKSIG": 0xAC, "CHECKSIGVERIFY": 0xAD}


def assemble(text):
    """tx_valid.json's script notation (as its readers parse it) for the
    words these cases use: numbers, 0x… bytes as they stand, opcodes."""
    out = bytearray()
    for word in text.split():
        name = word[3:] if word.startswith("OP_") else word
        if word.startswith("0x"):
            out += bytes.fromhex(word[2:])
        elif re.fullmatch(r"-?[0-9]+", word):
            value = int(word)
            if value == 0:
                out.append(0)
            elif value == -1 or 1 <= value <= 16:
                out.append(0x50 + value if value > 0 else 0x4F)
            else:
                raise ValueError(f"no number {value} in these cases")
        elif name in OPS:
            out.append(OPS[name])
        else:
            raise ValueError(f"an opcode these cases do not use: {word}")
    return bytes(out)


def script_ops(script):
    """(opcode, data or None, position after it) of each op."""
    pos, ops = 0, []
    while pos < len(script):
        op = script[pos]
        pos += 1
        data = None
        if op <= 0x4E:
            size = op
            if op >= 0x4C:
                width = {0x4C: 1, 0x4D: 2, 0x4E: 4}[op]
                size = int.from_bytes(script[pos:pos + width], "little")
                pos += width
            data = script[pos:pos + size]
            if len(data) != size:
                raise ValueError("a push past the end")
            pos += size
        ops.append((op, data, pos))
    return ops


def push_of(data):
    """A push of `data` as the script code's FindAndDelete looks for it."""
    n = len(data)
    if n < 0x4C:
        return bytes([n]) + data
    if n <= 0xFF:
        return b"\x4c" + bytes([n]) + data
    return b"\x4d" + n.to_bytes(2, "little") + data


def next_op(script, pc):
    """Where the op at `pc` ends, or None (the end, or a push cut short)."""
    if pc >= len(script):
        return None
    op = script[pc]
    pc += 1
    if op <= 0x4E:
        size = op
        if op >= 0x4C:
            width = {0x4C: 1, 0x4D: 2, 0x4E: 4}[op]
            if len(script) - pc < width:
                return None
            size = int.from_bytes(script[pc:pc + width], "little")
            pc += width
        if len(script) - pc < size:
            return None
        pc += size
    return pc


def find_and_delete(script, pattern):
    """Ferrite Core's FindAndDelete, step for step: wherever an op starts,
    every `pattern` there is cut out of the script code."""
    out, pc, pc2, found = bytearray(), 0, 0, 0
    while True:
        out += script[pc2:pc]
        while len(script) - pc >= len(pattern) and \
                script[pc:pc + len(pattern)] == pattern:
            pc += len(pattern)
            found += 1
        pc2 = pc
        pc = next_op(script, pc)
        if pc is None:
            break
    return bytes(out + script[pc2:]) if found else script


def point_of(pub):
    """A public key, compressed or not, as a point (the crypto core reads
    compressed ones; old transactions carry the long form)."""
    if len(pub) == 65 and pub[0] == 4:
        x, y = int.from_bytes(pub[1:33], "big"), int.from_bytes(pub[33:],
                                                                "big")
        if (y * y - x * x * x - 7) % M._P:
            raise ValueError("not on the curve")
        return (x, y)
    return M.compressed_to_pub(pub)


def lax_der(der):
    """r and s of a signature in loose DER, as readers before BIP 66 took
    them: for the two cases here that are not strict."""
    pos = 2
    out = []
    for _ in range(2):
        if der[pos] != 2:
            raise ValueError("not an integer")
        size = der[pos + 1]
        out.append(int.from_bytes(der[pos + 2:pos + 2 + size], "big"))
        pos += 2 + size
    return out[0], out[1]


def verify_digest(digest, r, s, point):
    """ECDSA over a digest that is not a hash of anything (SIGHASH_ONE),
    from the crypto core's own curve arithmetic."""
    z = int.from_bytes(digest, "big")
    w = pow(s, -1, N)
    found = M._ec_add_affine(M._ec_mul_affine(z * w % N, M._G),
                             M._ec_mul_affine(r * w % N, point))
    return found is not None and found[0] % N == r


SIG_LOG = []      # (case, strict DER, verified by both verifiers)


def checksig(tx, index, script, begin, sig, pub, case):
    """One CHECKSIG as Ferrite Core runs it (legacy): the script code from
    the last OP_CODESEPARATOR, the signature cut out of it, the hash type
    its last byte; the app's der_decode, tx_sighash and both of its
    verifiers."""
    if not sig:
        return False
    code = find_and_delete(script[begin:], push_of(sig))
    der, hashtype = sig[:-1], sig[-1]
    try:
        r, s = M.der_decode(der)
        strict = True
    except ValueError:
        r, s = lax_der(der)
        strict = False
    point = point_of(pub)
    digest = M.tx_sighash(tx, index, code, hashtype)
    pre = M.tx_sighash_preimage(tx, index, code, hashtype)
    if pre is None:
        ok = digest == M.SIGHASH_ONE and verify_digest(digest, r, s, point)
    else:
        once = hashlib.sha256(pre).digest()
        sig64 = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        ok = M.sha256d(pre) == digest and \
            M.ecdsa_verify(once, sig64, point) and \
            M.ecdsa_verify_affine(once, sig64, point)
    SIG_LOG.append((case, strict, ok))
    return ok


def run_script(tx, index, script, stack, case):
    """The opcodes these cases use, run as Ferrite Core runs them; False
    where a VERIFY fails."""
    begin = 0
    for op, data, end in script_ops(script):
        if data is not None:
            stack.append(data)
        elif op == 0x4F or 0x51 <= op <= 0x60:
            stack.append(bytes([op - 0x50]) if op != 0x4F else b"\x81")
        elif op == 0x61:
            pass
        elif op == 0x75:
            stack.pop()
        elif op == 0x76:
            stack.append(stack[-1])
        elif op == 0xA9:
            stack.append(M.hash160(stack.pop()))
        elif op in (0x87, 0x88):
            same = stack.pop() == stack.pop()
            if op == 0x88 and not same:
                return False
            if op == 0x87:
                stack.append(b"\x01" if same else b"")
        elif op == 0xAB:
            begin = end
        elif op in (0xAC, 0xAD):
            pub, sig = stack.pop(), stack.pop()
            ok = checksig(tx, index, script, begin, sig, pub, case)
            if op == 0xAD and not ok:
                return False
            if op == 0xAC:
                stack.append(b"\x01" if ok else b"")
        else:
            raise ValueError(f"opcode {op:#x} is not run here")
    return True


valid = json.loads((VECTORS / "tx_valid.json").read_text())
p2pkh_cases, results = [], []
for n, entry in enumerate(valid):
    if not isinstance(entry[0], list):
        continue
    prevs = {(p[0], p[1]): p[2] for p in entry[0]}
    if not any("DUP" in s and "HASH160" in s and "CHECKSIG" in s
               for s in prevs.values()):
        continue
    p2pkh_cases.append(n)
    tx = M.tx_parse(entry[1])
    ok = M.tx_bytes(tx, witness=True) == bytes.fromhex(entry[1])
    inputs = 0
    for index, txin in enumerate(tx.inputs):
        words = prevs[(txin.txid, txin.vout)]
        if not ("DUP" in words and "HASH160" in words and "CHECKSIG" in words):
            continue                         # P2SH, witness or bare: not here
        inputs += 1
        stack = []
        ok = ok and run_script(tx, index, txin.script, stack, n) and \
            run_script(tx, index, assemble(words), stack, n) and \
            bool(stack) and stack[-1] not in (b"", b"\x00")
    results.append((f"#{n} ({inputs} input{'s' * (inputs > 1)})",
                    ok and inputs > 0))
check("tx_valid.json has 16 cases that spend a P2PKH-style output",
      len(p2pkh_cases) == 16, str(p2pkh_cases))
check_each("tx_valid.json: each such input's scripts and signatures verify "
           "(the app's der_decode, tx_sighash and both verifiers)", results)
strict = [entry for entry in SIG_LOG if entry[1]]
loose = [c for c, s, _ok in SIG_LOG if not s]
check(f"{len(SIG_LOG)} signatures checked, every one verified; der_decode "
      f"read the {len(SIG_LOG) - len(loose)} in strict DER and refused the "
      f"{len(loose)} of the two cases from before BIP 66 (their notes say "
      f"so)", all(ok for _c, _s, ok in SIG_LOG) and set(loose) == {30, 120},
      str(loose))
check("one of them signs SIGHASH_ONE (SINGLE without its output): "
      "tx_sighash gives the number 1, which the signature signs",
      any(c == 34 for c, _s, _ok in SIG_LOG) and
      M.tx_sighash(M.tx_parse(valid[34][1]), 1, b"", 3) == M.SIGHASH_ONE)


# =============================================================================
section("Ferrite Core's base58_encode_decode.json")
pairs = json.loads((VECTORS / "base58_encode_decode.json").read_text())
check_each("Base58: encoded and decoded", [
    (text or "(empty)", M.b58encode(bytes.fromhex(hexed)) == text and
     M.b58decode(text) == bytes.fromhex(hexed)) for hexed, text in pairs])


# =============================================================================
section("BIP 173's strings (written in from the BIP's text)")
BECH32_VALID = [
    "A12UEL5L", "a12uel5l",
    "an83characterlonghumanreadablepartthatcontainsthenumber1andtheexcluded"
    "charactersbio1tt5tgs",
    "abcdef1qpzry9x8gf2tvdw0s3jn54khce6mua7lmqqqxw",
    "11" + "q" * 82 + "c8247j",
    "split1checkupstagehandshakeupstreamerranterredcaperred2y9e3w",
    "?1ezyfcl"]
BECH32_INVALID = [
    "\x201nwldj5", "\x7f1axkwrx", "\x801eym55h",
    "an84characterslonghumanreadablepartthatcontainsthenumber1andtheexclude"
    "dcharactersbio1569pvx",
    "pzry9x0s0muk", "1pzry9x0s0muk", "x1b4n0q5v", "li1dgmt3", "de1lg7wt\xff",
    "A1G7SGD8", "10a06t8", "1qzzfhee"]
check_each("bech32: the valid strings decode, with BIP 173's checksum", [
    (s[:16], M.bech32_decode(s)[2] == M._BECH32) for s in BECH32_VALID])
check_each("bech32: the invalid strings are refused", [
    (repr(s[:12]), refused(M.bech32_decode, s) is not None)
    for s in BECH32_INVALID])
BC = M.dataclasses.replace(MAINNET, hrp="bc")
TB = M.dataclasses.replace(MAINNET, hrp="tb")
SEGWIT_VALID = [
    ("BC1QW508D6QEJXTDG4Y5R3ZARVARY0C5XW7KV8F3T4", BC,
     "0014751e76e8199196d454941c45d1b3a323f1433bd6"),
    ("tb1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3q0sl5k7", TB,
     "00201863143c14c5166804bd19203356da136c985678cd4d27a1b8c6329604903262"),
    ("tb1qqqqqp399et2xygdj5xreqhjjvcmzhxw4aywxecjdzew6hylgvsesrxh6hy", TB,
     "0020000000c4a5cad46221b2a187905e5266362b99d5e91c6ce24d165dab93e86433")]
SEGWIT_LATER = [     # valid in BIP 173; witness version 1 and above
    ("bc1pw508d6qejxtdg4y5r3zarvary0c5xw7kw508d6qejxtdg4y5r3zarvary0c5xw7k7g"
     "rplx", BC), ("BC1SW50QA3JX3S", BC),
    ("bc1zw508d6qejxtdg4y5r3zarvaryvg6kdaj", BC)]
SEGWIT_INVALID = [
    ("tc1qw508d6qejxtdg4y5r3zarvary0c5xw7kg3g4ty", BC),
    ("bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t5", BC),
    ("BC13W508D6QEJXTDG4Y5R3ZARVARY0C5XW7KN40WF2", BC),
    ("bc1rw5uspcuh", BC),
    ("bc10w508d6qejxtdg4y5r3zarvary0c5xw7kw508d6qejxtdg4y5r3zarvary0c5xw7kw5"
     "rljs90", BC),
    ("BC1QR508D6QEJXTDG4Y5R3ZARVARYV98GJ9P", BC),
    ("tb1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3q0sL5k7", TB),
    ("bc1zw508d6qejxtdg4y5r3zarvaryvqyzf3du", BC),
    ("tb1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3pjxtptv", TB),
    ("bc1gmk9yu", BC)]
check_each("segwit: the valid version 0 addresses give their scripts", [
    (a[:14], M.address_script(a, p).hex() == want and
     M.script_address(bytes.fromhex(want), p) == a.lower())
    for a, p, want in SEGWIT_VALID])
check_each("segwit: version 1 and above refused, with that reason", [
    (a[:14], "witness version" in (refused(M.address_script, a, p) or ""))
    for a, p in SEGWIT_LATER])
check_each("segwit: the invalid addresses are refused", [
    (a[:14], refused(M.address_script, a, p) is not None)
    for a, p in SEGWIT_INVALID])


# =============================================================================
section("Addresses of Ferrite's networks")
KEY = 0xC0FFEE * 7919 + 12345
PUB = M.pub_to_compressed(M.priv_to_pub(KEY))
ADDR = M.address_from_pub_bytes(PUB)
P2PKH = b"\x76\xa9\x14" + M.hash160(PUB) + b"\x88\xac"
check("the identity's F… address pays its P2PKH script, and back",
      M.address_script(ADDR, MAINNET) == P2PKH and
      M.script_address(P2PKH, MAINNET) == ADDR)
wpkh = b"\x00\x14" + M.hash160(PUB)
fec1q = M.script_address(wpkh, MAINNET)
wsh = b"\x00\x20" + hashlib.sha256(b"a script").digest()
check("fec1q… (20 and 32 bytes) both ways",
      fec1q.startswith("fec1q") and M.address_script(fec1q, MAINNET) == wpkh
      and M.address_script(M.script_address(wsh, MAINNET), MAINNET) == wsh
      and M.address_script(fec1q.upper(), MAINNET) == wpkh)
# One identity in 58 has an address that begins "Fec1": mixed case, so
# base58, never bech32 (BIP 173), however much its start looks like
# "fec1". A real mined one: relay 14.0's tests met it.
FEC1 = "Fec1pSBHTA5KsS7xwENeapVrFrTB2js99S"
fec1_script = b"\x76\xa9\x14" + M.b58check_decode(FEC1)[1] + b"\x88\xac"
check("an identity's address that begins \"Fec1\" is base58: its P2PKH "
      "script, and back",
      M.address_script(FEC1, MAINNET) == fec1_script and
      M.script_address(fec1_script, MAINNET) == FEC1 and
      M._script_for(FEC1) == fec1_script)
p2sh = b"\xa9\x14" + M.hash160(b"a script") + b"\x87"
shown = M.script_address(p2sh, MAINNET)
check("a script's address: both versions read, the second shown",
      M.address_script(shown, MAINNET) == p2sh and
      M.address_script(M.b58check_encode(5, p2sh[2:22]), MAINNET) == p2sh and
      M.b58check_decode(shown)[0] == 35)
# Recorded answers of a regtest node (opreturn-index.md at 78a34ad).
RECORDED = [("rfec1q0thp2qufxm524eqgrnrf0dt03mv60vkdrs5aec",
             "00147aee15038936e8aae4081cc697b56f8ed9a7b2cd"),
            ("rfec1q4w42yhk6hyhhwcudhy43c5cg77hujf8kz8zauq",
             "0014abaaa25edab92f77638db92b1c5308f7afc924f6"),
            ("rfec1qzft4hsx4c6ql8j9jhz93wvrle9weu4576n9lzw",
             "001412575bc0d5c681f3c8b2b88b17307fc95d9e569e")]
check_each("a regtest node's own addresses and scripts, both ways", [
    (a[:12], M.address_script(a, REGTEST).hex() == s and
     M.script_address(bytes.fromhex(s), REGTEST) == a) for a, s in RECORDED])
mweb = M._bech32_encode("fecmweb", [0] + M._convert_bits(bytes(66), 8, 5,
                                                         True))
check("an MWEB address is refused, saying so",
      "MWEB" in (refused(M.address_script, mweb, MAINNET) or ""))
later = M._bech32_encode("fec", [1] + M._convert_bits(bytes(32), 8, 5, True),
                         M._BECH32M)
quantum = M._bech32_encode("fec", [2] + M._convert_bits(bytes(32), 8, 5,
                                                         True), M._BECH32M)
check("fec1p… and fec1z… are refused until the network's rules protect "
      "them", all("once the network's rules" in (refused(
          M.address_script, a, MAINNET) or "") for a in (later, quantum))
      and later.startswith("fec1p") and quantum.startswith("fec1z"))
regtest_key = M.b58check_encode(111, M.hash160(PUB))
check("another network's address is refused, saying so",
      "another network" in (refused(M.address_script, regtest_key, MAINNET)
                            or "") and
      "another network" in (refused(M.address_script, RECORDED[0][0],
                                    MAINNET) or "") and
      "another network" in (refused(M.address_script, fec1q, REGTEST) or ""))
check("a wrong checksum, a typo and nothing are refused",
      refused(M.address_script, ADDR[:-1] + ("1" if ADDR[-1] != "1"
                                             else "2"), MAINNET) and
      refused(M.address_script, fec1q[:-1] + ("q" if fec1q[-1] != "q"
                                              else "p"), MAINNET) and
      refused(M.address_script, "", MAINNET) and
      refused(M.address_script, "F" * 300, MAINNET))
check("the dust limits are Ferrite Core's: P2PKH 5,460, P2SH 5,400, "
      "P2WPKH 2,940, P2WSH 3,300; an OP_RETURN 0",
      [M.dust_limit(s) for s in (P2PKH, p2sh, wpkh, wsh)] ==
      [5460, 5400, 2940, 3300] and M.dust_limit(M.script_data(b"x")) == 0)


# =============================================================================
section("Amounts: whole satoshi, never a float")
check("fec_to_sat reads what people write",
      [M.fec_to_sat(t) for t in ("1", "1.5", "0.00000001", " 2 ", ".5",
                                 "3.", "60221400", "1.000000000")] ==
      [100000000, 150000000, 1, 200000000, 50000000, 300000000,
       6022140000000000, 100000000])
for text in ("1e3", "0.000000001", "-1", "", "1,5", "+1", "NaN", "inf",
             "٣", "60221400.00000001", None, 1.5):
    check(f"fec_to_sat refuses {text!r}, in plain words",
          refused(M.fec_to_sat, text))
check("sat_to_fec gives the shortest exact text",
      [M.sat_to_fec(s) for s in (0, 1, 150000000, 100000000, -5460,
                                 6022140000000000)] ==
      ["0", "0.00000001", "1.5", "1", "-0.0000546", "60221400"] and
      refused(M.sat_to_fec, 1.5) and refused(M.sat_to_fec, True))
check("every amount survives both ways",
      all(M.fec_to_sat(M.sat_to_fec(s)) == s for s in (
          1, 7, 99, 100000000, 123456789, 2 ** 52 + 1, 6022140000000000)))
check("a node's JSON amount, read as a Decimal, is exact",
      M.amount_sat(M.decimal.Decimal("99.99996140")) == 9999996140 and
      M.amount_sat(0) == 0 and refused(M.amount_sat, 0.1) and
      refused(M.amount_sat, M.decimal.Decimal("0.000000001")) and
      refused(M.amount_sat, M.decimal.Decimal("-1")) and
      refused(M.amount_sat, M.decimal.Decimal("NaN")))


# =============================================================================
section("The builders, both ways")


def coin(sat, height=10, n=0, **more):
    seed = hashlib.sha256(f"{sat}.{height}.{n}".encode()).hexdigest()
    return dict({"txid": seed, "vout": n % 3, "sat": sat, "height": height,
                 "coinbase": False, "script": P2PKH.hex(), "raw": ""}, **more)


def signer(message):
    """The identity's signer, as IdentityManager.sign is: it hashes once."""
    return M.ecdsa_sign(message, KEY)


TO = b"\x76\xa9\x14" + bytes(range(20)) + b"\x88\xac"
tx, fee = M.build_payment([coin(100_000)], TO, 50_000, 1, P2PKH, 500)
signed = M.tx_sign(tx, signer, PUB)
raw = M.tx_bytes(signed)
check("a payment: one coin in, the amount and the change out, unsigned",
      len(tx.inputs) == 1 and [o.sat for o in tx.outputs] ==
      [50_000, 100_000 - 50_000 - fee] and tx.outputs[0].script == TO and
      not tx.inputs[0].script and fee == M._tx_size(1, [TO, P2PKH]))
check("read back, the signed payment is the same transaction",
      M.tx_bytes(M.tx_parse(raw)) == raw and M.tx_parse(raw) == signed and
      M.tx_id(raw) == M.tx_id(raw.hex()))
check("tx_sign hands the signer the preimage hashed once, never the key",
      M.tx_sign(tx, signer, PUB) == signed)
check("a signer that answers wrong is refused",
      refused(M.tx_sign, tx, lambda m: bytes(64), PUB) and
      refused(M.tx_sign, tx, lambda m: M.ecdsa_sign(m, KEY + 1), PUB))
witnessed = M.Tx(inputs=[M.TxIn("ab" * 32, 1, b"", 5, [b"\x01\x02", b""])],
                 outputs=[M.TxOut(7, wpkh)], locktime=99)
check("the witness form both ways; its id is the legacy form's hash",
      M.tx_parse(M.tx_bytes(witnessed, witness=True)) == witnessed and
      M.tx_id(M.tx_bytes(witnessed, witness=True)) ==
      M.sha256d(M.tx_bytes(witnessed))[::-1].hex())
hogex = M.tx_bytes(witnessed, witness=True)
hogex = hogex[:5] + b"\x09" + hogex[6:-4] + b"\x00" + hogex[-4:]
check("a block's MWEB integrating transaction is read (its outputs are "
      "coins); an MWEB transaction is not",
      M.tx_parse(hogex).hogex and M.tx_bytes(M.tx_parse(hogex), True) == hogex
      and refused(M.tx_parse, hogex[:-5] + b"\x01" + hogex[-4:]))
check("tx_parse refuses a flag it does not know, bytes left over, a size "
      "not in its shortest form, and a cut",
      refused(M.tx_parse, raw[:4] + b"\x00\x02" + raw[4:]) and
      refused(M.tx_parse, raw + b"\x00") and
      refused(M.tx_parse, raw[:4] + b"\xfd\x01\x00" + raw[5:]) and
      refused(M.tx_parse, raw[:-1]) and refused(M.tx_parse, "zz"))
# A regtest node's own transaction (opreturn-index.md at 78a34ad,
# gettxopreturns): its id, its OP_RETURN and the coin it spends.
NODE_TX = ("02000000016784aac79df93d8920215ca45b3e17b93d3a35ec653c32494b669a86"
           "65289e7c0100000000feffffff020000000000000000376a357b2270223a2266"
           "65632d3230222c226f70223a226d696e74222c227469636b223a224645585422"
           "2c22616d74223a2233343631227d54c70b5402000000160014060244c99976a5"
           "201d9fd9da1667cd591264053a00000000")
node_tx = M.tx_parse(NODE_TX)
check("a regtest node's transaction: its id, its post's script as "
      "script_data makes it, the coin it spends",
      M.tx_id(NODE_TX) == "6412bd4862ef313b9080b5564cf05e2a793250c8bf14b6b2"
      "60588a4ad3946f23" and node_tx.outputs[0].script ==
      M.script_data(b'{"p":"fec-20","op":"mint","tick":"FEXT",'
                    b'"amt":"3461"}') and node_tx.inputs[0].txid ==
      "7c9e2865869a664b49323c65ec353a3db9173e5ba45c2120893df99dc7aa8467" and
      node_tx.inputs[0].vout == 1)
check("script_data: OP_RETURN and one push in its shortest form, a length "
      "byte even for one byte",
      M.script_data(b"") == b"\x6a\x00" and
      M.script_data(b"\x01") == b"\x6a\x01\x01" and
      M.script_data(b"x" * 75) == b"\x6a\x4b" + b"x" * 75 and
      M.script_data(b"x" * 80) == b"\x6a\x4c\x50" + b"x" * 80 and
      M.script_data(b"x" * 256)[:4] == b"\x6a\x4d\x00\x01")
der = M.der_encode(M.ecdsa_sign(b"m", KEY))
r, s = M.der_decode(der)
high = r.to_bytes(32, "big") + (N - s).to_bytes(32, "big")
check("der_encode and der_decode both ways; a high S is made low",
      M.der_decode(M.der_encode(high)) == (r, s) and
      M.der_encode(r.to_bytes(32, "big") + s.to_bytes(32, "big")) == der)
check("der_decode refuses what BIP 66 refuses",
      all(refused(M.der_decode, d) for d in (
          der[:-1], der + b"\x00", b"\x31" + der[1:],
          der[:4] + b"\x00" + der[4:],
          b"\x30" + bytes([der[1] + 1, 2, der[3] + 1, 0]) + der[4:],
          bytes(8))))
txcoin = {"txid": M.tx_id(raw), "vout": 1, "script": P2PKH.hex()}
check("check_coin reads a coin's amount from its own transaction",
      M.check_coin(txcoin, raw) == signed.outputs[1].sat and
      M.check_coin(txcoin, raw.hex()) == signed.outputs[1].sat)
check("check_coin refuses another transaction, another output, another "
      "script", refused(M.check_coin, dict(txcoin, txid="00" * 32), raw) and
      refused(M.check_coin, dict(txcoin, vout=2), raw) and
      refused(M.check_coin, dict(txcoin, script=TO.hex()), raw) and
      refused(M.check_coin, dict(txcoin, vout=True), raw))


# =============================================================================
section("A payment and a post, checked by this file's own P2PKH check")


def own_parse(raw):
    """A legacy transaction read by this file alone."""
    pos = 0

    def take(n):
        nonlocal pos
        pos += n
        if pos > len(raw):
            raise ValueError("cut")
        return raw[pos - n:pos]

    def size():
        first = take(1)[0]
        return first if first < 0xFD else int.from_bytes(
            take({0xFD: 2, 0xFE: 4, 0xFF: 8}[first]), "little")
    version = take(4)
    ins = [(take(36), take(size()), take(4)) for _ in range(size())]
    outs = [(take(8), take(size())) for _ in range(size())]
    locktime = take(4)
    if pos != len(raw):
        raise ValueError("left over")
    return version, ins, outs, locktime


def own_sighash_all(parsed, index, code):
    version, ins, outs, locktime = parsed

    def size(n):
        return bytes([n]) if n < 0xFD else b"\xfd" + n.to_bytes(2, "little")
    body = version + size(len(ins))
    for k, (outpoint, _script, sequence) in enumerate(ins):
        body += outpoint + (size(len(code)) + code if k == index
                            else b"\x00") + sequence
    body += size(len(outs)) + b"".join(v + size(len(s)) + s
                                       for v, s in outs)
    body += locktime + (1).to_bytes(4, "little")
    return hashlib.sha256(hashlib.sha256(body).digest()).digest()


def bip66_strict(sig):
    """BIP 66's IsValidSignatureEncoding, written from the BIP's text (the
    signature with its hash type byte)."""
    if len(sig) < 9 or len(sig) > 73 or sig[0] != 0x30 or \
            sig[1] != len(sig) - 3:
        return False
    len_r = sig[3]
    if 5 + len_r >= len(sig):
        return False
    len_s = sig[5 + len_r]
    if len_r + len_s + 7 != len(sig):
        return False
    if sig[2] != 0x02 or len_r == 0 or sig[4] & 0x80 or \
            (len_r > 1 and sig[4] == 0x00 and not sig[5] & 0x80):
        return False
    if sig[len_r + 4] != 0x02 or len_s == 0 or sig[len_r + 6] & 0x80 or \
            (len_s > 1 and sig[len_r + 6] == 0x00 and
             not sig[len_r + 7] & 0x80):
        return False
    return True


def own_p2pkh_check(raw, scripts):
    """Each input: exactly a signature and a key pushed; the coin's script
    the key's P2PKH; strict DER, low S, SIGHASH_ALL; and the signature
    valid over this file's own SIGHASH_ALL by `cryptography`'s ECDSA."""
    parsed = own_parse(raw)
    verdicts = []
    for index, (outpoint, script_sig, _seq) in enumerate(parsed[1]):
        ok = False
        try:
            sig = script_sig[1:1 + script_sig[0]]
            rest = script_sig[1 + script_sig[0]:]
            key = rest[1:]
            code = scripts[outpoint]
            if script_sig[0] < 0x4C and rest[:1] == b"\x21" and \
                    len(key) == 33 and code == b"\x76\xa9\x14" + \
                    ripemd160(hashlib.sha256(key).digest()) + \
                    b"\x88\xac" and bip66_strict(sig) and sig[-1] == 1:
                len_r = sig[3]
                s_value = int.from_bytes(sig[6 + len_r:-1], "big")
                public = ec.EllipticCurvePublicKey.from_encoded_point(
                    ec.SECP256K1(), key)
                public.verify(sig[:-1], own_sighash_all(parsed, index, code),
                              ec.ECDSA(Prehashed(hashes.SHA256())))
                ok = s_value <= N // 2
        except (InvalidSignature, KeyError, ValueError, IndexError):
            ok = False
        verdicts.append(ok)
    return verdicts


def outpoints(chosen):
    return {bytes.fromhex(c["txid"])[::-1] + c["vout"].to_bytes(4, "little"):
            bytes.fromhex(c["script"]) for c in chosen}


def ripemd160(data):
    """OpenSSL's, or the crypto core's own where OpenSSL 3 lacks it."""
    try:
        return hashlib.new("ripemd160", data).digest()
    except ValueError:
        return M._ripemd160_py(data)


wallet = [coin(40_000, 5, 0), coin(30_000, 3, 1), coin(90_000, 9, 2)]
tx, fee = M.build_payment(wallet, TO, 60_000, 2, P2PKH, 500)
raw = M.tx_bytes(M.tx_sign(tx, signer, PUB))
verdicts = own_p2pkh_check(raw, outpoints(wallet))
check("a payment of three coins: every input passes this file's P2PKH "
      "check", verdicts == [True, True] and len(tx.inputs) == 2,
      str(verdicts))
check("...and it spent the oldest coins first",
      [i.txid for i in tx.inputs] == [wallet[1]["txid"], wallet[0]["txid"]])
post_tx, post_fee = M.build_post(wallet, b"hello, chain", 1, P2PKH, 500, 80)
post_raw = M.tx_bytes(M.tx_sign(post_tx, signer, PUB))
check("a post: one OP_RETURN of its data, the rest back as change; it "
      "passes this file's P2PKH check",
      own_p2pkh_check(post_raw, outpoints(wallet)) == [True] and
      post_tx.outputs[0].sat == 0 and post_tx.outputs[0].script ==
      M.script_data(b"hello, chain") and post_tx.outputs[1].script == P2PKH)
broken = bytearray(raw)
broken[-10] ^= 1                                   # the change's amount
check("this check fails a payment changed after signing",
      own_p2pkh_check(bytes(broken), outpoints(wallet)) == [False, False])


# =============================================================================
said = []
verdict = M._selftest_chain_sign(lambda *a: said.append(a) or a[1])
check("the emulators' known answer: the fixed payment's id, by both "
      "signers, is the recorded one (23.0's self-test, chain-sign)",
      verdict == "PASS" and M._selftest_chain_payment(M.ecdsa_sign) ==
      M._selftest_chain_payment(M.ecdsa_sign_accel) ==
      M.SELFTEST_CHAIN_TXID, said)


section("Sizes")
sizes, post_sizes, enough = [], [], True
for k in range(24):
    one = coin(1_000_000 + k, 7, k)
    tx, fee = M.build_payment([one], TO, 100_000, 1, P2PKH, 500)
    raw = M.tx_bytes(M.tx_sign(tx, lambda m: M.ecdsa_sign(m, KEY + k), (
        M.pub_to_compressed(M.priv_to_pub(KEY + k)))))
    sizes.append(len(raw))
    enough = enough and fee >= len(raw)
    tx, fee = M.build_post([one], bytes([k]) * 80, 1, P2PKH, 500, 80)
    raw = M.tx_bytes(M.tx_sign(tx, lambda m: M.ecdsa_sign(m, KEY + k), (
        M.pub_to_compressed(M.priv_to_pub(KEY + k)))))
    post_sizes.append(len(raw))
    enough = enough and fee >= len(raw)
check(f"a payment of one coin with change: at most 226 bytes (seen "
      f"{min(sizes)} to {max(sizes)})", max(sizes) <= 226)
check(f"a post of 80 bytes: at most 284 bytes (seen {min(post_sizes)} to "
      f"{max(post_sizes)})", max(post_sizes) <= 284)
check("the fee at 1 sat a byte always covers the signed size",
      enough and M._tx_size(1, [TO, P2PKH]) == 226 and
      M._tx_size(1, [M.script_data(bytes(80)), P2PKH]) == 284)


# =============================================================================
section("Fees, dust and coinbase coins")


def fails(*args, **kw):
    return refused(M.build_payment, *args, **kw)


FEE1 = M._tx_size(1, [TO])                   # one coin, no change, 1 sat/B
FEE2 = M._tx_size(1, [TO, P2PKH])
check("exactly the dust limit is paid; one satoshi less is refused",
      M.build_payment([coin(100_000)], TO, 5460, 1, P2PKH, 500)[0]
      .outputs[0].sat == 5460 and
      fails([coin(100_000)], TO, 5459, 1, P2PKH, 500) == "below_dust")
tx, fee = M.build_payment([coin(10_000 + FEE2 + 5460)], TO, 10_000, 1, P2PKH,
                          500)
check("change exactly at its dust limit is kept",
      [o.sat for o in tx.outputs] == [10_000, 5460] and fee == FEE2)
tx, fee = M.build_payment([coin(10_000 + FEE2 + 5459)], TO, 10_000, 1, P2PKH,
                          500)
check("change one satoshi under it goes to the fee",
      [o.sat for o in tx.outputs] == [10_000] and fee == FEE2 + 5459)
check("a coin that does not cover the amount and its fee: not_enough",
      fails([coin(10_000 + FEE1 - 1)], TO, 10_000, 1, P2PKH, 500) ==
      "not_enough" and fails([], TO, 10_000, 1, P2PKH, 500) == "not_enough")
check("exactly enough, with no change",
      M.build_payment([coin(10_000 + FEE1)], TO, 10_000, 1, P2PKH, 500)[1]
      == FEE1)
check("100 sat a byte is taken; 101 needs sure", M.build_payment(
    [coin(1_000_000)], TO, 10_000, 100, P2PKH, 500)[1] == 100 * FEE2 and
    fails([coin(1_000_000)], TO, 10_000, 101, P2PKH, 500) == "fee_too_high"
    and M.build_payment([coin(1_000_000)], TO, 10_000, 101, P2PKH, 500,
                        sure=True)[1] == 101 * FEE2)
many = [coin(100_000, 10, k) for k in range(80)]
check("a fee above 1,000,000 sat needs sure",
      fails(many, TO, 6_000_000, 100, P2PKH, 500) == "fee_too_high" and
      M.build_payment(many, TO, 6_000_000, 100, P2PKH, 500, sure=True)[1] >
      1_000_000)
check("a rate under 1 sat a byte, or not a whole number, is refused",
      fails([coin(100_000)], TO, 10_000, 0, P2PKH, 500) == "bad_fee_rate"
      and fails([coin(100_000)], TO, 10_000, 1.5, P2PKH, 500) ==
      "bad_fee_rate" and fails([coin(100_000)], TO, 0.5, 1, P2PKH, 500)
      == "bad_amount")
tx, fee = M.build_payment(wallet, TO, None, 3, P2PKH, 500)
check("sat=None sends everything, less the fee, with no change",
      len(tx.inputs) == 3 and len(tx.outputs) == 1 and
      tx.outputs[0].sat == 160_000 - fee and fee == 3 * M._tx_size(3, [TO]))
check("everything, when it would leave less than dust: below_dust",
      fails([coin(5000)], TO, None, 1, P2PKH, 500) == "below_dust")
waiting = coin(500_000, 0, 7)
check("someone else's coin still waiting is not spent; this device's own "
      "change is, after the confirmed ones",
      fails([waiting], TO, 10_000, 1, P2PKH, 500) == "not_enough" and
      [i.txid for i in M.build_payment(
          [dict(waiting, own=True), coin(12_000, 4)], TO, 20_000, 1, P2PKH,
          500)[0].inputs] == [coin(12_000, 4)["txid"],
                              waiting["txid"]])
mined = coin(500_000, 400, 1, coinbase=True)
check("a coinbase with 99 blocks on it is not spent",
      fails([mined], TO, 10_000, 1, P2PKH, 499) == "not_enough")
check("a coinbase with 100 blocks on it is",
      M.build_payment([mined], TO, 10_000, 1, P2PKH, 500)[0].inputs[0].txid
      == mined["txid"])
check("a coin that is not P2PKH, or not well formed, is not spent",
      fails([coin(500_000, script=wpkh.hex())], TO, 10_000, 1, P2PKH, 500)
      == "not_enough" and fails([dict(coin(500_000), sat="1")], TO, 10_000,
                                1, P2PKH, 500) == "not_enough")
check("a post: too long, empty, not enough, a rate above 100",
      refused(M.build_post, wallet, bytes(81), 1, P2PKH, 500, 80) ==
      "too_long" and refused(M.build_post, wallet, b"", 1, P2PKH, 500, 80)
      == "empty" and refused(M.build_post, [coin(100)], b"x", 1, P2PKH, 500,
                             80) == "not_enough" and
      refused(M.build_post, wallet, b"x", 101, P2PKH, 500, 80) ==
      "fee_too_high")
tx, fee = M.build_post([coin(M._tx_size(1, [M.script_data(b"x"), P2PKH]) +
                             5459)], b"x", 1, P2PKH, 500, 80)
check("a post whose change would be dust gives it to the fee",
      len(tx.outputs) == 1 and fee == M._tx_size(1, [M.script_data(b"x"),
                                                     P2PKH]) + 5459)


# =============================================================================
section("The rules by what a node can do")
CORE_330 = {"version": 3030000, "protocolversion": 70017,
            "softforks": ["bip34", "bip66", "bip65", "csv", "segwit",
                          "taproot", "mweb", "mwebkernel"]}
rules = M.chain_rules(dict(CORE_330, index=False))
check("3.3.0 without the index: rules 3.3, sending on, the global chat "
      "off with its reason", rules.name == "3.3" and rules.can_send and
      not rules.can_read_posts and not rules.can_post and
      "OP_RETURN index" in rules.reason and rules.data_bytes == 80)
rules = M.chain_rules(dict(CORE_330, index=True))
check("3.3.0's facts with the index answering: rules 4.0, all on, 80 bytes",
      rules.name == "4.0" and rules.can_send and rules.can_read_posts and
      rules.can_post and rules.data_bytes == 80 and not rules.reason)
rules = M.chain_rules({"version": 4000000, "protocolversion": 70016,
                       "softforks": ["bip34", "bip66", "bip65", "csv",
                                     "segwit", "taproot", "mweb"],
                       "index": False})
check("the 2024 branch that says 4.0.0 (protocol 70016, no mwebkernel): "
      "old", rules.name == "old" and not rules.can_send and rules.reason)
check("an older node, also with an index: old",
      M.chain_rules(dict(CORE_330, version=3020100, index=True)).name ==
      "old")
check("facts not known are read as the cautious case",
      all(M.chain_rules(f).name == "old" for f in (
          {}, None, "3.3", dict(CORE_330, version="3030000"),
          dict(CORE_330, version=True), dict(CORE_330, softforks="mwebkernel"),
          dict(CORE_330, softforks={"mwebkernel": {}})))
      and M.chain_rules(dict(CORE_330, index="yes")).name == "3.3")
check("a status gives its facts: the index serves only in a state that "
      "answers", M.chain_facts({"version": 3030000, "softforks": [
          "mwebkernel"], "index": {"state": "running"}})["index"] and
      M.chain_facts({"index": {"state": "backfilling"}})["index"] and
      not M.chain_facts({"index": {"state": "failed"}})["index"] and
      not M.chain_facts({"index": {"state": "a new one"}})["index"] and
      not M.chain_facts({"index": None})["index"])


# =============================================================================
section("A post's text: cleaned, never shown raw")
C = M.clean_post
check("plain text and a line break are kept; CR LF, U+2028 and U+2029 "
      "become one", C("Hi,\nthere".encode()) == "Hi,\nthere" and
      C(b"a\r\nb\xe2\x80\xa8c\xe2\x80\xa9d") == "a\nb\nc\nd")
check("NUL and other controls become control pictures; DEL U+2421; a "
      "lone CR its picture", C(b"a\x00b\x07c\x7fd\re") ==
      "a\u2400b\u2407c\u2421d\u240de" and C(b"\t") == "\u2409")
check("direction overrides, embeddings and isolates become U+FFFD",
      C("ab\u202edc\u202a\u202b\u202c\u202d\u2066\u2067\u2068\u2069"
        .encode()) == "ab\ufffddc" + "\ufffd" * 8)
check("zero-width characters, the BOM, soft hyphens and blank letters "
      "become U+FFFD", C("a\u200bb\ufeffc\u00add\u3164e\u2800f\u2060g"
                         .encode()) == "a\ufffdb\ufffdc\ufffdd\ufffde"
      "\ufffdf\ufffdg")
check("private use, noncharacters, C1 controls and tags become U+FFFD",
      C("\ue000\U000f0001\U0010fffd\ufdd0\uffff\U0001fffe\x85\x9b\U000e0041"
        .encode()) == "\ufffd" * 9)
marks = C(("e" + "\u0301" * 30 + "x").encode())
check("30 combining marks: 8 kept, the rest one U+FFFD",
      marks == "e" + "\u0301" * 8 + "\ufffd" + "x")
check("a lone surrogate's bytes, an overlong form, a cut and a value above "
      "U+10FFFF are not text", all(C(b) is None for b in (
          b"\xed\xa0\x80", b"a\xed\xbf\xbfb", b"\xc0\xaf", b"\xe2\x82",
          b"\xf4\x90\x80\x80", b"\xff")))
family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
check("an emoji's joiners and selectors are kept inside it",
      C(family.encode()) == family and
      C("\u2764\ufe0f".encode()) == "\u2764\ufe0f" and
      C("\U0001f3f3\ufe0f\u200d\U0001f308".encode()) ==
      "\U0001f3f3\ufe0f\u200d\U0001f308" and
      C("1\ufe0f\u20e3".encode()) == "1\ufe0f\u20e3" and
      C("\U0001f469\U0001f3fd\u200d\U0001f4bb".encode()) ==
      "\U0001f469\U0001f3fd\u200d\U0001f4bb")
check("joiners and selectors anywhere else become U+FFFD (a word's "
      "joiner, ZWNJ, a selector after a letter)",
      C("a\u200db".encode()) == "a\ufffdb" and
      C("\u0645\u06cc\u200c\u062e".encode()) == "\u0645\u06cc\ufffd\u062e"
      and C("a\ufe0f".encode()) == "a\ufffd" and
      C("\u200d\U0001f469".encode()) == "\ufffd\U0001f469")
chain = "\U0001f469" + "\u200d\U0001f469" * 30
check("a cluster of more than 32 code points keeps at most 32, never "
      "ending on a joiner, and one U+FFFD", C(chain.encode()) ==
      chain[:31] + "\ufffd")
check("letters of every script, and spaces, are kept",
      C("Ferrite نشر 東京 Ελλάδα हिन्दी  ".encode()) ==
      "Ferrite نشر 東京 Ελλάδα हिन्दी  ")
check("cleaning twice changes nothing", all(
    C(C(b).encode()) == C(b) for b in (
        b"a\x00\xe2\x80\xaeb", ("e" + "\u0301" * 30).encode(),
        chain.encode(), family.encode(), b"x\r\ny")))


# =============================================================================
section("A post's kind: a token's operation, text, or other")
EXAMPLES = [b'{"p":"fec-20","op":"deploy","tick":"FEXT","max":"60221400",'
            b'"lim":"3461"}',
            b'{"p":"fec-20","op":"mint","tick":"FEXT","amt":"3461"}',
            b'{"p":"fec-20","op":"transfer","tick":"FEXT","amt":"500"}']
check("the draft's three examples are operations, of 72, 53 and 56 bytes",
      [M.post_kind(e) for e in EXAMPLES] == ["token"] * 3 and
      [len(e) for e in EXAMPLES] == [72, 53, 56])
check("white space around it and between its parts, keys in another order",
      M.post_kind(b' \n{ "op" : "mint" ,\t"p":"fec-20" ,"tick":"FEXT",'
                  b'"amt":"1"}\r\n') == "token" and
      M.post_kind(b'{"p":"fec-20","v":"2","x":"y"}') == "token")
for name, data in (
        ('"P"', b'{"P":"fec-20","op":"mint","tick":"FEXT","amt":"1"}'),
        ("a key twice", b'{"p":"fec-20","op":"mint","op":"deploy",'
                        b'"tick":"FEXT"}'),
        ("a number value", b'{"p":"fec-20","op":"mint","tick":"FEXT",'
                           b'"amt":3461}'),
        ("brc-20", b'{"p":"brc-20","op":"mint","tick":"ordi","amt":"1"}'),
        ('"FEC-20"', b'{"p":"FEC-20","op":"mint"}'),
        ("an escape", b'{"p":"fec\\u002d20","op":"mint"}'),
        ("an object inside", b'{"p":"fec-20","op":{"x":"y"}}'),
        ("an array", b'[{"p":"fec-20"}]'),
        ("no \"p\"", b'{"op":"mint","tick":"FEXT"}'),
        ("null", b'{"p":"fec-20","op":null}'),
        ("a BOM before it", b'\xef\xbb\xbf{"p":"fec-20"}'),
        ("two objects", b'{"p":"fec-20"}{"p":"fec-20"}'),
        ("a JSON number's white space", b'{"p":"fec-20"}\xc2\xa0')):
    check(f"a near miss is text, not an operation: {name}",
          M.post_kind(data) == "text")
check("bytes that are not UTF-8, and nothing, are other",
      M.post_kind(b"\xff\xfe{}") == "other" and M.post_kind(b"") == "other"
      and M.post_kind(b'{"p":"fec-20","x":"\xff"}') == "other")
check("arrays nested past the parser's depth are text, not a crash",
      M.post_kind(b"[" * 5000) == "text")


# =============================================================================
section("The chain core's section names nothing outside itself and the "
        "crypto core")
SOURCE = MAIN.read_text("utf-8")
start = SOURCE.index("# ---- Ferritecoin: the chain core (23.0) ----")
end = SOURCE.index("\n# ====", start)
crypto = SOURCE.index("#  FEXT crypto core")
CHAIN_SRC, CRYPTO_SRC = SOURCE[start:end], SOURCE[crypto:start]


def defined(table):
    return {s.get_name() for s in table.get_symbols()
            if s.is_assigned() or s.is_imported()}


def outside(source):
    """The names `source` reads that neither it, the crypto core, nor
    Python's builtins define."""
    table = symtable.symtable(source, "<chain core>", "exec")
    known = defined(table) | defined(symtable.symtable(
        CRYPTO_SRC, "<crypto core>", "exec")) | set(dir(builtins))
    found = set()

    def walk(t):
        for sym in t.get_symbols():
            if sym.is_referenced() and (t.get_type() == "module" or
                                        sym.is_global()) and \
                    sym.get_name() not in known:
                found.add(sym.get_name())
        for child in t.get_children():
            walk(child)
    walk(table)
    return found


names = outside(CHAIN_SRC)
check("it reads no name of the messenger", not names, str(sorted(names)))
check("...which the check would see (a name of the messenger planted in a "
      "copy of it is found)", outside(
          CHAIN_SRC + "\ndef _planted():\n    return log, LocalStore\n") ==
      {"log", "LocalStore"})
imports = re.findall(r"^(?:import|from) ([a-z_.]+)", CHAIN_SRC, re.M)
check("it imports only Python's own library",
      imports and all(m.split(".")[0] in sys.stdlib_module_names
                      for m in imports), str(imports))
check("it is one section right after the crypto core",
      CHAIN_SRC.count("\ndef ") > 30 and SOURCE.index(
          "ecdh_shared_secret = ecdh_shared_secret_accel") < start <
      SOURCE.index("#  Configuration"))


# =============================================================================
failed = [name for name, ok in RESULTS if not ok]
print(f"\n  {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
sys.stdout.flush()
os._exit(1 if failed else 0)
