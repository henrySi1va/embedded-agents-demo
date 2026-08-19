"""arduino-cli glue: read boards.ini, find ports, compile, upload.

Boards are pinned by USB serial number, not COM port, because ports get
reassigned whenever devices are plugged in or out. The serial number is stable
for the life of the board.
"""

import configparser
import hashlib
import json
import pathlib
import platform
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BOARDS_FILE = ROOT / "boards.ini"

ROLES = ("ringer", "chime")

# The arduino-cli is a Windows install. Under WSL it is reachable as
# arduino-cli.exe, and Windows interop translates the working directory, so
# every path handed to it below is kept RELATIVE to ROOT — an absolute WSL path
# like /mnt/c/... is meaningless to a Windows executable.
IS_WSL = platform.system() == "Linux" and "microsoft" in platform.release().lower()
ARDUINO_CLI = "arduino-cli.exe" if IS_WSL else "arduino-cli"

CONFIG_FILE = "arduino-cli.yaml"
BUILD_DIR = "build"


class BoardError(RuntimeError):
    """Something is wrong with the hardware setup or the toolchain."""


class Config:
    """Contents of boards.ini."""

    def __init__(self, path=BOARDS_FILE):
        parser = configparser.ConfigParser()
        if not parser.read(path):
            raise BoardError(f"missing config file: {path}")
        self.fqbn = parser["board"]["fqbn"]
        self.baud = parser["board"].getint("baud")
        self.sketch = parser["board"]["sketch"]
        self.serial_numbers = {role: parser[role]["serial_number"] for role in ROLES}

    def serial_number(self, role):
        """The configured serial number for `role`, or a complaint if it is unset.

        Checked per role rather than up front so that bring-up with a single
        board attached does not require filling in both.
        """
        serial_number = self.serial_numbers[role]
        if not serial_number or serial_number == "CHANGEME":
            raise BoardError(
                f"boards.ini: serial_number for [{role}] is unset.\n"
                f"Run 'python run_tests.py --list' to see the boards that are "
                f"plugged in, then paste the serial numbers into boards.ini."
            )
        return serial_number


def run(args, **kwargs):
    """Run arduino-cli from ROOT, always against this project's config file."""
    command = [ARDUINO_CLI, "--config-file", CONFIG_FILE] + args
    try:
        return subprocess.run(command, cwd=ROOT, text=True, **kwargs)
    except FileNotFoundError:
        raise BoardError(
            f"'{ARDUINO_CLI}' not found on PATH.\n"
            + (
                "Under WSL the Windows install is called arduino-cli.exe — check "
                "that it is on the Windows PATH."
                if IS_WSL
                else "Install the Arduino CLI, or add it to PATH."
            )
        )


def require_serial_access():
    """Fail early if this interpreter cannot open the boards' COM ports.

    arduino-cli.exe can compile and upload from WSL, but WSL2 does not expose
    Windows COM ports, so the serial half of the harness must run under Windows
    Python. run_tests.py re-executes itself there automatically.
    """
    if IS_WSL:
        raise BoardError(
            "this interpreter is WSL Python, which cannot open Windows COM ports.\n"
            "Run 'python3 run_tests.py' (it re-executes itself under python.exe), "
            "or invoke pytest with python.exe directly."
        )


def detected_boards():
    """[(serial_number, port, board_name)] for every board arduino-cli can see."""
    result = run(["board", "list", "--format", "json"], capture_output=True)
    if result.returncode != 0:
        raise BoardError(f"'arduino-cli board list' failed:\n{result.stderr}")
    payload = json.loads(result.stdout or "{}")
    # arduino-cli >=1.0 wraps the list in an object; older versions return a bare list.
    ports = payload.get("detected_ports", payload) if isinstance(payload, dict) else payload

    boards = []
    for entry in ports:
        port = entry.get("port", {})
        serial_number = (port.get("properties") or {}).get("serialNumber")
        matching = entry.get("matching_boards") or []
        name = matching[0].get("name") if matching else "Unknown"
        if serial_number:
            boards.append((serial_number.upper(), port.get("address"), name))
    return boards


def resolve_ports(config, roles=ROLES):
    """{role: port}, by matching boards.ini serial numbers against what's plugged in."""
    attached = {serial_number: port for serial_number, port, _ in detected_boards()}
    ports = {}
    for role in roles:
        wanted = config.serial_number(role).upper()
        if wanted not in attached:
            raise BoardError(
                f"no board with serial number {wanted} (role '{role}') is attached.\n"
                f"Attached: {sorted(attached) or 'none'}\n"
                f"Check the USB cables, or run 'python run_tests.py --list'."
            )
        ports[role] = attached[wanted]
    if len(set(ports.values())) != len(ports):
        raise BoardError(f"two roles resolved to the same port: {ports}")
    return ports


def firmware_hash(config, sketch=None):
    """Short hash of the sketch sources, baked into the build and reported in READY.

    Lets the harness prove it is talking to the firmware it just built rather
    than whatever was already on the board.
    """
    sketch_dir = ROOT / (sketch or config.sketch)
    if not sketch_dir.is_dir():
        raise BoardError(f"sketch directory not found: {sketch_dir}")
    digest = hashlib.sha1()
    for path in sorted(sketch_dir.rglob("*")):
        if path.is_file():
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:8]


def compile_role(config, role, fw_hash, sketch=None):
    """Build the sketch for one role into build/<sketch>-<role>/."""
    sketch = sketch or config.sketch
    output_dir = f"{BUILD_DIR}/{sketch}-{role}"
    flags = f"-DROLE_{role.upper()} -DFW_HASH={fw_hash}"
    result = run(
        [
            "compile",
            "--fqbn", config.fqbn,
            "--build-property", f"compiler.cpp.extra_flags={flags}",
            "--output-dir", output_dir,
            sketch,
        ],
        capture_output=True,
    )
    if result.returncode != 0:
        raise BoardError(
            f"compile failed for role '{role}':\n{result.stdout}\n{result.stderr}"
        )
    return output_dir


def upload_role(config, role, port, sketch=None):
    """Flash the built binary for `role` to the board on `port`."""
    sketch = sketch or config.sketch
    result = run(
        [
            "upload",
            "--fqbn", config.fqbn,
            "-p", port,
            "--input-dir", f"{BUILD_DIR}/{sketch}-{role}",
        ],
        capture_output=True,
    )
    if result.returncode != 0:
        raise BoardError(
            f"upload failed for role '{role}' on {port}:\n"
            f"{result.stdout}\n{result.stderr}"
        )
