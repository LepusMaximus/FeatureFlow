# SPDX-License-Identifier: LGPL-2.1-or-later
"""Studies beyond the linear static one, each written to name_result.npz.

gradual    static, with the load growing step by step: large deformations, parts that touch
           without being joined, and material that stays bent
static     one step, the load and its effect in proportion
net        only the mesh, and how good it is
frequency  how a part vibrates by itself
buckling   at how many times the load thin parts give way to the side
dynamic    loads that change with time. For small deformations from the natural vibrations:
           each follows the load exactly, and what the higher ones would add is taken from
           the static solution. For large ones CalculiX goes through the time step by step
heat       temperatures, steady or over time, and the stresses that come from them

Results over time are stored as shapes and their amounts: field(t) = sum amount[t] * shape.
"""
import math
import os

import numpy as np

from femcore import (Failed, check_held, materials, mesh_part, mises, nodal_loads, on_faces,
                     outward, reached, say, solve_file, surface, write_forces, write_model,
                     write_sizes)
from holding import JOINED, Holding, mean_normals, split
from quality import GAUSS, error, finer, jacobian, measure, shape, summary

MODES = 16  # natural vibrations that a time study is made of
FRAMES = 25  # stored pictures of a calculation that goes step by step
_OUTPUT = "*NODE FILE{}\nU\n*EL FILE{}\nS\n"


def density(job, mesh):
    """Gives each cell its density, for weight and turning."""
    data = np.array([m.get("density") or 0. for m in materials(job)])
    mesh.density = data[mesh.solids if len(data) > 1 else np.zeros(len(mesh.cells), int)]


def _held(job, mesh, zero=True):
    """Supports and joints. zero: given movements count as held still."""
    outward(mesh)
    density(job, mesh)
    places = split(job, mesh)
    if zero:  # a small vibration does not open or close a contact: parts slide, or stick
        calm = {"friction": "slide", "smooth": "slide", "rough": "bonded"}
        places = [({**rule, "kind": calm.get(rule["kind"], rule["kind"])}, *rest)
                  for rule, *rest in places]
        job = {**job, "gaps": [{**g, "rule": {**g["rule"], "kind": calm.get(
            g["rule"]["kind"], g["rule"]["kind"])}} for g in job.get("gaps") or ()]}
    return Holding(job, mesh, places, zero)


def _model(file, job, mesh, hold):
    """Mesh, materials and supports. Returns the next free number of an element."""
    write_model(file, job, mesh)
    return hold.write(file, len(mesh.cells) + 1)


def _save(folder, name, **data):
    small = {k: v.astype(np.float32) if getattr(v, "dtype", None) == np.float64 and v.size > 1
             else v for k, v in data.items()}
    np.savez_compressed(os.path.join(folder, name + "_result.npz"), **small)


# --- natural vibrations ----------------------------------------------------------------

def _modes(job, folder, name, mesh, hold, count, forces=None):
    """(static frame or None, frames of the natural vibrations)."""
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        _model(file, job, mesh, hold)
        if forces is not None:
            file.write("*STEP\n*STATIC\n")
            write_forces(file, forces)
            file.write(_OUTPUT.format("", "") + "*END STEP\n")
        file.write(f"*STEP\n*FREQUENCY\n{count}\n" + _OUTPUT.format("", "") + "*END STEP\n")
    frames = solve_file(job, folder, name, len(mesh.nodes))
    first = 0 if forces is None else 1
    modes = [f for f in frames[first:] if "STRESS" in f and f["value"] > 0]
    if len(frames) <= first or not modes:
        raise Failed("solve")
    return frames[0] if first else None, modes


def frequency(job, folder, name, mesh):
    hold = _held(job, mesh)
    _static, modes = _modes(job, folder, name, mesh, hold, job["modes"])
    used, shown = surface(mesh, job)
    shapes = np.array([m["DISP"][used] / np.linalg.norm(m["DISP"], axis=1).max() for m in modes])
    _save(folder, name, frequencies=np.array([m["value"] for m in modes]), shapes=shapes,
          move=shapes[0], **shown)


# --- static ----------------------------------------------------------------------------

