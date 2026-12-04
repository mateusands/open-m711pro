"""Which mouse is connected: the M711 Pro (Compx), the M711 (Holtek), or both."""
from m711pro.core import detect


def test_detect_names_what_is_present():
    assert detect.detect(pro=lambda: [("/dev/hidraw1", 0xFA07)],
                         cobra=lambda: None) == ["pro"]
    assert detect.detect(pro=lambda: [], cobra=lambda: ("/dev/hidraw4", 0x0712)) \
        == ["cobra"]
    assert detect.detect(pro=lambda: [("/dev/hidraw1", 0xFA08)],
                         cobra=lambda: ("/dev/hidraw4", 0x0712)) == ["pro", "cobra"]
    assert detect.detect(pro=lambda: [], cobra=lambda: None) == []


def test_every_model_has_a_display_name():
    assert detect.NAMES == {"pro": "M711 Pro", "cobra": "M711"}
