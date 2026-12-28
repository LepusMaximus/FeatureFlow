# SPDX-License-Identifier: LGPL-2.1-or-later
"""Builds the themes "FeatureFlow Dark" and "FeatureFlow Light" from FreeCAD's own.

FreeCAD's style sheet, color tokens and preference values (all LGPL-2.1-or-later) are
the base, so widgets not mentioned here keep working. Rerun after a FreeCAD release.
Usage: python3 tools/build_theme.py /path/to/share/Gui
"""
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
GUI = pathlib.Path(sys.argv[1])

TOKENS = {
    "Dark": {
        "PrimaryColor": "#24272c", "GeneralAlternateBackgroundColor": "#282c32",
        "GeneralBackgroundHoverColor": "#373d46", "GeneralBorderColor": "#3a4049",
        "GeneralBorderHoverColor": "#6b7685", "GeneralDisabledBackgroundColor": "#2a2d33",
        "GeneralGridLinesColor": "#31363e", "GeneralHeaderBackgroundColor": "#2c3037",
        "GroupboxBackgroundColor": "#2b2f36", "GroupboxBorderColor": "#3a4049",
        "DialogBackgroundColor": "#2b2f36", "MenuBackgroundColor": "#2b2f36",
        "ButtonTopBackgroundColor": "#353b44", "ButtonBottomBackgroundColor": "#353b44",
        "ButtonBorderColor": "#444b56", "TextEditFieldBackgroundColor": "#1c1f23",
        "TabbarBackgroundColor": "#24272c", "InActiveTabBackgroundColor": "#24272c",
        "ActiveTabBackgroundColor": "#2f343b", "TextForegroundColor": "#e6e9ed",
        "TextDisabledColor": "#747d89", "TextMutedColor": "#a5aeba",
        "TextUrlColor": "#6db1ff", "ScrollHandleColor": "#4a525e",
        "TaskHeaderColor": "#343a43",
        "AccentStrongColor": "lighten(@AccentColor,12)",
        "TextSelectBackgroundColor": "#2f5f9e", "InputFieldBorderRadius": "5px",
        "ToolbarButtonsPadding": "3px", "SketcherUnderConstrainedColor": "#6db1ff",
        "SketcherFullyConstrainedColor": "#e6e9ed",
    },
    "Light": {
        "PrimaryColor": "#f4f6f8", "GeneralAlternateBackgroundColor": "#f8f9fb",
        "GeneralBackgroundHoverColor": "#e3e8ee", "GeneralBorderColor": "#d3d9e0",
        "GeneralBorderHoverColor": "#93a0b0", "GeneralDisabledBackgroundColor": "#eceff2",
        "GeneralGridLinesColor": "#e2e6eb", "GeneralHeaderBackgroundColor": "#e9edf1",
        "GroupboxBackgroundColor": "#fbfcfd", "GroupboxBorderColor": "#d3d9e0",
        "DialogBackgroundColor": "#fbfcfd", "MenuBackgroundColor": "#ffffff",
        "ButtonTopBackgroundColor": "#ffffff", "ButtonBottomBackgroundColor": "#ffffff",
        "ButtonBorderColor": "#c6ced8", "TextEditFieldBackgroundColor": "#ffffff",
        "TabbarBackgroundColor": "#f4f6f8", "InActiveTabBackgroundColor": "#f4f6f8",
        "ActiveTabBackgroundColor": "#ffffff", "TextForegroundColor": "#1f2832",
        "TextDisabledColor": "#98a2ae", "TextMutedColor": "#5a6674",
        "TextUrlColor": "#1463c0", "ScrollHandleColor": "#c0c8d2",
        "TaskHeaderColor": "#e6ebf0",
        "AccentStrongColor": "darken(@AccentColor,12)",
        "TextSelectBackgroundColor": "#b9d5f7", "InputFieldBorderRadius": "5px",
        "ToolbarButtonsPadding": "3px", "SketcherUnderConstrainedColor": "#1463c0",
        "SketcherFullyConstrainedColor": "#1f2832",
    },
}
# Sketch colors follow SolidWorks: blue is under-defined, black (white) fully defined.
VALUES = {
    "Dark": {
        "Themes": {"ThemeAccentColor1": "#3b82d6", "ThemeAccentColor2": "#4b5563",
                   "ThemeAccentColor3": "#5aa06a"},
        "NaviCube": {"Color": "#aeb8c4"},
        "View": {"BackgroundColor": "#2f343b", "BackgroundColor2": "#4a525d",
                 "BackgroundColor3": "#26292e", "DefaultShapeColor": "#a9b4c0",
                 "HighlightColor": "#ffb454", "SelectionColor": "#4c9aff",
                 "EditedEdgeColor": "#6db1ff", "EditedVertexColor": "#6db1ff",
                 "SketchEdgeColor": "#c3ccd6", "SketchVertexColor": "#c3ccd6",
                 "FullyConstrainedColor": "#f4f6f8",
                 "FullyConstraintElementColor": "#f4f6f8"},
        "TreeView": {"TreeActiveColor": "#2f5f9e", "TreeEditColor": "#3d7a4d"},
    },
    "Light": {
        "Themes": {"ThemeAccentColor1": "#1f74d1", "ThemeAccentColor2": "#8a96a5",
                   "ThemeAccentColor3": "#4c9a5f"},
        "NaviCube": {"Color": "#dfe5eb"},
        "View": {"BackgroundColor": "#eef1f5", "BackgroundColor2": "#cdd8e4",
                 "BackgroundColor3": "#fbfcfd", "DefaultShapeColor": "#b4bfcb",
                 "HighlightColor": "#f08c1e", "SelectionColor": "#2f86e8",
                 "EditedEdgeColor": "#1756c4", "EditedVertexColor": "#1756c4",
                 "SketchEdgeColor": "#3a4652", "SketchVertexColor": "#3a4652",
                 "FullyConstrainedColor": "#000000",
                 "FullyConstraintElementColor": "#000000"},
        "TreeView": {"TreeActiveColor": "#b9d5f7", "TreeEditColor": "#bfe3c8"},
    },
}


