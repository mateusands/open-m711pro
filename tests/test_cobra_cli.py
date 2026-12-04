"""`open-m711pro cobra ...` — the M711 non-Pro command line, on a simulated mouse.

cobra_device.open_cobra is replaced so every test runs against FakeCobra (see
test_cobra_device); nothing here can reach real hardware.
"""
import contextlib
import io

from m711pro.cli import cobra as cli, commands
from m711pro.core import cobra_device, cobra_protocol as c, device

from test_cobra_device import FakeCobra


@contextlib.contextmanager
def mouse(fake=None, revision=0x0712):
    fake = FakeCobra() if fake is None else fake
    original = cobra_device.open_cobra
    opened = []

    def fake_open(force=False, finder=None):
        opened.append(force)
        return cobra_device.Cobra(fake, revision=revision, settle=0, force=force)

    cobra_device.open_cobra = fake_open
    try:
        yield fake, opened
    finally:
        cobra_device.open_cobra = original


def run(argv):
    out = io.StringIO()
    message = None
    with contextlib.redirect_stdout(out):
        try:
            commands.main(["cobra", *argv])
        except SystemExit as exc:
            message = str(exc.code) if exc.code not in (None, 0) else None
    return out.getvalue(), message


def test_status_shows_profiles_dpi_buttons_and_led():
    with mouse():
        out, message = run(["status"])
    assert message is None
    assert "revision 0x0712" in out and "active profile: 1" in out
    assert "500 DPI (≈489 real)" in out and "≈2000 DPI" in out   # factory, no -1
    assert "button 6" in out and "dpi+" in out
    assert "brightness 2" in out and "500 Hz" in out


def test_bare_cobra_is_status():
    with mouse():
        assert "active profile" in run([])[0]


def test_dpi_sets_all_levels_on_every_profile():
    with mouse() as (fake, _):
        out, message = run(["dpi", "600"])
    assert message is None and "600 DPI" in out
    for p in range(5):
        assert fake.mem[c.dpi_addr(p) + 1] == 0x0D


def test_dpi_level_and_profile_options():
    with mouse() as (fake, _):
        run(["dpi", "3", "800", "--profile", "2"])
    assert fake.mem[c.dpi_addr(1) + 12 + 1] == c.dpi_to_code(800)
    assert fake.mem[c.dpi_addr(0) + 12 + 1] == 0x2D             # profile 1 kept


def test_button_uses_the_number_in_the_drawing():
    with mouse() as (fake, _):
        out, message = run(["button", "6", "playpause"])
    assert message is None
    slot = c.PHYSICAL_BUTTONS[6][0]
    assert fake.mem[c.button_addr(0, slot):c.button_addr(0, slot) + 4] == \
        c.ACTIONS["playpause"]


def test_buttons_lists_the_eight_physical_buttons():
    with mouse():
        out, _ = run(["buttons"])
    assert [l.split()[1] for l in out.splitlines() if l.strip().startswith("button")] \
        == [str(n) for n in range(1, 9)]


def test_brightness_on_every_profile():
    with mouse() as (fake, _):
        run(["brightness", "1"])
    assert all(fake.mem[c.led_addr(p) + 6] == 1 for p in range(5))


def test_bad_input_is_refused_before_any_io():
    for argv in (["dpi", "650"], ["button", "9", "left"], ["button", "6", "rocket"],
                 ["brightness", "7"], ["dpi", "600", "--profile", "6"], ["explode"]):
        with mouse() as (fake, _):
            _, message = run(argv)
        assert message, argv
        assert not fake.writes(), argv


def test_an_untested_revision_needs_force():
    with mouse(revision=0x0112) as (fake, _):
        _, message = run(["dpi", "600"])
    assert "0x0112" in message and not fake.writes()
    with mouse(revision=0x0112) as (fake, opened):
        _, message = run(["dpi", "600", "--force"])
    assert message is None and opened == [True]


def test_a_pro_command_with_only_the_m711_connected_points_to_cobra():
    saved = (device.find_devices, cobra_device.find)
    device.find_devices = lambda: []
    cobra_device.find = lambda sysfs=None: ("/dev/hidraw4", 0x0712)
    message = None
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                commands.main(["dpi"])
            except SystemExit as exc:
                message = str(exc.code)
    finally:
        device.find_devices, cobra_device.find = saved
    assert "open-m711pro cobra" in message
