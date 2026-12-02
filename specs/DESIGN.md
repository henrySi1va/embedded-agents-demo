# Doorbell design specification

What the firmware must do. `PROTOCOL.md` defines how it talks to the harness;
`HARDWARE.md` defines what it is wired to. This document is the behaviour.

Read the coverage table at the bottom before assuming the tests will catch a
mistake — several behaviours here are deliberately untested.

## Overview

Two Arduino Nano 33 IoT boards, identical circuits, one sketch, two build-time
roles. Pressing the button on the **ringer** lights the LED on the **chime**
solid for three seconds. All communication is BLE; there is no wire between the
boards.

The ringer is the battery-powered half, so **its radio is off while idle**. A
press is what powers the radio up: begin, scan, connect, write, confirm,
disconnect, end. Between rings the ringer is dark and silent, and its LED is not
a link indicator — it is the progress-and-receipt light for the person standing
at the door.

That LED has three states, and the difference between them is the whole point:

| Ringer LED | Meaning |
| --- | --- |
| dark | Nothing in flight |
| **blinking** | A ring is in progress — the radio is up, still trying |
| **solid, 3 s** | The chime acknowledged the write; it got the message |

```
   ringer (BLE central, radio off when idle)   chime (BLE peripheral)
   +--------------------------+                +--------------------+
   | button D17               |  press         | LED    D21         |
   | LED    D21               |  radio up      |                    |
   |   o blinking = trying    |  -- write -->  |    * solid 3 s     |
   |   * solid 3 s = got it   |  <-- ack ---   |                    |
   |                          |  disconnect,   |   advertising      |
   |                          |  radio off     |   continuously     |
   +--------------------------+                +--------------------+
```

Only one ring is in flight at a time. The whole sequence — press to receipt —
is a single non-reentrant transaction on the ringer.

## Constants

| Name | Value | Meaning |
| --- | --- | --- |
| `CHIME_DURATION_MS` | 3000 | How long the chime LED stays solid |
| `ACK_DURATION_MS` | 3000 | How long the ringer's receipt LED stays solid after delivery |
| `ACK_BLINK_PERIOD_MS` | 250 | One full on/off cycle of the ringer's in-progress blink |
| `DEBOUNCE_MS` | 25 | Button settling time |
| `RING_LATENCY_BUDGET_MS` | 5000 | Press to chime LED lit, end to end, including connection setup |
| `CONNECT_TIMEOUT_MS` | 10000 | Give up scanning for the chime and report failure |
| `SERVICE_UUID` | `19b10000-e8f2-537e-4f6c-d104768a1214` | Doorbell service |
| `RING_CHAR_UUID` | `19b10001-e8f2-537e-4f6c-d104768a1214` | Ring characteristic, `byte`, **write with response** |
| `LOCAL_NAME` | `Doorbell` | Advertised name |

`RING_LATENCY_BUDGET_MS` is five seconds, not five hundred milliseconds, and
that is the price of the low-power design: a press now pays for powering the
radio up, then a scan and a connection, before anything can be written. Do not
try to win that budget back by holding the link open or by leaving the radio
running. The blinking LED is what covers that wait for the person at the door.

## Chime board (BLE peripheral)

Advertises the doorbell service and waits. Its LED is the bell. The chime is the
mains-powered half — it advertises continuously and is always discoverable.

**States:** `IDLE` → `CHIMING` → `IDLE`

| Trigger | Action |
| --- | --- |
| Boot | Advertise as `Doorbell`; LED off; emit `READY` |
| Central connects | Emit `LINK_UP`; serve the ring characteristic |
| Ring characteristic written, state `IDLE` | `setChime(true)`, emit `CHIME_ON`, start a `CHIME_DURATION_MS` (3000 ms) timer |
| Timer expires | `setChime(false)`, emit `CHIME_OFF`, return to `IDLE` |
| Ring characteristic written, state `CHIMING` | **Ignore it.** Do not extend or restart the chime. Emit `LOG ring ignored: already chiming` |
| Central disconnects | Emit `LINK_DOWN`, resume advertising, finish any chime in progress |
| `RESET` command | LED off, state `IDLE`, counters cleared; keep advertising |
| `REBOOT` command | Re-run initialisation in software: drop any connection, resume advertising, emit a fresh `READY` |

