# SPDX-License-Identifier: LGPL-2.1-or-later
"""Studies beyond the linear static one, each written to name_result.npz.

large      static with large deformations: the load grows step by step, and each step sees
           the shape as it is then
frequency  how a part vibrates by itself
dynamic    loads that change with time. For small deformations from the natural vibrations:
           each follows the load exactly, and what the higher ones would add is taken from
           the static solution. For large ones CalculiX goes through the time step by step
heat       temperatures, steady or over time, and the stresses that come from them

Results over time are stored as shapes and their amounts: field(t) = sum amount[t] * shape.
"""
import math
import os

import numpy as np

from femcore import (Failed, check_held, mises, nodal_loads, on_faces, outward, reached,
                     say, solve_file, surface, write_fixed, write_forces, write_model)

MODES = 16  # natural vibrations that a time study is made of
FRAMES = 25  # stored pictures of a calculation that goes step by step
_OUTPUT = "*NODE FILE{}\nU\n*EL FILE{}\nS\n"


def _held(job, mesh):
    outward(mesh)
    fixed = on_faces(mesh, job["fixed"])
    if not len(fixed):
        raise Failed("fixed")
    check_held(mesh, fixed, "loose")
    return fixed


def _save(folder, name, **data):
    small = {k: v.astype(np.float32) if getattr(v, "dtype", None) == np.float64 and v.size > 1
             else v for k, v in data.items()}
    np.savez_compressed(os.path.join(folder, name + "_result.npz"), **small)


# --- natural vibrations ----------------------------------------------------------------

def _modes(job, folder, name, mesh, fixed, count, forces=None):
    """(static frame or None, frames of the natural vibrations)."""
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        write_model(file, job, mesh)
        write_fixed(file, fixed)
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
    fixed = _held(job, mesh)
    _static, modes = _modes(job, folder, name, mesh, fixed, job["modes"])
    used, shown = surface(mesh, job)
    shapes = np.array([m["DISP"][used] / np.linalg.norm(m["DISP"], axis=1).max() for m in modes])
    _save(folder, name, frequencies=np.array([m["value"] for m in modes]), shapes=shapes,
          move=shapes[0], **shown)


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
    fixed = _held(job, mesh)
    forces = nodal_loads(mesh, job["loads"])
    if job.get("large"):
        return _dynamic_large(job, folder, name, mesh, fixed, forces)
    static, modes = _modes(job, folder, name, mesh, fixed, MODES, forces)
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
    moves = np.array([f["DISP"][used] for f in [static, *modes]], np.float32)
    stresses = np.array([f["STRESS"][used] for f in [static, *modes]], np.float32)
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
    return lambda: say("STEP", int(1000 * min(reached(folder, name) / end, 1)), 1000)


def large(job, folder, name, mesh):
    fixed = _held(job, mesh)
    nodal_loads(mesh, job["loads"])  # checks that each load has its faces
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        write_model(file, job, mesh)
        write_fixed(file, fixed)
        file.write("*STEP, NLGEOM, INC=400\n*STATIC\n.1, 1., 1e-4, .125\n" + _follow(job, mesh)
                   + _OUTPUT.format("", "") + "*END STEP\n")
    frames = solve_file(job, folder, name, len(mesh.nodes), _progress(folder, name, 1.))
    done = reached(folder, name)
    used, shown = surface(mesh, job)
    if not frames or done < .02:
        raise Failed("solve" if not frames else "gives", int(done * 100))
    if done < .999:
        raise Failed("gives", int(done * 100))
    times, moves, stresses = _stored(frames, used)
    np_times, amount = _between(times, 101)
    _over_time(folder, name, shown, np_times, amount, moves, stresses, load=True)