def _linear(job, folder, name, mesh, hold, forces):
    """The frame of one static step."""
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        _model(file, job, mesh, hold)
        file.write("*STEP\n*STATIC\n" + hold.step())
        write_forces(file, forces)
        file.write("*NODE FILE\nU, RF\n*EL FILE\nS\n*END STEP\n")
    frames = solve_file(job, folder, name, len(mesh.nodes))
    if not frames or "STRESS" not in frames[0] or not np.isfinite(frames[0]["DISP"]).all():
        raise Failed("solve")
    return frames[0]


def static(job, folder, name, mesh):
    """One step; with job["refine"] again with a mesh that is finer where it has to be."""
    refine = job.get("refine")
    history, rounds = [], refine["rounds"] if refine else 1
    for number in range(rounds):
        hold = _held(job, mesh, False)
        forces = nodal_loads(mesh, job["loads"])
        if hold.contacts:
            raise Failed("solve")  # such a job is for gradual()
        frame = _linear(job, folder, name, mesh, hold, forces)
        move, stress = frame["DISP"], mises(frame["STRESS"])
        data = [(m["young"], m["poisson"]) for m in materials(job)]
        wrong, energy = error(mesh, move, data)
        share = math.sqrt((wrong ** 2).sum() / max(energy + (wrong ** 2).sum(), 1e-300))
        used, shown = surface(mesh, job)
        history.append((len(mesh.cells), np.linalg.norm(move, axis=1).max(), stress[used].max(),
                        share))
        if refine:
            say("ROUND", number + 1, rounds)
        quality, rank = summary(mesh)
        _save(folder, name, move=move[used], mises=stress[used], stress=frame["STRESS"][used],
              error=_at_nodes(mesh, 100 * wrong / np.sqrt(max(energy, 1e-300) / len(wrong)))[used],
              history=np.array(history), share=share,
              reactions=hold.reactions(frame.get("FORC", 0 * move), forces),
              force=forces.sum(axis=0), **quality, rank=_worst(mesh, rank)[used],
              **_volume(mesh, move=move, stress=frame["STRESS"]), **shown)
        if number == rounds - 1 or number and _settled(history):
            break
        target = share * .4
        sizes = finer(mesh, wrong, energy, target, job["least"])
        write_sizes(os.path.join(folder, "size.pos"), mesh, sizes)
        say("PHASE mesh")
        old = len(mesh.cells)
        try:
            mesh = mesh_part(job, folder, field="size.pos")
        except Failed:
            break  # what is there still counts
        if len(mesh.cells) > refine["most"] or len(mesh.cells) < 1.1 * old:
            break
        say("PHASE solve")


def _settled(history):
    (_c, move, stress, _e), (_d, last_move, last_stress, share) = history[-2:]
    return (abs(last_move / max(move, 1e-300) - 1) < .01
            and abs(last_stress / max(stress, 1e-300) - 1) < .03 and share < .05)


def _at_nodes(mesh, values):
    """The mean of the cells around each node."""
    nodes = mesh.cells.ravel()
    count = np.bincount(nodes, minlength=len(mesh.nodes))
    return np.bincount(nodes, np.repeat(values, 10), len(mesh.nodes)) / np.maximum(count, 1)


def _volume(mesh, **fields):
    """What lies inside the parts, for a view of a section."""
    used, cells = np.unique(mesh.cells[:, :4], return_inverse=True)
    return {"inner_cells": cells.reshape(-1, 4).astype(np.int32), "inner_points": mesh.nodes[used],
            **{"inner_" + k: v[used] for k, v in fields.items()}}


def _worst(mesh, rank):
    """The worst quality of the cells around each node."""
    out = np.ones(len(mesh.nodes))
    np.minimum.at(out, mesh.cells.ravel(), np.repeat(rank, 10))
    return out


def net(job, folder, name, mesh):
    """Only the mesh: its surface with the quality in color, and the poor elements inside."""
    outward(mesh)
    found = measure(mesh)
    quality, rank = summary(mesh, found)
    used, shown = surface(mesh, job)
    faces = mesh.faces[~mesh.between][:, :3]
    place = np.zeros(len(mesh.nodes), int)
    place[used] = np.arange(len(used))
    edges = np.unique(np.sort(np.concatenate([faces[:, p] for p in ([0, 1], [1, 2], [2, 0])]),
                              axis=1), axis=0)
    worst = np.argsort(rank)[:400]
    worst = worst[rank[worst] < .2]
    _save(folder, name, edges=place[edges].astype(np.int32), rank=_worst(mesh, rank)[used],
          poor_cells=mesh.nodes[mesh.cells[worst][:, :4]], **quality, **shown)


