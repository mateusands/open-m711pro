"""M711 non-Pro device layer — logic only, against a simulated mouse.

FakeCobra emulates the behaviour seen on the owner's mouse on 2026-12-04: a
flat memory read with F2 + GET_FEATURE, writes (F3) that land ONLY between an
unlock (F5 00) and a lock (F5 01) — outside a session the profile 2-5 DPI
write was silently ignored — and apply frames (F1) that change nothing by
themselves. Its initial memory is the owner's factory state.
"""
from m711pro.core import cobra_device as dev, cobra_protocol as c


def factory_memory():
    mem = bytearray(0x480)
    mem[c.ACTIVE_PROFILE_ADDR] = 0
    for p in range(c.PROFILES):
        mem[c.POLLING_ADDR + 2 * p] = 2
        base = c.PROFILE_BASES[p]
        for lvl, code in enumerate((0x0B, 0x16, 0x2D, 0x43, 0x8C)):
            off = base + c.DPI_OFFSET + c.DPI_ENTRY * lvl
            mem[off:off + 4] = bytes([1, code, 0, code])
        for b, action in enumerate(("left", "right", "middle", "forward", "back",
                                    "dpi+", "dpi-", "ledmode")):
            a = c.button_addr(p, b)
            mem[a:a + 4] = c.ACTIONS[action]
        a = c.button_addr(p, 8)
        mem[a:a + 4] = bytes([0x8D, 0, 0, 0])
        a = c.led_addr(p)
        mem[a:a + 7] = bytes([0xFF, 0, 0, 2, 4, 0, 2])
    return mem


class FakeCobra:
    def __init__(self, mem=None, ignore_writes=False):
        self.mem = factory_memory() if mem is None else mem
        self.session = False
        self.pending = None
        self.sent = []
        self.ignore_writes = ignore_writes     # simulate a write that never lands
        self.closed = False

    def set_feature(self, buf):
        buf = bytes(buf)
        self.sent.append(buf)
        op = buf[1]
        if op == c.OP_SESSION:
            self.session = buf[2] == 0
        elif op == c.OP_WRITE:
            if self.session and not self.ignore_writes:
                addr, n = buf[2] | buf[3] << 8, buf[4]
                self.mem[addr:addr + n] = buf[8:8 + n]
        elif op == c.OP_READ:
            self.pending = (buf[0], buf[2] | buf[3] << 8, buf[4])

    def get_feature(self, size):
        report_id, addr, n = self.pending
        reply = bytearray(size)
        reply[0] = report_id
        reply[8:8 + n] = self.mem[addr:addr + n]
        return bytes(reply)

    def close(self):
        self.closed = True

    def writes(self):
        return [f for f in self.sent if f[1] == c.OP_WRITE]


def opened(fake, revision=0x0712):
    return dev.Cobra(fake, revision=revision, settle=0)


# --- Reading ---------------------------------------------------------------------
def test_read_state_decodes_the_owner_factory_mouse():
    state = opened(FakeCobra()).read_state()
    assert state.active == 0 and state.revision == 0x0712
    assert [lvl.code for lvl in state.profiles[0].dpi] == [0x0B, 0x16, 0x2D, 0x43, 0x8C]
    assert c.action_name(state.profiles[4].buttons[5]) == "dpi+"
    assert state.leds[0].brightness == 2 and state.polling == [2] * 5


def test_reading_sends_no_write_and_no_session():
    fake = FakeCobra()
    opened(fake).read_state()
    assert all(f[1] == c.OP_READ for f in fake.sent)


# --- Writing: sessions, every profile, read-back --------------------------------
def test_set_dpi_writes_all_levels_of_all_profiles_inside_sessions():
    fake = FakeCobra()
    result = opened(fake).set_dpi(600)
    assert result == {p: [0x0D] * 5 for p in range(5)}
    for p in range(5):
        a = c.dpi_addr(p)
        assert fake.mem[a:a + 4] == bytes([1, 0x0D, 0, 0x0D])
    assert not fake.session                           # every session was closed


