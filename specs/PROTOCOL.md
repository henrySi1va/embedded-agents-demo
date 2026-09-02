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
EVT name=ACK_LED_BLINK t=48210
EVT name=LINK_UP t=49355
EVT name=RING_SENT t=49402
EVT name=ACK_LED_ON t=49402
EVT name=LINK_DOWN t=49440
EVT name=ACK_LED_OFF t=52402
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
| `CHIME_ON` | chime | The moment the chime LED is driven on, solid, for `CHIME_DURATION_MS`. |
| `CHIME_OFF` | chime | The moment the chime LED is driven off. |
| `ACK_LED_BLINK` | ringer | The ringer's LED entered its "ring in progress" blink — emitted once, at the press. |
| `ACK_LED_ON` | ringer | The moment the ringer's receipt LED is driven **solid** — only ever after `RING_SENT`. |
| `ACK_LED_OFF` | ringer | The moment the ringer's LED goes dark, from either blinking or solid. |

The ringer's radio is off while idle, so `LINK_UP` and `LINK_DOWN` are not
status changes to sit and watch — they bracket each ring. A ring transaction
reads, in order: `PRESS`, `ACK_LED_BLINK`, `LINK_UP`, `RING_SENT`, `ACK_LED_ON`,
`LINK_DOWN`, `ACK_LED_OFF`. A failed one reads `PRESS`, `ACK_LED_BLINK`,
`RING_FAILED`, `ACK_LED_OFF` — the blink stops and the LED goes dark without
ever going solid, so there is no `ACK_LED_ON` on a failure.

`ACK_LED_BLINK` is emitted once per ring, not once per toggle. The blink's
individual on/off transitions are deliberately silent: an event every 125 ms
would bury the transcript that failures are debugged from. That is the one
place in this protocol where a pin write has no matching event, and the cost is
that the harness cannot tell a blinking LED from a stuck one.

Note that **every LED transition on either board has a matching event**. That is
what makes the LEDs testable at all — see the rule below.

**`CHIME_ON` / `CHIME_OFF` and `ACK_LED_BLINK` / `ACK_LED_ON` / `ACK_LED_OFF`
must be emitted from the same function that owns their LED pin**, not from the
BLE callback that decides to chime:

```cpp
void setChime(bool on) {
  digitalWrite(LED_PIN, on ? LOW : HIGH);   // active low
  emitEvent(on ? "CHIME_ON" : "CHIME_OFF");
}
```

The harness can read serial but cannot see the LED. Tying the event to the pin
write is what makes a passing test mean a lit LED. If the event is emitted
anywhere else, the suite can go green while the board sits dark.

`setAckLed()` is the same shape with three states instead of two — it is the
sole owner of the ringer's LED pin, and every transition between `OFF`, `BLINK`,
and `SOLID` emits its event there:

```cpp
enum AckLed { ACK_OFF, ACK_BLINK, ACK_SOLID };

void setAckLed(AckLed mode) {
  ackMode = mode;                            // loop() toggles the pin while blinking
  digitalWrite(LED_PIN, mode == ACK_SOLID ? LOW : HIGH);   // active low
  emitEvent(mode == ACK_SOLID   ? "ACK_LED_ON"
          : mode == ACK_BLINK   ? "ACK_LED_BLINK"
                                : "ACK_LED_OFF");
}
```

The ringer's LED is a progress indicator *and* a delivery receipt, and the two
must not be confused on the wire. Blinking means a ring is in flight; solid
means the chime acknowledged the write. Nothing may drive it solid except an
acknowledged write, so **`ACK_LED_ON` must never be emitted without a preceding
`RING_SENT`** — `ACK_LED_BLINK` is what a press is allowed to produce.

The same applies on the input side: the button ISR and the `PRESS` command must
both funnel into one `onButtonPress()` that emits `EVT name=PRESS`. That way the
tests and the live demo exercise the same code path.

## Host → board

Commands are bare uppercase words terminated by `\n`. Each is acknowledged with
`OK cmd=<CMD>`.

| Command | Effect |
| --- | --- |
| `PRESS` | Inject a button press — identical to a physical press. Ringer only. |
| `RESET` | Return to idle: LEDs off and not blinking, counters cleared, any ring in progress abandoned, the ringer disconnected and its radio powered down. Does **not** restart the firmware or re-emit `READY`. |
| `REBOOT` | Re-run initialisation: drop the BLE link, clear all state, leave the ringer's radio off, emit a fresh `READY`. |
| `STATUS` | Report current state. Chime: `EVT name=STATUS link=up\|down chiming=0\|1`. Ringer: `EVT name=STATUS link=up\|down ringing=0\|1`. |
| `PING` | Liveness check. Acknowledge and do nothing else. |

`STATUS` exists so tests can ask "what is true *right now*" instead of trying to
catch an event that may have been emitted before the test started watching. Both
boards must answer it, and must answer it promptly at every point in a ring —
including while the ringer is scanning, which is precisely when a blocking
connect call would make the board look hung.

`ringing=1` means the ringer is in a transaction: from the press until the
receipt LED goes out — the blinking window and the solid window both count.
`link=up` on the ringer is therefore a brief state seen only mid-ring; between
rings it reports `link=down`, and that is the harness's only handle on the
low-power requirement. Note what it does *not* prove: `link=down` is reported
identically whether the radio was powered down with `BLE.end()` or merely left
initialised and quiet.

`REBOOT` is a **software** restart — do not call `NVIC_SystemReset()`. The Nano
33 IoT has native USB, so a real MCU reset re-enumerates the USB device and
invalidates the harness's open port handle mid-test. Re-run whatever `setup()`
does — disconnect BLE, reset state, re-emit `READY` — and leave the USB link
alone. Tests use this to simulate a board dropping off and coming back.

The harness sends `RESET` before every test, so `RESET` must leave the board in
a known state — idle, LEDs off and not blinking, ringer disconnected, not
scanning, and with its radio powered down — without rebooting.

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