The chime LED is solid for the whole three seconds — it does not blink, pulse,
or fade. Blinking belongs to the ringer, where it means "still trying"; on the
chime there is nothing to be uncertain about.

A chime in progress is independent of the link. The ringer disconnects as soon
as its write is acknowledged, which is now always *during* the chime — the
receipt window and the chime window are both three seconds and the ringer drops
the link within milliseconds of the acknowledgement — so `LINK_DOWN` arriving
before `CHIME_OFF` is the expected sequence, not a fault, and the chime must
never cut its LED short because the central went away.

The chime board's button (D17) is unused. Leave it unconfigured rather than
inventing behaviour for it.

## Ringer board (BLE central)

Idles with its radio off. A press powers the radio up, runs one ring
transaction, and powers it back down. Its LED blinks for the duration of the
attempt and then goes solid as the delivery receipt.

**States:** `IDLE` → `CONNECTING` → `SENDING` → `IDLE`

| Trigger | Action |
| --- | --- |
| Boot | Radio **off** — not initialised, not scanning, not connected; LED off; emit `READY` |
| Button pressed (debounced) or `PRESS` command, state `IDLE` | `onButtonPress()`: emit `PRESS`, `setAckLed(BLINK)` → `ACK_LED_BLINK`, enter `CONNECTING`, power the radio up and start scanning for `SERVICE_UUID` |
| Peer found | Connect, discover the ring characteristic, emit `LINK_UP`, enter `SENDING` |
| Write acknowledged | Emit `RING_SENT`, `setAckLed(SOLID)` → `ACK_LED_ON`, start an `ACK_DURATION_MS` (3000 ms) timer, then disconnect |
| Disconnected | Emit `LINK_DOWN`, stop scanning, power the radio down |
| Receipt timer expires | `setAckLed(OFF)` → `ACK_LED_OFF`, return to `IDLE` |
| No peer within `CONNECT_TIMEOUT_MS` | Emit `RING_FAILED reason=no_peer`, `LOG` it, stop scanning, power the radio down, `setAckLed(OFF)` → `ACK_LED_OFF`, return to `IDLE` |
| Write not acknowledged, or link lost mid-transaction | Emit `RING_FAILED reason=write_failed`, `LOG` it, disconnect, power the radio down, `setAckLed(OFF)` → `ACK_LED_OFF`, return to `IDLE` |
| Button pressed while not `IDLE` | Emit `PRESS`, then `LOG press dropped: ring in progress`. **Do not queue it**, and do not disturb the LED — it is already blinking or solid for the ring that owns it |
| `RESET` command | Abort any ring in progress, disconnect, power the radio down, `setAckLed(OFF)`, counters cleared, return to `IDLE` |
| `REBOOT` command | Re-run initialisation in software: drop the link, `setAckLed(OFF)`, radio off, emit a fresh `READY` |

### The receipt LED: blinking means trying, solid means delivered

The ringer's LED answers one question — *did the message get through?* — and it
answers it in three stages.

**Blinking starts at the press**, inside `onButtonPress()`, at the same moment
`PRESS` is emitted. It is a progress indicator: the radio is coming up, the scan
is running, a connection is being made. Under the worst case allowed by
`CONNECT_TIMEOUT_MS` that is ten seconds of blinking, and a person standing at
the door with no feedback at all for ten seconds will press the button again —
which the ringer then has to drop. The blink is what stops that happening.

The blink is symmetric: on for half of `ACK_BLINK_PERIOD_MS`, off for the other
half, driven from `millis()` in `loop()` like everything else. It is not
`delay()`-based, and it must keep blinking while the scan and connect are in
progress — a blink that freezes is the same signal as a board that has hung.

