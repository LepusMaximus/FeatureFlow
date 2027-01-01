# SPDX-License-Identifier: LGPL-2.1-or-later
"""Several robots that work at indexing tables, each through its own list of steps.

Each runs a sequence of its own (sequence.Cell), but with things, belts and tables in common. A
table goes on by its feed as soon as all is done that it stands for: the places where robots put
things are full, and those where robots take things are empty. Nothing here knows the document;
units are mm, rad and s.

layout has, beside what sequence.Cell wants: tables {name: frame (its middle, at the height on
which things lie, X to the first stop), many (places), ring (their distance from the middle),
steps (places it goes on with each step), time}.
"""
import itertools
import math

import numpy as np

from . import sequence
from .sequence import Fault, flat, spot

HAND = "hand"  # the camera on the robot, where others have the name of an object


def stop_of(at):
    """(table, stop) of a place such as “Table#3”, or None."""
    name, mark, stop = (at or "").partition("#")
    return (name, int(stop)) if mark and stop.isdigit() else None


def span(step, table):
    """The stops that a step serves: the first and, with a long feed, those after it."""
    _name, first = stop_of(step["at"])
    many = step.get("span") or abs(table["steps"])
    return [(first - 1 + k) % table["many"] + 1 for k in range(min(many, table["many"]))]


class Table:
    def __init__(self, found):
        self.found, self.many = found, found["many"]
        self.turns = []  # when it began to turn
        self.nests = [None] * self.many  # (number of the thing, its place there)
        self.still = self.busy = 0.  # since when it stands; until when somebody is at work at it
        self.idle = 0  # turns since a thing came or went

    def angle(self, t):
        """How far it has turned."""
        f = self.found
        out = 0.
        for start in self.turns:
            share = min(max((t - start) / f["time"], 0.), 1.)
            out += share - math.sin(2 * math.pi * share) / (2 * math.pi)
        return out * f["steps"] * 2 * math.pi / self.many

    def seat(self, nest, t):
        """The pose of a place, wherever it is now."""
        return self.found["frame"] @ flat(0, 0, 0, self.angle(t) + 2 * math.pi * nest / self.many
                                          ) @ flat(self.found["ring"], 0, 0, 0)

    def nest(self, stop):
        """Which place is at a stop now."""
        return (stop - 1 - len(self.turns) * self.found["steps"]) % self.many

    def at(self, stop):
        return self.nests[self.nest(stop)]

    def place(self, stop):
        """Where things lie at a stop, X out of the table."""
        return self.found["frame"] @ flat(0, 0, 0, 2 * math.pi * (stop - 1) / self.many) @ flat(
            self.found["ring"], 0, 0, 0)