def group(parent, name):
    for child in parent.findall("FCParamGroup"):
        if child.get("Name") == name:
            return child
    return ET.SubElement(parent, "FCParamGroup", Name=name)


def put(parent, tag, name, value):
    for child in parent:
        if child.get("Name") == name:
            parent.remove(child)
            break
    item = ET.SubElement(parent, tag, Name=name)
    if tag == "FCText":
        item.text = value
    else:
        item.set("Value", str(value))


qss = (GUI / "Stylesheets/FreeCAD.qss").read_text()
qss += (ROOT / "tools/theme_overrides.qss").read_text()
for variant in ("Dark", "Light"):
    name = f"FeatureFlow {variant}"
    target = ROOT / name
    (target / "parameters").mkdir(parents=True, exist_ok=True)

    lines = (GUI / f"Stylesheets/parameters/FreeCAD {variant}.yaml").read_text().splitlines()
    tokens = dict(re.match(r'(\w+): "(.*)"', line).groups() for line in lines if line.strip())
    tokens.update(TOKENS[variant])
    unknown = set(re.findall(r"@(\w+)", re.sub(r"/\*.*?\*/", "", qss, flags=re.S))) - set(tokens)
    unknown -= {"BackgroundColor", "ThemeAccentColor1"}  # these come from the preferences
    if unknown:
        sys.exit(f"{name}: undefined tokens {unknown}")
    (target / "parameters" / f"{name}.yaml").write_text(
        "".join(f'{k}: "{v}"\n' for k, v in tokens.items()))
    # Its own file name: every theme folder is on the same search path.
    (target / f"{name}.qss").write_text(qss)

    tree = ET.parse(GUI / f"PreferencePacks/FreeCAD {variant}/FreeCAD {variant}.cfg")
    prefs = group(group(group(tree.getroot(), "Root"), "BaseApp"), "Preferences")
    main = group(prefs, "MainWindow")
    put(main, "FCText", "Theme", name)
    put(main, "FCText", "StyleSheet", f"{name}.qss")
    view = group(prefs, "View")
    for key, value in (("Simple", 0), ("Gradient", 1), ("RadialGradient", 0),
                       ("UseBackgroundColorMid", 0)):
        put(view, "FCBool", key, value)
    for section, values in VALUES[variant].items():
        for key, color in values.items():
            put(group(prefs, section), "FCUInt", key, int(color[1:] + "ff", 16))
    ET.indent(tree)
    tree.write(target / f"{name}.cfg", encoding="UTF-8", xml_declaration=True)
    print("built", name)
