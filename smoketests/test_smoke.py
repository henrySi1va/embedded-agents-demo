"""Prove the harness can talk to real boards, before any doorbell logic exists.

Every test runs against both boards. Nothing here involves BLE, the chime, or
any doorbell behaviour — if these pass, the plumbing is sound and a doorbell
test failure is a firmware problem.

Run with:  python3 run_tests.py --smoke
"""

import os

import pytest

from device import DeviceTimeout

# Seconds to wait for a human to press the button in the manual test.
BUTTON_TIMEOUT_S = float(os.environ.get("DOORBELL_BUTTON_TIMEOUT", "45"))


def test_board_announces_its_role_and_firmware(board):
    """The banner carries the build flag and the hash the harness just built."""
    ready = board.reset_board()
    assert ready.fields["role"] == board.role
    assert ready.fields["fw"], "READY banner is missing fw="


def test_board_answers_ping(board):
    """The simplest possible round trip: host writes, board reads, board answers."""
    board.send("PING")
    ok = board.expect_ok("PING")
    assert ok.fields["cmd"] == "PING"


def test_status_reports_state(board):
    """STATUS returns the shape the doorbell tests depend on."""
    board.send("STATUS")
    status = board.expect("STATUS", timeout=5.0)
    assert status.fields["link"] in ("up", "down")
    assert status.fields["chiming"] in ("0", "1")


def test_reboot_re_announces_without_dropping_the_port(board):
    """REBOOT restarts the firmware in software; the serial connection survives."""
    board.reset_board()
    board.send("PING")
    board.expect_ok("PING")


def test_press_command_emits_a_press_event(board):
    """The injected press path — the one every doorbell test uses."""
    press = board.send_and_expect("PRESS", "PRESS")
    assert press.fields.get("src") == "command"


def test_led_can_be_driven(board):
    """BLINK drives the LED pin and emits an event per transition.

    This proves the pin is written. It does NOT prove the LED lights — watch the
    board while this runs. A dark LED here means the wiring or the active-low
    polarity is wrong, and no test can tell you that.
    """
    board.send("BLINK")
    for _ in range(3):
        board.expect("LED_ON", timeout=5.0)
        board.expect("LED_OFF", timeout=5.0)


def test_unknown_commands_are_rejected_not_acknowledged(board):
    """A typo must not look like success."""
    board.send("NOTACOMMAND")
    with pytest.raises(DeviceTimeout):
        board.expect_ok("NOTACOMMAND", timeout=1.5)
    assert any(
        "unknown command" in line.text for line in board.transcript if line.kind == "LOG"
    )


def test_timeouts_are_enforced_against_real_hardware(board):
    """The harness must give up on a board that will never answer."""
    with pytest.raises(DeviceTimeout, match="NEVER_HAPPENS"):
        board.expect("NEVER_HAPPENS", timeout=1.0)


@pytest.mark.skipif(
    not os.environ.get("DOORBELL_BUTTON"),
    reason="manual: run 'python3 run_tests.py --smoke --button'",
)
def test_physical_button(board):
    """Manual check of the ISR path that the injected PRESS command bypasses.

    The board under test blinks its LED three times first, so you know which one
    to press without having to work out which board is on which port. Then press
    its button.
    """
    board.send("BLINK")
    for _ in range(3):
        board.expect("LED_ON", timeout=5.0)
        board.expect("LED_OFF", timeout=5.0)
    board.drain()

    # ASCII only: the Windows console is cp1252 and mangles anything else, and
    # this is the one line a human has to read while a timer runs.
    print(
        f"\n>>> the {board.role} board just blinked - press ITS button now "
        f"({BUTTON_TIMEOUT_S:.0f}s) <<<",
        flush=True,
    )
    press = board.expect("PRESS", timeout=BUTTON_TIMEOUT_S)
    assert press.fields.get("src") == "button", (
        "the press arrived, but not from the button pin — "
        f"got {press.raw!r}"
    )
