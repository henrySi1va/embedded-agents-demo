"""Self-tests for the arduino-cli glue: config, discovery, hashing.

arduino-cli is never actually invoked here — its output is faked — so these run
with no toolchain and no boards.
"""

import json
import subprocess
import textwrap

import pytest

import boards


@pytest.fixture
def ini(tmp_path):
    def write(ringer="AAA111", chime="BBB222"):
        path = tmp_path / "boards.ini"
        path.write_text(
            textwrap.dedent(
                f"""
                [board]
                fqbn = arduino:samd:nano_33_iot
                baud = 115200
                sketch = doorbell

                [ringer]
                serial_number = {ringer}

                [chime]
                serial_number = {chime}
                """
            )
        )
        return path

    return write


def fake_board_list(payload):
    """Replace the arduino-cli call with canned JSON."""
    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(payload), stderr="")
    return run


# --- boards.ini --------------------------------------------------------------

def test_config_reads_roles_and_board_settings(ini):
    config = boards.Config(ini())
    assert config.fqbn == "arduino:samd:nano_33_iot"
    assert config.baud == 115200
    assert config.serial_numbers == {"ringer": "AAA111", "chime": "BBB222"}


def test_unset_serial_number_explains_how_to_fix_it(ini):
    config = boards.Config(ini(ringer="CHANGEME"))
    with pytest.raises(boards.BoardError, match="--list"):
        config.serial_number("ringer")


def test_only_the_roles_in_use_need_a_serial_number(monkeypatch, ini):
    """Bring-up with one board attached must not require filling in both."""
    monkeypatch.setattr(boards, "run", fake_board_list(MODERN))
    config = boards.Config(ini(chime="CHANGEME"))
    assert boards.resolve_ports(config, roles=("ringer",)) == {"ringer": "COM7"}
    with pytest.raises(boards.BoardError, match="--list"):
        boards.resolve_ports(config)


def test_missing_config_file_is_reported(tmp_path):
    with pytest.raises(boards.BoardError, match="missing config file"):
        boards.Config(tmp_path / "nope.ini")


# --- board discovery ---------------------------------------------------------

MODERN = {
    "detected_ports": [
        {
            "port": {"address": "COM7", "properties": {"serialNumber": "aaa111"}},
            "matching_boards": [{"name": "Arduino Nano 33 IoT"}],
        },
        {
            "port": {"address": "COM9", "properties": {"serialNumber": "bbb222"}},
            "matching_boards": [{"name": "Arduino Nano 33 IoT"}],
        },
    ]
}


def test_detects_boards_and_normalises_serial_numbers(monkeypatch):
    monkeypatch.setattr(boards, "run", fake_board_list(MODERN))
    assert boards.detected_boards() == [
        ("AAA111", "COM7", "Arduino Nano 33 IoT"),
        ("BBB222", "COM9", "Arduino Nano 33 IoT"),
    ]


def test_accepts_the_older_bare_list_json_shape(monkeypatch):
    monkeypatch.setattr(boards, "run", fake_board_list(MODERN["detected_ports"]))
    assert len(boards.detected_boards()) == 2


def test_unrecognised_board_still_resolves(monkeypatch):
    """A board with no core installed reports no name but is still usable."""
    payload = {"detected_ports": [
        {"port": {"address": "COM7", "properties": {"serialNumber": "aaa111"}}}
    ]}
    monkeypatch.setattr(boards, "run", fake_board_list(payload))
    assert boards.detected_boards() == [("AAA111", "COM7", "Unknown")]


def test_resolve_ports_maps_roles_case_insensitively(monkeypatch, ini):
    monkeypatch.setattr(boards, "run", fake_board_list(MODERN))
    assert boards.resolve_ports(boards.Config(ini())) == {
        "ringer": "COM7",
        "chime": "COM9",
    }


def test_missing_board_names_the_role_and_lists_what_is_attached(monkeypatch, ini):
    monkeypatch.setattr(boards, "run", fake_board_list(MODERN))
    with pytest.raises(boards.BoardError) as error:
        boards.resolve_ports(boards.Config(ini(chime="MISSING")))
    message = str(error.value)
    assert "chime" in message and "AAA111" in message


def test_no_boards_attached_is_a_clear_failure(monkeypatch, ini):
    monkeypatch.setattr(boards, "run", fake_board_list({"detected_ports": []}))
    with pytest.raises(boards.BoardError, match="Attached: none"):
        boards.resolve_ports(boards.Config(ini()))


# --- firmware hash -----------------------------------------------------------

def test_firmware_hash_changes_when_the_sketch_changes(ini, tmp_path, monkeypatch):
    sketch = tmp_path / "doorbell"
    sketch.mkdir()
    source = sketch / "doorbell.ino"
    source.write_text("void setup() {}")
    monkeypatch.setattr(boards, "ROOT", tmp_path)

    config = boards.Config(ini())
    before = boards.firmware_hash(config)
    assert len(before) == 8

    source.write_text("void setup() { /* edited */ }")
    assert boards.firmware_hash(config) != before


def test_missing_sketch_directory_is_reported(ini, tmp_path, monkeypatch):
    """The expected state before the firmware has been written."""
    monkeypatch.setattr(boards, "ROOT", tmp_path)
    with pytest.raises(boards.BoardError, match="sketch directory not found"):
        boards.firmware_hash(boards.Config(ini()))
