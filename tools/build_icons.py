# SPDX-License-Identifier: LGPL-2.1-or-later
"""Builds the icon folders of the two themes.

Icons drawn in icon_drawings.py come first. The rest of FreeCAD's icons keep their shape
and get flat colors from the same palette.
Usage: python3 tools/build_icons.py <folder with FreeCAD's icons>
(tools/export_icons.py writes that folder.)
"""
import colorsys
import pathlib
import re
import shutil
import sys
import xml.etree.ElementTree as ET

from icon_drawings import ICONS

ROOT = pathlib.Path(__file__).resolve().parent.parent
TARGET = ROOT / "freecad/FeatureFlow/resources/modern"
PALETTE = {
    "Dark": {
        "N": "#d3dae3", "M": "#7f8b9a", "N1": "#c3ccd7", "N2": "#8f9bab", "N3": "#677384",
        "B": "#5aa7ff", "B1": "#9accff", "B2": "#4c9aff", "B3": "#2c70cf",
        "C": "#ff7f6e", "C1": "#ffb6aa", "C2": "#f7705e", "C3": "#c44a3b",
        "G": "#4fd08b", "G1": "#a0ebc2", "G2": "#35b873", "G3": "#238a54",
        "Y": "#ffc247", "Y1": "#8f7437", "Y2": "#f2ae2e", "Y3": "#c2851a",
    },
    "Light": {
        "N": "#3c4857", "M": "#93a0af", "N1": "#d2dae3", "N2": "#a3b0be", "N3": "#77869a",
        "B": "#1f74d1", "B1": "#8fc2f8", "B2": "#3b8ce8", "B3": "#1b5fb0",
        "C": "#d9493a", "C1": "#f9b3a9", "C2": "#ea6352", "C3": "#b83a2c",
        "G": "#1f9a5a", "G1": "#97dfb8", "G2": "#35ad6e", "G3": "#1a7a47",
        "Y": "#c98a10", "Y1": "#fbe3ae", "Y2": "#eeb033", "Y3": "#b87a0c",
    },
}
# Pointers and pictures that FreeCAD colors itself, and logos.
SKIP = {"FreeCAD-default", "IFC", "MRTE", "obsolete", "pointers", "user-input", "overlay", "dialogs"}
KEEP = re.compile(r"pointer|crosshair|cursor|freecad|mouse|navigation|splash|user-input|about|"
                  r"button_|^Tree_|color", re.I)
HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")


def modern(value, colors):
    """The palette color nearest in meaning to one of FreeCAD's."""
    text = value.group(0)[1:]
    text = "".join(ch * 2 for ch in text) if len(text) == 3 else text
    h, light, sat = colorsys.rgb_to_hls(*(int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)))
    if light < .17:
        return colors["N"]  # outlines
    if sat < .16 or light > .96:
        return colors["N1" if light > .7 else "N2" if light > .45 else "N3"]
    h *= 360
    family = "C" if h < 22 or h > 320 else "Y" if h < 66 else "G" if h < 165 else "B"
    return colors[family + ("1" if light > .74 else "2" if light > .42 else "3")]


def flat(source, colors):
    """FreeCAD's icon without metadata and gradients, in the palette's colors."""
    ns = "{http://www.w3.org/2000/svg}"
    href = "{http://www.w3.org/1999/xlink}href"
    root = ET.fromstring(source)
    stops, links = {}, {}
    for node in root.iter():
        if node.tag in (ns + "linearGradient", ns + "radialGradient"):
            key = node.get("id")
            links[key] = (node.get(href) or "").lstrip("#")
            found = []
            for stop in node.findall(ns + "stop"):
                style = stop.get("style", "") + ";stop-color:" + stop.get("stop-color", "")
                color = re.search(r"stop-color:\s*(#[0-9a-fA-F]{3,6})", style)
                opacity = re.search(r"stop-opacity:\s*([\d.]+)", style)
                alpha = float(opacity.group(1)) if opacity else float(stop.get("stop-opacity", 1))
                if color:
                    found.append((color.group(1), alpha))
            stops[key] = found

    def solid(match):
        key, seen = match.group(1), set()
        while key in links and not stops.get(key) and key not in seen:
            seen.add(key)
            key = links[key]
        found = [s for s in stops.get(key, []) if s[1] > .3]
        return found[len(found) // 2][0] if found else "none"

    def clean(parent):
        for node in list(parent):
            if (not isinstance(node.tag, str) or not node.tag.startswith(ns)
                    or node.tag in (ns + "metadata", ns + "linearGradient", ns + "radialGradient",
                                    ns + "title", ns + "desc")):
                parent.remove(node)
                continue
            clean(node)
            if node.tag == ns + "defs" and not len(node):
                parent.remove(node)

    clean(root)
    for node in root.iter():
        for key in list(node.attrib):
            if key.startswith("{") and key != href:
                del node.attrib[key]
            else:
                value = re.sub(r"url\(#([^)]+)\)", lambda m: solid(m) if m.group(1) in links
                               else m.group(0), node.get(key))
                if key != href and not value.startswith("url("):
                    value = HEX.sub(lambda m: modern(m, colors), value)
                node.set(key, re.sub(r"(\.\d{3})\d+", r"\1", value))
        style = node.get("style")
        if style:
            keep = [s for s in style.split(";") if re.match(
                r"\s*(fill|stroke|opacity|display|font|text|clip|mask|visibility)", s)]
            node.set("style", ";".join(keep))
    return ET.tostring(root, encoding="unicode")


if __name__ == "__main__":
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    folder = pathlib.Path(sys.argv[1])
    for variant, colors in PALETTE.items():
        target = TARGET / variant
        shutil.rmtree(target, ignore_errors=True)
        (target / "actions").mkdir(parents=True)
        for name, body in ICONS.items():
            body = re.sub(r"@(\w+)@", lambda m: colors[m.group(1)], body)
            (target / f"{name}.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64" '
                f'fill="none" stroke-linecap="round" stroke-linejoin="round">{body}</svg>\n')
        recolored = skipped = 0
        for path in sorted(folder.rglob("*.svg")):
            name = path.relative_to(folder)
            # Copies in subfolders are found by their plain name.
            if len(name.parts) > 1 and (name.parts[0] in SKIP or (folder / path.name).exists()):
                continue
            text = path.read_text(errors="replace")
            # Share-alike pictures stay as they are, and so do embedded photos.
            if (str(name)[:-4] in ICONS or KEEP.search(path.name) or "/by-sa/" in text
                    or "BY-SA" in text or "<image" in text or "<style" in text):
                skipped += 1
                continue
            try:
                result = flat(text, colors)
            except ET.ParseError:
                skipped += 1
                continue
            (target / name).parent.mkdir(exist_ok=True)
            (target / name).write_text(result)
            recolored += 1
        print(variant, len(ICONS), "drawn,", recolored, "recolored,", skipped, "left alone")
