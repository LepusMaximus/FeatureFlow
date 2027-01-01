# SPDX-License-Identifier: LGPL-2.1-or-later
"""A run of robots that work together at an indexing table, or of one with a camera of its own."""
import os

from PySide import QtCore, QtGui

from . import (cell, cellhand, cellparts, cellplan, cellvision, robot, robotcamera, robotclash,
               tableview)
from .catalog import tr
from .solver import clash, sequence
from .solver.line import HAND, Line, Member, stop_of


def needed(owner):
    """Whether the sequence has to do with a table or with the camera on the robot."""
    return any(s["kind"] == "photo" and s["camera"] == HAND or s["kind"] in ("pick", "place") and (
        stop_of(s["at"])) for s in cell.steps(owner))


class View:
    """What of a run belongs to one robot, as the log wants it."""

    def __init__(self, run, owner, member):
        self.owner, self.cell, self.record = owner, member, member.record_


class LineRun(cell.Run):
    MEMBER, LINE, MOVERS = Member, Line, tableview.Movers

    def __init__(self, owner, rounds):
        import numpy as np

        self.owner, self.numbers = owner, cell.numbers(owner)
        self.owners = cell.crew(owner)
        self.before = {o: robot.joints(o) for o in self.owners}
        self.s, own = self._gather()
        self.steps = cell.steps(owner)
        members = []
        for n, (one, layout) in enumerate(own):
            steps = cell.steps(one)
            help_ = cellhand.Help(one, dict(layout, cameras=dict(layout["cameras"])), steps)
            members.append(self.MEMBER(
                n, one.Label, robot.chain(one), robot._matrix(one.getGlobalPlacement()),
                robot.inner(one, robot.data(one)["home"]), layout, steps, rounds, help_))
        used = {w[0] for m in members for w in (stop_of(s.get("at")) for s in m.steps) if w}
        self.s["tables"] = {n: v for n, v in self.s["tables"].items() if n in used}
        self.line = self._line(members)
        self.cell, self.help = self.line.members[0], self.line.members[0].help
        self.cameras, self.eyes = self.s["cameras"], {}
        self.back = {n: np.linalg.inv(b["frame"]) for n, b in self.s["belts"].items()}
        doc = owner.Document
        self.hidden = [*dict.fromkeys(o for one in self.owners for o in cell.hidden(one, self.s))]
        moving = [doc.getObject(n) for n in self._moving()]
        self.movers = self.MOVERS(moving)
        self.hidden += moving
        self.copies = cell.copies(owner, self.s)
        self.photos = []
        self.record = self.error = self.at = None
        self._random = np.random.default_rng(self.numbers["seed"])
        self._work, self._seen = self.line.run(), None

    def _line(self, members):
        return self.LINE(members, self.s["tables"])

    def _moving(self):
        """Names of what moves by itself, and is therefore drawn while it is hidden."""
        return list(self.s["tables"])

    @staticmethod
    def _comes(belt):
        """What comes on a belt."""
        return [belt["thing"]] if belt["thing"] else []

    def _gather(self):
        """(all together, [(robot, its own view of it)])"""
        found, wrong, steps = [], {}, {o: cell.steps(o) for o in self.owners}
        for one in self.owners:
            s, bad = cellplan.measure(one)
            found.append((one, s))
            wrong[one] = bad
        s = found[0][1]
        for name in s["belts"]:
            one = next((o for o in self.owners if any(
                st["kind"] == "belt" and st["belt"] == name for st in steps[o])), self.owner)
            s["belts"][name] = dict(found)[one]["belts"][name]
            for other in self.owners:
                if name in wrong[one]:
                    wrong[other][name] = wrong[one][name]
                elif other != one:
                    wrong[other].pop(name, None)
        on = {n for b in s["belts"].values() for n in self._comes(b)}
        for _one, other in found[1:]:
            for key in ("things", "frames", "forms"):
                s[key].update(other[key])
        lie = {n: p for _o, other in found for n, p in other["still"] if n not in on}
        s["still"] = sorted(lie.items(), key=lambda e: e[1][2, 3])
        out = []
        for one, own in found:
            bad = cell.faults(one, steps[one], wrong[one], dict(own, belts=s["belts"]))
            if bad:
                if one == self.owner:
                    self.bad = min(bad)
                raise robot.Unfit((f"{one.Label}, " if one != self.owner else "") + tr(
                    "step {}: {}").format(min(bad) + 1, bad[min(bad)]))
            hand = cellplan.gripper(one)
            grips = {}
            for name, form in s["forms"].items():
                if hand not in form.grips:
                    form.grips[hand] = form.grip(*hand)
                grips[name] = form.grips[hand]
            used = {st["camera"] for st in steps[one] if st["kind"] == "photo"} - {HAND}
            cameras = {n: cellplan._camera(one.Document.getObject(n), s) for n in sorted(used)}
            out.append((one, dict(s, grips=grips, cameras=cameras, **cell.numbers(one))))
        s["cameras"] = {n: c for _o, layout in out for n, c in layout["cameras"].items()}
        return s, out

    def share(self):
        return self.line.share()

    def owner_of(self, member):
        return self.owners[member.number]

    # --- in the 3D view -------------------------------------------------------------------------
    def show(self, view, t):
        view.stage({}, self.hidden)
        doc = self.owner.Document
        self.copies.show(doc, self.cell.scene(t))
        self.movers.show(doc, self.places(t))
        for member in self.line.members[1:]:
            one = self.owner_of(member)
            robot.put(one, robot.shown(one, member.arm.at(t)[0]))

    def places(self, t):
        """{name of a table: poses of what it consists of}"""
        out = {}
        for name, table in self.line.tables.items():
            base = table.found["frame"] @ sequence.flat(0, 0, -self._top(name), 0)
            out[name] = [base, base @ sequence.flat(0, 0, 0, table.angle(t))] + [
                table.seat(n, t) @ sequence.flat(0, 0, -self._seat(name), 0)
                for n in range(table.many)]
        return out

    def _sizes(self, name):
        return cellparts.sizes(self.owner.Document.getObject(name))

    def _top(self, name):
        s = self._sizes(name)
        return s["height"] + s["seat"]

    def _seat(self, name):
        return self._sizes(name)["seat"]

    def rest(self, view):
        self.movers.hide()
        super().rest(view)
        for one in self.owners[1:]:
            robot.put(one, self.before[one])

    # --- working it out ----------------------------------------------------------------------------
    def work(self, view):
        try:
            moment = self._work.send(self._seen)
        except StopIteration:
            for member in self.line.members:
                member.record_ = member.record()
            self.record = self.cell.record_
            return True
        except sequence.Fault as fault:
            member = self.line.failed
            one = self.owner_of(member)
            text = tr("step {}: {}").format(member.now + 1, cell.explain(one, fault))
            self.at = member.now if member is self.cell else None
            self.error = text[:1].upper() + text[1:] if member is self.cell else f"{one.Label}, {text}"
            return True
        self._seen = self._answer(view, moment)
        return False

    def _answer(self, view, moment):
        """What the robots wait for."""
        return self._take(view, *moment)

    def _key(self, member, camera):
        """What a photo is filed under: each robot has a camera of its own."""
        return camera if camera != HAND or member is self.cell else f"{HAND}:{member.number}"

    def _take(self, view, member, camera, time, item, height):
        owner, found = self.owner_of(member), member.layout["cameras"][camera]
        before = robot.joints(owner)
        self.show(view, time)
        robot.put(owner, robot.shown(owner, member.arm.at(time)[0]))
        try:
            image = robotcamera.look(owner.Document, found["eye"], found)
        finally:
            robot.put(owner, before)
            self.rest(view)
        if image is None:
            raise RuntimeError("no picture")
        thing = member.items[item]
        known = cellvision.known(cellvision.gray(image, member.layout["noise"], self._random), found,
                                 height, thing.size, thing.form)
        last, _new, lost = cellvision.work(known, cell.vision(owner, camera, member.layout))[-1]
        seen = None if lost else last.get("found")
        key, moment = self._key(member, camera), (camera, time, item, height)
        drawn = None if seen is None else last.get("drawn", last.get("corners")) / found["size"]
        cross = None if seen is None else cellvision._cross(known, seen) / found["size"]
        small, drawn, cross = framed(image, drawn, cross)
        self.photos.append({"camera": key, "time": time, "item": item, "image": small,
                            "moment": moment, "corners": drawn, "dots": "drawn" in last,
                            "cross": cross, "place": seen})
        if camera == HAND:
            self.eyes[key, time] = found
        if seen is None and member is self.cell:
            self.lost = moment, cellvision.why(lost)
        elif seen is None:
            self.lost = None, cellvision.why(lost)
        return seen

    def eye(self, camera, time):
        return self.eyes[camera, time] if camera == HAND else self.cameras[camera]

    def shown(self):
        return [*dict.fromkeys(p["camera"] for p in self.photos)]

    def title(self, camera, _photo):
        name, _mark, number = camera.partition(":")
        return cell.label(self.owner, name) + (f" – {self.owners[int(number)].Label}" if number else "")

    def log(self, folder):
        """Robots that work together have a folder each."""
        os.makedirs(folder, exist_ok=True)
        for member in self.line.members:
            one = self.owner_of(member)
            safe = "".join(c if c.isalnum() or c in " -_." else "_" for c in one.Label)
            cell.write_log(View(self, one, member), folder if len(self.owners) == 1 else (
                os.path.join(folder, safe)))
        return folder

    # --- collisions -----------------------------------------------------------------------------------
    def clashes(self, gap=.05):
        """Like that of one robot, and also whether two of them hit each other."""
        import itertools

        import numpy as np

        scenes = []
        for one in self.owners:
            scene = robotclash.Scene(one)
            for _part in scene.build():
                yield 0.
            scenes.append(scene)
        doc, one_ = self.owner.Document, np.eye(4)
        away = {o.Name for o in self.hidden} | cellplan.links_of(doc) | {o.Name for o in self.owners}
        bodies, names, starts = [], [], []
        for scene in scenes:
            starts.append(len(bodies))
            bodies += scene.bodies[:scene.count]
            names += scene.names[:scene.count] if len(scenes) == 1 else [
                f"{scene.owner.Label}: {n}" for n in scene.names[:scene.count]]
        still = []

        def stand(key, shape, place, name):
            still.append(len(bodies))
            bodies.append(robotclash._body([(key, shape, place)]))
            names.append(name)

        for obj, shape in scenes[0].loose:
            if obj.Name in away or any(p.Name in away for p in obj.OutList):
                continue
            bare, place = robotclash._bare(shape)
            key, solids = robotclash._key(obj, bare), bare.Solids
            for n, solid in enumerate(solids if len(solids) < 30 else [bare]):
                stand((key, n), solid, place, obj.Label)
        for name in self._moving():
            obj = doc.getObject(name)
            kind, sizes = cellparts.data(obj)["kind"], cellparts.sizes(obj)
            for n, (shape, _color) in enumerate(cellparts._MAKE[kind](sizes)):
                bare, place = robotclash._bare(shape)
                stand((kind, n, str(sorted(sizes.items()))), bare,
                      obj.getGlobalPlacement().multiply(place), obj.Label)
        base, loose = {}, {}
        for key in self.s["things"]:
            obj = doc.getObject(key)
            bare, place = robotclash._bare(cellplan.world(obj))
            loose[key] = len(bodies)
            bodies.append(robotclash._body([(robotclash._key(obj, bare), bare, place)]))
            names.append(obj.Label)
            base[key] = np.linalg.inv(self.s["frames"][key])
        pairs, hits = clash.Pairs(bodies), {}
        mids, halves = np.array([b.middle for b in bodies]), np.array([b.half for b in bodies])
        times = np.arange(0, self.line.end, gap)
        for number, t in enumerate(times):
            ways = [scene.poses(m.arm.at(t))[:, 0] for scene, m in zip(scenes, self.line.members)]
            now, watch = self.cell.scene(t), []
            held = [(m.held(t) or (None,))[0] for m in self.line.members]
            for k, (scene, begin) in enumerate(zip(scenes, starts)):
                arm = range(1, scene.count)
                watch += [(begin + i, n, ways[k][i], one_) for i in arm for n in still]
                watch += [(begin + i, begin + j, ways[k][i], ways[k][j]) for i, j in scene.own]
                for key, n in loose.items():
                    for which, place in now[key].items():
                        at = place @ base[key]
                        watch += [(begin + i, n, ways[k][i], at) for i in arm
                                  if which != held[k] or i < scene.count - 1]
                        if which == held[k]:
                            watch += [(n_, n, one_, at) for n_ in still]
                            watch.append((begin, n, ways[k][0], at))
            for k, l in itertools.combinations(range(len(scenes)), 2):
                watch += [(starts[k] + i, starts[l] + j, ways[k][i], ways[l][j])
                          for i in range(scenes[k].count) for j in range(scenes[l].count) if i or j]
            # First only the boxes along the axes, all at once: most things are far apart.
            one, two = (np.array([w[k] for w in watch]) for k in (0, 1))
            first, second = (np.array([w[k] for w in watch]) for k in (2, 3))
            near = (np.abs(_mid(first, mids[one]) - _mid(second, mids[two])) <= np.einsum(
                "nij,nj->ni", np.abs(first[:, :3, :3]), halves[one]) + np.einsum(
                    "nij,nj->ni", np.abs(second[:, :3, :3]), halves[two])).all(1)
            for i, j, a, b in (watch[k] for k in np.flatnonzero(near)):
                if (names[i], names[j]) not in hits and clash.boxes_meet(
                        bodies[i], bodies[j], a[None], b[None])[0] and pairs.meet(i, j, a, b):
                    hits[names[i], names[j]] = float(t), names[i], names[j], [
                        (bodies[i], a), (bodies[j], b)]
            yield number / len(times)
        self.hits = sorted(hits.values(), key=lambda h: h[0])

def _mid(poses, points):
    import numpy as np

    return np.einsum("nij,nj->ni", poses[:, :3, :3], points) + poses[:, :3, 3]


def framed(image, *points):
    """A small picture in the shape of those of the fixed cameras; points from 0 to 1 go along."""
    small = image.scaledToWidth(640, QtCore.Qt.SmoothTransformation)
    wide, high = cellplan.PIXELS
    room = round(small.width() * high / wide)
    if abs(room - small.height()) < 3:
        return (small, *points)
    if small.height() > room:
        small = image.scaledToHeight(room, QtCore.Qt.SmoothTransformation)
    out = QtGui.QImage(640, room, QtGui.QImage.Format_RGB32)
    out.fill(QtGui.QColor(40, 44, 52))
    x, y = (640 - small.width()) / 2, (room - small.height()) / 2
    painter = QtGui.QPainter(out)
    painter.drawImage(QtCore.QPointF(x, y), small)
    painter.end()
    return (out, *(p if p is None else (p * [small.width(), small.height()] + [x, y]) / [640, room]
                   for p in points))
