# SPDX-License-Identifier: LGPL-2.1-or-later
"""Simple robot arms to begin with: their axes and their bodies, all axes at zero.

They have the usual proportions, but copy no maker's robot.
"""
import math

import FreeCAD as App
import Part

from .catalog import N

V = App.Vector
X, Y, Z = V(1, 0, 0), V(0, 1, 0), V(0, 0, 1)
WHITE, BLUE, DARK = (.88, .90, .93), (.18, .49, .88), (.27, .30, .35)
# name, value in mm, lowest, highest
SIZES = {
    "scara": [("arm1", N("First arm"), 300, 60, 2000), ("arm2", N("Second arm"), 250, 60, 2000),
              ("stroke", N("Stroke"), 200, 10, 1500), ("height", N("Height"), 300, 80, 3000),
              ("grip", N("Gripper length"), 100, 0, 1000),
             ("open", N("Room between the fingers"), 25, 2, 500)],
    "five": [("height", N("Height of the shoulder"), 350, 80, 3000),
             ("upper", N("Upper arm"), 350, 60, 3000), ("fore", N("Forearm"), 330, 60, 3000),
             ("wrist", N("Wrist to flange"), 90, 30, 1000),
             ("grip", N("Gripper length"), 120, 0, 1000),
             ("open", N("Room between the fingers"), 25, 2, 500)],
    "six": [("height", N("Height of the shoulder"), 400, 80, 3000),
            ("offset", N("Shoulder offset"), 50, 0, 1000),
            ("upper", N("Upper arm"), 420, 60, 3000), ("elbow", N("Elbow offset"), 35, 0, 500),
            ("fore", N("Forearm"), 400, 60, 3000), ("wrist", N("Wrist to flange"), 90, 30, 1000),
            ("grip", N("Gripper length"), 120, 0, 1000),
             ("open", N("Room between the fingers"), 25, 2, 500)],
}
NAMES = {"scara": N("SCARA"), "five": N("5 Axes"), "six": N("6 Axes")}


def usual(kind):
    return {key: float(value) for key, _title, value, _low, _high in SIZES[kind]}


def _axis(turn, point, way, low, high, speed):
    return {"turn": turn, "point": list(point), "way": list(way), "low": low, "high": high,
            "speed": speed}


def _drum(at, way, radius, length):
    """A cylinder with its middle at the place and slightly broken edges."""
    way = V(way).normalize()
    body = Part.makeCylinder(radius, length, at - way * (length / 2), way)
    return body.makeChamfer(min(radius, length) * .08, [
        e for e in body.Edges if e.Curve.TypeId == "Part::GeomCircle"])


def _limb(one, two, r1, r2, way, thick):
    """A flat arm around two axes, both along way."""
    way = V(way).normalize()
    along = two - one
    length = along.Length
    along = along / length
    side = way.cross(along)
    tilt = math.asin(max(-1., min(1., (r1 - r2) / length)))
    lift = -way * (thick / 2)

    def at(center, radius, angle):
        return center + (along * math.cos(angle) + side * math.sin(angle)) * radius + lift

    corner = math.pi / 2 - tilt
    a, b = at(one, r1, corner), at(two, r2, corner)
    c, d = at(two, r2, -corner), at(one, r1, -corner)
    wire = Part.Wire([Part.LineSegment(a, b).toShape(),
                      Part.Arc(b, at(two, r2, 0), c).toShape(), Part.LineSegment(c, d).toShape(),
                      Part.Arc(d, at(one, r1, math.pi), a).toShape()])
    body = Part.Face(wire).extrude(way * thick)
    try:
        return body.makeFillet(thick * .1, [e for e in body.Edges if abs(
            e.tangentAt(e.FirstParameter).dot(way)) < .1])
    except Part.OCCError:
        return body


