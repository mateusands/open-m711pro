"""Redragon M711 (non-Pro, "Cobra") protocol — Holtek 04d9:fc30. Pure logic.

A different chip from the M711 Pro (Compx 25a7): 16- and 64-byte Feature
reports on USB interface 2, a flat configuration memory with five profiles, and
writes that only take effect inside an unlock/lock "session".

Provenance. There is no usbmon capture of the vendor tool here. Every frame this
module builds was sent to the owner's mouse (revision 0x0712) on 2026-12-04 and
its effect confirmed by reading the memory back: DPI on all five profiles, the
three top buttons as media keys, the LED brightness. The memory map and the
frame layout come from bluedragon (github.com/geovannyAvelar/bluedragon,
LGPL-3.0) and redragon-rgb (github.com/codingkoala/redragon-rgb, GPL-3.0),
cross-checked against that read-back. Other revisions are known to differ, so
the device layer only writes to 0x0712 unless forced.

Frames (16 bytes for report 2, 64 for report 3):
    <id> F2 <lo> <hi> <n>              read n bytes (then GET_FEATURE; data at byte 8)
    02   F3 <lo> <hi> <n> 0 0 0 <data> write n <= 7 bytes
    02   F1 02 <flag>                  apply (2 = DPI, 4 = buttons; LED uses five)
    02   F5 00 / 02 F5 01              unlock / lock — a write outside them is ignored
"""
from collections import namedtuple

VID = 0x04D9
PID = 0xFC30
INTERFACE = 2
TESTED_REVISIONS = (0x0712,)        # bcdDevice the map was verified on

PROFILES = 5
DPI_LEVELS = 5
BUTTONS = 12
PROFILE_BASES = (0x040, 0x100, 0x1B0, 0x260, 0x310)
ACTIVE_PROFILE_ADDR = 0x02C
POLLING_ADDR = 0x032                 # + 2 * profile; raw value = interval in ms
DPI_OFFSET = 4                       # five 6-byte entries: en code high code 0 0
DPI_ENTRY = 6
BUTTON_OFFSET = 0x42                 # twelve 4-byte actions
LED_BASE = 0x449                     # + 8 * profile: R G B type speed sub level
LED_STRIDE = 8
PROFILE_SPAN = BUTTON_OFFSET + 4 * BUTTONS     # bytes read per profile

OP_READ, OP_WRITE, OP_APPLY, OP_SESSION = 0xF2, 0xF3, 0xF1, 0xF5
APPLY_DPI, APPLY_BUTTONS = 0x02, 0x04
APPLY_LED = (0x10, 0x04, 0x01, 0x02, 0x08)     # bluedragon / hid.exe order
WRITE_CHUNK = 7
READ_MAX = 32


# --- Frames --------------------------------------------------------------------
def _frame(*head, data=b""):
    buf = bytearray(16)
    buf[:len(head)] = bytes(head)
    buf[8:8 + len(data)] = bytes(data)
    return bytes(buf)


UNLOCK = _frame(0x02, OP_SESSION, 0x00)
LOCK = _frame(0x02, OP_SESSION, 0x01)


def is_session_frame(frame):
    """Unlock and lock want a pause after them (100 ms in bluedragon)."""
    return frame[1] == OP_SESSION


def build_read(addr, n):
    """(report_id, buffer) for a read request of n bytes at addr."""
    if not 0 < n <= READ_MAX:
        raise ValueError(f"a read is 1..{READ_MAX} bytes, got {n}")
    report_id, size = (2, 16) if n <= WRITE_CHUNK else (3, 64)
    buf = bytearray(size)
    buf[:5] = bytes([report_id, OP_READ, addr & 0xFF, (addr >> 8) & 0xFF, n])
    return report_id, bytes(buf)


def read_chunks(addr, n):
    """Split a read of n bytes into requests of at most READ_MAX."""
    out = []
    while n > 0:
        step = min(n, READ_MAX)
        out.append((addr, step))
        addr += step
        n -= step
    return out


def reply_data(reply, n):
    return bytes(reply[8:8 + n])


