"""
port_regression_test.py - automated bench regression harness for the N64 bridge.

WHAT THIS PROVES (and what it does NOT)
---------------------------------------
PROVES:
  * independent_routing  - each bridge port routes the desktop state to the
                           correct fake console, with no cross-talk between
                           ports (set distinct buttons per port, confirm each
                           fake console sees only its own).
  * no_regression        - while running, every port stays CONNECTED, the
                           disconnect/timeout counters do not grow, and the
                           poll count keeps increasing.
  * dual_load_stability  - all declared ports survive being driven with
                           changing input at the same time, for N seconds.

DOES NOT PROVE:
  * Concurrent TX correctness. The bridge's Core 1 loop is BLOCKING: it finishes
    one port's reply before starting the next, so only one TX state machine is
    ever in flight. This harness cannot create overlapping TX.
  * Real-N64 timing. The fake console's reply timeout is 500 us; a real N64
    tolerates single-digit us. A reply that is late under real concurrency is
    waved through here. Real-N64 four-port validation remains client-only.

This is a REGRESSION GATE - run it in seconds after any firmware change to
confirm you did not break per-port polling. It is not four-port proof.

USAGE
-----
Close the GUI and all miniterm windows first (the harness owns the bridge COM).

    py -3.13 tools/bench/port_regression_test.py \
        --bridge COM29 --fake COM30:1 --fake COM32:2 [--seconds 60]

--fake COMxx:N  maps a fake-console COM port to the human N64 port number it is
                wired to (1..4). Wire it the way you declare it; if the wiring is
                swapped, the routing test will (correctly) FAIL.

Exit code is 0 only if every check passes; non-zero on any failure.
"""

import argparse
import re
import sys
import threading
import time
from pathlib import Path

import serial

# Import n64_link from the desktop-app folder regardless of where we run from.
_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "desktop-app"))

from n64_link import N64Link  # noqa: E402


# --- Test vectors: a unique byte-0 value per human port, so cross-talk shows up.
PORT_BUTTON = {1: 0x80, 2: 0x40, 3: 0x20, 4: 0x10}  # A, B, Z, Start
NEUTRAL = (0x00, 0x00, 0x00, 0x00)

SENDER_HZ = 60.0
STATUS_RE = re.compile(
    r"state=(?P<state>\w+).*?"
    r"poll=(?P<poll_ok>\d+)/(?P<poll_attempts>\d+)\s+"
    r"timeouts=(?P<timeouts>\d+)\s+"
    r"disconnects=(?P<disconnects>\d+)\s+"
    r"reconnects=(?P<reconnects>\d+)\s+"
    r"misses=(?P<misses>\d+)"
)
LASTPOLL_RE = re.compile(
    r"last_poll=([0-9A-Fa-f]{2}) ([0-9A-Fa-f]{2}) "
    r"([0-9A-Fa-f]{2}) ([0-9A-Fa-f]{2})"
)


