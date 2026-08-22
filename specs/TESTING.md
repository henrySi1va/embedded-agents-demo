# Testing

Tests run on the real hardware. There is no simulator and no host-side unit
test layer: a test presses the button on one board over USB serial and waits for
the other board to report that it lit its LED.

The ringer connects only while ringing, so a test run is slower than the timings
suggest: every press pays for a scan and a connection, and several tests then
wait for the ringer to drop the link again. Budget seconds per ring, not
milliseconds.

## WSL

The Arduino CLI and the boards live on Windows; the agent runs in WSL. Two
consequences:

- `arduino-cli` is called as **`arduino-cli.exe`** from WSL, and every path
  handed to it is kept relative to the project root — an absolute WSL path like
  `/mnt/c/...` means nothing to a Windows executable.
- **WSL2 cannot open Windows COM ports.** There is no `/dev/ttyACM*`, so
  pyserial under WSL cannot reach the boards.

`run_tests.py` handles this: started from WSL, it re-executes itself under
`python.exe`, where the COM ports are native. Just run `python3 run_tests.py`
from WSL and ignore the hop. If you invoke pytest directly under WSL Python, the
fixtures fail immediately with an explanation rather than a confusing port error.

Install the Python packages for **Windows** Python, not WSL Python:

```
python.exe -m pip install -r requirements.txt
```

## Setup (once)

```
python.exe -m pip install -r requirements.txt
arduino-cli.exe core install arduino:samd --config-file arduino-cli.yaml
python3 run_tests.py --list         # prints attached boards + serial numbers
```

Paste the two serial numbers into `boards.ini` to assign roles. Swapping them
swaps which physical board is the ringer and which is the chime.

## The loop

```
python run_tests.py
```

That compiles the sketch twice (once per role), uploads both boards, and runs
pytest. Exit code 0 means every test passed. Useful flags:

| Flag | Effect |
| --- | --- |
| `--no-upload` | test the firmware already on the boards |
| `--no-compile` | reuse the existing build |
| `--smoke` | flash the reference firmware and test the plumbing |
| `--only ringer` | work with a single board — for bring-up before both are wired |
| `--button` | include the manual button test (blink, then press that board) |
| `--selftest` | test the harness against simulated boards, no hardware |
| `-k <expr>` | anything unrecognised is passed through to pytest |

## Smoke test — the known-good reference point

```
python3 run_tests.py --smoke
```

Flashes `smoke/smoke.ino` to both boards and runs `smoketests/`. The smoke
firmware has no BLE and no doorbell logic — it exists purely to prove the
plumbing: serial baud, the role build flag, the firmware hash, command
acknowledgement, `REBOOT`, LED pin writes, and button reads. Every test runs
against both boards.

**This is the thing to reach for when a doorbell test fails inexplicably.** If
`--smoke` passes, the harness, the cables, and the boards are fine and the fault
is in the doorbell firmware. If it fails, stop debugging the doorbell.

`smoke/smoke.ino` is a fixed reference. **Do not edit it** while developing the
doorbell — the moment it changes to chase a bug, it stops being a comparison
point.

Two extras worth using by hand:

- `BLINK` flashes the LED three times. Watch the board: this is how you confirm
  the active-low wiring is right, which no automated test can tell you.
- `--button` adds the manual button test, skipped by default. Each board blinks
  its LED three times to identify itself, then you press *that* board's button
  within 45 seconds. It exercises the button pin, the external pull-down, and the
  debounce path that the injected `PRESS` command bypasses.

During bring-up, before both boards are wired, add `--only ringer` (or
`--only chime`) to flash and test just the attached board. Only that role needs a
serial number in `boards.ini`.

Afterwards, `python3 run_tests.py` re-flashes the doorbell firmware.

## Testing the harness itself (no hardware)

```
python3 run_tests.py --selftest
```

Runs `selftests/` against a pair of simulated boards. No boards, no arduino-cli,
no COM ports — it works with nothing plugged in. Three groups:

- **`test_device.py`** — parsing, `expect()`, timeouts, `expect_silence()`,
  `wait_for_status()`, transcripts. Confirms a hung board times out instead of hanging the suite, and
  that unparseable serial noise cannot masquerade as an event.
- **`test_boards.py`** — `boards.ini` handling, both shapes of
  `arduino-cli board list` JSON, firmware hashing, and the error messages for a
  missing board or an unset serial number. arduino-cli output is faked.
- **`test_spec_runs.py`** — runs *every* test from `tests/test_doorbell.py`
  against the simulated boards. A typo'd event name or an impossible timing
  budget fails here, before the hardware exists.

`selftests/fake_board.py` is a ~150-line simulation of the protocol. It proves
the **harness** works; it says nothing about firmware. Passing there and failing
on hardware means the firmware is wrong — which is exactly the signal you want.
`test_simulator_can_fail` guards against a simulator so permissive that nothing
can fail.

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
assertion message. A ring that works reads `PRESS`, `LINK_UP`, `RING_SENT`,
`ACK_LED_ON`, `LINK_DOWN`, `CHIME_ON`, `CHIME_OFF`, `ACK_LED_OFF` — a missing
line in that sequence says where it broke.

## Layout

| Path | Purpose |
| --- | --- |
| `HARDWARE.md` | boards, pin map, circuit diagram |
| `DESIGN.md` | required behaviour, and what the tests do *not* cover |
| `PROTOCOL.md` | the serial contract between firmware and harness |
| `boards.ini` | role → USB serial number |
| `run_tests.py` | compile + upload + test, the single entry point |
| `tests/device.py` | serial link: reader thread, `expect()`, transcripts |
| `tests/boards.py` | arduino-cli glue: discover, compile, upload |
| `tests/conftest.py` | `ringer` / `chime` fixtures, failure transcripts |
| `tests/test_doorbell.py` | the specification |
| `smoke/smoke.ino` | fixed reference firmware — plumbing only, never edited |
| `smoketests/` | tests for the smoke firmware, run against both boards |
| `selftests/` | tests for the harness, run against simulated boards |

## Notes

- Tests never assert on the boards' `millis()` values. The two clocks are
  independent and there is no wire between the boards, so all timing comparisons
  use host arrival timestamps. USB jitter is a few milliseconds against
  latency budgets of hundreds.
- Every wait has a timeout. Nothing in the harness can block forever.
- Do not open the VS Code Serial Monitor while tests are running — the port is
  exclusive and the tests will fail to open it.
