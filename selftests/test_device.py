"""Unit tests for the serial link: parsing, waiting, timing out, transcripts."""

import time

import pytest

from device import DeviceTimeout, Line, interleave, wait_for_status


# --- line parsing ------------------------------------------------------------

def test_parses_event_fields():
    line = Line(1.0, "chime", "EVT name=CHIME_ON t=5210 seq=1")
    assert line.kind == "EVT"
    assert line.name == "CHIME_ON"
    assert line.fields == {"name": "CHIME_ON", "t": "5210", "seq": "1"}


def test_parses_ready_banner():
    line = Line(1.0, "chime", "READY role=chime fw=3f9a1c04")
    assert line.kind == "READY"
    assert line.fields["role"] == "chime"
    assert line.fields["fw"] == "3f9a1c04"


def test_log_body_is_free_text():
    line = Line(1.0, "chime", "LOG ble: advertising as Doorbell")
    assert line.kind == "LOG"
    assert line.text == "ble: advertising as Doorbell"


def test_unstructured_output_is_kept_but_not_parsed():
    """Firmware noise must not crash the reader or masquerade as an event."""
    line = Line(1.0, "chime", "\x00garbage from a half-open port")
    assert line.kind == "RAW"
    assert line.name is None


# --- waiting -----------------------------------------------------------------

def test_expect_returns_the_matching_event(fake_ringer):
    line = fake_ringer.send_and_expect("PRESS", "PRESS")
    assert line.name == "PRESS"
    assert line.ts > 0


def test_expect_ignores_unrelated_traffic(fake_ringer, fake_chime):
    """LOG lines and other events must not satisfy or block an expect()."""
    fake_ringer.send("PING")
    fake_ringer.send("STATUS")
    line = fake_ringer.send_and_expect("PRESS", "PRESS")
    assert line.name == "PRESS"


def test_expect_times_out_with_a_useful_message(fake_ringer):
    with pytest.raises(DeviceTimeout) as error:
        fake_ringer.expect("NEVER_HAPPENS", timeout=0.3)
    message = str(error.value)
    assert "ringer" in message and "NEVER_HAPPENS" in message


def test_expect_respects_its_deadline(fake_ringer):
    """A hung board must not hang the suite."""
    started = time.monotonic()
    with pytest.raises(DeviceTimeout):
        fake_ringer.expect("NEVER_HAPPENS", timeout=0.5)
    assert 0.5 <= time.monotonic() - started < 1.5


def test_expect_matches_extra_fields(fake_ringer):
    fake_ringer.send("STATUS")
    line = fake_ringer.expect("STATUS", link="down")
    assert line.fields["link"] == "down"


def test_expect_silence_passes_when_nothing_arrives(fake_chime):
    fake_chime.expect_silence("CHIME_ON", duration=0.3)


def test_expect_silence_fails_when_the_event_arrives(fake_ringer, fake_chime):
    fake_ringer.send("PRESS")
    with pytest.raises(AssertionError, match="CHIME_ON"):
        fake_chime.expect_silence("CHIME_ON", duration=1.0)


def test_drain_discards_pending_events(fake_ringer):
    fake_ringer.send_and_expect("PRESS", "PRESS")
    fake_ringer.send("PING")
    time.sleep(0.2)
    fake_ringer.drain()
    with pytest.raises(DeviceTimeout):
        fake_ringer.expect("PRESS", timeout=0.3)


# --- state polling -----------------------------------------------------------

def test_wait_for_status_returns_once_the_fields_match(fake_ringer):
    """The ringer is idle between rings: disconnected, not ringing."""
    status = wait_for_status(fake_ringer, timeout=5.0, link="down", ringing=0)
    assert status.fields["link"] == "down"


def test_wait_for_status_sees_a_state_that_arrives_late(fake_ringer, fake_chime):
    """A ring is in flight straight after the press, and over a moment later."""
    fake_ringer.send_and_expect("PRESS", "PRESS")
    wait_for_status(fake_ringer, timeout=5.0, ringing=1)
    wait_for_status(fake_ringer, timeout=5.0, ringing=0, link="down")


def test_wait_for_status_times_out_when_the_state_never_comes(fake_ringer):
    fake_ringer.send("PING")
    with pytest.raises(DeviceTimeout, match="never reported"):
        wait_for_status(fake_ringer, timeout=1.5, link="up")


def test_reset_board_reboots_and_returns_the_banner(fake_ringer):
    ready = fake_ringer.reset_board()
    assert ready.kind == "READY"
    assert ready.fields["role"] == "ringer"


# --- transcripts -------------------------------------------------------------

def test_transcript_captures_everything_including_logs(fake_ringer):
    fake_ringer.send_and_expect("PRESS", "PRESS")
    kinds = {line.kind for line in fake_ringer.transcript}
    assert "EVT" in kinds and "OK" in kinds and "READY" in kinds


def test_interleave_orders_both_boards_by_host_time(fake_ringer, fake_chime):
    fake_ringer.send_and_expect("PRESS", "PRESS")
    fake_chime.expect("CHIME_ON", timeout=2.0)
    listing = interleave([fake_ringer, fake_chime])
    assert "ringer" in listing and "chime" in listing
    press = listing.index("name=PRESS")
    chime_on = listing.index("name=CHIME_ON")
    assert press < chime_on, f"transcript out of order:\n{listing}"