# --- buckling --------------------------------------------------------------------------

def buckling(job, folder, name, mesh):
    hold = _held(job, mesh)
    forces = nodal_loads(mesh, job["loads"])
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        _model(file, job, mesh, hold)
        file.write(f"*STEP\n*BUCKLE\n{job['modes']}, 1e-4, , 600\n")
        write_forces(file, forces)
        file.write(_OUTPUT.format("", "") + "*END STEP\n")
    frames = solve_file(job, folder, name, len(mesh.nodes))
    factors = _factors(os.path.join(folder, name + ".dat"))
    shapes = [f["DISP"] for f in frames if "DISP" in f][-len(factors):] if factors else []
    good = [(f, s) for f, s in zip(factors, shapes) if np.isfinite(s).all()
            and np.abs(s).max() > 0]
    if not good:
        raise Failed("buckle")
    good.sort(key=lambda x: (x[0] < 0, abs(x[0])))  # a load the other way round comes last
    used, shown = surface(mesh, job)
    moves = np.array([s[used] / np.linalg.norm(s, axis=1).max() for _f, s in good])
    _save(folder, name, factors=np.array([f for f, _s in good]), shapes=moves, move=moves[0],
          **shown)


def _factors(path):
    """The buckling factors in CalculiX's list."""
    try:
        with open(path, encoding="utf-8") as file:
            lines = file.read().split("B U C K L I N G   F A C T O R")[1].split("\n")
    except (OSError, IndexError):
        return []
    rows = [line.split() for line in lines]
    return [float(r[1]) for r in rows if len(r) == 2 and r[0].isdigit()]


# --- loads over time -------------------------------------------------------------------

def curve(job, times):
    """The share of the load at these times."""
    kind, length = job["curve"], job.get("length") or 0
    if kind == "sine":
        return np.sin(2 * np.pi * job["hertz"] * times)
    if kind == "pulse":  # half a sine wave, like a shock
        return np.where(times < length, np.sin(np.pi * np.minimum(times / length, 1)), 0.)
    if kind == "ramp":
        return np.minimum(times / length, 1)
    return np.ones(len(times))


def duration(job, first):
    """Long enough to see the part respond, if nothing is given."""
    if job.get("duration"):
        return job["duration"]
    if job["curve"] == "sine":  # until the vibration has built up
        return max(6 / job["hertz"], min(1 / (job["damping"] or .02), 60) / first)
    return (job.get("length") or 0) * 1.3 + 8 / first


def respond(omega, damping, times, load):
    """Motion of an oscillator with stiffness 1 under a load that is linear between times."""
    step = times[1] - times[0]
    wave = omega * math.sqrt(1 - damping ** 2)
    fade = math.exp(-damping * omega * step)
    c, s = math.cos(wave * step), math.sin(wave * step)
    drag = damping * omega
    out = np.zeros(len(times))
    place = speed = 0.
    for i in range(len(times) - 1):
        slope = (load[i + 1] - load[i]) / step
        # A particular solution of the load a + b t, and what is left swings freely.
        rest = place - (load[i] - 2 * damping / omega * slope)
        swing = (speed - slope + drag * rest) / wave
        place = (fade * (rest * c + swing * s)
                 + load[i + 1] - 2 * damping / omega * slope)
        speed = (fade * ((swing * wave - drag * rest) * c - (rest * wave + drag * swing) * s)
                 + slope)
        out[i + 1] = place
    return out


