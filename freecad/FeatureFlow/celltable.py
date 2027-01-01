# SPDX-License-Identifier: LGPL-2.1-or-later
"""The indexing table: its shape, its stops, and where things lie on it.

It stands with its middle over the origin and has its first stop in X; the stops count against the
clock, seen from above.
"""
import math

import FreeCAD as App

from . import cellparts, robot
from .cellparts import DARK, FRAME, LIGHT, STEEL, TRAY, YELLOW

V = App.Vector


# --- shapes ----------------------------------------------------------------------------------------

def disc(r, high, z, x=0., y=0.):
    import Part

    return Part.makeCylinder(r, high, V(x, y, z))


def ring(s):
    """How far the places are from the middle of a table."""
    return s["diameter"] / 2 - s["nest"] / 2 - 10


def bodies(s):
    """(what stands, what turns with the plate, one place, from the middle of its lower side)"""
    r, high, seat = s["diameter"] / 2, s["height"], s["seat"]
    foot = min(20., high / 4)
    stands = [(disc(.72 * r, foot, 0), FRAME), (disc(.4 * r, high - 16 - foot, foot), DARK)]
    turns = [(disc(r, 16, high - 16), LIGHT), (disc(.17 * r, 12, high), STEEL),
             (disc(min(8., .04 * r), 3, high, .55 * r), YELLOW)]  # the last one shows that it turns
    nest = [(disc(s["nest"] / 2, 8, seat - 8), TRAY), (disc(.25 * s["nest"], seat - 8, 0), STEEL)]
    return stands, turns, nest


def whole(s):
    stands, turns, nest = bodies(s)
    out = stands + turns
    for k in range(round(s["stops"])):
        place = App.Placement(V(0, 0, s["height"]), App.Rotation(V(0, 0, 1), stop_angle(
            s, k + 1))).multiply(App.Placement(V(ring(s), 0, 0), App.Rotation()))
        for shape, color in nest:
            shape = shape.copy()
            shape.Placement = place.multiply(shape.Placement)
            out.append((shape, color))
    return out


# --- stops -------------------------------------------------------------------------------------------

def pitches(s):
    """How many places the table goes on with each step; None if it would stop between two."""
    many = s["feed"] * round(s["stops"]) / 360
    whole_ = round(many)
    return whole_ if whole_ and abs(many - whole_) < .02 and whole_ % round(s["stops"]) else None


def stop_angle(s, stop):
    return 360. * (stop - 1) / round(s["stops"])


def stop_place(table, stop, height=None):
    """Where a stop is in the document, X out of the table. height: above the table's foot,
    or the one on which things lie."""
    s = cellparts.sizes(table)
    a = math.radians(stop_angle(s, stop))
    high = s["height"] + s["seat"] if height is None else height
    return table.getGlobalPlacement().multiply(App.Placement(
        V(ring(s) * math.cos(a), ring(s) * math.sin(a), high),
        App.Rotation(V(0, 0, 1), math.degrees(a))))


def data(obj):
    """A table as a run wants it, see solver/line.py."""
    s = cellparts.sizes(obj)
    frame = robot._matrix(obj.getGlobalPlacement().multiply(App.Placement(
        V(0, 0, s["height"] + s["seat"]), App.Rotation())))
    return {"frame": frame, "many": round(s["stops"]), "ring": ring(s), "steps": pitches(s) or 1,
            "time": s["time"]}


def change(obj, sizes, place=None):
    cellparts._keep(obj, "table", sizes)
    if place is not None:
        obj.Placement = place
