# Doorbell design specification

What the firmware must do. `PROTOCOL.md` defines how it talks to the harness;
`HARDWARE.md` defines what it is wired to. This document is the behaviour.

Read the coverage table at the bottom before assuming the tests will catch a
mistake — several behaviours here are deliberately untested.

## Overview

Two Arduino Nano 33 IoT boards, identical circuits, one sketch, two build-time
roles. Pressing the button on the **ringer** lights the LED on the **chime** for
one second. All communication is BLE; there is no wire between the boards.

```
   ringer (BLE central)                    chime (BLE peripheral)
   ┌──────────────────┐                    ┌──────────────────┐
   │ button  D17      │                    │ LED     D21      │
   │ LED     D21 ●    │  ── BLE write ──▶  │      ● chime     │
   │   link status    │                    │   1 second       │
   └──────────────────┘                    └──────────────────┘
```

## Constants

| Name | Value | Meaning |
| --- | --- | --- |
| `CHIME_DURATION_MS` | 1000 | How long the chime LED stays lit |
| `DEBOUNCE_MS` | 25 | Button settling time |
| `RING_LATENCY_BUDGET_MS` | 500 | Press to LED lit, end to end |
| `SERVICE_UUID` | `19b10000-e8f2-537e-4f6c-d104768a1214` | Doorbell service |
| `RING_CHAR_UUID` | `19b10001-e8f2-537e-4f6c-d104768a1214` | Ring characteristic, `byte`, write |
| `LOCAL_NAME` | `Doorbell` | Advertised name |

## Chime board (BLE peripheral)

Advertises the doorbell service and waits. Its LED is the bell.

**States:** `IDLE` → `CHIMING` → `IDLE`

| Trigger | Action |
| --- | --- |
| Boot | Advertise as `Doorbell`; LED off; emit `READY` |
| Central connects | Emit `LINK_UP`; keep advertising data current |
| Ring characteristic written, state `IDLE` | `setChime(true)`, emit `CHIME_ON`, start a 1000 ms timer |
| Timer expires | `setChime(false)`, emit `CHIME_OFF`, return to `IDLE` |
| Ring characteristic written, state `CHIMING` | **Ignore it.** Do not extend or restart the chime |
| Central disconnects | Emit `LINK_DOWN`, resume advertising, finish any chime in progress |
| `RESET` command | LED off, state `IDLE`, counters cleared — do *not* drop the BLE link |
| `REBOOT` command | Re-run initialisation in software: disconnect BLE, resume advertising, emit a fresh `READY` |

The chime board's button (D17) is unused. Leave it unconfigured rather than
inventing behaviour for it.

## Ringer board (BLE central)

Scans for the doorbell service, connects, and writes on each press. Its LED
reports link status.

**States:** `SCANNING` → `CONNECTED`, with `CONNECTED` → `SCANNING` on link loss

| Trigger | Action |
| --- | --- |
| Boot | Scan for `SERVICE_UUID`; LED off; emit `READY` |
| Peer found | Connect, discover the ring characteristic |
| Connected | `setLinkLed(true)`, emit `LINK_LED_ON`, then emit `LINK_UP` |
| Button pressed (debounced) or `PRESS` command | `onButtonPress()`: emit `PRESS`, write `1` to the ring characteristic |
| Button pressed while disconnected | Emit `PRESS`, then `LOG press dropped: no link`. **Do not queue it** |
| Link lost | `setLinkLed(false)`, emit `LINK_LED_OFF`, emit `LINK_DOWN`, resume scanning |
| `RESET` command | Clear counters; leave the link and the link LED alone |
| `REBOOT` command | Re-run initialisation in software: drop the link, LED off, emit a fresh `READY` |

Reconnection is automatic and continuous — the ringer keeps scanning until it
finds the chime again, with no retry limit and no backoff cap beyond BLE's own
scan interval.

## Rules that make this testable

These are not stylistic preferences; the test suite depends on them.

1. **Every LED write goes through a setter that emits its event.** One function
   per LED — `setChime(bool)` and `setLinkLed(bool)` — each doing the
   `digitalWrite` and the `emitEvent` together. The harness reads serial, not
   photons; this is the only thing making a passing test mean a lit LED.
   Remember the LED is **active low**: `digitalWrite(pin, LOW)` is on.
2. **Both press paths converge.** The button ISR and the `PRESS` command both
   call one `onButtonPress()`. The tests drive the command; the demo uses a
   finger; both must exercise identical code.
3. **`RESET` must not require a reconnect.** It returns logical state to idle
   and nothing more. It runs before every test, so a `RESET` that drops the BLE
   link would add a reconnect delay to every test in the suite.
4. **`REBOOT` is a software restart, never `NVIC_SystemReset()`.** These boards
   have native USB: a real MCU reset re-enumerates the device and invalidates
   the harness's open port mid-test. Re-run what `setup()` does and leave USB
   alone.
5. **Nothing blocks.** No `delay()` for the chime duration — use a `millis()`
   deadline. A board sitting in `delay()` cannot answer `STATUS`, and the
   harness will read that as a hang.
6. **Unrecognised serial input gets `LOG unknown command:`, never `OK`.**

## Test coverage

The suite in `tests/test_doorbell.py` is the definition of done, but it does not
cover everything in this document. Behaviours in the untested list still have to
be implemented correctly — they simply fail silently if they are not.

**Covered by tests:**

| Behaviour | Test |
| --- | --- |
| Press lights the chime within 500 ms | `test_press_lights_the_chime` |
| Chime self-extinguishes after 1000 ms ±200 ms | `test_chime_turns_itself_off` |
| Press during a chime is ignored | `test_press_while_chiming_does_not_retrigger` |
| Three consecutive presses each ring | `test_consecutive_presses_each_ring` |
| Ringer LED tracks link state both ways | `test_ringer_led_follows_the_link` |
| Link recovers after the chime board reboots | `test_chime_recovers_after_reboot` |
| Both boards pair on boot | session fixture precondition |
| Correct role and firmware hash on each board | session fixture precondition |

**Deliberately not covered:**

| Behaviour | Why not |
| --- | --- |
| Physical button press | Needs a finger; the demo covers it. The `PRESS` command shares the code path, so only the ISR and debounce are untested |
| Debounce timing | Only reachable through the physical button |
| **The LEDs are actually lit** | The harness cannot see light. Events prove the pin was written, not that the LED works — a backwards active-low polarity or a dead LED passes every test |
| Presses dropped while disconnected | Would need the link forced down mid-test; the behaviour is specified but unverified |
| BLE range, interference, power draw | Out of scope |

That third row is the honest limit of this approach: **the suite can be entirely
green with both LEDs dark.** Before the demo, press the button once and look at
the board. That thirty-second check is the only thing standing between "tests
pass" and "the doorbell works", and no amount of test infrastructure removes it.
