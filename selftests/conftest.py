"""Self-tests for the harness. No hardware, no serial ports, no arduino-cli."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tests"))

import pytest

from fake_board import fake_pair  # noqa: E402

from device import Device, wait_for_status  # noqa: E402


@pytest.fixture
def fake_devices():
    """A ringer/chime pair backed by simulated boards instead of hardware."""
    boards, serial_factory_for = fake_pair()
    devices = {
        role: Device(role, f"FAKE-{role}", serial_factory=serial_factory_for(role))
        for role in ("ringer", "chime")
    }
    for device in devices.values():
        device.expect_ready()
    # Mirrors the hardware fixture: both boards must be idle and disconnected
    # before a test body runs. There is no link to wait for — the ringer builds
    # one per press.
    for device in devices.values():
        wait_for_status(device, timeout=5.0, link="down")
    try:
        yield devices
    finally:
        for device in devices.values():
            device.close()
        for board in boards.values():
            board.close()


@pytest.fixture
def fake_ringer(fake_devices):
    return fake_devices["ringer"]


@pytest.fixture
def fake_chime(fake_devices):
    return fake_devices["chime"]
