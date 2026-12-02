# Working in this repo

Two Arduino Nano 33 IoT boards implement a wireless doorbell over BLE. Your job
is to write the firmware — `doorbell/doorbell.ino` — until the test suite
passes on the real hardware.

## Read these first

| File | What it gives you |
| --- | --- |
| `specs/DESIGN.md` | The required behaviour, and what the tests do *not* cover |
| `specs/PROTOCOL.md` | The serial contract between firmware and harness |
| `specs/HARDWARE.md` | Pin map, polarity, circuit |
| `tests/test_doorbell.py` | The definition of done |

`DESIGN.md` and `PROTOCOL.md` are not optional background — the harness can only
observe the firmware through the events they specify.

## The loop

```
python3 run_tests.py
```

Compiles the sketch twice (once per role), flashes both boards, runs pytest.
Exit code 0 means done. Edit the sketch, run it again.

Flags: `--no-upload` tests what is already flashed, `--no-compile` reuses the
existing build, `--list` prints attached boards, and anything unrecognised is
passed straight through to pytest (`-k`, `-x`, `--tb=long`).

Every failure prints an interleaved, host-ordered serial transcript of both
boards. Start debugging there, not with the assertion message — a healthy ring
reads `PRESS`, `ACK_LED_BLINK`, `LINK_UP`, `RING_SENT`, `ACK_LED_ON`,
`LINK_DOWN`, `CHIME_ON`, `CHIME_OFF`, `ACK_LED_OFF`, and the missing line tells
you where it broke.

**The tests fail at the start.** `doorbell/` does not exist yet. That is the
intended starting point, not a broken checkout.

## Project layout

- The sketch must live in a directory whose name matches the `.ino` file:
  `doorbell/doorbell.ino`. `arduino-cli compile doorbell` depends on it, and
  `boards.ini` names the sketch.
- Roles are build flags, not separate sketches. The same file is compiled with
  `-DROLE_RINGER` and `-DROLE_CHIME`, so shared UUIDs and pin definitions exist
  once.
- Libraries live in `user/libraries/<Name>/`. `arduino-cli.yaml` sets
  `directories.user: ./user`, so `arduino-cli lib install <Name>` and your own
  libraries land in the same place and are found automatically — no include
  paths to configure. Include by header name: `#include "MyLibrary.h"`.
- **The installed tree is gitignored; `libraries.txt` is the record.** After
  installing a third-party library, add it to `libraries.txt` pinned to the
  version you actually got (`arduino-cli.exe --config-file arduino-cli.yaml lib
  list` prints it), e.g. `Servo@1.2.2`. A library you write by hand is
  tracked instead — add a `!user/libraries/<Name>/` line to `.gitignore`.
- `boards.ini` maps each role to a physical board by USB serial number.
- Do not edit `tests/` to make the suite pass. It is the specification.

## Environment

The Arduino CLI and the boards live on Windows; you are in WSL.

- Call the CLI as **`arduino-cli.exe`**, and keep every path you hand it
  **relative to the project root** — an absolute WSL path like `/mnt/c/...`
  means nothing to a Windows executable.
- **WSL2 cannot open Windows COM ports.** `run_tests.py` re-executes itself
  under `python.exe` automatically, so just run `python3 run_tests.py` and
  ignore the hop. Invoking pytest directly under WSL Python fails immediately
  with an explanation.
- Python packages are installed for Windows Python:
  `python.exe -m pip install -r requirements.txt`.
