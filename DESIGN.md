# Doorbell design specification

What the firmware must do. `PROTOCOL.md` defines how it talks to the harness;
`HARDWARE.md` defines what it is wired to. This document is the behaviour.

Read the coverage table at the bottom before assuming the tests will catch a
mistake — several behaviours here are deliberately untested.

## Overview

Two Arduino Nano 33 IoT boards, identical circuits, one sketch, two build-time
roles. Pressing the button on the **ringer** lights the LED on the **chime** for
one second. All communication is BLE; there is no wire between the boards.

The ringer is the battery-powered half, so **it holds no BLE connection while
idle**. A press is what brings the radio up: scan, connect, write, confirm,
disconnect. Between rings the ringer is dark and silent, and its LED is not a
link indicator — it is the receipt telling the person at the door that the
chime got the message.

```
   ringer (BLE central, idle radio off)      chime (BLE peripheral)
   ┌──────────────────┐                      ┌──────────────────┐
   │ button  D17      │  press ──▶ connect   │ LED     D21      │
   │ LED     D21 ●    │  ── BLE write ───▶   │      ● chime     │
   │  "sent" receipt  │  ◀── write ack ──    │   1 second       │
   │                  │  then disconnect     │   advertising    │
   └──────────────────┘                      └──────────────────┘
```

Only one ring is in flight at a time. The whole sequence — press to receipt —
is a single non-reentrant transaction on the ringer.

## Constants

| Name | Value | Meaning |
| --- | --- | --- |
| `CHIME_DURATION_MS` | 1000 | How long the chime LED stays lit |
| `ACK_DURATION_MS` | 1000 | How long the ringer's receipt LED stays lit |
| `DEBOUNCE_MS` | 25 | Button settling time |
| `RING_LATENCY_BUDGET_MS` | 5000 | Press to chime LED lit, end to end, including connection setup |
| `CONNECT_TIMEOUT_MS` | 10000 | Give up scanning for the chime and report failure |
| `SERVICE_UUID` | `19b10000-e8f2-537e-4f6c-d104768a1214` | Doorbell service |
| `RING_CHAR_UUID` | `19b10001-e8f2-537e-4f6c-d104768a1214` | Ring characteristic, `byte`, **write with response** |
| `LOCAL_NAME` | `Doorbell` | Advertised name |

`RING_LATENCY_BUDGET_MS` is five seconds, not five hundred milliseconds, and
that is the price of the low-power design: a press now pays for a scan and a
connection before anything can be written. Do not try to win that budget back by
holding the link open.

## Chime board (BLE peripheral)

Advertises the doorbell service and waits. Its LED is the bell. The chime is the
mains-powered half — it advertises continuously and is always discoverable.

**States:** `IDLE` → `CHIMING` → `IDLE`

| Trigger | Action |
| --- | --- |
| Boot | Advertise as `Doorbell`; LED off; emit `READY` |
| Central connects | Emit `LINK_UP`; serve the ring characteristic |
| Ring characteristic written, state `IDLE` | `setChime(true)`, emit `CHIME_ON`, start a 1000 ms timer |
| Timer expires | `setChime(false)`, emit `CHIME_OFF`, return to `IDLE` |
| Ring characteristic written, state `CHIMING` | **Ignore it.** Do not extend or restart the chime. Emit `LOG ring ignored: already chiming` |
| Central disconnects | Emit `LINK_DOWN`, resume advertising, finish any chime in progress |
| `RESET` command | LED off, state `IDLE`, counters cleared; keep advertising |
| `REBOOT` command | Re-run initialisation in software: drop any connection, resume advertising, emit a fresh `READY` |

A chime in progress is independent of the link. The ringer disconnects as soon
as its write is acknowledged, which is normally *during* the chime — so
`LINK_DOWN` arriving before `CHIME_OFF` is the expected sequence, not a fault,
and the chime must never cut its LED short because the central went away.

The chime board's button (D17) is unused. Leave it unconfigured rather than
inventing behaviour for it.

## Ringer board (BLE central)

Idles with no connection. A press runs one ring transaction and then returns to
idle. Its LED is the delivery receipt.

**States:** `IDLE` → `CONNECTING` → `SENDING` → `IDLE`

| Trigger | Action |
| --- | --- |
| Boot | Radio idle, **not** scanning and not connected; LED off; emit `READY` |
| Button pressed (debounced) or `PRESS` command, state `IDLE` | `onButtonPress()`: emit `PRESS`, enter `CONNECTING`, start scanning for `SERVICE_UUID` |
| Peer found | Connect, discover the ring characteristic, emit `LINK_UP`, enter `SENDING` |
| Write acknowledged | Emit `RING_SENT`, `setAckLed(true)` → `ACK_LED_ON`, start a 1000 ms timer, then disconnect |
| Disconnected | Emit `LINK_DOWN`, stop scanning, radio idle |
| Receipt timer expires | `setAckLed(false)` → `ACK_LED_OFF`, return to `IDLE` |
| No peer within `CONNECT_TIMEOUT_MS` | Emit `RING_FAILED reason=no_peer`, `LOG` it, stop scanning, LED stays dark, return to `IDLE` |
| Write not acknowledged, or link lost mid-transaction | Emit `RING_FAILED reason=write_failed`, `LOG` it, disconnect, LED stays dark, return to `IDLE` |
| Button pressed while not `IDLE` | Emit `PRESS`, then `LOG press dropped: ring in progress`. **Do not queue it** |
| `RESET` command | Abort any ring in progress, disconnect, LED off, counters cleared, return to `IDLE` |
| `REBOOT` command | Re-run initialisation in software: drop the link, LED off, radio idle, emit a fresh `READY` |