def _gripper(at, way, side, length, size, room):
    """A flange with two fingers that end at the given length and stand apart by the room."""
    out = [(_drum(at + way * size * .1, way, size * .42, size * .2), DARK)]
    if length < size * .8:
        return out
    turn = App.Rotation(side, way.cross(side) * -1, way, "ZXY")
    place = App.Placement(at, turn)

    def block(x, y, z, a, b, c):
        body = Part.makeBox(a, b, c, V(x - a / 2, y - b / 2, z))
        body.Placement = place.multiply(body.Placement)
        return body

    palm = size * .2
    out.append((block(0, 0, palm, max(size * .9, room + size * .28), size * .45, length * .35), WHITE))
    for way_ in (-1, 1):
        out.append((block(way_ * (room / 2 + size * .07), 0, palm + length * .35, size * .14, size * .3,
                          length * .65 - palm), DARK))
    return out


def _suction(at, way, side, length, size):
    """A plate with four suction cups whose lips end at the given length; size: its long side."""
    wide, cup = .42 * size, .09 * size
    out = [(_drum(at + way * 6, way, .2 * size, 12), DARK)]
    place = App.Placement(at, App.Rotation(way.cross(side) * -1, side, way, "ZXY"))
    thick, lips = 10., min(22., .5 * length)
    deep = length - lips - thick
    parts = [(Part.makeCylinder(.1 * size, deep, V(0, 0, 0)), WHITE),
             (Part.makeBox(size, wide, thick, V(-size / 2, -wide / 2, deep)), WHITE)]
    for x in (-1, 1):
        for y in (-1, 1):
            spot = V(x * (size / 2 - 1.2 * cup), y * (wide / 2 - 1.2 * cup), deep + thick)
            parts.append((Part.makeCylinder(.4 * cup, .4 * lips, spot), DARK))
            parts.append((Part.makeCone(.4 * cup, cup, .6 * lips, spot + V(0, 0, .4 * lips)),
                          BLUE))
    for shape, color in parts:
        shape.Placement = place.multiply(shape.Placement)
        out.append((shape, color))
    return out


def make(kind, sizes):
    """(axes, flange as Placement, tool length, home position, bodies per link)

    sizes may also have "cups": the length of a suction gripper, for a SCARA.

    bodies: for each link, the foot first, a list of (shape, color).
    """
    s = dict(usual(kind), **sizes)
    return {"scara": _scara, "five": _arm, "six": _arm}[kind](kind, s)


def _scara(_kind, s):
    a1, a2, h, stroke = s["arm1"], s["arm2"], s["height"], s["stroke"]
    k = max(.35, min((a1 + a2) / 550, 3))
    r, t = 70 * k, 62 * k
    one, two = V(a1, 0, 0), V(a1 + a2, 0, 0)
    low = h - 20 * k  # the flange with the spindle all the way up
    axes = [_axis(True, V(0, 0, h), Z, -130., 130., 400.),
            _axis(True, V(a1, 0, h), Z, -145., 145., 600.),
            _axis(False, V(a1 + a2, 0, h), -Z, 0., stroke, 1000.),
            _axis(True, V(a1 + a2, 0, h), Z, -360., 360., 1500.)]
    foot = [(Part.makeBox(2.6 * r, 2.6 * r, 14 * k, V(-1.3 * r, -1.3 * r, 0)), DARK),
            (Part.makeCylinder(r, h - 14 * k, V(0, 0, 14 * k)), WHITE)]
    first = [(_limb(V(0, 0, h + t / 2), one + V(0, 0, h + t / 2), r, .85 * r, Z, t), BLUE)]
    level = V(0, 0, h + 1.5 * t + 1)
    second = [(_limb(one + level, two + level, .82 * r, .62 * r, Z, t), WHITE),
              (_limb(one + level + V(.1 * a2, 0, .9 * t), one + level + V(.62 * a2, 0, .9 * t),
                     .6 * r, .5 * r, Z, .8 * t), DARK)]
    top = h + 2 * t + stroke + 25 * k
    spindle = [(Part.makeCylinder(11 * k, top - low, two + V(0, 0, low)), DARK),
               (Part.makeCylinder(16 * k, 14 * k, two + V(0, 0, top)), BLUE)]
    flange = App.Placement(two + V(0, 0, low), App.Rotation(X, 180))
    return (axes, flange, s["grip"], [-35., 70., .2 * stroke, -35.],
            [foot, first, second, spindle,
             _suction(two + V(0, 0, low), -Z, Y, s["grip"], s["cups"]) if s.get("cups") else
             _gripper(two + V(0, 0, low), -Z, Y, s["grip"], 60 * k, s["open"])])


