# Test vectors from Ferrite Core

`sighash.json`, `tx_valid.json` and `base58_encode_decode.json` are
Ferrite Core 3.3.0's own test data (`src/test/data/` of
[koh-gt/ferrite-core](https://github.com/koh-gt/ferrite-core), commit
`aa20a59`), copied here unchanged but for one comment in
`tx_valid.json`: its note of the segwit tests' private key (Bitcoin
Core's, public) is cut, as the promotion's audit refuses anything that
reads as a private key. `desktop/test_chain.py` reads them to
check the wallet's signature hash, transactions and Base58Check against
the answers Ferrite Core itself is tested with. They are not part of the
app.

| File | Holds | Read for |
|---|---|---|
| `sighash.json` | 500 transactions, each with a script, an input, a hash type and the signature hash | `tx_sighash`, every hash type; `tx_parse` and `tx_bytes` both ways |
| `tx_valid.json` | transactions Ferrite Core accepts, with the coins they spend | the 16 that spend a P2PKH-style output: each such signature, read with `der_decode`, verified over `tx_sighash` |
| `base58_encode_decode.json` | bytes and their Base58 | `b58encode` and `b58decode` |

Ferrite Core's data files are distributed under the MIT licence
(`src/test/data/README.md` there). Its notice, from its `COPYING`:

```
The MIT License (MIT)

Copyright (c) 2009-2021 The Bitcoin Core developers
Copyright (c) 2009-2021 Bitcoin Developers
Copyright (c) 2011-2022 The Litecoin Core developers
Copyright (c) 2022-2023 Litecoin developers
Copyright (c) 2013-2023 The Dogecoin Core developers
Copyright (c) 2014-2023 The Dash Core developers
Copyright (c) 2022-2023 The Ferrite Core developers

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```
