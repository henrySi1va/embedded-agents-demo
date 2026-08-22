"""Run the real specification against simulated boards.

Every test in tests/test_doorbell.py is executed here against a pair of
FakeBoards that implement DESIGN.md. This proves the spec is internally
consistent and that the harness can express it — a test with a typo'd event
name or an impossible timing budget fails here, before any hardware exists.

It proves nothing about firmware. Passing here and failing on hardware means the
firmware is wrong; failing here means the test itself is wrong.
"""

import pytest

import test_doorbell

SPEC_TESTS = [
    test_doorbell.test_press_lights_the_chime,
    test_doorbell.test_chime_turns_itself_off,
    test_doorbell.test_ringer_confirms_delivery,
    test_doorbell.test_ringer_drops_the_link_after_ringing,
    test_doorbell.test_press_while_ringing_is_ignored,
    test_doorbell.test_consecutive_presses_each_ring,
    test_doorbell.test_chime_recovers_after_reboot,
]


@pytest.mark.parametrize("spec_test", SPEC_TESTS, ids=lambda test: test.__name__)
def test_spec_passes_against_simulated_boards(spec_test, fake_ringer, fake_chime):
    spec_test(fake_ringer, fake_chime)


def test_every_spec_test_is_covered_here():
    """Catches a new hardware test that was never dry-run against the simulator."""
    defined = {
        name for name in vars(test_doorbell)
        if name.startswith("test_")
    }
    covered = {test.__name__ for test in SPEC_TESTS}
    assert defined == covered, f"not dry-run: {sorted(defined - covered)}"


def test_simulator_can_fail(fake_ringer, fake_chime):
    """A guard against a simulator so permissive that nothing can fail.

    If the chime never rings, the spec test must notice.
    """
    fake_chime._serial.peer = None          # the ringer can no longer find it
    fake_ringer._serial.peer = None
    with pytest.raises(AssertionError):
        test_doorbell.test_press_lights_the_chime(fake_ringer, fake_chime)
