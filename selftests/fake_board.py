"""A simulated doorbell board that speaks the serial protocol.

Stands in for a real Nano 33 IoT so the harness can be exercised with no
hardware attached. It implements PROTOCOL.md and the behaviour in DESIGN.md
closely enough to drive the harness through every path the real tests use.

This is emphatically NOT a substitute for hardware testing — it proves the
harness works, not that the firmware does. Nothing here ever runs during a real
test run.
"""

import threading
import time

CHIME_DURATION_S = 1.0
RING_LATENCY_S = 0.02     # simulated BLE write latency
RECONNECT_S = 0.6         # simulated time to re-establish the link after a reboot


class FakeBoard:
    """Serial-port-shaped object simulating one board.

    Implements the subset of pyserial's API that Device uses: read, write,
    flush, and close.
    """

    def __init__(self, role):
        self.role = role
        self.peer = None
        self.fw = "feedface"
        self._outbox = bytearray()
        self._lock = threading.Lock()
        self._timers = []
        self.linked = False
        self.chiming = False
        self._boot_time = time.monotonic()
        self.boot()

    # -- simulated firmware ------------------------------------------------

    def boot(self):
        self._boot_time = time.monotonic()
        self.chiming = False
        self._set_linked(False, announce=False)
        self._emit(f"READY role={self.role} fw={self.fw}")
        self._emit_log("boot complete")
        # Both boards find each other again a moment later.
        self._later(RECONNECT_S, self._establish_link)

    def _millis(self):
        return int((time.monotonic() - self._boot_time) * 1000)

    def _establish_link(self):
        self._set_linked(True)
        if self.peer and not self.peer.linked:
            self.peer._set_linked(True)

    def _set_linked(self, value, announce=True):
        if value == self.linked:
            return
        self.linked = value
        if not announce:
            return
        if self.role == "ringer":
            # Every LED transition emits its event — same rule as the firmware.
            self._emit_event("LINK_LED_ON" if value else "LINK_LED_OFF")
        self._emit_event("LINK_UP" if value else "LINK_DOWN")

    def _ring(self):
        """Called by the peer ringer: light the LED for CHIME_DURATION_S."""
        if self.chiming:
            self._emit_log("ring ignored: already chiming")
            return
        self.chiming = True
        self._emit_event("CHIME_ON")
        self._later(CHIME_DURATION_S, self._stop_chime)

    def _stop_chime(self):
        self.chiming = False
        self._emit_event("CHIME_OFF")

    def _handle(self, command):
        if command == "PRESS":
            self._emit_ok(command)
            self._emit_event("PRESS")
            if self.linked and self.peer:
                self._later(RING_LATENCY_S, self.peer._ring)
            else:
                self._emit_log("press dropped: no link")
        elif command == "STATUS":
            self._emit_ok(command)
            self._emit_event(
                "STATUS",
                f"link={'up' if self.linked else 'down'}",
                f"chiming={1 if self.chiming else 0}",
            )
        elif command == "RESET":
            self._emit_ok(command)
            self.chiming = False
        elif command == "REBOOT":
            self._emit_ok(command)
            if self.peer:
                self.peer._set_linked(False)
            self.boot()
        elif command == "PING":
            self._emit_ok(command)
        else:
            self._emit_log(f"unknown command: {command}")

    # -- emitting ----------------------------------------------------------

    def _emit(self, line):
        with self._lock:
            self._outbox.extend((line + "\n").encode())

    def _emit_event(self, name, *fields):
        self._emit(" ".join(["EVT", f"name={name}", f"t={self._millis()}", *fields]))

    def _emit_ok(self, command):
        self._emit(f"OK cmd={command}")

    def _emit_log(self, text):
        self._emit(f"LOG {text}")

    def _later(self, delay, function):
        timer = threading.Timer(delay, function)
        timer.daemon = True
        timer.start()
        self._timers.append(timer)

    # -- pyserial-shaped interface ----------------------------------------

    def read(self, size=1):
        deadline = time.monotonic() + 0.1
        while time.monotonic() < deadline:
            with self._lock:
                if self._outbox:
                    chunk = bytes(self._outbox[:size])
                    del self._outbox[:size]
                    return chunk
            time.sleep(0.005)
        return b""

    def write(self, data):
        for line in data.decode().splitlines():
            if line.strip():
                self._handle(line.strip())
        return len(data)

    def flush(self):
        pass

    def close(self):
        for timer in self._timers:
            timer.cancel()


def fake_pair():
    """A linked ringer/chime pair, and a serial_factory that hands them out."""
    ringer = FakeBoard("ringer")
    chime = FakeBoard("chime")
    ringer.peer = chime
    chime.peer = ringer

    boards = {"ringer": ringer, "chime": chime}

    def serial_factory_for(role):
        def factory(port, baud, timeout):
            return boards[role]
        return factory

    return boards, serial_factory_for
