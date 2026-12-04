"""Redragon M711 (non-Pro, "Cobra", Holtek 04d9:fc30) — protocol byte-match.

There is no usbmon capture of the vendor tool for this mouse. Every frame below
is one that was SENT to the owner's mouse (rev 0x0712) on 2026-12-04 — by the
bluedragon CLI or by the session script in docs/m711-comum — and whose effect
was confirmed by reading the memory back: DPI on all five profiles, the three
top buttons as media keys, and the LED brightness. The project's rule accepts
"validated against a real capture or read back from the device"; these are the
read-back kind, and only for that revision.
"""
from m711pro.core import cobra_protocol as c


def frame(*head, data=b""):
    buf = bytearray(16)
    buf[:len(head)] = bytes(head)
    buf[8:8 + len(data)] = bytes(data)
    return bytes(buf)


# --- Reading -----------------------------------------------------------------
def test_a_short_read_is_report_2_in_16_bytes():
    # bluedragon m711_read for 4 bytes at 0x044 (DPI level 1 of profile 1)
    assert c.build_read(0x044, 4) == (2, frame(0x02, 0xF2, 0x44, 0x00, 0x04))


def test_a_long_read_is_report_3_in_64_bytes():
    report_id, buf = c.build_read(0x104, 30)
    assert report_id == 3 and len(buf) == 64
    assert buf[:5] == bytes([0x03, 0xF2, 0x04, 0x01, 30]) and not any(buf[5:])


def test_reads_are_split_in_chunks_of_at_most_32():
    assert c.read_chunks(0x040, 70) == [(0x040, 32), (0x060, 32), (0x080, 6)]
    assert c.read_chunks(0x2C, 1) == [(0x2C, 1)]


def test_the_reply_data_starts_at_byte_8():
    reply = bytes([3, 0xF2, 4, 1, 4, 0, 0, 0, 0x01, 0x0D, 0x00, 0x0D]) + bytes(52)
    assert c.reply_data(reply, 4) == bytes([0x01, 0x0D, 0x00, 0x0D])


# --- Writing: always inside a session ----------------------------------------
UNLOCK = frame(0x02, 0xF5, 0x00)
LOCK = frame(0x02, 0xF5, 0x01)


def test_dpi_600_on_profile_2_matches_the_frames_that_worked():
    # the session script, 2026-12-04: profile 2 DPI block at 0x104 — ignored by
    # the mouse WITHOUT the session, applied with it
    block = bytes([0x01, 0x0D, 0x00, 0x0D, 0x00, 0x00] * 5)[:-2]
    assert c.build_dpi_block([0x0D] * 5, [0x01] * 5) == block
    assert c.build_dpi_write(1, [0x0D] * 5, [0x01] * 5) == [
        UNLOCK,
        frame(0x02, 0xF3, 0x04, 0x01, 7, data=block[0:7]),
        frame(0x02, 0xF3, 0x0B, 0x01, 7, data=block[7:14]),
        frame(0x02, 0xF3, 0x12, 0x01, 7, data=block[14:21]),
        frame(0x02, 0xF3, 0x19, 0x01, 7, data=block[21:28]),
        frame(0x02, 0xF1, 0x02, 0x02),
        LOCK,
    ]


def test_play_pause_on_button_5_of_profile_1_matches_bluedragon():
    # bluedragon m711_set_button(p=0, b=5, playpause): 0x040 + 0x42 + 4*5 = 0x096
    assert c.build_button_write(0, 5, c.ACTIONS["playpause"]) == [
        UNLOCK,
        frame(0x02, 0xF3, 0x96, 0x00, 4, data=[0x8E, 0x01, 0xCD, 0x00]),
        frame(0x02, 0xF1, 0x02, 0x04),
        LOCK,
    ]


def test_led_brightness_matches_bluedragon_set_led():
    # bluedragon m711_set_led(p=0) with the owner's LED and level 1: six bytes,
    # then one, then the five apply flags in hid.exe's order
    led = bytes([0xFF, 0x00, 0x00, 0x02, 0x08, 0x00, 0x01])
    assert c.build_led_write(0, led) == [
        UNLOCK,
        frame(0x02, 0xF3, 0x49, 0x04, 6, data=led[:6]),
        frame(0x02, 0xF3, 0x4F, 0x04, 1, data=led[6:]),
        frame(0x02, 0xF1, 0x02, 0x10),
        frame(0x02, 0xF1, 0x02, 0x04),
        frame(0x02, 0xF1, 0x02, 0x01),
        frame(0x02, 0xF1, 0x02, 0x02),
        frame(0x02, 0xF1, 0x02, 0x08),
        LOCK,
    ]


