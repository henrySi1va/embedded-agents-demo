"""Fixtures for the two-board doorbell tests.

Normal entry point is `python run_tests.py`, which compiles and uploads both
boards and then runs pytest. Running pytest directly works too — it just tests
whatever firmware is already flashed, and skips the firmware-hash check.
"""

import os
import time

import pytest

import boards
from device import Device, interleave, wait_for_status

# Populated by the `devices` fixture so the failure hook can reach them.
_ACTIVE_DEVICES = []
_TEST_START = [0.0]


@pytest.fixture(scope="session")
def config():
    # Guards against running the suite under WSL Python, which cannot reach the
    # boards' COM ports. run_tests.py handles this automatically.
    boards.require_serial_access()
    return boards.Config()


@pytest.fixture(scope="session")
def devices(config):
    """Both boards, opened once per session and reset to a known state."""
    ports = boards.resolve_ports(config)
    expected_hash = os.environ.get("DOORBELL_FW")

    opened = {}
    try:
        for role, port in ports.items():
            device = Device(role, port, baud=config.baud)
            opened[role] = device
            _ACTIVE_DEVICES.append(device)

            ready = device.reset_board()
            actual_role = ready.fields.get("role")
            if actual_role != role:
                pytest.fail(
                    f"board on {port} reports role '{actual_role}' but boards.ini "
                    f"assigns it '{role}' — the wrong firmware is flashed, or the "
                    f"serial numbers in boards.ini are swapped."
                )
            actual_hash = ready.fields.get("fw")
            if expected_hash and actual_hash != expected_hash:
                pytest.fail(
                    f"board '{role}' is running firmware {actual_hash}, but "
                    f"{expected_hash} was just built — the upload did not take."
                )
        # There is no standing link to wait for any more — the ringer connects
        # only while ringing. What must be true before any test runs is that
        # both boards answer STATUS and are idle; a board that boots straight
        # into a connection, or never answers, should read as a setup problem
        # rather than as every test failing separately.
        for device in opened.values():
            wait_for_status(device, timeout=15.0, link="down")
        yield opened
    finally:
        for device in opened.values():
            device.close()
        _ACTIVE_DEVICES.clear()


@pytest.fixture(scope="session")
def ringer(devices):
    return devices["ringer"]


@pytest.fixture(scope="session")
def chime(devices):
    return devices["chime"]


@pytest.fixture(autouse=True)
def fresh_state(devices):
    """Return both boards to idle and clear pending output before each test.

    RESET abandons any ring still in flight and drops the ringer's link, so a
    test that ends mid-transaction cannot leak a connection into the next one.
    """
    _TEST_START[0] = time.monotonic()
    for device in devices.values():
        device.send("RESET")
    time.sleep(0.3)
    for device in devices.values():
        device.drain()
    yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Attach an interleaved serial transcript of both boards to any failure.

    This is the whole debugging story: one host-ordered listing showing what each
    board said and when, so a failure reads as "ringer pressed at 1.20s, chime
    never answered" rather than "assert failed".
    """
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" or not report.failed or not _ACTIVE_DEVICES:
        return
    report.sections.append(
        (
            "Serial transcript (both boards, host-ordered)",
            interleave(_ACTIVE_DEVICES, since=_TEST_START[0]),
        )
    )
