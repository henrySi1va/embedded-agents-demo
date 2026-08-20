"""Serial link to one board.

A background thread reads lines off the port, stamps each with a host-side
arrival time, parses it into a Line, and pushes it onto a queue. Tests pull from
that queue with expect(); everything ever received is also kept in a transcript
for failure reporting.

Host arrival time is the only shared clock in this project. The two boards run
independent millis() counters and there is no wire between them, so all timing
assertions compare host timestamps. USB adds a few milliseconds of jitter, which
is immaterial against doorbell-scale latency budgets.

See PROTOCOL.md for the line format.
"""

import queue
import threading
import time

import serial

# Line kinds understood by the parser; anything else is kept verbatim as "RAW".
_KINDS = ("READY", "EVT", "OK", "LOG")


class DeviceTimeout(AssertionError):
    """Raised when an expected line does not arrive in time."""


class Line:
    """One parsed line of serial output."""

    __slots__ = ("ts", "role", "raw", "kind", "fields", "text")

    def __init__(self, ts, role, raw):
        self.ts = ts          # host time.monotonic() at arrival
        self.role = role      # "ringer" or "chime"
        self.raw = raw        # the line exactly as received
        self.kind = "RAW"     # READY | EVT | OK | LOG | RAW
        self.fields = {}      # parsed k=v pairs
        self.text = ""        # free text (LOG bodies, unparsed remainder)

        parts = raw.split()
        if not parts:
            return
        if parts[0] not in _KINDS:
            self.text = raw
            return

        self.kind = parts[0]
        if self.kind == "LOG":
            self.text = raw[len("LOG"):].strip()
            return
        for token in parts[1:]:
            key, sep, value = token.partition("=")
            if sep:
                self.fields[key] = value
            else:
                self.text = (self.text + " " + token).strip()

    @property
    def name(self):
        """Event name, for EVT lines."""
        return self.fields.get("name")

    def __repr__(self):
        return f"<Line {self.role} {self.raw!r}>"


