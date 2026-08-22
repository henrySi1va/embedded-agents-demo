# Embedded Agents

A demonstration of **test-driven development with a coding agent on real
embedded hardware**.

Two Arduino Nano 33 IoT boards implement a wireless doorbell over BLE: press the
button on one board, the LED on the other lights for a second, and the button
board lights its own LED to confirm the chime got the message. The ringer holds
no BLE connection while idle — the press is what brings the radio up.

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
   events, not on prose. See `PROTOCOL.md`.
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

The harness has its own tests, which need no hardware at all:

```
python3 run_tests.py --selftest
```

They run the full doorbell specification against a pair of simulated boards, so
a broken harness is distinguishable from broken firmware.

With boards attached, `python3 run_tests.py --smoke` flashes a fixed reference
firmware that proves the serial plumbing works without any doorbell logic. When
a doorbell test fails inexplicably, that is the first thing to run — see
`TESTING.md`.

## Repository layout

```
doorbell/doorbell.ino      the sketch — one source, two roles via build flags
smoke/smoke.ino            reference firmware: plumbing only, no doorbell logic
user/libraries/            libraries, both third-party and hand-written
  MyLibrary/               minimal example of a hand-written library
tests/                     the harness and the specification
smoketests/                tests for the smoke firmware
selftests/                 tests for the harness itself, no hardware needed
run_tests.py               compile + upload + test, the single entry point
boards.ini                 role -> USB serial number
arduino-cli.yaml           points the CLI at ./user for libraries
build/                     compiler output, per sketch and role (generated)
```

### How the Arduino project is structured

- **The sketch lives in a directory whose name matches the `.ino` file.**
  `arduino-cli compile doorbell` expects `doorbell/doorbell.ino`. Renaming one
  without the other breaks the build. `boards.ini` names the sketch, so the
  harness and the CLI agree.
- **Libraries live in `user/libraries/<Name>/`.** `arduino-cli.yaml` sets
  `directories.user: ./user`, so both `arduino-cli lib install` downloads and
  your own libraries land in the same place and are found automatically — no
  include paths to configure.
- **A library is a folder with a header and a source file.** `MyLibrary/` is
  kept as the minimal example: just `MyLibrary.h` and `MyLibrary.cpp`, nothing
  else required. Published libraries add a `library.properties` and `examples/`,
  which matter for distribution but not for compiling here.
- **Include by header name**, not by path: `#include "MyLibrary.h"`.
- **Roles are build flags, not separate sketches.** The same `doorbell.ino` is
  compiled twice, with `-DROLE_RINGER` and `-DROLE_CHIME`, into
  `build/doorbell-ringer/` and `build/doorbell-chime/`. Shared BLE UUIDs and pin definitions therefore exist once.

Shared logic can go in a library under `user/libraries/` if the sketch grows,
but for a demo of this size keeping the sketch self-contained is the clearer
choice.

## Hardware

Two Arduino Nano 33 IoT boards on one breadboard, wired identically: a button on
`D17` (silkscreened **A3**, active high, external pull-down) and an LED on `D21`
(silkscreened **A7**, **active low**). No wire between the boards — all
communication is BLE.

Full pin map and circuit diagram: `HARDWARE.md`.

Which physical board is the ringer and which is the chime is decided by USB
serial number in `boards.ini`. Swapping the two lines swaps the roles; no
rewiring.

## Documentation map

| File | What it answers |
| --- | --- |
| `HARDWARE.md` | What is wired to what, and on which pins |
| `DESIGN.md` | What the firmware must do — and what the tests do *not* check |
| `PROTOCOL.md` | The serial contract between firmware and harness |
| `TESTING.md` | How to run the tests, and how to read a failure |

An agent working on this project should read `DESIGN.md` and `PROTOCOL.md`
before touching the sketch.

## Setup

Requires the [Arduino CLI](https://arduino.github.io/arduino-cli/) and Python 3.

```
arduino-cli core install arduino:samd --config-file arduino-cli.yaml
python -m pip install -r requirements.txt
python run_tests.py --list        # lists attached boards + serial numbers
```

Paste the two serial numbers into `boards.ini`, then run `python run_tests.py`.

**On WSL:** the Arduino CLI is called as `arduino-cli.exe`, and WSL2 cannot open
Windows COM ports — so `run_tests.py` re-executes itself under `python.exe`
automatically. Run `python3 run_tests.py` from WSL and ignore the hop; install
the Python packages with `python.exe -m pip install -r requirements.txt`. Details
in `TESTING.md`.

## VS Code

There are no build or upload tasks. `run_tests.py` compiles and flashes both
boards as part of every run, so a separate one-board build step would only
create a way for the two boards to end up running different firmware.

`.vscode/` keeps just the C/C++ IntelliSense configuration (pointed at
`doorbell/` and `user/libraries/`) and the two recommended extensions.

The Serial Monitor extension is still useful for watching a board by hand — the
protocol is plain text and readable. **Close it before running the tests**: the
port is exclusive and the harness will fail to open it.

## The limit worth knowing

The harness reads serial, not photons. A suite can be entirely green with both
LEDs dark — wrong active-low polarity, or a dead LED, passes every test. It has
no meter either: "the ringer reports itself disconnected between rings" is the
closest it gets to proving the low-power behaviour. The `DESIGN.md` coverage
table says exactly what is and is not verified. Press the button and look at
both boards before believing a green run.

---

*This repo began as "Escaping the Arduino IDE", a guide to replacing the Arduino
IDE with VS Code and the `arduino-cli`. That setup — CLI-driven builds, VS Code
tasks, project-local libraries — is the foundation this demo builds on. See the
`p1-escaping-arduino-ide` branch for the original guide.*
