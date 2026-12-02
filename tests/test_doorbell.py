"""The specification for the doorbell, written as tests against real hardware.

These run on two Arduino Nano 33 IoT boards communicating over BLE. They are the
definition of "done": the firmware is finished when this file passes.

The ringer's radio is off while idle — a press is what powers it up — so these
tests never assume a standing link. Every ring pays for its own connection,
which is why the latency budget is seconds rather than milliseconds, and why the
ringer's LED blinks through the wait before it goes solid.

Timing is measured with host arrival timestamps (see device.py) — the boards'
millis() clocks are independent and cannot be compared to each other.
"""

import time

from device import wait_for_status

# --- specification -----------------------------------------------------------

MAX_RING_LATENCY_S = 5.0    # button press to chime LED lit, including connect
CHIME_DURATION_S = 3.0      # how long the chime LED stays solid
ACK_DURATION_S = 3.0        # how long the ringer's receipt LED stays solid
LED_TOLERANCE_S = 0.2       # slack on either LED duration
IDLE_TIMEOUT_S = 5.0        # ring finished to radio back down
REBOOT_TIMEOUT_S = 25.0     # peer reboot to ringable again


def ring(ringer, chime):
    """Drive one complete ring and return (press, chime_on).

    Waits for both boards to finish — the chime dark again and the ringer's
    receipt LED out after its solid window — so the next press starts from a
    genuinely idle ringer.
    """
    press = ringer.send_and_expect("PRESS", "PRESS")
    lit = chime.expect("CHIME_ON", timeout=MAX_RING_LATENCY_S)
    chime.expect("CHIME_OFF", timeout=CHIME_DURATION_S + 5.0)
    ringer.expect("ACK_LED_OFF", timeout=ACK_DURATION_S + 5.0)
    return press, lit


def test_press_lights_the_chime(ringer, chime):
    """Pressing the button on the ringer lights the LED on the chime.

    From cold: no link exists until the press creates one.
    """
    press = ringer.send_and_expect("PRESS", "PRESS")
    lit = chime.expect("CHIME_ON", timeout=MAX_RING_LATENCY_S + 5.0)

    latency = lit.ts - press.ts
    assert latency < MAX_RING_LATENCY_S, (
        f"chime lit {latency:.2f}s after the press, "
        f"budget is {MAX_RING_LATENCY_S:.1f}s including connection setup"
    )


def test_chime_turns_itself_off(ringer, chime):
    """The chime is a doorbell, not a light switch — it stops on its own."""
    ringer.send_and_expect("PRESS", "PRESS")
    lit = chime.expect("CHIME_ON", timeout=MAX_RING_LATENCY_S)
    dark = chime.expect("CHIME_OFF", timeout=CHIME_DURATION_S + 5.0)

    duration = dark.ts - lit.ts
    assert abs(duration - CHIME_DURATION_S) < LED_TOLERANCE_S, (
        f"chime stayed lit for {duration:.3f}s, expected "
        f"{CHIME_DURATION_S:.1f}s ±{LED_TOLERANCE_S:.1f}s"
    )


def test_ringer_blinks_while_ringing(ringer, chime):
    """The ringer's LED blinks from the press until the write is acknowledged.

    The blink is the "still trying" signal that covers connection setup. Without
    it the person at the door gets no feedback until the chime answers, which is
    exactly what makes them press again — and the second press is dropped. So it
    must start at the press and give way to the solid receipt: ACK_LED_BLINK
    falls between PRESS and ACK_LED_ON.

    The cadence itself is invisible here. The individual toggles emit no events
    by design (DESIGN.md rule 1), so this proves the ringer entered blink mode,
    not that the LED is actually blinking.
    """
    press = ringer.send_and_expect("PRESS", "PRESS")
    blink = ringer.expect("ACK_LED_BLINK", timeout=2.0)
    sent = ringer.expect("RING_SENT", timeout=MAX_RING_LATENCY_S)
    lit = ringer.expect("ACK_LED_ON", timeout=2.0)

    assert press.ts <= blink.ts <= sent.ts <= lit.ts, (
        "the LED must blink from the press until the write is acknowledged, "
        "and only then go solid"
    )
    chime.expect("CHIME_ON", timeout=2.0)
    ringer.expect("ACK_LED_OFF", timeout=ACK_DURATION_S + 5.0)