def _arm(kind, s):
    six = kind == "six"
    h, up, fore, wrist = s["height"], s["upper"], s["fore"], s["wrist"]
    off, lift = (s["offset"], s["elbow"]) if six else (0., 0.)
    k = max(.35, min((up + fore) / 820, 4))
    shoulder, elbow = V(off, 0, h), V(off, 0, h + up)
    middle = V(off, 0, h + up + lift)  # of the forearm
    hand = middle + X * fore
    end = hand + X * wrist
    r = 72 * k
    axes = [_axis(True, V(), Z, -170., 170., 200.), _axis(True, shoulder, Y, -95., 135., 180.),
            _axis(True, elbow, Y, -200., 75., 220.)]
    if six:
        axes.append(_axis(True, middle, X, -185., 185., 380.))
    axes += [_axis(True, hand, Y, -125., 125., 380.), _axis(True, hand, X, -350., 350., 560.)]
    foot = [(_drum(V(0, 0, 10 * k), Z, 1.55 * r, 20 * k), DARK),
            (Part.makeCone(1.3 * r, 1.08 * r, .42 * h, V(0, 0, 20 * k)), WHITE)]
    low = .42 * h + 20 * k
    turret = [(Part.makeCylinder(1.12 * r, max(h - low - .55 * r, 10 * k), V(0, 0, low)), BLUE),
              (_limb(V(0, 0, h - .1 * r), shoulder + V(.01, 0, 0), 1.0 * r, .9 * r, Y, 1.9 * r)
               if off > 1 else _drum(shoulder, Y, .95 * r, 1.9 * r), BLUE)]
    side = V(0, 1.28 * r, 0)  # the upper arm runs beside the turret and the elbow
    upper = [(_limb(shoulder + side, elbow + side, .92 * r, .74 * r, Y, .62 * r), WHITE),
             (_drum(shoulder + side * 1.3, Y, .55 * r, .3 * r), DARK),
             (_drum(elbow + side * 1.3, Y, .45 * r, .3 * r), DARK)]
    knee = [(_drum(elbow, Y, .74 * r, 1.9 * r), BLUE)]
    if lift > 1:
        knee.append((_limb(elbow, middle, .74 * r, .66 * r, Y, 1.3 * r), BLUE))
    reach = max(fore - 1.0 * r, .2 * fore)
    tube = (Part.makeCone(.62 * r, .44 * r, reach, middle + X * .2 * r, X), WHITE)
    fork = (_limb(middle + X * (reach + .1 * r), hand, .46 * r, .42 * r, Y, .72 * r), WHITE)
    wrist_ = [(_drum(hand, Y, .4 * r, .96 * r), BLUE),
              (Part.makeCylinder(.33 * r, max(wrist - 4 * k, 5), hand, X), BLUE)]
    tool = _gripper(end, X, Y, s["grip"], .85 * r, s["open"])
    # Z out of the flange; with the hand bent down, X points away from the robot.
    flange = App.Placement(end, App.Rotation(Z, -Y, X, "ZXY"))
    if six:
        return (axes, flange, s["grip"], [0., 0., 0., 0., 90., 0.],
                [foot, turret, upper, knee, [tube, fork], wrist_, tool])
    return (axes, flange, s["grip"], [0., 0., 0., 90., 0.],
            [foot, turret, upper, knee + [tube, fork], wrist_, tool])
