"""Which supported mouse is connected.

Two different chips are supported: the M711 Pro (Compx 25a7:fa07/fa08, see
device.py) and the plain M711 "Cobra" (Holtek 04d9:fc30, see cobra_device.py).
Detection only reads sysfs; nothing is sent to either mouse.
"""
from . import cobra_device, device

NAMES = {"pro": "M711 Pro", "cobra": "M711"}


def detect(pro=None, cobra=None):
    """The models present, Pro first: a list drawn from NAMES' keys."""
    pro = device.find_devices if pro is None else pro
    cobra = cobra_device.find if cobra is None else cobra
    found = []
    if pro():
        found.append("pro")
    if cobra() is not None:
        found.append("cobra")
    return found