class Member(sequence.Cell):
    """One robot with its steps."""

    def __init__(self, number, name, chain, foot, home, layout, steps, rounds, help_):
        self.number, self.name, self.line = number, name, None
        self.skipped = self.at_table = False
        super().__init__(chain, foot, home, layout, steps, rounds, help_)
        self.puts, self.takes = {}, {}  # {table: stops}
        for step in steps:
            where = stop_of(step.get("at")) if step["kind"] in ("pick", "place") else None
            if where:
                found = self.takes if step["kind"] == "pick" else self.puts
                found.setdefault(where[0], set()).update(span(step, layout["tables"][where[0]]))

    def join(self, line):
        """From now on the same things, belts and tables as the others."""
        first = line.members[0] if line.members else self
        self.line = line
        for key in ("items", "belts", "still", "queue", "random", "events"):
            setattr(self, key, getattr(first, key))

    def endless(self):
        """Whoever only takes things from tables goes on as long as some come."""
        return bool(self.takes) and not self.puts

    # --- where things are ---------------------------------------------------------------------
    def pose(self, i, t):
        _since, kind, ref, place, _way = self.items[i].at(t)
        if kind == "table":
            return self.line.tables[ref[0]].seat(ref[1], t) @ place
        if kind == "tool":
            return self.line.members[ref].tip(t) @ place
        return super().pose(i, t)

    def held(self, t):
        for i, item in enumerate(self.items):
            entry = item.at(t)
            if entry[1] == "tool" and entry[2] == self.number:
                return i, entry[3]
        return None

    def belt_at(self, point):
        return None if self.at_table else super().belt_at(point)

    def _travel(self, carried):
        return max([super()._travel(carried)] + [
            float(t["frame"][2, 3]) + carried for t in self.layout["tables"].values()])

    # --- what it does ----------------------------------------------------------------------------
    def _cameras(self):
        return super()._cameras() - {HAND}

    def _photo(self, step):
        if step["camera"] == HAND:
            joints, camera = self.help.hand(self.now, step)
            if joints is None:
                raise Fault("hand", None)
            self.arm.go([{"kind": "ptp", "joints": joints, "speed": self.layout["ptp"],
                          "blend": 0.}], None)
            self.layout["cameras"][HAND] = camera
        yield from super()._photo(step)

    def _pick(self, step):
        super()._pick(step)
        item = self.items[self.held_[0]]
        time, _tool, _none, grip, _way = item.lies[-1]
        item.lies[-1] = time, "tool", self.number, grip, None

    def _handle(self, step):
        """Picks or places. What needs a table waits until that has the right place ready."""
        kind, where = step["kind"], stop_of(step["at"])
        if kind == "pick":
            self.skipped = False
        elif self.held_ is None and self.skipped:
            return  # there was nothing to take
        if where is None:
            return getattr(self, "_" + kind)(step)
        name, table = where[0], self.line.tables[where[0]]
        stop = yield "table", kind, name, span(step, table.found)
        if stop is None:
            self.skipped = True
            return
        self.arm.hold(table.still)
        nest, place = table.nest(stop), table.place(stop)
        before = self.arm.time
        if kind == "pick":
            place = place @ table.nests[nest][1]
        x, y, angle = spot(place)
        bare = dict(step, at="", nx=1, ny=1, point=[x, y, float(place[2, 3]), math.degrees(angle)])
        self.at_table = True
        try:
            getattr(self, "_" + kind)(bare)
        finally:
            self.at_table = False
        if kind == "pick":
            table.nests[nest] = None
        else:
            row = self.rows[-1]
            item, row["on"] = self.items[row["item"]], name
            time, _world, _none, lying, _way = item.lies[-1]
            item.lies[-1] = time, "table", (name, nest), np.linalg.inv(
                table.seat(nest, time)) @ lying, None
            table.nests[nest] = row["item"], flat(step["x"], step["y"], 0,
                                                  math.radians(step["turn"]))
        table.idle = 0
        table.busy = max(table.busy, self.arm.time)
        self.line.visits.append((before, self.arm.time, name, stop))

    def _do(self, tree):
        for number, step, own in tree:
            self.now = number
            if len(self.marks) >= sequence.MOST:
                raise Fault("long", None)
            self.marks.append((self.arm.time, number))
            kind = step["kind"]
            if kind == "repeat":
                for _n in range(step["times"]):
                    yield from self._do(own)
            elif kind == "photo":
                yield from self._photo(step)
            elif kind == "wait":
                self.arm.hold(self.arm.time + step["time"])
            elif kind in ("pick", "place"):
                yield from self._handle(step)
            else:
                getattr(self, "_" + kind)(step)

    def run(self):
        for self.round in itertools.count() if self.endless() else range(self.rounds):
            yield from self._do(self.tree)

    def whole(self):
        """How many steps its rounds have, or 0 if nobody knows."""
        def count(tree):
            return sum(1 + (s["times"] * count(own) if s["kind"] == "repeat" else 0)
                       for _n, s, own in tree)

        return 0 if self.endless() else count(self.tree) * self.rounds


