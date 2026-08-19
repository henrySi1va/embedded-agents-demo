"""The specification for the doorbell, written as tests against real hardware.

These run on two Arduino Nano 33 IoT boards communicating over BLE. They are the
definition of "done": the firmware is finished when this file passes.

Timing is measured with host arrival timestamps (see device.py) — the boards'
millis() clocks are independent and cannot be compared to each other.
"""

import time

from device import wait_for_link

# --- specification -----------------------------------------------------------

MAX_RING_LATENCY_S = 0.5   # button press to LED lit
CHIME_DURATION_S = 1.0     # how long the chime LED stays lit
CHIME_TOLERANCE_S = 0.2    # slack on the chime duration
RECONNECT_TIMEOUT_S = 25.0  # peer reboot to link restored


def test_press_lights_the_chime(ringer, chime):
    """Pressing the button on the ringer lights the LED on the chime."""
    press = ringer.send_and_expect("PRESS", "PRESS")
    lit = chime.expect("CHIME_ON", timeout=5.0)

    latency = lit.ts - press.ts
    assert latency < MAX_RING_LATENCY_S, (
        f"chime lit {latency * 1000:.0f}ms after the press, "
        f"budget is {MAX_RING_LATENCY_S * 1000:.0f}ms"
    )


def test_chime_turns_itself_off(ringer, chime):
    """The chime is a doorbell, not a light switch — it stops on its own."""
    ringer.send_and_expect("PRESS", "PRESS")
    lit = chime.expect("CHIME_ON", timeout=5.0)
    dark = chime.expect("CHIME_OFF", timeout=CHIME_DURATION_S + 5.0)

    duration = dark.ts - lit.ts
    assert abs(duration - CHIME_DURATION_S) < CHIME_TOLERANCE_S, (
        f"chime stayed lit for {duration:.3f}s, expected "
        f"{CHIME_DURATION_S:.1f}s ±{CHIME_TOLERANCE_S:.1f}s"
    )


def test_press_while_chiming_does_not_retrigger(ringer, chime):
    """A second press during a chime is ignored rather than restarting it."""
    ringer.send_and_expect("PRESS", "PRESS")
    chime.expect("CHIME_ON", timeout=5.0)

    ringer.send_and_expect("PRESS", "PRESS")
    chime.expect_silence("CHIME_ON", duration=CHIME_DURATION_S / 2)


def test_consecutive_presses_each_ring(ringer, chime):
    """Once the chime has finished, the next press rings it again."""
    for _ in range(3):
        ringer.send_and_expect("PRESS", "PRESS")
        chime.expect("CHIME_ON", timeout=5.0)
        chime.expect("CHIME_OFF", timeout=CHIME_DURATION_S + 5.0)
        time.sleep(0.2)


def test_ringer_led_follows_the_link(ringer, chime):
    """The ringer's LED reports link status: dark when the peer is gone, lit when back."""
    chime.reset_board()
    ringer.expect("LINK_LED_OFF", timeout=10.0)
    ringer.expect("LINK_LED_ON", timeout=RECONNECT_TIMEOUT_S)


def test_chime_recovers_after_reboot(ringer, chime):
    """Rebooting the chime board re-establishes the link without touching the ringer."""
    chime.reset_board()
    wait_for_link(chime, timeout=RECONNECT_TIMEOUT_S)
    wait_for_link(ringer, timeout=RECONNECT_TIMEOUT_S)

    press = ringer.send_and_expect("PRESS", "PRESS")
    lit = chime.expect("CHIME_ON", timeout=5.0)
    assert lit.ts > press.ts
