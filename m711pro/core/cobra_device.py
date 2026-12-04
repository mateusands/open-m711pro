"""Talking to the M711 non-Pro (Holtek 04d9:fc30) over hidraw. I/O only.

The packet logic lives in cobra_protocol.py; this module finds the mouse, opens
its interface-2 hidraw node, and runs the frame sequences with the ioctls
HIDIOCSFEATURE / HIDIOCGFEATURE. Every write is read back and compared: on
this mouse a write outside a session is ignored without any error, so "the
ioctl succeeded" proves nothing.

Writes are refused on revisions other than the one the memory map was verified
on (cobra_protocol.TESTED_REVISIONS) unless forced — other M711 revisions are
reported to use different maps.
"""
import fcntl
import glob
import os
import time
from collections import namedtuple

from . import cobra_protocol as c
from .device import DeviceNotFound, NoPermission

SETTLE = 0.1          # seconds after unlock/lock, as bluedragon waits


class UntestedRevision(DeviceNotFound):
    """The connected M711 is a revision whose memory map was never verified."""


class WriteNotApplied(DeviceNotFound):
    """A write was sent, but reading the memory back shows it did not land."""


def _ioc(direction, nr, size):
    return (direction << 30) | (size << 16) | (ord('H') << 8) | nr


def _hex_file(path):
    try:
        with open(path) as handle:
            return int(handle.read().strip(), 16)
    except (OSError, ValueError):
        return None


def find(sysfs="/sys/class/hidraw"):
    """(hidraw path, bcdDevice) of the M711's configuration interface, or None."""
    for node in sorted(glob.glob(os.path.join(sysfs, "hidraw*"))):
        real = os.path.realpath(os.path.join(node, "device"))
        iface_dir = os.path.dirname(real)
        usb_dir = os.path.dirname(iface_dir)
        if (_hex_file(os.path.join(iface_dir, "bInterfaceNumber")) == c.INTERFACE
                and _hex_file(os.path.join(usb_dir, "idVendor")) == c.VID
                and _hex_file(os.path.join(usb_dir, "idProduct")) == c.PID):
            return "/dev/" + os.path.basename(node), _hex_file(
                os.path.join(usb_dir, "bcdDevice"))
    return None


