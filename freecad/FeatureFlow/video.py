# SPDX-License-Identifier: LGPL-2.1-or-later
"""Videos of what runs in the 3D view.

With ffmpeg, or on a Mac with the converter of the system, they become H.264 in MP4. Without
either, a QuickTime file with one JPEG for each picture is written here, which needs no other
program.
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile

import FreeCAD as App
from PySide import QtCore, QtGui

SIZES = ((1280, 720), (1920, 1080))
RATE = 25


def _quiet():
    """So that no black window opens under Windows."""
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def encoder():
    """The path of ffmpeg, or None."""
    name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    places = [os.path.join(App.getHomePath(), "bin", name), "/opt/homebrew/bin/ffmpeg",
              "/usr/local/bin/ffmpeg"]
    return shutil.which("ffmpeg") or next((p for p in places if os.access(p, os.X_OK)), None)


def _converter():
    path = "/usr/bin/avconvert"
    return path if sys.platform == "darwin" and os.access(path, os.X_OK) else None


def picture(view, width, height):
    """The 3D view in a given size, with all that is drawn in it, or None."""
    path = os.path.join(tempfile.gettempdir(), f"featureflow_{os.getpid()}.png")
    try:
        view.saveImage(path, width, height, "Current")
        image = QtGui.QImage(path)
        return None if image.isNull() else image.convertToFormat(QtGui.QImage.Format_RGB32)
    finally:
        if os.path.exists(path):
            os.remove(path)


class _Mov:
    """The smallest QuickTime file that holds a row of JPEG pictures."""

    def __init__(self, path, width, height):
        self.file, self.sizes = open(path, "wb"), []
        self.width, self.height = width, height
        self.file.write(self._box(b"ftyp", b"qt  \x00\x00\x02\x00qt  "))
        self.begin = self.file.tell()
        self.file.write(struct.pack(">I4sQ", 1, b"mdat", 0))  # the size comes at the end

    @staticmethod
    def _box(name, *parts):
        body = b"".join(parts)
        return struct.pack(">I4s", len(body) + 8, name) + body

    def add(self, jpeg):
        self.file.write(jpeg)
        self.sizes.append(len(jpeg))

    def close(self):
        end, n, box = self.file.tell(), len(self.sizes), self._box
        time = n * 1000 // RATE
        unity = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
        places, at = [], self.begin + 16
        for size in self.sizes:
            places.append(at)
            at += size
        entry = (struct.pack(">6xH", 1) + bytes(16) + struct.pack(
            ">HHIIIH", self.width, self.height, 72 << 16, 72 << 16, 0, 1) + b"\x04jpeg".ljust(32, b"\0")
            + struct.pack(">Hh", 24, -1))
        table = box(
            b"stbl", box(b"stsd", struct.pack(">II", 0, 1), box(b"jpeg", entry)),
            box(b"stts", struct.pack(">IIII", 0, 1, n, 1)),
            box(b"stsc", struct.pack(">IIIII", 0, 1, 1, 1, 1)),
            box(b"stsz", struct.pack(">III", 0, 0, n), struct.pack(f">{n}I", *self.sizes)),
            box(b"co64", struct.pack(">II", 0, n), struct.pack(f">{n}Q", *places)))
        handler = box(b"hdlr", bytes(4) + b"mhlrvide" + bytes(13))
        media = box(
            b"mdia", box(b"mdhd", struct.pack(">IIIIIHH", 0, 0, 0, RATE, n, 0, 0)), handler,
            box(b"minf", box(b"vmhd", struct.pack(">IHHHH", 1, 0, 0, 0, 0)),
                box(b"hdlr", bytes(4) + b"dhlrurl " + bytes(13)),
                box(b"dinf", box(b"dref", struct.pack(">II", 0, 1), box(
                    b"url ", struct.pack(">I", 1)))), table))
        track = box(b"trak", box(b"tkhd", struct.pack(
            ">IIIII I", 7, 0, 0, 1, 0, time), bytes(8), struct.pack(">HHHH", 0, 0, 0, 0), unity,
            struct.pack(">II", self.width << 16, self.height << 16)), media)
        head = box(b"mvhd", struct.pack(">IIIIIIH", 0, 0, 0, 1000, time, 0x10000, 0x100), bytes(10),
                   unity, bytes(24), struct.pack(">I", 2))
        self.file.write(box(b"moov", head, track))
        self.file.seek(self.begin + 8)
        self.file.write(struct.pack(">Q", end - self.begin))
        self.file.close()


class Writer:
    """Takes pictures one after the other. close() returns the path of the file."""

    def __init__(self, path, width, height):
        self.path, self._pipe, self._mov = os.path.splitext(path)[0] + ".mp4", None, None
        self._size = width, height
        tool = encoder()
        if tool:
            self._pipe = subprocess.Popen(
                [tool, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s",
                 f"{width}x{height}", "-r", str(RATE), "-i", "-", "-pix_fmt", "yuv420p",
                 "-movflags", "+faststart", "-crf", "20", self.path],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                **_quiet())
        else:
            self._raw = os.path.splitext(path)[0] + ".mov"
            self._mov = _Mov(self._raw, width, height)

    def add(self, image):
        if self._pipe:
            image = image.convertToFormat(QtGui.QImage.Format_RGB32)
            self._pipe.stdin.write(bytes(image.constBits()))
        else:
            data = QtCore.QByteArray()
            buffer = QtCore.QBuffer(data)
            buffer.open(QtCore.QIODevice.WriteOnly)
            image.save(buffer, "JPG", 92)
            self._mov.add(bytes(data.data()))

    def close(self, keep=True):
        """Raises OSError when nothing came out."""
        if self._pipe:
            self._pipe.stdin.close()
            good = self._pipe.wait(60) == 0
            if keep and not good:
                raise OSError("ffmpeg")
            if not keep and os.path.exists(self.path):
                os.remove(self.path)
            return self.path
        self._mov.close()
        tool = _converter()
        if keep and tool:
            if os.path.exists(self.path):
                os.remove(self.path)
            done = subprocess.run([tool, "--source", self._raw, "--output", self.path, "--preset",
                                   f"Preset{self._size[0]}x{self._size[1]}"], capture_output=True,
                                  timeout=600, check=False)
            if done.returncode == 0 and os.path.exists(self.path):
                os.remove(self._raw)
                return self.path
        if not keep:
            os.remove(self._raw)
        return self._raw