class Device:
    """A board, addressed over its USB serial port."""

    def __init__(self, role, port, baud=115200, open_timeout=10.0, serial_factory=None):
        """serial_factory exists so the harness's own self-tests can substitute a
        simulated board; hardware runs always use the default."""
        self.role = role
        self.port = port
        self.transcript = []          # every Line received, in arrival order
        self._lock = threading.Lock()
        self._queue = queue.Queue()
        self._stop = threading.Event()
        self._serial = (serial_factory or _open_port)(port, baud, open_timeout)
        self._thread = threading.Thread(
            target=self._read_loop, name=f"serial-{role}", daemon=True
        )
        self._thread.start()

    # -- lifecycle ---------------------------------------------------------

    def close(self):
        self._stop.set()
        self._thread.join(timeout=2.0)
        try:
            self._serial.close()
        except Exception:
            pass

    def reset_board(self, timeout=15.0):
        """Restart the firmware in software and wait for a fresh READY banner.

        This is a command, not a hardware reset. The Nano 33 IoT has native USB
        and no auto-reset circuit: toggling DTR does not reliably reboot the
        sketch, and a true MCU reset re-enumerates the USB device, invalidating
        the open port handle mid-test. Re-initialising in firmware — including
        dropping the BLE link — produces the same observable behaviour while the
        serial connection stays up.

        Asking for READY rather than listening for it also means the harness
        never races against a banner printed before the port was opened.
        """
        self.drain()
        self.send("REBOOT")
        return self.expect_ready(timeout=timeout)

    def _read_loop(self):
        buffer = b""
        while not self._stop.is_set():
            try:
                # Read only what has arrived. Asking for a fixed block instead
                # would sit out the port's whole read timeout waiting for bytes
                # that never come, and every line in that window would then be
                # stamped at the same instant — which destroys the ordering the
                # timing assertions depend on.
                waiting = getattr(self._serial, "in_waiting", 0)
                chunk = self._serial.read(waiting if waiting else 1)
            except Exception:
                break
            if not chunk:
                continue
            buffer += chunk
            while b"\n" in buffer:
                raw, _, buffer = buffer.partition(b"\n")
                line = Line(
                    time.monotonic(),
                    self.role,
                    raw.decode("utf-8", errors="replace").strip(),
                )
                if not line.raw:
                    continue
                with self._lock:
                    self.transcript.append(line)
                self._queue.put(line)

    # -- sending -----------------------------------------------------------

    def send(self, command):
        """Send a command line to the board."""
        self._serial.write((command.strip() + "\n").encode("ascii"))
        self._serial.flush()

    def send_and_expect(self, command, event, timeout=5.0):
        """Send a command, then wait for the event it should produce.

        Returns the matching Line. Its .ts is what timing assertions compare.
        """
        self.send(command)
        return self.expect(event, timeout=timeout)

    # -- receiving ---------------------------------------------------------

    def expect(self, event, timeout=5.0, **fields):
        """Wait for `EVT name=<event>`, optionally matching extra k=v fields.

        Lines that do not match are discarded from the queue (they remain in the
        transcript). Raises DeviceTimeout if nothing matches in time.
        """
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DeviceTimeout(
                    f"{self.role}: no 'EVT name={event}' within {timeout:.1f}s"
                    + (f" matching {fields}" if fields else "")
                )
            try:
                line = self._queue.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                continue
            if line.kind != "EVT" or line.name != event:
                continue
            if all(line.fields.get(k) == str(v) for k, v in fields.items()):
                return line

    def expect_ok(self, command, timeout=5.0):
        """Wait for `OK cmd=<command>`, the acknowledgement of a sent command."""
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DeviceTimeout(
                    f"{self.role}: no 'OK cmd={command}' within {timeout:.1f}s"
                )
            try:
                line = self._queue.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                continue
            if line.kind == "OK" and line.fields.get("cmd") == command:
                return line

    def expect_ready(self, timeout=15.0):
        """Wait for the boot banner. Returns the READY Line."""
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DeviceTimeout(
                    f"{self.role}: no READY banner within {timeout:.1f}s on {self.port}"
                )
            try:
                line = self._queue.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                continue
            if line.kind == "READY":
                return line

    def expect_silence(self, event, duration):
        """Assert that `event` does NOT arrive for `duration` seconds."""
        deadline = time.monotonic() + duration
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            try:
                line = self._queue.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                continue
            if line.kind == "EVT" and line.name == event:
                raise AssertionError(
                    f"{self.role}: unexpected 'EVT name={event}' "
                    f"{duration - (deadline - line.ts):.3f}s into a "
                    f"{duration:.1f}s quiet window"
                )

    def drain(self):
        """Discard any pending lines so the next expect() sees only new ones."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    def lines_since(self, ts):
        with self._lock:
            return [line for line in self.transcript if line.ts >= ts]


def read_status(device, timeout=5.0):
    """Ask the board what it is doing right now and return the STATUS line."""
    device.drain()
    device.send("STATUS")
    return device.expect("STATUS", timeout=timeout)


def wait_for_status(device, timeout=10.0, poll=0.25, **fields):
    """Poll STATUS until every named field matches, e.g. link="down".

    Polling beats waiting for an event: with the ringer's radio only up during a
    ring, a LINK_UP/LINK_DOWN pair can come and go before a test starts
    watching, and a stale one sitting in the queue looks like a fresh one.
    """
    deadline = time.monotonic() + timeout
    last = None
    while True:
        try:
            last = read_status(device, timeout=2.0)
        except DeviceTimeout:
            last = None
        if last is not None and all(
            last.fields.get(key) == str(value) for key, value in fields.items()
        ):
            return last
        if time.monotonic() >= deadline:
            break
        time.sleep(poll)
    wanted = " ".join(f"{k}={v}" for k, v in fields.items())
    raise DeviceTimeout(
        f"{device.role}: STATUS never reported {wanted} within {timeout:.0f}s "
        f"(last status: {last.raw if last else 'no response'})"
    )


def _open_port(port, baud, timeout):
    """Open the port, retrying while the board re-enumerates after an upload."""
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            return serial.Serial(port, baud, timeout=0.1)
        except (OSError, serial.SerialException) as exc:
            last_error = exc
            time.sleep(0.25)
    raise DeviceTimeout(f"could not open {port} within {timeout:.0f}s: {last_error}")


def interleave(devices, since=0.0):
    """Merge several devices' transcripts into one host-ordered listing."""
    lines = []
    for device in devices:
        lines.extend(device.lines_since(since))
    lines.sort(key=lambda line: line.ts)
    if not lines:
        return "(no serial output)"
    base = lines[0].ts
    width = max(len(line.role) for line in lines)
    return "\n".join(
        f"{line.ts - base:8.3f}s  {line.role:<{width}}  {line.raw}" for line in lines
    )
