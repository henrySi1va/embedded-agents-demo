# Embedded Agents

A demonstration of **test-driven development with a coding agent on real
embedded hardware**.

Two Arduino Nano 33 IoT boards implement a wireless doorbell over BLE: press the
button on one board, the LED on the other lights for three seconds, and the
button board blinks its own LED while it works and then holds it solid for three
seconds to confirm the chime got the message. The ringer's radio is off while
idle — the press is what powers it up.

The interesting part is not the doorbell — it is that an agent can write the
firmware by running a test suite against physical hardware in a loop until it
passes.

There is no simulator. Every test compiles real firmware, flashes it onto two
real boards over USB, and drives them over serial.

## Why this is hard, and what makes it work

An agent writing embedded code is normally flying blind: it cannot see the LED,
cannot press the button, and cannot tell "my logic is wrong" from "the board
didn't reboot". A conventional unit test framework does not help, because the
code under test only means anything on the target.

This project closes the loop with three things:

1. **A serial protocol instead of a serial log.** The firmware answers commands
   and emits structured events (`EVT name=CHIME_ON t=5210`). Tests assert on
   events, not on prose. See `specs/PROTOCOL.md`.
2. **A host-side harness that owns the whole cycle.** One command compiles,
   flashes both boards, runs the tests, and prints an interleaved transcript of
   both boards on failure. The agent reads a pass/fail and a timeline, not raw
   serial spew.
3. **Events tied to pin writes.** Every LED transition is emitted from the same
   function that drives the pin, so a passing test means the pin was actually
   driven.

## The loop

```
python3 run_tests.py
```

Compile both roles → flash both boards → run pytest → exit code. The agent
edits firmware, reruns, and reads the failure transcript. That is the entire
development cycle.

Tests fail first: the doorbell sketch does not exist yet. That is the intended
starting point.

Useful flags:

| Flag | Effect |
| --- | --- |
| `--list` | print attached boards and their USB serial numbers |
| `--no-upload` | test the firmware already on the boards |
| `--no-compile` | reuse the existing build |
| `-k <expr>` | anything unrecognised is passed through to pytest |

## Reading a failure

Every failure carries an interleaved, host-ordered transcript of **both** boards:

```
Serial transcript (both boards, host-ordered)
   0.000s  ringer  OK cmd=PRESS
   0.001s  ringer  EVT name=PRESS t=48210
   0.003s  ringer  LOG ble: scanning for Doorbell
  10.006s  ringer  EVT name=RING_FAILED t=58215 reason=no_peer
  10.007s  ringer  LOG ring failed: no_peer
```

The ringer never found the chime — and the chime said nothing at all in that
window, which points at the chime's advertising rather than at the ringer. That
is the intended debugging experience: start with the transcript, not with the
assertion message. A ring that works reads `PRESS`, `ACK_LED_BLINK`, `LINK_UP`,
`RING_SENT`, `ACK_LED_ON`, `LINK_DOWN`, `CHIME_ON`, `CHIME_OFF`, `ACK_LED_OFF` —
a missing line in that sequence says where it broke.

## Repository layout

```
doorbell/doorbell.ino      the sketch — one source, two roles via build flags
tests/                     the harness and the specification
  device.py                serial link: reader thread, expect(), transcripts
  boards.py                arduino-cli glue: discover, compile, upload
  conftest.py              ringer/chime fixtures, failure transcripts
  test_doorbell.py         the specification
specs/                     what the agent reads before writing firmware
run_tests.py               compile + upload + test, the single entry point
boards.ini                 role -> USB serial number
arduino-cli.yaml           points the CLI at ./user for libraries
libraries.txt              Arduino library dependencies (the installed tree is ignored)
user/libraries/            libraries, both third-party and hand-written
build/                     compiler output, per sketch and role (generated)
CLAUDE.md                  the agent's briefing
```

| Spec | What it answers |
| --- | --- |
| `specs/HARDWARE.md` | What is wired to what, and on which pins |
| `specs/DESIGN.md` | What the firmware must do — and what the tests do *not* check |
| `specs/PROTOCOL.md` | The serial contract between firmware and harness |

## Hardware

Two Arduino Nano 33 IoT boards on one breadboard, wired identically: a button on
`D17` (silkscreened **A3**, active high, external pull-down) and an LED on `D21`
(silkscreened **A7**, **active low**). No wire between the boards — all
communication is BLE.

Full pin map and circuit diagram: `specs/HARDWARE.md`.

Which physical board is the ringer and which is the chime is decided by USB
serial number in `boards.ini`. Swapping the two lines swaps the roles; no
rewiring.

## Setup

Requires the [Arduino CLI](https://arduino.github.io/arduino-cli/) and Python 3.

```
arduino-cli core install arduino:samd --config-file arduino-cli.yaml
arduino-cli lib install --config-file arduino-cli.yaml $(grep -v '^#' libraries.txt)
python -m pip install -r requirements.txt
python run_tests.py --list        # lists attached boards + serial numbers
```

`libraries.txt` is empty to begin with — installing the BLE library is part of
what the agent does. The installed tree under `user/libraries/` is gitignored,
so the manifest is what makes a run reproducible.

Paste the two serial numbers into `boards.ini`, then run `python run_tests.py`.

**On WSL:** the Arduino CLI is called as `arduino-cli.exe`, and WSL2 cannot open
Windows COM ports — so `run_tests.py` re-executes itself under `python.exe`
automatically. Run `python3 run_tests.py` from WSL and ignore the hop; install
the Python packages with `python.exe -m pip install -r requirements.txt`.

## VS Code

There are no build or upload tasks. `run_tests.py` compiles and flashes both
boards as part of every run, so a separate one-board build step would only
create a way for the two boards to end up running different firmware. `.vscode/`
keeps just the C/C++ IntelliSense configuration and two recommended extensions.

The Serial Monitor extension is useful for watching a board by hand — the
protocol is plain text and readable. **Close it before running the tests**: the
port is exclusive and the harness will fail to open it.

## The limit worth knowing

The harness reads serial, not photons. A suite can be entirely green with both
LEDs dark — wrong active-low polarity, or a dead LED, passes every test. It has
no meter either: "the ringer reports itself disconnected between rings" is the
closest it gets to proving the low-power behaviour, and it cannot tell a radio
powered down with `BLE.end()` from one left initialised and quiet. The
`specs/DESIGN.md` coverage table says exactly what is and is not verified. Press
the button and watch one full cycle on both boards before believing a green
run.

---

*This repo began as "Escaping the Arduino IDE", a guide to replacing the Arduino
IDE with VS Code and the `arduino-cli`. That setup — CLI-driven builds, VS Code
tasks, project-local libraries — is the foundation this demo builds on. See the
`p1-escaping-arduino-ide` branch for the original guide.*