class FakeConsole:
    """Reads one fake-console serial port and tracks its latest status."""

    def __init__(self, com_port: str, human_port: int):
        self.com_port = com_port
        self.human_port = human_port
        self.ser = serial.Serial(com_port, 115200, timeout=0.2)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.latest = None          # dict of parsed status fields
        self.last_poll = None       # tuple of 4 ints
        self.status_count = 0       # number of status lines seen
        self.searching_events = 0   # STATE SEARCHING lines seen
        self.ever_connected = False
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self):
        buf = b""
        while not self._stop.is_set():
            try:
                chunk = self.ser.read(256)
            except serial.SerialException:
                break
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self._handle(line.decode(errors="replace").strip())

    def _handle(self, line: str):
        if not line:
            return
        if "STATE SEARCHING" in line:
            with self._lock:
                self.searching_events += 1
            return
        if "STATE CONNECTED" in line:
            with self._lock:
                self.ever_connected = True
            return
        m = STATUS_RE.search(line)
        if m:
            fields = {k: int(v) for k, v in m.groupdict().items()
                      if k != "state"}
            fields["state"] = m.group("state")
            lp = LASTPOLL_RE.search(line)
            with self._lock:
                self.latest = fields
                self.status_count += 1
                if fields["state"] == "CONNECTED":
                    self.ever_connected = True
                if lp:
                    self.last_poll = tuple(int(x, 16) for x in lp.groups())

    def snapshot(self):
        with self._lock:
            latest = dict(self.latest) if self.latest else None
            return {
                "latest": latest,
                "last_poll": self.last_poll,
                "status_count": self.status_count,
                "searching_events": self.searching_events,
                "ever_connected": self.ever_connected,
            }

    def wait_connected(self, timeout=20.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            s = self.snapshot()
            if s["latest"] and s["latest"]["state"] == "CONNECTED":
                return True
            time.sleep(0.1)
        return False

    def wait_fresh_status(self, n=2, timeout=4.0):
        """Wait for n new status lines, return the latest snapshot."""
        start = self.snapshot()["status_count"]
        deadline = time.time() + timeout
        while time.time() < deadline:
            s = self.snapshot()
            if s["status_count"] >= start + n:
                return s
            time.sleep(0.05)
        return self.snapshot()

    def close(self):
        self._stop.set()
        try:
            self.ser.close()
        except serial.SerialException:
            pass


class Sender:
    """Background thread: continuously sends INPUT_STATE for every test port,
    so the bridge keeps each port connected and its watchdog fed."""

    def __init__(self, link: N64Link, human_ports):
        self.link = link
        # desktop port index is 0-based; human port is 1-based.
        self.state = {hp - 1: NEUTRAL for hp in human_ports}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def set_port(self, human_port: int, vector):
        with self._lock:
            self.state[human_port - 1] = vector

    def all_neutral(self):
        with self._lock:
            for k in self.state:
                self.state[k] = NEUTRAL

    def _loop(self):
        period = 1.0 / SENDER_HZ
        while not self._stop.is_set():
            with self._lock:
                items = list(self.state.items())
            for dport, (b1, b2, x, y) in items:
                try:
                    self.link.send_state(dport, b1, b2, x, y)
                except Exception:
                    pass
            time.sleep(period)

    def close(self):
        self._stop.set()


class Results:
    def __init__(self):
        self.failures = []
        self.checks = 0

    def check(self, ok: bool, label: str, detail: str = ""):
        self.checks += 1
        mark = "PASS" if ok else "FAIL"
        line = f"  [{mark}] {label}"
        if detail:
            line += f" - {detail}"
        print(line)
        if not ok:
            self.failures.append(label)

    def summary(self) -> int:
        print("\n" + "=" * 60)
        if self.failures:
            print(f"RESULT: FAIL ({len(self.failures)} of {self.checks} checks)")
            for f in self.failures:
                print(f"   - {f}")
            return 1
        print(f"RESULT: PASS (all {self.checks} checks)")
        print("\nReminder: this proves independent routing + stability under")
        print("simultaneous load. It does NOT prove real-N64 timing")
        print("or guarantee that TX transactions overlapped during this run.")
        print("The fake-console full-reply timeout is stricter than before, but")
        print("this still does not directly measure the real ~62.5 us reply-start deadline.")
        return 0


def run(bridge_com: str, fakes, seconds: float) -> int:
    res = Results()
    human_ports = sorted(f.human_port for f in fakes)
    print(f"Bridge: {bridge_com}")
    for f in fakes:
        print(f"Fake console: {f.com_port} -> N64 port {f.human_port}")
    print()

    # 1) Connect all fake consoles -------------------------------------------
    print("[1] Waiting for all ports to reach CONNECTED...")
    all_conn = True
    for f in fakes:
        ok = f.wait_connected(timeout=20.0)
        res.check(ok, f"port {f.human_port} reached CONNECTED")
        all_conn = all_conn and ok
    if not all_conn:
        print("\nAborting: not all ports connected. Check wiring, pull-ups, "
              "GND, and that the GUI/miniterm are closed.")
        return res.summary()

    # 2) Independent routing --------------------------------------------------
    print("\n[2] Independent routing (unique button per port, no cross-talk)...")
    for f in fakes:
        sender.set_port(f.human_port, (PORT_BUTTON[f.human_port], 0, 0, 0))
    time.sleep(0.3)
    for f in fakes:
        s = f.wait_fresh_status(n=2, timeout=4.0)
        expected = (PORT_BUTTON[f.human_port], 0, 0, 0)
        got = s["last_poll"]
        res.check(
            got == expected,
            f"port {f.human_port} shows its own button only",
            f"expected {fmt(expected)}, got {fmt(got)}",
        )
    sender.all_neutral()
    time.sleep(0.3)
    for f in fakes:
        s = f.wait_fresh_status(n=2, timeout=4.0)
        res.check(
            s["last_poll"] == NEUTRAL,
            f"port {f.human_port} returns to neutral",
            f"got {fmt(s['last_poll'])}",
        )

    # 3) Dual-load stability --------------------------------------------------
    print(f"\n[3] Stability under simultaneous load ({seconds:.0f}s)...")
    base = {f.human_port: f.snapshot()["latest"] for f in fakes}
    deadline = time.time() + seconds
    toggle = False
    while time.time() < deadline:
        toggle = not toggle
        for f in fakes:
            v = (PORT_BUTTON[f.human_port], 0, 0, 0) if toggle else NEUTRAL
            sender.set_port(f.human_port, v)
        time.sleep(0.1)
    sender.all_neutral()

    for f in fakes:
        s = f.snapshot()
        now = s["latest"]
        b = base[f.human_port]
        res.check(s["searching_events"] == 0,
                  f"port {f.human_port} no STATE SEARCHING during load",
                  f"{s['searching_events']} searching events")
        if now and b:
            res.check(now["disconnects"] == b["disconnects"],
                      f"port {f.human_port} no new disconnects",
                      f"{b['disconnects']} -> {now['disconnects']}")
            res.check(now["timeouts"] == b["timeouts"],
                      f"port {f.human_port} no new reply timeouts",
                      f"{b['timeouts']} -> {now['timeouts']}")
            res.check(now["poll_ok"] > b["poll_ok"],
                      f"port {f.human_port} poll count increased",
                      f"{b['poll_ok']} -> {now['poll_ok']}")
            res.check(now["state"] == "CONNECTED",
                      f"port {f.human_port} still CONNECTED at end")

    return res.summary()


def fmt(t):
    if not t:
        return "none"
    return " ".join(f"{x:02X}" for x in t)


def parse_fake(arg):
    com, _, port = arg.partition(":")
    if not port.isdigit() or int(port) not in PORT_BUTTON:
        raise argparse.ArgumentTypeError(
            f"--fake must be COMxx:N where N is 1..4 (got {arg!r})")
    return com, int(port)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bridge", required=True, help="Bridge Pico COM port")
    ap.add_argument("--fake", required=True, action="append", type=parse_fake,
                    help="COMxx:N  (repeatable) fake console -> N64 port 1..4")
    ap.add_argument("--seconds", type=float, default=30.0,
                    help="stability-test duration (default 30)")
    args = ap.parse_args()

    fakes = []
    link = None
    sender = None
    try:
        try:
            link = N64Link(args.bridge, handshake_timeout=3.0)
        except Exception as e:
            print(f"ERROR: could not open/handshake bridge {args.bridge}: {e}")
            print("Is the GUI closed? Is this the Bridge (not fake) COM port?")
            sys.exit(2)

        for com, hp in args.fake:
            fakes.append(FakeConsole(com, hp))

        sender = Sender(link, [hp for _, hp in args.fake])
        code = run(args.bridge, fakes, args.seconds)
        sys.exit(code)
    finally:
        if sender:
            sender.close()
        for f in fakes:
            f.close()
        if link:
            link.close()
