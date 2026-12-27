#!/usr/bin/env python3
"""Build the enclosure, check it against placeholder parts, and export it."""

from itertools import combinations
from pathlib import Path

from build123d import (
    Align, Axis, Box, Compound, Cylinder, Pos, Rot, export_step, export_stl, fillet,
)

from params import *

BUILD = Path(__file__).parent / "build"
CORNER = (Align.MIN, Align.MIN, Align.MIN)
ON_BASE = (Align.CENTER, Align.CENTER, Align.MIN)
FROM_TOP = (Align.CENTER, Align.CENTER, Align.MAX)

BOARD_Z = STANDOFF_Z + PI_T  # top face of the Pi
PI_HOLES = [
    (PI_LEFT_GAP + x, PI_REAR_GAP + y)
    for x in (PI_HOLE_INSET, PI_X - PI_HOLE_INSET)
    for y in (PI_HOLE_INSET, PI_Y - PI_HOLE_INSET)
]
POSTS = [(POST / 2, INNER_Y - POST / 2), (INNER_X - POST / 2, INNER_Y - POST / 2)]


def span(x0, x1, y0, y1, z0, z1):
    """Box between two opposite corners."""
    return Pos(x0, y0, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=CORNER)


def outer(z0, z1):
    block = span(-WALL, INNER_X + WALL, -WALL, INNER_Y + WALL, z0, z1)
    return fillet(block.edges().filter_by(Axis.Z), CORNER_RADIUS)


def hole(x, y, top, diameter, depth):
    return Pos(x, y, top) * Cylinder(diameter / 2, depth, align=FROM_TOP)


def make_base():
    base = outer(-FLOOR, INNER_Z) - span(0, INNER_X, 0, INNER_Y, 0, INNER_Z)

    for x, y in PI_HOLES:
        base += Pos(x, y, 0) * Cylinder(STANDOFF_D / 2, STANDOFF_Z, align=ON_BASE)
        base -= hole(x, y, STANDOFF_Z, M3_HOLE_D, PI_HOLE_DEPTH)
    for x, y in POSTS:
        base += Pos(x, y, 0) * Box(POST, POST, INNER_Z, align=ON_BASE)
        base -= hole(x, y, INNER_Z, M3_HOLE_D, M3_HOLE_DEPTH)

    # The two ports are too close together for a printable rib between them.
    port_z = BOARD_Z + MICRO_USB_Z
    base -= span(
        PI_LEFT_GAP + PI_USB_X - PLUG_X / 2, PI_LEFT_GAP + PI_PWR_X + PLUG_X / 2,
        -WALL, 0, port_z - PLUG_Z / 2, port_z + PLUG_Z / 2,
    )

    sd_y, sd_z = PI_REAR_GAP + PI_SD_Y, BOARD_Z + SD_Z
    base -= Pos(-WALL / 2, sd_y, sd_z) * Box(WALL, SD_SLOT_Y, SD_SLOT_Z)
    scoop = Rot(0, 90, 0) * Cylinder(SD_SCOOP_D / 2, SD_SCOOP_DEPTH)
    scoop &= Box(SD_SCOOP_DEPTH, SD_SCOOP_D, 9)
    base -= Pos(-WALL + SD_SCOOP_DEPTH / 2, sd_y, sd_z) * scoop

    nub_top = INNER_Z - HOOK_DROP + HOOK_NUB_Z
    for x in HOOK_X:
        half = HOOK_WIDTH / 2 + FIT
        base -= span(
            x - half, x + half, -HOOK_NUB_Y - FIT, 0,
            INNER_Z - HOOK_DROP - FIT, nub_top + FIT,
        )
    for i in range(VENT_COUNT):
        x = INNER_X / 2 + (i - (VENT_COUNT - 1) / 2) * VENT_PITCH
        base -= Pos(x, INNER_Y + WALL / 2, INNER_Z / 2) * Box(VENT_WIDTH, WALL, VENT_HEIGHT)
    return base


GPS_XC, GPS_YC = GPS_CENTER
GPS_BAR_TOP = INNER_Z - GPS_Z - GPS_PAD_Z
GPS_POSTS = [(GPS_XC + side * GPS_POST_OFFSET, GPS_YC) for side in (-1, 1)]


def make_lid():
    lid = outer(INNER_Z, INNER_Z + LID)
    top = INNER_Z + LID
    half_x = (GPS_X + GPS_CLEARANCE) / 2
    half_y = (GPS_Y + GPS_CLEARANCE) / 2
    left, right = GPS_XC - half_x, GPS_XC + half_x
    rear, front = GPS_YC - half_y, GPS_YC + half_y
    bottom = INNER_Z - GPS_GUIDE_Z
    w = GPS_GUIDE_W
    # Open the front of the cradle for the harness. The two stops grip the corners.
    lid += span(left - w, right + w, rear - w, rear, bottom, INNER_Z)
    for x in (left - w, right):
        lid += span(x, x + w, rear, front + w, bottom, INNER_Z)
    for x in (left, right - GPS_STOP_WIDTH):
        lid += span(x, x + GPS_STOP_WIDTH, front, front + w, bottom, INNER_Z)

    for x, y in GPS_POSTS:
        lid += Pos(x, y, GPS_BAR_TOP) * Cylinder(
            GPS_POST_D / 2, INNER_Z - GPS_BAR_TOP, align=ON_BASE
        )
        lid -= Pos(x, y, GPS_BAR_TOP) * Cylinder(
            M3_HOLE_D / 2, GPS_HOLE_DEPTH, align=ON_BASE
        )
    for x, y in POSTS:
        lid -= hole(x, y, top, M3_CLEARANCE_D, LID)

    for x in HOOK_X:
        x0, x1, bottom = x - HOOK_WIDTH / 2, x + HOOK_WIDTH / 2, INNER_Z - HOOK_DROP
        lid += span(x0, x1, FIT, FIT + HOOK_THICKNESS, bottom, INNER_Z)
        lid += span(x0, x1, -HOOK_NUB_Y, FIT, bottom, bottom + HOOK_NUB_Z)
    return lid