def dynamic(job, folder, name, mesh):
    hold = _held(job, mesh)
    forces = nodal_loads(mesh, job["loads"])
    if job.get("large"):
        return _dynamic_large(job, folder, name, mesh, hold, forces)
    still, modes = _modes(job, folder, name, mesh, hold, MODES, forces)
    omega = 2 * np.pi * np.array([m["value"] for m in modes])
    share = np.array([(m["DISP"] * forces).sum() for m in modes]) / omega ** 2
    end = duration(job, modes[0]["value"])
    # Fine enough for the fastest vibration that matters.
    weight = np.abs(share) * [np.abs(m["DISP"]).max() for m in modes]
    fastest = omega[weight > .01 * weight.max()].max() / 2 / np.pi
    if job["curve"] == "sine":
        fastest = max(fastest, job["hertz"])
    times = np.linspace(0, end, int(np.clip(24 * fastest * end, 600, 6000)) + 1)
    load = curve(job, times)
    amount = np.column_stack([load] + [
        g * (respond(w, job["damping"], times, load) - load) for g, w in zip(share, omega)])
    if job["curve"] == "step":
        amount[0] = 0  # nothing has moved yet, also not the fast vibrations left out
    used, shown = surface(mesh, job)
    moves = np.array([f["DISP"][used] for f in [still, *modes]], np.float32)
    stresses = np.array([f["STRESS"][used] for f in [still, *modes]], np.float32)
    _over_time(folder, name, shown, times, amount, moves, stresses)


def _over_time(folder, name, shown, times, amount, moves, stresses, **more):
    """Stores the shapes and the highest values at every moment and place."""
    count = len(shown["points"])
    peak = np.zeros(count, np.float32)
    history_move, history_stress = np.zeros(len(times)), np.zeros(len(times))
    flat_move, flat_stress = moves.reshape(len(moves), -1), stresses.reshape(len(stresses), -1)
    for start in range(0, len(times), 50):
        part = amount[start:start + 50].astype(np.float32)
        now = mises((part @ flat_stress).reshape(len(part), count, 6))
        peak = np.maximum(peak, now.max(axis=0))
        history_stress[start:start + 50] = now.max(axis=1)
        far = np.linalg.norm((part @ flat_move).reshape(len(part), count, 3), axis=2)
        history_move[start:start + 50] = far.max(axis=1)
        say("STEP", start + 50, len(times))
    at = int(history_move.argmax())
    move = np.tensordot(amount[at], moves, 1)
    _save(folder, name, times=times, amount=amount, moves=moves, stresses=stresses, move=move,
          mises=peak, history_move=history_move, history_stress=history_stress, **more, **shown)


def _pressure_faces(file, mesh, loads):
    """Pressures that stay at right angles to the face while it turns."""
    for load in loads:
        file.write("*DLOAD{options}\n")
        for cell, side in mesh.side[np.isin(mesh.tags, load["faces"])]:
            file.write(f"{cell + 1}, P{side + 1}, {load['value']:.10g}\n")


class _Text:
    """Collects lines so that options can be filled in."""

    def __init__(self):
        self.parts = []

    def write(self, text):
        self.parts.append(text)


def _follow(job, mesh, options=""):
    """The loads for large deformations as text for the input file."""
    text = _Text()
    plain = [x for x in job["loads"] if x["type"] != "pressure"]
    if plain:
        write_forces(text, nodal_loads(mesh, plain), options)
    _pressure_faces(text, mesh, [x for x in job["loads"] if x["type"] == "pressure"])
    return "".join(text.parts).replace("{options}", options)


def _stored(frames, used):
    good = [f for f in frames if "STRESS" in f and np.isfinite(f["DISP"]).all()]
    if len(good) > FRAMES:
        good = [good[i] for i in np.unique(np.linspace(0, len(good) - 1, FRAMES).astype(int))]
    zero = np.zeros((1, len(used), 3)), np.zeros((1, len(used), 6))
    return (np.array([0.] + [f["value"] for f in good]),
            np.concatenate([zero[0]] + [f["DISP"][None, used] for f in good]).astype(np.float32),
            np.concatenate([zero[1]] + [f["STRESS"][None, used] for f in good]).astype(np.float32))


def _between(stored, count=241):
    """Moments between stored pictures, as amounts of the two next to each."""
    times = np.linspace(0, stored[-1], count)
    k = np.clip(np.searchsorted(stored, times, "right") - 1, 0, len(stored) - 2)
    share = (times - stored[k]) / (stored[k + 1] - stored[k])
    amount = np.zeros((count, len(stored)))
    amount[np.arange(count), k] = 1 - share
    amount[np.arange(count), k + 1] = share
    return times, amount


def _progress(folder, name, end):
    last = []

    def look():
        now = int(1000 * min(reached(folder, name) / end, 1))
        if [now] != last:
            last[:] = [now]
            say("STEP", now, 1000)

    return look


