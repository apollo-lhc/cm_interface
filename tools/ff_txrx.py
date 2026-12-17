#!/usr/bin/env python3
"""Report, enable or disable Firefly transmitters and receivers per channel.

Works on the populated Fireflies at the named locations (or --all), found the
same way as cm-ff-status: MCU present and user masks plus the board revision's
slot table. A location selects both halves of an x12 pair; --side limits it.

  * 25G and CERN-B x12 Tx/Rx: channel disable, bytes 52-53 (25G Tables 18/40,
    CERN-B Tables 28/43), channels 1-12.
  * x4 Tx: channel disable, byte 86 (Table 35), channels 1-4.
  * x4 Rx: output disable, upper page 03h byte 241 (Table 51), channels 1-4.
    The x4 has no Rx channel disable; this only turns the electrical outputs
    off.
  * 14G x12 is skipped (no datasheet here to check the layout against).

Without --enable/--disable the state is only read. With either, each module
is read, changed and read back; the read-back is what is printed, and a
channel that did not take the requested state makes the exit status 1.

Usage:
    cm-ff-txrx --all
    cm-ff-txrx --all --side tx --enable          # like the MCU CLI 'ff xmit on all'
    cm-ff-txrx F1_1 --side rx --disable --channels 3,10
"""
import argparse
import os
import sys

# Permit direct execution from a checkout (./tools/NAME.py) without the RPM.
if not __package__:
    _package_dir = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    _package_parent = os.path.dirname(_package_dir)
    if _package_parent not in sys.path:
        sys.path.insert(0, _package_parent)

from cm_interface.tools._common import (add_common_args, add_device_args, add_force_arg,
                                       make_registry, power_info, power_is_on,
                                       selected_devices)
from cm_interface.tools.ff_status import LOCATIONS, family, find_modules, parse_channels


def channel_list(channels):
    return ",".join(str(c) for c in channels) or "none"


def state_line(name, label, disabled_mask, nchan):
    disabled = [ch for ch in range(1, nchan + 1) if disabled_mask & (1 << (ch - 1))]
    state = "all enabled" if not disabled else "disabled ch %s" % channel_list(disabled)
    return "%-8s %-9s %s" % (name.split()[0], label, state)


def check(disabled_mask, args, nchan):
    """Channels whose read-back state differs from the request."""
    if not (args.enable or args.disable):
        return []
    channels = args.channels or range(1, nchan + 1)
    return [ch for ch in channels
            if bool(disabled_mask & (1 << (ch - 1))) != bool(args.disable)]


def handle(ff, name, kind, sides, args):
    """Apply the requested change; return (report lines, channels that failed)."""
    change = args.enable or args.disable
    if kind == "4":
        lines, bad = [], []
        sides_x4 = (("tx", "Tx", ff.set_tx_disable, ff.get_tx_disable),
                    ("rx", "Rx output", ff.set_rx_output_disable, ff.get_rx_output_disable))
        for side, label, setter, getter in sides_x4:
            if side not in sides:
                continue
            if change:
                setter(args.disable, args.channels)
            mask = getter()
            lines.append(state_line(name, label, mask, 4))
            bad += ["%s ch%d" % (side, ch) for ch in check(mask, args, 4)]
        return lines, bad
    if change:
        ff.set_channel_disable(args.disable, args.channels)
    mask = ff.get_channel_disable()
    return ([state_line(name, kind, mask, 12)],
            ["%s ch%d" % (kind.lower(), ch) for ch in check(mask, args, 12)])


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    add_device_args(parser, "Firefly location", LOCATIONS)
    parser.add_argument("--side", choices=("tx", "rx"),
                        help="only transmitters or only receivers (default: both)")
    parser.add_argument("--channels", type=parse_channels, metavar="LIST",
                        help="channels to change, e.g. 1,3,5-8 (default: all)")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--enable", action="store_true", help="enable the channels")
    action.add_argument("--disable", action="store_true", help="disable the channels")
    add_force_arg(parser)
    add_common_args(parser)
    args = parser.parse_args()
    wanted = selected_devices(parser, args, LOCATIONS)
    if args.all:
        wanted = None
    if args.channels and not (args.enable or args.disable):
        parser.error("--channels needs --enable or --disable")
    sides = (args.side,) if args.side else ("tx", "rx")

    reg = make_registry(args)
    _, power_state = power_info(reg)
    if not power_is_on(power_state, args.force):
        return 1
    try:
        _, notes, modules = find_modules(reg, wanted)
    except ValueError as exc:
        print(exc)
        return 1
    for note in notes:
        print(note)

    failed = False
    for _, name, kind, ff in modules:
        if kind != "4" and kind.lower() not in sides:
            continue
        label = "x4" if kind == "4" else kind
        try:
            if kind != "4":
                fam = family(ff.part_id)
                if fam == "14g":
                    print("%-8s %-9s skipped: 14G part, disable layout not checked" % (
                        name.split()[0], kind))
                    continue
            lines, bad = handle(ff, name, kind, sides, args)
            for line in lines:
                print(line)
            if bad:
                failed = True
                print("%-8s %-9s FAILED: read-back differs on %s" % (
                    name.split()[0], label, ", ".join(bad)))
        except Exception as exc:  # keep going so one bad module doesn't hide the rest
            failed = True
            print("%-8s %-9s FAILED: %s" % (name.split()[0], label, exc))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
