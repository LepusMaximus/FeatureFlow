# SPDX-License-Identifier: LGPL-2.1-or-later
"""Where a robot, or the part in its gripper, runs into something.

Looked at are the links of the arm against each other and against all visible parts around the
robot, and the carried part against both. Not looked at: links next to each other, parts of
the arm that overlap with all axes at zero, the foot against what it stands on, and the gripper
against the part that it takes. Parts may touch.
"""
import time

import FreeCAD as App

from . import robot, simulation
from .catalog import tr
from .solver import clash

available = clash.available
_solids, _count = {}, 0  # {(document, object): [(solid, its number)]}
_meshes, _bodies, _own = {}, {}, {}


def _bare(shape):
    """(the shape without its placement, that placement)."""
    import Part

    out = Part.Shape(shape)
    place = App.Placement(out.Placement)
    out.Placement = App.Placement()
    return out, place


def _key(obj, bare):
    """The same for the same shape of an object, wherever it stands and also where a compound
    is made anew each time. (A shape's hash changes with its place.)
    """
    global _count
    old, new, out = _solids.get((obj.Document.Name, obj.Name), ()), [], []
    for solid in bare.Solids:
        number = next((n for s, n in old if s.isPartner(solid)), None)
        if number is None:
            _count += 1
            number = _count
        new.append((solid, number))
        out.append((number, tuple(round(x, 5) for x in solid.Placement.toMatrix().A)))
    _solids[obj.Document.Name, obj.Name] = new
    return tuple(out)


def _kept(store, key, make, most=300):
    if key not in store:
        if len(store) >= most:
            store.clear()
        store[key] = make()
    return store[key]


def _mesh(key, bare):
    def make():
        points, triangles = bare.copy().tessellate(
            min(max(bare.BoundBox.DiagonalLength / 1000, .01), .1))
        return [tuple(p) for p in points], triangles

    return _kept(_meshes, key, make)


def _body(pieces):
    """One surface for shapes that move together. pieces: [(key, bare shape, place)]"""
    import numpy as np

    points, triangles = [], []
    for key, bare, place in pieces:
        own, corners = _mesh(key, bare)
        move = robot._matrix(place)
        triangles.append(np.array(corners, int).reshape(-1, 3) + sum(map(len, points)))
        points.append(np.array(own, float).reshape(-1, 3) @ move[:3, :3].T + move[:3, 3])
    return clash.Body(np.concatenate(points), np.concatenate(triangles))


class Scene:
    """The robot and what is around it, as surfaces: first the links, then the other parts."""

    def __init__(self, owner):
        import Part

        info, doc = robot.data(owner), owner.Document
        self.owner, self.chain = owner, robot.chain(owner)
        self.foot = robot._matrix(owner.getGlobalPlacement())
        self.names, self.pieces = [], []  # pieces: [(key, bare shape, place)] of each body
        for names in info["links"]:
            pieces = []
            for name in names:
                obj = doc.getObject(name)
                bare, place = _bare(Part.getShape(obj))
                # Seen from the robot's foot, with all axes at zero.
                place = robot._placement(info["zero"][name]).multiply(
                    obj.Placement.inverse()).multiply(place)
                pieces.append((_key(obj, bare), bare, place))
            self.pieces.append(pieces)
            self.names.append(", ".join(doc.getObject(n).Label for n in names))
        self.count, self.loose = len(self.pieces), robot.loose_parts(owner)
        for obj, shape in self.loose:
            bare, place = _bare(shape)
            self.pieces.append([(_key(obj, bare), bare, place)])
            self.names.append(obj.Label)
        self.mark = (getattr(owner, robot.DATA), str(owner.getGlobalPlacement()), tuple(self.names),
                     tuple(key for one in self.pieces for key, _shape, _place in one),
                     tuple(str(one[0][2]) for one in self.pieces[self.count:]))
        self.bodies, self.own = [], None

    def build(self):
        """A generator, because the surfaces of large parts take their time."""
        import itertools

        import numpy as np

        def place_of(one):
            return tuple((key, tuple(round(x, 5) for x in place.toMatrix().A))
                         for key, _shape, place in one)

        for one in self.pieces[len(self.bodies):]:
            self.bodies.append(_kept(_bodies, place_of(one), lambda one=one: _body(one)))
            yield
        self.pairs = clash.Pairs(self.bodies)
        still, own = np.eye(4), []  # pairs of links that can hit each other
        for i, j in itertools.combinations(range(self.count), 2):
            if j - i > 1:
                key = tuple(place_of(self.pieces[k]) for k in (i, j))
                if not _kept(_own, key, lambda i=i, j=j: self.pairs.meet(i, j, still, still)):
                    own.append((i, j))
                yield
        self.own = own

    def built(self):
        return self.own is not None

    def poses(self, axes):
        return self.foot @ clash.poses(self.chain, axes)

    def here(self, shown, taken=()):
        """What the robot hits with its axes there: [(i, j)], and the poses of all bodies.

        taken: numbers of the parts that the program takes. Before it takes any, the part at
        the tool counts as one that will be taken.
        """
        import numpy as np

        ways = self.poses(robot.inner(self.owner, shown)[None])
        ways = np.concatenate([ways, np.broadcast_to(np.eye(4), (len(self.loose), 1, 4, 4))])
        if not taken:
            tip = self.owner.getGlobalPlacement().multiply(robot.tip(self.owner, shown)).Base
            taken = [robot.in_reach({k: s for k, (_o, s) in enumerate(self.loose, self.count)},
                                    tip)]
        watch = self.own + [(i, k) for i in range(1, self.count)
                            for k in range(self.count, len(self.bodies))
                            if i < self.count - 1 or k not in taken]
        return [(i, j) for i, j in watch if clash.boxes_meet(
            self.bodies[i], self.bodies[j], ways[i], ways[j])[0]
            and self.pairs.meet(i, j, ways[i][0], ways[j][0])], ways[:, 0]