def _springs(file, job, mesh, hold, number):
    """Very soft springs to the ground, so that a part that only lies on another one has a
    place before it is pressed on. Returns (body, nodes, stiffness) of each."""
    size = float(np.ptp(mesh.nodes, axis=0).max())
    young = min(m["young"] for m in materials(job))
    of, found = hold.body[mesh.solids], []
    for one in hold.soft if hold.contacts else ():
        nodes = np.unique(mesh.cells[of == one][:, :4])
        nodes = nodes[np.unique(np.linspace(0, len(nodes) - 1, 40).astype(int))]
        stiff = 1e-7 * young * size / len(nodes)
        for axis in (1, 2, 3):
            file.write(f"*ELEMENT, TYPE=SPRING1, ELSET=G{one}A{axis}\n")
            for node in nodes:
                file.write(f"{number}, {node + 1}\n")
                number += 1
            file.write(f"*SPRING, ELSET=G{one}A{axis}\n{axis}\n{stiff:.8e}\n")
        found.append((one, nodes, stiff))
    return found


RUBS = {"smooth": .002, "rough": 5.}  # coefficients of friction


def _contacts(file, job, mesh, hold):
    """The surfaces that touch, and how they behave."""
    if not hold.contacts:
        return
    edge = np.linalg.norm(mesh.nodes[mesh.cells[:, 0]] - mesh.nodes[mesh.cells[:, 1]], axis=1)
    data = materials(job)
    for number, (rule, *sides) in enumerate(hold.contacts):
        young, size = [], []
        for which, rows in enumerate(sides):
            file.write(f"*SURFACE, NAME=C{number}S{which}, TYPE=ELEMENT\n")
            for cell, side in rows:
                file.write(f"{cell + 1}, S{side + 1}\n")
            cells = np.array(rows)[:, 0]
            size.append(float(np.median(edge[cells])))
            young.append(max(data[k if len(data) > 1 else 0]["young"]
                             for k in np.unique(mesh.solids[cells])))
        stiff = 2 * min(young) / min(size)
        rub = RUBS.get(rule["kind"], rule.get("friction", 0))
        file.write(f"*SURFACE INTERACTION, NAME=I{number}\n"
                   f"*SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=LINEAR\n"
                   f"{stiff:.8g}, .001\n"  # hardly any pull when the surfaces part
                   # Always a trace of friction, else rounding pushes pressed parts sideways.
                   f"*FRICTION\n{max(rub, .002):.6g}, {stiff / 4:.8g}\n")
        file.write(f"*CONTACT PAIR, INTERACTION=I{number}, TYPE=NODE TO SURFACE\n"
                   f"C{number}S0, C{number}S1\n")


def _press_fits(mesh, hold):
    """Makes the first part of a place thicker by the interference; thinner leaves a gap."""
    for rule, first, _second in hold.contacts:
        extra = rule.get("overlap") or 0
        if not extra:
            continue
        code = mesh.side[:, 1] * len(mesh.cells) + mesh.side[:, 0]
        first = np.array(first)
        rows = np.flatnonzero(np.isin(code, first[:, 1] * len(mesh.cells) + first[:, 0]))
        for node, normal in mean_normals(mesh.nodes, mesh.faces[rows]).items():
            mesh.nodes[node] = mesh.nodes[node] + extra * normal


