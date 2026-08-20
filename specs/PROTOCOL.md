# Serial test protocol

The test harness talks to each board over USB serial at **115200 baud**. This
document is the contract between the firmware and `tests/device.py`. If you
change one, change the other.

Everything is line-oriented ASCII terminated by `\n`. Lines are also readable in
a plain serial monitor, so the same output serves both the tests and a human
watching the demo.

## Board → host

Four line kinds, distinguished by the first token.

| Kind | Shape | Meaning |
| --- | --- | --- |
| `READY` | `READY role=<role> fw=<hash>` | Sent once, after `setup()` completes. |
| `EVT` | `EVT name=<NAME> t=<millis> [k=v ...]` | Something happened. Tests assert on these. |
| `OK` | `OK cmd=<CMD>` | A host command was accepted. |
| `LOG` | `LOG <free text>` | Human-facing diagnostics. Tests ignore these entirely. |

Examples:

```
READY role=chime fw=3f9a1c04
LOG ble: advertising as Doorbell
OK cmd=PRESS
EVT name=PRESS t=48210
EVT name=LINK_UP t=49355
EVT name=RING_SENT t=49402
EVT name=ACK_LED_ON t=49402
EVT name=LINK_DOWN t=49440
EVT name=ACK_LED_OFF t=50402
```

Rules:

- **One event per line.** Never split an event across lines.
- `t=` is the board's `millis()`. It is useful in transcripts for debugging but
  tests do **not** assert on it — the two boards' clocks are independent and
  there is no wire between them to synchronise. All timing assertions use host
  arrival timestamps.
- Anything the firmware wants to print that isn't one of these four kinds must
  go behind `LOG`. Unrecognised lines are captured in the transcript but are
  invisible to `expect()`.

### Events

| Event | Emitted by | When |
| --- | --- | --- |
| `PRESS` | ringer | The doorbell button was pressed (physically *or* via the `PRESS` command). |
| `LINK_UP` | both | BLE connection established — on the ringer, part of a ring transaction. |
| `LINK_DOWN` | both | BLE connection dropped. On the ringer this is expected immediately after every ring. |
| `RING_SENT` | ringer | The write to the ring characteristic was **acknowledged** by the chime. |
| `RING_FAILED` | ringer | The ring could not be delivered. Carries `reason=no_peer` or `reason=write_failed`. |
| `CHIME_ON` | chime | The moment the chime LED is driven on. |
| `CHIME_OFF` | chime | The moment the chime LED is driven off. |
| `ACK_LED_ON` | ringer | The moment the ringer's receipt LED is driven on — only ever after `RING_SENT`. |
| `ACK_LED_OFF` | ringer | The moment the ringer's receipt LED is driven off. |

The ringer holds no connection while idle, so `LINK_UP` and `LINK_DOWN` are not
status changes to sit and watch — they bracket each ring. A ring transaction
reads, in order: `PRESS`, `LINK_UP`, `RING_SENT`, `ACK_LED_ON`, `LINK_DOWN`,
`ACK_LED_OFF`. A failed one reads `PRESS`, then `RING_FAILED`, with no
`ACK_LED_ON` at all.

Note that **every LED transition on either board has a matching event**. That is
what makes the LEDs testable at all — see the rule below.

**`CHIME_ON` / `CHIME_OFF` and `ACK_LED_ON` / `ACK_LED_OFF` must be emitted
from the same function that drives their LED pin**, not from the BLE callback that decides to chime:

```cpp
void setChime(bool on) {
  digitalWrite(LED_PIN, on ? LOW : HIGH);   // active low
  emitEvent(on ? "CHIME_ON" : "CHIME_OFF");
}
```

The harness can read serial but cannot see the LED. Tying the event to the pin
write is what makes a passing test mean a lit LED. If the event is emitted
anywhere else, the suite can go green while the board sits dark.

`setAckLed()` is the same shape. The ringer's LED is a delivery receipt now, not
a link indicator: nothing may light it except an acknowledged write, so
`ACK_LED_ON` must never be emitted without a preceding `RING_SENT`.

The same applies on the input side: the button ISR and the `PRESS` command must
both funnel into one `onButtonPress()` that emits `EVT name=PRESS`. That way the
tests and the live demo exercise the same code path.

## Host → board

Commands are bare uppercase words terminated by `\n`. Each is acknowledged with
`OK cmd=<CMD>`.

| Command | Effect |
| --- | --- |
| `PRESS` | Inject a button press — identical to a physical press. Ringer only. |
| `RESET` | Return to idle: LEDs off, counters cleared, any ring in progress abandoned and the ringer disconnected. Does **not** restart the firmware or re-emit `READY`. |
| `REBOOT` | Re-run initialisation: drop the BLE link, clear all state, emit a fresh `READY`. |
| `STATUS` | Report current state. Chime: `EVT name=STATUS link=up\|down chiming=0\|1`. Ringer: `EVT name=STATUS link=up\|down ringing=0\|1`. |
| `PING` | Liveness check. Acknowledge and do nothing else. |

`STATUS` exists so tests can ask "what is true *right now*" instead of trying to
catch an event that may have been emitted before the test started watching. Both
boards must answer it, and must answer it promptly at every point in a ring —
including while the ringer is scanning, which is precisely when a blocking
connect call would make the board look hung.

`ringing=1` means the ringer is in a transaction: from the press until the
receipt LED goes out. `link=up` on the ringer is therefore a brief state seen
only mid-ring; between rings it reports `link=down`, and that is the harness's
only handle on the low-power requirement.

`REBOOT` is a **software** restart — do not call `NVIC_SystemReset()`. The Nano
33 IoT has native USB, so a real MCU reset re-enumerates the USB device and
invalidates the harness's open port handle mid-test. Re-run whatever `setup()`
does — disconnect BLE, reset state, re-emit `READY` — and leave the USB link
alone. Tests use this to simulate a board dropping off and coming back.

The harness sends `RESET` before every test, so `RESET` must leave the board in
a known state — idle, LEDs off, ringer disconnected and not scanning — without
rebooting.

Unknown commands should be answered with `LOG unknown command: <text>` and
otherwise ignored — never with `OK`.

## Boot banner

`READY` gates the whole harness. Every fixture opens the port and waits for it
rather than sleeping for a fixed interval.

- `role=` must be `ringer` or `chime` and is checked against `boards.ini`, so a
  board flashed with the wrong role fails loudly instead of mysteriously.
- `fw=` is a build hash injected at compile time via
  `-DFW_HASH=<hash>` and stringified in the firmware. The harness checks it
  against the hash it just built, which makes it impossible to pass a test run
  against stale firmware that failed to upload.

```cpp
#define _STR(x) #x
#define STR(x) _STR(x)
Serial.print("READY role=" ROLE_NAME " fw=");
Serial.println(STR(FW_HASH));
```