def _writes(addr, data):
    frames = []
    for off in range(0, len(data), WRITE_CHUNK):
        chunk = bytes(data[off:off + WRITE_CHUNK])
        a = addr + off
        frames.append(_frame(0x02, OP_WRITE, a & 0xFF, (a >> 8) & 0xFF, len(chunk),
                             data=chunk))
    return frames


def _apply(flag):
    return _frame(0x02, OP_APPLY, 0x02, flag)


def _session(*frames):
    return [UNLOCK, *frames, LOCK]


# --- Addresses -------------------------------------------------------------------
def _profile(p):
    if not 0 <= p < PROFILES:
        raise ValueError(f"profile index must be 0..{PROFILES - 1}, got {p}")
    return PROFILE_BASES[p]


def dpi_addr(p):
    return _profile(p) + DPI_OFFSET


def button_addr(p, b):
    if not 0 <= b < BUTTONS:
        raise ValueError(f"button index must be 0..{BUTTONS - 1}, got {b}")
    return _profile(p) + BUTTON_OFFSET + 4 * b


def led_addr(p):
    _profile(p)
    return LED_BASE + LED_STRIDE * p


# --- DPI -------------------------------------------------------------------------
# Register code per 100-DPI step (index = dpi // 100), the table the vendor tool
# (hid.exe) uses, as transcribed by bluedragon. 500/600/700/1000 were written and
# read back on the owner's mouse. The sensor's real value is code * 10000 / 225
# (redragon-rgb), so "700" really runs at ~667 — the same rounding the M711 Pro's
# official app does.
DPI_CODES = (
    0, 2, 4, 6, 8, 11, 13, 15, 18, 20, 22, 25, 27, 29, 32, 34, 36, 39, 41, 43,
    46, 48, 50, 52, 55, 57, 59, 62, 64, 66, 69, 71, 73, 76, 78, 80, 83, 85, 87,
    90, 92, 94, 97, 99, 101, 104, 106, 108, 111, 113, 115)
DPI_MIN, DPI_MAX, DPI_STEP = 100, 5000, 100