def gradual(job, folder, name, mesh):
    """Static, but the load grows step by step: for large deformations, for parts that touch
    and may slide or lift off, and for material that stays bent. In the last case the load
    goes away again at the end, to see what remains."""
    hold = _held(job, mesh, False)
    touches = bool(hold.contacts)
    _press_fits(mesh, hold)
    forces = nodal_loads(mesh, job["loads"])  # also checks that each load has its faces
    bends = any(m.get("curve") for m in materials(job))
    pace = "1., 1., .01" if touches and not (bends or job["large"]) else ".1, 1., 1e-6, .125"
    if any(g["rule"]["kind"] not in JOINED + ("free",) for g in job.get("gaps") or ()):
        pace = ".05, 1., 1e-6, .25"  # the gap closes at some moment
    step = f"*STEP{', NLGEOM' if job['large'] else ''}, INC=600\n*STATIC\n{pace}\n"
    follow = _follow(job, mesh)
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        number = _model(file, job, mesh, hold)
        springs = _springs(file, job, mesh, hold, number)
        _contacts(file, job, mesh, hold)
        if touches:  # more patience, since the places that touch change a few times
            file.write("*CONTROLS, PARAMETERS=TIME INCREMENTATION\n10, 20, 9, 40, 10, 4, , 5\n")
        out = "*NODE FILE\nU, RF\n*EL FILE\nS" + (", PEEQ\n" if bends else "\n")
        if touches:
            out += "*CONTACT FILE\nCDIS, CSTR\n"
        file.write(step + hold.step() + follow + out + "*END STEP\n")
        if bends:
            file.write(step + hold.step(0.) + _without(follow) + out + "*END STEP\n")
    end = 2. if bends else 1.
    frames = solve_file(job, folder, name, len(mesh.nodes), _progress(folder, name, end))
    done = reached(folder, name)
    used, shown = surface(mesh, job)
    push = max(np.linalg.norm(forces, axis=1).sum(), 1e-9)
    # A load that is not reached with bodies that nothing but contact holds: they slide.
    slips = done < .999 and not bends and not job["large"]
    worst = 0. if slips else .01, None
    for one, nodes, stiff in springs:
        if frames and "DISP" in frames[-1] and push > 1e-6:
            # The part of the load that only the springs carry, while the load grows.
            pull = max((np.linalg.norm(f["DISP"][nodes].sum(axis=0)) * stiff
                        / (push * f["value"]) for f in frames
                        if "DISP" in f and 0 < f["value"] < 1.001), default=0.)
            if not pull < worst[0]:
                worst = pull, one
    if worst[1] is not None:
        raise Failed("slides", int(np.flatnonzero(hold.body == worst[1])[0]))
    if not frames:
        raise Failed("solve")
    if done < .999:
        raise Failed("solve" if slips else "gives", int(done * 100))
    if done < end - .001:
        raise Failed("solve")
    times, moves, stresses = _stored(frames, used)
    np_times, amount = _between(times, 101 if end == 1 else 161)
    quality, rank = summary(mesh)
    more = {**quality, "rank": _worst(mesh, rank)[used]}
    full = [f for f in frames if "FORC" in f and f["value"] < 1.001]
    if full:
        more.update(reactions=hold.reactions(full[-1]["FORC"], forces), force=forces.sum(axis=0))
    loaded = [f for f in frames if "STRESS" in f and f["value"] < 1.001]
    if loaded:
        more.update(_volume(mesh, move=loaded[-1]["DISP"], stress=loaded[-1]["STRESS"]))
    if touches:
        # The gap and the pressure where the parts touch, at full load.
        found = [f["CONTACT"] for f in frames if "CONTACT" in f and f["value"] < 1.001]
        if found:
            more["contact"] = np.maximum(found[-1][used, 3], 0)
    if bends:
        strain = [f["PE"][used, 0] for f in frames if "PE" in f]
        last = [f for f in frames if "DISP" in f][-1]["DISP"][used]
        more.update(plastic=np.maximum(strain[-1], 0), stays=last)
    _over_time(folder, name, shown, np_times, amount, moves, stresses, load=True, **more)


def _without(loads):
    """The same loads with the value zero."""
    return "\n".join(line if line.startswith("*") or not line else
                     line.rsplit(",", 1)[0] + ", 0." for line in loads.split("\n"))


def _dynamic_large(job, folder, name, mesh, hold, forces):
    _static, modes = _modes(job, folder, name, mesh, hold, 1)
    first = modes[0]["value"]
    end = duration(job, first)
    if not job.get("duration"):
        end = min(end, (job.get("length") or 0) * 1.3 + 4 / first)
    fast = max(first, job["hertz"] if job["curve"] == "sine" else 0,
               1 / job["length"] if job["curve"] in ("pulse", "ramp") else 0)
    steps = int(np.clip(24 * fast * end, 40, 300))
    times = np.linspace(0, end, max(steps * 2, 100) + 1)
    load = curve(job, times)
    every = max(1, math.ceil(steps / (FRAMES * 2)))
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        _model(file, job, mesh, hold)
        file.write("*AMPLITUDE, NAME=A\n")
        for t, f in zip(times, load):
            file.write(f"{t:.10g}, {f:.8g}\n")
        file.write(f"*STEP, NLGEOM, INC=100000\n*DYNAMIC\n{end / steps:.8g}, {end:.10g}, "
                   f"{end / steps / 1000:.8g}, {end / steps:.8g}\n"
                   + _follow(job, mesh, ", AMPLITUDE=A")
                   + _OUTPUT.format(*2 * [f", FREQUENCY={every}"]) + "*END STEP\n")
    frames = solve_file(job, folder, name, len(mesh.nodes), _progress(folder, name, end))
    done = reached(folder, name) / end
    if not frames or done < .999:
        raise Failed("gives" if frames else "solve", int(done * 100))
    used, shown = surface(mesh, job)
    stored, moves, stresses = _stored(frames, used)
    fine, amount = _between(stored)
    _over_time(folder, name, shown, fine, amount, moves, stresses)


