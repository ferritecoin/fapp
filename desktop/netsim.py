#!/usr/bin/env python3
"""A home link between each device and a relay's call port (22.0), for the
call suites: a test tool. Nothing of any relay's is in it; it only carries
UDP between a device and the port it is given.

    python desktop/netsim.py LISTEN RELAY UP_KBPS DOWN_KBPS QUEUE_BYTES
                             DELAY_MS [LOSS_PERCENT [BURST [SEED]]]
                             [--log FILE]

Each device that sends to LISTEN (0: any port, printed first as
"netsim: PORT") gets a link of its own, as its home broadband would be:
what it sends goes up at UP_KBPS, what comes back from RELAY comes down
at DOWN_KBPS, each way through a queue of QUEUE_BYTES (a packet that does
not fit is dropped, as a router drops it), then DELAY_MS on the wire.
LOSS_PERCENT of the packets are lost besides, each way; with BURST they
are lost in runs of about that many (a Gilbert-Elliott channel: Wi-Fi that
fades, a mobile cell handed over), the same share overall. Each way draws
its losses from SEED, so a run loses the same packets of the same
sequence. The relay sees each device at a port of the router's own (as
behind NAT). With --log, FILE gets each second every link's packets
passed, dropped in a queue and lost, as a line of JSON.

As a module, Router(...).start() runs the same on a thread of its own.
"""
import heapq
import json
import random
import selectors
import socket
import sys
import threading
import time


def _socket(port: int = 0) -> socket.socket:
    """A UDP socket on this machine, its buffers wide (a burst of a
    picture's pieces is queued here, not dropped by the system)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for option in (socket.SO_RCVBUF, socket.SO_SNDBUF):
        try:
            sock.setsockopt(socket.SOL_SOCKET, option, 4 << 20)
        except OSError:
            pass
    sock.bind(("127.0.0.1", port))
    sock.setblocking(False)
    return sock


class Way:
    """One direction of one link: a queue of `queue` bytes drained at
    `rate` bytes a second, `delay` seconds on the wire, and its losses."""

    def __init__(self, rate: float, queue: int, delay: float, loss: float,
                 burst: float, seed: str) -> None:
        self.rate, self.queue, self.delay = rate, queue, delay
        self.loss, self.burst = loss, burst
        self.chance = random.Random(seed)
        self.free_at = 0.0               # when the queue is empty
        self.bad = False                 # in a run of losses
        self.passed = self.dropped = self.lost = 0

    def _lose(self) -> bool:
        if not self.loss:
            return False
        if self.burst <= 1:
            return self.chance.random() < self.loss
        # Good to bad with p, bad to good with 1/burst: the share of packets
        # met in the bad state is `loss`, each run `burst` long.
        if self.bad:
            self.bad = self.chance.random() >= 1 / self.burst
        else:
            self.bad = self.chance.random() < \
                self.loss / (self.burst * (1 - self.loss))
        return self.bad

    def admit(self, now: float, size: int):
        """When this packet reaches the far end; None: lost or dropped."""
        if self._lose():
            self.lost += 1
            return None
        queued = max(0.0, self.free_at - now) * self.rate
        if queued + size > self.queue:
            self.dropped += 1
            return None
        self.free_at = max(now, self.free_at) + size / self.rate
        self.passed += 1
        return self.free_at + self.delay

    def counts(self) -> list:
        return [self.passed, self.dropped, self.lost]


class Router(threading.Thread):
    """Links between devices and a relay's call port, all on this machine:
    one listening socket for the devices, one socket of its own towards
    the relay for each device. `port` is where devices send."""

    def __init__(self, listen: int, relay: int, up_kbps: float,
                 down_kbps: float, queue: int, delay_ms: float,
                 loss_percent: float = 0.0, burst: float = 0.0,
                 seed: int = 35, log: str = "") -> None:
        super().__init__(daemon=True, name="netsim")
        self.relay = ("127.0.0.1", relay)
        self.up, self.down = up_kbps * 125, down_kbps * 125     # bytes/s
        self.queue, self.delay = queue, delay_ms / 1000
        self.loss, self.burst, self.seed = loss_percent / 100, burst, seed
        self.log = log
        self.front = _socket(listen)
        self.port = self.front.getsockname()[1]
        self._links: dict = {}       # device -> [its socket, up, down]
        self._halt = threading.Event()

    def _way(self, rate: float, n: int, direction: str) -> Way:
        return Way(rate, self.queue, self.delay, self.loss, self.burst,
                   f"{self.seed}:{n}:{direction}")

    def links(self) -> dict:
        """{device's port: {"up": [passed, dropped, lost], "down": [...]}}"""
        return {str(device[1]): {"up": link[1].counts(),
                                 "down": link[2].counts()}
                for device, link in list(self._links.items())}

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        selector = selectors.DefaultSelector()
        selector.register(self.front, selectors.EVENT_READ, None)
        due: list = []                 # (when, n, socket, data, to)
        n, shown = 0, time.monotonic()
        while not self._halt.is_set():
            now = time.monotonic()
            wait = min(0.2, max(0.0, due[0][0] - now)) if due else 0.2
            for key, _events in selector.select(wait):
                sock = key.fileobj
                while True:
                    try:
                        data, source = sock.recvfrom(65536)
                    except (BlockingIOError, InterruptedError):
                        break
                    except ConnectionResetError:     # Windows: an ICMP
                        continue                     # refusal from an end
                    now = time.monotonic()
                    if key.data is None:             # a device, going up
                        link = self._links.get(source)
                        if link is None:
                            back = _socket()
                            count = len(self._links)
                            link = self._links[source] = [
                                back, self._way(self.up, count, "up"),
                                self._way(self.down, count, "down")]
                            selector.register(back, selectors.EVENT_READ,
                                              source)
                        at = link[1].admit(now, len(data))
                        to, out = self.relay, link[0]
                    else:                            # the relay, coming down
                        at = self._links[key.data][2].admit(now, len(data))
                        to, out = key.data, self.front
                    if at is not None:
                        n += 1
                        heapq.heappush(due, (at, n, out, data, to))
            now = time.monotonic()
            while due and due[0][0] <= now:
                _at, _n, out, data, to = heapq.heappop(due)
                try:
                    out.sendto(data, to)
                except OSError:
                    pass
            if self.log and now - shown >= 1.0:
                shown = now
                with open(self.log, "a", encoding="utf-8") as file:
                    file.write(json.dumps(self.links()) + "\n")
        for link in self._links.values():
            link[0].close()
        self.front.close()


def main(argv: list) -> int:
    log = ""
    if "--log" in argv:
        at = argv.index("--log")
        log, argv = argv[at + 1], argv[:at] + argv[at + 2:]
    if len(argv) < 6:
        print(__doc__)
        return 2
    numbers = [float(a) for a in argv[6:9]]
    router = Router(int(argv[0]), int(argv[1]), float(argv[2]),
                    float(argv[3]), int(argv[4]), float(argv[5]),
                    numbers[0] if len(numbers) > 0 else 0.0,
                    numbers[1] if len(numbers) > 1 else 0.0,
                    int(numbers[2]) if len(numbers) > 2 else 35, log)
    print(f"netsim: {router.port}", flush=True)
    router.run()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