class Line:
    """All robots together. run() is a generator like that of sequence.Cell: it yields
    (member, camera, time, number of the thing, height) for a photo."""

    TABLE = Table

    def __init__(self, members, tables):
        self.members = []
        self.tables = {name: self.TABLE(found) for name, found in tables.items()}
        for member in members:
            member.join(self)
            self.members.append(member)
        self.done, self.asks = {}, {}  # {member: when it was ready}, {member: what it waits for}
        self.visits = []  # (begin, end, table, stop)
        self.failed = None  # the member whose step did not work
        self.end = 0.

    # --- the tables ------------------------------------------------------------------------------
    def _serve(self, member, ask):
        """(whether it can go on, the stop or None if there is nothing for it)"""
        _word, kind, name, stops = ask
        table = self.tables[name]
        for stop in stops:
            if (table.at(stop) is None) == (kind == "place"):
                return True, stop
        # One robot that fills and empties the same table does not wait for the first thing.
        return kind == "pick" and name in member.puts, None

    def _starved(self, ask):
        """Nothing will come any more."""
        _word, kind, name, _stops = ask
        return kind == "pick" and not any(self.tables[name].nests) and all(
            m in self.done for m in self.members if name in m.puts)

    def _ready(self, name):
        """When a table may go on, or None as long as somebody is still to come."""
        table, times = self.tables[name], []
        for member in self.members:
            full = [table.at(s) is not None for s in member.puts.get(name, ())]
            if not all(full):
                if member not in self.done:
                    return None
                times.append(self.done[member])
            if member not in self.done and any(
                    table.at(s) is not None for s in member.takes.get(name, ())):
                return None
        return max([table.still, table.busy, *times])

    def _turn(self, name):
        """One step further. Returns what has to happen before it may go on again: nothing but what
        the robots do."""
        table, start = self.tables[name], self._ready(name)
        table.turns.append(start)
        table.idle += 1
        table.still = start + table.found["time"]
        self.members[0].note(start, "turn", name)
        return ()

    # --- all together -----------------------------------------------------------------------------
    def run(self):
        work, sent = {m: m.run() for m in self.members}, {}
        while len(self.done) < len(self.members):
            able = []
            for n, member in enumerate(self.members):
                if member in self.done:
                    continue
                ask = self.asks.get(member)
                goes, stop = self._serve(member, ask) if ask else (True, None)
                if goes:
                    able.append((member.arm.time, n, stop))
            if able:
                _time, n, stop = min(able, key=lambda a: a[:2])
                member = self.failed = self.members[n]
                answer = stop if self.asks.pop(member, None) else sent.pop(member, None)
                try:
                    ask = work[member].send(answer)
                except StopIteration:
                    self.done[member] = member.arm.time
                    continue
                if ask[0] == "table":
                    self.asks[member] = ask
                else:
                    sent[member] = yield (member, *ask)
                continue
            over = [m for m, ask in self.asks.items() if self._starved(ask)]
            for member in over:
                work[member].close()
                self.done[member] = member.arm.time
                del self.asks[member]
            if over:
                continue
            wanted = dict.fromkeys(ask[2] for ask in self.asks.values())
            name = next((n for n in wanted if self._ready(n) is not None), None)
            self.failed = next(m for m, a in self.asks.items() if name is None or a[2] == name)
            if name is None:
                raise Fault("stuck", self.asks[self.failed][2])
            if self.tables[name].idle > 2 * self.tables[name].many:
                raise Fault("full_table" if self.asks[self.failed][1] == "place" else "bare_table",
                            name)
            yield from self._turn(name)
        self.failed = None
        self.end = max([m.arm.time for m in self.members] + [
            *self.members[0].still.values(), *(t.still for t in self.tables.values()),
            *(t.busy for t in self.tables.values())]) + .3
        for member in self.members:
            member.end = self.end

    def share(self):
        many = sum(m.whole() for m in self.members)
        return min(sum(len(m.marks) for m in self.members if m.whole()) / max(many, 1), 1.)

    def steps_of(self, name):
        """Mean time from step to step of a table, or None."""
        turns = self.tables[name].turns
        return (turns[-1] - turns[0]) / (len(turns) - 1) if len(turns) > 1 else None


def serves(steps, name):
    """({stops where the steps put things}, {where they take them}) without their spans."""
    out = set(), set()
    for step in steps:
        where = stop_of(step.get("at")) if step["kind"] in ("pick", "place") else None
        if where and where[0] == name:
            out[step["kind"] == "pick"].add(where[1])
    return out


def passes(table, start, stops):
    """(the first of the stops that a thing from a start comes to, all it stands at before), or
    (None, all it comes by)."""
    here, seen = start, []
    for _n in range(table["many"]):
        here = (here - 1 + table["steps"]) % table["many"] + 1
        if here in stops:
            return here, seen
        seen.append(here)
    return None, seen