# --- heat ------------------------------------------------------------------------------

def heat(job, folder, name, mesh):
    bends = bool(job.get("fixed") or job.get("supports"))
    if bends:  # heat passes wherever parts touch, so there they are joined
        hold = _held({**job, "pairs": [], "gaps": []}, mesh, False)
    else:
        outward(mesh)
        density(job, mesh)
    given = [on_faces(mesh, x["faces"]) for x in job["temperatures"]]
    film = [np.isin(mesh.tags, x["faces"]) for x in job["convection"]]
    glow = [np.isin(mesh.tags, x["faces"]) for x in job.get("radiation") or ()]
    ends = given + [np.unique(mesh.faces[f]) for f in film + glow]
    over_time = bool(job.get("duration"))
    if not over_time:
        if not ends:
            raise Failed("cold", 0)
        check_held(mesh, np.concatenate(ends), "cold")
    flow = np.zeros(len(mesh.nodes))
    for one in job["heat"]:
        flow += nodal_loads(mesh, [{"type": "force", "faces": one["faces"],
                                    "vector": [one["value"] * 1000, 0, 0]}])[:, 0]
    for one in job.get("sources") or ():  # power in the whole volume of some solids
        flow += _inside(mesh, one["solids"], one["value"] * 1000)
    kind = "UNCOUPLED TEMPERATURE-DISPLACEMENT" if bends else "HEAT TRANSFER"
    begin = job.get("begin", job["start"])
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        write_model(file, job, mesh, heat=True)
        if glow:
            file.write("*PHYSICAL CONSTANTS, ABSOLUTE ZERO=-273.15, STEFAN BOLTZMANN=5.670374E-11\n")
        file.write(f"*INITIAL CONDITIONS, TYPE=TEMPERATURE\nALL, {begin:.10g}\n")
        if bends:
            hold.write(file, len(mesh.cells) + 1)
        file.write("*STEP, INC=100000\n*" + kind)
        if over_time:
            end = job["duration"]
            file.write(f", DIRECT\n{end / 24:.10g}, {end:.10g}\n")
        else:
            file.write(", STEADY STATE\n1., 1.\n")
        if bends:
            file.write(hold.step())
        file.write("*BOUNDARY\n")
        for one, nodes in zip(job["temperatures"], given):
            for i in nodes + 1:
                file.write(f"{i}, 11, 11, {one['value']:.10g}\n")
        if flow.any():
            file.write("*CFLUX\n")
            for i in np.nonzero(flow)[0]:
                file.write(f"{i + 1}, 11, {flow[i]:.10g}\n")

        def films(extra=()):
            for values, faces in [((one["ambient"], one["film"] / 1000), faces)  # to mW/(mm2 K)
                                  for one, faces in zip(job["convection"], film)] + list(extra):
                for cell, side in mesh.side[faces]:
                    file.write(f"{cell + 1}, F{side + 1}, {values[0]:.10g}, {values[1]:.10g}\n")

        if bends and job["loads"]:
            write_forces(file, nodal_loads(mesh, job["loads"]))
        if glow and not over_time:
            # Radiation grows with the fourth power: started cold, the solver shoots far beyond
            # the solution and gives up. So a first step uses a straight line through a guess.
            file.write("*FILM\n")
            films([((one["ambient"], rate), faces) for one, faces, rate in zip(
                job["radiation"], glow, _glow_rates(job, mesh, flow, film, glow))])
            file.write("*END STEP\n*STEP, INC=100000\n*" + kind + ", STEADY STATE\n1., 1.\n")
            file.write("*FILM, OP=NEW\n")
            films()
        elif film:
            file.write("*FILM\n")
            films()
        for one, faces in zip(job.get("radiation") or (), glow):
            file.write("*RADIATE\n")
            for cell, side in mesh.side[faces]:
                file.write(f"{cell + 1}, R{side + 1}, {one['ambient']:.10g}, "
                           f"{one['emissivity']:.6g}\n")
        file.write("*NODE FILE\nNT" + (", U\n*EL FILE\nS" if bends else "")
                   + "\n*END STEP\n")
    frames = solve_file(job, folder, name, len(mesh.nodes),
                        _progress(folder, name, job["duration"]) if over_time else None)
    if not over_time and reached(folder, name) < (1.999 if glow else .999):
        raise Failed("solve")  # the file then holds the last attempt, which is no solution
    frames = [f for f in frames if "NDTEMP" in f and np.isfinite(f["NDTEMP"]).all()
              and (not bends or "STRESS" in f)]
    if not frames:
        raise Failed("solve")
    used, shown = surface(mesh, job)
    last = frames[-1]
    data = {"temperature": last["NDTEMP"][used, 0], **_volume(
        mesh, temperature=last["NDTEMP"][:, 0],
        **({"move": last["DISP"], "stress": last["STRESS"]} if bends else {}))}
    if bends:
        data.update(move=last["DISP"][used], mises=mises(last["STRESS"][used]),
                    stress=last["STRESS"][used])
    if over_time:
        warm = np.array([np.full(len(used), begin)] + [f["NDTEMP"][used, 0] for f in frames],
                        np.float32)
        stored = np.array([0.] + [f["value"] for f in frames])
        times, amount = _between(stored, 121)
        now = amount.astype(np.float32) @ warm
        data.update(temperatures=warm, history_hot=now.max(axis=1), history_cold=now.min(axis=1))
        if bends:
            _t, moves, stresses = _stored(frames, used)
            if len(moves) == len(warm):
                return _over_time(folder, name, shown, times, amount, moves, stresses,
                                  **{k: v for k, v in data.items() if k[:6] == "inner_"},
                                  temperature=data["temperature"], temperatures=warm,
                                  history_hot=data["history_hot"],
                                  history_cold=data["history_cold"])
        data.update(times=times, amount=amount)
    _save(folder, name, **data, **shown)


