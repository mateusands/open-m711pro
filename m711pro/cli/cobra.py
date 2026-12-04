"""`open-m711pro cobra ...` — the plain M711 (non-Pro, Holtek 04d9:fc30).

Buttons are named by the numbers in the interface's mouse drawing (1-8), not by
memory slot. Writes go to all five profiles unless --profile is given, so the
setting survives a profile switch.
"""
from ..core import cobra_device, cobra_protocol as c

USAGE = """\
Usage: {prog} cobra [status]                  everything stored in the mouse
       {prog} cobra dpi <dpi>                 all five levels (100-5000, step 100)
       {prog} cobra dpi <level 1-5> <dpi>     one level
       {prog} cobra buttons                   the eight buttons and their actions
       {prog} cobra button <1-8> <action>
       {prog} cobra brightness <1-3>          LED brightness (colour/effect kept)
options: --profile <1-5>   only that profile (default: all five)
         --force           write to an M711 revision other than 0x0712
actions: {actions}"""

POLLING_HZ = {1: 1000, 2: 500, 4: 250, 8: 125}


def usage(prog):
    return USAGE.format(prog=prog, actions=" ".join(c.ACTIONS))


def _options(argv, prog):
    """Split --profile N and --force out of argv."""
    args, profiles, force = [], None, False
    i = 0
    while i < len(argv):
        if argv[i] == "--force":
            force = True
        elif argv[i] == "--profile":
            try:
                n = int(argv[i + 1])
            except (IndexError, ValueError):
                raise SystemExit(usage(prog))
            if not 1 <= n <= c.PROFILES:
                raise SystemExit(f"Error: profile must be 1-{c.PROFILES}")
            profiles = [n - 1]
            i += 1
        else:
            args.append(argv[i])
        i += 1
    return args, profiles, force


def _int(text, prog):
    try:
        return int(text)
    except ValueError:
        raise SystemExit(f"Error: '{text}' is not a number.\n{usage(prog)}")


def _button_lines(buttons):
    for number, (slot, where) in c.PHYSICAL_BUTTONS.items():
        yield f"  button {number}  {c.action_name(buttons[slot]):<12} ({where})"


def _status(m):
    state = m.read_state()
    rev = "unknown" if state.revision is None else f"0x{state.revision:04x}"
    print(f"M711 (04d9:fc30), revision {rev} — active profile: {state.active + 1}")
    for p, (profile, led) in enumerate(zip(state.profiles, state.leds)):
        mark = " (active)" if p == state.active else ""
        hz = POLLING_HZ.get(state.polling[p], f"raw {state.polling[p]}")
        hz = f"{hz} Hz" if isinstance(hz, int) else hz
        print(f"profile {p + 1}{mark}: brightness {led.brightness}, polling {hz}")
        for n, level in enumerate(profile.dpi, 1):
            off = "" if level.enabled else "  (disabled)"
            print(f"  dpi {n}  {c.dpi_text(level.code)}{off}")
    active = state.profiles[state.active].buttons
    same = all(p.buttons[:8] == active[:8] for p in state.profiles)
    print("buttons" + (" (same on every profile):" if same else
                       f" of profile {state.active + 1}:"))
    for line in _button_lines(active):
        print(line)


def run(argv, prog="open-m711pro"):
    args, profiles, force = _options(argv, prog)
    command = args[0].lower() if args else "status"
    rest = args[1:]

    # validate everything that needs no device first
    if command == "status" or command == "buttons":
        if rest:
            raise SystemExit(usage(prog))
    elif command == "dpi":
        if len(rest) not in (1, 2):
            raise SystemExit(usage(prog))
        numbers = [_int(x, prog) for x in rest]
        dpi = numbers[-1]
        level = numbers[0] - 1 if len(numbers) == 2 else None
        if level is not None and not 0 <= level < c.DPI_LEVELS:
            raise SystemExit(f"Error: level must be 1-{c.DPI_LEVELS}")
        c.dpi_to_code(dpi)                           # raises ValueError early
    elif command == "button":
        if len(rest) != 2:
            raise SystemExit(usage(prog))
        number = _int(rest[0], prog)
        if number not in c.PHYSICAL_BUTTONS:
            raise SystemExit("Error: button must be 1-8 (see `cobra buttons`)")
        action = rest[1].lower()
        if action not in c.ACTIONS:
            raise SystemExit(f"Error: unknown action '{rest[1]}'.\n{usage(prog)}")
    elif command == "brightness":
        if len(rest) != 1:
            raise SystemExit(usage(prog))
        level_b = _int(rest[0], prog)
        if level_b not in c.BRIGHTNESS_LEVELS:
            raise SystemExit("Error: brightness must be 1, 2 or 3")
    else:
        raise SystemExit(usage(prog))

    where = "every profile" if profiles is None else f"profile {profiles[0] + 1}"
    with cobra_device.open_cobra(force=force) as m:
        if command == "status":
            _status(m)
        elif command == "buttons":
            state = m.read_state()
            for line in _button_lines(state.profiles[state.active].buttons):
                print(line)
        elif command == "dpi":
            m.set_dpi(dpi, level=level, profiles=profiles)
            which = "all levels" if level is None else f"level {level + 1}"
            print(f"DPI = {c.dpi_text(c.dpi_to_code(dpi))} on {which}, {where}")
        elif command == "button":
            m.set_button(c.PHYSICAL_BUTTONS[number][0], action, profiles=profiles)
            print(f"Button {number} = {action}, {where}")
        elif command == "brightness":
            m.set_brightness(level_b, profiles=profiles)
            print(f"Brightness = {level_b}, {where}")