def test_set_dpi_on_one_level_keeps_the_others_byte_for_byte():
    fake = FakeCobra()
    opened(fake).set_dpi(800, level=2, profiles=[0])
    codes = [fake.mem[c.dpi_addr(0) + 6 * lvl + 1] for lvl in range(5)]
    assert codes == [0x0B, 0x16, c.dpi_to_code(800), 0x43, 0x8C]
    assert fake.mem[c.dpi_addr(1) + 1] == 0x0B         # profile 2 untouched


def test_set_dpi_keeps_a_disabled_level_disabled():
    fake = FakeCobra()
    fake.mem[c.dpi_addr(0) + 6 * 4] = 0                # level 5 disabled
    opened(fake).set_dpi(700, profiles=[0])
    assert fake.mem[c.dpi_addr(0) + 6 * 4] == 0


def test_a_write_that_does_not_land_is_reported():
    fake = FakeCobra(ignore_writes=True)
    try:
        opened(fake).set_dpi(600, profiles=[1])
    except dev.WriteNotApplied as exc:
        assert "profile 2" in str(exc)
    else:
        raise AssertionError("a write the read-back contradicts must raise")


def test_set_button_writes_the_action_on_every_profile():
    fake = FakeCobra()
    opened(fake).set_button(5, "playpause")
    for p in range(5):
        a = c.button_addr(p, 5)
        assert fake.mem[a:a + 4] == c.ACTIONS["playpause"]
    assert fake.mem[c.button_addr(0, 6):c.button_addr(0, 6) + 4] == c.ACTIONS["dpi-"]


def test_set_button_refuses_unknown_actions_and_slots():
    for call in (lambda d: d.set_button(5, "launch-rockets"),
                 lambda d: d.set_button(12, "left")):
        fake = FakeCobra()
        try:
            call(opened(fake))
        except ValueError:
            assert fake.sent == []
            continue
        raise AssertionError("must refuse before sending anything")


def test_set_brightness_keeps_colour_and_effect():
    fake = FakeCobra()
    opened(fake).set_brightness(1)
    for p in range(5):
        a = c.led_addr(p)
        assert fake.mem[a:a + 7] == bytes([0xFF, 0, 0, 2, 4, 0, 1])


def test_set_brightness_accepts_only_the_observed_levels():
    try:
        opened(FakeCobra()).set_brightness(9)
    except ValueError:
        return
    raise AssertionError("brightness outside 1-3 must be refused")


# --- Revision guard -----------------------------------------------------------
def test_an_untested_revision_can_be_read_but_not_written():
    fake = FakeCobra()
    cobra = opened(fake, revision=0x0112)
    cobra.read_state()
    try:
        cobra.set_dpi(600)
    except dev.UntestedRevision as exc:
        assert "0x0112" in str(exc)
        assert not fake.writes()
    else:
        raise AssertionError("writes to an untested revision must be refused")
    dev.Cobra(fake, revision=0x0112, settle=0, force=True).set_dpi(600, profiles=[0])
    assert fake.mem[c.dpi_addr(0) + 1] == 0x0D


# --- Finding the mouse --------------------------------------------------------
def test_find_reads_interface_2_and_the_revision_from_sysfs(tmp_path=None):
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        usb = os.path.join(root, "devices", "usb1", "1-1")
        iface = os.path.join(usb, "1-1:1.2")
        hid = os.path.join(iface, "0003:04D9:FC30.0004")
        os.makedirs(hid)
        for name, value in (("idVendor", "04d9"), ("idProduct", "fc30"),
                            ("bcdDevice", "0712")):
            with open(os.path.join(usb, name), "w") as handle:
                handle.write(value + "\n")
        with open(os.path.join(iface, "bInterfaceNumber"), "w") as handle:
            handle.write("02\n")
        node = os.path.join(root, "class", "hidraw", "hidraw4")
        os.makedirs(node)
        os.symlink(hid, os.path.join(node, "device"))
        found = dev.find(sysfs=os.path.join(root, "class", "hidraw"))
    assert found == ("/dev/hidraw4", 0x0712)


def test_find_returns_none_without_the_mouse():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        assert dev.find(sysfs=root) is None


def test_open_without_the_mouse_raises_device_not_found():
    from m711pro.core import device
    try:
        dev.open_cobra(finder=lambda: None)
    except device.DeviceNotFound:
        return
    raise AssertionError("no mouse must raise DeviceNotFound")