def _dynamic_large(job, folder, name, mesh, fixed, forces):
    _static, modes = _modes(job, folder, name, mesh, fixed, 1)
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
        write_model(file, job, mesh)
        file.write("*AMPLITUDE, NAME=A\n")
        for t, f in zip(times, load):
            file.write(f"{t:.10g}, {f:.8g}\n")
        write_fixed(file, fixed)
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
    outward(mesh)
    given = [on_faces(mesh, x["faces"]) for x in job["temperatures"]]
    film = [np.isin(mesh.tags, x["faces"]) for x in job["convection"]]
    ends = given + [np.unique(mesh.faces[f]) for f in film]
    over_time = bool(job.get("duration"))
    if not over_time:
        if not ends:
            raise Failed("cold", 0)
        check_held(mesh, np.concatenate(ends), "cold")
    fixed = on_faces(mesh, job["fixed"]) if job["fixed"] else np.array([], int)
    bends = bool(len(fixed))
    if bends:
        check_held(mesh, fixed, "loose")
    flow = np.zeros(len(mesh.nodes))
    for one in job["heat"]:
        flow += nodal_loads(mesh, [{"type": "force", "faces": one["faces"],
                                    "vector": [one["value"] * 1000, 0, 0]}])[:, 0]
    kind = "UNCOUPLED TEMPERATURE-DISPLACEMENT" if bends else "HEAT TRANSFER"
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        write_model(file, job, mesh, heat=True)
        file.write(f"*INITIAL CONDITIONS, TYPE=TEMPERATURE\nALL, {job['start']:.10g}\n")
        if bends:
            write_fixed(file, fixed)
        file.write("*STEP, INC=100000\n*" + kind)
        if over_time:
            end = job["duration"]
            file.write(f", DIRECT\n{end / 24:.10g}, {end:.10g}\n")
        else:
            file.write(", STEADY STATE\n1., 1.\n")
        file.write("*BOUNDARY\n")
        for one, nodes in zip(job["temperatures"], given):
            for i in nodes + 1:
                file.write(f"{i}, 11, 11, {one['value']:.10g}\n")
        if flow.any():
            file.write("*CFLUX\n")
            for i in np.nonzero(flow)[0]:
                file.write(f"{i + 1}, 11, {flow[i]:.10g}\n")
        for one, faces in zip(job["convection"], film):
            file.write("*FILM\n")
            for cell, side in mesh.side[faces]:  # W/(m2 K) to mW/(mm2 K)
                file.write(f"{cell + 1}, F{side + 1}, {one['ambient']:.10g}, "
                           f"{one['film'] / 1000:.10g}\n")
        file.write("*NODE FILE\nNT" + (", U\n*EL FILE\nS" if bends else "")
                   + "\n*END STEP\n")
    frames = solve_file(job, folder, name, len(mesh.nodes),
                        _progress(folder, name, job["duration"]) if over_time else None)
    frames = [f for f in frames if "NDTEMP" in f and np.isfinite(f["NDTEMP"]).all()
              and (not bends or "STRESS" in f)]
    if not frames:
        raise Failed("solve")
    used, shown = surface(mesh, job)
    last = frames[-1]
    data = {"temperature": last["NDTEMP"][used, 0]}
    if bends:
        data.update(move=last["DISP"][used], mises=mises(last["STRESS"][used]))
    if over_time:
        warm = np.array([np.full(len(used), job["start"])] + [f["NDTEMP"][used, 0] for f in frames],
                        np.float32)
        stored = np.array([0.] + [f["value"] for f in frames])
        times, amount = _between(stored, 121)
        now = amount.astype(np.float32) @ warm
        data.update(temperatures=warm, history_hot=now.max(axis=1), history_cold=now.min(axis=1))
        if bends:
            _t, moves, stresses = _stored(frames, used)
            if len(moves) == len(warm):
                return _over_time(folder, name, shown, times, amount, moves, stresses,
                                  temperature=data["temperature"], temperatures=warm,
                                  history_hot=data["history_hot"],
                                  history_cold=data["history_cold"])
        data.update(times=times, amount=amount)
    _save(folder, name, **data, **shown)


TASKS = {"large": large, "frequency": frequency, "dynamic": dynamic, "heat": heat}
