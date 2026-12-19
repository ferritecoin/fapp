#!/usr/bin/env python3
"""The app's chain core and NodeChain against the stand-in node, end to end
(23.0).

    python3 desktop/test_chain_e2e.py main.py

Runs without a display. desktop/fake_node.py plays Ferrite Core on regtest
and checks what it is sent with a parser and a verifier of its own (none
of main.py's code). An identity of the app's IdentityManager is funded at
its address on regtest; the app's code reads its coins through NodeChain
(those in blocks, a coinbase, one waiting for a block), builds a payment
to another address and a post, signs both with the identity's own signer
(the key never leaves IdentityManager), and sends them; the stand-in's
verifier takes both, a block is mined, and the coins and the post are read
back, the post through the OP_RETURN index as the global chat reads it. A
damaged transaction, a double spend and a coinbase spent too early are
refused in plain words. Nothing here reaches a real node: that proof is
the owner's run of desktop/node_check.py.
"""
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.update({"KIVY_WINDOW": "none", "KIVY_DPI": "160",
                   "KIVY_METRICS_DENSITY": "1", "KIVY_METRICS_FONTSCALE": "1",
                   "KIVY_NO_ARGS": "1", "KIVY_NO_CONSOLELOG": "1",
                   "KIVY_NO_FILELOG": "1"})
HOME = tempfile.mkdtemp(prefix="fext-chain-e2e-")
os.environ["HOME"] = HOME
os.environ["USERPROFILE"] = HOME
os.environ["FEXT_SERVER_HOST"] = "127.0.0.1:1"     # never a real relay

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("  [PASS] " if cond else "  [FAIL] ") + name
          + (f" — {detail}" if detail and not cond else ""), flush=True)


def section(title):
    print(f"\n{title}", flush=True)


spec = importlib.util.spec_from_file_location(
    "fext_chain_e2e", sys.argv[1] if len(sys.argv) > 1 else "main.py")
M = importlib.util.module_from_spec(spec)
sys.modules["fext_chain_e2e"] = M
spec.loader.exec_module(M)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_node import FakeNode                                  # noqa: E402


def error_of(fn, *args):
    try:
        fn(*args)
    except M.ChainError as exc:
        return exc
    return None


REG = M.CHAIN_PARAMS["regtest"]
keys = M.IdentityManager()
keys.activate(keys.add_identity(M.mine_identity()[0], "e2e"))
PUB = bytes.fromhex(keys.public_key_hex)
ADDR = M.identity_chain_address(keys.address, "regtest")
SCRIPT = M.address_script(ADDR, REG)
OTHER_ADDR = M.script_address(
    M._p2pkh(M.hash160(M.pub_to_compressed(M.priv_to_pub(7)))), REG)
OTHER = M.address_script(OTHER_ADDR, REG)
SIGNED_WITH = []


def sign(message):
    """The identity's own signer, as the app hands it to tx_sign."""
    SIGNED_WITH.append(len(message))
    return keys.sign(message)