**Solid comes only from an acknowledgement.** `setAckLed(SOLID)` fires only
after the **write is acknowledged by the chime's BLE stack** — that is, a GATT
write *request* (write with response), not a write command. Whatever your BLE
stack reports as the peer's acknowledgement of that write is the only thing
allowed to make the LED solid. It then stays solid for `ACK_DURATION_MS`,
three seconds, and goes dark.

Going solid at the press, or when the connection succeeds, defeats the entire
point: the person at the door would get a receipt for a message that never
arrived. That is exactly what the blink is for — it says *working on it*
without claiming delivery. If the write is never acknowledged, the LED goes
from blinking straight to dark and `RING_FAILED` is emitted; it never goes
solid.

The receipt is a *delivery* confirmation, not proof that the chime rang. If the
chime is already chiming it ignores the write, and the ringer still shows a
successful receipt. That is correct — the request was delivered.

The three stages are three distinct events on the wire — `ACK_LED_BLINK`,
`ACK_LED_ON`, `ACK_LED_OFF` — and all three come out of the one `setAckLed()`
that owns the pin. See `PROTOCOL.md`.

### Low power

**The ringer's radio is off between rings, not merely idle.** This is the
strictest requirement in the document, and it is a change from "connected only
while ringing": not scanning is not good enough, because a NINA-W102 that is
initialised and quiet still draws its supply current all day.

- **`BLE.begin()` belongs in `onButtonPress()`, `BLE.end()` at the end of every
  transaction.** Not in `setup()`. The ringer boots with the radio down and
  stays that way until a finger touches the button.
- **Every exit path powers it down.** Successful ring, `no_peer` timeout,
  `write_failed`, `RESET`, `REBOOT` — each one ends with the radio off. A
  failure path that leaves the module initialised is the leak that will actually
  happen.
- **Disconnect and `BLE.end()` as soon as the write is acknowledged.** Do not
  hold the link — or the radio — for the three-second receipt window. The LED
  timer and the radio are unrelated; the LED is still solid long after the
  module is off.
- **No background reconnect loop.** There is no link to maintain, so there is
  nothing to re-establish. The next press starts the next scan.
- **No retry storm.** One connect attempt per press, bounded by
  `CONNECT_TIMEOUT_MS`. A failed ring ends in `RING_FAILED`, not in a retry.

The cost is paid at the front of every ring: `BLE.begin()` on the NINA-W102 is
not instant, and it now sits inside `RING_LATENCY_BUDGET_MS` along with the scan
and the connect. That is the trade the blinking LED exists to cover. If the
budget is tight, shorten the scan, not the sleep.

`setup()` on the ringer may call `BLE.begin()` once to verify the module is
present, but only if it calls `BLE.end()` immediately afterwards and before
`READY` is emitted. The chime is mains-powered and is exempt from all of this —
it advertises continuously.

The observable contract is unchanged and remains weak: between rings the ringer
reports `link=down` and is not connected to anything. The harness cannot see the
difference between "radio off" and "radio on but idle" — see the coverage table.

## Rules that make this testable

These are not stylistic preferences; the test suite depends on them.

1. **Every LED state change goes through a setter that emits its event.** One
   function per LED — `setChime(bool)` on the chime and `setAckLed(mode)` on the
   ringer, where mode is `OFF`, `BLINK`, or `SOLID` — each owning both the pin
   and the `emitEvent`. The harness reads serial, not photons; this is the only
   thing making a passing test mean a lit LED. Remember the LED is **active
   low**: `digitalWrite(pin, LOW)` is on.

   The blink is the one place where pin writes and events do not correspond
   one-to-one: `setAckLed(BLINK)` emits `ACK_LED_BLINK` once, and the individual
   toggles after that are driven from `loop()` and emit nothing. Flooding the
   port with an event every 125 ms would drown the transcript that failures are
   read from. The consequence is that the blink's cadence is unobservable to the
   harness — it is in the untested list below.
2. **Both press paths converge.** The debounced button path and the `PRESS`
   command both call one `onButtonPress()`. The tests drive the command; the
   demo uses a finger; both must exercise identical code.