class HidrawTransport:
    """The real link: one open hidraw node."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR)

    def set_feature(self, buf):
        fcntl.ioctl(self.fd, _ioc(3, 0x06, len(buf)), bytearray(buf))

    def get_feature(self, size):
        buf = bytearray(size)
        buf[0] = 3 if size == 64 else 2
        fcntl.ioctl(self.fd, _ioc(3, 0x07, size), buf)
        return bytes(buf)

    def close(self):
        os.close(self.fd)


State = namedtuple("State", "active revision profiles leds polling")


class Cobra:
    """An open M711. `transport` is HidrawTransport or a test double."""

    def __init__(self, transport, revision=None, settle=SETTLE, force=False):
        self.t = transport
        self.revision = revision
        self.settle = settle
        self.force = force

    # -- lifecycle
    def close(self):
        self.t.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    # -- primitives
    def read(self, addr, n):
        out = bytearray()
        for a, step in c.read_chunks(addr, n):
            report_id, request = c.build_read(a, step)
            self.t.set_feature(request)
            out += c.reply_data(self.t.get_feature(len(request)), step)
        return bytes(out)

    def _send(self, frames):
        for frame in frames:
            self.t.set_feature(frame)
            if self.settle and c.is_session_frame(frame):
                time.sleep(self.settle)

    def _check_writable(self):
        if self.force or self.revision in c.TESTED_REVISIONS:
            return
        rev = "unknown" if self.revision is None else f"0x{self.revision:04x}"
        tested = ", ".join(f"0x{r:04x}" for r in c.TESTED_REVISIONS)
        raise UntestedRevision(
            f"this M711 is revision {rev}; writing was only verified on {tested}, "
            "and other revisions use different memory maps. Reading works; to "
            "write anyway use --force (at your own risk).")

    @staticmethod
    def _profiles(profiles):
        chosen = list(range(c.PROFILES)) if profiles is None else list(profiles)
        for p in chosen:
            if not 0 <= p < c.PROFILES:
                raise ValueError(f"profile must be 1-{c.PROFILES}")
        return chosen

    # -- reading
    def read_state(self):
        active = self.read(c.ACTIVE_PROFILE_ADDR, 1)[0]
        polling = [self.read(c.POLLING_ADDR + 2 * p, 1)[0] for p in range(c.PROFILES)]
        profiles = [c.parse_profile(self.read(base, c.PROFILE_SPAN))
                    for base in c.PROFILE_BASES]
        leds = [c.parse_led(self.read(c.led_addr(p), 7)) for p in range(c.PROFILES)]
        return State(active, self.revision, profiles, leds, polling)

    # -- writing (each one read back)
    def set_dpi(self, dpi, level=None, profiles=None):
        """Set every DPI level (level=None) or one level (0-4) to `dpi`.

        The other levels and each level's enabled flag are rewritten exactly as
        read. Returns {profile: [codes]} as read back.
        """
        code = c.dpi_to_code(dpi)
        if level is not None and not 0 <= level < c.DPI_LEVELS:
            raise ValueError(f"DPI level must be 1-{c.DPI_LEVELS}")
        chosen = self._profiles(profiles)
        self._check_writable()
        result = {}
        for p in chosen:
            levels = c.parse_profile(self.read(c.PROFILE_BASES[p], c.PROFILE_SPAN)).dpi
            codes = [lvl.code for lvl in levels]
            enabled = [lvl.raw[0] for lvl in levels]
            for lvl in range(c.DPI_LEVELS):
                if level is None or lvl == level:
                    codes[lvl] = code
            self._send(c.build_dpi_write(p, codes, enabled))
            back = c.parse_profile(self.read(c.PROFILE_BASES[p], c.PROFILE_SPAN)).dpi
            if [lvl.code for lvl in back] != codes:
                raise WriteNotApplied(
                    f"profile {p + 1}: the DPI was sent but the mouse still holds "
                    f"{[lvl.code for lvl in back]} — nothing else was changed")
            result[p] = codes
        return result

    def set_button(self, index, action, profiles=None):
        """Assign `action` (a name in cobra_protocol.ACTIONS) to button `index`."""
        if action not in c.ACTIONS:
            raise ValueError(f"unknown action {action!r}; use one of: "
                             + ", ".join(c.ACTIONS))
        record = c.ACTIONS[action]
        chosen = self._profiles(profiles)
        for p in chosen:
            c.button_addr(p, index)           # validates the index before any I/O
        self._check_writable()
        for p in chosen:
            self._send(c.build_button_write(p, index, record))
            if self.read(c.button_addr(p, index), 4) != record:
                raise WriteNotApplied(f"profile {p + 1}: button {index} did not change")

    def set_brightness(self, level, profiles=None):
        """LED brightness (1-3), keeping colour, effect and speed as read."""
        if level not in c.BRIGHTNESS_LEVELS:
            raise ValueError("brightness must be one of "
                             + ", ".join(map(str, c.BRIGHTNESS_LEVELS)))
        chosen = self._profiles(profiles)
        self._check_writable()
        for p in chosen:
            led = c.parse_led(self.read(c.led_addr(p), 7))._replace(brightness=level)
            self._send(c.build_led_write(p, bytes(led)))
            if self.read(c.led_addr(p), 7) != bytes(led):
                raise WriteNotApplied(f"profile {p + 1}: the LED did not change")


def open_cobra(force=False, finder=find):
    """Open the connected M711. Raises DeviceNotFound / NoPermission."""
    found = finder()
    if found is None:
        raise DeviceNotFound("M711 (04d9:fc30) not found — is it plugged in?")
    path, revision = found
    try:
        transport = HidrawTransport(path)
    except PermissionError:
        raise NoPermission(
            f"the M711 was found ({path}) but this user cannot open it — the udev "
            "rule is missing or has not applied. Run 'open-m711pro setup' (from a "
            "checkout: 'sudo sh packaging/install.sh'), then replug the mouse.")
    return Cobra(transport, revision=revision, force=force)
