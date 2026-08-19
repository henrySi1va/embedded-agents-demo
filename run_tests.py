#!/usr/bin/env python3
"""Compile, upload, and test both boards. The one command the agent runs.

    python run_tests.py             # build both roles, flash both boards, run tests
    python run_tests.py --list      # show attached boards and their serial numbers
    python run_tests.py --no-upload # test whatever is already flashed
    python run_tests.py -k latency  # pass extra arguments through to pytest

Exit code is 0 only when every test passes.
"""

import argparse
import os
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "tests"))

import boards  # noqa: E402

# Marker that stops the WSL relaunch below from recursing.
_RELAUNCH_FLAG = "--already-on-windows"


def relaunch_under_windows_python(argv):
    """Re-execute this script with python.exe when started from WSL.

    arduino-cli.exe is reachable from WSL, but WSL2 does not expose Windows COM
    ports, so pyserial cannot see the boards from here. Rather than require
    usbipd-win, the whole harness hops to Windows Python — which owns the COM
    ports natively. Windows interop translates the working directory, so the
    relative script path resolves on the other side.

    Returns the exit code, or None if no relaunch was needed.
    """
    if not boards.IS_WSL or _RELAUNCH_FLAG in argv:
        return None
    python_exe = shutil.which("python.exe") or shutil.which("py.exe")
    if not python_exe:
        print(
            "WSL detected, but no Windows Python (python.exe) is on PATH.\n"
            "Install Python on Windows, or run the harness from PowerShell.",
            file=sys.stderr,
        )
        return 2
    # Flushed so this line precedes the child's output rather than trailing it.
    print(
        f"WSL detected — running the harness under {pathlib.Path(python_exe).name}\n",
        flush=True,
    )
    return subprocess.call(
        [python_exe, "run_tests.py", _RELAUNCH_FLAG] + argv,
        cwd=boards.ROOT,
    )


def check_dependencies():
    """Confirm pyserial and pytest are installed for THIS interpreter."""
    missing = []
    for module, package in (("serial", "pyserial"), ("pytest", "pytest")):
        try:
            __import__(module)
        except ImportError:
            missing.append(package)
    if missing:
        print(
            f"missing Python packages for {sys.executable}: {', '.join(missing)}\n"
            f"Install them with:\n"
            f'    "{sys.executable}" -m pip install -r requirements.txt',
            file=sys.stderr,
        )
        return False
    return True


def list_boards():
    attached = boards.detected_boards()
    if not attached:
        print("No boards detected. Check the USB cables.")
        return 1
    print(f"{'SERIAL NUMBER':<28} {'PORT':<12} BOARD")
    for serial_number, port, name in attached:
        print(f"{serial_number:<28} {port or '?':<12} {name}")
    print("\nPaste these serial numbers into boards.ini.")
    return 0


def main():
    relaunched = relaunch_under_windows_python(sys.argv[1:])
    if relaunched is not None:
        return relaunched

    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--list", action="store_true", help="list attached boards and exit")
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="test the harness itself against simulated boards (no hardware)",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="flash the smoke firmware to both boards and verify the plumbing",
    )
    parser.add_argument(
        "--only",
        choices=boards.ROLES,
        help="work with a single board — useful during bring-up",
    )
    parser.add_argument(
        "--button",
        action="store_true",
        help="include the manual button test (each board blinks, then you press it)",
    )
    parser.add_argument("--no-compile", action="store_true", help="skip compiling")
    parser.add_argument("--no-upload", action="store_true", help="skip uploading")
    parser.add_argument(_RELAUNCH_FLAG, action="store_true", help=argparse.SUPPRESS)
    args, pytest_args = parser.parse_known_args()

    if args.list:
        return list_boards()

    if not check_dependencies():
        return 2

    if args.selftest:
        # No boards, no arduino-cli, no compile or upload.
        return subprocess.call(
            [sys.executable, "-m", "pytest", "selftests"] + pytest_args,
            cwd=boards.ROOT,
        )

    # --smoke swaps in the reference firmware and its own tests; everything else
    # about the run is identical.
    sketch = "smoke" if args.smoke else None
    test_path = "smoketests" if args.smoke else "tests"
    roles = (args.only,) if args.only else boards.ROLES

    try:
        boards.require_serial_access()
        config = boards.Config()
        ports = boards.resolve_ports(config, roles)
        fw_hash = boards.firmware_hash(config, sketch)

        if not args.no_compile:
            for role in roles:
                print(f"compiling {sketch or config.sketch} for {role} (fw {fw_hash}) ...")
                boards.compile_role(config, role, fw_hash, sketch)

        if not args.no_upload:
            for role in roles:
                print(f"uploading {role} -> {ports[role]} ...")
                boards.upload_role(config, role, ports[role], sketch)
    except boards.BoardError as error:
        print(f"\nsetup failed: {error}", file=sys.stderr)
        return 2

    environment = dict(os.environ)
    environment["DOORBELL_ROLES"] = ",".join(roles)
    if args.button:
        # -s so the "press now" prompt reaches the terminal instead of pytest's
        # captured output.
        environment["DOORBELL_BUTTON"] = "1"
        pytest_args = ["-s"] + pytest_args
    if not args.no_upload:
        # Lets the fixtures verify the boards are running the build we just made.
        environment["DOORBELL_FW"] = fw_hash

    print("running tests ...\n")
    return subprocess.call(
        [sys.executable, "-m", "pytest", test_path] + pytest_args,
        cwd=boards.ROOT,
        env=environment,
    )


if __name__ == "__main__":
    sys.exit(main())