class Found:
    """What a program hits: hits [(i, j, moments as bools)], in the order of time."""

    def __init__(self, scene, hits, ways, any_, taken):
        self.scene, self.hits, self.ways, self.any = scene, hits, ways, any_
        self.taken = taken  # numbers of the parts that the gripper takes

    def at(self, moment):
        """[(body, pose)] of what hits something at a moment."""
        parts = sorted({k for i, j, when in self.hits if when[moment] for k in (i, j)})
        return [(self.scene.bodies[k], self.ways[k][moment]) for k in parts]


def _held(times, takes, obj):
    import numpy as np

    out = np.zeros(len(times), bool)
    for one, begin, end, _was, _before in takes:
        if one == obj:
            out |= (times >= begin - 1e-9) & (times < end - 1e-9)
    return out


def _without(found, beside):
    """Takes away the stretches that reach a moment of the others or its neighbour."""
    import numpy as np

    near = beside.copy()
    near[1:] |= beside[:-1]
    near[:-1] |= beside[1:]
    edges = np.flatnonzero(np.diff(np.concatenate([[0], found.astype(int), [0]])))
    out = found.copy()
    for begin, end in zip(edges[::2], edges[1::2]):
        if near[begin:end].any():
            out[begin:end] = False
    return out


def search(scene, plan):
    """A generator: yields the share that is done, and at last a Found."""
    import numpy as np

    for _part in () if scene.built() else scene.build():
        yield 0.
    owner, times = scene.owner, plan["times"]
    takes = robot.carried(owner, plan)
    tool, first = scene.chain.tool, scene.count

    def ways_of(axes, when):
        out = list(scene.poses(axes))
        tips = out[-1] @ tool
        for obj, _shape in scene.loose:
            way = np.broadcast_to(np.eye(4), (len(when), 4, 4))
            own = [t for t in takes if t[0] == obj]
            if own:
                way = np.tile(robot._matrix(own[0][4]), (len(when), 1, 1))
            for _obj, begin, end, was, before in own:
                rest = np.linalg.inv(robot._matrix(was)) @ robot._matrix(before)
                on = when >= begin - 1e-9
                way[on] = tips[on] @ rest
                if end < times[-1]:
                    down = scene.foot @ plan["tips"][robot.moment_of(plan, end)] @ rest
                    way[when >= end - 1e-9] = down
            out.append(way)
        return out

    coarse = ways_of(plan["axes"], times)
    yield 0.
    # More looks where something moves far from one moment to the next.
    many = clash.between(list(zip(scene.bodies, coarse)))
    of = np.append(np.repeat(np.arange(len(many)), many), len(many))
    within = np.concatenate([np.arange(n) / n for n in many] + [[0.]])
    after = np.minimum(of + 1, len(times) - 1)
    axes = plan["axes"][of] + within[:, None] * (plan["axes"][after] - plan["axes"][of])
    when = times[of] + within * (times[after] - times[of])
    fine = ways_of(axes, when)
    yield 0.

    held = {first + k: _held(when, takes, obj) for k, (obj, _s) in enumerate(scene.loose)
            if any(t[0] == obj for t in takes)}
    always, last = np.ones(len(when), bool), first - 1
    watch = [(i, j, always) for i, j in scene.own]
    for k in range(first, len(scene.bodies)):
        for i in range(1, first):
            watch.append((i, k, ~held[k] if k in held and i == last else always))
        if k in held:
            watch.append((0, k, held[k]))
            watch += [(min(k, m), max(k, m), held[k]) for m in range(first, len(scene.bodies))
                      if m != k and m not in held]
            watch += [(k, m, held[k] | held[m]) for m in held if m > k]
    found = {}
    for share, found in clash.search(scene.pairs, fine, watch):
        if found is None:
            yield share
    hits, any_ = [], np.zeros(len(times), bool)
    for (i, j), hit in found.items():
        if i == last and j in held:  # the fingers close around the part
            hit = _without(hit, held[j])
        elif i >= first or j in held and i == 0:
            # Parts that overlap in the model where the gripper takes them up.
            begins = np.zeros(len(when), bool)
            for k in (i, j):
                if k in held:
                    begins |= held[k] & ~np.concatenate([[False], held[k][:-1]])
            hit = _without(hit, begins) if (hit & begins).any() else hit
        if hit.any():
            moments = np.zeros(len(times), bool)
            moments[of[hit]] = True
            hits.append((i, j, moments))
            any_ |= moments
    hits.sort(key=lambda h: int(h[2].argmax()))
    yield Found(scene, hits, coarse, any_, list(held))