def test_addresses_of_every_profile():
    assert [c.dpi_addr(p) for p in range(5)] == [0x044, 0x104, 0x1B4, 0x264, 0x314]
    assert c.button_addr(4, 7) == 0x310 + 0x42 + 28
    assert [c.led_addr(p) for p in range(5)] == [0x449, 0x451, 0x459, 0x461, 0x469]


def test_out_of_range_targets_are_refused():
    for bad in (lambda: c.dpi_addr(5), lambda: c.button_addr(0, 12),
                lambda: c.led_addr(-1), lambda: c.build_dpi_block([1] * 4, [1] * 4)):
        try:
            bad()
        except ValueError:
            continue
        raise AssertionError("an out-of-range target must raise")


# --- DPI encoding --------------------------------------------------------------
def test_dpi_codes_the_mouse_held_decode():
    # factory 500/1000, and the 600/700 written on 2026-12-04
    assert [c.dpi_from_code(x) for x in (0x0B, 0x16, 0x0D, 0x0F)] == [500, 1000, 600, 700]
    assert [c.dpi_to_code(d) for d in (500, 600, 700, 1000)] == [0x0B, 0x0D, 0x0F, 0x16]


def test_factory_codes_outside_the_table_still_decode_approximately():
    # 2d 43 8c are factory levels 3-5; bluedragon showed them as -1
    assert c.dpi_from_code(0x2D) is None
    assert [c.real_dpi(x) for x in (0x2D, 0x43, 0x8C)] == [2000, 2978, 6222]
    assert c.dpi_text(0x2D) == "≈2000 DPI"
    assert c.dpi_text(0x0F) == "700 DPI (≈667 real)"
    assert c.dpi_text(0x16) == "1000 DPI (≈978 real)"


def test_dpi_is_100_to_5000_in_steps_of_100():
    for bad in (50, 5100, 650, "x"):
        try:
            c.dpi_to_code(bad)
        except (ValueError, TypeError):
            continue
        raise AssertionError(f"{bad!r} must be refused")
    for dpi in range(100, 5001, 100):
        assert c.dpi_from_code(c.dpi_to_code(dpi)) == dpi


# --- Decoding a profile ----------------------------------------------------------
# The owner's profile 1 as read on 2026-12-04, after the changes
PROFILE_1 = bytes.fromhex(
    "00000000" +                                      # 0x040: stage etc.
    "010d000d0000" * 4 + "010d000d0000" +             # 0x044: 5 DPI levels
    "00" * (0x42 - 4 - 30) +                          # up to 0x082
    "81000000820000008300000085000000840000008e01cd008e01b5008e01b600"
    "8d000000000000000000000000000000")               # 12 buttons


def test_parse_profile_reads_levels_and_buttons():
    profile = c.parse_profile(PROFILE_1)
    assert [lvl.code for lvl in profile.dpi] == [0x0D] * 5
    assert all(lvl.enabled for lvl in profile.dpi)
    assert [c.action_name(b) for b in profile.buttons[:9]] == [
        "left", "right", "middle", "forward", "back",
        "playpause", "next", "prev", "raw:8d000000"]


def test_led_record_decodes():
    led = c.parse_led(bytes([0xFF, 0x00, 0x00, 0x02, 0x08, 0x00, 0x01]))
    assert (led.r, led.g, led.b, led.type, led.speed, led.sub, led.brightness) == \
        (0xFF, 0, 0, 2, 8, 0, 1)
    assert c.parse_led(bytes(led)) == led


def test_every_action_round_trips_and_has_a_name():
    for name, action in c.ACTIONS.items():
        assert c.action_name(action) in (name, c.ALIASES.get(name, name))
    assert c.ACTIONS["dpi+"] == bytes([0x8A, 0, 0, 0])      # factory, button 6
    assert c.ACTIONS["ledmode"] == bytes([0x9B, 4, 0, 0])   # factory, button 8


def test_the_eight_physical_buttons_map_to_distinct_slots():
    slots = [slot for slot, _ in c.PHYSICAL_BUTTONS.values()]
    assert sorted(c.PHYSICAL_BUTTONS) == list(range(1, 9))
    assert sorted(slots) == list(range(8))           # 8 (unknown 8d) not offered
    assert [c.PHYSICAL_BUTTONS[n][0] for n in (6, 7, 8)] == [5, 6, 7]