### The receipt is an acknowledgement, not an optimism

`setAckLed(true)` fires only after the **write is acknowledged by the chime's
BLE stack** — that is, a GATT write *request* (write with response), not a write
command. `ArduinoBLE`'s `BLECharacteristic::writeValue()` returns whether the
peer acknowledged; that return value is the only thing allowed to light the
receipt LED.

Lighting the LED when the button is pressed, or when the connection succeeds,
defeats the entire point: the person at the door would get a receipt for a
message that never arrived. If the write is not acknowledged, the LED stays
dark and `RING_FAILED` is emitted.

The receipt is a *delivery* confirmation, not proof that the chime rang. If the
chime is already chiming it ignores the write, and the ringer still shows a
successful receipt. That is correct — the request was delivered.

### Low power

The ringer's radio is up only for the duration of a ring transaction:

- **Idle means idle.** No scanning, no advertising, no connection. Start
  scanning inside `onButtonPress()`, not in `setup()`.
- **Disconnect as soon as the write is acknowledged.** Do not hold the link for
  the receipt window; the LED timer and the radio are unrelated.
- **No background reconnect loop.** There is no link to maintain, so there is
  nothing to re-establish. The next press starts the next scan.
- **No retry storm.** One connect attempt per press, bounded by
  `CONNECT_TIMEOUT_MS`. A failed ring ends in `RING_FAILED`, not in a retry.

`BLE.end()` when idle and `BLE.begin()` at the start of a transaction is the
straightforward way to do this on the NINA-W102; keeping `BLE.begin()` in
`setup()` and merely not scanning is acceptable but leaves the radio powered.
Whichever route, the observable contract is the same: between rings the ringer
reports `link=down` and is not connected to anything.

## Rules that make this testable

These are not stylistic preferences; the test suite depends on them.

1. **Every LED write goes through a setter that emits its event.** One function
   per LED — `setChime(bool)` and `setAckLed(bool)` — each doing the
   `digitalWrite` and the `emitEvent` together. The harness reads serial, not
   photons; this is the only thing making a passing test mean a lit LED.
   Remember the LED is **active low**: `digitalWrite(pin, LOW)` is on.
2. **Both press paths converge.** The button ISR and the `PRESS` command both
   call one `onButtonPress()`. The tests drive the command; the demo uses a
   finger; both must exercise identical code.
3. **`RESET` returns both boards to idle without rebooting.** It runs before
   every test: LEDs off, counters cleared, any in-flight ring abandoned, the
   ringer disconnected. It must not re-emit `READY` and must not leave the
   ringer scanning.
4. **`REBOOT` is a software restart, never `NVIC_SystemReset()`.** These boards
   have native USB: a real MCU reset re-enumerates the device and invalidates
   the harness's open port mid-test. Re-run what `setup()` does and leave USB
   alone.
5. **Nothing blocks.** No `delay()` for the chime duration, the receipt
   duration, or the connection attempt — use `millis()` deadlines and a state
   machine. A board sitting in `delay()` or spinning inside a blocking connect
   cannot answer `STATUS`, and the harness will read that as a hang. This
   matters more than it did with a permanent link: the connect path is now on
   the critical path of every ring.
6. **Unrecognised serial input gets `LOG unknown command:`, never `OK`.**

## Test coverage

The suite in `tests/test_doorbell.py` is the definition of done, but it does not
cover everything in this document. Behaviours in the untested list still have to
be implemented correctly — they simply fail silently if they are not.

**Covered by tests:**

| Behaviour | Test |
| --- | --- |
| Press connects and lights the chime within 5 s | `test_press_lights_the_chime` |
| Chime self-extinguishes after 1000 ms ±200 ms | `test_chime_turns_itself_off` |
| Receipt LED lights only after the write is acknowledged, for 1000 ms | `test_ringer_confirms_delivery` |
| Ringer returns to `link=down` after every ring | `test_ringer_drops_the_link_after_ringing` |
| A press during a ring is dropped, not queued | `test_press_while_ringing_is_ignored` |
| Three consecutive presses each ring | `test_consecutive_presses_each_ring` |
| Ringing works again after the chime board reboots | `test_chime_recovers_after_reboot` |
| Both boards idle and disconnected at session start | session fixture precondition |
| Correct role and firmware hash on each board | session fixture precondition |

**Deliberately not covered:**

| Behaviour | Why not |
| --- | --- |
| Physical button press | Needs a finger; the demo covers it. The `PRESS` command shares the code path, so only the ISR and debounce are untested |
| Debounce timing | Only reachable through the physical button |
| **The LEDs are actually lit** | The harness cannot see light. Events prove the pin was written, not that the LED works — a backwards active-low polarity or a dead LED passes every test |
| **Actual power draw** | Needs a meter. `link=down` between rings is a proxy for "radio idle", not a measurement — a firmware that scans continuously and merely refuses to connect would pass |
| A write arriving while the chime is already chiming | The ringer serialises presses, so the harness can no longer produce two rings inside one 1000 ms chime window. Specified, unverified |
| `RING_FAILED` paths | Would need the chime forced off the air mid-test; the behaviour is specified but unverified |
| BLE range, interference | Out of scope |

Those middle rows are the honest limit of this approach: **the suite can be
entirely green with both LEDs dark and the radio never sleeping.** Before the
demo, press the button once and look at both boards — chime lights, ringer
lights a moment later. That thirty-second check is the only thing standing
between "tests pass" and "the doorbell works", and no amount of test
infrastructure removes it.