def problems(found, plan):
    """{number of a step: text} of the first hit in each step."""
    import numpy as np

    out = {}
    steps = robot.steps(found.scene.owner)
    for i, j, moments in found.hits:
        for k in np.flatnonzero(moments):
            number = int(plan["step"][k])
            if number not in out or k < out[number][0]:
                step = steps[number]
                text = tr("{}, {}: “{}” hits “{}”.").format(
                    step.get("name") or tr(robot.KINDS[step["kind"]]),
                    simulation.text(round(float(plan["times"][k]), 2), "s"),
                    found.scene.names[i], found.scene.names[j])
                out[number] = k, text
    return {n: text for n, (_k, text) in sorted(out.items())}


def told(scene, hits):
    """One line for what the robot hits where it is now."""
    lines = [tr("“{}” hits “{}”.").format(scene.names[i], scene.names[j]) for i, j in hits]
    return "\n".join(lines[:3])


class Watcher:
    """Keeps the surfaces and the answer for the program up to date, a little at a time."""

    def __init__(self):
        self.scene = self.found = self.share = None
        self._work = self._for = None
        self._next = 0.

    def forget(self):
        self.__init__()

    def look(self, owner, again=False):
        """The scene now. Going through the document again is put off if that takes long."""
        now = time.monotonic()
        if self.scene is None or self.scene.owner != owner or again or now >= self._next:
            new = Scene(owner)
            took = time.monotonic() - now
            self._next = time.monotonic() + max(.5, 30 * took)
            if self.scene is None or self.scene.owner != owner or self.scene.mark != new.mark:
                self.scene = new
        return self.scene

    def begin(self, owner, plan):
        """Starts anew if the program or something around the robot has changed."""
        scene = self.look(owner)
        if plan is None or self._for is None or self._for[0] is not plan or (
                self._for[1] is not scene):
            self._for = plan, scene
            self.found, self.share = None, None
            self._work = search(scene, plan) if plan is not None else (
                None if scene.built() else scene.build())

    def busy(self):
        return self._work is not None

    def work(self, budget=.02):
        """Goes on for so many seconds. True when the answer is there."""
        until = time.monotonic() + budget
        while self._work is not None:
            try:
                out = next(self._work)
            except StopIteration:  # without a program there are only the surfaces
                self._work = None
                return True
            except Exception:  # a broken shape; not again and again
                self._work = None
                raise
            if isinstance(out, Found):
                self.found, self._work = out, None
                return True
            self.share = out or 0.
            if time.monotonic() > until:
                break
        return False
