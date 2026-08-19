"""Fixtures for the smoke tests.

Deliberately thinner than tests/conftest.py: the smoke firmware has no radio, so
there is no link to wait for and no state to reset between tests.
"""

import os
import pathlib
import sys
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tests"))

import boards  # noqa: E402
from device import Device, interleave  # noqa: E402

_ACTIVE_DEVICES = []
_TEST_START = [0.0]


@pytest.fixture(scope="session")
def smoke_boards():
    """Both boards running the smoke firmware, keyed by role."""
    boards.require_serial_access()
    config = boards.Config()
    ports = boards.resolve_ports(config, _roles())
    expected_hash = os.environ.get("DOORBELL_FW")

    opened = {}
    try:
        for role, port in ports.items():
            device = Device(role, port, baud=config.baud)
            opened[role] = device
            _ACTIVE_DEVICES.append(device)

            ready = device.reset_board()
            if ready.fields.get("role") != role:
                pytest.fail(
                    f"board on {port} reports role '{ready.fields.get('role')}' but "
                    f"boards.ini assigns it '{role}' — wrong firmware, or the serial "
                    f"numbers in boards.ini are swapped."
                )
            if expected_hash and ready.fields.get("fw") != expected_hash:
                pytest.fail(
                    f"board '{role}' is running firmware {ready.fields.get('fw')}, "
                    f"but {expected_hash} was just built — the upload did not take."
                )
        yield opened
    finally:
        for device in opened.values():
            device.close()
        _ACTIVE_DEVICES.clear()


def _roles():
    """Roles this run covers — a subset during single-board bring-up."""
    return tuple(os.environ.get("DOORBELL_ROLES", ",".join(boards.ROLES)).split(","))


def pytest_generate_tests(metafunc):
    """Run every test once per attached board."""
    if "board" in metafunc.fixturenames:
        metafunc.parametrize("role", _roles(), scope="session")


@pytest.fixture
def board(request, role, smoke_boards):
    """Each test runs once per board, so both are proven independently."""
    device = smoke_boards[role]
    _TEST_START[0] = time.monotonic()
    device.send("RESET")
    time.sleep(0.1)
    device.drain()
    return device


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" and report.failed and _ACTIVE_DEVICES:
        report.sections.append(
            (
                "Serial transcript (both boards, host-ordered)",
                interleave(_ACTIVE_DEVICES, since=_TEST_START[0]),
            )
        )