def dpi_to_code(dpi):
    if not isinstance(dpi, int) or isinstance(dpi, bool):
        raise TypeError("DPI must be an integer")
    if not DPI_MIN <= dpi <= DPI_MAX or dpi % DPI_STEP:
        raise ValueError(f"DPI must be {DPI_MIN}-{DPI_MAX} in steps of {DPI_STEP}")
    return DPI_CODES[dpi // DPI_STEP]


def dpi_from_code(code):
    """The DPI label for a register code, or None when the table has no entry."""
    for step, known in enumerate(DPI_CODES):
        if step and known == code:
            return step * DPI_STEP
    return None


def real_dpi(code):
    return round(code * 10000 / 225)


def dpi_text(code):
    label, real = dpi_from_code(code), real_dpi(code)
    if label is None:
        return f"≈{real} DPI"
    return f"{label} DPI" if label == real else f"{label} DPI (≈{real} real)"


def build_dpi_block(codes, enabled):
    """The 28-byte DPI block of a profile: five `en code 00 code 00 00` entries.

    The vendor format keeps the code twice (X and Y; the firmware uses X). The
    last two padding bytes are not written, exactly as on 2026-12-04.
    """
    if len(codes) != DPI_LEVELS or len(enabled) != DPI_LEVELS:
        raise ValueError(f"a DPI block has {DPI_LEVELS} levels")
    block = bytearray()
    for code, en in zip(codes, enabled):
        block += bytes([en & 0xFF, code & 0xFF, 0x00, code & 0xFF, 0x00, 0x00])
    return bytes(block[:-2])


def build_dpi_write(p, codes, enabled):
    """Frames setting the five DPI levels of profile p (index 0-4)."""
    return _session(*_writes(dpi_addr(p), build_dpi_block(codes, enabled)),
                    _apply(APPLY_DPI))


# --- Buttons -----------------------------------------------------------------------
# Action records (4 bytes), from bluedragon's table; the ones marked * were read
# from or written to the owner's mouse.
ACTIONS = {
    "left": bytes([0x81, 0, 0, 0]),          # *
    "right": bytes([0x82, 0, 0, 0]),         # *
    "middle": bytes([0x83, 0, 0, 0]),        # *
    "back": bytes([0x84, 0, 0, 0]),          # * (factory, side)
    "forward": bytes([0x85, 0, 0, 0]),       # * (factory, side)
    "dpi+": bytes([0x8A, 0, 0, 0]),          # * (factory, top 1)
    "dpi-": bytes([0x89, 0, 0, 0]),          # * (factory, top 2)
    "ledmode": bytes([0x9B, 4, 0, 0]),       # * (factory, top 3)
    "playpause": bytes([0x8E, 1, 0xCD, 0]),  # *
    "next": bytes([0x8E, 1, 0xB5, 0]),       # *
    "prev": bytes([0x8E, 1, 0xB6, 0]),       # *
    "stop": bytes([0x8E, 1, 0xB7, 0]),
    "volup": bytes([0x8E, 1, 0xE9, 0]),
    "voldown": bytes([0x8E, 1, 0xEA, 0]),
    "mute": bytes([0x8E, 1, 0xE2, 0]),
    "none": bytes(4),
}
ALIASES = {}

# Number shown in the interface's mouse drawing -> (memory slot, where it is).
# The three top buttons (slots 5, 6, 7, front to back) were identified by the
# owner pressing each one; the rest follow the factory actions (85 = forward,
# 84 = back). Slot 8 holds 8d, an unknown function (perhaps the button under
# the mouse); slots 9-11 are empty from the factory. Neither is offered.
PHYSICAL_BUTTONS = {
    1: (0, "left click"),
    2: (1, "right click"),
    3: (2, "wheel"),
    4: (4, "side, back"),
    5: (3, "side, front"),
    6: (5, "top, nearest the wheel"),
    7: (6, "top, middle"),
    8: (7, "top, furthest"),
}


def action_name(record):
    record = bytes(record)
    for name, known in ACTIONS.items():
        if known == record:
            return name
    return "raw:" + record.hex()


def build_button_write(p, b, action):
    if len(action) != 4:
        raise ValueError("a button action is 4 bytes")
    return _session(*_writes(button_addr(p, b), action), _apply(APPLY_BUTTONS))


# --- LED ---------------------------------------------------------------------------
class Led(namedtuple("Led", "r g b type speed sub brightness")):
    """The 7-byte LED record of a profile. Only `brightness` (1-3 observed) is
    changed by this project; colour and effect are written back as read."""
    __slots__ = ()

    def __bytes__(self):
        return bytes(tuple(self))


BRIGHTNESS_LEVELS = (1, 2, 3)       # seen on the owner's mouse


def parse_led(data):
    data = bytes(data)
    if len(data) < 7:
        raise ValueError("an LED record is 7 bytes")
    return Led(*data[:7])


def build_led_write(p, record):
    record = bytes(record)
    if len(record) != 7:
        raise ValueError("an LED record is 7 bytes")
    a = led_addr(p)
    return _session(*_writes(a, record[:6]), *_writes(a + 6, record[6:]),
                    *(_apply(flag) for flag in APPLY_LED))


# --- A whole profile -----------------------------------------------------------------
DpiLevel = namedtuple("DpiLevel", "enabled code raw")
Profile = namedtuple("Profile", "dpi buttons")


def parse_profile(data):
    """Decode PROFILE_SPAN bytes read from a profile base."""
    data = bytes(data)
    if len(data) < PROFILE_SPAN:
        raise ValueError(f"a profile is {PROFILE_SPAN} bytes, got {len(data)}")
    levels = []
    for lvl in range(DPI_LEVELS):
        off = DPI_OFFSET + DPI_ENTRY * lvl
        raw = data[off:off + DPI_ENTRY]
        levels.append(DpiLevel(bool(raw[0]), raw[1], raw))
    buttons = [data[BUTTON_OFFSET + 4 * b:BUTTON_OFFSET + 4 * b + 4]
               for b in range(BUTTONS)]
    return Profile(levels, buttons)