3. **`RESET` returns both boards to idle without rebooting.** It runs before
   every test: LEDs off and not blinking, counters cleared, any in-flight ring
   abandoned, the ringer disconnected with its radio powered down. It must not
   re-emit `READY`, must not leave the ringer scanning, and must not leave the
   radio initialised.
4. **`REBOOT` is a software restart, never `NVIC_SystemReset()`.** These boards
   have native USB: a real MCU reset re-enumerates the device and invalidates
   the harness's open port mid-test. Re-run what `setup()` does and leave USB
   alone.
5. **Nothing blocks.** No `delay()` for the chime duration, the receipt
   duration, the blink, or the connection attempt — use `millis()` deadlines and
   a state machine. A board sitting in `delay()` or spinning inside a blocking
   connect cannot answer `STATUS`, and the harness will read that as a hang.
   This matters more than it did with a permanent link: the connect path is now
   on the critical path of every ring, and it is also the window the LED has to
   keep blinking through.
6. **Unrecognised serial input gets `LOG unknown command:`, never `OK`.**

## Test coverage

The suite in `tests/test_doorbell.py` is the definition of done, but it does not
cover everything in this document. Behaviours in the untested list still have to
be implemented correctly — they simply fail silently if they are not.

**Covered by tests:**

| Behaviour | Test |
| --- | --- |
| Press connects and lights the chime within 5 s | `test_press_lights_the_chime` |
| Chime self-extinguishes after `CHIME_DURATION_MS` ±200 ms | `test_chime_turns_itself_off` |
| Receipt LED blinks from the press until the write is acknowledged | `test_ringer_blinks_while_ringing` |
| Receipt LED goes solid only after the write is acknowledged, for `ACK_DURATION_MS` | `test_ringer_confirms_delivery` |
| Ringer returns to `link=down` after every ring | `test_ringer_drops_the_link_after_ringing` |
| A press during a ring is dropped, not queued, and does not restart the blink | `test_press_while_ringing_is_ignored` |
| Three consecutive presses each ring | `test_consecutive_presses_each_ring` |
| Ringing works again after the chime board reboots | `test_chime_recovers_after_reboot` |
| Both boards idle and disconnected at session start | session fixture precondition |
| Correct role and firmware hash on each board | session fixture precondition |

**Deliberately not covered:**

| Behaviour | Why not |
| --- | --- |
| Physical button press | Needs a finger; the demo covers it. The `PRESS` command shares the code path, so only the button path and its debounce are untested |
| Debounce timing | Only reachable through the physical button |
| **The LEDs are actually lit** | The harness cannot see light. Events prove the pin was written, not that the LED works — a backwards active-low polarity or a dead LED passes every test |
| **The blink cadence** | `test_ringer_blinks_while_ringing` proves the ringer entered blink mode at the press; the toggles themselves emit nothing (rule 1). A "blink" that sat solid, sat dark, or ran at the wrong period passes |
| **Actual power draw, and `BLE.end()`** | Needs a meter. `link=down` between rings is a proxy for "not connected", not for "radio off" — a firmware that never calls `BLE.end()`, or that scans continuously and merely refuses to connect, passes every test. This is now the single largest gap between the suite and the spec |
| A write arriving while the chime is already chiming | The ringer serialises presses, and its own receipt window is as long as the chime's, so the harness cannot produce two rings inside one 3000 ms chime window. Specified, unverified |
| `RING_FAILED` paths | Would need the chime forced off the air mid-test; the behaviour is specified but unverified |
| BLE range, interference | Out of scope |

Those middle rows are the honest limit of this approach: **the suite can be
entirely green with both LEDs dark and the radio never sleeping.** Before the
demo, press the button once and watch both boards through one full cycle — the
ringer's LED starts blinking on the press, the chime lights solid for three
seconds, and the ringer's LED goes solid for three seconds of its own before
both go dark. That thirty-second check is the only thing standing between "tests
pass" and "the doorbell works", and no amount of test infrastructure removes it.
If you have a meter, put it on the ringer's supply between rings; that is the
other thing the suite cannot tell you.