def test_ringer_confirms_delivery(ringer, chime):
    """The ringer tells the person at the door that the chime got the request.

    Only an acknowledged write may drive the LED solid, so RING_SENT must come
    before ACK_LED_ON — a LED that went solid on the press instead would be
    reporting a delivery that never happened. Blinking on the press is fine and
    is what the previous test checks; that is the point of having two states.
    """
    press = ringer.send_and_expect("PRESS", "PRESS")
    sent = ringer.expect("RING_SENT", timeout=MAX_RING_LATENCY_S)
    lit = ringer.expect("ACK_LED_ON", timeout=2.0)
    dark = ringer.expect("ACK_LED_OFF", timeout=ACK_DURATION_S + 5.0)

    assert press.ts <= sent.ts <= lit.ts, (
        "the receipt LED went solid before the write was acknowledged"
    )
    chime.expect("CHIME_ON", timeout=2.0)

    duration = dark.ts - lit.ts
    assert abs(duration - ACK_DURATION_S) < LED_TOLERANCE_S, (
        f"receipt stayed solid for {duration:.3f}s, expected "
        f"{ACK_DURATION_S:.1f}s ±{LED_TOLERANCE_S:.1f}s"
    )


def test_ringer_drops_the_link_after_ringing(ringer, chime):
    """The radio comes up for the ring and goes straight back down.

    This is the only handle the harness has on the low-power requirement: it
    proves the ringer is not connected between rings. It cannot prove the radio
    is off — see the coverage table in DESIGN.md.
    """
    ringer.send_and_expect("PRESS", "PRESS")
    ringer.expect("RING_SENT", timeout=MAX_RING_LATENCY_S)
    down = ringer.expect("LINK_DOWN", timeout=IDLE_TIMEOUT_S)
    receipt_over = ringer.expect("ACK_LED_OFF", timeout=ACK_DURATION_S + 5.0)

    assert down.ts < receipt_over.ts, (
        "the ringer held the link open for the receipt window — the LED timer "
        "and the radio are unrelated, so it should disconnect immediately"
    )
    wait_for_status(ringer, timeout=IDLE_TIMEOUT_S, link="down", ringing=0)
    wait_for_status(chime, timeout=IDLE_TIMEOUT_S, link="down")


def test_press_while_ringing_is_ignored(ringer, chime):
    """A press during a ring is dropped, not queued.

    One ring transaction at a time: the second press must not produce a second
    RING_SENT once the first has completed, and must not disturb the LED — the
    blink belongs to the ring already in flight.
    """
    first = ringer.send_and_expect("PRESS", "PRESS")
    ringer.expect("ACK_LED_BLINK", timeout=2.0)
    ringer.send_and_expect("PRESS", "PRESS")

    ringer.expect("RING_SENT", timeout=MAX_RING_LATENCY_S)
    chime.expect("CHIME_ON", timeout=2.0)
    ringer.expect("ACK_LED_OFF", timeout=ACK_DURATION_S + 5.0)
    ringer.expect_silence("RING_SENT", duration=2.0)

    # expect() discards what it does not match, so a second blink would slip
    # past unnoticed above — count them in the transcript instead.
    blinks = [
        line for line in ringer.lines_since(first.ts)
        if line.kind == "EVT" and line.name == "ACK_LED_BLINK"
    ]
    assert len(blinks) == 1, (
        f"{len(blinks)} ACK_LED_BLINK events in one ring, expected 1 — the "
        "dropped press restarted the receipt LED instead of being ignored"
    )


def test_consecutive_presses_each_ring(ringer, chime):
    """Once a ring has finished, the next press connects and rings again."""
    for _ in range(3):
        ring(ringer, chime)
        time.sleep(0.2)


def test_chime_recovers_after_reboot(ringer, chime):
    """Rebooting the chime board does not stop the next press from ringing.

    With no standing link there is nothing to reconnect — the ringer simply has
    to find the chime again on the next press.
    """
    chime.reset_board()
    wait_for_status(chime, timeout=REBOOT_TIMEOUT_S, link="down", chiming=0)

    press = ringer.send_and_expect("PRESS", "PRESS")
    lit = chime.expect("CHIME_ON", timeout=MAX_RING_LATENCY_S + 5.0)
    assert lit.ts > press.ts