def _glow_rates(job, mesh, flow, film, glow):
    """What each radiating face gives off for each degree, in mW/(mm2 K), near the solution."""
    sigma, zero = 5.670374e-11, 273.15

    def size(faces):
        a, b, c = np.moveaxis(mesh.nodes[mesh.faces[faces][:, :3]], 1, 0)
        return np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2

    def rate(one, warm):
        warm, around = warm + zero, one["ambient"] + zero
        return sigma * one["emissivity"] * (warm ** 2 + around ** 2) * (warm + around)

    air = [(size(f), x) for x, f in zip(job["convection"], film)]
    rays = [(size(f), x) for x, f in zip(job["radiation"], glow)]
    low = min([x["ambient"] for _a, x in air + rays] + [x["value"] for x in job["temperatures"]])
    high = low + 1e5
    for _i in range(60):  # one temperature for everything, at which as much leaves as comes in
        warm = (low + high) / 2
        out = sum(a * x["film"] / 1000 * (warm - x["ambient"]) for a, x in air) + sum(
            a * rate(x, warm) * (warm - x["ambient"]) for a, x in rays)
        low, high = (low, warm) if out > flow.sum() else (warm, high)
    warm = max([low] + [x["value"] for x in job["temperatures"]])
    return [rate(x, warm) for _a, x in rays]


def _inside(mesh, solids, total):
    """A quantity spread evenly over the volume of some solids, for each node."""
    mine = np.isin(mesh.solids, solids)
    if not mine.any():
        raise Failed("load")
    points, out = mesh.nodes[mesh.cells[mine]], np.zeros(len(mesh.nodes))
    sizes = [np.abs(jacobian(points, at)[1]) for at in GAUSS]
    whole = sum(s.sum() for s in sizes)
    for at, size in zip(GAUSS, sizes):
        np.add.at(out, mesh.cells[mine], shape(at)[0][None, :] * (size / whole * total)[:, None])
    return out


TASKS = {"static": static, "net": net, "gradual": gradual, "frequency": frequency,
         "buckling": buckling, "dynamic": dynamic, "heat": heat}