node = FakeNode(network="regtest", index=True)
src = M.NodeChain(node.start(), "user", "pass", network="regtest")
try:
    # =========================================================================
    section("The identity's address, on the stand-in's chain")
    check("the identity's key gives its address on regtest: the same key's "
          "hash in that network's form",
          M.address_script(keys.address, M.CHAIN_PARAMS["main"])[3:23] ==
          SCRIPT[3:23] == M.hash160(PUB) and ADDR != keys.address and
          ADDR[0] in "mn")
    status = src.status()
    check("status: regtest, the rules of a node with the OP_RETURN index",
          status["network"] == "regtest" and status["rules"].name == "4.0"
          and status["rules"].can_send and status["rules"].can_read_posts)
    node.mine(3)
    node.fund(SCRIPT, 50_000_000)
    node.fund(SCRIPT, 7_000)
    _cb, _vout = node.fund(SCRIPT, 2_500_000_000, coinbase=True)
    node.fund(SCRIPT, 30_000, confirmations=0)
    coins = src.coins(ADDR)
    check("its coins: two paid to it, a coinbase, and one waiting for a "
          "block (height 0, from the node's list of waiting ones)",
          sorted((c["sat"], c["height"] > 0, c["coinbase"])
                 for c in coins) == [
              (7_000, True, False), (30_000, False, False),
              (50_000_000, True, False), (2_500_000_000, True, True)],
          str(coins))
    check("...in blocks first, oldest first, then the waiting one, each "
          "amount in whole satoshi", [c["height"] for c in coins][-1] == 0
          and all(isinstance(c["sat"], int) for c in coins))
    check("...asked by the calls of Appendix B alone",
          {m for m, _p in node.calls} <= set(M.NODE_CALLS),
          str({m for m, _p in node.calls} - set(M.NODE_CALLS)))

    # =========================================================================
    section("A payment, built and signed by the app, taken by the stand-in")
    tip = src.status()["height"]
    tx, fee = M.build_payment(coins, OTHER, 1_234_567, status["fee_rate"],
                              SCRIPT, tip)
    used = {(i.txid, i.vout) for i in tx.inputs}
    check("the payment spends what is in blocks and spendable: not the "
          "waiting coin (not this device's), not the coinbase (100 blocks)",
          not used & {(c["txid"], c["vout"]) for c in coins
                      if not c["height"] or c["coinbase"]} and used)
    signed = M.tx_sign(tx, sign, PUB)
    raw = M.tx_bytes(signed)
    check("signed with the identity's own signer (IdentityManager.sign, "
          "given each input's hashed preimage): the key is never handed on",
          SIGNED_WITH and all(n == 32 for n in SIGNED_WITH))
    txid = src.send(raw)
    check("sent: the stand-in's own parser and verifier took it",
          txid == M.tx_id(raw) and
          any(m == "sendrawtransaction" for m, _p in node.calls))
    check("...it waits for a block", src.tx(txid, tip)["state"] == "waiting")
    change = [c for c in src.coins(ADDR) if c["txid"] == txid]
    check("...its change is a coin of the identity's, waiting (height 0)",
          len(change) == 1 and change[0]["height"] == 0 and
          change[0]["sat"] > 0)
    node.mine(1)
    state = src.tx(txid, tip)
    check("mined: in a block, one deep",
          state["state"] == "confirmed" and state["confirmations"] == 1 and
          state["height"] == tip + 1)
    paid = src.coins(OTHER_ADDR)
    check("...read back: the payee's coin, the amount paid exactly",
          [(c["txid"], c["sat"]) for c in paid] == [(txid, 1_234_567)])
    after = src.coins(ADDR)
    check("...the identity's coins: those spent gone, the change in a block",
          not used & {(c["txid"], c["vout"]) for c in after} and
          any(c["txid"] == txid and c["height"] == tip + 1 for c in after))
    check("...and what went out is what was paid and the fee",
          sum(c["sat"] for c in coins) - sum(c["sat"] for c in after) ==
          1_234_567 + fee)

    # =========================================================================
    section("A post, built and signed by the app, read back by the index")
    text = "Hello from Ferritext, end to end"
    tip = src.status()["height"]
    spendable = [c for c in after if c["height"] and not c["coinbase"]]
    post_tx, post_fee = M.build_post(spendable, text.encode("utf-8"),
                                     status["fee_rate"], SCRIPT, tip,
                                     status["rules"].data_bytes)
    post_raw = M.tx_bytes(M.tx_sign(post_tx, sign, PUB))
    post_id = src.send(post_raw)
    check("sent: the stand-in took the post (one OP_RETURN, its size, the "
          "fee floor)", post_id == M.tx_id(post_raw))
    page = src.posts(limit=10)
    waiting = [p for p in page["waiting"] if p["txid"] == post_id]
    check("...listed while it waits, paid for by the identity's address",
          len(waiting) == 1 and waiting[0]["height"] == 0 and
          waiting[0]["paid_by"] == ADDR)
    node.mine(1)
    page = src.posts(limit=10)
    found = [p for p in page["posts"] if p["txid"] == post_id]
    check("...mined: in its block, the newest post, paid for by the "
          "identity's address", len(found) == 1 and
          page["posts"][0]["txid"] == post_id and
          found[0]["height"] == tip + 1 and found[0]["paid_by"] == ADDR and
          not any(p["txid"] == post_id for p in page["waiting"]))
    data = bytes.fromhex(found[0]["data"])
    check("...its data as written, read as the global chat reads it",
          data == text.encode() and M.post_kind(data) == "text" and
          M.clean_post(data) == text)
    tip = src.status()["height"]
    token = json.dumps({"p": "fec-20", "op": "mint", "tick": "FEXT",
                        "amt": "21"}, separators=(",", ":")).encode()
    left = [c for c in src.coins(ADDR) if c["height"] and not c["coinbase"]]
    token_tx, _fee = M.build_post(left, token, status["fee_rate"], SCRIPT,
                                  tip, status["rules"].data_bytes)
    token_id = src.send(M.tx_bytes(M.tx_sign(token_tx, sign, PUB)))
    node.mine(1)
    rows = [p for p in src.posts(limit=5)["posts"] if p["txid"] == token_id]
    check("an FEC-20 operation posted the same way reads as a token's",
          len(rows) == 1 and
          M.post_kind(bytes.fromhex(rows[0]["data"])) == "token" and
          M.token_fields(bytes.fromhex(rows[0]["data"])) == (
              "mint", "FEXT", "21"))

    # =========================================================================
    section("What the stand-in refuses, said in plain words")
    left = [c for c in src.coins(ADDR) if c["height"] and not c["coinbase"]]
    tip = src.status()["height"]
    one, _fee = M.build_payment(left, OTHER, 100_000, 1, SCRIPT, tip)
    one_raw = M.tx_bytes(M.tx_sign(one, sign, PUB))
    damaged = bytearray(one_raw)
    damaged[-10] ^= 0x01
    refused = error_of(src.send, bytes(damaged))
    check("a transaction changed after it was signed (its change's "
          "address): rejected, in plain words, never the node's own",
          refused is not None and refused.kind == "rejected" and
          refused.message == "Its signatures are not valid", str(refused))
    check("...the one as signed is taken", src.send(one_raw) ==
          M.tx_id(one_raw))
    two, _fee = M.build_payment(left, OTHER, 200_000, 1, SCRIPT, tip)
    twice = error_of(src.send, M.tx_bytes(M.tx_sign(two, sign, PUB)))
    check("a second payment of the same coins: rejected (spent by another "
          "waiting payment)", twice is not None and twice.kind ==
          "rejected" and "spent" in twice.message, str(twice))
    young = next(c for c in src.coins(ADDR) if c["coinbase"])
    early = M.Tx(inputs=[M.TxIn(young["txid"], young["vout"])],
                 outputs=[M.TxOut(young["sat"] - 10_000, OTHER)])
    early_error = error_of(src.send, M.tx_bytes(M.tx_sign(early, sign, PUB)))
    check("a coinbase spent before its 100 blocks (built by hand: the app's "
          "builder never does): rejected, said so", early_error is not None
          and early_error.message == "It spends newly mined coins too early",
          str(early_error))
    built, _fee = M.build_payment([young] + left, OTHER, 10_000, 1, SCRIPT,
                                  src.status()["height"])
    check("...and build_payment would not have used it",
          (young["txid"], young["vout"]) not in {
              (i.txid, i.vout) for i in built.inputs})

    # =========================================================================
    section("The Test, against the stand-in")
    before = len(node.calls)
    report = src.test(ADDR)
    failed = [(what, words) for what, ok, words in report if not ok]
    check("every row of the Test passes against the stand-in, the timed "
          "scan of the identity's address among them",
          len(report) > 20 and not failed and
          report[-1][0] == "Coin scan", str(failed))
    probes = [p for m, p in node.calls[before:]
              if m in ("sendrawtransaction", "testmempoolaccept")]
    check("...and the Test sent nothing: its probes are harmless",
          len(probes) == 2 and all(p in (["00"], [["00"]]) for p in probes),
          str(probes))
finally:
    node.stop()

failed = [name for name, ok in RESULTS if not ok]
print(f"\n  {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
sys.stdout.flush()
os._exit(1 if failed else 0)