def make_bar():
    bar = Pos(GPS_XC, GPS_YC, GPS_BAR_TOP) * Box(
        2 * GPS_POST_OFFSET + GPS_POST_D, GPS_BAR_Y, GPS_BAR_Z, align=FROM_TOP
    )
    for x, y in GPS_POSTS:
        bar -= hole(x, y, GPS_BAR_TOP, M3_CLEARANCE_D, GPS_BAR_Z)
    return bar


def make_parts():
    """Simple stand-ins for the space each component needs."""
    pi = span(0, PI_X, 0, PI_Y, 0, PI_T)
    pi = fillet(pi.edges().filter_by(Axis.Z), PI_CORNER_RADIUS)
    header_y = PI_Y - PI_HOLE_INSET
    header = Pos(PI_X / 2, header_y, PI_T) * Box(HEADER_X, HEADER_Y, HEADER_Z, align=ON_BASE)
    port_z = PI_T + MICRO_USB_Z
    plugs = [Pos(x, 0, port_z) * Box(PLUG_X, 24, PLUG_Z, align=(Align.CENTER, Align.MAX, Align.CENTER))
             for x in (PI_USB_X, PI_PWR_X)]
    card = Pos(-2.5, PI_SD_Y, PI_T + SD_Z) * Box(15, 11, 1, align=(Align.MIN, Align.CENTER, Align.CENTER))
    place = Pos(PI_LEFT_GAP, PI_REAR_GAP, STANDOFF_Z)

    gps = Pos(GPS_XC, GPS_YC, INNER_Z) * Box(GPS_X, GPS_Y, GPS_Z, align=FROM_TOP)
    plug = Pos(GPS_XC, GPS_YC + GPS_Y / 2, INNER_Z - GPS_PLUG_Z) * Box(
        GPS_PLUG_X, GPS_PLUG_Y, GPS_Z - GPS_PLUG_Z, align=(Align.CENTER, Align.MIN, Align.MAX)
    )
    return {
        "pi": place * pi,
        "gpio_plugs": place * header,
        "usb_and_power_plugs": place * Pos(0, -PI_REAR_GAP, 0) * Compound(plugs),
        "sd_card": place * card,
        "gps": gps,
        "gps_plug": plug,
        "gps_bar": make_bar(),
    }


def overlap(a, b):
    common = a & b
    if common is None:
        return 0.0
    if hasattr(common, "volume"):
        return common.volume
    return sum(shape.volume for shape in common)


def check(base, lid, parts):
    problems = []
    if PI_PWR_X - PI_USB_X < PLUG_X:
        problems.append("plug bodies are too wide to sit side by side")
    for name, shape in (("base", base), ("lid", lid)):
        if len(shape.solids()) != 1 or not shape.is_valid:
            problems.append(f"{name} is not one valid solid")
    # The card enters the Pi's socket.
    everything = {"base": base, "lid": lid, **parts}
    for (a, first), (b, second) in combinations(everything.items(), 2):
        if {a, b} == {"pi", "sd_card"}:
            continue
        volume = overlap(first, second)
        if volume > 0.01:
            problems.append(f"{a} overlaps {b} by {volume:.1f} mm3")
    return problems


def main():
    base, lid, parts = make_base(), make_lid(), make_parts()
    problems = check(base, lid, parts)
    if problems:
        raise SystemExit("Not exported:\n- " + "\n- ".join(problems))

    # Cut the coupons from the same solids as the full case.
    fit_pi = base & span(-WALL, INNER_X + WALL, -WALL, PI_REAR_GAP + PI_Y + 1, -FLOOR, 14)
    fit_gps = lid & span(
        GPS_XC - GPS_POST_OFFSET - 5, GPS_XC + GPS_POST_OFFSET + 5,
        GPS_YC - GPS_Y / 2 - 3, GPS_YC + GPS_Y / 2 + 3, GPS_BAR_TOP, INNER_Z + LID
    )
    fit_screw = base & span(INNER_X - POST - 1, INNER_X + WALL, INNER_Y - POST - 1,
                            INNER_Y + WALL, INNER_Z - M3_HOLE_DEPTH - 2, INNER_Z)
    flip = Pos(0, 0, INNER_Z + LID) * Rot(180, 0, 0)  # outside face down
    BUILD.mkdir(exist_ok=True)
    for name, shape in {
        "base": base, "lid": flip * lid, "gps-bar": parts["gps_bar"],
        "fit-pi": fit_pi, "fit-gps": flip * fit_gps, "fit-screw": fit_screw,
    }.items():
        shape = Pos(0, 0, -shape.bounding_box().min.Z) * shape
        export_stl(shape, str(BUILD / f"{name}.stl"))
        export_step(shape, str(BUILD / f"{name}.step"))
    export_step(Compound([base, lid, *parts.values()]), str(BUILD / "assembly.step"))

    size = Compound([base, lid]).bounding_box().size
    print(f"Case {size.X:.1f} x {size.Y:.1f} x {size.Z:.1f} mm. Exported to {BUILD}")


if __name__ == "__main__":
    main()
