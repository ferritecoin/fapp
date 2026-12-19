# Credits

Ferritext is made with the work of many people, freely shared. Thank you.

The app shows this list too (Settings › About › Open source). Each project's
full licence comes with it; the fonts' licences are in `data/fonts/`.

## In the app

| Project | What it does here | Licence |
|---|---|---|
| [Python](https://www.python.org/) | the language it is written in | PSF License 2.0 |
| [Kivy](https://kivy.org/) | its windows, touch and drawing | MIT |
| [cryptography](https://cryptography.io/) | the sealing: AES-GCM, HKDF, scrypt | Apache 2.0 or BSD |
| [Pillow](https://python-pillow.org/) | photos and pictures, made small | HPND |
| [requests](https://requests.readthedocs.io/), [urllib3](https://urllib3.readthedocs.io/), [idna](https://github.com/kjd/idna), [charset-normalizer](https://github.com/jawah/charset_normalizer) | talking to the relay | Apache 2.0, MIT, BSD, MIT |
| [certifi](https://github.com/certifi/python-certifi) | the certificates HTTPS trusts | MPL 2.0 |
| [websocket-client](https://github.com/websocket-client/websocket-client) | the relay's live connection | Apache 2.0 |
| [qrcode](https://github.com/lincolnloop/python-qrcode) | drawing QR codes | BSD |
| [SQLite](https://sqlite.org/) | the database every chat is kept in | public domain |

## On Android

| Project | What it does here | Licence |
|---|---|---|
| [python-for-android](https://github.com/kivy/python-for-android) | the Android build | MIT |
| [pyjnius](https://github.com/kivy/pyjnius) | Python speaking to Android | MIT |
| [SDL 2](https://www.libsdl.org/), SDL_image, SDL_mixer, SDL_ttf | the screen, touch, sound and type | zlib |
| [FreeType](https://freetype.org/) | drawing the type | FreeType License |
| [libpng](http://www.libpng.org/), [libjpeg-turbo](https://libjpeg-turbo.org/) | PNG and JPEG pictures | libpng, IJG and BSD |
| [OpenSSL](https://www.openssl.org/) | the cryptography beneath | OpenSSL and SSLeay |
| [libffi](https://sourceware.org/libffi/), [cffi](https://cffi.readthedocs.io/), [pycparser](https://github.com/eliben/pycparser) | Python calling native code | MIT, MIT, BSD |
| [Opus](https://opus-codec.org/) | calls, clear on weak networks | BSD |
| [ZXing](https://github.com/zxing/zxing) | reading QR codes from photos | Apache 2.0 |
| [AndroidX Core](https://developer.android.com/jetpack/androidx/releases/core) | photos from the camera app | Apache 2.0 |

## On computers, when installed

None of these is needed; each adds what it says.

| Project | What it adds | Licence |
|---|---|---|
| [Opus](https://opus-codec.org/) (the system's) | calls, clear on weak networks | BSD |
| [sounddevice](https://python-sounddevice.readthedocs.io/), [PortAudio](https://www.portaudio.com/) | choosing the microphone and speaker | MIT |
| [NumPy](https://numpy.org/) | voice notes at 1.5× and 2× | BSD |
| [PyAV](https://pyav.basswood-io.com/), [FFmpeg](https://ffmpeg.org/) | playing voice notes recorded on a phone | BSD, LGPL 2.1+ |
| [OpenCV](https://opencv.org/), [pyzbar](https://github.com/NaturalHistoryMuseum/pyzbar), [ZBar](https://github.com/mchehab/zbar) | reading QR codes from a picture | Apache 2.0, MIT, LGPL 2.1 |

## In the Windows executable

It carries all of *On computers, when installed* but OpenCV (pyzbar reads
the QR codes), and, to run without Python installed, Python itself, Kivy's
[SDL 2](https://www.libsdl.org/) (zlib), [GLEW](https://glew.sourceforge.net/)
(BSD and MIT) and [ANGLE](https://chromium.googlesource.com/angle/angle)
(BSD), compiled by [Nuitka](https://nuitka.net/) (AGPL 3, whose runtime
exception leaves the program's licence as it is). Each project's licence
is inside it, in `licences/`, with where to find the source of FFmpeg and
ZBar, whose libraries you may replace there.

## Type

| Font | Used for | Licence |
|---|---|---|
| [EB Garamond](https://github.com/octaviopardo/EBGaramond12), by The EB Garamond Project Authors | the text | SIL Open Font License 1.1 |
| [Noto Emoji](https://github.com/googlefonts/noto-emoji), by Google | the emoji's outlines | SIL Open Font License 1.1 |
| [Twemoji](https://github.com/jdecked/twemoji), by Twitter, Inc and other contributors, from [twemoji-colr-font](https://github.com/mrdrogdrog/twemoji-color-font) | the emoji in colour | CC-BY 4.0 (the graphics), SIL Open Font License 1.1 (the font) |
| [Titillium Web](https://www.fontsquirrel.com/fonts/titillium-web), by Accademia di Belle Arti di Urbino | the capitals | SIL Open Font License 1.1 |
| [IBM Plex Mono](https://github.com/IBM/plex), by IBM Corp. | Overclock's text | SIL Open Font License 1.1 |
| [Silkscreen](https://github.com/googlefonts/silkscreen), by The Silkscreen Project Authors | Overclock's capitals | SIL Open Font License 1.1 |
| [Open Sans](https://github.com/googlefonts/opensans), by The Open Sans Project Authors | Ferrite's text | SIL Open Font License 1.1 |
| [Noto Sans SC and KR](https://github.com/notofonts/noto-cjk), by Adobe and Google | Chinese, Japanese and Korean, in every theme | SIL Open Font License 1.1 |
| [Noto Sans](https://github.com/notofonts/notofonts.github.io), and its faces for Arabic, Hebrew, Thaana, Devanagari, Bengali, Gurmukhi, Gujarati, Oriya, Tamil, Telugu, Kannada, Malayalam, Sinhala, Thai, Lao, Tibetan (Noto Serif), Myanmar, Khmer, Georgian, Armenian and Ethiopic, by The Noto Project Authors | every other script, in every theme | SIL Open Font License 1.1 |

## In the tests

Not part of the app: data its tests read.

| Project | What it is here | Licence |
|---|---|---|
| [Ferrite Core](https://github.com/koh-gt/ferrite-core)'s test vectors | `sighash.json`, `tx_valid.json` and `base58_encode_decode.json` in `desktop/vectors/`, copied unchanged: the wallet's signature hash, transactions and Base58 checked against Ferrite Core's own answers (`desktop/test_chain.py`) | MIT (its notice is in `desktop/vectors/README.md`) |
